#!/usr/bin/env python3
"""
SEO Link Checker, phase 1: live / 404.

Reads the "Backlinks" tab of the SEO Report Workbook, checks every link that is
due (never checked, or last checked 3 or more days ago) and writes the result back.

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
  (Playwright), and after that once through a public reader service. The
  same ladder also runs when the plain fetch gets no answer at all (the
  connection itself failed on every attempt): a site that refuses this
  script's connections may still open in a browser, and the reader
  fetches from its own network; only when no rung could see the page
  does the row stay 'retry' as before. If a
  method did obtain the page's content, the page-alive rule above decides
  (Live with the explanatory note when the link is missing). The verdict
  stays manual only when no method could see the page at all - a page
  that was never seen is never guessed Live. A bot-check / challenge
  page is never solved or bypassed; it just means the verdict stays
  manual. A page that opens as a challenge in the browser is first
  re-read after staged waits (8s, 12s, 15s, 15s - the extension's
  rhythm), because many interstitials clear on their own; a page still
  challenged after the waits stays manual exactly as before.
- A row whose check ends unconfirmed ('retry', or 'manual' for a
  transient reason) is looked at once more in the SAME run, after a
  two-minute pause, before the run moves on (at most 15 such rows):
  a settled second look wins, a second look with different evidence
  wins, and a second failure the same way leaves the first outcome
  untouched. Two outcomes never take the second look: the comment
  grey-zone probable and a comment's day-1 miss - both are
  unconfirmed by design and already have their own next step.
- A 404 settled by the wrong-landing rule (the page now opens the
  site's home page, a login page, or a different page in two different
  ways) may add one sentence naming a similar page from the site's own
  sitemap, when exactly one strong candidate exists - a pointer so
  the owner can re-point the row at the moved page. It never changes
  the verdict, and no sentence is added when there are zero or
  several candidates.
- Rows whose last verdict was unconfirmed (the Auto check note says
  "Manual check" or "Check by hand") are due again on EVERY run until they
  get a confirmed verdict (Live or 404). Confirmed rows keep the 3-day rule
  (owner, 2026-11-29: shortened from 7 days, and it covers the whole sheet -
  every confirmed row comes due again 3 days after its last check).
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
- Visual check (owner, 2026-11-10): some PDF / image placements carry
  the backlink only as pixels - no readable text and no clickable link,
  but the URL or anchor can be seen in the rendered document or image.
  When an image-only PDF (no link found in it and almost no readable
  text) or an Image Submission row's link cannot be confirmed in any
  other way, the pages / the image are rendered and read with OCR
  (pages rendered with PyMuPDF, text read with RapidOCR - pip-only,
  no system binary - when installed). A visual-only sighting is Live
  with a note that says plainly the link can be seen but is not
  clickable - it is never written as a found link, and the row joins
  the index checks like any other Live row. When OCR is unavailable
  the visual check quietly does nothing.
- Comment grey-zone signal (2026-11-10): the exact comment hunt can
  miss a comment the site lightly edited. When the best word
  containment of the owner's comment in a comment text on the thread
  lands in the grey zone (0.40-0.70), an embedding check
  (all-MiniLM-L6-v2) may call that text probably the owner's comment,
  edited. A 'probable' answer is never a found verdict and sets no
  status: it only stops the miss counting towards the day-1/day-2
  climb to 404, with a note that says so and carries none of the
  miss/found wording the note parsers (this script's and the
  extension's) key on. When the embedder is unavailable the miss
  flow runs exactly as before.
- Content score (owner, 2026-11-10): article-type rows (Blog Submission,
  Guest Posting, Web 2.0, Press Release, Podcast, Google Stack) whose
  article a check actually read in this run are scored 0-100 for content
  quality - uniqueness against the other articles read in the same run,
  brief completeness, the article's links, substance, page hygiene -
  under the rubric in SCORE_RUBRIC.md (the browser extension implements
  the same rubric). The number goes to the sheet's Score column as a
  number and the per-component sentences to Score detail; a row is
  re-scored whenever its content is freshly read, and an unchanged score
  writes nothing. A page no method could read is never scored, and a
  404 row is never scored. This makes Score and Score detail the ninth
  and tenth columns this script writes; every other field rule is
  unchanged.
- Extraction and image tooling (2026-11-10): the score's article text
  comes from trafilatura when it is installed and extracts a real
  text (at least 40 words and at least half the DOM container walk's
  word count) - its copy carries far less site chrome than the walk
  (bench leak 0.00 / 0.12 against 0.20 / 0.88); otherwise the walk's
  text is used exactly as before. Separately, the main image an
  Image Submission row's check obtains is fingerprinted with a
  perceptual hash (ImageHash) and compared within the run: a row
  whose picture matches an earlier row's (distance <= 6) prints one
  image-reuse log line. That signal is log-only - it writes nothing,
  changes no verdict and keeps no store beyond the run.
- Indexed links are never re-checked for indexing here (indexing is phase 2).
- Each run's outcome is also saved to report_data.json for the PDF report
  (see send_report.py).

Run:  python check_links.py            (normal, respects the 3-day rule)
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
_BARE_URL = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/\S*)?$", re.IGNORECASE)


def full_url(raw):
    """A link typed without "https://" is still that link. Only the copy
    worked with is completed; the sheet's own cell is never written."""
    s = (raw or "").strip()
    return "https://" + s if _BARE_URL.match(s) else s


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


# Dead pages that answer 200 (2026-12-28): blog networks keep a suspended
# account's URL and <title> alive and replace only the body ("This Account
# is Suspended", "Account has been disabled due to a violation of Terms of
# Service"), so status code and title both look healthy. Read the words
# the visitor sees instead.
_DEAD_ACCOUNT = re.compile(
    r"\b(?:this |the |your )?(?:account|blog|site|website|user|profile|member)"
    r"(?: you (?:are|were) looking for)?"
    r" (?:is|was|has been|have been) (?:temporarily |permanently )?"
    r"(?:suspended|disabled|deactivated|terminated|banned|deleted|removed|closed)\b",
    re.IGNORECASE)
_DEAD_PAGE = re.compile(
    r"\b(?:page|post|article|story|document|blog|user|profile|file) (?:was |is |could )?not (?:be )?found\b"
    r"|\b(?:page|post|article|story|document|file)(?: you(?:'re| are| were) looking for)?"
    r" (?:is no longer available|no longer exists|does not exist|doesn['\u2019]t exist"
    r"|has been (?:removed|deleted)|was (?:removed|deleted))\b"
    r"|\berror 404\b|\b404 (?:error|not found|page)\b",
    re.IGNORECASE)
_DEAD_MAX_WORDS = 120  # a real article that merely mentions such words is longer
SUSPENDED_NOTE = ("The page is gone: the site shows that the account or blog was "
                  "suspended or removed, so the backlink is not there.")
REMOVED_NOTE = "The page is gone: the site shows a \"not found\" or \"removed\" message instead of the backlink page."


def _dead_note(headings, body):
    """The note for a dead page, or None. `headings` are the title and
    top headings; `body` is the main content's text. A heading that IS
    such a message is proof; in the body it counts only when there is no
    article around it."""
    for h in headings:
        h = " ".join((h or "").split())
        if not h or len(h.split()) > 12:
            continue
        if re.match(r"(?:why|how|what|when|if|is|can|fix|my)\b", h, re.IGNORECASE):
            continue  # an article ABOUT suspensions, not a suspended page
        for pat, note in ((_DEAD_ACCOUNT, SUSPENDED_NOTE), (_DEAD_PAGE, REMOVED_NOTE)):
            m = pat.search(h)
            if m and len(h.split()) - len(m.group(0).split()) <= 3:
                return note
    body = " ".join((body or "").split())
    if body and len(body.split()) <= _DEAD_MAX_WORDS:
        if _DEAD_ACCOUNT.search(body):
            return SUSPENDED_NOTE
        if _DEAD_PAGE.search(body):
            return REMOVED_NOTE
    return None


def dead_page_note(html):
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        return None
    title = soup.title.get_text(" ") if soup.title else ""
    for t in soup(["script", "style", "noscript", "template"]):
        t.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    # Only the main content's own headings: a sidebar or comment heading
    # says nothing about the page itself.
    headings = [title] + [h.get_text(" ") for h in main.find_all(["h1", "h2"])[:3]]
    # Link text is left out of the word count: suspended blogs keep
    # hundreds of hidden spam links around the one-line message.
    for t in main.find_all("a"):
        t.decompose()
    return _dead_note(headings, main.get_text(" "))


_WALL_TITLE = re.compile(r"just a moment|attention required|access denied|client challenge"
                         r"|verify (?:that )?you are (?:a )?human|are you a robot|security check"
                         r"|captcha|request blocked|403 forbidden", re.IGNORECASE)


# Addresses only the logged-in owner can open. The public never sees a
# backlink there, whatever the server answers.
_PRIVATE_PATH = re.compile(r"/(?:dashboard|settings|my-articles|my-profile|wp-admin)(?:/|$)|/user/me/?$|/account/?$"
                           r"|/users/profile/?$|^/submissions/?$", re.IGNORECASE)
PRIVATE_NOTE = ("This address is a private account page (dashboard or settings) that only its "
                "owner can open, so it is not a public backlink. Check by hand: replace it in "
                "the sheet with the public page's address.")


def is_private_url(url):
    try:
        return bool(_PRIVATE_PATH.search(urlparse((url or "").strip()).path or ""))
    except Exception:
        return False


_BRAND_NOW = frozenset()  # the project's own domains for the row in flight (run() sets it)


def _set_brand(hosts):
    global _BRAND_NOW
    _BRAND_NOW = frozenset(hosts or ())


def analyse_html(html, final_url, target, via_browser=False, brand=None):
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
    brand = _BRAND_NOW if brand is None else brand
    if not want:
        dead = dead_page_note(html)
        if dead:
            return dict({"result": "gone", "note": dead, "html": html, "final_url": final_url}, **meta)
        # No Target page in the sheet: any link to the project's own site
        # is the backlink.
        for a in BeautifulSoup(html or "", "html.parser").find_all("a", href=True):
            absolute = unwrap_redirect(urljoin(final_url, a["href"].strip()), host_of(final_url))
            if brand and host_of(absolute) in brand:
                return dict({"result": "live", "note": "Link found to your site: %s. No target page is set in the sheet."
                             % absolute, "html": html, "final_url": final_url}, **meta)
        if brand:
            note = ("Page opens, but no link to your site (%s) was found on it. No target page is set in the sheet."
                    % ", ".join(sorted(brand)))
        else:
            note = "Page opens. No target page is set, so the link itself was not checked."
        return dict({"result": "live", "note": note, "html": html, "final_url": final_url}, **meta)
    suffix = " (checked in a real browser)" if via_browser else ""

    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=True):
        absolute = unwrap_redirect(urljoin(final_url, a["href"].strip()), host_of(final_url))
        if _is_target_link(absolute, want):
            rel = a.get("rel") or []
            rel = " ".join(rel) if isinstance(rel, list) else str(rel)
            note = "Link found" + (" (nofollow)" if "nofollow" in rel.lower() else "") + suffix + "."
            return dict({"result": "live", "note": note, "html": html, "final_url": final_url}, **meta)

    found, nofollow = find_target_link(html, final_url, want)
    if found:
        return dict({"result": "live", "note": "Link found" + (" (nofollow)" if nofollow else "") + suffix + ".", "html": html, "final_url": final_url}, **meta)
    title = (meta.get("title") or "").lower()
    if "404" in title and ("not found" in title or "page not found" in title):
        # Soft 404: the server answered 200, but the page is the site's
        # own error page - its title says so plainly. The link search
        # above has already run, so a page that does link to the target
        # still returns live.
        return dict({"result": "gone", "note": "The page is gone (404).", "html": html, "final_url": final_url}, **meta)
    dead = dead_page_note(html)
    if dead:
        return dict({"result": "gone", "note": dead, "html": html, "final_url": final_url}, **meta)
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
    if not html:
        return False
    meta = page_meta(html)
    title = (meta.get("title") or "").strip().lower()
    if not title.startswith(("log in", "login", "sign in", "signin")):
        # "in" anywhere used to be enough, but only next to a password box.
        return bool(_PASSWORD_INPUT.search(html)) and (
            "log in" in title or "login" in title or "sign in" in title)
    canon = _url_path(meta.get("canonical") or "").lower()
    return bool(_PASSWORD_INPUT.search(html)) or any(
        canon.endswith(p) for p in _LOGIN_PATHS + ("/sign_in",))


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
    if not fin[0]:
        return None
    if req == fin:
        return "login" if _looks_like_login_page(html) else None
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
    note = _redirect_404_note(kind, final_url, kind2, final2)
    hint = _sitemap_similar_sentence(url)
    if hint:
        # The verdict stands exactly as the two looks settled it; the
        # sentence only tells the owner where the content may have
        # gone, so a moved page can be re-pointed instead of lost.
        note += " " + hint
    return {"result": "gone", "note": note}


_SITEMAP_LOC = re.compile(r"<loc>\s*([^<]+?)\s*</loc>")


def _fetch_text(url):
    """The text of one URL through the module's own fetch, or '' when
    it could not be read - a sitemap that cannot be read simply gives
    no hint, never an error."""
    try:
        r, _err = fetch(url)
    except Exception:
        return ""
    if r is None or r.status_code != 200:
        return ""
    return r.text or ""


def _slug_tokens(url):
    """The words of a URL's last path segment (its slug), extension
    stripped, pure-number tokens (ids, dates) dropped: the part of an
    address that names the page's subject."""
    seg = _url_path(url).rstrip("/").rsplit("/", 1)[-1].lower()
    seg = re.sub(r"\.(html?|php|aspx?|jsp)$", "", seg)
    return [t for t in re.split(r"[^a-z0-9]+", seg) if t and not t.isdigit()]


def _slugs_close(a, b):
    """Whether two slugs name the same subject: the same words, in any
    order, with real substance - at least two words, or one word of
    five or more characters (a lone short word matches half the web)."""
    if not a or not b or set(a) != set(b):
        return False
    return len(a) >= 2 or len(a[0]) >= 5


def _sitemap_page_urls(url, max_files=18, max_urls=6000):
    """The page URLs in the site's sitemap, discovered the way the
    index phase discovers them (check_index.sitemap_state): the
    locations robots.txt declares, or /sitemap.xml when it declares
    none, an index followed one level with dated children newest
    first. Bounded in files and URLs - this only ever feeds a hint,
    so a partial read is acceptable and a huge sitemap is not chased.
    Only URLs on the sheet URL's own host are returned."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.netloc:
        return []
    origin = "%s://%s" % (p.scheme, p.netloc)
    entries = []
    for line in _fetch_text(origin + "/robots.txt").splitlines():
        m = re.match(r"\s*sitemap:\s*(\S+)\s*$", line, flags=re.I)
        if m and m.group(1) not in entries:
            entries.append(m.group(1))
    if not entries:
        entries = [origin + "/sitemap.xml"]
    host = host_of(url)
    urls, seen = [], set()
    files = [0]

    def _take(text):
        for loc in _SITEMAP_LOC.findall(text or ""):
            u = loc.replace("&amp;", "&").strip()
            if u and u not in seen:
                seen.add(u)
                urls.append(u)

    for entry in entries[:2]:
        if files[0] >= max_files:
            break
        text = _fetch_text(entry)
        files[0] += 1
        if not text:
            continue
        if "<sitemapindex" in text:
            dated, plain = [], []
            for child in _SITEMAP_LOC.findall(text):
                m = re.search(r"(\d{4})-(\d{2})-(\d{2})", child)
                if m:
                    dated.append((m.group(0), child))
                else:
                    plain.append(child)
            dated.sort(key=lambda x: x[0], reverse=True)
            for child in [c for _d, c in dated] + plain:
                if files[0] >= max_files:
                    break
                ctext = _fetch_text(child)
                files[0] += 1
                if ctext:
                    _take(ctext)
        else:
            _take(text)
        if len(urls) >= max_urls:
            break
    return [u for u in urls if host_of(u) == host]


def _sitemap_similar_sentence(url):
    """'The site map lists a similar page: <URL>.' when the site's
    sitemap holds exactly ONE page whose slug names the same subject
    as the sheet URL's slug - the moved copy of a page the redirect
    rule just settled as gone. Zero or several candidates, an
    unreadable sitemap, or any failure at all gives '' (no hint): the
    sentence is a pointer for the owner, never evidence, and it never
    changes a verdict."""
    try:
        want = _slug_tokens(url)
        if not want:
            return ""
        own = _url_path(url)
        hits = []
        for cand in _sitemap_page_urls(url):
            if _url_path(cand) == own:
                continue
            if _slugs_close(want, _slug_tokens(cand)):
                hits.append(cand)
                if len(hits) > 1:
                    return ""
        if len(hits) == 1:
            return "The site map lists a similar page: %s." % hits[0]
    except Exception:
        pass
    return ""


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


CHALLENGE_WAITS = (8, 12, 15, 15)


def _is_challenge(html):
    """Whether a browser copy of a page is a bot-check / challenge
    interstitial rather than the page itself (the markers the browser
    rung has always used)."""
    low = (html or "").lower()
    return ("cdn-cgi/challenge" in low
            or ("just a moment" in low and "cloudflare" in low))


def _wait_out_challenge(read_again, waits=CHALLENGE_WAITS, sleep=time.sleep):
    """Re-read a challenged page after staged waits, the way the
    browser extension waits an interstitial out in the owner's own
    Chrome (8s, 12s, 15s, 15s). read_again() returns (final_url, html)
    for one fresh look at the tab. Returns (final_url, html, cleared):
    cleared is True when a re-read no longer shows challenge markers -
    the page the browser then holds is judged like any other page. A
    page still challenged after the last wait is NOT cleared: nothing
    here solves or bypasses a challenge, the waits only give a brief
    interstitial time to finish on its own."""
    final, html = "", ""
    for w in waits:
        sleep(w)
        final, html = read_again()
        if not _is_challenge(html):
            return final, html, True
    return final, html, False


def fetch_with_browser(url):
    """Open the page in a real Chromium browser (Playwright).

    Returns (status, final_url, html). status is None when no browser is
    available or the page could not be opened at all, and -1 when the site
    answered with a bot-check / challenge page - a challenge is never
    'solved' or bypassed here, it just means the verdict stays manual.
    A page that opens AS a challenge gets the staged waits first (see
    _wait_out_challenge): many interstitials clear on their own within
    seconds, and a page that clears is judged normally, with the status
    of the response that actually delivered it.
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
                nav_status = {}

                def _on_response(r):
                    try:
                        if (r.request.is_navigation_request()
                                and r.request.frame_type == "main_frame"):
                            nav_status["status"] = r.status
                    except Exception:
                        pass

                page.on("response", _on_response)
                resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
                html = page.content()
                final = page.url
                status = resp.status if resp is not None else 200
                if _is_challenge(html):
                    def _reread():
                        try:
                            page.wait_for_load_state("networkidle", timeout=5000)
                        except Exception:
                            pass
                        return page.url, page.content()

                    final, html, cleared = _wait_out_challenge(_reread, CHALLENGE_WAITS)
                    if not cleared:
                        return -1, final, html
                    # The browser holds the real page now; its status is
                    # the last main-frame navigation's, not the
                    # interstitial's.
                    status = nav_status.get("status", status)
            finally:
                browser.close()
    except Exception:
        return None, "", ""
    if _is_challenge(html):
        return -1, final, html
    return status, final, html


_COMMENT_HINT = re.compile(r"comment|repl(y|ies)|discussion", re.IGNORECASE)
_POST_ID = re.compile(r"^(post|message|p)[-_]?(\d+)$", re.IGNORECASE)
_JS_POST_ID = re.compile(r"^js-post[-_]?(\d+)$", re.IGNORECASE)
# Class tokens that mark ONE post of a thread in the common forum
# templates, beyond the plain 'post' / 'message': Discourse wraps each
# post in a .topic-post, vBulletin in .postbit / .postcontainer,
# XenForo and vBulletin hook their posts with a .js-post class.
_POST_TOKENS = ("post", "message", "topic-post", "postcontainer",
               "postbit", "js-post")


def _class_id_text(el):
    parts = []
    cls = el.get("class") or []
    parts.extend(cls if isinstance(cls, list) else [str(cls)])
    if el.get("id"):
        parts.append(str(el.get("id")))
    return " ".join(parts)


def _class_tokens(el):
    cls = el.get("class") or []
    return [str(t).lower() for t in (cls if isinstance(cls, list) else [cls])]


def _is_post_element(el):
    """Whether an element is one post/message of a thread, by the
    structural markers the common forum templates use (XenForo,
    vBulletin, phpBB, Discourse, WordPress-style threads):
    - a class token naming a post container (_POST_TOKENS), or a
      XenForo modifier token such as 'message--post' standing alone,
    - an id like post-123 / message_45 / p678 / js-post-123,
    - a data-content="post-..." attribute (XenForo's message marker),
    - a data-post-id attribute (Discourse's post marker).
    Structure only - never the element's position on the page."""
    tokens = _class_tokens(el)
    if any(t in _POST_TOKENS or t.startswith("message--") for t in tokens):
        return True
    el_id = str(el.get("id") or "")
    if el_id and (_POST_ID.match(el_id) or _JS_POST_ID.match(el_id)):
        return True
    content = str(el.get("data-content") or "").lower()
    if content.startswith(("post-", "post_")):
        return True
    if el.get("data-post-id"):
        return True
    return False


def _post_elements(soup):
    """The thread's post/message elements, outermost only: a post's
    inner body wrapper can carry post-like markers of its own (a
    XenForo message body inside the message article), and counting it
    as a second post would mistake the opening post's own body for a
    reply."""
    raw = [el for el in soup.find_all(True) if _is_post_element(el)]
    return [el for el in raw
            if not any(other is not el and _inside(el, other) for other in raw)]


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
        hosts.update(("xcentricservices.com", "blog.xcentricservices.com"))
    if "gymroute" in p:
        hosts.add("gymroute.com")
    if "glommico" in p:
        hosts.add("glommico.com")
    if "dental aesthetics" in p:
        hosts.add("dentalaesthetics.pk")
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


# --------------------------------------------------------------------------
# Comment grey-zone signal (owner-approved, 2026-11-10).
#
# The exact hunt above misses a comment the site lightly edited (a
# moderator trimming a word or two breaks the substring match, yet
# the comment is plainly the owner's). Bench on this machine: for an
# edited copy of a comment, word containment was 0.861 and the
# all-MiniLM-L6-v2 cosine 0.973; for an unrelated same-topic comment,
# 0.194 and 0.211. The signal therefore asks the embedding ONE narrow
# question, and only for candidates whose word containment of the
# owner's comment lands in the grey zone (0.40-0.70): probably the
# same comment, edited? A 'probable' answer is never a found verdict
# and never sets a status by itself - it only stops this check from
# counting as a clean miss, so the day-1/day-2 climb to 404 does not
# advance and the row simply keeps being checked.
#
# The note wording is chosen against BOTH note parsers:
# - this script's run(): a previous miss is read from a note that
#   starts with a date AND contains "comment was not found" - the
#   probable note contains neither that phrase nor "comment link
#   was not found", so tomorrow's run finds no miss date in it;
# - the extension (background.js): prevCommentMiss keys on the same
#   two phrases (case-insensitive), and its two-day 404 needs them;
# - the found side: "Comment link found" (the extension's live and
#   index queues, and phase 2's comment-row skip) appears nowhere
#   in the note either, so nobody reads it as a found comment.
# The "Manual check" marker is deliberate and is NOT a miss token:
# it is the shared handoff both checkers already use for unsettled
# rows, and it keeps this row due on every run - which is what the
# note promises.
# --------------------------------------------------------------------------
COMMENT_PROBABLE_NOTE = ("A comment very similar to yours was found on the page, but some "
                         "words are different, so it is not counted as found. It may have "
                         "been edited. Manual check: it will keep being checked.")
_GREY_ZONE = (0.40, 0.70)   # word-containment band that earns the embedding vote
_GREY_COSINE = 0.85         # cosine at/above which the candidate counts as probable
_MINILM_REVISION = "751bff37182d3f1213fa05d7196b954e230abad9"  # Xenova/all-MiniLM-L6-v2
_MINILM_FILES = {
    "model_quantized.onnx": "https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/"
                            + _MINILM_REVISION + "/onnx/model_quantized.onnx",
    "tokenizer.json": "https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/"
                      + _MINILM_REVISION + "/tokenizer.json",
}
_minilm_cache = "untried"  # -> (session, tokenizer) or None (unavailable)


def _minilm_dir():
    return os.environ.get("MINILM_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".cache", "seo-link-checker", "minilm")


def _minilm_bundle():
    """(onnxruntime session, tokenizer) for all-MiniLM-L6-v2, or None
    when the embedder is unavailable for ANY reason - packages
    missing, model files absent and the download failing, files
    corrupt. The two pinned model files are fetched once into a
    local cache directory (an interrupted download leaves only a
    .part file behind and is retried on a later run); a failure
    disables the grey-zone signal silently for the rest of the
    process and the ordinary miss flow runs byte-identically."""
    global _minilm_cache
    if _minilm_cache != "untried":
        return _minilm_cache
    _minilm_cache = None
    try:
        import onnxruntime
        from tokenizers import Tokenizer
        folder = _minilm_dir()
        paths = {}
        for name, url in _MINILM_FILES.items():
            path = os.path.join(folder, name)
            if not (os.path.exists(path) and os.path.getsize(path) > 100000):
                os.makedirs(folder, exist_ok=True)
                tmp = path + ".part"
                with requests.get(url, stream=True, timeout=120) as resp:
                    resp.raise_for_status()
                    with open(tmp, "wb") as fh:
                        for chunk in resp.iter_content(1 << 16):
                            fh.write(chunk)
                if os.path.getsize(tmp) <= 100000:
                    raise ValueError("model download too small: %s" % name)
                os.replace(tmp, path)
            paths[name] = path
        session = onnxruntime.InferenceSession(paths["model_quantized.onnx"],
                                               providers=["CPUExecutionProvider"])
        _minilm_cache = (session, Tokenizer.from_file(paths["tokenizer.json"]))
    except Exception:
        _minilm_cache = None
    return _minilm_cache


def _minilm_embed(text):
    """One text's L2-normalized MiniLM embedding (mean-pooled over its
    tokens), or None when the embedder is unavailable. The single
    sequence is fed unpadded, so the attention mask is all ones and
    the plain mean is the masked mean."""
    bundle = _minilm_bundle()
    if bundle is None or not text:
        return None
    session, tokenizer = bundle
    try:
        import numpy as np
        enc = tokenizer.encode(text)
        ids = list(enc.ids)[:256]
        if not ids:
            return None
        feed = {}
        wanted = {i.name for i in session.get_inputs()}
        if "input_ids" in wanted:
            feed["input_ids"] = np.array([ids], dtype=np.int64)
        if "attention_mask" in wanted:
            feed["attention_mask"] = np.array([[1] * len(ids)], dtype=np.int64)
        if "token_type_ids" in wanted:
            feed["token_type_ids"] = np.array([list(enc.type_ids)[:256]], dtype=np.int64)
        vec = session.run(None, feed)[0][0].mean(axis=0)
        norm = float(np.linalg.norm(vec))
        if not norm:
            return None
        return vec / norm
    except Exception:
        return None


def _embed_cosine(a, b):
    try:
        import numpy as np
        a = np.asarray(a, dtype=float)
        b = np.asarray(b, dtype=float)
        denom = float(np.linalg.norm(a) * np.linalg.norm(b))
        return float(a @ b) / denom if denom else 0.0
    except Exception:
        return 0.0


def _page_comment_texts(html, cap):
    """Normalized text of every element that could be one comment on
    the page - the same element population find_comment_by_text
    searches - as candidate texts for the grey-zone comparison.
    Texts are deduped (nested elements repeat each other)."""
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        return []
    out, seen = [], set()
    for el in soup.find_all(True):
        if el.name in ("script", "style", "a", "span", "b", "i", "em",
                       "strong", "u", "small", "sub", "sup"):
            continue
        raw = el.get_text(" ")
        if len(raw) > cap:
            continue
        txt = norm_words(raw)
        if len(txt) >= 20 and txt not in seen:
            seen.add(txt)
            out.append(txt)
    return out


def _comment_candidate_texts(url, key, max_pages=10):
    """Candidate comment texts from the thread: the same fetch walk
    the comment hunt uses (next-page links followed, up to max_pages
    pages). A rendered copy the caller already holds (check_link's
    browser re-check) reaches the comparison separately, through
    _comment_probable_match's extra_texts."""
    cap = len(key) * 8 + 600
    texts, seen = [], set()
    visited = set()
    current = url
    for _ in range(max_pages):
        if not current or current in visited:
            break
        visited.add(current)
        r, _err = fetch(current)
        if r is None or r.status_code != 200 or "html" not in r.headers.get("Content-Type", "").lower():
            break
        for txt in _page_comment_texts(r.text, cap):
            if txt not in seen:
                seen.add(txt)
                texts.append(txt)
        current = next_page_url(r.text, r.url or current, visited)
    return texts


def _comment_probable_match(url, key, extra_texts=()):
    """The grey-zone vote: True only when the best candidate text's
    word containment of the owner's comment (the comment key's word
    set) lands inside the grey zone AND the MiniLM cosine between
    the owner's comment and that candidate clears the bar. Every
    absence or failure along the way - no candidates, containment
    outside the zone, embedder unavailable - is a plain False, and
    the caller runs the ordinary miss flow byte-identically."""
    try:
        key_words = set(key.split())
        if len(key_words) < 3:
            return False
        best_text, best = None, 0.0
        for txt in list(extra_texts) + _comment_candidate_texts(url, key):
            words = set(txt.split())
            if not words:
                continue
            c = len(key_words & words) / len(key_words)
            if c > best:
                best, best_text = c, txt
        lo, hi = _GREY_ZONE
        if best_text is None or not (lo <= best <= hi):
            return False
        owner_vec = _minilm_embed(key)
        cand_vec = _minilm_embed(best_text)
        if owner_vec is None or cand_vec is None:
            return False
        return _embed_cosine(owner_vec, cand_vec) >= _GREY_COSINE
    except Exception:
        return False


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
            "html": html, "final_url": final_url,
        }, **meta)
    how = "(checked in a real browser)" if via_browser else "(checked in every way)"
    return dict({
        "result": "seen_no_link",
        "note": "Page opens, but no link to %s was found on it %s. If the post was published, its link is missing and needs "
                "to be added to the post.%s It will be retried automatically."
                % (target, how, extra),
        "html": html, "final_url": final_url,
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
    title = ""
    for line in text.splitlines():
        if line.startswith("Title:"):
            title = line[6:].strip()
            if "404" in line:
                return {"result": "gone", "note": "The page is gone (404)."}
            break
    body = text.split("Markdown Content:", 1)[-1]
    words = len(re.sub(r"\(https?://[^)]*\)", " ", body).split())
    # The reader can be shown the same bot wall this script is shown, and
    # still answer 200. That copy is the wall, not the page: no verdict.
    if _WALL_TITLE.search(title) or (words < 60 and _WALL_TITLE.search(body)):
        return None
    if words < 5:
        return None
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
            return {"result": "live", "note": "Link found (confirmed in a plain-text copy of the page).",
                    "reader_text": text}
        if mismatch is None:
            mismatch = _mismatch_url(u, want)
    heads = [title] + [l.lstrip("# ") for l in body.splitlines() if re.match(r"#{1,2} ", l)][:3]
    dead = _dead_note(heads, re.sub(r"\(https?://[^)]*\)", " ", body))
    if dead:
        return {"result": "gone", "note": dead}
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
        "reader_text": text,
    }


def pdf_verdict(url, target, anchor=None):
    """Verdict for a PDF file (Type = PDF Submission rows, or any .pdf
    URL): download it and look for the target link in its link
    annotations and extracted text. Returns a verdict dict, or None
    when the file could not be fetched or read at all - an unreadable
    PDF is never treated as a verdict about the backlink.

    A URL found in the file counts only when it names the target page
    itself (same host and same path); a file that links to the target's
    domain but to a different page is named in the note.

    A file with almost no readable text is image-only: its words are
    pictures, so before settling for the not-found note the rendered
    pages get the visual check (see _pdf_visual_text) - a backlink
    that can be seen in the document counts as seen, never as found."""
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
        text_chars = 0
        for page in reader.pages:
            try:
                page_text = page.extract_text() or ""
                text_chars += len(page_text.strip())
                hay.append(page_text)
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
    if text_chars < _PDF_NEAR_EMPTY:
        # An image-only file: the readable search above could never
        # see a backlink that is plainly visible in the rendered
        # document, so the visual check gets its turn before the
        # not-found note below is settled on.
        seen_text = _pdf_visual_text(data)
        if seen_text and _visual_hit(seen_text, target, anchor):
            return {"result": "live", "note": VISUAL_PDF_NOTE}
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


# --------------------------------------------------------------------------
# Visual check (owner, 2026-11-10): a backlink that exists only as
# pixels - visible in the rendered document or image, but not
# downloadable, not readable text and not a clickable link. The notes
# below are worded so no reader can mistake them for a found link:
# they never use the link-found wording, and a visual verdict is a
# plain Live verdict (no comment flags), so the row's index rounds
# proceed exactly like any other Live row's.
# --------------------------------------------------------------------------
VISUAL_PDF_NOTE = ("The backlink can be seen in the document, but it is not a clickable link. "
                   "It was found by reading a picture of the page.")
VISUAL_IMAGE_NOTE = ("The backlink can be seen in the image, but it is not a clickable link. "
                     "It was found by reading the image.")
_PDF_NEAR_EMPTY = 50  # readable characters below which a PDF counts as image-only
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff")


# The OCR engine is RapidOCR (PP-OCR ONNX models inside the pip
# wheel - Apache-2.0, no system binary): the bench (2026-11-10) read
# the target URL exactly on every test image with it, while the
# tesseract program is not installed here and apt is unreliable.
# pip-only also travels anywhere the script runs.
_OCR_LOW_YIELD = 24  # characters; a first pass reading less retries once
_rapidocr_engine_cache = "untried"  # -> engine object, or None (unavailable)


def _rapidocr_engine():
    """The shared RapidOCR engine, built once per process (model load
    takes seconds). None when the package - or its onnxruntime
    backend - is unavailable: every visual path then degrades to
    'no visual verdict', exactly as it did when the tesseract
    program was missing."""
    global _rapidocr_engine_cache
    if _rapidocr_engine_cache != "untried":
        return _rapidocr_engine_cache
    _rapidocr_engine_cache = None
    try:
        from rapidocr import RapidOCR
        _rapidocr_engine_cache = RapidOCR()
    except Exception:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _rapidocr_engine_cache = RapidOCR()
        except Exception:
            _rapidocr_engine_cache = None
    return _rapidocr_engine_cache


def _rapidocr_pass(pil_image):
    """One OCR pass over a PIL Image: its text ("" when the engine ran
    but read nothing), or None when OCR cannot run here at all."""
    engine = _rapidocr_engine()
    if engine is None:
        return None
    try:
        out = engine(pil_image)
    except Exception:
        return None
    txts = getattr(out, "txts", None)
    if txts is None and isinstance(out, (tuple, list)):
        # rapidocr_onnxruntime shape: (result, elapse), where result is
        # a list of [box, text, score] - or None when nothing was read.
        result = out[0] if out else None
        txts = [item[1] for item in result if item and len(item) > 1] if result else []
    if not txts:
        return ""
    return "\n".join(str(t) for t in txts)


def _ocr_retry_image(pil_image):
    """The retry copy for a low-yield first pass: greyscale, upscaled
    2x and binarized - the preprocessing that rescues faint or small
    print (bench note, 2026-11-10: preprocessing matters more than
    the engine choice)."""
    from PIL import Image
    img = pil_image.convert("L")
    w, h = img.size
    if w and h:
        img = img.resize((w * 2, h * 2), Image.LANCZOS)
    return img.point(lambda p: 255 if p > 160 else 0)


def _ocr_image(pil_image):
    """OCR one image (a PIL Image) and return its text - or None when
    OCR cannot run here at all. This is the ONLY place the OCR engine
    is called, so a missing engine degrades every visual path to
    'no visual verdict' instead of an error. A first pass that reads
    very little gets ONE retry on an upscaled, binarized copy before
    its result stands; when the retry reads something different, both
    readings are kept, so a short correct first read (a bare URL) is
    never displaced by a longer noisy one."""
    text = _rapidocr_pass(pil_image)
    if text is None or len(text.strip()) >= _OCR_LOW_YIELD:
        return text
    try:
        retry = _rapidocr_pass(_ocr_retry_image(pil_image))
    except Exception:
        retry = None
    if retry and retry.strip() and retry.strip() != text.strip():
        return (text + "\n" + retry) if text.strip() else retry
    return text


def _pdf_visual_text(data, max_pages=3):
    """Render up to the first max_pages pages of a PDF (raw bytes) at
    about 200 dpi and OCR them. Returns the combined OCR text (""
    when OCR ran but read nothing), or None when rendering or OCR is
    unavailable - the caller then keeps the readable check's verdict,
    exactly as before the visual check existed."""
    import io
    try:
        try:
            import pymupdf
        except Exception:
            import fitz as pymupdf
        from PIL import Image
    except Exception:
        return None
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        return None
    texts = []
    try:
        zoom = pymupdf.Matrix(200 / 72.0, 200 / 72.0)
        for i in range(min(len(doc), max_pages)):
            try:
                pix = doc[i].get_pixmap(matrix=zoom)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                img.load()
            except Exception:
                continue
            page_text = _ocr_image(img)
            if page_text is not None:
                texts.append(page_text)
    except Exception:
        return None
    finally:
        try:
            doc.close()
        except Exception:
            pass
    if not texts:
        return None
    return "\n".join(texts)


def _image_visual_text(data):
    """OCR an image file's raw bytes: its text, "" when OCR ran but
    read nothing, or None when the bytes are not a readable image or
    OCR is unavailable."""
    import io
    if not data:
        return None
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        img.load()
        img = img.convert("RGB")
    except Exception:
        return None
    return _ocr_image(img)


def _squash(text):
    """Remove ALL whitespace and lowercase: OCR breaks words and URLs
    with spaces and line breaks ('gym route . com'), so the visual
    search compares squashed text against squashed needles."""
    return re.sub(r"\s+", "", text or "").lower()


def _visual_needles(target, anchor=None):
    """What the visual search looks for: the target page's host + path,
    the target exactly as written in the sheet, and the anchor text -
    each squashed the same way as the OCR text."""
    needles = []

    def add_urlish(raw):
        n = _squash(raw)
        for scheme in ("https://", "http://"):
            if n.startswith(scheme):
                n = n[len(scheme):]
                break
        if len(n) >= 6 and n not in needles:
            needles.append(n)

    want = target_parts(target)
    if want:
        host, path = want
        add_urlish(host if path == "/" else host + path)
    add_urlish(target)
    a = _squash(anchor)
    for scheme in ("https://", "http://"):
        if a.startswith(scheme):
            a = a[len(scheme):]
            break
    if len(a) >= 4 and a not in needles:
        needles.append(a)
    return needles


def _visual_hit(ocr_text, target, anchor=None):
    """Whether the target (or the anchor) can be SEEN in OCR text.
    A hit means 'visible', never 'a clickable link was found'."""
    if not ocr_text:
        return False
    hay = _squash(ocr_text)
    if not hay:
        return False
    return any(n in hay for n in _visual_needles(target, anchor))


def pick_main_image(html, base_url):
    """The image an Image Submission page is showing: the og:image
    when the page names one, else the largest <img> by its
    width/height attributes, else the first usable <img>."""
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        return None
    og = (soup.find("meta", attrs={"property": "og:image"})
          or soup.find("meta", attrs={"name": "og:image"}))
    if og is not None and (og.get("content") or "").strip():
        return urljoin(base_url, og["content"].strip())
    best, best_area, first = None, -1, None
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        absolute = urljoin(base_url, src)
        if first is None:
            first = absolute
        try:
            area = int(img.get("width") or 0) * int(img.get("height") or 0)
        except (TypeError, ValueError):
            area = 0
        if area > best_area:
            best, best_area = absolute, area
    return best or first


def _fetch_bytes(url):
    """Download a URL and return its raw bytes, or None."""
    r, _err = fetch(url)
    if r is None or r.status_code != 200:
        return None
    data = getattr(r, "content", None)
    if data is None:
        data = (r.text or "").encode("utf-8", "ignore")
    return data


# ----------------------------------------------------------------------
# Image reuse signal (2026-11-10): a perceptual hash (ImageHash) of
# the main image an Image Submission row's check obtained, compared
# across the Image Submission rows of the SAME run. Bench basis: the
# same picture resized, re-encoded or watermarked scores a Hamming
# distance of 0-2, a genuinely different picture 32 - so <= 6 is the
# safe same-image line. V1 is LOG-ONLY: the signal prints one line
# per reusing row and never touches a verdict, a note, a score or
# any sheet cell; there is no store beyond the run.
# ----------------------------------------------------------------------
IMAGE_REUSE_MAX_DISTANCE = 6
_IMAGE_PHASH_RUN = {}   # row_no -> phash of the image its check obtained
_IMAGE_ROW_NOW = None   # the row whose check is in flight (run() sets it)


def _set_image_row(row_no):
    global _IMAGE_ROW_NOW
    _IMAGE_ROW_NOW = row_no


def _image_phash(data):
    """Perceptual hash of an image's raw bytes, or None when the
    bytes are not a readable image or the library is unavailable -
    the reuse signal simply stays silent for that row."""
    if not data:
        return None
    try:
        import io

        import imagehash
        from PIL import Image

        img = Image.open(io.BytesIO(data))
        img.load()
        return imagehash.phash(img)
    except Exception:
        return None


def _note_image_bytes(data):
    """Record, against the row whose check is in flight, the main
    image its visual check obtained. Silent by design: hashing can
    never disturb a verdict."""
    if _IMAGE_ROW_NOW is None:
        return
    h = _image_phash(data)
    if h is not None:
        _IMAGE_PHASH_RUN[_IMAGE_ROW_NOW] = h


def _report_image_reuse():
    """Print one line per Image Submission row whose image matches
    an earlier row's image of this run (the closest earlier match).
    Log-only - see the section comment above."""
    rows = sorted(_IMAGE_PHASH_RUN)
    for i, row_no in enumerate(rows):
        best = None
        for earlier in rows[:i]:
            d = _IMAGE_PHASH_RUN[row_no] - _IMAGE_PHASH_RUN[earlier]
            if d <= IMAGE_REUSE_MAX_DISTANCE and (best is None or d < best[1]):
                best = (earlier, d)
        if best is not None:
            print("image-reuse | row %d | same image as row %d | distance %d"
                  % (row_no, best[0], best[1]))


def image_visual_verdict(url, target, anchor=None):
    """Visual check for an Image Submission row: read the page's main
    image (og:image / largest <img> / the backlink URL itself when it
    points straight at an image file) with OCR and look for the
    backlink in what can be seen. Returns a Live verdict dict when
    the target or anchor is visible in the image, else None - the
    row then keeps whatever verdict the normal check reached."""
    if not target_parts(target):
        return None
    r, _err = fetch(url)
    if r is None or r.status_code != 200:
        return None
    ctype = (r.headers.get("Content-Type") or "").lower()
    path = url.lower().split("?")[0].split("#")[0]
    if ctype.startswith("image/") or path.endswith(_IMAGE_EXTS):
        data = getattr(r, "content", None)
        if data is None:
            data = (r.text or "").encode("utf-8", "ignore")
        _note_image_bytes(data)
        seen_text = _image_visual_text(data)
        if seen_text and _visual_hit(seen_text, target, anchor):
            return {"result": "live", "note": VISUAL_IMAGE_NOTE}
        return None
    img_url = pick_main_image(r.text or "", r.url or url)
    if not img_url:
        return None
    data = _fetch_bytes(img_url)
    if data is None:
        return None
    _note_image_bytes(data)
    seen_text = _image_visual_text(data)
    if seen_text and _visual_hit(seen_text, target, anchor):
        return {"result": "live", "note": VISUAL_IMAGE_NOTE}
    return None


def _image_fallback(result, url, target, anchor=None):
    """Last resort for an Image Submission row whose normal check did
    not confirm a clickable link: look for the backlink as pixels in
    the page's main image. A confirmed clickable verdict (or a
    comment verdict), a 404, and a could-not-reach verdict are never
    overridden - the visual check only replaces a 'page seen / could
    not confirm, link missing' outcome."""
    kind = result.get("result")
    if kind == "live":
        if result.get("comment") or result.get("comment_found"):
            return result
        note = result.get("note") or ""
        if note.startswith("Link found") or note.startswith("Comment link found"):
            return result
    elif kind != "manual":
        return result
    verdict = image_visual_verdict(url, target, anchor)
    return verdict if verdict is not None else result


def _browser_then_reader(url, target, forum=False, community=False, comment_mode=False):
    """The browser rung, then the reader rung, for a page the plain
    fetch could not judge - it blocked the fetch (401/403/451), or it
    never answered at all. Both rungs judge what they read exactly as
    they do everywhere else. Returns a verdict dict, or None when
    neither rung could see the page either.

    A browser 'seen, no link' is remembered while the reader has its
    turn (its text copy can catch a link the render missed); when the
    reader has nothing either, that seen page settles the row Live
    with the browser's note - the page-alive rule, as on the blocked
    path since 2026-11-03."""
    seen_no_link = None
    verdict = browser_verdict(url, target, forum=forum, community=community,
                              redirect_rule=not comment_mode)
    if verdict is not None and verdict["result"] == "seen_no_link":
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
        settled = {"result": "live", "note": seen_no_link["note"]}
        if seen_no_link.get("html"):
            settled["html"] = seen_no_link["html"]
        if seen_no_link.get("final_url"):
            settled["final_url"] = seen_no_link["final_url"]
        return settled
    return None


def check_link(url, target, forum=False, community=False, comment_mode=False, hosts=None,
               today=None, prev_miss_date=None, anchor=None):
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
    if is_private_url(url):
        return {"result": "manual", "note": PRIVATE_NOTE}
    if url.lower().split("?")[0].split("#")[0].endswith(".pdf"):
        verdict = pdf_verdict(url, target, anchor)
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
                browser_texts = []
                if status is not None and 200 <= status < 300 and html:
                    f2, l2, _n2 = find_comment_by_text(html, final or url, key, hosts or set())
                    if f2 and l2:
                        return {"result": "live", "note": "Comment link found (checked in a real browser).",
                                "comment": True}
                    if f2:
                        return {"result": "live", "comment_found": True,
                                "note": "Your comment was found on the page, but it does not contain "
                                        "your link (checked in a real browser)."}
                    browser_texts = _page_comment_texts(html, len(key) * 8 + 600)
                if _comment_probable_match(url, key, browser_texts):
                    # Grey-zone signal (2026-11-10): a very similar
                    # comment IS on the page - probably the owner's,
                    # lightly edited - so this check is not a clean
                    # miss: no status is set from the signal, the
                    # day-1/day-2 climb to 404 does not advance (the
                    # note carries no miss wording for either
                    # checker's parser to date from), and the row
                    # simply keeps being checked.
                    return {"result": "manual", "note": COMMENT_PROBABLE_NOTE}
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
        # The plain fetch never got an answer at all - every attempt
        # failed on the connection itself (DNS, TLS, a refused or
        # dropped connection, a host that only talks to real
        # browsers). The row used to go straight to 'retry' here and
        # the browser and reader rungs were never tried, yet a site
        # that refuses this script's connections may still open in a
        # real browser, and the reader fetches from its own network.
        # Judge whatever those rungs read exactly as a blocked page
        # is judged; only when no rung could see the page at all does
        # the row stay 'retry', with the same wording as before.
        verdict = _browser_then_reader(url, target, forum=forum, community=community,
                                       comment_mode=comment_mode)
        if verdict is not None:
            return verdict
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
        verdict = _browser_then_reader(url, target, forum=forum, community=community,
                                       comment_mode=comment_mode)
        if verdict is not None:
            return verdict
        return {
            "result": "manual",
            "note": "The site blocked the automatic check (HTTP %d). Manual check: the page "
                    "could not be confirmed in any way. It will be retried automatically." % code,
        }
    if code == 429 or code >= 500:
        # Refused or failing for THIS script's network; a browser or the
        # reader may still see the page.
        verdict = _browser_then_reader(url, target, forum=forum, community=community,
                                       comment_mode=comment_mode)
        if verdict is not None:
            return verdict
        return {"result": "retry", "note": "The site answered with an error (HTTP %d), so the page could not be checked. It will be tried again tomorrow." % code}
    if not 200 <= code < 300:
        return {"result": "manual", "note": "The page answered in an unexpected way (HTTP %d). Check by hand." % code}

    ctype = r.headers.get("Content-Type", "").lower()
    if "html" not in ctype and "xml" not in ctype:
        if "pdf" in ctype:
            verdict = pdf_verdict(url, target, anchor)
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
                verdict.setdefault("html", b_html)
                for k, v in page_meta(b_html).items():
                    verdict.setdefault(k, v)
                return verdict
            seen = _seen_no_link_verdict(b_html, b_final, target)
            return {"result": "live", "note": seen["note"], "html": b_html, "final_url": b_final}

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
        verdict.setdefault("html", r.text)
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
            "html": r.text,
        }, **meta)
    return dict({
        "result": "live",
        "note": "Page opens, but no link to %s was found on it (checked in every "
                "way). If the post was published, its link is missing and needs "
                "to be added to the post.%s It will be retried automatically." % (target, extra),
        "html": r.text,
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
# Second metrics source: SEO Paradox's free bulk checker (no account, no
# captcha, 200 domains a day), driven through its public page in the real
# browser. Verified 2026-12-28 against nine values already in the sheet
# (flipboard 91/8, medium 95/1, goodreads 93/5, dev.to 84/1, wakelet 76/1,
# blogocial 71/16, worldblogged 66/28, livebloggs 66/18, hashnode 63/1):
# all exact. It stores root domains only. It replaces Seomator, whose
# endpoint stopped returning Moz values in December 2026.
# ---------------------------------------------------------------------------
SEOPARADOX_URL = "https://seoparadox.com/da-pa-checker"
SEOPARADOX_CAP = 190
# Moz scores these platforms' subdomains separately: the root's number
# would be wrong for them.
NO_ROOT_FALLBACK = frozenset({"blogspot.com"})
_TWO_PART_TLD = re.compile(r"\.(?:co|com|org|net|gov|edu|ac)\.[a-z]{2}$")


def root_domain(host):
    """The registrable domain Moz rolls a subdomain up to."""
    parts = (host or "").lower().split(".")
    keep = 3 if _TWO_PART_TLD.search("." + (host or "").lower()) else 2
    return ".".join(parts[-keep:])


def parse_seoparadox_rows(rows):
    """[[no, domain, DA, PA, DR, SS], ...] -> {domain: entry}. The columns
    are fixed by the header check in the caller; a dash is no value."""
    out = {}
    for r in rows or []:
        if len(r) != 6 or "." not in r[1]:
            continue
        da, ss = _metric_value(r[2]), _metric_value(r[5])
        if not da:  # 0 is this source's "nothing stored", never a real DA here
            continue
        out[r[1].strip().lower()] = {"da": da, "spam": ss or None, "ok": True}
    return out


def fetch_seoparadox_metrics(domains):
    """One bulk lookup through the public page. {} on any trouble."""
    domains = list(dict.fromkeys(domains))[:SEOPARADOX_CAP]
    if not domains or not BROWSER_FALLBACK:
        return {}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                kwargs = {"locale": "en-US", "viewport": {"width": 1400, "height": 900}}
                if _proxy_config():
                    kwargs["proxy"] = _proxy_config()
                page = browser.new_context(**kwargs).new_page()
                page.goto(SEOPARADOX_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(4000)
                page.fill("textarea", "\n".join(domains))
                page.get_by_role("button", name=re.compile("check authority", re.I)).click(timeout=15000)
                page.wait_for_selector("table tbody tr", timeout=60000)
                page.wait_for_timeout(2000)
                head = [h.strip().upper() for h in page.locator("table thead th").all_inner_texts()]
                if head != ["NO.", "DOMAIN", "DA", "PA", "DR", "SS"]:
                    print("metrics | seoparadox changed its table (%s); source skipped" % head)
                    return {}
                rows = page.evaluate("() => [...document.querySelectorAll('table tbody tr')]"
                                     ".map(tr => [...tr.cells].map(c => c.innerText.trim()))")
                return parse_seoparadox_rows(rows)
            finally:
                browser.close()
    except Exception as e:
        print("metrics | seoparadox gave no answer (%s)" % type(e).__name__)
        return {}


KARMA_URL = "https://karma.domains/en/domain-authority-checker/"
KARMA_CAP = 10  # the page takes ten domains at a time


def parse_karma_rows(rows):
    """[[domain, DA, SS], ...] -> {domain: entry}. The page shows 0 where
    Moz itself shows "--" (checked on moz.com 2026-12-29: startupranking.com
    and mystrikingly.com), so a 0 is "no value", never a score."""
    out = {}
    for r in rows or []:
        if len(r) != 3 or "." not in (r[0] or ""):
            continue
        da, ss = _metric_value(r[1]), _metric_value(r[2])
        if da:
            out[r[0].strip().lower()] = {"da": da, "spam": ss or None, "ok": True}
    return out


def fetch_karma_metrics(domains):
    """Ten domains through the public page, for what the other sources do
    not know. {} on any trouble; a check for humans is never touched."""
    domains = list(dict.fromkeys(domains))[:KARMA_CAP]
    if not domains or not BROWSER_FALLBACK:
        return {}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                kwargs = {"locale": "en-US", "viewport": {"width": 1400, "height": 900}}
                if _proxy_config():
                    kwargs["proxy"] = _proxy_config()
                page = browser.new_context(**kwargs).new_page()
                page.goto(KARMA_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(4000)
                page.fill("textarea#da-checker-domains", "\n".join(domains))
                page.get_by_role("button", name=re.compile("check domain authority", re.I)).click(timeout=15000)
                try:
                    page.wait_for_selector('td[title="Moz Domain Authority"]', timeout=90000)
                except Exception:
                    # Say what the page showed instead, so a refusal is not
                    # mistaken for a broken reader.
                    text = " ".join(page.inner_text("body").split())
                    print("metrics | karma showed no results; the page says: %s" % text[300:900])
                    return {}
                page.wait_for_timeout(3000)
                # Cells are read by their own label, never by position.
                rows = page.evaluate("""() => [...document.querySelectorAll('table tr')].map(tr => {
                    const v = t => (tr.querySelector('td[title^="' + t + '"]') || {}).innerText || '';
                    return [tr.cells[0] ? tr.cells[0].innerText.trim() : '', v('Moz Domain Authority').trim(), v('Moz Spam Score').trim()];
                })""")
                return parse_karma_rows(rows)
            finally:
                browser.close()
    except Exception as e:
        print("metrics | karma gave no answer (%s)" % type(e).__name__)
        return {}


def fetch_metrics(hosts, pause=2.0, known=None):
    """DA + Spam Score per host, first value per field wins:

      1. `known`: values already in the sheet for the same host or the
         same root domain - no lookup needed at all;
      2. dapacheckhub.com (exact host; small free quota, cached hosts);
      3. SEO Paradox (root domains, 200 a day);
      4. Karma Domains (ten a run), for hosts the others do not know;

    A subdomain takes its root domain's value (owner's decision,
    2026-12-21: that is the value Moz itself reports), except on the
    platforms in NO_ROOT_FALLBACK. Never raises."""
    hosts = [h for h in dict.fromkeys(
        h.strip().lower() for h in hosts if h and h.strip())]
    merged = {h: {"da": None, "spam": None, "ok": False} for h in hosts}

    def take(found, use_root):
        for h in hosts:
            cur = merged[h]
            root = root_domain(h)
            keys = [h] + ([root] if use_root and root not in NO_ROOT_FALLBACK else [])
            for k in keys:
                e = (found or {}).get(k) or {}
                # Both numbers must come from one record, or a cell filled
                # from one domain would sit beside another domain's score.
                if cur["da"] is None and e.get("da") is not None:
                    cur["da"] = e["da"]
                    if e.get("spam") is not None:
                        cur["spam"] = e["spam"]
                elif cur["da"] is not None and cur["da"] == e.get("da") and cur["spam"] is None:
                    cur["spam"] = e.get("spam")
            cur["ok"] = cur["da"] is not None or cur["spam"] is not None

    def missing():
        return [h for h in hosts if merged[h]["da"] is None or merged[h]["spam"] is None]

    take(known, True)
    for source, use_root in ((lambda m: fetch_dapa_metrics(m, pause=pause), False),
                             (lambda m: fetch_seoparadox_metrics(
                                 [root_domain(h) for h in m
                                  if root_domain(h) not in NO_ROOT_FALLBACK]), True),
                             (lambda m: fetch_karma_metrics(
                                 [h if root_domain(h) in NO_ROOT_FALLBACK else root_domain(h)
                                  for h in sorted(m, key=lambda h: merged[h]["da"] is not None)]), True)):
        todo = missing()
        if not todo:
            break
        try:
            take(source(todo), use_root)
        except Exception:
            pass
    return {h: e for h, e in merged.items() if e["ok"]}


# --------------------------------------------------------------------------
# Content score (owner, 2026-11-10): the 0-100 quality score of the
# published article behind a backlink row, under the rubric in
# SCORE_RUBRIC.md - the browser extension implements the same rubric
# and must produce the same score for the same article. Only
# article-like Types are scored, and only from the page copy the
# row's own check already obtained in this run: verdict dicts carry
# that copy under "html" (the page as served or rendered) or
# "reader_text" (the reader service's Markdown copy). No extra page
# fetch is ever made for scoring; a page no method could read is
# never scored.
# --------------------------------------------------------------------------
SCORE_ARTICLE_TYPES = frozenset({
    "blog submission", "guest posting", "web 2.0", "press release",
    "podcast", "google stack",
})
# Component weights (points) - pinned by SCORE_RUBRIC.md.
SCORE_UNIQ_POINTS = 25
SCORE_BRIEF_POINTS = 25
SCORE_LINKS_POINTS = 20
SCORE_SUBSTANCE_POINTS = 20
SCORE_HYGIENE_POINTS = 10
# Uniqueness bands (embedding cosine) and the word-overlap fallback's
# own bands - word overlap runs on a lower scale than cosine.
UNIQ_COS_FULL = 0.50    # cosine at or below -> full points
UNIQ_COS_MID = 0.65     # cosine here -> 15 points
UNIQ_COS_DUP = 0.80     # cosine at or above -> the near-duplicate band (0-5)
UNIQ_COS_SAME = 0.95    # cosine at or above -> 0 points
UNIQ_OVL_FULL = 0.40
UNIQ_OVL_MID = 0.55
UNIQ_OVL_DUP = 0.75
UNIQ_OVL_SAME = 0.90
_UNIQ_COS_ANCHORS = ((UNIQ_COS_FULL, 25.0), (UNIQ_COS_MID, 15.0),
                     (UNIQ_COS_DUP, 5.0), (UNIQ_COS_SAME, 0.0))
_UNIQ_OVL_ANCHORS = ((UNIQ_OVL_FULL, 25.0), (UNIQ_OVL_MID, 15.0),
                     (UNIQ_OVL_DUP, 5.0), (UNIQ_OVL_SAME, 0.0))
_WORD_ANCHORS = ((0, 0.0), (300, 5.0), (600, 10.0), (900, 13.0), (1200, 14.0))
_GENERIC_ANCHORS = frozenset({
    "click here", "here", "read more", "learn more", "this page",
    "this site", "link", "website", "visit", "more",
})
_CONTENT_HINTS = ("article-content", "post-content", "entry-content",
                  "post-body", "article-body", "content-body", "story-body")
_CHROME_TAGS = ("nav", "footer", "aside", "form", "script", "style",
                "noscript", "iframe", "button", "select", "textarea")


def _round_half_up(x):
    """Round to the nearest whole number, halves up - the rounding
    SCORE_RUBRIC.md fixes for both implementations (Python's round()
    would banker's-round, JavaScript's Math.round() would not)."""
    import math

    return int(math.floor(x + 0.5))


def _interp(anchors, x):
    """Piecewise-linear value of x through sorted (x, y) anchors,
    clamped to the end values outside the anchor range."""
    if x <= anchors[0][0]:
        return anchors[0][1]
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x <= x1:
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return anchors[-1][1]


def _serial_join(parts):
    """'a' / 'a and b' / 'a, b and c' - the note style used across the
    sheet's sentences (no Oxford comma)."""
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _score_words(text):
    """Word tokens of a text: whitespace-split pieces that carry at
    least one letter or digit (a stray '-' or '|' is not a word)."""
    return [w for w in (text or "").split() if any(ch.isalnum() for ch in w)]


def _phrase_hit(topic_norm, field_norm):
    """Whether the topic phrase appears in a field, both already
    norm_words()-normalized: the exact phrase as a substring, or -
    for phrases of 3+ words - at least 60% of its words present; a
    1-2 word phrase needs all of its words present."""
    tw = topic_norm.split()
    if not tw or not field_norm:
        return False
    if topic_norm in field_norm:
        return True
    fw = set(field_norm.split())
    if len(tw) <= 2:
        return all(w in fw for w in tw)
    return sum(1 for w in tw if w in fw) / len(tw) >= 0.6


def _score_topic(keyword, target):
    """The topic the brief component judges: the sheet's Keyword /
    anchor, normalized. A bare-URL or bare-domain anchor names no
    topic, so the topic is derived from the target page's path slug
    instead (dashes and underscores become spaces, pure numbers
    dropped). '' when no topic can be derived at all."""
    kw = (keyword or "").strip()
    if kw and "://" not in kw and not re.fullmatch(r"[\w.-]+\.[a-z]{2,}(/\S*)?", kw):
        words = norm_words(kw)
        if words:
            return words
    parts = target_parts(target)
    if parts:
        slug = unquote(parts[1]).replace("-", " ").replace("_", " ").replace("/", " ")
        words = " ".join(w for w in norm_words(slug).split() if not w.isdigit())
        if len(words) >= 3:
            return words
    return ""


def _main_container(soup):
    """The page's main content element: the <article>, <main> or
    content-named element holding the most words (at least 40), else
    the <body>. Returns (element, is_body_fallback)."""
    cands = list(soup.find_all(["article", "main"]))
    for el in soup.find_all(True):
        ident = ((el.get("id") or "") + " " + " ".join(el.get("class") or [])).lower()
        if any(h in ident for h in _CONTENT_HINTS):
            cands.append(el)
    best, best_n, seen = None, 0, set()
    for el in cands:
        if id(el) in seen:
            continue
        seen.add(id(el))
        n = len(_score_words(el.get_text(" ")))
        if n > best_n:
            best, best_n = el, n
    if best is not None and best_n >= 40:
        return best, False
    return (soup.body or soup), True


def _finish_features(f):
    """Word / sentence statistics over the extracted main text."""
    words = _score_words(f["main_text"])
    f["word_count"] = len(words)
    segs = [s for s in re.split(r"[.!?]+", f["main_text"]) if _score_words(s)]
    f["sentence_count"] = len(segs)
    f["avg_sentence"] = (len(words) / len(segs)) if segs else 0.0
    f["numbers"] = len(re.findall(r"\d+", f["main_text"]))
    f["opening"] = " ".join(words[:120])
    return f


def _trafilatura_text(html):
    """The page's main text from trafilatura, the boilerplate-
    stripping extractor adopted for scoring (bench, 2026-11-10: on
    an article page and on a forum page its extracted text carried
    far less site chrome than the DOM container walk - leak 0.00 and
    0.12 against 0.20 and 0.88 - at full recall of the body text).
    None when trafilatura is not installed, errors, or extracts
    nothing: the caller then keeps the container walk's text,
    exactly as before the adoption."""
    try:
        import trafilatura
    except Exception:
        return None
    try:
        text = trafilatura.extract(html or "", include_comments=False,
                                   include_tables=True)
    except Exception:
        return None
    if not text:
        return None
    return " ".join(str(text).split())


def _features_from_html(html, base_url, target):
    soup = BeautifulSoup(html or "", "html.parser")
    title = page_meta(html).get("title") or ""
    desc = ""
    tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if tag is not None:
        desc = (tag.get("content") or "").strip()
    h1_texts = [" ".join(h.get_text(" ").split()) for h in soup.find_all("h1")]
    want = target_parts(target)
    anchors = []
    if want:
        base_host = host_of(base_url)
        for a in soup.find_all("a", href=True):
            absolute = unwrap_redirect(urljoin(base_url, a["href"].strip()), base_host)
            if _is_target_link(absolute, want):
                anchors.append(" ".join(a.get_text(" ").split()))
    container, is_body = _main_container(soup)
    headings = [" ".join(h.get_text(" ").split())
                for h in container.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])]
    strip = list(_CHROME_TAGS) + (["header"] if is_body else [])
    for t in container.find_all(strip):
        t.decompose()
    images = container.find_all("img")
    page_host = host_of(base_url)
    t_host = want[0] if want else ""
    outbound = 0
    for a in container.find_all("a", href=True):
        href = (a["href"] or "").strip()
        if not href or href.lower().startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        h = host_of(urljoin(base_url, href))
        if h and h != page_host and h != t_host:
            outbound += 1
    main_text = " ".join(container.get_text(" ").split())
    traf_text = _trafilatura_text(html)
    if traf_text is not None:
        # Adopt trafilatura's text only when it is a real extraction:
        # at least 40 words (the container rule's own floor for a
        # main element) and at least half the container text's word
        # count - a stub of a page must never replace the fuller
        # copy the walk already holds. Anything less keeps the
        # container text, so a trafilatura failure or a page it
        # reads poorly scores exactly as before the adoption.
        traf_words = len(_score_words(traf_text))
        if traf_words >= 40 and 2 * traf_words >= len(_score_words(main_text)):
            main_text = traf_text
    return _finish_features({
        "source": "html",
        "title": title,
        "meta_desc": desc,
        "desc_known": True,
        "h1_texts": h1_texts,
        "h1_count": len(h1_texts),
        "headings": headings,
        "main_text": main_text,
        "target_anchors": anchors,
        "outbound": outbound,
        "images_total": len(images),
        "images_alt": sum(1 for im in images if (im.get("alt") or "").strip()),
        "has_list": any(len(lst.find_all("li")) >= 3
                        for lst in container.find_all(["ul", "ol"])),
    })


_MD_LINK_FULL = re.compile(r"!?\[([^\]]*)\]\((https?://[^)\s]+)\)")
_MD_IMG = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")


def _md_clean(text):
    return " ".join(re.sub(r"[*_`]+", "", text or "").split())


def _features_from_reader(text, base_url, target):
    """Features from a reader-service Markdown copy, for the rows no
    HTML could be obtained for. The meta description cannot be seen
    in a copy (desc_known=False); headings, links and images come
    from the Markdown syntax itself."""
    lines = (text or "").splitlines()
    title = ""
    for ln in lines[:6]:
        if ln.startswith("Title:"):
            title = ln[len("Title:"):].strip()
            break
    body_lines, started = [], False
    for ln in lines:
        if not started and ln.startswith("Markdown Content:"):
            started = True
            continue
        if started:
            body_lines.append(ln)
    if not body_lines:
        body_lines = [ln for ln in lines
                      if not ln.startswith(("Title:", "URL Source:", "Warning:"))]
    body = "\n".join(body_lines)
    headings, h1_texts = [], []
    for ln in body_lines:
        m = re.match(r"^(#{1,6})\s+(.*)$", ln.strip())
        if m:
            headings.append(_md_clean(m.group(2)))
            if len(m.group(1)) == 1:
                h1_texts.append(_md_clean(m.group(2)))
    want = target_parts(target)
    page_host = host_of(base_url)
    t_host = want[0] if want else ""
    anchors, outbound = [], 0
    for m in _MD_LINK_FULL.finditer(body):
        if m.group(0).startswith("!"):
            continue
        if want and _is_target_link(m.group(2), want):
            anchors.append(_md_clean(m.group(1)))
        h = host_of(m.group(2))
        if h and h != page_host and h != t_host:
            outbound += 1
    images = _MD_IMG.findall(body)
    text_only = _MD_IMG.sub(" ", body)
    text_only = _MD_LINK_FULL.sub(
        lambda m: "" if m.group(0).startswith("!") else m.group(1), text_only)
    text_only = re.sub(r"^#{1,6}\s+", "", text_only, flags=re.M)
    text_only = _md_clean(text_only)
    bullets = len(re.findall(r"^\s*(?:[-*]|\d+\.)\s+\S", body, flags=re.M))
    return _finish_features({
        "source": "reader",
        "title": title,
        "meta_desc": "",
        "desc_known": False,
        "h1_texts": h1_texts,
        "h1_count": len(h1_texts),
        "headings": headings,
        "main_text": text_only,
        "target_anchors": anchors,
        "outbound": outbound,
        "images_total": len(images),
        "images_alt": sum(1 for alt, _src in images if alt.strip()),
        "has_list": bullets >= 3,
    })


def extract_score_features(html=None, reader_text=None, base_url="", target=""):
    """The article facts the score judges, from the page copy a check
    already obtained (HTML preferred - it carries the full page
    facts). None when the check obtained neither."""
    if html:
        return _features_from_html(html, base_url, target)
    if reader_text:
        return _features_from_reader(reader_text, base_url, target)
    return None


def _uniq_sentence(sim, method):
    if sim is None:
        return ("Uniqueness: the only article checked in this run, so there was "
                "nothing to compare it with.")
    if method == "cosine":
        if sim < UNIQ_COS_FULL:
            return "Uniqueness: clearly different from your other articles."
        if sim < UNIQ_COS_MID:
            return ("Uniqueness: some overlap with another of your articles "
                    "(similarity %.2f), but it is mostly different." % sim)
        if sim < UNIQ_COS_DUP:
            return ("Uniqueness: quite close to another of your articles "
                    "(similarity %.2f); parts of it may repeat." % sim)
        return ("Uniqueness: very close to another article you published "
                "(similarity %.2f); it may be counted as a duplicate." % sim)
    if sim < UNIQ_OVL_FULL:
        sent = "Uniqueness: clearly different from your other articles."
    elif sim < UNIQ_OVL_MID:
        sent = ("Uniqueness: some overlap with another of your articles "
                "(word overlap %.2f), but it is mostly different." % sim)
    elif sim < UNIQ_OVL_DUP:
        sent = ("Uniqueness: quite close to another of your articles "
                "(word overlap %.2f); parts of it may repeat." % sim)
    else:
        sent = ("Uniqueness: very close to another article you published "
                "(word overlap %.2f); it may be counted as a duplicate." % sim)
    return sent + " Checked by word overlap because the matching model was unavailable."


def _brief_component(f, topic):
    pts = 0.0
    hit_title = hit_opening = False
    hit_headings = 0
    if topic:
        title_field = norm_words(f["title"] + " " + " ".join(f["h1_texts"]))
        hit_title = _phrase_hit(topic, title_field)
        hit_headings = sum(1 for h in f["headings"] if _phrase_hit(topic, norm_words(h)))
        hit_opening = _phrase_hit(topic, norm_words(f["opening"]))
        if hit_title:
            pts += 8
        if hit_headings:
            pts += 5
        if hit_opening:
            pts += 5
    n_head = len(f["headings"])
    pts += {0: 0, 1: 2, 2: 4}.get(n_head, 7)
    occ, ded = 0, 0
    if topic and f["word_count"]:
        occ = norm_words(f["main_text"]).count(topic)
        density = occ * 100.0 / f["word_count"]
        if density > 3.0:
            ded = 10
        elif density > 1.5:
            ded = 5
    pts = max(0.0, pts - ded)
    if not topic:
        sent = ("Brief: no keyword is set in the sheet, so the topic coverage "
                "could not be judged.")
    else:
        present, missing = [], []
        (present if hit_title else missing).append("the title")
        (present if hit_opening else missing).append("the opening")
        if hit_headings:
            present.append("%d heading%s" % (hit_headings, "" if hit_headings == 1 else "s"))
        else:
            missing.append("any heading")
        if not missing:
            sent = "Brief: the keyword is in %s." % _serial_join(present)
        elif not present:
            sent = ("Brief: the keyword does not appear in the title, the opening "
                    "or any heading.")
        else:
            sent = ("Brief: the keyword is in %s, but it is missing from %s."
                    % (_serial_join(present), _serial_join(missing)))
    if n_head == 0:
        sent += " The article has no headings."
    elif n_head < 3:
        sent += " The article has only %d heading%s." % (n_head, "" if n_head == 1 else "s")
    if ded:
        sent += (" The keyword is repeated too often (%d times in %d words)."
                 % (occ, f["word_count"]))
    return _round_half_up(pts), sent


def _anchor_kind(anchor_text, topic, target):
    raw = " ".join((anchor_text or "").split())
    if not raw:
        return "generic"
    tgt = (target or "").strip().lower().rstrip("/")
    naked_in = {_squash(tgt),
                _squash(tgt.replace("https://", "").replace("http://", "")),
                _squash(target_host(target) or "")}
    if _squash(raw) in naked_in and re.search(r"\.[a-z]{2,}", raw):
        return "naked"
    if topic and norm_words(raw) == topic:
        return "exact"
    if norm_words(raw) in _GENERIC_ANCHORS:
        return "generic"
    return "natural"


def _links_component(f, target, topic):
    anchors = f["target_anchors"]
    if not anchors:
        return 0, ("Links: your link is not on the page, so this part scores "
                   "nothing until the link is added.")
    pts = 10.0
    judged = anchors[0]
    kind = _anchor_kind(judged, topic, target)
    pts += {"natural": 6, "naked": 4, "exact": 3, "generic": 2}[kind]
    judged_norm = norm_words(judged)
    same = (sum(1 for a in anchors if norm_words(a) == judged_norm)
            if judged_norm else 1)
    if same >= 4:
        pts -= 3
    elif same == 3:
        pts -= 1
    ob = f["outbound"]
    pts += 4 if ob <= 15 else 3 if ob <= 30 else 1 if ob <= 50 else 0
    shown = judged[:60]
    if kind == "natural":
        sent = 'Links: your link is present with a natural anchor ("%s").' % shown
    elif kind == "exact":
        sent = ('Links: your link is present, but the anchor is the exact keyword '
                '("%s"), which looks over-optimized.' % shown)
    elif kind == "naked":
        sent = "Links: your link is present as the bare web address."
    elif judged_norm:
        sent = ('Links: your link is present, but the anchor ("%s") does not say '
                "where it goes." % shown)
    else:
        sent = ("Links: your link is present, but its anchor has no text, so it "
                "does not say where it goes.")
    if same >= 3:
        sent += " The same anchor is used %d times." % same
    if ob > 30:
        sent += " The article also carries %d links to other sites, which is a lot." % ob
    elif ob > 15:
        sent += " The article also carries %d links to other sites." % ob
    return _round_half_up(max(0.0, pts)), sent


def _substance_component(f):
    wc = f["word_count"]
    pts = _interp(_WORD_ANCHORS, wc)
    avg, ns = f["avg_sentence"], f["sentence_count"]
    if ns >= 3:
        if 10 <= avg <= 22:
            pts += 3
        elif 7 <= avg < 10 or 22 < avg <= 28:
            pts += 2
        elif 5 <= avg < 7 or 28 < avg <= 35:
            pts += 1
    evidence = f["numbers"] + (3 if f["has_list"] else 0)
    pts += 3 if evidence >= 3 else 1 if evidence >= 1 else 0
    if wc < 300:
        sent = "Substance: only %d words, which is thin." % wc
    else:
        phrase = "."
        if ns >= 3:
            if 10 <= avg <= 22:
                phrase = ", easy to read."
            elif 7 <= avg < 10:
                phrase = ", in short, choppy sentences."
            elif 5 <= avg < 7:
                phrase = ", in very short, broken sentences."
            elif 22 < avg <= 28:
                phrase = ", in long sentences."
            elif 28 < avg <= 35:
                phrase = ", in very long sentences."
            elif avg > 35:
                phrase = ", in extremely long sentences."
        sent = "Substance: %d words%s" % (wc, phrase)
    if evidence == 0:
        sent += " It has no numbers or lists to make it concrete."
    return _round_half_up(pts), sent


def _hygiene_component(f):
    pts = 0.0
    frags = []
    title = f["title"]
    if not title:
        frags.append("the title is missing")
    elif 10 <= len(title) <= 70:
        pts += 3
    else:
        pts += 1
        frags.append("the title is %d characters (best is 10 to 70)" % len(title))
    if not f["desc_known"]:
        frags.append("the description could not be checked from the plain-text copy")
    elif not f["meta_desc"]:
        frags.append("the description is missing")
    elif len(f["meta_desc"]) >= 40:
        pts += 3
    else:
        pts += 1
        frags.append("the description is short (%d characters)" % len(f["meta_desc"]))
    if f["h1_count"] == 1:
        pts += 2
    elif f["h1_count"] == 0:
        frags.append("there is no main heading (H1)")
    else:
        frags.append("there are %d main headings (H1) instead of one" % f["h1_count"])
    mt, ma = f["images_total"], f["images_alt"]
    if mt == 0:
        pts += 2
    elif ma == mt:
        pts += 2
    elif ma * 2 > mt:
        pts += 2
        frags.append("%d of %d images have no alt text" % (mt - ma, mt))
    elif ma >= 1:
        pts += 1
        frags.append("%d of %d images have no alt text" % (mt - ma, mt))
    else:
        frags.append("%d of %d images have no alt text" % (mt, mt))
    if not frags:
        if mt:
            sent = ("Hygiene: title, description, one main heading and image alt "
                    "text are all in place.")
        else:
            sent = ("Hygiene: title, description and one main heading are in "
                    "place; the article has no images.")
    else:
        sent = "Hygiene: " + _serial_join(frags) + "."
    return _round_half_up(pts), sent


def score_article(features, target, topic, sim, sim_method):
    """One article's (total, detail, parts) from its extracted
    features. sim is the row's maximum similarity against the run's
    corpus (None when the corpus was empty), sim_method 'cosine' or
    'overlap' - the method of the pair that produced the maximum."""
    if sim is None:
        u_pts = SCORE_UNIQ_POINTS
    elif sim_method == "cosine":
        u_pts = _round_half_up(_interp(_UNIQ_COS_ANCHORS, sim))
    else:
        u_pts = _round_half_up(_interp(_UNIQ_OVL_ANCHORS, sim))
    b_pts, b_sent = _brief_component(features, topic)
    l_pts, l_sent = _links_component(features, target, topic)
    s_pts, s_sent = _substance_component(features)
    h_pts, h_sent = _hygiene_component(features)
    parts = {"uniqueness": u_pts, "brief": b_pts, "links": l_pts,
             "substance": s_pts, "hygiene": h_pts}
    total = max(0, min(100, sum(parts.values())))
    detail = " ".join([_uniq_sentence(sim, sim_method), b_sent, l_sent,
                       s_sent, h_sent])
    return total, detail, parts


def score_run_candidates(cands):
    """Score every candidate of one run: a list of (total, detail,
    parts) aligned with cands, each a dict with 'features', 'target'
    and 'topic'. Uniqueness compares each article with the OTHER
    candidates of the same run - embeddings when the embedder
    answers, word containment for any pair it cannot embed."""
    texts = [c["features"]["main_text"] for c in cands]
    vecs = [_minilm_embed(t) if t else None for t in texts]
    word_sets = [set(norm_words(t).split()) for t in texts]
    out = []
    for i, cand in enumerate(cands):
        best, method = None, None
        for j in range(len(cands)):
            if i == j:
                continue
            if vecs[i] is not None and vecs[j] is not None:
                s, m = _embed_cosine(vecs[i], vecs[j]), "cosine"
            else:
                a, b = word_sets[i], word_sets[j]
                if not a or not b:
                    continue
                s, m = len(a & b) / min(len(a), len(b)), "overlap"
            if best is None or s > best:
                best, method = s, m
        if best is None and len(cands) > 1:
            # Other articles were read but no pair could be measured
            # (empty texts): nothing shared that could be measured.
            best, method = 0.0, "cosine"
        out.append(score_article(cand["features"], cand["target"],
                                 cand["topic"], best, method))
    return out


def _score_cell_value(value):
    """The sheet's current Score cell as a whole number, or None when
    it holds no usable number (blank, text)."""
    try:
        n = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return int(n) if n == int(n) else None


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


def find_score_cols(header):
    """Indexes of the Score and Score detail columns, as (score_i,
    detail_i); either may be None. Matched by their exact names:
    'Score' is a prefix of 'Score detail', so a startswith lookup
    (find_col) could hand back the detail column for the score."""
    score = detail = None
    for i, cell in enumerate(header):
        name = clean_header(cell).lower()
        if score is None and name == "score":
            score = i
        elif detail is None and name == "score detail":
            detail = i
    return score, detail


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
METRICS_STATS_FILE = os.environ.get("METRICS_STATS", "metrics_stats.json")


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


SECOND_PASS_PAUSE = 120  # seconds between the main pass and the second pass
SECOND_PASS_CAP = 15     # most rows the second pass re-runs in one run
FLUSH_EVERY = 25         # settled rows between incremental writes (B3)
# The one note a row gets when its own check could not be finished inside
# the run (B3): it settles as a plain retry - no status, no Last checked
# stamp - so the row simply stays due. The wording carries no manual
# marker, no confirmation segment and no comment phrase, so no reader on
# either side can mistake it for any of those.
CHECK_FAILED_NOTE = "The check could not be finished for this row. It will be tried again tomorrow."
# B7 write-time revalidation (owner-approved 2026-11-30): a status may
# only be written when this check's own note is real evidence for it.
# The phrases below mark a note whose check never saw the page at all
# (the site blocked the check; nothing could be confirmed). A live or
# gone verdict carrying such a note is an internal mismatch and is
# settled as note-only instead, so the sheet can never show a status
# its own note contradicts. And when a note-only outcome lands on a
# row that already carries a status, the note must say plainly that
# this check did not confirm that status (STATUS_UNCONFIRMED_SENTENCE)
# - the same sentence the browser extension writes, word for word.
UNSEEN_NOTE_MARKERS = ("blocked the automatic check",
                       "could not be confirmed in any way")
STATUS_UNCONFIRMED_SENTENCE = "The status shown was not confirmed by this check."
# B8 (2026-12-21): a reader-copy miss must not re-mark a row the
# browser extension already confirmed. Sites that wall off datacenter
# fetches (Medium, Substack, Product Hunt and the blog networks) can
# only be read here as a plain-text copy, and that copy often carries
# no target link even when the real page does - so the verdict is
# page-alive Live with a "Manual check" note. The extension confirms
# the row in the owner's browser, then the next 3-day recheck here
# stamped the manual marker straight back on: 99 rows churned that
# way and the manual queue could never drain. When the row already
# stands Live on a browser confirmation, the miss is recorded as a
# plain disclosure - browser token kept, B7 sentence kept, no manual
# marker - so the row stays settled until the extension's own verify
# rotation looks again. Rows never browser-confirmed keep the marker
# and stay in the extension's queue exactly as before.
READER_MISS_NOTE_PREFIX = ("Manual check: a plain-text copy of the page "
                           "was read, but your link was not found")
BROWSER_CONFIRMED_TOKEN = "(checked in your browser)"


def _second_pass_exempt(result):
    """Whether an unconfirmed outcome is unconfirmed BY DESIGN, so a
    same-day second look is pointless: the comment grey-zone probable
    (the signal already looked as closely as a machine can today) and
    a comment's day-1 miss (its own rule already promises exactly one
    retry, tomorrow - re-running it today must not disturb the
    day-1/day-2 counting)."""
    note = result.get("note") or ""
    return (note == COMMENT_PROBABLE_NOTE
            or note.startswith("Your comment was not found on the page"))


def _second_pass_pick(first, second):
    """Which of two looks at the same row, minutes apart, the run
    settles on. A settled second look (Live / 404) always wins - the
    first look's failure was the transient one. A second look that
    learned something different (its note differs) wins on its fresher
    evidence. A second look that failed the same way changes nothing:
    the FIRST outcome stands, note and all, so a row's record never
    churns between two wordings of the same failure."""
    if second["result"] in ("live", "gone"):
        return second
    if (second.get("note") or "") != (first.get("note") or ""):
        return second
    return first


def run(ws, today, force=False, dry_run=False, recheck_days=3, max_seconds=5400, checker=check_link, pause=1.5,
        metrics_fetcher=None, index_gate=None,
        second_pass_pause=SECOND_PASS_PAUSE, second_pass_cap=SECOND_PASS_CAP, only_rows=None):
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
    cols["keyword"] = find_col(header, "Keyword")  # optional; the visual check tries the anchor text too
    cols["idx_checked"] = find_col(header, "Last index check")  # optional; comment rows set it
    cols["idx_note"] = find_col(header, "Auto index note")  # optional; comment rows set it
    cols["da"], cols["ss"] = find_metric_cols(header)  # optional; DA / SS auto-fill (2026-11-02)
    cols["score"], cols["score_detail"] = find_score_cols(header)  # optional; content score (2026-11-10)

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
    written = {"status": 0, "raw": 0}  # B3: how much of each list is already in the sheet
    settled_since_flush = 0
    stats = Counter()
    report = {"tab": ws.title, "checked": 0, "live": 0, "gone": 0, "manual": 0, "retry": 0,
              "new_live": [], "new_gone": [], "manual_rows": [],
              "metrics_pending_hosts": 0,
              "metrics": {"hosts_attempted": 0, "da_filled": 0, "ss_filled": 0, "failed_hosts": []}}
    metric_rows = []  # (row_number, host) for every row this run actually checks
    score_candidates = []  # article rows whose content this run read (content score)
    _IMAGE_PHASH_RUN.clear()  # image-reuse observations belong to one run only
    deferred = []  # rows held for the in-run second pass (see below)
    started = time.time()

    def flush():
        """B3: write the cells settled so far, every FLUSH_EVERY settled
        rows, so a failure later in the run cannot lose them. The cell
        lists themselves stay complete - they are the run's record and
        this function's return value; only the not-yet-written tail is
        sent. A dry run writes nothing, ever, and its would-change
        total still counts every cell."""
        if dry_run:
            return
        if len(status_cells) > written["status"]:
            write_cells(ws, status_cells[written["status"]:], "USER_ENTERED")  # dropdown values, and dates so they parse as real dates (matching the extension)
            written["status"] = len(status_cells)
        if len(raw_cells) > written["raw"]:
            write_cells(ws, raw_cells[written["raw"]:], "RAW")
            written["raw"] = len(raw_cells)
        save_report_phase("phase1", report)

    def settle(ctx, result):
        """Record one row's outcome: the status / index / note cells,
        the run's stats and report, and a content-score candidacy.
        Every checked row is settled exactly once - in the main loop,
        or after the second pass for the rows that were held back."""
        row_no, url = ctx["row_no"], ctx["url"]
        status_now, index_now = ctx["status_now"], ctx["index_now"]
        row_type, comment_mode = ctx["row_type"], ctx["comment_mode"]
        target_cell, anchor_text = ctx["target"], ctx["anchor"]
        kind, note = result["result"], result["note"]
        # B7 (see UNSEEN_NOTE_MARKERS): revalidate before anything is
        # recorded, so the stats, the report and the sheet all see the
        # downgraded outcome, never the mismatched one.
        if kind in ("live", "gone") and any(m in note for m in UNSEEN_NOTE_MARKERS):
            print("B7 | row %d | blocked a %s write: the note says the page "
                  "could not be seen" % (row_no, kind))
            kind = "manual"
            stats["revalidated"] += 1
        if kind in ("manual", "retry") and status_now in ("Live", "404") \
                and STATUS_UNCONFIRMED_SENTENCE not in note:
            note = note + " " + STATUS_UNCONFIRMED_SENTENCE
        if kind == "live" and status_now == "Live" \
                and note.startswith(READER_MISS_NOTE_PREFIX) \
                and BROWSER_CONFIRMED_TOKEN in str(ctx["row"][cols["note"]] or ""):
            kept = ""
            marker = "The page does link to your site"
            if marker in note:
                kept = " " + note[note.index(marker):].replace(
                    " It will be retried automatically.", "")
            note = ("Your link was confirmed earlier (checked in your "
                    "browser). A plain-text copy of the page was read "
                    "today, but your link was not found in it." + kept +
                    " " + STATUS_UNCONFIRMED_SENTENCE)
            stats["browser_kept"] += 1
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

        if (kind == "live" and not comment_mode and cols.get("score") is not None
                and row_type in SCORE_ARTICLE_TYPES and target_parts(target_cell)):
            # Content score candidate: an article-type row whose
            # article this check actually read (the verdict carries
            # the copy it was judged from). The score itself is
            # computed after the loop, when the run's whole article
            # corpus is known (see SCORE_RUBRIC.md).
            feats = extract_score_features(
                html=result.get("html"), reader_text=result.get("reader_text"),
                base_url=result.get("final_url") or url, target=target_cell)
            if feats is not None:
                score_candidates.append({
                    "row_no": row_no,
                    "target": target_cell,
                    "topic": _score_topic(anchor_text, target_cell),
                    "features": feats,
                    "current_score": ctx["row"][cols["score"]],
                    "current_detail": (ctx["row"][cols["score_detail"]]
                                       if cols.get("score_detail") is not None else ""),
                })

    def settle_safely(ctx, result):
        """settle() under B3 isolation, plus the chunk counter. If
        recording one row's outcome throws, that row alone is rolled
        back - every cell and counter this settle touched - and
        re-settled as a plain retry (no status, no Last checked stamp:
        the row stays due), and the run goes on. The rollback only ever
        touches this settle's own appends: a row's cells are never
        split by a flush, because flushes happen here, between settles.
        If even the minimal retry record throws, the row is left
        exactly as the run found it."""
        nonlocal settled_since_flush
        snap_stats = Counter(stats)
        snap_counts = {k: report[k] for k in ("checked", "live", "gone", "manual", "retry")}
        snap_lists = {k: len(report[k]) for k in ("new_live", "new_gone", "manual_rows")}
        mark = (len(status_cells), len(raw_cells), len(score_candidates))

        def rollback():
            del status_cells[mark[0]:]
            del raw_cells[mark[1]:]
            del score_candidates[mark[2]:]
            stats.clear()
            stats.update(snap_stats)
            report.update(snap_counts)
            for k, n in snap_lists.items():
                del report[k][n:]

        try:
            settle(ctx, result)
        except Exception as e:
            rollback()
            print("row %d | recording the outcome failed (%s: %s); the row is left due for the next run."
                  % (ctx["row_no"], type(e).__name__, e))
            try:
                settle(ctx, {"result": "retry", "note": CHECK_FAILED_NOTE})
            except Exception:
                rollback()
        settled_since_flush += 1
        if settled_since_flush >= FLUSH_EVERY:
            settled_since_flush = 0
            flush()

    # Never-checked rows first, then the longest-unchecked. Going top to
    # bottom starved the newest rows: whenever the time budget ran out it
    # was always the bottom of the sheet that went unchecked.
    def _age_key(i):
        r = rows[i]
        last = parse_date(r[cols["checked"]]) if cols["checked"] < len(r) else None
        return (last or date.min, i)

    for r_i in sorted(range(hdr_i + 1, len(rows)), key=_age_key):
        if time.time() - started > max_seconds:
            stats["left_for_next_run"] += 1
            continue
        row = rows[r_i] + [""] * max(0, width - len(rows[r_i]))
        url = full_url(row[cols["url"]])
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
        anchor_text = row[cols["keyword"]] if cols.get("keyword") is not None else ""
        if only_rows and (r_i + 1) not in only_rows:
            continue
        brand = brand_hosts(row[cols["project"]] if cols.get("project") is not None else "", "")
        _set_brand(brand)
        try:
            result = checker(url, target_cell, forum=(row_type == "forum"),
                             community=(row_type == "community"),
                             comment_mode=comment_mode, hosts=hosts,
                             today=today, prev_miss_date=prev_miss_date,
                             anchor=anchor_text or None)
            if row_type == "image submission" and not comment_mode:
                # The backlink on these placements is often burned into
                # the picture itself: when no clickable link could be
                # confirmed, the visual check reads the page's main image
                # before the row is settled (see _image_fallback).
                _set_image_row(r_i + 1)
                try:
                    result = _image_fallback(result, url, target_cell, anchor_text or None)
                finally:
                    _set_image_row(None)
        except Exception as e:
            # B3 isolation: a check that throws (a parser rung, the
            # visual fallback) loses only its own row. The outcome is a
            # plain retry - no status, no Last checked stamp - so the
            # row stays due and flows through the normal path below,
            # the in-run second pass included.
            print("row %d | check could not be finished (%s: %s); it will be tried again tomorrow."
                  % (r_i + 1, type(e).__name__, e))
            result = {"result": "retry", "note": CHECK_FAILED_NOTE}
        metric_rows.append((r_i + 1, host_of(url)))
        time.sleep(pause)
        ctx = {"row_no": r_i + 1, "url": url, "target": target_cell,
               "row_type": row_type, "status_now": status_now,
               "index_now": index_now, "comment_mode": comment_mode,
               "anchor": anchor_text, "row": row, "brand": brand,
               "kwargs": {"forum": row_type == "forum",
                          "community": row_type == "community",
                          "comment_mode": comment_mode, "hosts": hosts,
                          "today": today, "prev_miss_date": prev_miss_date,
                          "anchor": anchor_text or None}}
        if result["result"] in ("retry", "manual") \
                and not _second_pass_exempt(result) \
                and len(deferred) < second_pass_cap:
            # Held for the in-run second pass below: a transient
            # failure (a dropped connection, a bot wall that lifts, a
            # slow site) earns one more look in THIS run instead of
            # waiting for tomorrow's. Outcomes that are unconfirmed
            # BY DESIGN (the comment grey-zone probable, a comment's
            # day-1 miss) are never held - see _second_pass_exempt.
            deferred.append((ctx, result))
            continue
        settle_safely(ctx, result)

    if deferred:
        # The in-run second pass (owner's direction, 2026-11-10:
        # unconfirmed rows must shrink towards zero - a row that only
        # failed for a moment should not wait a day for its next
        # look). A real pause first: many walls are rate-based and
        # lift within a couple of minutes. Each held row is re-checked
        # once, with the same arguments as its first look, and
        # _second_pass_pick decides which look the run settles on.
        if second_pass_pause:
            time.sleep(second_pass_pause)
        for ctx, first in deferred:
            _set_brand(ctx["brand"])
            try:
                result = checker(ctx["url"], ctx["target"], **ctx["kwargs"])
                if ctx["row_type"] == "image submission" and not ctx["comment_mode"]:
                    _set_image_row(ctx["row_no"])
                    try:
                        result = _image_fallback(result, ctx["url"], ctx["target"],
                                                 ctx["kwargs"]["anchor"])
                    finally:
                        _set_image_row(None)
            except Exception as e:
                # B3 isolation, as in the main loop: only this row is
                # lost, and it settles as the plain retry it already
                # effectively was.
                print("row %d | second look could not be finished (%s: %s); it will be tried again tomorrow."
                      % (ctx["row_no"], type(e).__name__, e))
                result = {"result": "retry", "note": CHECK_FAILED_NOTE}
            settle_safely(ctx, _second_pass_pick(first, result))

    # Content score: computed once the loop has read every article of
    # the run (uniqueness compares the articles of the SAME run). A
    # score identical to the sheet's is not written again. Scoring
    # must never break the run: any failure leaves the scores as they
    # are and the checks' own writes proceed.
    if score_candidates:
        try:
            scored = score_run_candidates(score_candidates)
        except Exception as e:
            print("Note: content scoring failed (%s); scores left as they are." % e)
            scored = []
        for cand, outcome in zip(score_candidates, scored):
            total, detail = outcome[0], outcome[1]
            stats["scored"] += 1
            if _score_cell_value(cand["current_score"]) != total:
                status_cells.append((cand["row_no"], cols["score"], total))
            if (cols.get("score_detail") is not None
                    and cand["current_detail"].strip() != detail):
                raw_cells.append((cand["row_no"], cols["score_detail"], detail))
            print("score | row %d | %d | %s" % (cand["row_no"], total, detail))

    # Image reuse (log-only, see _report_image_reuse): said once the
    # loop and the second pass have both settled, so every Image
    # Submission image this run obtained takes part in the comparison.
    _report_image_reuse()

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
            u = full_url(rw[cols["url"]])
            if not u.lower().startswith(("http://", "https://")):
                continue
            if norm_status(rw[cols["status"]]).lower() in ("rejected",):
                continue
            # Pitched rows ARE included here (owner, 2026-11-29): their
            # DA/SS must show in the sheet even though their live and
            # index checks stay off - those remain the owner's buttons.
            da_empty = (cols["da"] is not None
                        and not str(rw[cols["da"]]).strip())
            ss_empty = (cols["ss"] is not None
                        and not str(rw[cols["ss"]]).strip())
            if da_empty or ss_empty:
                h = host_of(u)
                if h:
                    pending_rows.append((r_i + 1, h))

        ordered_hosts, seen_h = [], set()
        for _rn, h in pending_rows:
            if h and h not in seen_h:
                seen_h.add(h)
                ordered_hosts.append(h)
        hosts = ordered_hosts
        host_set = set(hosts)
        pending_hosts = {h for _rn, h in pending_rows}
        report["metrics_pending_hosts"] = sum(
            1 for h in hosts if h in pending_hosts)

        # Only rows with an empty cell receive values, and only in that
        # empty cell: a value already in the sheet is never overwritten.
        write_rows = pending_rows
        known = {}
        for r_i in range(hdr_i + 1, len(rows)):
            rw = rows[r_i] + [""] * max(0, width - len(rows[r_i]))
            da = _metric_value(rw[cols["da"]].strip() or None) if cols["da"] is not None else None
            ss = _metric_value(rw[cols["ss"]].strip() or None) if cols["ss"] is not None else None
            h = host_of(full_url(rw[cols["url"]]))
            if h and da is not None and ss is not None:
                known.setdefault(h, {"da": da, "spam": ss})
                known.setdefault(root_domain(h), {"da": da, "spam": ss})

        if hosts:
            metrics["hosts_attempted"] = len(hosts)
            fetcher = (metrics_fetcher if metrics_fetcher is not None
                       else (lambda hs: fetch_metrics(hs, known=known)))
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
                have = rows[row_no - 1] + [""] * max(0, width - len(rows[row_no - 1]))
                if (cols["da"] is not None and entry.get("da") is not None
                        and not have[cols["da"]].strip()):
                    status_cells.append((row_no, cols["da"], entry["da"]))
                    metrics["da_filled"] += 1
                if (cols["ss"] is not None and entry.get("spam") is not None
                        and not have[cols["ss"]].strip()):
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
        flush()  # whatever the chunked flushes have not written yet (scores, metrics, the tail rows)
    print("Summary:", dict(stats))
    if not dry_run:
        # Metrics visibility (owner-approved 2026-11-30): leave the
        # day's DA/SS outcome in a small file of its own. The evening
        # report runs as its own job with no run data; the workflow
        # carries this file across from the check run, so a day on
        # which both sources stayed silent still shows up in the
        # report instead of passing unnoticed.
        try:
            with open(METRICS_STATS_FILE, "w") as f:
                json.dump({"date": today.isoformat(),
                           "hosts_attempted": metrics["hosts_attempted"],
                           "da_filled": metrics["da_filled"],
                           "ss_filled": metrics["ss_filled"],
                           "failed_hosts": len(metrics["failed_hosts"]),
                           "metrics_pending_hosts": report["metrics_pending_hosts"]}, f)
        except Exception:
            pass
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


# Phase 2 (indexing) gets its own hard time budget, well inside the
# workflow's job cap alongside phase 1's own budget: a phase that
# overruns the cap loses the whole run, as 2026-12-09's cancelled
# check run proved. The budgets were sized for a private repo's
# included Actions minutes; the repo went public on 2026-12-16
# (unlimited minutes, workflow cap raised to 240 minutes), so both
# phases get room to drain their queues instead of starving them -
# the 25-minute phase 2 left 38 rows index-overdue by 2026-12-20.
INDEX_PHASE_MAX_SECONDS = 3600


def main():
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="check every link now, ignore the 3-day rule")
    ap.add_argument("--dry-run", action="store_true", help="show changes, write nothing")
    ap.add_argument("--no-index", action="store_true",
                    help="skip phase 2 (indexing runs on its own schedule, 13:00 PKT)")
    args = ap.parse_args()
    force = args.force or os.environ.get("FORCE", "").lower() in ("true", "1", "yes")
    dry_run = args.dry_run or os.environ.get("DRY_RUN", "").lower() in ("true", "1", "yes")
    today = datetime.now(timezone.utc).date()
    ws = open_worksheet()
    only_rows = {int(n) for n in re.findall(r"\d+", os.environ.get("ONLY_ROWS", ""))}
    if only_rows and not dry_run:
        raise SystemExit("ONLY_ROWS is a test option and needs a dry run.")
    run(ws, today, force=force, dry_run=dry_run, only_rows=only_rows)

    print("\n=== Phase 2: indexing ===")
    if args.no_index or os.environ.get("SKIP_INDEX", "").lower() in ("true", "1", "yes"):
        print("Skipped: the indexing phase runs on its own schedule (13:00 PKT).")
        return 0
    try:
        import check_index

        check_index.run_all(
            ws.spreadsheet, json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]), today,
            force=force, dry_run=dry_run, max_seconds=INDEX_PHASE_MAX_SECONDS,
        )
    except Exception as e:  # phase 1 is already saved; make the failure visible (red run)
        print("Phase 2 (indexing) failed: %s: %s" % (type(e).__name__, e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
