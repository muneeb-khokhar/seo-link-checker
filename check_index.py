#!/usr/bin/env python3
"""
SEO Link Checker, phase 2: indexing.

Runs right after the live/404 check (check_links.py calls it), so one daily run does both.

Which rows are looked at
- Backlinks tab:  Link status = Live, Index status not Indexed
- Blogs, Product Pages, Solution Pages, Case Studies: Status = Published, Index status not Indexed
- Indexed rows are never checked again. 404 / not-live rows are skipped (phase 1 already set them).

How a row is handled (every site, own sites included)
- Google gives no free, accurate way to ask whether an arbitrary page is indexed,
  and Search Console API access is not available for these properties, so the
  Index status decision is always made by a person. This script never writes
  the Index status itself.
- Every 7 days it stamps "Last index check" with today's date and makes sure the
  "Auto index note" cell holds a clickable "Check on Google (site:)" link.
  Click it: if the page shows up in the results, set Index status = Indexed.
  (For pages on our own sites, the Search Console interface shows the true
  index status and is more accurate than the site: search.)
- Once a row is Indexed (or no longer Live/Published), a leftover
  "Check on Google" link is cleared on the next run.

Two columns are added automatically to each tab: "Last index check" and "Auto index note".
"""
import time
from collections import Counter
from urllib.parse import quote

from check_links import clean_header, find_col, norm_status, parse_date, write_cells

LINK_LABEL = "Check on Google"

TABS = [
    {"tab": "Backlinks", "url": "Backlink URL", "status": "Link status", "ok": "Live"},
    {"tab": "Blogs", "url": "Blog URL", "status": "Status", "ok": "Published"},
    {"tab": "Product Pages", "url": "Page URL", "status": "Status", "ok": "Published"},
    {"tab": "Solution Pages", "url": "Page URL", "status": "Status", "ok": "Published"},
    {"tab": "Case Studies", "url": "Page URL", "status": "Status", "ok": "Published"},
]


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


def run_tab(ws, cfg, today, force=False, dry_run=False, recheck_days=7, pause=0.2):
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

        last = parse_date(row[cols["last"]])
        if not force and last and (today - last).days < recheck_days:
            stats["not_due"] += 1
            continue

        # Due. The index decision stays manual for every site: this script only
        # keeps the check link in place and stamps the date, every 7 days.
        if note_now.startswith(LINK_LABEL):
            stats["manual_recheck"] += 1
            action = "link already there, date refreshed"
        elif note_now == "":
            ue.append((row_no, cols["note"], site_link_formula(url)))
            stats["manual_link"] += 1
            action = "manual check link added"
        else:
            stats["note_kept"] += 1
            action = "note cell has other text, left as is"
        raw.append((row_no, cols["last"], today.isoformat()))
        time.sleep(pause)
        print("row %d | MANUAL | %s | %s" % (row_no, url[:70], action))

    if dry_run:
        print("DRY RUN: nothing was written.")
    else:
        write_cells(ws, ue, "USER_ENTERED")  # the HYPERLINK formulas
        write_cells(ws, raw, "RAW")
    print("[%s] summary: %s" % (cfg["tab"], dict(stats)))
    return {"stats": dict(stats), "ue": ue, "raw": raw, "cols": cols}


def run_all(spreadsheet, info, today, force=False, dry_run=False):
    # `info` (the service account JSON) is accepted only so check_links.py can
    # keep calling this the same way; phase 2 no longer uses Search Console.
    results = {}
    for cfg in TABS:
        try:
            ws = spreadsheet.worksheet(cfg["tab"])
        except Exception:
            print("[%s] tab not found, skipped." % cfg["tab"])
            continue
        print("\n[%s]" % cfg["tab"])
        results[cfg["tab"]] = run_tab(ws, cfg, today, force=force, dry_run=dry_run)
    return results
