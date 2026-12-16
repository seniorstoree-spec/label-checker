"""Storage layer for the product library. The only module that knows where data lives.

Two backends, chosen by DATA_BACKEND:
  github  - a `data` branch in this repo, read through the GitHub contents API, one HTTP call per
            object and one object per page load, memoised in the function with a TTL. Writes only
            when the bytes change, guarded by the file's sha. This is the free path: the repo is
            already his, no store and no extra account.
  blob    - the Vercel Blob store the app started on. Kept so DATA_BACKEND can be flipped back.
  supabase- a Postgres table in the Supabase project, one row per object (path, content bytea),
            reached over PostgREST with the service key. One HTTP call per object, memoised with a
            TTL, and a write only when the bytes change. This is the backend the library runs on.
  memory  - nothing configured: a dict, for local runs and tests.

Nothing here raises on a read. A missing or unreadable object returns None and one line is logged,
so a broken record degrades that item instead of taking the whole library down.
"""
import os, time, secrets, json, base64, hashlib
_MEM = {}
_LOG = []

def _log(msg):
    _LOG.append((time.time(), msg))
    del _LOG[:-50]

def backend():
    b = (os.environ.get("DATA_BACKEND") or "").strip().lower()
    if b in ("github", "blob", "supabase"): return b
    if sb_configured(): return "supabase"
    return "blob" if blob_configured() else "memory"

# ---------------- Vercel Blob ----------------
def blob_configured():
    return bool(os.environ.get("BLOB_READ_WRITE_TOKEN") or os.environ.get("BLOB_STORE_ID"))
def _b():
    from vercel.blob import sync as b
    return b
def _blob_put(path, data, ctype="application/octet-stream"):
    _b().put_blob(path, data, access="private", content_type=ctype, allow_overwrite=True, cache_control_max_age=60)
def _blob_get(path):
    try:
        return _b().get_blob(path, access="private").body
    except FileNotFoundError:
        return None
    except Exception as e:
        _log("blob get %s: %s" % (path, e)); return None
def _blob_delete(paths):
    for i in range(0, len(paths), 100): _b().delete_blob(paths[i:i+100])
def _blob_list(prefix):
    return sorted(x.pathname for x in _b().query_blobs(prefix=prefix))

# ---------------- GitHub data branch ----------------
GH_TTL = {"index.json": 60}
GH_TTL_DEFAULT = 300
GH_NEGATIVE_TTL = 30
_GH_CACHE = {}
def gh_config():
    return {"token": os.environ.get("GH_DATA_TOKEN") or "",
            "repo": os.environ.get("GH_DATA_REPO") or "",
            "branch": os.environ.get("GH_DATA_BRANCH") or "data"}
def gh_configured():
    c = gh_config(); return bool(c["token"] and c["repo"])

def _http(method, url, body=None, headers=None, timeout=15):
    """One HTTP call. Separated out so tests can stand in for the network."""
    import urllib.request, urllib.error
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in (headers or {}).items(): req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() if hasattr(e, "read") else b""
    except Exception as e:
        return 0, str(e).encode()

def _gh_url(path):
    c = gh_config()
    return "https://api.github.com/repos/%s/contents/%s?ref=%s" % (c["repo"], path.lstrip("/"), c["branch"])
def _gh_headers():
    c = gh_config()
    return {"Authorization": "Bearer " + c["token"],
            "Accept": "application/vnd.github.raw",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "label-checker"}

def _gh_ttl(path):
    return GH_TTL.get(path, GH_TTL_DEFAULT)

def _gh_get(path, use_cache=True):
    now = time.time()
    hit = _GH_CACHE.get(path)
    if use_cache and hit and hit[0] > now:
        return hit[1]
    status, body = _http("GET", _gh_url(path), headers=_gh_headers())
    if status == 200:
        _GH_CACHE[path] = (now + _gh_ttl(path), body)
        return body
    if status == 404:
        _GH_CACHE[path] = (now + GH_NEGATIVE_TTL, None)
        return None
    _log("github get %s: HTTP %s" % (path, status))
    _GH_CACHE[path] = (now + GH_NEGATIVE_TTL, None)   # do not hammer a failing call on every row
    return None

def _gh_sha(path):
    """The current sha of a file, or None when it does not exist. Used as the write guard."""
    c = gh_config()
    status, body = _http("GET", _gh_url(path), headers=dict(_gh_headers(), Accept="application/vnd.github+json"))
    if status != 200: return None
    try: return (json.loads(body.decode("utf-8")) or {}).get("sha")
    except Exception: return None

def _gh_put(path, data, ctype="application/octet-stream", message=None):
    """Write only when the bytes differ. Returns True when written or already current."""
    old = _gh_get(path, use_cache=False)
    if old is not None and old == data:
        return True
    c = gh_config()
    payload = {"message": message or ("update " + path), "content": base64.b64encode(data).decode("ascii"), "branch": c["branch"]}
    sha = _gh_sha(path)
    if sha: payload["sha"] = sha
    for attempt in (1, 2):
        status, body = _http("PUT", _gh_url(path), body=json.dumps(payload).encode("utf-8"),
                             headers=dict(_gh_headers(), Accept="application/vnd.github+json", **{"Content-Type": "application/json"}))
        if status in (200, 201):
            _GH_CACHE[path] = (time.time() + _gh_ttl(path), data)
            return True
        if status in (409, 422) and attempt == 1:      # someone else wrote it: take the new sha and retry once
            sha = _gh_sha(path)
            if sha: payload["sha"] = sha
            else: payload.pop("sha", None)
            continue
        _log("github put %s: HTTP %s" % (path, status))
        return False
    return False

def _gh_delete(paths):
    c = gh_config()
    for p in paths:
        sha = _gh_sha(p)
        if not sha: continue
        status, body = _http("DELETE", _gh_url(p), body=json.dumps({"message": "delete " + p, "sha": sha, "branch": c["branch"]}).encode("utf-8"),
                             headers=dict(_gh_headers(), Accept="application/vnd.github+json", **{"Content-Type": "application/json"}))
        if status not in (200, 204): _log("github delete %s: HTTP %s" % (p, status))
        _GH_CACHE.pop(p, None)

def _gh_list(prefix):
    c = gh_config()
    url = "https://api.github.com/repos/%s/contents/%s?ref=%s" % (c["repo"], prefix.rstrip("/"), c["branch"])
    status, body = _http("GET", url, headers=dict(_gh_headers(), Accept="application/vnd.github+json"))
    if status != 200: return []
    try:
        items = json.loads(body.decode("utf-8")) or []
        base = prefix.rstrip("/") + "/"
        return sorted(base + it.get("name", "") for it in items if it.get("type") == "file")
    except Exception:
        return []

# ---------------- Supabase (Postgres over PostgREST) ----------------
SB_TTL = {"index.json": 60}
SB_TTL_DEFAULT = 300
SB_NEGATIVE_TTL = 30
_SB_CACHE = {}
def sb_config():
    return {"url": (os.environ.get("SUPABASE_URL") or "").rstrip("/"),
            "key": os.environ.get("SUPABASE_SERVICE_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "",
            "table": (os.environ.get("SUPABASE_TABLE") or "lc_objects").strip()}
def sb_configured():
    c = sb_config(); return bool(c["url"] and c["key"] and c["table"])

def _sb_headers(extra=None):
    c = sb_config()
    h = {"apikey": c["key"], "Authorization": "Bearer " + c["key"],
         "Accept": "application/json", "Content-Type": "application/json",
         "User-Agent": "label-checker"}
    h.update(extra or {})
    return h
def _sb_table():
    c = sb_config()
    return "%s/rest/v1/%s" % (c["url"], c["table"])
def _sb_ttl(path):
    return SB_TTL.get(path, SB_TTL_DEFAULT)
def _sb_get(path, use_cache=True):
    import urllib.parse
    now = time.time()
    hit = _SB_CACHE.get(path)
    if use_cache and hit and hit[0] > now:
        return hit[1]
    q = "?path=eq.%s&select=content&limit=1" % urllib.parse.quote(path, safe="")
    status, body = _http("GET", _sb_table() + q, headers=_sb_headers())
    if status == 200:
        raw = None
        try:
            rows = json.loads(body.decode("utf-8")) or []
            if rows and rows[0].get("content"):
                c = rows[0]["content"]
                raw = bytes.fromhex(c[2:] if c.startswith("\\x") else c)
        except Exception as e:
            _log("supabase get %s: %s" % (path, e)); raw = None
        _SB_CACHE[path] = (now + _sb_ttl(path), raw)
        return raw
    _log("supabase get %s: HTTP %s" % (path, status))
    _SB_CACHE[path] = (now + SB_NEGATIVE_TTL, None)   # do not hammer a failing call on every row
    return None
def _sb_put(path, data, ctype="application/octet-stream", message=None):
    """Write only when the bytes differ. Returns True when written or already current."""
    old = _sb_get(path, use_cache=False)
    if old is not None and old == data:
        return True
    row = [{"path": path, "content": "\\x" + data.hex()}]
    status, body = _http("POST", _sb_table(), body=json.dumps(row).encode("utf-8"),
                         headers=_sb_headers({"Prefer": "resolution=merge-duplicates,return=minimal"}))
    if status in (200, 201, 204):
        _SB_CACHE[path] = (time.time() + _sb_ttl(path), data)
        return True
    _log("supabase put %s: HTTP %s %s" % (path, status, body[:120]))
    _SB_CACHE.pop(path, None)
    return False
def _sb_delete(paths):
    import urllib.parse
    for p in paths:
        q = "?path=eq." + urllib.parse.quote(p, safe="")
        status, body = _http("DELETE", _sb_table() + q, headers=_sb_headers({"Prefer": "return=minimal"}))
        if status not in (200, 204): _log("supabase delete %s: HTTP %s" % (p, status))
        _SB_CACHE.pop(p, None)
def _sb_list(prefix):
    import urllib.parse
    q = "?path=like.%s*&select=path" % urllib.parse.quote(prefix, safe="")
    status, body = _http("GET", _sb_table() + q, headers=_sb_headers())
    if status != 200:
        _log("supabase list %s: HTTP %s" % (prefix, status)); return []
    try:
        return sorted((r.get("path") or "") for r in (json.loads(body.decode("utf-8")) or []))
    except Exception:
        return []

# ---------------- the public surface ----------------
def configured():
    b = backend()
    return (b == "memory" or (b == "blob" and blob_configured())
            or (b == "github" and gh_configured()) or (b == "supabase" and sb_configured()))

def put(path, data, ctype="application/octet-stream", message=None):
    b = backend()
    if b == "supabase":
        if not sb_configured(): _MEM[path] = (data, ctype); return False
        return _sb_put(path, data, ctype, message)
    if b == "github":
        if not gh_configured(): _MEM[path] = (data, ctype); return False
        return _gh_put(path, data, ctype, message)
    if b == "blob" and blob_configured():
        try: _blob_put(path, data, ctype); return True
        except Exception as e: _log("blob put %s: %s" % (path, e)); return False
    _MEM[path] = (data, ctype); return True

def get(path):
    b = backend()
    if b == "supabase":
        if not sb_configured():
            v = _MEM.get(path); return v[0] if v else None
        return _sb_get(path)
    if b == "github":
        if not gh_configured():
            v = _MEM.get(path); return v[0] if v else None
        return _gh_get(path)
    if b == "blob" and blob_configured():
        return _blob_get(path)
    v = _MEM.get(path); return v[0] if v else None

def delete(paths):
    paths = [p for p in paths if p]
    if not paths: return
    b = backend()
    if b == "supabase":
        if sb_configured(): _sb_delete(paths)
        else:
            for p in paths: _MEM.pop(p, None)
        return
    if b == "github":
        if gh_configured(): _gh_delete(paths)
        else:
            for p in paths: _MEM.pop(p, None)
        return
    if b == "blob" and blob_configured():
        try: _blob_delete(paths)
        except Exception as e: _log("blob delete: %s" % e)
        return
    for p in paths: _MEM.pop(p, None)

def list_prefix(prefix):
    b = backend()
    if b == "supabase" and sb_configured(): return _sb_list(prefix)
    if b == "github" and gh_configured(): return _gh_list(prefix)
    if b == "blob" and blob_configured():
        try: return _blob_list(prefix)
        except Exception as e: _log("blob list: %s" % e); return []
    return sorted(k for k in _MEM if k.startswith(prefix))

def new_id():
    return secrets.token_hex(5)

def cache_clear():
    _GH_CACHE.clear(); _SB_CACHE.clear(); _IC["d"] = None; _IC["t"] = 0

def recent_errors(n=5):
    return [m for _, m in _LOG[-n:]]

# ---- the library index: one small document, one read per page load ----
_IC = {"t": 0, "d": None}
INDEX_TTL = 60
def load_index(fresh=False):
    import copy
    if not fresh and _IC["d"] is not None and time.time() - _IC["t"] < INDEX_TTL: return copy.deepcopy(_IC["d"])
    d = _load_index_raw(); _IC["d"] = d; _IC["t"] = time.time(); return copy.deepcopy(d)

def _load_index_raw():
    try:
        if backend() == "supabase" and sb_configured():
            raw = _sb_get("index.json")
            if raw:
                d = json.loads(raw.decode("utf-8"))
                if isinstance(d, dict): return d
            return {"products": []}
        if backend() == "github" and gh_configured():
            raw = _gh_get("index.json")
            if raw:
                d = json.loads(raw.decode("utf-8"))
                if isinstance(d, dict): return d
            return {"products": []}
        names = list_prefix("idx/")
        for n in reversed(names):
            raw = get(n)
            if raw:
                try: return json.loads(raw.decode("utf-8"))
                except Exception: continue
    except Exception as e:
        _log("index read: %s" % e)
    return {"products": []}

def save_index(d):
    try:
        body = json.dumps(d, ensure_ascii=False).encode("utf-8")
        if backend() == "supabase" and sb_configured():
            ok = _sb_put("index.json", body, "application/json", message="library index")
        elif backend() == "github" and gh_configured():
            ok = _gh_put("index.json", body, "application/json", message="library index")
        else:
            old = list_prefix("idx/")
            name = "idx/%013d-%s.json" % (int(time.time() * 1000), secrets.token_hex(3))
            ok = put(name, body, "application/json")
            if ok: delete(old)
    except Exception as e:
        _log("index write: %s" % e); ok = False
    import copy
    _IC["d"] = copy.deepcopy(d); _IC["t"] = time.time()
    return ok
