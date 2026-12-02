"""Storage layer for the product library. The only module that knows where data lives.
Today: Vercel Blob (private store). To move to Supabase later, re-implement put/get/delete/list_prefix here."""
import os, time, secrets
_MEM = {}
def configured():
    return bool(os.environ.get("BLOB_READ_WRITE_TOKEN") or os.environ.get("BLOB_STORE_ID"))
def _b():
    from vercel.blob import sync as b
    return b
def put(path, data, ctype="application/octet-stream"):
    if not configured():
        _MEM[path] = (data, ctype); return
    _b().put_blob(path, data, access="private", content_type=ctype, allow_overwrite=True, cache_control_max_age=60)
def get(path):
    if not configured():
        v = _MEM.get(path); return v[0] if v else None
    try:
        return _b().get_blob(path, access="private").body
    except FileNotFoundError:
        return None
def delete(paths):
    paths = [p for p in paths if p]
    if not paths: return
    if not configured():
        for p in paths: _MEM.pop(p, None)
        return
    for i in range(0, len(paths), 100): _b().delete_blob(paths[i:i+100])
def list_prefix(prefix):
    if not configured():
        return sorted(k for k in _MEM if k.startswith(prefix))
    return sorted(x.pathname for x in _b().query_blobs(prefix=prefix))
def new_id():
    return secrets.token_hex(5)
# ---- the library index: one small JSON document, saved under a new unique name each time (no stale cache) ----
_IC = {"t": 0, "d": None}
def load_index(fresh=False):
    import copy
    if not fresh and _IC["d"] is not None and time.time() - _IC["t"] < 20: return copy.deepcopy(_IC["d"])
    d = _load_index_raw(); _IC["d"] = d; _IC["t"] = time.time(); return copy.deepcopy(d)
def _load_index_raw():
    names = list_prefix("idx/")
    for n in reversed(names):
        raw = get(n)
        if raw:
            import json
            try: return json.loads(raw.decode("utf-8"))
            except Exception: continue
    return {"products": []}
def save_index(d):
    import json
    old = list_prefix("idx/")
    name = "idx/%013d-%s.json" % (int(time.time() * 1000), secrets.token_hex(3))
    put(name, json.dumps(d, ensure_ascii=False).encode("utf-8"), "application/json")
    delete(old)
    import copy
    _IC["d"] = copy.deepcopy(d); _IC["t"] = time.time()
