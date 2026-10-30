#!/usr/bin/env python3
"""
SEO Link Checker, phase 2: indexing.

Runs right after the live/404 check (check_links.py calls it), so one daily run does both.

Which rows are looked at
- Backlinks tab:  Link status = Live, Index status not Indexed
- Blogs, Product Pages, Solution Pages, Case Studies: Status = Published, Index status not Indexed
- Indexed rows are never checked again. 404 / not-live rows are skipped (phase 1 already set them).

How a row is checked
- The page is on a site the service account can see in Google Search Console
    -> Search Console URL Inspection API (free). Every 7 days until it says Indexed.
       Indexed  -> Index status = Indexed
       Not yet  -> Index status = Non-indexed, the reason is written in "Auto index note"
- The page is on someone else's site (Medium, guest posts ...)
    -> Google gives no free, accurate way to ask. The "Auto index note" cell gets a
       clickable "Check on Google (site:)" link. You click it, and if the page shows up
       you set Index status = Indexed. The link disappears on the next run.

Two columns are added automatically to each tab: "Last index check" and "Auto index note".
"""
import time
from collections import Counter
from urllib.parse import quote

from check_links import clean_header, find_col, host_of, norm_status, parse_date, write_cells

LINK_LABEL = "Check on Google"
SITES_URL = "https://www.googleapis.com/webmasters/v3/sites"
INSPECT_URL = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
SC_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"

TABS = [
    {"tab": "Backlinks", "url": "Backlink URL", "status": "Link status", "ok": "Live"},
    {"tab": "Blogs", "url": "Blog URL", "status": "Status", "ok": "Published"},
    {"tab": "Product Pages", "url": "Page URL", "status": "Status", "ok": "Published"},
    {"tab": "Solution Pages", "url": "Page URL", "status": "Status", "ok": "Published"},
    {"tab": "Case Studies", "url": "Page URL", "status": "Status", "ok": "Published"},
]


# --------------------------------------------------------------------------
# Search Console
# --------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, status, text=""):
        super().__init__("HTTP %s %s" % (status, text))
        self.status = status


class SearchConsole:
    def __init__(self, session):
        self.s = session

    def list_sites(self):
        r = self.s.get(SITES_URL, timeout=30)
        if r.status_code != 200:
            raise ApiError(r.status_code, r.text[:200])
        return [e["siteUrl"] for e in r.json().get("siteEntry", [])]

    def inspect(self, url, site_url):
        """Returns (http_status, json_dict)."""
        r = self.s.post(
            INSPECT_URL,
            json={"inspectionUrl": url, "siteUrl": site_url, "languageCode": "en-US"},
            timeout=60,
        )
        try:
            data = r.json()
        except ValueError:
            data = {}
        return r.status_code, data


def build_search_console(info):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_info(info, scopes=[SC_SCOPE])
    return SearchConsole(AuthorizedSession(creds))


def match_property(url, sites):
    """Pick the Search Console property that covers this URL, or None."""
    u = url.strip().lower()
    prefix = [s for s in sites if not s.startswith("sc-domain:") and u.startswith(s.lower())]
    if prefix:
        return max(prefix, key=len)
    host = host_of(url)
    for s in sites:
        if s.startswith("sc-domain:"):
            dom = s[len("sc-domain:"):].lower()
            if host == dom or host.endswith("." + dom):
                return s
    return None


def interpret(data):
    """-> ('indexed' | 'not_indexed' | 'retry', reason text)"""
    r = (data.get("inspectionResult") or {}).get("indexStatusResult") or {}
    verdict = r.get("verdict")
    if not verdict:
        return "retry", "Search Console returned no index details."
    reason = (r.get("coverageState") or r.get("indexingState") or verdict).strip()
    return ("indexed" if verdict == "PASS" else "not_indexed"), reason


def error_text(data):
    msg = ((data or {}).get("error") or {}).get("message", "")
    return msg[:120]


def site_link_formula(url, extra=""):
    q = quote("site:" + url.strip(), safe="")
    label = "%s (site:)" % LINK_LABEL + (" | %s" % extra if extra else "")
    return '=HYPERLINK("https://www.google.com/search?q=%s","%s")' % (q, label)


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


def run_tab(ws, cfg, sc, sites, today, force=False, dry_run=False, recheck_days=7, pause=0.2):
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
        is_indexed = index_now.lower() == "indexed"

        # a leftover "Check on Google" link is no longer needed
        if note_now.startswith(LINK_LABEL) and (is_indexed or not eligible):
            raw.append((row_no, cols["note"], ""))
            stats["link_cleared"] += 1
            continue
        if not eligible or is_indexed:
            continue

        prop = match_property(url, sites)
        if prop is None:  # someone else's site: give a manual link
            if not note_now.startswith(LINK_LABEL):
                ue.append((row_no, cols["note"], site_link_formula(url)))
            stats["manual_link"] += 1
            continue

        last = parse_date(row[cols["last"]])
        if not force and last and (today - last).days < recheck_days:
            stats["not_due"] += 1
            continue

        try:
            code, data = sc.inspect(url, prop)
        except Exception as e:  # network problem
            code, data = None, {"error": {"message": type(e).__name__}}
        time.sleep(pause)

        kind, note, set_date = "retry", "", False
        if code == 200:
            result, reason = interpret(data)
            if result == "indexed":
                kind, note, set_date = "indexed", "Indexed (%s)" % reason, True
                ue.append((row_no, cols["index"], "Indexed"))
            elif result == "not_indexed":
                kind, note, set_date = "not_indexed", "Not indexed yet: %s" % reason, True
                if index_now != "Non-indexed":
                    ue.append((row_no, cols["index"], "Non-indexed"))
            else:
                kind, note = "retry", reason
        elif code in (401, 403):
            kind = "no_access"
            ue.append((row_no, cols["note"], site_link_formula(url, "no Search Console access yet")))
            print("row %d | NO_ACCESS | %s | %s" % (row_no, url[:70], error_text(data)))
            stats[kind] += 1
            continue
        elif code is None or code == 429 or code >= 500:
            kind, note = "retry", "Search Console is busy or unreachable. Will try again tomorrow."
        else:
            kind, note = "error", "Search Console answered HTTP %s %s" % (code, error_text(data))

        stats[kind] += 1
        raw.append((row_no, cols["note"], "%s %s" % (today.isoformat(), note)))
        if set_date:
            raw.append((row_no, cols["last"], today.isoformat()))
        print("row %d | %s | %s | %s" % (row_no, kind.upper(), url[:70], note))

    if dry_run:
        print("DRY RUN: nothing was written.")
    else:
        write_cells(ws, ue, "USER_ENTERED")  # dropdown values and the HYPERLINK formulas
        write_cells(ws, raw, "RAW")
    print("[%s] summary: %s" % (cfg["tab"], dict(stats)))
    return {"stats": dict(stats), "ue": ue, "raw": raw, "cols": cols}


def run_all(spreadsheet, info, today, force=False, dry_run=False, sc=None):
    if sc is None:
        sc = build_search_console(info)
    sites = []
    try:
        sites = sc.list_sites()
        print("Search Console properties the service account can see: %s" % (sites or "none yet"))
    except Exception as e:
        print("Could not read Search Console properties (%s)." % e)
        print("Own-site pages will get a manual 'Check on Google' link until this is fixed.")
    results = {}
    for cfg in TABS:
        try:
            ws = spreadsheet.worksheet(cfg["tab"])
        except Exception:
            print("[%s] tab not found, skipped." % cfg["tab"])
            continue
        print("\n[%s]" % cfg["tab"])
        results[cfg["tab"]] = run_tab(ws, cfg, sc, sites, today, force=force, dry_run=dry_run)
    return results
