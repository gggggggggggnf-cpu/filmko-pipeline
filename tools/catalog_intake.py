#!/usr/bin/env python3
"""catalog_intake.py - write harvested catalog works into both filmko databases.

Input: ITEMS (JSON array, env or a file path in ITEMS_FILE). One item:

  {
    "name": "اسم العمل", "year": "2025", "kind": "film" | "series",
    "section": "ar_movie" | "ar_series" | "en_movie" | "en_series",
    "tmdbId": 123456, "poster": "https://image.tmdb.org/t/p/w500/x.jpg",
    "published": true,
    "parts":  [ {"provider":"vk","url":"https://...","quality":1080,"size":734003200} ],
    "seasons":[ {"season":1,"episodes":[ {"episode":1,"links":[ {...} ]} ]} ],
    "links":  [ {...} ]            # film links may come here instead of parts
  }

Idempotent: keyed on tmdbId when present, else on name+year. The same work twice
updates the same document; it never creates a second one. Links are merged into
vmirrors/<videoId> under "<videoId>_<quality>" and the play<q>/dl<q> fields on the
title (or episode) doc, which is the shape publish_ext writes.

DRY_RUN=1 resolves everything and reports what it would do, writing nothing.

Env: FIREBASE_SA, ITEMS or ITEMS_FILE, DRY_RUN, DB (main|alt|both, default both).
"""
import json
import os
import random
import string
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

MAIN, ALT = "filmko-main", "filmko-alt"
B = "https://firestore.googleapis.com/v1/projects/%s/databases/(default)/documents"
SECTIONS = {"film": "ar_movie", "movie": "ar_movie", "series": "ar_series", "tv": "ar_series"}
QUALITIES = [144, 240, 360, 480, 720, 1080, 1440, 2160]


def log(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def token():
    import jwt
    sa = json.loads(os.environ["FIREBASE_SA"])
    now = int(time.time())
    claim = {"iss": sa["client_email"], "scope": "https://www.googleapis.com/auth/datastore",
             "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3000}
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": jwt.encode(claim, sa["private_key"], algorithm="RS256"),
    }).encode()
    r = urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", data=body), timeout=30)
    return json.load(r)["access_token"]


class FS:
    def __init__(self, project):
        self.p = project
        self.h = {"Authorization": "Bearer " + token(), "Content-Type": "application/json"}

    def _call(self, method, path, data=None):
        u = (B % self.p) + "/" + path
        body = json.dumps(data).encode() if data is not None else None
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, data=body, headers=self.h, method=method), timeout=60)
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.load(e)
            except Exception:
                return e.code, {}

    def list_ids(self, coll):
        out, page = [], None
        while True:
            u = coll + "?pageSize=300" + ("&pageToken=" + urllib.parse.quote(page) if page else "")
            s, j = self._call("GET", u)
            if s != 200:
                return out
            out.extend([d["name"].rsplit("/", 1)[-1] for d in (j.get("documents") or [])])
            page = j.get("nextPageToken")
            if not page:
                return out

    def get(self, path):
        s, j = self._call("GET", path)
        return (j.get("fields") or {}) if s == 200 else None

    def patch(self, path, fields, mask=None):
        mask = mask if mask is not None else list(fields)
        q = "&".join("updateMask.fieldPaths=" + urllib.parse.quote(k) for k in mask)
        s, j = self._call("PATCH", path + ("?" + q if q else ""), {"fields": fields})
        return s == 200

    def create(self, coll, did, fields):
        s, j = self._call("PATCH", coll + "/" + urllib.parse.quote(did), {"fields": fields})
        return s == 200


def s(v):
    return {"stringValue": str(v)}


def i(v):
    return {"integerValue": str(int(v))}


def b(v):
    return {"booleanValue": bool(v)}


def val(fields, key):
    v = (fields or {}).get(key) or {}
    for t in ("stringValue", "integerValue", "booleanValue"):
        if t in v:
            return v[t]
    return None


def norm_name(x):
    return " ".join(str(x or "").lower().split())


def new_id(prefix="mx"):
    return prefix + base36(int(time.time() * 1000)) + "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(4))


def base36(n):
    chars, out = "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while n:
        n, r = divmod(n, 36)
        out = chars[r] + out
    return out or "0"


def quality_key(q):
    q = int(q or 0)
    return "4k" if q == 2160 else str(q)


def flk(vid, key):
    """the value the app resolves: never a raw provider url."""
    return "flk://%s/%s-%s.flk" % (vid, vid, key)


def vid_of(fields):
    """video id already published on a doc, from any play<q>/dl<q> flk:// value."""
    for k in sorted((fields or {})):
        if k.startswith("play") or k.startswith("dl"):
            v = val(fields, k)
            if isinstance(v, str) and v.startswith("flk://"):
                return v[6:].split("/", 1)[0]
    return ""


def readback(fs, path, want):
    """verify only what this pass wrote: want = {field: expected flk value}.
    -> (verified field names, mismatched [(field, got)])"""
    got = fs.get(path) or {}
    ok, bad = [], []
    for f, exp in sorted(want.items()):
        have = val(got, f)
        if have == exp:
            ok.append(f)
        else:
            bad.append((f, have))
    return ok, bad


def index_titles(fs):
    """-> (by_tmdb, by_name_year, docs) for one project."""
    by_tmdb, by_name, docs = {}, {}, {}
    for tid in fs.list_ids("titles"):
        f = fs.get("titles/" + tid) or {}
        docs[tid] = f
        t = val(f, "tmdbId")
        if t:
            by_tmdb[str(t)] = tid
        by_name[(norm_name(val(f, "name")), str(val(f, "year") or ""))] = tid
    return by_tmdb, by_name, docs


def links_of(item):
    """-> list of (quality, url, provider, size) from parts and links."""
    out = []
    for k in ("parts", "links"):
        for p in (item.get(k) or []):
            u = str(p.get("url") or "").strip()
            if not u.startswith("http"):
                continue
            out.append((int(p.get("quality") or 0), u, str(p.get("provider") or ""), p.get("size")))
    return out


def episode_links(item):
    """-> list of (season, episode, quality, url) from seasons[].episodes[].links."""
    out = []
    for sn in (item.get("seasons") or []):
        s_no = int(sn.get("season") or 1)
        for ep in (sn.get("episodes") or []):
            e_no = int(ep.get("episode") or 0)
            for l in (ep.get("links") or []):
                u = str(l.get("url") or "").strip()
                if u.startswith("http") and e_no:
                    out.append((s_no, e_no, int(l.get("quality") or 0), u))
    return out


def plan_item(fs, item):
    """-> dict describing what would happen for one item on this project."""
    name = " ".join(str(item.get("name") or "").split())
    if not name:
        return {"action": "skipped", "reason": "no name"}
    kind = str(item.get("kind") or "").lower()
    typ = "series" if kind in ("series", "tv") else "movie"
    section = str(item.get("section") or "").strip() or ("ar_series" if typ == "series" else "ar_movie")
    year = str(item.get("year") or "").strip()
    tmdb = item.get("tmdbId")
    by_tmdb, by_name, docs = index_titles(fs)
    tid = None
    matched = ""
    if tmdb and str(tmdb) in by_tmdb:
        tid, matched = by_tmdb[str(tmdb)], "tmdbId"
    elif (norm_name(name), year) in by_name:
        tid, matched = by_name[(norm_name(name), year)], "name+year"
    want = {"name": name, "type": typ, "section": section}
    if year:
        want["year"] = year
    if tmdb:
        want["tmdbId"] = str(tmdb)
    if item.get("poster"):
        want["poster"] = str(item["poster"])
    if "published" in item:
        want["published"] = bool(item["published"])
    if tid is None:
        return {"action": "created", "titleId": new_id(), "fields": want, "matched": "",
                "links": links_of(item), "episodes": episode_links(item)}
    have = docs.get(tid) or {}
    changed = {k: v for k, v in want.items() if str(val(have, k)) != str(v)}
    if not changed and not links_of(item) and not episode_links(item):
        return {"action": "skipped", "reason": "already up to date", "titleId": tid, "matched": matched}
    return {"action": "updated", "titleId": tid, "fields": changed, "matched": matched,
            "links": links_of(item), "episodes": episode_links(item)}


def apply_item(fs, item, plan, dry):
    """Write one planned item. Returns a report dict."""
    tid = plan["titleId"]
    typ = (plan.get("fields") or {}).get("type") or "movie"
    wrote = []
    if plan["action"] == "created":
        by_tmdb, by_name, docs = index_titles(fs)
        qns = [int(val(f, "qn") or 0) for f in docs.values()]
        fields = {k: (b(v) if isinstance(v, bool) else s(v)) for k, v in plan["fields"].items()}
        fields["createdAt"] = s(int(time.time() * 1000))
        fields["qn"] = i(max(qns or [0]) + 1)
        fields["published"] = b(bool(item.get("published", True)))
        if dry:
            wrote.append("would create titles/" + tid)
        elif not fs.create("titles", tid, fields):
            return {"action": "failed", "titleId": tid, "reason": "title create failed"}
        else:
            wrote.append("created titles/" + tid)
    elif plan["action"] == "updated":
        if plan["fields"]:
            fields = {k: (b(v) if isinstance(v, bool) else s(v)) for k, v in plan["fields"].items()}
            if dry:
                wrote.append("would update " + ",".join(sorted(fields)))
            elif fs.patch("titles/" + tid, fields):
                wrote.append("updated " + ",".join(sorted(fields)))
            else:
                return {"action": "failed", "titleId": tid, "reason": "title patch failed"}

    # film links -> play<q>/dl<q> on the title doc + vmirrors/<vid>
    links = plan.get("links") or []
    if links:
        vid = tid if typ == "movie" else new_id()
        vm_path = "vmirrors/" + vid
        existing = fs.get(vm_path) or {}
        vm_fields, doc_fields, added = {}, {}, 0
        for q, url, prov, size in links:
            key = quality_key(q)
            fname = "%s_%s" % (vid, key)
            have = [x.get("stringValue", "") for x in ((existing.get(fname) or {}).get("arrayValue") or {}).get("values", [])]
            if url not in have:
                vm_fields[fname] = {"arrayValue": {"values": [{"stringValue": u} for u in have + [url]]}}
                added += 1
            doc_fields["play" + key] = s(flk(vid, key))
            doc_fields["dl" + key] = s(flk(vid, key))
            if size:
                doc_fields["sz" + key] = i(size)
        if vm_fields:
            if dry:
                wrote.append("would add %d url(s) to vmirrors/%s" % (added, vid))
            elif not fs.patch(vm_path, vm_fields):
                return {"action": "failed", "titleId": tid, "reason": "vmirrors patch failed"}
            else:
                wrote.append("vmirrors/%s +%d" % (vid, added))
        if doc_fields:
            if dry:
                wrote.append("would set " + ",".join(sorted(doc_fields)))
            elif not fs.patch("titles/" + tid, doc_fields):
                return {"action": "failed", "titleId": tid, "reason": "play link patch failed"}
            else:
                rb_ok, rb_bad = readback(fs, "titles/" + tid,
                                         {f: val(doc_fields, f) for f in doc_fields if f.startswith(("play", "dl"))})
                wrote.append("play/dl " + ",".join(sorted(doc_fields)) + " (read back %d/%d)" % (len(rb_ok), len(rb_ok) + len(rb_bad)))
                if rb_bad:
                    return {"action": "failed", "titleId": tid, "reason": "read-back mismatch",
                            "verified": rb_ok, "mismatch": rb_bad}

    # series episodes -> titles/<tid>/episodes/sXXeYYY + vmirrors per episode
    eps = plan.get("episodes") or []
    if eps:
        by_ep = {}
        for sn, e_no, q, url in eps:
            by_ep.setdefault((sn, e_no), []).append((q, url))
        for (sn, e_no), pairs in sorted(by_ep.items()):
            ep_id = "s%02de%03d" % (sn, e_no)
            path = "titles/%s/episodes/%s" % (tid, ep_id)
            have = fs.get(path) or {}
            fields = {"season": i(sn), "episode": i(e_no), "at": s(int(time.time() * 1000))}
            if not have:
                fields["published"] = b(True)
            # second pass: same episode keeps its video id, so its copies merge instead of duplicating
            vid = vid_of(have) or new_id()
            vm_path = "vmirrors/" + vid
            vm_existing = fs.get(vm_path) or {}
            vm_fields = {}
            for q, url in pairs:
                key = quality_key(q)
                fname = "%s_%s" % (vid, key)
                have_u = [x.get("stringValue", "") for x in ((vm_existing.get(fname) or {}).get("arrayValue") or {}).get("values", [])]
                if url not in have_u:
                    vm_fields[fname] = {"arrayValue": {"values": [{"stringValue": u} for u in have_u + [url]]}}
                fields["play" + key] = s(url)
                fields["dl" + key] = s(url)
            if dry:
                wrote.append("would write %s (%d link(s))" % (path, len(pairs)))
                continue
            if vm_fields and not fs.patch(vm_path, vm_fields):
                return {"action": "failed", "titleId": tid, "reason": "episode vmirrors patch failed"}
            if have:
                if not fs.patch(path, fields):
                    return {"action": "failed", "titleId": tid, "reason": "episode patch failed"}
            elif not fs.create("titles/%s/episodes" % tid, ep_id, fields):
                return {"action": "failed", "titleId": tid, "reason": "episode write failed"}
            rb_ok, rb_bad = readback(fs, path, {f: val(fields, f) for f in fields if f.startswith(("play", "dl"))})
            wrote.append("%s (%d link(s)%s)" % (path, len(pairs), "" if not rb_bad else ", MISMATCH " + str(rb_bad)))
            if rb_bad:
                return {"action": "failed", "titleId": tid, "reason": "episode read-back mismatch",
                        "verified": rb_ok, "mismatch": rb_bad}
    return {"action": plan["action"], "titleId": tid, "matched": plan.get("matched", ""),
            "fields": sorted((plan.get("fields") or {})), "wrote": wrote}


def main():
    raw = os.environ.get("ITEMS") or ""
    if not raw and os.environ.get("ITEMS_URL"):
        try:
            raw = urllib.request.urlopen(os.environ["ITEMS_URL"], timeout=60).read().decode("utf-8")
        except Exception as e:
            log(json.dumps({"ok": False, "error": "items_url unreadable: %s" % e}, ensure_ascii=False))
            return 2
    if not raw and os.environ.get("ITEMS_FILE"):
        raw = open(os.environ["ITEMS_FILE"], encoding="utf-8").read()
    try:
        items = json.loads(raw or "[]")
    except Exception as e:
        log(json.dumps({"ok": False, "error": "items is not valid JSON: %s" % e}, ensure_ascii=False))
        return 2
    if isinstance(items, dict):
        items = [items]
    if not items:
        log(json.dumps({"ok": False, "error": "no items"}, ensure_ascii=False))
        return 2
    dry = (os.environ.get("DRY_RUN", "1") != "0")
    which = (os.environ.get("DB") or "both").strip().lower()
    projects = [MAIN, ALT] if which == "both" else ([ALT] if which == "alt" else [MAIN])
    report = {"ok": True, "dry_run": dry, "databases": projects, "items": []}
    for item in items:
        row = {"name": item.get("name"), "per_db": {}}
        for project in projects:
            fs = FS(project)
            try:
                plan = plan_item(fs, item)
                res = apply_item(fs, item, plan, dry) if plan["action"] != "skipped" else plan
            except Exception as e:
                res = {"action": "failed", "reason": "%s: %s" % (e.__class__.__name__, str(e)[:160])}
            row["per_db"][project] = res
        acts = {v.get("action") for v in row["per_db"].values()}
        row["action"] = "failed" if "failed" in acts else ("created" if "created" in acts else ("updated" if "updated" in acts else "skipped"))
        report["items"].append(row)
        log(json.dumps(row, ensure_ascii=False)[:600])
    counts = {}
    for r in report["items"]:
        counts[r["action"]] = counts.get(r["action"], 0) + 1
    report["counts"] = counts
    log("CATALOG_INTAKE: " + json.dumps(counts, ensure_ascii=False) + (" (dry run)" if dry else ""))
    return 0 if counts.get("failed", 0) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
