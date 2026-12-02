#!/usr/bin/env python3
"""walk_probe.py - does headless Chromium on a GitHub runner get past Cloudflare and the gate?

One job, one runner, one walk. Prints STAGE lines so the log alone answers the question:
listing -> film page -> gate -> token -> download tab -> 1080p pill -> file url.
Nothing is written anywhere; this only reports.
"""
import os, sys, time
from playwright.sync_api import sync_playwright

CAT = os.environ.get("CAT_URL") or "https://cimanow.cc/category/افلام-عربية/"
FILM = os.environ.get("FILM_URL") or ""
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def log(*a):
    print(*a, flush=True)


def stage(name, ok, detail=""):
    log("STAGE %-10s %s %s" % (name, "ok" if ok else "FAIL", detail))


def find_button(pg, labels, secs=12):
    end = time.time() + secs
    while time.time() < end:
        for lab in labels:
            loc = pg.get_by_text(lab, exact=False)
            for i in range(min(loc.count(), 4)):
                el = loc.nth(i)
                try:
                    if el.is_visible():
                        return el
                except Exception:
                    pass
        pg.wait_for_timeout(1000)
    return None


def main():
    with sync_playwright() as p:
        headed = os.environ.get("HEADED", "1") == "1"
        br = p.chromium.launch(headless=not headed, args=[
            "--disable-blink-features=AutomationControlled", "--no-sandbox",
            "--disable-dev-shm-usage", "--lang=ar-EG"])
        ctx = br.new_context(user_agent=UA, viewport={"width": 1366, "height": 768},
                             locale="ar-EG", timezone_id="Africa/Cairo")
        ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")
        pg = ctx.new_page()

        film = FILM
        if not film:
            r = pg.goto(CAT, wait_until="domcontentloaded", timeout=90000)
            body = pg.content()
            stage("listing", r is not None and r.status == 200,
                  "status=%s bytes=%d cf=%s" % (r.status if r else 0, len(body),
                                                "challenge" if ("Just a moment" in body or "cf-challenge" in body) else "none"))
            if not r or r.status != 200:
                log("RESULT stop at listing"); return 1
            pg.wait_for_timeout(4000)
            links = pg.eval_on_selector_all("article a[href]", "e => e.map(x => x.href)")
            if not links:
                links = pg.eval_on_selector_all("a[href*='cimanow.cc']", "e => e.map(x => x.href)")
            log("cards=%d first=%s" % (len(links), links[:2]))
            if not links:
                log("RESULT stop: no listing cards"); return 1
            film = links[0]

        r = None
        for attempt in range(3):
            r = pg.goto(film, wait_until="domcontentloaded", timeout=90000)
            pg.wait_for_timeout(4000 + attempt * 4000)
            body = pg.content()
            challenged = ("Just a moment" in body) or ("cf-challenge" in body) or (r and r.status in (403, 503))
            log("attempt %d status=%s challenged=%s" % (attempt + 1, r.status if r else 0, challenged))
            if not challenged:
                break
        stage("film", bool(r) and not challenged, "status=%s headed=%s url=%s" % (r.status if r else 0, headed, pg.url[:80]))
        if challenged:
            log("RESULT cloudflare challenges this runner (headless + datacenter ip)"); return 2

        btn = find_button(pg, ["شاهد وحمل الان", "شاهد الحلقة"], 12)
        stage("watch", btn is not None, "film=%s" % film)
        if btn is None:
            log("RESULT stop at watch button"); return 3
        btn.click()
        pg.wait_for_timeout(6000)
        stage("gate-page", "freex2line" in pg.url or True, "url=%s" % pg.url[:90])

        gate = find_button(pg, ["مشاهدة وتحميل"], 26)
        stage("gate-btn", gate is not None, "url=%s" % pg.url[:90])
        if gate is None:
            log("RESULT stop at gate button"); return 4
        gate.click()
        pg.wait_for_timeout(5000)
        tok = "/watching/" in pg.url
        stage("token", tok, "url=%s" % pg.url[:120])
        if not tok:
            log("RESULT stop at token page"); return 5

        try:
            tab = find_button(pg, ["التحميل"], 10)
            if tab is not None:
                tab.click()
                pg.wait_for_timeout(3000)
            stage("dl-tab", tab is not None, "")
            pill = find_button(pg, ["1080p"], 12)
            stage("pill", pill is not None, "")
            if pill is None:
                log("RESULT stop at pill"); return 6
            pill.click()
            url = ""
            end = time.time() + 45
            while time.time() < end:
                pg.wait_for_timeout(4000)
                url = pg.evaluate("""() => { const a=[...document.querySelectorAll('a[href]')]
                    .map(x=>x.href).find(h=>/\\.mp4|jetloadcdn|vkuserphoto/i.test(h)); return a||''; }""")
                if url.startswith("http"):
                    break
            stage("file-url", url.startswith("http"), "host=%s" % (url.split("/")[2] if url.startswith("http") else ""))
            log("RESULT %s" % ("GOT URL " + url[:120] if url.startswith("http") else "no url (cooldown or blocked)"))
            return 0 if url.startswith("http") else 7
        finally:
            pass


if __name__ == "__main__":
    sys.exit(main())
