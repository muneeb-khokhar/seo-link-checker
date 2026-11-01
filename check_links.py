#!/usr/bin/env python3
"""
SEO Link Checker, phase 1: live / 404.

Reads the "Backlinks" tab of the SEO Report Workbook, checks every link that is
due (never checked, or last checked 7 or more days ago) and writes the result back.

Rules
- Page opens (HTTP 2xx) AND has a clickable link to the target site  -> Link status = Live
- HTTP 404 or 410                                                    -> Link status = 404
                                                                        Index status = Non-indexed
- 404 link that is Live again and Index status is Non-indexed         -> Index status = Pending
- A page that blocks the plain fetch (401/403/451) or whose link cannot be
  confirmed in the plain HTML is retried once in a real Chromium browser
  (Playwright), and after that once through a public reader service. If no
  method can confirm the link, the verdict stays manual - a blocked page is
  never guessed Live. A bot-check / challenge page is never solved or
  bypassed; it just means the verdict stays manual.
- Rows whose last verdict was unconfirmed (the Auto check note says
  "Manual check" or "Check by hand") are due again on EVERY run until they
  get a confirmed verdict (Live or 404). Confirmed rows keep the 7-day rule.
- Anything else (timeout, PDF ...)                                    -> status is NOT changed,
                                                                        a note is written in "Auto check note"
- Rows with status Rejected, or without a URL, are skipped.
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


def target_host(target):
    t = (target or "").strip()
    if t and "://" not in t:
        t = "https://" + t
    return host_of(t)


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


def find_target_link(html, base_url, t_host):
    """Raw-HTML fallback search for a real <a href> pointing at t_host.

    BeautifulSoup misses anchors in badly malformed markup; this scans the raw
    page instead. HTML comments and script/style blocks are stripped first, so
    a commented-out or scripted example link does not count.
    Returns (found, nofollow).
    """
    text = _SCRIPT_STYLE.sub(" ", _COMMENT.sub(" ", html or ""))
    for m in _A_TAG.finditer(text):
        tag = m.group(0)
        href = _attr(tag, _HREF)
        if not href:
            continue
        if host_of(urljoin(base_url, href.strip())) == t_host:
            return True, "nofollow" in _attr(tag, _REL).lower()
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
    """Look for a clickable link to the target site in this HTML.

    Returns a 'live' verdict dict (with title / noindex / canonical facts
    attached for the log), or None when no link can be confirmed.
    """
    meta = page_meta(html)
    t_host = target_host(target)
    if not t_host:
        return dict({"result": "live", "note": "Page opens. No target page is set, so the link itself was not checked."}, **meta)
    suffix = " (checked in a real browser)" if via_browser else ""

    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=True):
        absolute = urljoin(final_url, a["href"].strip())
        if host_of(absolute) == t_host:
            rel = a.get("rel") or []
            rel = " ".join(rel) if isinstance(rel, list) else str(rel)
            note = "Link found" + (" (nofollow)" if "nofollow" in rel.lower() else "") + suffix + "."
            return dict({"result": "live", "note": note}, **meta)

    found, nofollow = find_target_link(html, final_url, t_host)
    if found:
        return dict({"result": "live", "note": "Link found" + (" (nofollow)" if nofollow else "") + suffix + "."}, **meta)
    return None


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


def browser_verdict(url, target):
    """Verdict from a real-browser visit, or None when the browser could not
    produce a trustworthy answer either (blocked, challenge, error)."""
    status, final, html = fetch_with_browser(url)
    if status is None or status == -1:
        return None
    if status in (404, 410):
        return {"result": "gone", "note": "Page returned %d (checked in a real browser)." % status}
    if status in BLOCKED_CODES or status == 429 or status >= 500 or not (200 <= status < 300):
        return None
    return analyse_html(html, final, target, via_browser=True)


_MD_URL = re.compile(r"https?://[^\s\)\]\"'<>|]+")


def reader_verdict(url, target):
    """Last step of the fetch ladder: load the page through a public reader
    service (r.jina.ai), which returns the page as Markdown text.

    Returns a 'live' or 'manual' verdict dict, or None when the service is
    unavailable (blocked, error, timeout). An unavailable source is never
    treated as a verdict about the page.
    """
    t_host = target_host(target)
    if not t_host:
        return None
    try:
        r = requests.get("https://r.jina.ai/" + url, headers=HEADERS, timeout=30)
    except Exception:
        return None
    if r is None or r.status_code != 200:
        return None
    for m in _MD_URL.finditer(r.text or ""):
        if host_of(m.group(0).rstrip(".,;:")) == t_host:
            return {"result": "live", "note": "Link found (confirmed through a reader service)."}
    return {
        "result": "manual",
        "note": "Manual check: the page was loaded through a reader service, but your link was "
                "not found on it. It will be retried automatically.",
    }


def check_link(url, target):
    """Return {"result": live|gone|manual|retry, "note": text}."""
    r, err = fetch(url)
    if r is None:
        return {"result": "retry", "note": "Could not reach the page (%s). Will try again tomorrow." % type(err).__name__}

    if r.status_code in BLOCKED_CODES:
        # one retry on the other host form (www. <-> bare) before giving up
        alt = alternate_url(url)
        if alt:
            r2, _err2 = fetch(alt)
            if r2 is not None and r2.status_code not in BLOCKED_CODES:
                r = r2

    code = r.status_code
    if code in (404, 410):
        return {"result": "gone", "note": "Page returned %d." % code}
    if code in BLOCKED_CODES:
        verdict = browser_verdict(url, target)
        if verdict is not None:
            return verdict
        verdict = reader_verdict(url, target)
        if verdict is not None:
            return verdict
        return {
            "result": "manual",
            "note": "Site blocks automatic checks (HTTP %d). Manual check: page could not be "
                    "confirmed by any method (last result: HTTP %d). It will be retried "
                    "automatically." % (code, code),
        }
    if code == 429 or code >= 500:
        return {"result": "retry", "note": "Site answered HTTP %d. Will try again tomorrow." % code}
    if not 200 <= code < 300:
        return {"result": "manual", "note": "Unexpected HTTP %d. Check by hand." % code}

    ctype = r.headers.get("Content-Type", "").lower()
    if "html" not in ctype and "xml" not in ctype:
        return {"result": "manual", "note": "Not a normal web page (for example a PDF). Check by hand."}

    verdict = analyse_html(r.text, r.url, target)
    if verdict is not None:
        return verdict

    # The plain HTML has no confirmable link - the page may be built by
    # JavaScript, so give a real browser one try, then the reader service,
    # before calling it manual.
    verdict = browser_verdict(url, target)
    if verdict is None:
        verdict = reader_verdict(url, target)
    if verdict is not None:
        for k, v in page_meta(r.text).items():
            verdict.setdefault(k, v)
        return verdict

    meta = page_meta(r.text)
    t_host = target_host(target)
    if t_host and t_host in r.text.lower():
        return dict({
            "result": "manual",
            "note": "Your domain is on the page but not as a clickable link. Manual check: "
                    "it will be retried automatically.",
        }, **meta)
    return dict({
        "result": "manual",
        "note": "Page opens but your link was not found (removed, or built by JavaScript). "
                "Manual check: link could not be confirmed by any method. It will be "
                "retried automatically.",
    }, **meta)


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
def run(ws, today, force=False, dry_run=False, recheck_days=7, max_seconds=1500, checker=check_link, pause=1.5):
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
              "new_live": [], "new_gone": [], "manual_rows": []}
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
        if status_now == "Rejected":
            stats["skipped_rejected"] += 1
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

        result = checker(url, row[cols["target"]])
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
            raw_cells.append((row_no, cols["checked"], today.isoformat()))
        meta_bits = []
        if result.get("title"):
            meta_bits.append("title=%r" % result["title"][:80])
        if result.get("noindex"):
            meta_bits.append("noindex=yes")
        if result.get("canonical"):
            meta_bits.append("canonical=%s" % result["canonical"][:80])
        print("row %d | %s | %s | %s%s" % (row_no, kind.upper(), url[:70], note,
                                           (" | " + ", ".join(meta_bits)) if meta_bits else ""))

    if dry_run:
        print("DRY RUN: nothing was written. Would change %d status cells." % len(status_cells))
    else:
        write_cells(ws, status_cells, "USER_ENTERED")  # same way the dropdown stores values
        write_cells(ws, raw_cells, "RAW")
    print("Summary:", dict(stats))
    save_report_phase("phase1", report)
    return {"stats": dict(stats), "status_cells": status_cells, "raw_cells": raw_cells, "cols": cols}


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
    args = ap.parse_args()
    force = args.force or os.environ.get("FORCE", "").lower() in ("true", "1", "yes")
    dry_run = args.dry_run or os.environ.get("DRY_RUN", "").lower() in ("true", "1", "yes")
    today = datetime.now(timezone.utc).date()
    ws = open_worksheet()
    run(ws, today, force=force, dry_run=dry_run)

    print("\n=== Phase 2: indexing ===")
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
