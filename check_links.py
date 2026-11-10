#!/usr/bin/env python3
"""
SEO Link Checker, phase 1: live / 404.

Reads the "Backlinks" tab of the SEO Report Workbook, checks every link that is
due (never checked, or last checked 7 or more days ago) and writes the result back.

Rules
- Page opens (HTTP 2xx) AND has a clickable link to the target page -> Link status = Live
  itself - the same page the sheet names, not just the same site. A
  link to a different page of the target's site does not count; when a
  page carries such a link, the note says where its link really goes.
- Page content was obtained (fetched, rendered, read through the
  reader service, or a PDF that was downloaded and read) but the
  target link is not on it (owner's rule, 2026-11-03)               -> Link status = Live
  with the same explanatory note as before: the page itself is live,
  so the row takes part in the index checks like any other Live row
  (the Live -> Index Pending pairing below applies). Only a page no
  method could see at all stays without a status, note only.
- HTTP 404 or 410                                                    -> Link status = 404
                                                                        Index status = Non-indexed
- 404 link that is Live again and Index status is Non-indexed         -> Index status = Pending
- A row that is Live (newly, or kept Live on a re-check) with an empty
  Index status gets Index status = Pending in the same write, so its
  index rounds have a status to start from - except Social Bookmarking
  (indexing is off for that type), a row whose own check already set
  the Index status (a comment link decides Indexed / Non-indexed
  itself), and a PDF file the site forbids indexing (the phase 2 gate
  gives such a file no Index status at all, only its skip note).
- A page that blocks the plain fetch (401/403/451) or whose link cannot be
  confirmed in the plain HTML is retried once in a real Chromium browser
  (Playwright), and after that once through a public reader service. If a
  method did obtain the page's content, the page-alive rule above decides
  (Live with the explanatory note when the link is missing). The verdict
  stays manual only when no method could see the page at all - a page
  that was never seen is never guessed Live. A bot-check / challenge
  page is never solved or bypassed; it just means the verdict stays
  manual.
- Rows whose last verdict was unconfirmed (the Auto check note says
  "Manual check" or "Check by hand") are due again on EVERY run until they
  get a confirmed verdict (Live or 404). Confirmed rows keep the 7-day rule.
- Anything else (timeout, a PDF that could not be read ...)          -> status is NOT changed,
                                                                        a note is written in "Auto check note"
- Rows with status Pitched or Rejected, or without a URL, are skipped.
  A Pitched row has no live placement to check yet - the pitch has been
  sent and nobody can see a link anywhere - so it joins the checks only
  when its status changes.
- Type = Forum rows carry the link inside the owner's own comment on
  someone else's post, so the page being live is not enough: a Forum row
  is Live only when the link is found inside a comment / reply area of
  the page. A live page whose comment link cannot be found is never
  marked 404 by this phase; it stays manual for a closer look (the
  comment may sit on another page of the thread, or load late).
- The run is daily, so a row entered today is first checked within
  24 hours; the whole Backlinks tab is covered, not a fixed list.
- Domain metrics (owner's instruction, 2026-11-02): in the SAME run, every
  row this phase checks also gets its DA and Spam Score refreshed from
  free checker sources (see fetch_metrics - a rotation over the sources
  that reproduce Moz's own numbers, no account, no key) and written into
  the sheet's existing DA and SS columns as plain numbers. All of the
  run's hosts are attempted; each source has its own per-run cap and a
  limited source is left alone for the rest of the run, not hammered. A host the source cannot answer
  for (free limit, error) keeps whatever values the sheet already has - a
  metric cell is only ever written with a real, plausible value (0-100),
  never a guess. A row whose DA or SS cell is still empty is retried on
  EVERY run until it is filled, even when its live check is not due; the
  empty-cell hosts are attempted first, so if the source's free quota runs
  out mid-run the pending debt was served before any refresh.
  This makes DA and SS the seventh and eighth columns this script writes;
  every other field rule is unchanged.
- Indexed links are never re-checked for indexing here (indexing is phase 2).
- Each run's outcome is also saved to report_data.json for the PDF report
  (see send_report.py).

Run:  python check_links.py            (normal, respects the 7-day rule)
      python check_links.py --force    (check every link now)
      python check_links.py --dry-run  (show what would change, write nothing)
      FORCE=true / DRY_RUN=true environment variables do the same as the flags
      (the GitHub Actions workflow passes its inputs this way).
"""
import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, timezone
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
}
BLOCKED_CODES = (401, 403, 451)
BROWSER_FALLBACK = os.environ.get("BROWSER_FALLBACK", "1").lower() not in ("0", "false", "no")
TIMEOUT = 20
RETRY_CODES = {429, 500, 502, 503, 504}
TAB_NAME = os.environ.get("SHEET_TAB", "Backlinks")


# --------------------------------------------------------------------------
# URL helpers
# --------------------------------------------------------------------------
def host_of(url):
    """Host of an absolute http(s) URL without 'www.', or '' if it is not a web link."""
    p = urlparse((url or "").strip())
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    host = p.netloc.lower().split("@")[-1].split(":")[0]
    return host[4:] if host.startswith("www.") else host


_REDIRECT_PARAMS = ("url", "u", "target", "redirect", "redirect_url", "to",
                    "dest", "destination", "out", "external")
_MD_LINK = re.compile(r"\]\(\s*(https?://[^\s)]+)", re.IGNORECASE)


def unwrap_redirect(url, base_host):
    """Resolve a same-origin redirect wrapper to the URL it lands on.

    Some sites (pads, wikis) route their own outbound links through a
    wrapper on their own host, e.g. https://pad.example/redirect?url=
    https%3A%2F%2Ftarget.example%2F - the href then points at the pad's
    host, and a plain host comparison misses a link that really lands
    on the target. Only a wrapper on the SAME host as the page itself
    is unwrapped, and only when one of the usual redirect parameters
    carries an absolute http(s) URL; cross-host URLs that merely carry
    the target as data (share buttons) are left untouched.
    """
    try:
        p = urlparse(url or "")
    except Exception:
        return url
    if not base_host or host_of(url) != base_host or not p.query:
        return url
    for part in p.query.split("&"):
        name, _, value = part.partition("=")
        if name.strip().lower() not in _REDIRECT_PARAMS or not value:
            continue
        v = value
        for _ in range(2):
            if v.lower().startswith(("http://", "https://")):
                return v
            try:
                v = unquote(v)
            except Exception:
                break
        if v.lower().startswith(("http://", "https://")):
            return v
    return url


def target_host(target):
    t = (target or "").strip()
    if t and "://" not in t:
        t = "https://" + t
    return host_of(t)


def _url_path(url):
    """The path a URL names, for page comparison: an empty path counts
    as '/', and one trailing slash is folded ('/x/' == '/x'). Case is
    kept - paths are case-sensitive. The query string and the fragment
    play no part: platforms append ?ref= / utm parameters to the
    correct page's links, and that is still a link to the page."""
    try:
        p = urlparse((url or "").strip())
    except Exception:
        return ""
    path = p.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    return path


def target_parts(target):
    """(host, path) of the sheet's Target page, or None when the target
    cannot be read as a URL or a bare host. A bare host (no scheme)
    names the site's home page."""
    t = (target or "").strip()
    if not t:
        return None
    if "://" not in t:
        t = "https://" + t
    host = host_of(t)
    if not host:
        return None
    return host, _url_path(t)


def _is_target_link(absolute_url, want):
    """Whether an absolute URL IS the target page itself: the same host
    and the same path (the comparison target_parts defines). A link to
    a different page of the same site is not the backlink."""
    if not want:
        return False
    return host_of(absolute_url) == want[0] and _url_path(absolute_url) == want[1]


def _mismatch_url(absolute_url, want):
    """The URL itself when it links to the target's domain but to a
    DIFFERENT page (same host, different path) - the example a
    not-found note names - and None otherwise."""
    if not want:
        return None
    if host_of(absolute_url) == want[0] and _url_path(absolute_url) != want[1]:
        return absolute_url
    return None


def mismatch_sentence(found_url, target):
    """What a not-found note adds when the page links to the target's
    domain but to a different page: both addresses are named, so the
    fix (the link on the page, or the target page in the sheet) is
    obvious. The same wording the browser extension writes."""
    return ("The page does link to your site, but to a different page: %s. "
            "The target page in the sheet is %s. Fix the link on the page, "
            "or fix the target page in the sheet."
            % (found_url, (target or "").strip()))


# --------------------------------------------------------------------------
# Checking one link
# --------------------------------------------------------------------------
def fetch(url):
    last = None
    for attempt in range(3):
        try:
            r = requests.get(
                url,
                headers=HEADERS,
                timeout=TIMEOUT,
                allow_redirects=True,
            )
            if r.status_code in RETRY_CODES and attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            return r, None
        except requests.exceptions.RequestException as e:
            last = e
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
    return None, last


def alternate_url(url):
    """The same page with the host's www. form flipped (www.x <-> x), or None.

    Some sites block or serve differently on one host form only, so a blocked
    page gets one retry on the other form before it is called 'manual'.
    """
    p = urlparse((url or "").strip())
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    host = p.netloc
    if host.lower().startswith("www."):
        flipped = host[4:]
    else:
        flipped = "www." + host
    if not flipped or flipped == host:
        return None
    return p._replace(netloc=flipped).geturl()


_A_TAG = re.compile(r"<a\b[^>]*>", re.IGNORECASE | re.DOTALL)
_HREF = re.compile(r"""href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE)
_REL = re.compile(r"""rel\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.IGNORECASE)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_SCRIPT_STYLE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


def _attr(tag, pattern):
    m = pattern.search(tag)
    if not m:
        return ""
    return next((g for g in m.groups() if g is not None), "")


def find_target_link(html, base_url, want):
    """Raw-HTML fallback search for a real <a href> pointing at the
    target page itself (want = target_parts of the sheet's target:
    same host AND same path - a link to a different page of the same
    site does not count).

    BeautifulSoup misses anchors in badly malformed markup; this scans the raw
    page instead. HTML comments and script/style blocks are stripped first, so
    a commented-out or scripted example link does not count.
    Returns (found, nofollow).
    """
    text = _SCRIPT_STYLE.sub(" ", _COMMENT.sub(" ", html or ""))
    base_host = host_of(base_url)
    for m in _A_TAG.finditer(text):
        tag = m.group(0)
        href = _attr(tag, _HREF)
        if not href:
            continue
        if _is_target_link(unwrap_redirect(urljoin(base_url, href.strip()), base_host), want):
            return True, "nofollow" in _attr(tag, _REL).lower()
    # Pad/wiki pages (HedgeDoc and friends) serve their raw Markdown in
    # the static HTML; the browser renders [text](url) into the real
    # anchor, so a Markdown link to the target page in the page source
    # is the link. (Verified live 2026-11-03 on two pad rows the
    # browser had already confirmed.)
    for m in _MD_LINK.finditer(text):
        if _is_target_link(m.group(1), want):
            return True, False
    return False, False


def page_meta(html):
    """Small page facts for the log line: the <title> text, whether the meta
    robots tag says noindex, and the canonical URL. Log only - none of this
    is written to the sheet."""
    out = {"title": "", "noindex": False, "canonical": ""}
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        return out
    if soup.title and soup.title.string:
        out["title"] = " ".join(soup.title.string.split())
    for tag in soup.find_all("meta"):
        if (tag.get("name") or "").lower() == "robots":
            if "noindex" in (tag.get("content") or "").lower():
                out["noindex"] = True
    link = soup.find("link", rel=lambda v: v and "canonical" in v)
    if link is not None and link.get("href"):
        out["canonical"] = link["href"].strip()
    return out


def analyse_html(html, final_url, target, via_browser=False):
    """Look for a clickable link to the target page itself in this HTML.

    A link counts only when it points at the target page - same host
    and same path; a link to a different page of the same site is not
    the backlink. Returns a 'live' verdict dict (with title / noindex
    / canonical facts attached for the log), a 'gone' verdict when the
    page is the site's own "404 not found" error page served with a
    200, or None when no such link can be confirmed.
    """
    meta = page_meta(html)
    want = target_parts(target)
    if not want:
        return dict({"result": "live", "note": "Page opens. No target page is set, so the link itself was not checked."}, **meta)
    suffix = " (checked in a real browser)" if via_browser else ""

    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=True):
        absolute = unwrap_redirect(urljoin(final_url, a["href"].strip()), host_of(final_url))
        if _is_target_link(absolute, want):
            rel = a.get("rel") or []
            rel = " ".join(rel) if isinstance(rel, list) else str(rel)
            note = "Link found" + (" (nofollow)" if "nofollow" in rel.lower() else "") + suffix + "."
            return dict({"result": "live", "note": note}, **meta)

    found, nofollow = find_target_link(html, final_url, want)
    if found:
        return dict({"result": "live", "note": "Link found" + (" (nofollow)" if nofollow else "") + suffix + "."}, **meta)
    title = (meta.get("title") or "").lower()
    if "404" in title and ("not found" in title or "page not found" in title):
        # Soft 404: the server answered 200, but the page is the site's
        # own error page - its title says so plainly. The link search
        # above has already run, so a page that does link to the target
        # still returns live.
        return dict({"result": "gone", "note": "The page is gone (404)."}, **meta)
    return None


def find_mismatch_link(html, base_url, target):
    """The first link on a page that points at the target's domain but
    to a DIFFERENT page than the sheet's target - the example a
    not-found note names, so the owner can see where the page's link
    really goes. The page is read the same ways analyse_html reads it
    (anchors, raw-HTML anchors, Markdown links in the source), with
    redirect wrappers unwrapped. None when the page carries no such
    link."""
    want = target_parts(target)
    if not want:
        return None
    base_host = host_of(base_url)
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        soup = None
    if soup is not None:
        for a in soup.find_all("a", href=True):
            m = _mismatch_url(unwrap_redirect(urljoin(base_url, a["href"].strip()), base_host), want)
            if m:
                return m
    text = _SCRIPT_STYLE.sub(" ", _COMMENT.sub(" ", html or ""))
    for tag in _A_TAG.finditer(text):
        href = _attr(tag.group(0), _HREF)
        if not href:
            continue
        m = _mismatch_url(unwrap_redirect(urljoin(base_url, href.strip()), base_host), want)
        if m:
            return m
    for md in _MD_LINK.finditer(text):
        m = _mismatch_url(md.group(1), want)
        if m:
            return m
    return None


# --------------------------------------------------------------------------
# Wrong landings (owner's rule, 2026-11-10): a backlink URL that opens
# the site's home page, a login page, or a different page entirely is
# checked once more through a DIFFERENT way of opening it before
# anything is decided - one suspicious landing never settles a row.
# --------------------------------------------------------------------------
_LOGIN_PATHS = ("/login", "/signin", "/sign-in", "/log-in", "/login.php",
                "/signin.php", "/wp-login.php", "/account/login",
                "/user/login", "/auth/login")
_PASSWORD_INPUT = re.compile(r"""<input\b[^>]*type\s*=\s*["']?password""", re.IGNORECASE)


def _looks_like_login_page(html):
    """The landed page is clearly a login form: it asks for a password
    and its title talks about logging or signing in."""
    if not html or not _PASSWORD_INPUT.search(html):
        return False
    title = (page_meta(html).get("title") or "").lower()
    return "log in" in title or "login" in title or "sign in" in title


def landing_kind(requested_url, final_url, html=None):
    """How opening a backlink URL landed, compared with the URL itself.

    None when it landed on the requested page - the www. and bare-host
    forms, http and https, and one trailing slash all fold, the same
    folds the link matcher uses. 'home' when it landed on the site's
    home page instead, 'login' when it landed on a login page, and
    'other' when it landed on any other different page. A target link
    found on a home or login landing never counts as the backlink:
    those pages carry sitewide navigation and footer links, not the
    backlink page."""
    req = (host_of(requested_url), _url_path(requested_url))
    fin = (host_of(final_url), _url_path(final_url))
    if not fin[0] or req == fin:
        return None
    if fin[0] == req[0] and fin[1] == "/" and req[1] != "/":
        return "home"
    low = fin[1].lower()
    if any(low == p or low.endswith(p) for p in _LOGIN_PATHS):
        return "login"
    if _looks_like_login_page(html):
        return "login"
    return "other"


def _landing_desc(kind, final_url):
    if kind == "home":
        return "the site's home page"
    if kind == "login":
        return "a login page"
    return "a different page (%s)" % (final_url or "").strip()


def _redirect_404_note(kind1, final1, kind2, final2):
    """The note for a row two checks in two different ways could not
    bring to its backlink page: what was seen, plainly, and that it
    was checked twice before the 404 was marked."""
    if kind1 == kind2:
        return ("The link opens %s instead of the backlink page. It was checked "
                "twice, in two different ways, and landed there both times, so "
                "the row is marked 404: the backlink page is not there."
                % _landing_desc(kind2, final2))
    return ("The link does not open the backlink page: one check landed on %s, "
            "the other on %s. It was checked twice, in two different ways, so "
            "the row is marked 404: the backlink page is not there."
            % (_landing_desc(kind1, final1), _landing_desc(kind2, final2)))


def _judge_page(html, final_url, target, forum=False, community=False, via_browser=False):
    """The first-pass judgement of one read page, the same ways the
    ladder judges a page it opened directly: a Forum row needs its
    link inside a comment, a Community row settles on a comment link
    or a normal link, and any other row on a normal link. A verdict
    dict, or None when this page alone settles nothing."""
    if forum:
        return forum_verdict_from_html(html, final_url, target, via_browser=via_browser)
    if community:
        cv = forum_verdict_from_html(html, final_url, target, via_browser=via_browser)
        if cv is not None and cv["result"] == "live":
            return cv
        return analyse_html(html, final_url, target, via_browser=via_browser)
    return analyse_html(html, final_url, target, via_browser=via_browser)


def _fetch_second_look(url):
    """The plain-fetch look at a page, in the (status, final_url, html)
    shape the browser look returns, with the usual retry on the other
    host form when the site blocks the first form. A look that does
    not produce a readable web page gives an empty html - it confirms
    nothing either way. (None, '', '') when the fetch failed outright."""
    r, _err = fetch(url)
    if r is None:
        return None, "", ""
    if r.status_code in BLOCKED_CODES:
        alt = alternate_url(url)
        if alt:
            r2, _e2 = fetch(alt)
            if r2 is not None and r2.status_code not in BLOCKED_CODES:
                r = r2
    ctype = r.headers.get("Content-Type", "").lower()
    html = r.text or ""
    if "html" not in ctype and "xml" not in ctype:
        html = ""
    return r.status_code, r.url, html


def _moved_verdict(verdict, final_url):
    """A found-link verdict from a page that has moved: the note says
    the page now lives at a new address."""
    moved = dict(verdict)
    moved["note"] = (verdict["note"] + " The page has moved to a new address: %s."
                     % (final_url or "").strip())
    return moved


def redirect_gate(url, target, html, final_url, via_browser, forum=False, community=False):
    """The wrong-landing rule for one opened backlink page.

    Returns:
      None - the page landed where it should, or the second look
             could not be completed and the first landing was only a
             different page (a page whose content the caller's usual
             ladder may still judge): the caller carries on as usual.
      a verdict dict - the rule settles the row: a moved-page Live, a
             404 after two wrong landings, the second look's own real
             404, or a Manual check when a home / login landing could
             not be confirmed by a second look either way (the row
             then stays in the browser extension's queue, and is never
             judged from the wrong page).
      ("page", html, final_url, via_browser) - the second look reached
             the backlink page itself: the caller judges THAT page
             with its normal analysis. Two looks that disagree never
             mark a row 404 - the real page's own outcome decides.
    """
    kind = landing_kind(url, final_url, html)
    if kind is None:
        return None
    if kind == "other":
        # A page that moved and still carries the target link is a
        # normal found link - the note just says the page has moved.
        first = _judge_page(html, final_url, target, forum=forum,
                            community=community, via_browser=via_browser)
        if first is not None and first["result"] == "live":
            return _moved_verdict(first, final_url)
    # Second look, through the other way of opening the page.
    if via_browser:
        status2, final2, html2 = _fetch_second_look(url)
        via2 = False
    else:
        status2, final2, html2 = fetch_with_browser(url)
        via2 = True
    if status2 in (404, 410):
        if via2:
            return {"result": "gone",
                    "note": "The page is gone (%d) (checked in a real browser)." % status2}
        return {"result": "gone", "note": "The page is gone (%d)." % status2}
    if (status2 is None or status2 == -1 or status2 in BLOCKED_CODES
            or status2 == 429 or status2 >= 500
            or not (200 <= status2 < 300) or not html2):
        if kind in ("home", "login"):
            return {
                "result": "manual",
                "note": "The link opens %s instead of the backlink page, and a second "
                        "check in a different way could not be completed. Manual check: "
                        "it will be retried automatically." % _landing_desc(kind, final_url),
            }
        return None
    kind2 = landing_kind(url, final2, html2)
    if kind2 is None:
        return ("page", html2, final2, via2)
    if kind2 == "other":
        second = _judge_page(html2, final2, target, forum=forum,
                             community=community, via_browser=via2)
        if second is not None and second["result"] == "live":
            return _moved_verdict(second, final2)
        if second is not None and second["result"] == "gone":
            # The page it lands on is the site's own error page.
            return second
    # The second look landed wrong as well: the home page, a login
    # page, or a different page that does not carry the target link.
    return {"result": "gone",
            "note": _redirect_404_note(kind, final_url, kind2, final2)}


def _proxy_config():
    """Proxy settings from the standard environment variables, in the shape
    Playwright wants - or None for a direct connection. (The plain requests
    fetch honours these variables by itself; Chromium needs them passed in.)
    """
    raw = ""
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        raw = os.environ.get(name, "").strip()
        if raw:
            break
    if not raw:
        return None
    p = urlparse(raw)
    if not p.hostname:
        return None
    server = "%s://%s" % (p.scheme or "http", p.hostname)
    if p.port:
        server += ":%d" % p.port
    cfg = {"server": server}
    if p.username:
        cfg["username"] = unquote(p.username)
    if p.password:
        cfg["password"] = unquote(p.password)
    return cfg


def fetch_with_browser(url):
    """Open the page in a real Chromium browser (Playwright).

    Returns (status, final_url, html). status is None when no browser is
    available or the page could not be opened at all, and -1 when the site
    answered with a bot-check / challenge page - a challenge is never
    'solved' or bypassed here, it just means the verdict stays manual.
    """
    if not BROWSER_FALLBACK:
        return None, "", ""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None, "", ""
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                ctx_kwargs = {"user_agent": UA, "locale": "en-US"}
                proxy = _proxy_config()
                if proxy:
                    ctx_kwargs["proxy"] = proxy
                ctx = browser.new_context(**ctx_kwargs)
                page = ctx.new_page()
                resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
                html = page.content()
                final = page.url
                status = resp.status if resp is not None else 200
            finally:
                browser.close()
    except Exception:
        return None, "", ""
    low = html.lower()
    if "cdn-cgi/challenge" in low or ("just a moment" in low and "cloudflare" in low):
        return -1, final, html
    return status, final, html


_COMMENT_HINT = re.compile(r"comment|repl(y|ies)|discussion", re.IGNORECASE)
_POST_ID = re.compile(r"^(post|message|p)[-_]?(\d+)$", re.IGNORECASE)


def _class_id_text(el):
    parts = []
    cls = el.get("class") or []
    parts.extend(cls if isinstance(cls, list) else [str(cls)])
    if el.get("id"):
        parts.append(str(el.get("id")))
    return " ".join(parts)


def _post_elements(soup):
    """Elements that look like one post/message of a thread: a class token
    'post' or 'message', or an id like post-123 / message_45 / p678."""
    out = []
    for el in soup.find_all(True):
        tokens = _class_id_text(el).split()
        if any(t.lower() in ("post", "message") for t in tokens):
            out.append(el)
        elif el.get("id") and _POST_ID.match(str(el.get("id"))):
            out.append(el)
    return out


def _inside(el, ancestor):
    node = el
    while node is not None:
        if node is ancestor:
            return True
        node = node.parent
    return False


def _in_comment_area(anchor, posts, first_post):
    """Whether this anchor sits inside a comment / reply area:
    - an ancestor whose class or id mentions comments, replies or a
      discussion, or that carries itemprop="comment", or
    - a post element that is not the thread's first post (the first post
      is the article itself; every later post is somebody's reply)."""
    node = anchor
    for _ in range(12):
        node = node.parent if node is not None else None
        if node is None or not getattr(node, "name", None):
            break
        if _COMMENT_HINT.search(_class_id_text(node)):
            return True
        if (node.get("itemprop") or "") == "comment":
            return True
    if first_post is not None:
        for post in posts:
            if post is not first_post and _inside(anchor, post):
                return True
    return False


def forum_scan(html, base_url, target):
    """Scan a forum page for the target link. Returns
    (comment_found, link_found, nofollow): whether a target link sits
    inside a comment / reply area, whether a target link appears
    anywhere on the page at all, and whether the comment link (or the
    first target link) is nofollow. This proves the link is in the
    comments area; it cannot prove which comment author wrote it.
    As everywhere else, a link counts only when it points at the
    target page itself (same host and same path) - a link to a
    different page of the same site is not the backlink."""
    want = target_parts(target)
    if not want:
        return False, False, False
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        return False, False, False
    posts = _post_elements(soup)
    first_post = posts[0] if posts else None
    link_found = False
    plain_nofollow = False
    for a in soup.find_all("a", href=True):
        if not _is_target_link(urljoin(base_url, a["href"].strip()), want):
            continue
        rel = a.get("rel") or []
        rel = " ".join(rel) if isinstance(rel, list) else str(rel)
        nofollow = "nofollow" in rel.lower()
        if not link_found:
            plain_nofollow = nofollow
        link_found = True
        if _in_comment_area(a, posts, first_post):
            return True, True, nofollow
    return False, link_found, plain_nofollow


_URL_IN_TEXT = re.compile(r"https?://[^\s\)\]\"'<>|]+|www\.[^\s\)\]\"'<>|]+")


def norm_words(text):
    """Text reduced to its bare words: links removed, punctuation and
    case folded, whitespace single-spaced. Two copies of the same
    comment - one pasted into the sheet, one rendered on a site - meet
    here even when their formatting differs completely."""
    text = _URL_IN_TEXT.sub(" ", str(text or ""))
    text = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def comment_key(target_text):
    """The searchable form of the owner's pasted comment (its internal
    link deliberately stripped - the link is judged only after the
    comment itself has been found). '' when too little text remains to
    identify a comment by."""
    key = norm_words(target_text)
    return key if len(key) >= 10 else ""


def _key_variants(key):
    variants = [key]
    if len(key) > 120:
        variants.append(key[:120])
    if len(key) > 60:
        variants.append(key[:60])
    return variants


def brand_hosts(project, text):
    """The domains that count as the owner's link: the brand's own
    domain (from the Project name) plus any domain written in the
    pasted comment itself."""
    hosts = set()
    p = (project or "").lower()
    if "premium" in p:
        hosts.add("premiumcustomshippingboxes.com")
    if "xcentric" in p:
        hosts.add("xcentricservices.com")
    for m in _URL_IN_TEXT.finditer(text or ""):
        h = host_of(m.group(0))
        if h:
            hosts.add(h)
    return hosts


def find_comment_by_text(html, base_url, key, hosts):
    """Locate the owner's comment by its words. Returns
    (found, link_found, nofollow): the smallest page element whose
    words contain the comment, and whether that element holds a link
    to one of the owner's hosts."""
    if not key:
        return False, False, False
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        return False, False, False
    variants = _key_variants(key)
    best, best_len = None, None
    for el in soup.find_all(True):
        if el.name in ("script", "style", "a", "span", "b", "i", "em",
                       "strong", "u", "small", "sub", "sup"):
            continue
        raw = el.get_text(" ")
        if len(raw) > len(key) * 8 + 600:
            continue
        txt = norm_words(raw)
        if any(v in txt for v in variants):
            if best_len is None or len(txt) < best_len:
                best, best_len = el, len(txt)
    if best is None:
        return False, False, False
    for a in best.find_all("a", href=True):
        if host_of(urljoin(base_url, a["href"].strip())) in hosts:
            rel = a.get("rel") or []
            rel = " ".join(rel) if isinstance(rel, list) else str(rel)
            return True, True, "nofollow" in rel.lower()
    return True, False, False


def next_page_url(html, base_url, visited):
    """The thread's next-page link (rel=next, or a link whose text is
    Next / » / ›), as an absolute URL not yet visited - or None."""
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        return None
    for a in soup.find_all("a", href=True):
        rel = a.get("rel") or []
        rel = " ".join(rel) if isinstance(rel, list) else str(rel)
        label = norm_words(a.get_text(" "))
        if "next" in rel.lower() or label in ("next", "next page", "›", "»", "older", "older posts"):
            u = urljoin(base_url, a["href"].strip())
            if u not in visited and host_of(u) == host_of(base_url):
                return u
    return None


def comment_search(url, key, hosts, max_pages=10):
    """Walk the thread page by page (following next-page links) until
    the owner's comment is found. Returns (found, link_found, nofollow,
    pages_seen), or None when no page could be fetched at all.

    The walk reads fetched HTML first. When that does not find the
    comment, one browser pass runs (comment_browser_search): threads
    whose replies only appear in a real browser - JavaScript rendering,
    infinite scroll - get their chance before the comment counts as
    missing. A browser pass that cannot load any page changes nothing:
    the fetched walk's result stands exactly as it was."""
    visited = set()
    current = url
    seen_any = False
    for _ in range(max_pages):
        if not current or current in visited:
            break
        visited.add(current)
        r, _err = fetch(current)
        if r is None or r.status_code != 200 or "html" not in r.headers.get("Content-Type", "").lower():
            break
        seen_any = True
        found, link, nf = find_comment_by_text(r.text, r.url or current, key, hosts)
        if found:
            return True, link, nf, len(visited)
        current = next_page_url(r.text, r.url or current, visited)
    result = (False, False, False, len(visited)) if seen_any else None
    browser_result = comment_browser_search(url, key, hosts, max_pages)
    if browser_result is None:
        return result
    if browser_result[0] or result is None:
        return browser_result
    return False, False, False, max(result[3], browser_result[3])


_HEIGHT_JS = ("() => Math.max(document.body ? document.body.scrollHeight : 0, "
              "document.documentElement ? document.documentElement.scrollHeight : 0)")
_SCROLL_JS = "() => window.scrollTo(0, document.body ? document.body.scrollHeight : 0)"


def _browser_scroll_to_end(page):
    """Scroll a rendered page to its very end, again and again, so
    replies that only appear while scrolling (infinite scroll, lazy
    loading) are loaded too. Stops when the page height is unchanged
    across two measurements in a row, or after 40 scrolls."""
    prev = None
    unchanged = 0
    for _ in range(40):
        try:
            page.evaluate(_SCROLL_JS)
            page.wait_for_timeout(800)
            height = page.evaluate(_HEIGHT_JS)
        except Exception:
            return
        if prev is not None and height == prev:
            unchanged += 1
            if unchanged >= 2:
                return
        else:
            unchanged = 0
        prev = height


def comment_browser_search(url, key, hosts, max_pages=10):
    """The comment search in a real browser, for threads a plain fetch
    cannot read fully: each page is scrolled to its very end before it
    is read, and next-page links are followed, up to max_pages pages.

    Returns the same shape as the fetched walk - (found, link_found,
    nofollow, pages_seen) - or None when no page could be loaded at
    all (no browser, blocked, challenge page, error): a browser
    failure is never a verdict about the comment."""
    if not BROWSER_FALLBACK:
        return None
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None
    visited = set()
    current = url
    seen_any = False
    pages = 0
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                ctx_kwargs = {"user_agent": UA, "locale": "en-US"}
                proxy = _proxy_config()
                if proxy:
                    ctx_kwargs["proxy"] = proxy
                ctx = browser.new_context(**ctx_kwargs)
                page = ctx.new_page()
                while current and current not in visited and pages < max_pages:
                    visited.add(current)
                    try:
                        resp = page.goto(current, wait_until="domcontentloaded", timeout=30000)
                    except Exception:
                        break
                    status = resp.status if resp is not None else 200
                    if not (200 <= status < 300):
                        break
                    try:
                        page.wait_for_load_state("networkidle", timeout=8000)
                    except Exception:
                        pass
                    _browser_scroll_to_end(page)
                    try:
                        html = page.content()
                    except Exception:
                        break
                    final = page.url
                    low = html.lower()
                    if "cdn-cgi/challenge" in low or ("just a moment" in low and "cloudflare" in low):
                        break
                    seen_any = True
                    pages += 1
                    found, link, nf = find_comment_by_text(html, final or current, key, hosts)
                    if found:
                        return True, link, nf, pages
                    current = next_page_url(html, final or current, visited)
            finally:
                browser.close()
    except Exception:
        return None
    if not seen_any:
        return None
    return False, False, False, pages


def forum_verdict_from_html(html, final_url, target, via_browser=False):
    """Verdict for a Type = Forum row from one fetched page, or None when
    the page holds no target link at all (the ladder then continues -
    the comment may only exist in the browser-rendered page)."""
    meta = page_meta(html)
    comment, seen, nofollow = forum_scan(html, final_url, target)
    suffix = " (checked in a real browser)" if via_browser else ""
    if comment:
        note = "Comment link found" + (" (nofollow)" if nofollow else "") + suffix + "."
        return dict({"result": "live", "note": note}, **meta)
    if seen:
        return dict({
            "result": "manual",
            "note": "Page is live, but your comment link was not found: the link on this "
                    "page is not inside a comment. Manual check: it will be retried "
                    "automatically.",
        }, **meta)
    return None


def _seen_no_link_verdict(html, final_url, target, via_browser=True):
    """The page was rendered (or fetched) and read, but no link to the
    target page is on it: a 'seen_no_link' verdict. That is not a final
    answer - check_link remembers it, lets the reader service have its
    say first (its text copy can catch a link a render missed), and
    settles the row from this only when the reader has nothing. With
    via_browser the note names the browser as the way the page was
    read; without it the page was read by the plain fetch and the note
    mirrors check_link's own seen-no-link notes, which name no
    browser. Neither claims more checking than happened."""
    meta = page_meta(html)
    mismatch = find_mismatch_link(html, final_url, target)
    extra = (" " + mismatch_sentence(mismatch, target)) if mismatch else ""
    t_host = target_host(target)
    if t_host and t_host in (html or "").lower():
        how = " (checked in a real browser)" if via_browser else ""
        return dict({
            "result": "seen_no_link",
            "note": "Page opens and mentions your domain, but there is no clickable link "
                    "to %s on it%s. The link needs to be added "
                    "to the page for this backlink to count.%s It will be retried "
                    "automatically." % (target, how, extra),
        }, **meta)
    how = "(checked in a real browser)" if via_browser else "(checked in every way)"
    return dict({
        "result": "seen_no_link",
        "note": "Page opens, but no link to %s was found on it %s. If the post was published, its link is missing and needs "
                "to be added to the post.%s It will be retried automatically."
                % (target, how, extra),
    }, **meta)


def browser_verdict(url, target, forum=False, community=False, redirect_rule=True):
    """Verdict from a real-browser visit, or None when the browser could not
    produce a trustworthy answer either (blocked, challenge, error). A page
    that rendered and was read but carries no target link returns a
    'seen_no_link' verdict instead of None, so the caller can tell
    'seen, no link' apart from 'never seen'.

    With redirect_rule (the default) a visit that lands on the site's
    home page, a login page, or a different page goes through the
    wrong-landing rule before the landed page is judged at all: the
    rule's second look is the plain fetch. Callers that already hold a
    read copy of the real page (or a comment-text row, whose own flow
    decides) pass redirect_rule=False - a conflicting look never
    overrules the page already read."""
    status, final, html = fetch_with_browser(url)
    if status is None or status == -1:
        return None
    if status in (404, 410):
        return {"result": "gone", "note": "The page is gone (%d) (checked in a real browser)." % status}
    if status in BLOCKED_CODES or status == 429 or status >= 500 or not (200 <= status < 300):
        return None
    if redirect_rule:
        gate = redirect_gate(url, target, html, final, True, forum=forum, community=community)
        if isinstance(gate, dict):
            return gate
        if gate is not None:
            # The browser landed on the wrong page, but the rule's
            # second look - the plain fetch - reached the backlink
            # page itself: judge the fetched page the usual
            # non-browser way.
            _tag, f_html, f_final, _f_via = gate
            if forum:
                verdict = forum_verdict_from_html(f_html, f_final, target)
                if verdict is not None:
                    return verdict
                mismatch = find_mismatch_link(f_html, f_final, target)
                extra = (" " + mismatch_sentence(mismatch, target)) if mismatch else ""
                return {
                    "result": "manual",
                    "note": "Page opens, but your comment link was not found.%s Manual check: "
                            "it will be retried automatically." % extra,
                }
            if community:
                verdict = forum_verdict_from_html(f_html, f_final, target)
                if verdict is not None and verdict["result"] == "live":
                    return verdict
            verdict = analyse_html(f_html, f_final, target)
            if verdict is not None:
                return verdict
            return _seen_no_link_verdict(f_html, f_final, target, via_browser=False)
    if forum:
        verdict = forum_verdict_from_html(html, final, target, via_browser=True)
        if verdict is not None:
            return verdict
        # The browser saw the fully rendered page and there is no target
        # link on it at all - that settles the script side; the row stays
        # manual (never 404) for a closer look. If the page does link to
        # the site but to a different page, the note says so.
        mismatch = find_mismatch_link(html, final, target)
        extra = (" " + mismatch_sentence(mismatch, target)) if mismatch else ""
        return {
            "result": "manual",
            "note": "Page is live, but your comment link was not found.%s Manual check: "
                    "it will be retried automatically." % extra,
        }
    if community:
        # A community link can sit in the owner's own post (a normal link)
        # or in their comment on someone else's post (a comment link).
        verdict = forum_verdict_from_html(html, final, target, via_browser=True)
        if verdict is not None and verdict["result"] == "live":
            return verdict
        verdict = analyse_html(html, final, target, via_browser=True)
        if verdict is not None:
            return verdict
        return _seen_no_link_verdict(html, final, target)
    verdict = analyse_html(html, final, target, via_browser=True)
    if verdict is not None:
        return verdict
    return _seen_no_link_verdict(html, final, target)


_MD_URL = re.compile(r"https?://[^\s\)\]\"'<>|]+")


def reader_verdict(url, target, forum=False):
    """Last step of the fetch ladder: load the page through a public reader
    service (r.jina.ai), which returns the page as Markdown text.

    Returns a 'live', 'manual' or 'gone' verdict dict, or None when the
    service is unavailable (blocked, error, timeout). An unavailable
    source is never treated as a verdict about the page. A reader page
    is flat text - it has no comment structure - so for a Forum row it
    can never confirm the comment link; the row stays manual for the
    browser extension.

    A link in the text counts only when it names the target page itself
    (same host and same path). When the text links to the target's
    domain but to a different page, the note names that page instead of
    leaving the owner to guess where the link really goes.
    """
    want = target_parts(target)
    if not want:
        return None
    try:
        r = requests.get("https://r.jina.ai/" + url, headers=HEADERS, timeout=30)
    except Exception:
        return None
    if r is None or r.status_code != 200:
        return None
    text = r.text or ""
    # The reader passes the target page's own HTTP status through in
    # its header lines when the page itself is an error page (a
    # "Warning: Target URL returned error 404: Not Found" line, and a
    # "Title: 404 Not Found" line). That is a confirmed dead page, not
    # an unconfirmed one: the row is gone.
    m_err = re.search(r"Target URL returned error (404|410)", text)
    if m_err:
        return {"result": "gone", "note": "The page is gone (%s)." % m_err.group(1)}
    for line in text.splitlines():
        if line.startswith("Title:"):
            if "404" in line:
                return {"result": "gone", "note": "The page is gone (404)."}
            break
    mismatch = None
    for m in _MD_URL.finditer(text):
        u = m.group(0).rstrip(".,;:")
        if _is_target_link(u, want):
            if forum:
                return {
                    "result": "manual",
                    "note": "Manual check: your link is on the page (seen in a plain-text "
                            "copy of the page), but it could not be confirmed that the link "
                            "is inside your comment. It will be retried automatically.",
                }
            return {"result": "live", "note": "Link found (confirmed in a plain-text copy of the page)."}
        if mismatch is None:
            mismatch = _mismatch_url(u, want)
    if forum:
        return {
            "result": "manual",
            "note": "Manual check: a plain-text copy of the page was read, but your "
                    "comment link was not found in it. It will be retried automatically.",
        }
    note = ("Manual check: a plain-text copy of the page was read, but your link was "
            "not found in it.")
    if mismatch:
        note += " " + mismatch_sentence(mismatch, target)
    note += " It will be retried automatically."
    # The reader did obtain the page's content, so the backlink page
    # is live even though its text carries no target link (owner's
    # rule, 2026-11-03: a live page takes the Live status and joins
    # the index checks; the note above still says what is missing).
    return {
        "result": "live",
        "note": note,
    }


def pdf_verdict(url, target):
    """Verdict for a PDF file (Type = PDF Submission rows, or any .pdf
    URL): download it and look for the target link in its link
    annotations and extracted text. Returns a verdict dict, or None
    when the file could not be fetched or read at all - an unreadable
    PDF is never treated as a verdict about the backlink.

    A URL found in the file counts only when it names the target page
    itself (same host and same path); a file that links to the target's
    domain but to a different page is named in the note."""
    import io

    want = target_parts(target)
    if not want:
        return None
    try:
        from pypdf import PdfReader
    except Exception:
        return None
    r, _err = fetch(url)
    if r is not None and r.status_code in BLOCKED_CODES:
        alt = alternate_url(url)
        if alt:
            r2, _e2 = fetch(alt)
            if r2 is not None and r2.status_code == 200:
                r = r2
    if r is None or r.status_code != 200:
        return None
    data = getattr(r, "content", None)
    if data is None:
        data = (r.text or "").encode("utf-8", "ignore")
    if b"%PDF" not in data[:1024]:
        return None
    try:
        reader = PdfReader(io.BytesIO(data))
        hay = []
        for page in reader.pages:
            try:
                hay.append(page.extract_text() or "")
            except Exception:
                pass
            for annot in (page.get("/Annots") or []):
                try:
                    act = annot.get_object().get("/A")
                    if act and act.get("/URI"):
                        hay.append(str(act.get("/URI")))
                except Exception:
                    pass
    except Exception:
        return None
    mismatch = None
    for chunk in hay:
        for m in _URL_IN_TEXT.finditer(chunk or ""):
            u = m.group(0).rstrip(".,;:")
            if u.lower().startswith("www."):
                u = "https://" + u
            if _is_target_link(u, want):
                return {"result": "live", "note": "Link found in the PDF file."}
            if mismatch is None:
                mismatch = _mismatch_url(u, want)
    note = "The PDF file was read, but your link was not found in it."
    if mismatch:
        note += " " + mismatch_sentence(mismatch, target)
    note += " Manual check: it will be retried automatically."
    # The file itself was downloaded and read, so the backlink page is
    # live even though the target link is not inside it (owner's rule,
    # 2026-11-03: a live page takes the Live status and joins the
    # index checks; the note above still says what is missing).
    return {
        "result": "live",
        "note": note,
    }


def check_link(url, target, forum=False, community=False, comment_mode=False, hosts=None,
               today=None, prev_miss_date=None):
    """Return {"result": live|gone|manual|retry, "note": text}.
    forum=True for Type = Forum rows, whose link must be found inside a
    comment / reply area - see forum_scan. community=True for Type =
    Community rows, whose link may sit in the owner's own post (a normal
    link) or in their comment (then the comment rule decides).
    comment_mode=True when the Target cell holds the owner's comment
    TEXT instead of a URL (the Target cell decides, whatever the row's
    Type says): the comment is found by its words across every page of
    the thread; finding it settles Live, and a link inside it settles
    the Index status."""
    if url.lower().split("?")[0].split("#")[0].endswith(".pdf"):
        verdict = pdf_verdict(url, target)
        if verdict is not None:
            return verdict
    if comment_mode:
        key = comment_key(target)
        if key:
            res = comment_search(url, key, hosts or set())
            if res is not None:
                found, link, _nf, pages = res
                if found and link:
                    return {"result": "live", "note": "Comment link found.", "comment": True}
                if found:
                    return {"result": "live", "comment_found": True,
                            "note": "Your comment was found on the page, but it does not contain your link."}
                status, final, html = fetch_with_browser(url)
                if status is not None and 200 <= status < 300 and html:
                    f2, l2, _n2 = find_comment_by_text(html, final or url, key, hosts or set())
                    if f2 and l2:
                        return {"result": "live", "note": "Comment link found (checked in a real browser).",
                                "comment": True}
                    if f2:
                        return {"result": "live", "comment_found": True,
                                "note": "Your comment was found on the page, but it does not contain "
                                        "your link (checked in a real browser)."}
                if (prev_miss_date is not None and today is not None
                        and prev_miss_date < today):
                    # Second miss, on a later day than the first: the
                    # comment is not appearing - the row is a 404
                    # (owner's rule, 2026-11-01: one retry the next day,
                    # then 404; do not drag it out).
                    return {"result": "gone",
                            "note": "Your comment was not found on the page in two checks on "
                                    "different days (first on %s), so the row is marked 404: "
                                    "the comment is not on the page." % prev_miss_date.isoformat()}
                return {"result": "manual",
                        "note": "Your comment was not found on the page (%d pages of the "
                                "thread were checked). Manual check: it will be checked once "
                                "more tomorrow; if it is still missing, the row will be "
                                "marked 404." % pages}
    r, err = fetch(url)
    if r is None:
        return {"result": "retry", "note": "The page could not be reached. It will be tried again tomorrow."}

    if r.status_code in BLOCKED_CODES:
        # one retry on the other host form (www. <-> bare) before giving up
        alt = alternate_url(url)
        if alt:
            r2, _err2 = fetch(alt)
            if r2 is not None and r2.status_code not in BLOCKED_CODES:
                r = r2

    code = r.status_code
    if code in (404, 410):
        return {"result": "gone", "note": "The page is gone (%d)." % code}
    if code in BLOCKED_CODES:
        seen_no_link = None
        verdict = browser_verdict(url, target, forum=forum, community=community,
                                  redirect_rule=not comment_mode)
        if verdict is not None and verdict["result"] == "seen_no_link":
            # The browser did read the page: it is live, it just has no
            # target link on it. Remember that and let the reader have
            # its turn anyway - its text copy can catch a link the
            # render missed, and any reader verdict wins.
            seen_no_link = verdict
            verdict = None
        if verdict is not None:
            if verdict["result"] == "live" and verdict["note"].startswith("Comment link found"):
                verdict["comment"] = True
            return verdict
        verdict = reader_verdict(url, target, forum=forum)
        if verdict is not None:
            return verdict
        if seen_no_link is not None:
            # The reader has nothing either, but the page WAS seen in
            # the browser: a live page with the link missing takes the
            # Live status (owner's page-alive rule), not the
            # could-not-be-confirmed note below.
            return {"result": "live", "note": seen_no_link["note"]}
        return {
            "result": "manual",
            "note": "The site blocked the automatic check (HTTP %d). Manual check: the page "
                    "could not be confirmed in any way. It will be retried automatically." % code,
        }
    if code == 429 or code >= 500:
        return {"result": "retry", "note": "The site answered with an error (HTTP %d), so the page could not be checked. It will be tried again tomorrow." % code}
    if not 200 <= code < 300:
        return {"result": "manual", "note": "The page answered in an unexpected way (HTTP %d). Check by hand." % code}

    ctype = r.headers.get("Content-Type", "").lower()
    if "html" not in ctype and "xml" not in ctype:
        if "pdf" in ctype:
            verdict = pdf_verdict(url, target)
            if verdict is not None:
                return verdict
        return {"result": "manual", "note": "The link does not open a normal web page (for example, it opens a PDF file). Check by hand."}

    if not comment_mode:
        # Wrong-landing rule (owner, 2026-11-10): if this fetch landed
        # on the site's home page, a login page, or a different page,
        # the rule looks once more in a real browser before anything
        # is decided from the page it landed on. Comment-text rows
        # keep their own flow above and are never shortcut by this.
        gate = redirect_gate(url, target, r.text, r.url, False,
                             forum=forum, community=community)
        if isinstance(gate, dict):
            return gate
        if gate is not None:
            # The fetch landed on the wrong page, but the second look
            # in a real browser reached the backlink page itself:
            # judge that page, not the page the fetch landed on.
            _tag, b_html, b_final, _b_via = gate
            if forum:
                verdict = forum_verdict_from_html(b_html, b_final, target, via_browser=True)
                if verdict is not None:
                    if verdict["result"] == "live":
                        verdict["comment"] = True
                    return verdict
                mismatch = find_mismatch_link(b_html, b_final, target)
                extra = (" " + mismatch_sentence(mismatch, target)) if mismatch else ""
                return {
                    "result": "manual",
                    "note": "Page is live, but your comment link was not found.%s Manual check: "
                            "it will be retried automatically." % extra,
                }
            if community:
                cv = forum_verdict_from_html(b_html, b_final, target, via_browser=True)
                if cv is not None and cv["result"] == "live":
                    cv["comment"] = True
                    return cv
            verdict = analyse_html(b_html, b_final, target, via_browser=True)
            if verdict is not None:
                return verdict
            verdict = reader_verdict(url, target, forum=forum)
            if verdict is not None:
                for k, v in page_meta(b_html).items():
                    verdict.setdefault(k, v)
                return verdict
            seen = _seen_no_link_verdict(b_html, b_final, target)
            return {"result": "live", "note": seen["note"]}

    if forum:
        verdict = forum_verdict_from_html(r.text, r.url, target)
        if verdict is not None:
            if verdict["result"] == "live":
                verdict["comment"] = True
            return verdict
        # No target link in the static HTML at all - the comments may be
        # rendered by JavaScript, so the ladder continues as usual.
        verdict = browser_verdict(url, target, forum=True,
                                  redirect_rule=not comment_mode)
        if verdict is None:
            verdict = reader_verdict(url, target, forum=True)
        if verdict is not None:
            if verdict["result"] == "live":
                verdict["comment"] = True
            for k, v in page_meta(r.text).items():
                verdict.setdefault(k, v)
            return verdict
        mismatch = find_mismatch_link(r.text, r.url, target)
        extra = (" " + mismatch_sentence(mismatch, target)) if mismatch else ""
        return dict({
            "result": "manual",
            "note": "Page opens, but your comment link was not found.%s Manual check: "
                    "it will be retried automatically." % extra,
        }, **page_meta(r.text))

    if community:
        # A comment link settles the row at once; anything else falls
        # through to the normal analysis (the owner's own post).
        cv = forum_verdict_from_html(r.text, r.url, target)
        if cv is not None and cv["result"] == "live":
            cv["comment"] = True
            return cv

    verdict = analyse_html(r.text, r.url, target)
    if verdict is not None:
        return verdict

    # The plain HTML has no confirmable link - the page may be built by
    # JavaScript, so give a real browser one try, then the reader service,
    # before settling the row from the page that was read.
    verdict = browser_verdict(url, target, community=community,
                              redirect_rule=not comment_mode)
    if verdict is not None and verdict["result"] == "seen_no_link":
        # The page itself was fetched and read above, so a browser
        # 'seen, no link' adds nothing here: the reader runs next, and
        # the final block below settles the row from the fetched copy
        # with its own notes, exactly as before.
        verdict = None
    if verdict is not None and verdict["result"] == "live" and verdict["note"].startswith("Comment link found"):
        verdict["comment"] = True
    if verdict is None:
        verdict = reader_verdict(url, target)
    if verdict is not None:
        for k, v in page_meta(r.text).items():
            verdict.setdefault(k, v)
        return verdict

    meta = page_meta(r.text)
    t_host = target_host(target)
    mismatch = find_mismatch_link(r.text, r.url, target)
    extra = (" " + mismatch_sentence(mismatch, target)) if mismatch else ""
    # The page itself was fetched and read - it is live, even though
    # no way found the target link on it (owner's rule, 2026-11-03: a
    # live page takes the Live status and joins the index checks; the
    # notes below still say plainly that the link is missing).
    if t_host and t_host in r.text.lower():
        return dict({
            "result": "live",
            "note": "Page opens and mentions your domain, but there is no clickable link "
                    "to %s on it. The link needs to be added to the page for this "
                    "backlink to count.%s It will be retried automatically." % (target, extra),
        }, **meta)
    return dict({
        "result": "live",
        "note": "Page opens, but no link to %s was found on it (checked in every "
                "way). If the post was published, its link is missing and needs "
                "to be added to the post.%s It will be retried automatically." % (target, extra),
    }, **meta)


# --------------------------------------------------------------------------
# Domain metrics (DA / Spam Score) for the rows this phase checks
# --------------------------------------------------------------------------
METRICS_URL = "https://dapacheckhub.com/"


def _metric_value(v):
    """A metric as a plain int when it is a plausible 0-100 number, else
    None. Strings that merely look numeric are accepted; booleans, NaN,
    infinities and out-of-range numbers are not values."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")) or not (0 <= f <= 100):
        return None
    return int(round(f))


def parse_dapa_metrics(html):
    """Parse the JSON result block the DA checker embeds in its answer
    page: {"tool":"dapa","head":[...],"rows":[[host, DA, PA, ...], ...]}.

    Columns are matched by their header names, never by fixed position -
    the source has changed its column set before (an Ahrefs DR column
    appeared between PA and Spam Score). A row the source marks as
    'Free limit reached', and any row without usable numbers, comes back
    as a failure for that host (ok=False), never as values.
    Returns {host: {"da": int|None, "spam": int|None, "ok": bool}}.
    """
    text = html or ""
    start = text.find('{"tool"')
    if start < 0:
        return {}
    depth, end = 0, None
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end is None:
        return {}
    try:
        blob = json.loads(text[start:end])
    except Exception:
        return {}
    if not isinstance(blob, dict) or blob.get("tool") != "dapa":
        return {}
    head = [str(h).strip().lower() for h in (blob.get("head") or [])]

    def col(pred, default=None):
        for i, h in enumerate(head):
            if pred(h):
                return i
        return default

    host_i = col(lambda h: h == "domain", 0)
    da_i = col(lambda h: h == "da")
    spam_i = col(lambda h: h.startswith("spam"))
    status_i = col(lambda h: h == "status")
    out = {}
    for row in blob.get("rows") or []:
        if not isinstance(row, list) or host_i >= len(row):
            continue
        host = str(row[host_i] or "").strip().lower()
        if not host:
            continue
        status = ""
        if status_i is not None and status_i < len(row):
            status = str(row[status_i] or "").lower()
        if "limit" in status:
            out[host] = {"da": None, "spam": None, "ok": False}
            continue
        da = _metric_value(row[da_i]) if da_i is not None and da_i < len(row) else None
        spam = _metric_value(row[spam_i]) if spam_i is not None and spam_i < len(row) else None
        out[host] = {"da": da, "spam": spam, "ok": da is not None or spam is not None}
    return out


def _dapa_batch(hosts, pause=2.0):
    """One batch (at most 50 hosts) against dapacheckhub.com.

    One GET of the checker page (for its cookies and the hidden form
    token), then ONE POST with the batch's hosts. Returns
    parse_dapa_metrics() of the answer, or {} when the source cannot be
    used at all - the caller then simply keeps the sheet's existing
    values. Submitting in the same instant as the GET is rejected by the
    site ("Please wait a second and submit again"), so there is a short
    pause, and one retry with a fresh token when that message comes back.
    Never raises.
    """
    for attempt in range(2):
        try:
            r = requests.get(METRICS_URL, headers=HEADERS, timeout=30)
            if r is None or r.status_code != 200:
                return {}
            m = re.search(r'name="ft"\s+value="([^"]+)"', r.text or "")
            if m is None:
                m = re.search(r'value="([^"]+)"[^>]*name="ft"', r.text or "")
            if m is None:
                return {}
            if pause:
                time.sleep(pause)
            r2 = requests.post(
                METRICS_URL, headers=HEADERS, timeout=60,
                cookies=getattr(r, "cookies", None),
                data={"q": "\n".join(hosts), "mode": "domain",
                      "ft": m.group(1), "company_website": ""})
            if r2 is None or r2.status_code != 200:
                return {}
            parsed = parse_dapa_metrics(r2.text or "")
            if parsed:
                return parsed
            if attempt == 0 and "wait a second" in (r2.text or "").lower():
                if pause:
                    time.sleep(pause * 2)
                continue
            return {}
        except Exception:
            return {}
    return {}


def fetch_dapa_metrics(hosts, pause=2.0):
    """Fetch DA + Spam Score for any number of hosts from the free
    checker at dapacheckhub.com (real Moz data, no account, no key).

    The source accepts at most 50 hosts per request, so the hosts are
    submitted in batches of 50 and the per-batch results are merged -
    a run is never capped at 50 hosts (owner's scale instruction,
    2026-11-03: a single day can bring 100+ new backlinks). Batches are
    attempted in the caller's order, so hosts listed first (the
    empty-cell debt) are served first if the source's free quota runs
    out mid-run. Never raises; hosts no batch could answer for are
    simply absent from the result.
    """
    hosts = [h for h in dict.fromkeys(
        h.strip().lower() for h in hosts if h and h.strip())]
    if not hosts:
        return {}
    merged = {}
    for i in range(0, len(hosts), 50):
        chunk = hosts[i:i + 50]
        try:
            part = _dapa_batch(chunk, pause=pause)
        except Exception:
            part = {}
        for host, entry in (part or {}).items():
            if host not in merged:
                merged[host] = entry
    return merged


# ---------------------------------------------------------------------------
# Second metrics source: the Seomator free DA checker's data endpoint
# (plain HTTP POST of one domain, no account, no key - the same checker
# the browser extension uses, driven through its JSON endpoint instead
# of the page). Live-verified from a datacenter network on 2026-11-10
# against Moz ground truth: producthunt.com 90 / 1 and heyfreaks.com
# 37 / 3 came back exact. A host this source has no Moz row for is
# answered with nulls (medium.com) - no value, never a wrong one - and
# a spamScore of -1 is its "not available" marker, likewise never a
# value; found=False means the same.
# ---------------------------------------------------------------------------
SEOMATOR_API_URL = ("https://seomator-geo-audit.emreelbeyoglu.workers.dev"
                    "/api/tools/domain-authority")
SEOMATOR_HEADERS = dict(HEADERS, Origin="https://seomator.com",
                        Referer="https://seomator.com/free-domain-authority-checker")
SEOMATOR_RUN_CAP = 200        # attempts per run on this source
SEOMATOR_MAX_CONSEC_FAIL = 3  # transport failures in a row: source rests


def parse_seomator_metrics(payload):
    """One Seomator endpoint answer -> {"da": int|None, "spam":
    int|None, "ok": bool}, or None when the payload is not a usable
    answer at all. Null values, a negative spam marker and found=False
    all mean 'not available' (ok=False), never numbers."""
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    if not data.get("found"):
        return {"da": None, "spam": None, "ok": False}
    da = _metric_value(data.get("domainAuthority"))
    spam = _metric_value(data.get("spamScore"))
    return {"da": da, "spam": spam, "ok": da is not None or spam is not None}


def _seomator_one(host, timeout=45):
    """One host against the Seomator endpoint. Returns (entry, failed):
    entry is the parsed answer (its fields are None when the source has
    no values for the host); failed is True only for a transport/HTTP
    failure (including a 429 quota answer), which counts towards the
    source resting for the rest of the run. Never raises."""
    try:
        r = requests.post(SEOMATOR_API_URL, headers=SEOMATOR_HEADERS,
                          timeout=timeout, json={"domain": host})
        if r is None or r.status_code != 200:
            return None, True
        try:
            payload = r.json()
        except Exception:
            return None, True
        entry = parse_seomator_metrics(payload)
        if entry is None:
            return None, True
        return entry, False
    except Exception:
        return None, True


def fetch_seomator_metrics(hosts, pause=0.5, cap=SEOMATOR_RUN_CAP):
    """DA + Spam Score per host from the Seomator endpoint, in the
    caller's order. At most `cap` attempts per run; after a 429 or
    SEOMATOR_MAX_CONSEC_FAIL transport failures in a row the source
    rests for the rest of the run - a limited source is left alone, not
    hammered. Hosts the source answered (with or without values) are
    present in the result; hosts never attempted are absent. Never
    raises."""
    out = {}
    attempts = 0
    consec_fail = 0
    for host in hosts:
        if attempts >= cap or consec_fail >= SEOMATOR_MAX_CONSEC_FAIL:
            break
        if attempts and pause:
            time.sleep(pause)
        attempts += 1
        entry, failed = _seomator_one(host)
        if failed:
            consec_fail += 1
            continue
        consec_fail = 0
        out[host] = entry
    return out


def fetch_metrics(hosts, pause=2.0):
    """DA + Spam Score for any number of hosts, rotating over the free
    Moz-data sources that reproduce Moz's own numbers (every one of
    them live-verified against Moz ground truth on 2026-11-10 - see
    the source notes above each fetcher):

      1. Seomator's checker endpoint (per host; DA and SS together);
      2. dapacheckhub.com (batched; see fetch_dapa_metrics) for the
         hosts and fields the first source could not fill - its free
         quota from one network is small, so it serves as the second
         pass, not the workhorse.

    The first value returned for a field wins: a later source only
    fills fields that are still empty, and a source's failure or
    limit-marked rows never erase values. Two sources tested the same
    day are deliberately NOT in this rotation: bulkdapa.site disagreed
    with Moz ground truth (heyfreaks.com DA 36 vs Moz 37), and a guest
    cannot use dapachecker.org's web checker without an account-free
    captcha token (plain-HTTP replay is answered HTTP 401 'Req Key
    invalid'; its form requires a Cloudflare Turnstile token minted
    in a real browser - the extension's channel covers it there).
    The return shape matches fetch_dapa_metrics. Never raises.
    """
    hosts = [h for h in dict.fromkeys(
        h.strip().lower() for h in hosts if h and h.strip())]
    if not hosts:
        return {}
    merged = {}
    try:
        seo = fetch_seomator_metrics(hosts)
    except Exception:
        seo = {}
    for host, entry in (seo or {}).items():
        if entry:
            merged[host] = {"da": entry.get("da"), "spam": entry.get("spam"),
                            "ok": bool(entry.get("ok"))}
    missing = [h for h in hosts
               if merged.get(h, {}).get("da") is None
               or merged.get(h, {}).get("spam") is None]
    if missing:
        try:
            hub = fetch_dapa_metrics(missing, pause=pause)
        except Exception:
            hub = {}
        for host, entry in (hub or {}).items():
            if not entry:
                continue
            cur = merged.setdefault(
                host, {"da": None, "spam": None, "ok": False})
            if cur["da"] is None and entry.get("da") is not None:
                cur["da"] = entry["da"]
            if cur["spam"] is None and entry.get("spam") is not None:
                cur["spam"] = entry["spam"]
            cur["ok"] = cur["da"] is not None or cur["spam"] is not None
    return merged


# --------------------------------------------------------------------------
# Sheet helpers
# --------------------------------------------------------------------------
def clean_header(value):
    return re.sub(r"[▼\s]+$", "", str(value or "").strip())


def find_col(header, label):
    label = label.lower()
    for i, cell in enumerate(header):
        if clean_header(cell).lower().startswith(label):
            return i
    return None


def find_metric_cols(header):
    """Indexes of the DA and SS columns, as (da_i, ss_i); either may be
    None. Matched by their exact short names so that 'Date' is never
    mistaken for 'DA'; the SS header reads 'SS (spam %)' in the sheet."""
    da = ss = None
    for i, cell in enumerate(header):
        name = clean_header(cell).lower()
        if da is None and (name == "da" or name.startswith("da ") or name.startswith("da(")):
            da = i
        elif ss is None and (name == "ss" or name.startswith("ss") or "spam" in name):
            ss = i
    return da, ss


def find_header_row(rows):
    for i, row in enumerate(rows[:15]):
        if find_col(row, "Backlink URL") is not None and find_col(row, "Link status") is not None:
            return i
    return None


def norm_status(value):
    s = str(value or "").strip()
    if re.fullmatch(r"404(\.0+)?", s):
        return "404"
    return s


def parse_date(value):
    s = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d %b %Y", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def col_letter(n):  # 0-based index -> A, B, ... AA
    n += 1
    s = ""
    while n > 0:
        n, m = divmod(n - 1, 26)
        s = chr(65 + m) + s
    return s


def write_cells(ws, cells, mode):
    """cells = [(row_number_1based, col_index_0based, value)]; mode = RAW or USER_ENTERED."""
    if not cells:
        return
    data = [
        {"range": "'%s'!%s%d" % (ws.title, col_letter(c), r), "values": [[v]]}
        for r, c, v in cells
    ]
    ws.spreadsheet.values_batch_update(body={"valueInputOption": mode, "data": data})


# --------------------------------------------------------------------------
# Report data (read by send_report.py at the end of the run)
# --------------------------------------------------------------------------
REPORT_FILE = os.environ.get("REPORT_DATA", "report_data.json")


def save_report_phase(key, payload):
    """Write this phase's outcome into report_data.json, keeping whatever the
    other phase already put there. Never raises - the report is a side
    product and must not break the checker."""
    try:
        data = {}
        if os.path.exists(REPORT_FILE):
            with open(REPORT_FILE) as f:
                data = json.load(f)
        if not isinstance(data, dict):
            data = {}
        data[key] = payload
        with open(REPORT_FILE, "w") as f:
            json.dump(data, f, indent=1)
    except Exception as e:
        print("Note: could not save report data (%s)." % e)


# --------------------------------------------------------------------------
# Main logic
# --------------------------------------------------------------------------
def pdf_gate_blocks(url):
    """Whether the phase 2 indexing gate forbids indexing this PDF file
    (check_index.pdf_index_blocked: an X-Robots-Tag: noindex header on
    the file, or a robots.txt rule disallowing its path). Imported
    lazily - check_index imports helpers from this module, so a
    top-level import would be circular. Only a definite True blocks:
    a gate that cannot be consulted, or cannot decide, never suppresses
    a Pending write - phase 2 re-evaluates the gate itself before any
    index round runs."""
    try:
        from check_index import pdf_index_blocked

        return pdf_index_blocked(url) is True
    except Exception:
        return False


def run(ws, today, force=False, dry_run=False, recheck_days=7, max_seconds=3300, checker=check_link, pause=1.5,
        metrics_fetcher=None, index_gate=None):
    gate = index_gate if index_gate is not None else pdf_gate_blocks
    rows = ws.get_all_values()
    hdr_i = find_header_row(rows)
    if hdr_i is None:
        raise SystemExit("Could not find the header row (Backlink URL / Link status) in the first 15 rows.")
    header = rows[hdr_i]

    cols = {}
    for key, label in (("url", "Backlink URL"), ("target", "Target page"), ("status", "Link status"), ("index", "Index status")):
        i = find_col(header, label)
        if i is None:
            raise SystemExit("Column '%s' not found in row %d." % (label, hdr_i + 1))
        cols[key] = i
    cols["type"] = find_col(header, "Type")  # optional; Forum rows check differently
    cols["project"] = find_col(header, "Project")  # optional; names the brand for comment rows
    cols["idx_checked"] = find_col(header, "Last index check")  # optional; comment rows set it
    cols["idx_note"] = find_col(header, "Auto index note")  # optional; comment rows set it
    cols["da"], cols["ss"] = find_metric_cols(header)  # optional; DA / SS auto-fill (2026-11-02)

    width = len(header)
    while width and not clean_header(header[width - 1]):
        width -= 1
    new_headers = []
    for key, label in (("checked", "Last checked"), ("note", "Auto check note")):
        i = find_col(header, label)
        if i is None:
            i = width
            width += 1
            new_headers.append((i, label))
        cols[key] = i

    if new_headers and not dry_run:
        if getattr(ws, "col_count", 0) < width:
            ws.add_cols(width - ws.col_count)
        write_cells(ws, [(hdr_i + 1, i, label) for i, label in new_headers], "RAW")
        try:
            for i, _ in new_headers:
                a1 = "%s%d" % (col_letter(i), hdr_i + 1)
                ws.format(a1, {
                    "backgroundColor": {"red": 0.08, "green": 0.13, "blue": 0.24},
                    "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}},
                    "horizontalAlignment": "CENTER",
                })
        except Exception as e:  # formatting is cosmetic only
            print("Note: could not style the new header cells (%s)." % e)

    status_cells, raw_cells = [], []
    stats = Counter()
    report = {"tab": ws.title, "checked": 0, "live": 0, "gone": 0, "manual": 0, "retry": 0,
              "new_live": [], "new_gone": [], "manual_rows": [],
              "metrics_pending_hosts": 0,
              "metrics": {"hosts_attempted": 0, "da_filled": 0, "ss_filled": 0, "failed_hosts": []}}
    metric_rows = []  # (row_number, host) for every row this run actually checks
    started = time.time()

    for r_i in range(hdr_i + 1, len(rows)):
        if time.time() - started > max_seconds:
            stats["left_for_next_run"] += 1
            continue
        row = rows[r_i] + [""] * max(0, width - len(rows[r_i]))
        url = row[cols["url"]].strip()
        if not url.lower().startswith(("http://", "https://")):
            continue
        status_now = norm_status(row[cols["status"]])
        index_now = row[cols["index"]].strip()
        if status_now.lower() == "rejected":
            stats["skipped_rejected"] += 1
            continue
        if status_now.lower() == "pitched":
            # Nothing exists to check yet: the pitch is out, no placement
            # is live anywhere. The row joins the checks when its status
            # changes.
            stats["skipped_pitched"] += 1
            continue
        last = parse_date(row[cols["checked"]])
        if not force and last and (today - last).days < recheck_days:
            # An unconfirmed row (last verdict manual) is due again on every
            # run until it gets a confirmed verdict; confirmed rows wait the
            # full recheck_days.
            note_now = row[cols["note"]].lower() if cols["note"] < len(row) else ""
            if "manual check" not in note_now and "check by hand" not in note_now:
                stats["not_due"] += 1
                continue

        row_type = row[cols["type"]].strip().lower() if cols.get("type") is not None else ""
        target_cell = row[cols["target"]]
        # Comment rows carry the owner's comment TEXT in the Target
        # cell instead of a URL. Detection works both ways - the
        # Forum/Community types, and the Target cell itself: whatever
        # the Type column says, pasted text (not a bare URL) makes the
        # row a comment row, and a bare URL never does.
        comment_mode = (bool(target_cell.strip())
                        and not target_cell.strip().lower().startswith(("http://", "https://")))
        hosts = brand_hosts(row[cols["project"]] if cols.get("project") is not None else "",
                            target_cell) if comment_mode else None
        prev_miss_date = None
        if comment_mode:
            prev_note = row[cols["note"]] if cols.get("note") is not None else ""
            m = re.match(r"\s*(\d{4}-\d{2}-\d{2})", prev_note or "")
            if m and "comment was not found" in (prev_note or "").lower():
                prev_miss_date = parse_date(m.group(1))
        result = checker(url, target_cell, forum=(row_type == "forum"),
                         community=(row_type == "community"),
                         comment_mode=comment_mode, hosts=hosts,
                         today=today, prev_miss_date=prev_miss_date)
        metric_rows.append((r_i + 1, host_of(url)))
        time.sleep(pause)
        kind, note = result["result"], result["note"]
        row_no = r_i + 1
        stats[kind] += 1
        if kind in report:
            report["checked"] += 1
            report[kind] += 1

        if kind == "live":
            if status_now != "Live":
                status_cells.append((row_no, cols["status"], "Live"))
                report["new_live"].append({"url": url, "note": note})
            if status_now == "404" and index_now == "Non-indexed":
                status_cells.append((row_no, cols["index"], "Pending"))
            if result.get("comment") and row_type != "social bookmarking":
                # A comment backlink (Forum, or a Community comment) is
                # confirmed by the comment link itself - the same
                # evidence sets the Index status (owner's rule,
                # 2026-11-01); no search round applies to these rows.
                # Social Bookmarking rows are the exception: indexing is
                # off for that type, so their comment verdict settles
                # the Live status only and writes no Index status.
                if index_now != "Indexed":
                    status_cells.append((row_no, cols["index"], "Indexed"))
                if cols.get("idx_note") is not None:
                    raw_cells.append((row_no, cols["idx_note"], "%s Indexed — your comment link "
                                      "was found on the page." % today.isoformat()))
                if cols.get("idx_checked") is not None:
                    status_cells.append((row_no, cols["idx_checked"], today.isoformat()))
            if result.get("comment_found") and row_type != "social bookmarking":
                # The owner's comment itself is on the page (so the row
                # is Live), but it carries no link - the Index status is
                # Non-indexed (owner's rule, 2026-11-01). Social
                # Bookmarking rows write no Index status (indexing is
                # off for that type, as above).
                if index_now != "Non-indexed":
                    status_cells.append((row_no, cols["index"], "Non-indexed"))
                if cols.get("idx_note") is not None:
                    raw_cells.append((row_no, cols["idx_note"], "%s Non-indexed — your comment "
                                      "was found on the page, but it does not contain your link."
                                      % today.isoformat()))
                if cols.get("idx_checked") is not None:
                    status_cells.append((row_no, cols["idx_checked"], today.isoformat()))
            if not index_now and row_type != "social bookmarking" \
                    and not result.get("comment") and not result.get("comment_found"):
                # Owner's rule (2026-11-03): Live and Index Pending are
                # written together - a row that is Live (newly, or kept
                # Live by this re-check) with an empty Index status
                # starts its index rounds from Pending in this same
                # update. An Index verdict set by this same check above
                # (a comment link's Indexed / Non-indexed) always wins,
                # and a PDF file the site forbids indexing (the phase 2
                # gate) gets no Index status at all - the gate records
                # only its skip note.
                is_pdf = url.lower().split("?")[0].split("#")[0].endswith(".pdf")
                if not (is_pdf and gate(url)):
                    status_cells.append((row_no, cols["index"], "Pending"))
        elif kind == "gone":
            if status_now != "404":
                status_cells.append((row_no, cols["status"], "404"))
                report["new_gone"].append({"url": url, "note": note})
            if index_now != "Non-indexed":
                status_cells.append((row_no, cols["index"], "Non-indexed"))
        elif kind == "manual":
            report["manual_rows"].append({"url": url, "reason": note})

        raw_cells.append((row_no, cols["note"], "%s %s" % (today.isoformat(), note)))
        if kind != "retry":  # a retry keeps the link "due" so tomorrow's run tries again
            status_cells.append((row_no, cols["checked"], today.isoformat()))
        meta_bits = []
        if result.get("title"):
            meta_bits.append("title=%r" % result["title"][:80])
        if result.get("noindex"):
            meta_bits.append("noindex=yes")
        if result.get("canonical"):
            meta_bits.append("canonical=%s" % result["canonical"][:80])
        print("row %d | %s | %s | %s%s" % (row_no, kind.upper(), url[:70], note,
                                           (" | " + ", ".join(meta_bits)) if meta_bits else ""))

    # Domain metrics: ONE batched fetch, then a write per row - but only
    # for values the source really returned. A failed or limit-reached
    # host keeps the values the sheet already has. (In a dry run the fetch
    # still happens and the would-be values are printed; nothing is
    # written.)
    #
    # Which hosts: (a) every row whose DA or SS cell is still empty - the
    # pending debt - is retried on EVERY run until it is filled, whether
    # or not its live check is due; (b) the hosts of the rows this run
    # actually live-checked (their regular refresh). Every host in the
    # union is attempted (the fetcher batches by 50); the empty-cell
    # hosts are ordered FIRST, so if the source's free quota runs out
    # mid-run the pending debt was served before any refresh.
    metrics = report["metrics"]
    if cols["da"] is not None or cols["ss"] is not None:
        pending_rows = []  # (row_number, host) with an empty DA or SS cell
        for r_i in range(hdr_i + 1, len(rows)):
            rw = rows[r_i] + [""] * max(0, width - len(rows[r_i]))
            u = rw[cols["url"]].strip()
            if not u.lower().startswith(("http://", "https://")):
                continue
            if norm_status(rw[cols["status"]]).lower() in ("pitched", "rejected"):
                continue
            da_empty = (cols["da"] is not None
                        and not str(rw[cols["da"]]).strip())
            ss_empty = (cols["ss"] is not None
                        and not str(rw[cols["ss"]]).strip())
            if da_empty or ss_empty:
                h = host_of(u)
                if h:
                    pending_rows.append((r_i + 1, h))

        ordered_hosts, seen_h = [], set()
        for _rn, h in pending_rows + metric_rows:
            if h and h not in seen_h:
                seen_h.add(h)
                ordered_hosts.append(h)
        hosts = ordered_hosts
        host_set = set(hosts)
        pending_hosts = {h for _rn, h in pending_rows}
        report["metrics_pending_hosts"] = sum(
            1 for h in hosts if h in pending_hosts)

        # Rows that may receive values: pending rows first, then the rows
        # checked this run; a row appears once even if it is in both.
        write_rows, seen_r = [], set()
        for rn, h in pending_rows + metric_rows:
            if h in host_set and (rn, h) not in seen_r:
                seen_r.add((rn, h))
                write_rows.append((rn, h))

        if hosts:
            metrics["hosts_attempted"] = len(hosts)
            fetcher = metrics_fetcher if metrics_fetcher is not None else fetch_metrics
            try:
                found = fetcher(hosts) or {}
            except Exception:
                found = {}
            served = set()
            for row_no, h in write_rows:
                entry = found.get(h)
                if not entry:
                    continue
                if entry.get("da") is not None or entry.get("spam") is not None:
                    served.add(h)
                if cols["da"] is not None and entry.get("da") is not None:
                    status_cells.append((row_no, cols["da"], entry["da"]))
                    metrics["da_filled"] += 1
                if cols["ss"] is not None and entry.get("spam") is not None:
                    status_cells.append((row_no, cols["ss"], entry["spam"]))
                    metrics["ss_filled"] += 1
            metrics["failed_hosts"] = [h for h in hosts if h not in served]
            for h in hosts:
                entry = found.get(h)
                if entry and (entry.get("da") is not None or entry.get("spam") is not None):
                    print("metrics | %s | DA %s | SS %s%s" % (
                        h, entry.get("da"), entry.get("spam"),
                        " (dry run - not written)" if dry_run else ""))
                else:
                    print("metrics | %s | no values returned - existing values kept" % h)

    if dry_run:
        print("DRY RUN: nothing was written. Would change %d status cells." % len(status_cells))
    else:
        write_cells(ws, status_cells, "USER_ENTERED")  # dropdown values, and dates so they parse as real dates (matching the extension)
        write_cells(ws, raw_cells, "RAW")
    print("Summary:", dict(stats))
    save_report_phase("phase1", report)
    return {"stats": dict(stats), "status_cells": status_cells, "raw_cells": raw_cells, "cols": cols,
            "metrics": metrics}


def open_worksheet():
    import gspread

    for name in ("GOOGLE_SERVICE_ACCOUNT_JSON", "SHEET_ID"):
        if not os.environ.get(name):
            raise SystemExit("Missing secret/environment variable: %s" % name)
    info = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    gc = gspread.service_account_from_dict(info)
    return gc.open_by_key(os.environ["SHEET_ID"]).worksheet(TAB_NAME)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="check every link now, ignore the 7-day rule")
    ap.add_argument("--dry-run", action="store_true", help="show changes, write nothing")
    ap.add_argument("--no-index", action="store_true",
                    help="skip phase 2 (indexing runs on its own schedule, 13:00 PKT)")
    args = ap.parse_args()
    force = args.force or os.environ.get("FORCE", "").lower() in ("true", "1", "yes")
    dry_run = args.dry_run or os.environ.get("DRY_RUN", "").lower() in ("true", "1", "yes")
    today = datetime.now(timezone.utc).date()
    ws = open_worksheet()
    run(ws, today, force=force, dry_run=dry_run)

    print("\n=== Phase 2: indexing ===")
    if args.no_index or os.environ.get("SKIP_INDEX", "").lower() in ("true", "1", "yes"):
        print("Skipped: the indexing phase runs on its own schedule (13:00 PKT).")
        return 0
    try:
        import check_index

        check_index.run_all(
            ws.spreadsheet, json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]), today,
            force=force, dry_run=dry_run,
        )
    except Exception as e:  # phase 1 is already saved; make the failure visible (red run)
        print("Phase 2 (indexing) failed: %s: %s" % (type(e).__name__, e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
