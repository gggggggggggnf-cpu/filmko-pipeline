#!/usr/bin/env python3
"""list_page.py - one listing page of cimanow -> JSON cards.

Env: SECTION (ar_movie|fo_movie|ar_series|fo_series), PAGE (int), OUT (file).
The listing loads client-side and cimanow.cc 403s plain HTTP, so this uses a
headless Chromium (which passed the listing page in the probe) and reads the DOM.
"""
import json, os, sys, time
from playwright.sync_api import sync_playwright

CATS = {
    "ar_movie": "https://cimanow.cc/category/افلام-عربية/",
    "fo_movie": "https://cimanow.cc/category/افلام-اجنبية/",
    "ar_series": "https://cimanow.cc/category/مسلسلات-عربية/",
    "fo_series": "https://cimanow.cc/category/مسلسلات-اجنبية/",
}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
EXTRACT = """() => {
  const out = [];
  for (const a of document.querySelectorAll('article a[href]')) {
    const img = a.querySelector('img');
    const t = (a.innerText || '').trim();
    const ribbon = (a.querySelector('[aria-label]') || {}).getAttribute
      ? a.querySelector('[aria-label]').getAttribute('aria-label') : '';
    out.push({url: a.href, name: (img && img.alt || t || '').trim(),
              text: t.slice(0, 200), ribbon: ribbon || '',
              poster: (img && img.src) || ''});
  }
  return out;
}"""


def main():
    section = os.environ.get("SECTION", "")
    page = int(os.environ.get("PAGE", "1"))
    out = os.environ.get("OUT", "chunk.json")
    cat = CATS.get(section)
    if not cat:
        print("bad SECTION", section); return 2
    url = cat if page <= 1 else cat.rstrip("/") + "/page/%d/" % page
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = br.new_context(user_agent=UA, viewport={"width": 1366, "height": 900}, locale="ar-EG")
        pg = ctx.new_page()
        r = pg.goto(url, wait_until="domcontentloaded", timeout=90000)
        pg.wait_for_timeout(4500)
        cards = pg.evaluate(EXTRACT)
        status = r.status if r else 0
        body = pg.content()
        if status != 200 or ("Just a moment" in body):
            print("PAGE %s %d status=%s challenged=%s" % (section, page, status, status != 200))
            json.dump({"section": section, "page": page, "status": status, "cards": []}, open(out, "w"), ensure_ascii=False)
            return 0
        seen, uniq = set(), []
        for c in cards:
            u = c["url"].split("#")[0]
            if not u or u in seen or "/category/" in u:
                continue
            seen.add(u)
            c["url"] = u
            c["section"] = section
            uniq.append(c)
        json.dump({"section": section, "page": page, "status": status, "url": url, "cards": uniq},
                  open(out, "w"), ensure_ascii=False, indent=1)
        print("PAGE %s %d status=%s cards=%d" % (section, page, status, len(uniq)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
