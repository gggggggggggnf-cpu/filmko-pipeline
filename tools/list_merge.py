#!/usr/bin/env python3
"""list_merge.py - merge listing chunks into catalog/master.json.

Each work gets: url, name, section, poster, ribbon, and status.
status: pending -> harvested (urls found) -> written (catalog_intake) -> live (app shows it).
A work already in master.json keeps its status and any fields it already has.
"""
import glob, json, os, sys, time

MASTER = os.environ.get("MASTER", "catalog/master.json")
old = {"works": {}}
if os.path.exists(MASTER):
    try:
        old = json.load(open(MASTER))
    except Exception:
        pass
works = old.get("works") or {}
added = updated = 0
for f in sorted(glob.glob("chunks/*.json")):
    d = json.load(open(f))
    for c in d.get("cards") or []:
        u = c.get("url")
        if not u:
            continue
        cur = works.get(u)
        if cur is None:
            works[u] = {"url": u, "name": c.get("name") or "", "section": c.get("section") or d.get("section") or "",
                        "poster": c.get("poster") or "", "ribbon": c.get("ribbon") or "",
                        "status": "pending", "firstSeen": int(time.time())}
            added += 1
        else:
            changed = False
            for k in ("name", "section", "poster", "ribbon"):
                if c.get(k) and not cur.get(k):
                    cur[k] = c[k]; changed = True
            updated += 1 if changed else 0
by_sec = {}
for w in works.values():
    by_sec[w.get("section") or "?"] = by_sec.get(w.get("section") or "?", 0) + 1
out = {"generatedAt": int(time.time()), "count": len(works), "bySection": by_sec, "works": works}
os.makedirs(os.path.dirname(MASTER) or ".", exist_ok=True)
json.dump(out, open(MASTER, "w"), ensure_ascii=False, indent=1)
print("MASTER works=%d added=%d updated=%d bySection=%s" % (len(works), added, updated, json.dumps(by_sec, ensure_ascii=False)))
