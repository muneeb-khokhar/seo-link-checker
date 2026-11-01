#!/usr/bin/env python3
"""
SEO Link Checker, phase 2: indexing.

Runs right after the live/404 check (check_links.py calls it), so one daily run does both.

Which rows are looked at
- Backlinks tab only (decided 2026-11-01: the automated checks run on the
  Backlinks tab alone; the other tabs carry no auto-check columns):
  Link status = Live, Index status not Indexed
- Indexed rows are never checked again. 404 / not-live rows are skipped (phase 1 already set them).

How the Index status is decided (fully automatic, from web search evidence)
- The exact page URL is searched on two independent sources: Bing and the
  DuckDuckGo HTML results page. Each source answers FOUND (the exact URL is
  in its results), NOT_FOUND (the search worked and the URL is not there) or
  ERROR (the search could not be run - blocked, timeout, unparsable).
- Both sources FOUND, or one FOUND and the other ERROR
      -> Index status = Indexed.
- One FOUND and the other NOT_FOUND (the sources disagree)
      -> no status change; the row is checked again on the next run.
- Both NOT_FOUND, first time
      -> no status change; the row is checked again on the next run.
- Both NOT_FOUND, second time in a row
      -> Index status = Non-indexed.
- Both ERROR
      -> nothing changes and no date is stamped; the next run tries again.
A status is only ever written when the evidence supports it - the script
never guesses.

Two columns are used on the Backlinks tab (created automatically if missing):
"Last index check" and "Auto index note". The owner's own Notes column is
never touched.

At the end, the run's outcome is saved to report_data.json and the PDF
report step runs (see send_report.py). A report failure never fails the run.
"""
import re
import time
from collections import Counter
from urllib.parse import parse_qs, unquote, urlparse

import requests
from bs4 import BeautifulSoup

from check_links import (HEADERS, clean_header, find_col, norm_status,
                         parse_date, save_report_phase, write_cells)

TABS = [
    {"tab": "Backlinks", "url": "Backlink URL", "status": "Link status", "ok": "Live"},
]

FOUND = "FOUND"
NOT_FOUND = "NOT_FOUND"
ERROR = "ERROR"
TIMEOUT = 20
RECHECK_MARKERS = ("will re-check", "will retry")
_MISS = re.compile(r"\(miss (\d+)\)")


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


def bing_search(url):
    """Search Bing for the exact page URL. Returns FOUND / NOT_FOUND / ERROR."""
    try:
        r = requests.get("https://www.bing.com/search",
                         params={"q": url}, headers=HEADERS, timeout=TIMEOUT)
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


def ddg_search(url):
    """Search the DuckDuckGo HTML page for the exact page URL.
    Returns FOUND / NOT_FOUND / ERROR."""
    try:
        r = requests.get("https://html.duckduckgo.com/html/",
                         params={"q": url}, headers=HEADERS, timeout=TIMEOUT)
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


def search_evidence(url):
    """(bing, ddg) - each FOUND / NOT_FOUND / ERROR. Never raises."""
    return bing_search(url), ddg_search(url)


# --------------------------------------------------------------------------
# Sheet work
# --------------------------------------------------------------------------
def ensure_columns(ws, rows, hdr_i, labels, dry_run):
    header = rows[hdr_i]
    width = len(header)
    while width and not clean_header(header[width - 1]):
        width -= 1
    cols, new = {}, []
    for key, label in labels:
        i = find_col(header, label)
        if i is None:
            i = width
            width += 1
            new.append((i, label))
        cols[key] = i
    if new and not dry_run:
        if getattr(ws, "col_count", 0) < width:
            ws.add_cols(width - ws.col_count)
        write_cells(ws, [(hdr_i + 1, i, label) for i, label in new], "RAW")
        try:
            from check_links import col_letter

            for i, _ in new:
                ws.format("%s%d" % (col_letter(i), hdr_i + 1), {
                    "backgroundColor": {"red": 0.08, "green": 0.13, "blue": 0.24},
                    "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}},
                    "horizontalAlignment": "CENTER",
                })
        except Exception as e:  # cosmetic only
            print("Note: could not style the new header cells (%s)." % e)
    return cols, width


def run_tab(ws, cfg, today, force=False, dry_run=False, recheck_days=7, pause=0.2, checker=search_evidence):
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
    }
    cols, width = ensure_columns(ws, rows, hdr_i, [("last", "Last index check"), ("note", "Auto index note")], dry_run)
    cols.update(base)

    ue, raw = [], []  # (row_number, col_index, value)
    stats = Counter()
    report = {"tab": cfg["tab"], "checked": 0, "indexed": 0, "non_indexed": 0,
              "waiting": 0, "conflict": 0, "error_retry": 0,
              "indexed_rows": [], "non_indexed_rows": [], "waiting_rows": []}
    stamp = today.isoformat()

    for r_i in range(hdr_i + 1, len(rows)):
        row = rows[r_i] + [""] * max(0, width - len(rows[r_i]))
        url = row[cols["url"]].strip()
        if not url.lower().startswith(("http://", "https://")):
            continue
        row_no = r_i + 1
        status_now = norm_status(row[cols["status"]])
        index_now = row[cols["index"]].strip()
        note_now = row[cols["note"]].strip()
        eligible = status_now.lower() == cfg["ok"].lower()
        if not eligible or index_now.lower() == "indexed":
            continue  # Indexed rows are never checked again; others are phase 1's job

        last = parse_date(row[cols["last"]])
        daily = any(m in note_now.lower() for m in RECHECK_MARKERS)
        if not force and not daily and last and (today - last).days < recheck_days:
            stats["not_due"] += 1
            continue

        bing, ddg = checker(url)
        time.sleep(pause)
        report["checked"] += 1
        found = [s for s in (bing, ddg) if s == FOUND]
        missing = [s for s in (bing, ddg) if s == NOT_FOUND]

        if found and missing:
            stats["conflict"] += 1
            report["conflict"] += 1
            report["waiting"] += 1
            report["waiting_rows"].append({"url": url, "reason": "Search sources disagreed."})
            raw.append((row_no, cols["note"], "%s Index check: conflicting search results — will re-check." % stamp))
            raw.append((row_no, cols["last"], stamp))
            action = "CONFLICT bing=%s ddg=%s, no status change" % (bing, ddg)
        elif found:
            n = len(found)
            stats["indexed"] += 1
            report["indexed"] += 1
            report["indexed_rows"].append({"url": url})
            ue.append((row_no, cols["index"], "Indexed"))
            raw.append((row_no, cols["note"], "%s Indexed — confirmed in web search (%s)."
                        % (stamp, "2 sources" if n == 2 else "1 source; other source unavailable")))
            raw.append((row_no, cols["last"], stamp))
            action = "INDEXED bing=%s ddg=%s" % (bing, ddg)
        elif missing:
            m = _MISS.search(note_now)
            miss = (int(m.group(1)) if m else 0) + 1
            if miss < 2:
                stats["waiting"] += 1
                report["waiting"] += 1
                report["waiting_rows"].append({"url": url, "reason": "Not found in web search yet."})
                raw.append((row_no, cols["note"], "%s Not found in web search yet (miss %d) — will re-check." % (stamp, miss)))
                raw.append((row_no, cols["last"], stamp))
                action = "NOT FOUND (miss %d), no status change" % miss
            else:
                stats["non_indexed"] += 1
                report["non_indexed"] += 1
                if index_now.lower() != "non-indexed":
                    ue.append((row_no, cols["index"], "Non-indexed"))
                    report["non_indexed_rows"].append({"url": url})
                raw.append((row_no, cols["note"], "%s Non-indexed — not found in web search after repeated checks." % stamp))
                raw.append((row_no, cols["last"], stamp))
                action = "NON-INDEXED (miss %d)" % miss
        else:  # both sources ERROR - nothing is decided, retry on a later run
            stats["error_retry"] += 1
            report["error_retry"] += 1
            raw.append((row_no, cols["note"], "%s Index check could not run — will retry." % stamp))
            action = "ERROR bing=%s ddg=%s, untouched" % (bing, ddg)
        print("row %d | %s | %s" % (row_no, url[:70], action))

    if dry_run:
        print("DRY RUN: nothing was written. Would change %d Index status cells." % len(ue))
    else:
        write_cells(ws, ue, "USER_ENTERED")  # the Index status dropdown values
        write_cells(ws, raw, "RAW")
    print("[%s] summary: %s" % (cfg["tab"], dict(stats)))
    return {"stats": dict(stats), "ue": ue, "raw": raw, "cols": cols, "report": report}


def run_all(spreadsheet, info, today, force=False, dry_run=False):
    # `info` (the service account JSON) is accepted only so check_links.py can
    # keep calling this the same way; phase 2 does not use Search Console.
    results = {}
    report_tabs = {}
    for cfg in TABS:
        try:
            ws = spreadsheet.worksheet(cfg["tab"])
        except Exception:
            print("[%s] tab not found, skipped." % cfg["tab"])
            continue
        print("\n[%s]" % cfg["tab"])
        res = run_tab(ws, cfg, today, force=force, dry_run=dry_run)
        results[cfg["tab"]] = res
        if res is not None:
            report_tabs[cfg["tab"]] = res["report"]
    save_report_phase("phase2", {"tabs": report_tabs})

    # The PDF report is a side product: it must never fail the run.
    try:
        import send_report

        send_report.main(dry_run=dry_run)
    except Exception as e:
        print("Report step failed (the check itself is complete): %s: %s" % (type(e).__name__, e))
    return results
