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
- Anything else (site blocks bots, timeout, link not found, PDF ...)  -> status is NOT changed,
                                                                        a note is written in "Auto check note"
- Rows with status Rejected, or without a URL, are skipped.
- Indexed links are never re-checked for indexing here (indexing is phase 2).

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
from urllib.parse import urljoin, urlparse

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
        return {"result": "manual", "note": "Site blocks automatic checks (HTTP %d). Check by hand." % code}
    if code == 429 or code >= 500:
        return {"result": "retry", "note": "Site answered HTTP %d. Will try again tomorrow." % code}
    if not 200 <= code < 300:
        return {"result": "manual", "note": "Unexpected HTTP %d. Check by hand." % code}

    ctype = r.headers.get("Content-Type", "").lower()
    if "html" not in ctype and "xml" not in ctype:
        return {"result": "manual", "note": "Not a normal web page (for example a PDF). Check by hand."}

    t_host = target_host(target)
    if not t_host:
        return {"result": "live", "note": "Page opens. No target page is set, so the link itself was not checked."}

    soup = BeautifulSoup(r.text, "html.parser")
    for a in soup.find_all("a", href=True):
        absolute = urljoin(r.url, a["href"].strip())
        if host_of(absolute) == t_host:
            rel = a.get("rel") or []
            rel = " ".join(rel) if isinstance(rel, list) else str(rel)
            note = "Link found" + (" (nofollow)." if "nofollow" in rel.lower() else ".")
            return {"result": "live", "note": note}

    found, nofollow = find_target_link(r.text, r.url, t_host)
    if found:
        return {"result": "live", "note": "Link found" + (" (nofollow)." if nofollow else ".")}

    if t_host in r.text.lower():
        return {"result": "manual", "note": "Your domain is on the page but not as a clickable link. Check by hand."}
    return {
        "result": "manual",
        "note": "Page opens but your link was not found (removed, or built by JavaScript). Check by hand.",
    }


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
            stats["not_due"] += 1
            continue

        result = checker(url, row[cols["target"]])
        time.sleep(pause)
        kind, note = result["result"], result["note"]
        row_no = r_i + 1
        stats[kind] += 1

        if kind == "live":
            if status_now != "Live":
                status_cells.append((row_no, cols["status"], "Live"))
            if status_now == "404" and index_now == "Non-indexed":
                status_cells.append((row_no, cols["index"], "Pending"))
        elif kind == "gone":
            if status_now != "404":
                status_cells.append((row_no, cols["status"], "404"))
            if index_now != "Non-indexed":
                status_cells.append((row_no, cols["index"], "Non-indexed"))

        raw_cells.append((row_no, cols["note"], "%s %s" % (today.isoformat(), note)))
        if kind != "retry":  # a retry keeps the link "due" so tomorrow's run tries again
            raw_cells.append((row_no, cols["checked"], today.isoformat()))
        print("row %d | %s | %s | %s" % (row_no, kind.upper(), url[:70], note))

    if dry_run:
        print("DRY RUN: nothing was written. Would change %d status cells." % len(status_cells))
    else:
        write_cells(ws, status_cells, "USER_ENTERED")  # same way the dropdown stores values
        write_cells(ws, raw_cells, "RAW")
    print("Summary:", dict(stats))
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
