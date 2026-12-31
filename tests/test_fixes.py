"""Offline tests: python -m pytest tests"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_index as ci
import check_links as cl

T = "https://gymroute.com/"


def page(title, main, side=""):
    return ("<html><head><title>%s</title></head><body><nav>Home</nav><article>%s</article>"
            "<aside>%s</aside></body></html>" % (title, main, side))


SUSP = page("Gym Owner Guide for New Jersey", "<h1>This Account is Suspended</h1><p>Blog</p>", "word " * 400)
TOS = page("Running a Gym in Texas", "<h1>Running a Gym in Texas</h1><p>Account has been disabled due to a "
           "violation of Terms of Service. contact moderators</p>")


def test_suspended_pages_are_gone():
    for h in (SUSP, TOS):
        assert cl.analyse_html(h, "https://x.com/a", T)["result"] == "gone"
        assert cl.analyse_html(h, "https://x.com/a", "")["result"] == "gone"


def test_hidden_spam_links_do_not_hide_the_message():
    h = TOS.replace("</article>", "<a href='https://s.shop'>s.shop</a> " * 500 + "</article>")
    assert cl.analyse_html(h, "https://x.com/a", T)["result"] == "gone"


def test_real_articles_stay_live():
    body = "<p>" + "Members train every day at the gym. " * 60 + "If an account has been suspended, call us.</p>"
    for title in ("Why Your Account Was Suspended", "How to Fix Page Not Found Errors", "Gym Software Guide"):
        h = page(title, "<h1>%s</h1>%s" % (title, body))
        assert cl.dead_page_note(h) is None, title
        assert cl.analyse_html(h, "https://x.com/a", "")["result"] == "live"


def test_link_beats_dead_words():
    h = page("X", "<h1>Page not found</h1><a href='https://gymroute.com/'>GymRoute</a>")
    assert cl.analyse_html(h, "https://x.com/a", T)["result"] == "live"


def test_no_target_uses_brand_link():
    b = cl.brand_hosts("GymRoute", "")
    v = cl.analyse_html(page("P", "<a href='https://www.gymroute.com/x'>g</a>"), "https://x.com/a", "", brand=b)
    assert v["note"].startswith("Link found to your site")
    v = cl.analyse_html(page("P", "hello"), "https://x.com/a", "", brand=b)
    assert v["result"] == "live" and "no link to your site" in v["note"]


def test_login_and_private():
    h = "<html><head><title>Sign in - Start.me</title><link rel='canonical' href='https://start.me/users/sign_in'></head></html>"
    assert cl.landing_kind("https://start.me/p/x", "https://start.me/p/x", h) == "login"
    assert cl.landing_kind("https://x.com/a", "https://x.com/a", page("Sign in to your gym guide", "x")) is None
    for u in ("https://livepositively.com/dashboard/my-articles", "https://www.gurufocus.com/user/me",
              "https://www.appbrain.com/settings#profile", "https://myaccount.goodfirms.co/users/profile",
              "https://www.brownbook.net/my-profile/basic-info"):
        assert cl.is_private_url(u), u
        assert cl.check_link(u, T)["result"] == "manual"
    for u in ("https://ko-fi.com/gymroute", "https://x.com/blog/dashboard-design", "https://myanimelist.net/profile/gymroute"):
        assert not cl.is_private_url(u), u


class R:
    status_code = 200

    def __init__(self, text):
        self.text = text


def reader(monkeypatch, text):
    monkeypatch.setattr(cl.requests, "get", lambda *a, **k: R(text))
    return cl.reader_verdict("https://medium.com/x", T)


def test_reader(monkeypatch):
    assert reader(monkeypatch, "Title: Just a moment...\n\nMarkdown Content:\nPerforming security verification") is None
    v = reader(monkeypatch, "Title: Gym\n\nMarkdown Content:\n# This Account is Suspended\nBlog a b c d")
    assert v["result"] == "gone"
    v = reader(monkeypatch, "Title: Gym\n\nMarkdown Content:\n" + "word " * 300)
    assert v["result"] == "live"
    v = reader(monkeypatch, "Title: Gym\n\nMarkdown Content:\n[g](https://gymroute.com/) and more words here now")
    assert v["note"].startswith("Link found")


def test_metrics(monkeypatch):
    monkeypatch.setattr(cl, "fetch_dapa_metrics", lambda h, pause=0: {})
    monkeypatch.setattr(cl, "fetch_seoparadox_metrics",
                        lambda d: cl.parse_seoparadox_rows([["1", "gust.com", "75", "60", "0", "4"],
                                                            ["2", "gitbook.io", "85", "61", "0", "\u2014"],
                                                            ["3", "nil.com", "0", "0", "0", "0"]]))
    out = cl.fetch_metrics(["gust.com", "a.gitbook.io", "nil.com", "new.substack.com", "z.blogspot.com"],
                           known={"substack.com": {"da": 92, "spam": 1}, "blogspot.com": {"da": 1, "spam": 1}})
    assert out["gust.com"]["da"] == 75 and out["gust.com"]["spam"] == 4
    assert out["a.gitbook.io"]["da"] == 85 and out["a.gitbook.io"]["spam"] is None
    assert out["new.substack.com"]["da"] == 92
    assert "nil.com" not in out and "z.blogspot.com" not in out


class WS:
    title = "Backlinks"
    col_count = 30

    def __init__(self, rows):
        self.rows = rows

    def get_all_values(self):
        return self.rows


HDR = ["Date", "Project", "Backlink URL", "Target page", "Type", "Keyword / anchor", "DA", "SS (spam %)",
       "Link status", "Index status", "Last checked", "Auto check note", "Last index check", "Auto index note"]


def test_run_order_and_no_overwrite(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    def row(u, da, ss, last):
        return ["01-Dec-2026", "GymRoute", u, T, "Web 2.0", "k", da, ss, "Live", "Pending", last, "", "", ""]
    ws = WS([HDR, row("https://a.com/1", "10", "1", "2026-12-20"), row("https://b.com/1", "", "", "2026-12-10"),
             row("https://c.com/1", "", "7", "")])
    seen = []

    def checker(url, target, **k):
        seen.append(url)
        return {"result": "retry", "note": "The page could not be reached."}
    out = cl.run(ws, date(2026, 12, 28), dry_run=True, checker=checker, pause=0, second_pass_pause=0,
                 metrics_fetcher=lambda hs: {h: {"da": 50, "spam": 5} for h in hs})
    assert [u[8] for u in seen[:3]] == ["c", "b", "a"]
    da, ss = out["cols"]["da"], out["cols"]["ss"]
    got = {(r, c): v for r, c, v in out["status_cells"] if c in (da, ss)}
    assert got == {(3, da): 50, (3, ss): 5, (4, da): 50}  # filled cells untouched
    assert all(cl.STATUS_UNCONFIRMED_SENTENCE in v for r, c, v in out["raw_cells"])


def test_engine_probe():
    one = lambda u: ci.FOUND if "wikipedia" in u else ci.NOT_FOUND
    assert ci.probe_engines(one, lambda u: ci.ERROR) == {"bing": False, "ddg": False}
    assert ci.search_evidence("https://x.com/a") == (ci.ERROR, ci.ERROR)
    assert ci.probe_engines(lambda u: ci.FOUND, lambda u: ci.ERROR)["bing"]


def test_links_typed_without_https():
    assert cl.full_url("gymroute.flazio.online") == "https://gymroute.flazio.online"
    assert cl.full_url(" hotfrog.com/company/a/b/e ") == "https://hotfrog.com/company/a/b/e"
    for same in ("https://a.com/x", "http://a.com", "to be added", "pending", ""):
        assert cl.full_url(same) == same


def test_links_wrapped_by_google_docs_count():
    w = "https://www.google.com/url?q=https://gymroute.com/&amp;sa=D&amp;source=editors"
    h = page("Doc", "<p>text</p><a href='%s'>Gym</a>" % w)
    for target in (T, ""):
        got = cl.analyse_html(h, "https://docs.google.com/document/d/e/x/pub", target, brand={"gymroute.com"})
        assert got["result"] == "live" and "Link found" in got["note"]
    share = "https://www.facebook.com/sharer.php?u=https://gymroute.com/"
    assert cl.unwrap_redirect(share, "x.com") == share


def test_moz_api_only_with_a_token_and_only_for_missing_da(monkeypatch):
    monkeypatch.delenv("MOZ_API_TOKEN", raising=False)
    assert cl.fetch_moz_api_metrics(["a.com"]) == {}
    asked = []

    class Res:
        def __init__(self, code, body):
            self.status_code, self._b = code, body

        def json(self):
            return self._b

    def post(url, json=None, headers=None, timeout=None):
        q = json["params"]["data"]["site_query"]
        asked.append((q["query"], q["scope"]))
        if q["query"] == "stop.com":
            return Res(429, {"error": {"status": 429}})
        return Res(200, {"result": {"site_metrics": {"domain_authority": 41, "spam_score": -1 if q["query"] == "n.com" else 3}}})

    got = cl.fetch_moz_api_metrics(["a.com", "x.blogspot.com", "n.com", "stop.com", "z.com"], token="t", pause=0, post=post)
    assert asked == [("a.com", "domain"), ("x.blogspot.com", "subdomain"), ("n.com", "domain"), ("stop.com", "domain")]
    assert got["a.com"] == {"da": 41, "spam": 3, "ok": True} and got["n.com"]["spam"] is None and "z.com" not in got
