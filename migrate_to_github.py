"""Copy the library from the Vercel Blob store into the `data` branch of the repo.

Reads every blob, writes it to the branch, reads it back and compares sha256 before counting it as
copied. It never deletes anything, on either side: the blobs stay exactly where they are.

    python3 migrate_to_github.py            # dry run: what it would copy, and what it cannot read
    python3 migrate_to_github.py --write    # do it (needs GH_DATA_TOKEN and BLOB_* configured)

Mapping: idx/<newest>.json -> index.json, files/<pid>/x -> items/<pid>/x, rc/ sr/ stk2/ gen4/ -> same path.
"""
import os, sys, hashlib
import storage

PREFIXES = ("idx/", "files/", "rc/", "sr/", "stk2/", "gen4/")

def target_path(p):
    if p.startswith("idx/"): return "index.json"
    if p.startswith("files/"): return "items/" + p[len("files/"):]
    return p

def main(argv):
    write = "--write" in argv
    if write and not os.environ.get("GH_DATA_TOKEN"):
        print("GH_DATA_TOKEN is not set: refusing to write. Nothing changed."); return 2
    os.environ["DATA_BACKEND"] = "blob"
    src = []
    for pre in PREFIXES:
        try: names = storage.list_prefix(pre)
        except Exception as e:
            print("list %s failed: %s" % (pre, e)); names = []
        if pre == "idx/" and names: names = [sorted(names)[-1]]      # only the live index
        src.extend(names)
    print("objects found in the store: %d" % len(src))
    copied = verified = failed = 0
    for p in sorted(src):
        data = storage.get(p)
        if data is None:
            failed += 1; print("  cannot read  %s" % p); continue
        tgt = target_path(p)
        if not write:
            print("  would copy   %s -> %s (%d bytes)" % (p, tgt, len(data))); copied += 1; continue
        os.environ["DATA_BACKEND"] = "github"
        ok = storage.put(tgt, data, "application/octet-stream", message="migrate " + p)
        back = storage.get(tgt) if ok else None
        os.environ["DATA_BACKEND"] = "blob"
        if back is not None and hashlib.sha256(back).hexdigest() == hashlib.sha256(data).hexdigest(): verified += 1
        else:
            failed += 1; print("  write failed or did not verify  %s" % p)
    print("copied %d, verified %d, failed %d" % (copied, verified, failed))
    if failed and not copied:
        print("Nothing was migrated. The store refused the reads, so the old data is untouched and nothing was lost.")
    return 0 if not failed else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
