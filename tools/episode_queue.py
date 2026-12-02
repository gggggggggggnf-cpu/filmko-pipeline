#!/usr/bin/env python3
"""episode_queue.py - drive the forafile harvest queue.

  mode=dispatch : every resolved link that has no video id yet gets one and a `fetch`
                  run is dispatched for it (url in, encrypted release out).
  mode=advance  : every release that is already encrypted (has <id>.key) but not yet
                  published gets a `publish_ext` run with its episode doc path.

State lives in catalog/queue.json: one row per (titleDoc, season, episode, quality) with
vid, page, url, bytes, and stage (resolved -> dispatched -> encrypted -> published).
Ids are derived from the url so a rerun never mints a second id for the same file.
"""
import hashlib, json, os, sys, urllib.request, urllib.error

GH = os.environ.get("GH_TOKEN", "")
REPO = os.environ.get("REPO", "gggggggggggnf-cpu/filmko-pipeline")
STATE = os.environ.get("STATE", "catalog/queue.json")
RESOLVED = os.environ.get("RESOLVED", "catalog/resolved.json")
MODE = (os.environ.get("MODE") or "dispatch").strip()
LIMIT = int(os.environ.get("LIMIT") or "0")
TITLE_DOC = os.environ.get("TITLE_DOC") or ""
MIN_COPIES = os.environ.get("MIN_COPIES") or "3"
API = "https://api.github.com"


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + GH,
                                          "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28",
                                          "Content-Type": "application/json",
                                          "User-Agent": "filmko-queue"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300]


def vid_for(url):
    h = hashlib.sha1(url.encode()).hexdigest()
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    n = int(h[:16], 16)
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = alphabet[r] + out
    return "mx" + out[:9]


def doc_path(title_doc, season, episode):
    return "titles/%s/episodes/s%02de%03d" % (title_doc, int(season or 1), int(episode or 0))


def load_state():
    if os.path.exists(STATE):
        try:
            return json.load(open(STATE, encoding="utf-8"))
        except Exception:
            pass
    return {"rows": {}}


def save_state(st):
    os.makedirs(os.path.dirname(STATE) or ".", exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def key_for(r):
    return "%s|s%02de%03d|%s" % (r["titleDoc"], int(r["season"] or 1), int(r["episode"] or 0), r["quality"])


def main():
    st = load_state()
    rows = st["rows"]
    res = json.load(open(RESOLVED, encoding="utf-8"))
    title_doc = TITLE_DOC or res.get("titleDoc") or ""
    for r in res.get("resolved") or []:
        if not r.get("ok") or not r.get("url"):
            continue
        k = key_for({"titleDoc": title_doc, **r})
        cur = rows.get(k) or {}
        rows[k] = {**cur, "titleDoc": title_doc, "season": r["season"], "episode": r["episode"],
                   "quality": r["quality"], "page": r["page"], "url": r["url"],
                   "bytes": r.get("bytes") or 0,
                   "docPath": doc_path(title_doc, r["season"], r["episode"]),
                   "vid": cur.get("vid") or vid_for(r["url"]),
                   "stage": cur.get("stage") or "resolved"}

    todo = [k for k, v in rows.items() if v["stage"] == "resolved"]
    if MODE == "dispatch":
        if LIMIT:
            todo = todo[:LIMIT]
        sent = 0
        for k in todo:
            v = rows[k]
            code, body = call("POST", "/repos/%s/actions/workflows/fetch.yml/dispatches" % REPO,
                              {"ref": "main", "inputs": {"id": v["vid"], "url": v["url"]}})
            if code == 204:
                v["stage"] = "dispatched"
                sent += 1
                print("fetch %s %s s%02de%03d %s" % (v["vid"], k.split("|")[0], v["season"], v["episode"], v["quality"]))
            else:
                print("fetch FAILED %s %s %s" % (v["vid"], code, body))
        print("DISPATCHED %d" % sent)

    elif MODE == "advance":
        # a release with <id>.key is encrypted and ready for publish_ext
        done = 0
        for k, v in list(rows.items()):
            if v["stage"] != "dispatched":
                continue
            code, rel = call("GET", "/repos/%s/releases/tags/v-%s" % (REPO, v["vid"]))
            if code != 200:
                continue
            names = [a["name"] for a in rel.get("assets") or []]
            if not any(n.endswith(".key") for n in names):
                continue
            if not any(n.endswith(".flk") for n in names):
                continue
            code2, body2 = call("POST", "/repos/%s/actions/workflows/publish_ext.yml/dispatches" % REPO,
                                {"ref": "main", "inputs": {"id": v["vid"], "doc_path": v["docPath"],
                                                           "dry_run": False, "min_copies": MIN_COPIES}})
            if code2 == 204:
                v["stage"] = "published"
                done += 1
                print("publish %s -> %s" % (v["vid"], v["docPath"]))
            else:
                print("publish FAILED %s %s %s" % (v["vid"], code2, body2))
        print("PUBLISHED %d" % done)
    else:
        print("unknown MODE %s" % MODE)
        return 2
    save_state(st)
    counts = {}
    for v in rows.values():
        counts[v["stage"]] = counts.get(v["stage"], 0) + 1
    print("STATE %s" % json.dumps(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
