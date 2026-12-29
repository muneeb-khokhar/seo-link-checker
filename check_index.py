#!/usr/bin/env python3
"""
SEO Link Checker, phase 2: indexing.

Runs on its own schedule (daily, 13:00 PKT) as `python check_index.py`;
phase 1 (check_links.py) runs separately in the morning.

Which rows are looked at
- Backlinks tab only (decided 2026-11-01: the automated checks run on the
  Backlinks tab alone; the other tabs carry no auto-check columns):
  Link status = Live, Index status not Indexed
- Indexed rows leave the rounds. One exception (owner-approved amendment,
  2026-11-10): the slow verify at the end of run_tab re-searches an Indexed
  row once its Last index check is 30+ days old (or was never stamped),
  a few per run. A find refreshes the record; a not-found only plants this
  script's segment of the shared record - Indexed is dropped solely
  through the combined-evidence path, never by this script alone.
  404 / not-live rows are skipped (phase 1 already set them).

How the Index status is decided (fully automatic, from web search evidence)
Every backlink runs on its own dates (owner's flow, 2026-11-01): the
live check happens within 24 hours of the row being added (phase 1),
and indexing rounds start 7 days after the row's Date. One round:
- This script searches two independent sources, Bing and the DuckDuckGo
  HTML results page, each two ways: the exact URL as the query, then
  site:bare-domain with a quoted phrase. Each source answers FOUND (the
  exact URL is in its results), NOT_FOUND (the search worked and the URL
  is not there) or ERROR (the search could not be run). On NOT_FOUND the
  script only records its check in the Auto index note - it never sets
  Non-indexed itself.
- The browser extension then searches Google and Bing the same two
  ways, records its own check in the same note, and checks once more on
  its next hourly cycle. If that second browser check is also not
  found, the extension sets Non-indexed from the combined record.
- Both sources FOUND, or one FOUND and the other ERROR
      -> Index status = Indexed. (Found anywhere, by either checker,
         at any time, marks the row Indexed at once.)
- One FOUND and the other NOT_FOUND (the sources disagree)
      -> no status change; the row is checked again on the next run.
- Both ERROR
      -> nothing changes and no date is stamped; the next run tries
         again. A note carrying a confirmation in progress is left
         untouched, so an engine outage does not break the record.
- A row already Non-indexed is re-checked every 7 days; its fresh
  script check starts a new round (the extension re-checks in the
  script's wake), and any find flips it back to Indexed.
A status is only ever written when the evidence supports it - the
checkers never guess.

This phase runs on its own schedule (daily, 13:00 PKT) via
`python check_index.py`; phase 1 (check_links.py) runs separately in
the morning with SKIP_INDEX set.

Two columns are used on the Backlinks tab (this checker never adds
columns - if one is missing, the tab is skipped and the log says why):
"Last index check" and "Auto index note". The owner's own Notes column is
never touched.

At the end, the run's outcome is saved to report_data.json and the PDF
report step runs (see send_report.py). A report failure never fails the run.
With LINK_CHECK_NO_EMAIL=1 in the environment the report step is skipped:
the day's single report email is sent later by the evening report run
(`python send_report.py`), once the sheet also holds the extension's
results for the day.
"""
import os
import re
import time
from collections import Counter
from datetime import date, timedelta
from urllib.parse import parse_qs, unquote, urlparse

import requests
from bs4 import BeautifulSoup

from check_links import (HEADERS, full_url, clean_header, find_col, norm_status,
                         parse_date, save_report_phase, write_cells)

TABS = [
    {"tab": "Backlinks", "url": "Backlink URL", "status": "Link status", "ok": "Live"},
]

FOUND = "FOUND"
NOT_FOUND = "NOT_FOUND"
ERROR = "ERROR"
TIMEOUT = 20
RECHECK_MARKERS = ("will re-check", "will retry")
FLUSH_EVERY = 25    # settled rows between incremental writes (B3)
VERIFY_CAP = 5      # Indexed rows re-searched per run by the slow verify (B1)
VERIFY_DAYS = 30    # an Indexed row is verify-due once its last index check is this old


# --------------------------------------------------------------------------
# Search evidence
# --------------------------------------------------------------------------
def normalize_url(url):
    """Canonical form for comparing a sheet URL with a search result URL:
    scheme ignored, host lowercased without 'www.', percent-encoding decoded,
    trailing slash and fragment dropped."""
    p = urlparse(unquote((url or "").strip()))
    host = p.netloc.lower().split("@")[-1].split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    path = unquote(p.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    out = host + path
    if p.query:
        out += "?" + p.query
    return out


def _bing_target(href):
    """The real result URL behind a Bing result link (Bing sometimes wraps
    results in a /ck/a redirect whose u= parameter is base64)."""
    href = (href or "").strip()
    if not href:
        return ""
    p = urlparse(href)
    host = p.netloc.lower()
    if "bing.com" in host and "/ck/a" in p.path:
        u = parse_qs(p.query).get("u", [""])[0]
        if u.startswith("a1"):
            try:
                import base64

                return base64.urlsafe_b64decode(u[2:] + "=" * (-len(u[2:]) % 4)).decode("utf-8", "replace")
            except Exception:
                return ""
        return ""
    return href


def _bing_query(query, url):
    """One Bing search for `query`; FOUND when the exact page URL is among
    the results. Returns FOUND / NOT_FOUND / ERROR."""
    try:
        r = requests.get("https://www.bing.com/search",
                         params={"q": query}, headers=HEADERS, timeout=TIMEOUT)
    except Exception:
        return ERROR
    if r is None or r.status_code != 200:
        return ERROR
    html = r.text or ""
    soup = BeautifulSoup(html, "html.parser")
    links = [a.get("href", "") for a in soup.select("li.b_algo h2 a")]
    if not links:
        # A real results page with zero matches still carries the results
        # markup; a block or consent page does not.
        return NOT_FOUND if ("b_results" in html or "b_algo" in html) else ERROR
    want = normalize_url(url)
    for href in links:
        if normalize_url(_bing_target(href)) == want:
            return FOUND
    return NOT_FOUND


def bing_search(url):
    """Way 1: search Bing for the exact page URL."""
    return _bing_query(url, url)


def bing_site_search(url, phrase):
    """Way 2: site:bare-domain with a quoted phrase."""
    return _bing_query('site:%s "%s"' % (bare_host(url), phrase), url)


def _ddg_target(href):
    """The real result URL behind a DuckDuckGo result link (the uddg=
    parameter of its /l/ redirect), or the href itself when direct."""
    href = (href or "").strip()
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    qs = parse_qs(urlparse(href).query)
    if "uddg" in qs:
        return qs["uddg"][0]
    return href


def _ddg_query(query, url):
    """One DuckDuckGo HTML search for `query`; FOUND when the exact page
    URL is among the results. Returns FOUND / NOT_FOUND / ERROR."""
    try:
        r = requests.get("https://html.duckduckgo.com/html/",
                         params={"q": query}, headers=HEADERS, timeout=TIMEOUT)
    except Exception:
        return ERROR
    if r is None or r.status_code != 200:
        return ERROR
    html = r.text or ""
    soup = BeautifulSoup(html, "html.parser")
    links = [a.get("href", "") for a in soup.select("a.result__a")]
    if not links:
        low = html.lower()
        if "no results" in low or "result__a" in html or 'class="results"' in html:
            return NOT_FOUND
        return ERROR
    want = normalize_url(url)
    for href in links:
        if normalize_url(_ddg_target(href)) == want:
            return FOUND
    return NOT_FOUND


def ddg_search(url):
    """Way 1: search the DuckDuckGo HTML page for the exact page URL."""
    return _ddg_query(url, url)


def ddg_site_search(url, phrase):
    """Way 2: site:bare-domain with a quoted phrase."""
    return _ddg_query('site:%s "%s"' % (bare_host(url), phrase), url)


# --------------------------------------------------------------------------
# The second way's phrases (site:bare-domain "phrase")
# --------------------------------------------------------------------------
def bare_host(url):
    """Host for a site: query — bare domain: no scheme, no leading www.
    (a www. prefix would restrict the search to that one subdomain)."""
    host = urlparse(url or "").netloc.lower().split("@")[-1].split(":")[0]
    return host[4:] if host.startswith("www.") else host


def title_phrase(title):
    """Quotable phrase from a page <title>: first segment before a '|'
    separator, quote characters stripped."""
    t = re.sub(r'["“”]', "", title or "")
    t = re.sub(r"\s+", " ", t).strip()
    if " | " in t:
        t = t.split(" | ")[0].strip()
    return t[:120] if _phrase_ok(t) else ""


def slug_phrase(url):
    """Quotable phrase from the URL slug itself — on article/guide URLs
    the slug carries the title words, often plus a unique id."""
    parts = [p for p in urlparse(url or "").path.split("/") if p]
    if not parts:
        return ""
    seg = re.sub(r"\.[a-z0-9]+$", "", parts[-1], flags=re.I)
    seg = re.sub(r"[-_]+", " ", unquote(seg))
    seg = re.sub(r"\s+", " ", seg).strip()
    if not _phrase_ok(seg):
        return ""
    words = seg.split(" ")
    if len(words) > 10:
        seg = " ".join(words[:9] + [words[-1]])
    return seg[:120]


def anchor_phrase(raw):
    """Quotable phrase from the sheet's Keyword/anchor cell — the third
    site: phrase. An anchor that is itself a URL or a bare domain (a
    naked-URL anchor) still yields a phrase, derived from that URL:
    its slug phrase when the URL has one, otherwise its bare host.
    Only a value that cannot be parsed as a URL at all yields ''."""
    t = re.sub(r'["“”]', "", raw or "")
    t = re.sub(r"\s+", " ", t).strip()
    if "://" in t or t.lower().startswith("www.") or \
            re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", t):
        url = t if "://" in t else "https://" + t
        return slug_phrase(url) or bare_host(url)
    return t[:120] if _phrase_ok(t) else ""


def _phrase_ok(phrase):
    """A phrase is usable when it is long enough to be specific: at
    least 8 characters, or at least two words totalling 5+."""
    return len(phrase) >= 8 or (" " in phrase and len(phrase) >= 5)


def fetch_title(url):
    """The page's <title>, or '' when the page cannot be read (blocked,
    down, ...). Best-effort only: the slug phrase still applies."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=12)
    except Exception:
        return ""
    if r is None or r.status_code != 200:
        return ""
    try:
        soup = BeautifulSoup(r.text or "", "html.parser")
        return soup.title.get_text() if soup.title else ""
    except Exception:
        return ""


def _second_way(engine_fn, url, phrases, state):
    """Run one engine's site: phrase searches until the page is found.
    A clean full pass settles the state as NOT_FOUND (even when way 1
    errored — the engine demonstrably answered); an error after a clean
    answer means the net never completed, so the state becomes ERROR
    and the row is retried on the next run instead of counting a miss."""
    clean = False
    for phrase in phrases:
        r = engine_fn(url, phrase)
        if r == FOUND:
            return FOUND
        if r == NOT_FOUND:
            clean = True
        elif r == ERROR and clean:
            return ERROR
    return NOT_FOUND if clean else state


# --------------------------------------------------------------------------
# Why a page might not be indexed (explanations for the note — these
# never change a verdict, they only explain a not-found result)
# --------------------------------------------------------------------------
def _get(url, timeout=12):
    """(status, text) for a GET; (None, '') when the request itself
    failed (network, timeout)."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
    except Exception:
        return None, ""
    if r is None:
        return None, ""
    return r.status_code, (r.text or "")


def sitemap_entries_from_robots(robots_text):
    """The sitemap locations a site declares in its robots.txt — the
    site itself says where its sitemaps live, and they are not always
    at /sitemap.xml (Medium's is /sitemap/sitemap.xml)."""
    out = []
    for line in (robots_text or "").splitlines():
        m = re.match(r"\s*sitemap:\s*(\S+)\s*$", line, flags=re.I)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def _robots_blocked(robots_text, url):
    """Whether this robots.txt content blocks the page for the crawlers
    that matter (*, Googlebot, Bingbot). Longest match wins; an Allow
    beats a Disallow of the same length."""
    path = urlparse(url).path or "/"
    groups, current = [], None
    for raw_line in (robots_text or "").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, value = line.split(":", 1)
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if current is None or current["rules"]:
                current = {"agents": [], "rules": []}
                groups.append(current)
            current["agents"].append(value.lower())
        elif field in ("disallow", "allow") and current is not None:
            current["rules"].append((field == "allow", value))
    best = None
    for g in groups:
        if not any(a in ("*", "googlebot", "bingbot") for a in g["agents"]):
            continue
        for allow, rule_path in g["rules"]:
            if not rule_path or not path.startswith(rule_path):
                continue
            if best is None or len(rule_path) > best[0] or (len(rule_path) == best[0] and allow):
                best = (len(rule_path), allow)
    return bool(best) and not best[1]


def robots_state(url):
    """(blocked, entries) from ONE robots.txt fetch. blocked is True /
    False when the answer is known — a 404 means the site simply has no
    robots rules (False) — and None when robots.txt could not be read
    at all (network error or a server error). entries are the sitemap
    locations the file declares."""
    p = urlparse(url)
    status, text = _get("%s://%s/robots.txt" % (p.scheme, p.netloc), timeout=10)
    if status is None or status >= 500:
        return None, []
    if status == 404:
        return False, []
    if status != 200:
        return None, []
    return _robots_blocked(text, url), sitemap_entries_from_robots(text)


def robots_blocks(url):
    """True / False / None — see robots_state."""
    return robots_state(url)[0]


def pdf_index_blocked(url):
    """Whether the hosting site forbids indexing this PDF file: an
    X-Robots-Tag: noindex header on the file itself, or a robots.txt
    rule disallowing its path. True = forbidden (no round is run);
    False = nothing forbids it, so the search round measures the
    site's behaviour; None = could not be told either way."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        if r is not None and "noindex" in (r.headers.get("X-Robots-Tag") or "").lower():
            return True
    except Exception:
        pass
    blocked = robots_blocks(url)
    if blocked is not None:
        return blocked
    return None


def _xml_unescape(text):
    return (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&quot;", '"').replace("&apos;", "'"))


def _sitemap_locs(text):
    return [m.strip() for m in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", text or "")]


_MONTHS_SHORT = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
                 "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}


def parse_sheet_date(raw):
    """A sheet date cell ('29-Oct-2026', '2026-10-29', '29/10/2026') as
    'YYYYMMDD'; '' when it cannot be understood."""
    text = (raw or "").strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        return "%04d%02d%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"^(\d{1,2})[-/ ]([A-Za-z]{3,})[-/ ](\d{4})", text)
    if m and m.group(2)[:3].lower() in _MONTHS_SHORT:
        return "%04d%02d%02d" % (int(m.group(3)), _MONTHS_SHORT[m.group(2)[:3].lower()], int(m.group(1)))
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})", text)
    if m:
        return "%04d%02d%02d" % (int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return ""


def sitemap_window_days(created_ymd):
    """The sitemap days to look at for a page created on `created_ymd`
    ('YYYYMMDD'): the day itself first, then the days around it — 2
    days before (early listing, time zones) and 7 days after (sitemap
    generation often lags) — nearest first."""
    if not re.match(r"^\d{8}$", created_ymd or ""):
        return []
    base = date(int(created_ymd[:4]), int(created_ymd[4:6]), int(created_ymd[6:8]))
    return [(base + timedelta(days=o)).strftime("%Y%m%d")
            for o in (0, 1, -1, 2, -2, 3, 4, 5, 6, 7)]


def pick_sitemap_children(child_urls, cap_dated=12, cap_plain=4, window_days=None):
    """(selected, complete) — which child sitemaps of an index to read.
    Without a window: dated children (posts-2026-10-29.xml) newest
    first, capped. With a window (from the sheet's creation date): only
    the dated children inside the window — a page cannot be listed
    before it existed — nearest day first, post-named files first
    within a day. `complete` is what a firm NOT_LISTED answer
    requires."""
    dated, plain = [], []
    for u in child_urls or []:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", u)
        if m:
            dated.append((m.group(1) + m.group(2) + m.group(3), u))
        else:
            plain.append(u)
    if window_days:
        in_window = [x for x in dated if x[0] in window_days]
        in_window.sort(key=lambda x: (window_days.index(x[0]), 0 if "post" in x[1] else 1))
        picked_dated = [u for _, u in in_window[:24]]
        dated_covered = len(picked_dated) == len(in_window)
    else:
        dated.sort(key=lambda x: x[0], reverse=True)
        picked_dated = [u for _, u in dated[:cap_dated]]
        dated_covered = len(picked_dated) == len(dated)
    picked_plain = plain[:cap_plain]
    return picked_dated + picked_plain, dated_covered and len(picked_plain) == len(plain)


def _sitemap_entry_outcome(entry_url, url, window_days=None):
    """LISTED / NOT_LISTED / PARTIAL / UNREADABLE for one sitemap
    location. An index is followed one level."""
    status, text = _get(entry_url)
    if status != 200 or not text:
        return "UNREADABLE"
    want = normalize_url(url)

    def listed(body):
        return any(normalize_url(_xml_unescape(loc)) == want for loc in _sitemap_locs(body))

    if listed(text):
        return "LISTED"
    if "<sitemapindex" not in text:
        return "NOT_LISTED"
    selected, complete = pick_sitemap_children(_sitemap_locs(text), window_days=window_days)
    for child in selected:
        c_status, c_text = _get(child)
        if c_status != 200:
            return "PARTIAL"  # some files stayed unread
        if listed(c_text):
            return "LISTED"
    return "NOT_LISTED" if complete else "PARTIAL"


def sitemap_state(url, entries=None, created_raw=""):
    """LISTED / NOT_LISTED / PARTIAL / UNKNOWN — whether the page
    appears in the site's sitemap, read from the locations robots.txt
    declares (or /sitemap.xml when it declares none). A sitemap lists
    the pages a site asks search engines to crawl; being listed is NOT
    proof of indexing, and not being listed is a common reason a page
    never gets indexed. PARTIAL means a large sitemap was narrowed to
    its most recent files and the page was not found there; UNKNOWN
    means the sitemap could not be read at all."""
    if entries is None:
        entries = robots_state(url)[1]
    if not entries:
        p = urlparse(url)
        entries = ["%s://%s/sitemap.xml" % (p.scheme, p.netloc)]
    window_days = sitemap_window_days(parse_sheet_date(created_raw))
    saw_complete = saw_partial = saw_unreadable = False
    for entry in entries[:2]:
        r = _sitemap_entry_outcome(entry, url, window_days)
        if r == "LISTED":
            return "LISTED"
        if r == "NOT_LISTED":
            saw_complete = True
        elif r == "PARTIAL":
            saw_partial = True
        else:
            saw_unreadable = True
    if saw_complete and not saw_partial and not saw_unreadable:
        return "NOT_LISTED"
    if saw_partial or saw_complete:
        return "PARTIAL"
    return "UNKNOWN"


def page_explainer(url, created_raw=""):
    """Explanation suffix for a not-found note. Every diagnostic that
    runs ends in a written outcome — a fact, or an explicit 'could not
    be read' — never silence."""
    out = ""
    blocked, entries = robots_state(url)
    if blocked:
        out += " The site's rules file (robots.txt) tells search engines not to visit this page, which can stop it from being indexed."
    elif blocked is None:
        out += " The site's rules file (robots.txt) could not be read."
    sm = sitemap_state(url, entries, created_raw)
    if sm == "LISTED":
        out += " The page is listed in the site's sitemap."
    elif sm == "NOT_LISTED":
        out += " The page is not listed in the site's sitemap, which can stop it from being indexed."
    elif sm == "PARTIAL":
        if parse_sheet_date(created_raw):
            out += " The page was not found in the sitemap files from around the date the page was added."
        else:
            out += " The page was not found in the newest sitemap files."
    else:
        out += " The site's sitemap could not be read, so this could not be checked."
    return out


# Pages every working search engine has indexed for years. An engine that
# cannot find even one of these from this network is not answering
# honestly (a stripped or bot-only results page), so its "not found" is
# worth nothing. Seen 2026-12-28 from GitHub's network: Bing answers any
# exact-URL or site: search with unrelated pages (Amazon, Flipkart, ...) and
# DuckDuckGo does not answer, so every row looked "not found".
CANARIES = ("https://en.wikipedia.org/wiki/Backlink",
            "https://moz.com/learn/seo/domain-authority",
            "https://developer.mozilla.org/en-US/docs/Web/HTML")
CANARIES_NEEDED = 2
_ENGINE_OK = {"bing": True, "ddg": True}


def probe_engines(bing=None, ddg=None):
    """Set and return which engines can be trusted in this run: an engine
    must find most of the well-known inner pages above."""
    for name, fn in (("bing", bing or bing_search), ("ddg", ddg or ddg_search)):
        answers = [fn(u) for u in CANARIES]
        _ENGINE_OK[name] = answers.count(FOUND) >= CANARIES_NEEDED
        print("index engines | %s | %s (%s)" % (
            name, "working" if _ENGINE_OK[name] else "NOT usable from here today", ", ".join(answers)))
    return dict(_ENGINE_OK)


def search_evidence(url, keyword=""):
    """(bing, ddg) - each FOUND / NOT_FOUND / ERROR. Never raises.
    Two ways per engine: the exact URL as the query first; only when
    that does not find the page, site:bare-domain with a quoted phrase
    (the page title when it can be read, the URL slug, and the sheet's
    Keyword/anchor), still matching the exact URL among the results."""
    bing = bing_search(url) if _ENGINE_OK["bing"] else ERROR
    ddg = ddg_search(url) if _ENGINE_OK["ddg"] else ERROR
    if bing == FOUND and ddg == FOUND:
        return bing, ddg
    phrases = []
    tp = title_phrase(fetch_title(url))
    if tp:
        phrases.append(tp)
    sp = slug_phrase(url)
    if sp and sp != tp:
        phrases.append(sp)
    ap = anchor_phrase(keyword)
    if ap and ap not in phrases:
        phrases.append(ap)
    if phrases:
        if bing != FOUND and _ENGINE_OK["bing"]:
            bing = _second_way(bing_site_search, url, phrases, bing)
        if ddg != FOUND and _ENGINE_OK["ddg"]:
            ddg = _second_way(ddg_site_search, url, phrases, ddg)
    return bing, ddg


# --------------------------------------------------------------------------
# The shared confirmation record (kept in the Auto index note by both
# checkers). Canonical segments either side can read back:
#   script:  the note leads with "<date> Not found in web search (Bing,
#            DuckDuckGo) ..." when the script wrote last, or carries
#            "Script check (Bing, DuckDuckGo) not found on <date>."
#   browser: "Browser check (Google, Bing): not found on <d1>[ and <d2>]."
# Each writer preserves the other side's segment when it rewrites the
# note, so the record survives whoever wrote last.
# --------------------------------------------------------------------------
_SCRIPT_LEAD = re.compile(r"^(\d{4}-\d{2}-\d{2}) Not found in web search \(Bing, DuckDuckGo\)")
_SCRIPT_STILL = re.compile(r"^(\d{4}-\d{2}-\d{2}) Non-indexed — still not found in web search \(Bing, DuckDuckGo\)")
_SCRIPT_KEPT = re.compile(r"Script check \(Bing, DuckDuckGo\) not found on (\d{4}-\d{2}-\d{2})")
_BROWSER_SEG = re.compile(r"Browser check \(Google, Bing\): not found on [0-9]{4}-[0-9]{2}-[0-9]{2}(?: and [0-9]{4}-[0-9]{2}-[0-9]{2})?\.")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def script_date(note):
    """Date of the script's latest recorded check in the note, or ''."""
    text = note or ""
    m = _SCRIPT_LEAD.search(text) or _SCRIPT_STILL.search(text) or _SCRIPT_KEPT.search(text)
    return m.group(1) if m else ""


def browser_segment(note):
    """The canonical browser segment, verbatim, or ''."""
    m = _BROWSER_SEG.search(note or "")
    return m.group(0) if m else ""


def browser_dates(note):
    """The browser check dates recorded in the canonical segment."""
    seg = browser_segment(note)
    return _DATE.findall(seg) if seg else []


# --------------------------------------------------------------------------
# Sheet work
# --------------------------------------------------------------------------
def run_tab(ws, cfg, today, force=False, dry_run=False, recheck_days=7, pause=0.2, checker=search_evidence, explainer=page_explainer,
            verify_cap=VERIFY_CAP, verify_days=VERIFY_DAYS, deadline=None):
    rows = ws.get_all_values()
    hdr_i = None
    for i, row in enumerate(rows[:15]):
        if (find_col(row, cfg["url"]) is not None and find_col(row, cfg["status"]) is not None
                and find_col(row, "Index status") is not None):
            hdr_i = i
            break
    if hdr_i is None:
        print("[%s] header row not found, skipped." % cfg["tab"])
        return None

    base = {
        "url": find_col(rows[hdr_i], cfg["url"]),
        "status": find_col(rows[hdr_i], cfg["status"]),
        "index": find_col(rows[hdr_i], "Index status"),
        "date": find_col(rows[hdr_i], "Date"),
    }
    t_col = find_col(rows[hdr_i], "Type")
    cn_col = find_col(rows[hdr_i], "Auto check note")
    tgt_col = find_col(rows[hdr_i], "Target page")
    kw_col = find_col(rows[hdr_i], "Keyword")
    last_i = find_col(rows[hdr_i], "Last index check")
    note_i = find_col(rows[hdr_i], "Auto index note")
    if last_i is None or note_i is None:
        # The sheet's layout belongs to its owner: this checker writes only
        # inside its own existing columns and NEVER adds columns or changes
        # the layout. A missing column means the tab is skipped, loudly.
        missing = [label for label, i in (("Last index check", last_i), ("Auto index note", note_i)) if i is None]
        print("[%s] column(s) not found: %s - tab skipped, nothing written." % (cfg["tab"], ", ".join(missing)))
        return None
    cols = {"last": last_i, "note": note_i}
    width = max([len(r) for r in rows] + [0])
    cols.update(base)

    ue, raw = [], []  # (row_number, col_index, value)
    stats = Counter()
    report = {"tab": cfg["tab"], "checked": 0, "indexed": 0, "non_indexed": 0,
              "waiting": 0, "conflict": 0, "error_retry": 0,
              "indexed_rows": [], "non_indexed_rows": [], "waiting_rows": []}
    stamp = today.isoformat()

    written = {"ue": 0, "raw": 0}  # B3: how much of ue/raw is already in the sheet
    settled_since_flush = 0

    def flush():
        """B3: write the cells settled so far, every FLUSH_EVERY settled
        rows, so a failure later in the run cannot lose them. The ue/raw
        lists themselves stay complete - they are the run's record and
        this function's return value; only the not-yet-written tail is
        sent. A dry run writes nothing, ever, and its would-change total
        still counts every cell."""
        if dry_run:
            return
        if len(ue) > written["ue"]:
            write_cells(ws, ue[written["ue"]:], "USER_ENTERED")  # Index status dropdown values, and the date so it parses as a real date (matching the extension)
            written["ue"] = len(ue)
        if len(raw) > written["raw"]:
            write_cells(ws, raw[written["raw"]:], "RAW")
            written["raw"] = len(raw)
        save_report_phase("phase2", {"tabs": {cfg["tab"]: report}})

    def note_settled():
        """Count one settled row; flush at the chunk boundary."""
        nonlocal settled_since_flush
        settled_since_flush += 1
        if settled_since_flush >= FLUSH_EVERY:
            settled_since_flush = 0
            flush()

    # Longest-unchecked first: the time budget used to stop this loop at
    # the same place every day, so the newest rows never got their turn.
    def _age_key(i):
        r = rows[i]
        last = parse_date(r[cols["last"]]) if cols["last"] < len(r) else None
        return (last or date.min, i)

    for r_i in sorted(range(hdr_i + 1, len(rows)), key=_age_key):
        row = rows[r_i] + [""] * max(0, width - len(rows[r_i]))
        url = full_url(row[cols["url"]])
        if not url.lower().startswith(("http://", "https://")):
            continue
        row_no = r_i + 1
        status_now = norm_status(row[cols["status"]])
        index_now = row[cols["index"]].strip()
        note_now = row[cols["note"]].strip()
        keyword = row[kw_col].strip() if kw_col is not None else ""
        eligible = status_now.lower() == cfg["ok"].lower()
        if not eligible or index_now.lower() == "indexed":
            continue  # Indexed rows are never checked again; others are phase 1's job

        row_type = row[t_col].strip().lower() if t_col is not None else ""
        if row_type == "social bookmarking":
            stats["skipped_type"] += 1
            continue  # live check only - indexing is off for bookmarks (owner's rule)
        if row_type == "forum":
            stats["skipped_type"] += 1
            continue  # a forum row's index status follows its comment link, not search
        if row_type == "community":
            tgt = row[tgt_col].strip() if tgt_col is not None else ""
            # A community comment row carries the comment TEXT in the
            # Target cell (not a URL) - its index status follows the
            # comment evidence, never search.
            if (tgt and not tgt.lower().startswith(("http://", "https://"))) or \
               (cn_col is not None and "comment link found" in row[cn_col].lower()):
                stats["skipped_type"] += 1
                continue
        # A comment row of any other type: phase 1 detects comment rows
        # by the Target cell as well as by Type, so a row of any type
        # whose Target cell holds the owner's comment TEXT (not a bare
        # URL) is a comment row - its index status follows the comment
        # evidence, never search, exactly like the rows above.
        tgt = row[tgt_col].strip() if tgt_col is not None else ""
        if tgt and not tgt.lower().startswith(("http://", "https://")):
            stats["skipped_type"] += 1
            continue

        last = parse_date(row[cols["last"]])
        # A row inside a round is due daily. The script's own waiting
        # notes say so ("will re-check" / "will retry"); a note carrying
        # the browser's canonical segment means the extension has done
        # its check and the round is now waiting on THIS script (B4) -
        # without this, the extension's Last index check stamps push
        # the script's turn a full 7 days out and the round idles. A
        # settled row's note is prose with no canonical segment, so
        # settled rows keep their 7-day rhythm.
        daily = any(m in note_now.lower() for m in RECHECK_MARKERS) or bool(browser_segment(note_now))
        if not force and not daily and last and (today - last).days < recheck_days:
            stats["not_due"] += 1
            continue
        if not force and not last and not script_date(note_now) and not browser_segment(note_now):
            # Indexing rounds start 7 days after the row's own Date
            # (owner's flow). A row already inside a round has a check
            # date or a recorded segment and is never held by this gate.
            created_ymd = parse_sheet_date(row[cols["date"]]) if cols.get("date") is not None else ""
            created = None
            if created_ymd:
                try:
                    created = date(int(created_ymd[:4]), int(created_ymd[4:6]), int(created_ymd[6:8]))
                except ValueError:
                    created = None
            if created and (today - created).days < 7:
                stats["not_due"] += 1
                continue

        if url.lower().split("?")[0].split("#")[0].endswith(".pdf") and pdf_index_blocked(url):
            # The site itself forbids indexing this file: no round and
            # no status - just the record, re-evaluated on the weekly
            # pass in case the site's rules change.
            stats["skipped_type"] += 1
            if "does not allow indexing" not in note_now:
                raw.append((row_no, cols["note"], "%s Index check skipped: the site does not "
                            "allow indexing of this file." % stamp))
                ue.append((row_no, cols["last"], stamp))
            note_settled()
            continue

        if deadline is not None and time.time() > deadline:
            # The run's indexing budget is spent. This phase once ran
            # unbounded until the workflow's 2-hour job cap killed the
            # whole run (2026-12-09: the check run was cancelled in
            # this phase, so the day's metrics stats and report data
            # never reached the report run). Rows not reached keep
            # their place in the round rhythm and are picked up by
            # the next run; nothing is decided for them here.
            stats["budget_stopped"] += 1
            print("row %d | %s | left for the next run: the indexing time budget is used up"
                  % (row_no, url[:70]))
            break

        # With a Keyword/anchor on the row it rides along: the real
        # checker turns it into a third site: phrase. Without one the
        # checker is called exactly as before.
        try:
            if keyword:
                bing, ddg = checker(url, keyword)
            else:
                bing, ddg = checker(url)
        except Exception as e:
            # B3 isolation: one row's failure must not lose the whole
            # run. A thrown check is treated exactly like both sources
            # answering ERROR below - nothing is decided, an existing
            # confirmation record is left untouched, the row is
            # retried on a later run.
            print("row %d | %s | check could not be finished (%s: %s); treated as no answer"
                  % (row_no, url[:70], type(e).__name__, e))
            bing, ddg = ERROR, ERROR
        time.sleep(pause)
        report["checked"] += 1
        found = [s for s in (bing, ddg) if s == FOUND]
        missing = [s for s in (bing, ddg) if s == NOT_FOUND]

        if found and missing:
            stats["conflict"] += 1
            report["conflict"] += 1
            report["waiting"] += 1
            report["waiting_rows"].append({"url": url, "reason": "The two searches gave different answers."})
            raw.append((row_no, cols["note"], "%s Index check: the two searches gave different answers, so nothing was changed — will re-check." % stamp))
            ue.append((row_no, cols["last"], stamp))
            action = "CONFLICT bing=%s ddg=%s, no status change" % (bing, ddg)
        elif found:
            n = len(found)
            stats["indexed"] += 1
            report["indexed"] += 1
            report["indexed_rows"].append({"url": url})
            ue.append((row_no, cols["index"], "Indexed"))
            raw.append((row_no, cols["note"], "%s Indexed — the page was found in web search (%s)."
                        % (stamp, "both searches found it" if n == 2 else "one search found it; the other search could not be checked")))
            ue.append((row_no, cols["last"], stamp))
            action = "INDEXED bing=%s ddg=%s" % (bing, ddg)
        elif missing:
            created_raw = row[cols["date"]].strip() if cols.get("date") is not None else ""
            try:
                suffix = explainer(url, created_raw)
            except Exception:
                suffix = ""
            bseg = browser_segment(note_now)
            bseg_txt = (" " + bseg) if bseg else ""
            if index_now.lower() == "non-indexed":
                # Already decided: a fresh not-found refreshes the
                # record, restarts the 7-day rhythm, and starts a new
                # round — the extension re-checks in the script's wake.
                stats["non_indexed"] += 1
                report["non_indexed"] += 1
                raw.append((row_no, cols["note"], "%s Non-indexed — still not found in web search "
                            "(Bing, DuckDuckGo). It will be re-checked every 7 days until it is indexed.%s%s"
                            % (stamp, bseg_txt, suffix)))
                ue.append((row_no, cols["last"], stamp))
                action = "STILL NON-INDEXED bing=%s ddg=%s" % (bing, ddg)
            else:
                # The script records its check and waits: the browser
                # extension (Google + Bing) checks next, twice, and is
                # the one that sets Non-indexed from the full record.
                stats["waiting"] += 1
                report["waiting"] += 1
                report["waiting_rows"].append({
                    "url": url,
                    "reason": "Not found by the script check; the Google check in your browser is still to come.",
                })
                raw.append((row_no, cols["note"], "%s Not found in web search (Bing, DuckDuckGo) — "
                            "the Google check in your browser is still to come; will re-check.%s%s"
                            % (stamp, bseg_txt, suffix)))
                ue.append((row_no, cols["last"], stamp))
                action = "NOT FOUND — recorded, browser check next bing=%s ddg=%s" % (bing, ddg)
        else:  # both sources ERROR - nothing is decided, retry on a later run
            stats["error_retry"] += 1
            report["error_retry"] += 1
            if not script_date(note_now) and not browser_segment(note_now):
                raw.append((row_no, cols["note"], "%s Index check could not be done: the searches gave no answer — will retry." % stamp))
            # With a confirmation record in the note it is left exactly
            # as it was: an engine outage must not break the record.
            action = "ERROR bing=%s ddg=%s, untouched" % (bing, ddg)
        print("row %d | %s | %s" % (row_no, url[:70], action))
        note_settled()

    # ------------------------------------------------------------------
    # B1: the Indexed slow verify (owner-approved amendment, 2026-11-10,
    # to "once Indexed, checks stop"). An Indexed row whose Last index
    # check is verify_days old - or was never stamped - is re-searched,
    # oldest first, a few per run: a wrong Indexed must not stay wrong
    # forever, and a right one costs one search a month. The verify uses
    # only the existing note wordings and NEVER drops Indexed on its own
    # evidence: a find refreshes the Indexed note and the clock; a
    # not-found plants the normal waiting record (this script's segment
    # of the shared confirmation record), and the row can only be
    # settled Non-indexed later through the existing combined-evidence
    # path, when the browser extension's own checks join the record -
    # exactly the evidence a Pending row needs. The main loop above
    # still never touches Indexed rows; this branch is the only door.
    def verify_excluded(row):
        """The normal queue's type exclusions, for a candidate row."""
        rt = row[t_col].strip().lower() if t_col is not None else ""
        if rt in ("social bookmarking", "forum"):
            return True
        tgt = row[tgt_col].strip() if tgt_col is not None else ""
        if rt == "community" and (
                (tgt and not tgt.lower().startswith(("http://", "https://")))
                or (cn_col is not None and "comment link found" in row[cn_col].lower())):
            return True
        return bool(tgt and not tgt.lower().startswith(("http://", "https://")))

    candidates = []
    for r_i in range(hdr_i + 1, len(rows)):
        row = rows[r_i] + [""] * max(0, width - len(rows[r_i]))
        url = full_url(row[cols["url"]])
        if not url.lower().startswith(("http://", "https://")):
            continue
        if norm_status(row[cols["status"]]).lower() != cfg["ok"].lower():
            continue
        if row[cols["index"]].strip().lower() != "indexed":
            continue
        if verify_excluded(row):
            continue
        v_last = parse_date(row[cols["last"]])
        if v_last and (today - v_last).days < verify_days:
            continue
        candidates.append((v_last or date.min, r_i))
    candidates.sort(key=lambda c: (c[0], c[1]))

    verified = 0
    for _v_last, r_i in candidates:
        if verified >= verify_cap:
            break
        row = rows[r_i] + [""] * max(0, width - len(rows[r_i]))
        row_no = r_i + 1
        url = full_url(row[cols["url"]])
        if url.lower().split("?")[0].split("#")[0].endswith(".pdf") and pdf_index_blocked(url):
            # The site's own gate forbids indexing this file, so there
            # is no search round to verify with. The row keeps its
            # status and stays a candidate for a later run.
            stats["verify_skipped_gate"] += 1
            continue
        note_now = row[cols["note"]].strip()
        keyword = row[kw_col].strip() if kw_col is not None else ""
        try:
            if keyword:
                bing, ddg = checker(url, keyword)
            else:
                bing, ddg = checker(url)
        except Exception as e:
            print("row %d | %s | verify check could not be finished (%s: %s); treated as no answer"
                  % (row_no, url[:70], type(e).__name__, e))
            bing, ddg = ERROR, ERROR
        time.sleep(pause)
        verified += 1
        found = [s for s in (bing, ddg) if s == FOUND]
        missing = [s for s in (bing, ddg) if s == NOT_FOUND]
        if found and missing:
            stats["verify_conflict"] += 1
            raw.append((row_no, cols["note"], "%s Index check: the two searches gave different answers, so nothing was changed — will re-check." % stamp))
            ue.append((row_no, cols["last"], stamp))
            action = "VERIFY CONFLICT bing=%s ddg=%s, Indexed kept" % (bing, ddg)
        elif found:
            n = len(found)
            stats["verify_found"] += 1
            raw.append((row_no, cols["note"], "%s Indexed — the page was found in web search (%s)."
                        % (stamp, "both searches found it" if n == 2 else "one search found it; the other search could not be checked")))
            ue.append((row_no, cols["last"], stamp))
            action = "VERIFY FOUND bing=%s ddg=%s, Indexed confirmed" % (bing, ddg)
        elif missing:
            created_raw = row[cols["date"]].strip() if cols.get("date") is not None else ""
            try:
                suffix = explainer(url, created_raw)
            except Exception:
                suffix = ""
            bseg = browser_segment(note_now)
            bseg_txt = (" " + bseg) if bseg else ""
            stats["verify_not_found"] += 1
            raw.append((row_no, cols["note"], "%s Not found in web search (Bing, DuckDuckGo) — "
                        "the Google check in your browser is still to come; will re-check.%s%s"
                        % (stamp, bseg_txt, suffix)))
            ue.append((row_no, cols["last"], stamp))
            action = "VERIFY NOT FOUND bing=%s ddg=%s, Indexed kept - browser confirmation next" % (bing, ddg)
        else:  # both ERROR - nothing decided, the record is left as it stands
            stats["verify_error"] += 1
            if not script_date(note_now) and not browser_segment(note_now):
                raw.append((row_no, cols["note"], "%s Index check could not be done: the searches gave no answer — will retry." % stamp))
            action = "VERIFY ERROR bing=%s ddg=%s, untouched" % (bing, ddg)
        print("row %d | %s | %s" % (row_no, url[:70], action))
        note_settled()

    if dry_run:
        print("DRY RUN: nothing was written. Would change %d Index status cells." % len(ue))
    else:
        flush()  # whatever the chunked flushes have not written yet
    print("[%s] summary: %s" % (cfg["tab"], dict(stats)))
    return {"stats": dict(stats), "ue": ue, "raw": raw, "cols": cols, "report": report}


def run_all(spreadsheet, info, today, force=False, dry_run=False, max_seconds=None):
    # `info` (the service account JSON) is accepted only so check_links.py can
    # keep calling this the same way; phase 2 does not use Search Console.
    # max_seconds bounds the WHOLE phase across all tabs (see the
    # budget stop in run_tab); None keeps the old unbounded behaviour
    # for direct callers.
    deadline = (time.time() + max_seconds) if max_seconds else None
    results = {}
    report_tabs = {}
    if not any(probe_engines().values()):
        print("Index checks skipped: no search engine can be trusted from here today, "
              "so no row's Index status or note was touched.")
        save_report_phase("phase2", {"tabs": {}})
        return results
    if os.environ.get("ONLY_ROWS", "").strip():
        return results  # a targeted phase 1 test
    for cfg in TABS:
        try:
            ws = spreadsheet.worksheet(cfg["tab"])
        except Exception:
            print("[%s] tab not found, skipped." % cfg["tab"])
            continue
        print("\n[%s]" % cfg["tab"])
        res = run_tab(ws, cfg, today, force=force, dry_run=dry_run, deadline=deadline)
        results[cfg["tab"]] = res
        if res is not None:
            report_tabs[cfg["tab"]] = res["report"]
    save_report_phase("phase2", {"tabs": report_tabs})

    # The PDF report is a side product: it must never fail the run. The
    # 12:30 check workflow sets LINK_CHECK_NO_EMAIL=1: the checks write the
    # sheet but send no email - the day's single report email is sent later
    # by the evening report run (python send_report.py), once the sheet
    # also holds the extension's results for the day. Without the variable
    # the report step runs here as before.
    if os.environ.get("LINK_CHECK_NO_EMAIL", "").strip() == "1":
        print("Report email skipped: it is sent by the evening report run.")
    else:
        try:
            import send_report

            send_report.main(dry_run=dry_run)
        except Exception as e:
            print("Report step failed (the check itself is complete): %s: %s" % (type(e).__name__, e))
    return results


# --------------------------------------------------------------------------
# Standalone entry point (the 13:00 PKT indexing workflow runs this file
# directly; check_links.py no longer chains into phase 2 there)
# --------------------------------------------------------------------------
def _open_spreadsheet():
    import json
    import os

    import gspread

    for name in ("GOOGLE_SERVICE_ACCOUNT_JSON", "SHEET_ID"):
        if not os.environ.get(name):
            raise SystemExit("Missing secret/environment variable: %s" % name)
    info = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    gc = gspread.service_account_from_dict(info)
    return gc.open_by_key(os.environ["SHEET_ID"]), info


def main():
    import argparse
    import os
    from datetime import datetime, timezone

    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="check every row now, ignore the 7-day rule")
    ap.add_argument("--dry-run", action="store_true", help="show changes, write nothing")
    args = ap.parse_args()
    force = args.force or os.environ.get("FORCE", "").lower() in ("true", "1", "yes")
    dry_run = args.dry_run or os.environ.get("DRY_RUN", "").lower() in ("true", "1", "yes")
    today = datetime.now(timezone.utc).date()
    spreadsheet, info = _open_spreadsheet()
    run_all(spreadsheet, info, today, force=force, dry_run=dry_run)
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
