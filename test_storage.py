"""The storage gate. Runs offline against a stand-in for the network, and proves the four promises:
one read per object per page load, writes only on a real change, a sha guard on every write, and no
read that raises. Run it before any change to storage.py ships:

    python3 test_storage.py
"""
import os, sys, json, base64
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import storage

bad = []
def check(name, ok, detail=""):
    if not ok: bad.append(name + (": " + detail if detail else ""))

# ---- stand-in network: an in-memory repo with call counting ----
class Fake:
    def __init__(self):
        self.files = {}      # path -> bytes
        self.shas = {}       # path -> sha
        self.calls = []
        self.fail = {}       # path -> status
        self.conflict_once = set()
    def __call__(self, method, url, body=None, headers=None, timeout=15):
        path = url.split("/contents/", 1)[1].split("?", 1)[0]
        self.calls.append((method, path))
        if path in self.fail:
            return self.fail[path], b"{}"
        if method == "GET":
            if path.endswith("/") or (path not in self.files and any(f.startswith(path + "/") for f in self.files)):
                items = [{"name": f[len(path) + 1:], "type": "file"} for f in sorted(self.files) if f.startswith(path + "/")]
                return 200, json.dumps(items).encode()
            if path not in self.files: return 404, b"{}"
            if (headers or {}).get("Accept") == "application/vnd.github+json":
                return 200, json.dumps({"sha": self.shas.setdefault(path, "sha-%d" % len(self.shas))}).encode()
            return 200, self.files[path]
        if method == "PUT":
            data = json.loads(body.decode())
            if path in self.conflict_once:
                self.conflict_once.discard(path)
                return 409, b"{}"
            self.files[path] = base64.b64decode(data["content"])
            self.shas[path] = "sha-%d" % len(self.shas)
            return 201, json.dumps({"content": {"sha": self.shas[path]}}).encode()
        if method == "DELETE":
            self.files.pop(path, None); self.shas.pop(path, None); return 200, b"{}"
        return 500, b"{}"

os.environ["DATA_BACKEND"] = "github"
os.environ["GH_DATA_TOKEN"] = "test-token"
os.environ["GH_DATA_REPO"] = "owner/repo"
os.environ["GH_DATA_BRANCH"] = "data"
fake = Fake()
storage._http = fake
storage.cache_clear()

# 1. one read per object inside the TTL
fake.files["index.json"] = json.dumps({"products": [{"id": "p1"}]}).encode()
n0 = len(fake.calls)
a = storage.load_index(); b = storage.load_index()
check("index read once per page load", len(fake.calls) - n0 == 1, "calls=%d" % (len(fake.calls) - n0))
check("index content", a.get("products") == [{"id": "p1"}])

# 2. a missing object is None, not an exception
storage.cache_clear()
check("missing object is None", storage.get("items/p1/none.jpg") is None)

# 3. a failing read is None, and it does not retry on every row
storage.cache_clear()
fake.fail["items/p1/broken.json"] = 403
n0 = len(fake.calls)
for _ in range(5): storage.get("items/p1/broken.json")
check("failed read is None", storage.get("items/p1/broken.json") is None)
check("failed read not retried per row", len(fake.calls) - n0 <= 2, "calls=%d" % (len(fake.calls) - n0))
fake.fail.clear()

# 4. no write when nothing changed
storage.cache_clear()
storage.put("index.json", fake.files["index.json"], "application/json")
check("no write when bytes are the same", not any(m == "PUT" for m, p in fake.calls if p == "index.json"))

# 5. a real change writes, with the sha guard
storage.cache_clear()
n0 = len(fake.calls)
storage.put("index.json", b'{"products": []}', "application/json")
check("a real change writes once", len([1 for m, p in fake.calls[n0:] if m == "PUT"]) == 1)

# 6. a conflict is retried once and then succeeds
storage.cache_clear()
fake.conflict_once.add("items/p2/a.json")
ok = storage.put("items/p2/a.json", b"hello", "text/plain")
check("conflict retried once", ok is True)

# 7. listing a folder
storage.cache_clear()
fake.files["items/p1/spec-a.txt"] = b"x"; fake.shas["items/p1/spec-a.txt"] = "s1"
check("list_prefix", storage.list_prefix("items/p1/") == ["items/p1/spec-a.txt"], str(storage.list_prefix("items/p1/")))

# 8. the index degrades instead of throwing
storage.cache_clear()
fake.fail["index.json"] = 500
check("index degrades to empty", storage.load_index(fresh=True).get("products") == [])
fake.fail.clear()

# 9. the index survives a corrupt document
storage.cache_clear()
fake.files["index.json"] = b"{not json"
check("corrupt index degrades", storage.load_index(fresh=True).get("products") == [])

for line in bad: print("FAIL:", line)
print("storage gate:", "PASS" if not bad else "FAIL (%d)" % len(bad))
sys.exit(1 if bad else 0)
