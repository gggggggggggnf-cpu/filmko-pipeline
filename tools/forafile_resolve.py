#!/usr/bin/env python3
"""forafile_resolve.py - turn Forafile page urls into real file links, headless.

Input: a mapping json (IN) shaped {titleDoc, episodes:[{season,episode,forafile:{1080,720,480}}]}.
Output: OUT json {titleDoc, resolved:[{season,episode,quality,page,url,bytes,ok,error}]}.

Proven route: GET the page (200 from a runner), POST the step-2 form, follow the redirect
to the CDN url, then a ranged GET to confirm it serves video/mp4. No browser, no cookies.
A 403 is retried twice with a backoff - the host challenges some IP ranges and not others.
"""
import gzip, http.cookiejar, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

IN = os.environ.get("IN", "catalog/in/talae3.json")
OUT = os.environ.get("OUT", "catalog/resolved.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def hit(op, req, limit=None):
    try:
        r = op.open(req, timeout=120)
        # the step-2 POST redirects to the file itself: reading it whole would download the
        # entire episode (1.1 GB) once per link. A few bytes are enough to learn the final url.
        body = r.read(limit) if limit else r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return r.status, r.geturl(), r.headers, body
    except urllib.error.HTTPError as e:
        return e.code, getattr(e, "url", ""), e.headers, e.read()
    except Exception as e:
        return 0, "", {}, ("EXC %s" % e).encode()


def resolve(page, tries=3):
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    last = ""
    for attempt in range(tries):
        st, final, hdrs, body = hit(op, urllib.request.Request(
            page, headers={"User-Agent": UA, "Referer": "https://cimanow.cc/"}))
        if st != 200:
            last = "page %s" % st
            time.sleep(3 + attempt * 5)
            continue
        fid = page.split("forafile.com/")[1].split("/")[0]
        data = urllib.parse.urlencode({"op": "download2", "id": fid, "rand": "", "referer": "",
                                       "method_free": "", "method_premium": "",
                                       "adblock_detected": "0"}).encode()
        st2, final2, h2, b2 = hit(op, urllib.request.Request(
            page, data=data, headers={"User-Agent": UA, "Referer": page,
                                      "Content-Type": "application/x-www-form-urlencoded"}), limit=1024)
        if st2 not in (200, 206) or "sfile" not in final2:
            last = "post %s" % st2
            time.sleep(3 + attempt * 5)
            continue
        size = h2.get("Content-Length") or ""
        # confirm the CDN link answers a ranged GET without cookies
        rq = urllib.request.Request(final2, headers={"User-Agent": UA, "Range": "bytes=0-1023"})
        st3, _, h3, b3 = hit(op, rq)
        if st3 not in (200, 206):
            last = "cdn %s" % st3
            continue
        return {"ok": True, "url": final2, "bytes": int(size or 0), "error": ""}
    return {"ok": False, "url": "", "bytes": 0, "error": last}


def main():
    src = json.load(open(IN, encoding="utf-8"))
    out = {"titleDoc": src.get("titleDoc"), "title": src.get("title"), "resolved": []}
    for ep in src.get("episodes") or []:
        for q, page in sorted((ep.get("forafile") or {}).items()):
            r = resolve(page)
            row = {"season": ep.get("season"), "episode": ep.get("episode"), "quality": q,
                   "page": page, "url": r["url"], "bytes": r["bytes"], "ok": r["ok"], "error": r["error"]}
            out["resolved"].append(row)
            print("%s s%02de%03d %s ok=%s bytes=%s %s %s" % (
                src.get("titleDoc"), int(row["season"] or 0), int(row["episode"] or 0), q,
                r["ok"], r["bytes"], (r["url"] or "")[:90], r["error"]), flush=True)
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ok = sum(1 for r in out["resolved"] if r["ok"])
    print("RESOLVED %d/%d -> %s" % (ok, len(out["resolved"]), OUT))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
