import requests, re
from bs4 import BeautifulSoup
import check_index as ci
def show(tag, html):
    soup=BeautifulSoup(html,"html.parser")
    ls=[ci._bing_target(a.get("href","")) for a in soup.select("li.b_algo h2 a")]
    t=soup.title.get_text() if soup.title else ""
    print("DIAG",tag,"title=%r n=%d"%(t[:60],len(ls)),[l[:70] for l in ls[:4]], "captcha" in html.lower())
U=list(ci.CANARIES)+["https://dev.to/gymroute303/a-gym-where-women-feel-safe-to-train-19bj","https://writeupcafe.com/author/gymroute30"]
def main():
    qs=[]
    for u in U:
        qs+= [u, "url:"+u, "site:"+re.sub(r"^https?://(www[.])?","",u)]
    for q in qs:
        try: r=requests.get("https://www.bing.com/search",params={"q":q},headers=ci.HEADERS,timeout=20); show("req %s %s"%(r.status_code,q[:60]),r.text)
        except Exception as e: print("DIAG",e)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True); pg=b.new_context(locale="en-US").new_page()
        for q in qs:
            try:
                pg.goto("https://www.bing.com/search?q="+requests.utils.quote(q),wait_until="domcontentloaded",timeout=30000); pg.wait_for_timeout(2500); show("web "+q[:60],pg.content())
            except Exception as e: print("DIAG",e)
        b.close()
