#!/usr/bin/env python3
"""
SEO Link Checker: the run report.

Reads report_data.json (written by check_links.py and check_index.py during
the run) AND the current state of the Backlinks tab, and builds report.pdf:
what this run did, the current status of EVERY backlink, and the latest
checker notes. Both checkers - this script and the browser extension - write
their notes into the same sheet columns, so the notes section shows the work
of both. One emailed PDF covers both checkers: besides the run summary, a
"Script checks (automatic, on GitHub)" section lists the rows this script
checked since the last report (their latest notes carry no browser marker),
a "Browser extension checks" section lists the rows the extension
checked in the user's Chrome since the last report (its notes carry the
"(checked in your browser)" marker), and each section says plainly when its
checker checked none. A "Needs attention" section (in the PDF and in the
email body) lists the rows that have quietly gone stale - link or index
checks over 10 days old, Indexed rows past their 30-day verify, and the
count of rows whose latest note asks for a manual check - so a stuck row
is visible instead of silent.
If the sheet cannot be read, the report falls back to the run data only.
The finished PDF is emailed.

Daily flow: the 12:30 PKT check run sets LINK_CHECK_NO_EMAIL=1, so it
writes the sheet but sends NO email. This file is then run on its own in
the evening (`python send_report.py`): by then the sheet holds the day's
script results AND the extension's results, and the single email goes out
with both. Run without that variable (a manual or local check run), the
report step still builds and emails at the end of the run, as before.
Standalone, this file reads only the sheet and - when present - the run's
report_data.json; it never imports the check modules. With no run behind
it (the evening report), the PDF and the email body print no run counters
at all - never a block of zeros.

Email is sent only when all three environment variables are set:
  REPORT_EMAIL_TO     where the report goes
  SMTP_USER           the Gmail address that sends it
  SMTP_APP_PASSWORD   that account's Gmail App Password
Without them the PDF is still built and kept, and the send is skipped.
With DRY_RUN set, the PDF is built but never sent.

The PDF and the email body never print the recipient's address.

Run standalone:  python send_report.py [--dry-run]
"""
import json
import os
import re
import smtplib
import sys
from datetime import date, timedelta
from email.message import EmailMessage

DATA_FILE = os.environ.get("REPORT_DATA", "report_data.json")
PDF_FILE = os.environ.get("REPORT_PDF", "report.pdf")
METRICS_STATS_FILE = os.environ.get("METRICS_STATS", "metrics_stats.json")


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------
def load_data():
    try:
        with open(DATA_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def has_run_data(data):
    """True when report_data.json carries an actual check run.

    check_links.py saves its outcome under "phase1" and check_index.py
    under "phase2" ({"tabs": ...}); the standalone evening run has
    neither (the file is missing, or holds no run), so every run counter
    would be zero. Callers use this to leave the "Summary - this run"
    block and the email's counter lines out entirely in that case.
    """
    if not isinstance(data, dict):
        return False
    phase1 = data.get("phase1") or {}
    phase2 = data.get("phase2") or {}
    return bool(phase1 or (phase2.get("tabs") or {}))


def collect(data):
    """Flatten the two phases into one simple view for the report."""
    p1 = data.get("phase1") or {}
    tabs = []
    if p1:
        tabs.append({
            "name": p1.get("tab", "Backlinks"),
            "rows": (
                [("Now live", r.get("url", ""), r.get("note", "")) for r in p1.get("new_live", [])]
                + [("Now gone (404)", r.get("url", ""), r.get("note", "")) for r in p1.get("new_gone", [])]
                + [("Needs manual check", r.get("url", ""), r.get("reason", "")) for r in p1.get("manual_rows", [])]
            ),
        })
    phase2 = (data.get("phase2") or {}).get("tabs") or {}
    for name, tab in phase2.items():
        tabs.append({
            "name": name,
            "rows": (
                [("Newly indexed", r.get("url", ""), "") for r in tab.get("indexed_rows", [])]
                + [("Newly marked not indexed", r.get("url", ""), "") for r in tab.get("non_indexed_rows", [])]
                + [("Still waiting", r.get("url", ""), r.get("reason", "")) for r in tab.get("waiting_rows", [])]
            ),
        })
    totals = {
        "checked": int(p1.get("checked", 0)) + sum(int(t.get("checked", 0)) for t in phase2.values()),
        "live": int(p1.get("live", 0)),
        "gone": int(p1.get("gone", 0)),
        "manual": len(p1.get("manual_rows", [])),
        "new_indexed": sum(len(t.get("indexed_rows", [])) for t in phase2.values()),
        "new_non_indexed": sum(len(t.get("non_indexed_rows", [])) for t in phase2.values()),
        "waiting": sum(int(t.get("waiting", 0)) for t in phase2.values()),
        "metrics": p1.get("metrics") or {},
        "metrics_pending_hosts": int(p1.get("metrics_pending_hosts", 0) or 0),
    }
    manual_rows = list(p1.get("manual_rows", []))
    return totals, tabs, manual_rows


def summary_lines(totals, run_date):
    lines = [
        "Backlink Check Report — %s" % run_date,
        "",
        "Pages checked: %d" % totals["checked"],
        "Live links: %d" % totals["live"],
        "Gone (404): %d" % totals["gone"],
        "Needs manual check: %d" % totals["manual"],
        "Newly indexed: %d" % totals["new_indexed"],
        "Newly marked not indexed: %d" % totals["new_non_indexed"],
        "Still waiting to be indexed: %d" % totals["waiting"],
    ]
    metrics = totals.get("metrics") or {}
    if int(metrics.get("hosts_attempted", 0) or 0) > 0:
        lines.append(
            "Domain metrics: DA updated for %d links, SS updated for %d links "
            "(%d hosts failed, values kept)." % (
                int(metrics.get("da_filled", 0) or 0),
                int(metrics.get("ss_filled", 0) or 0),
                len(metrics.get("failed_hosts") or [])))
    return lines


def load_metrics_stats(run_date):
    """The check run's DA/SS outcome, left behind in a small file and
    carried to this report by the workflow (the evening report runs as
    its own job and has no run data of its own). Returns the stats
    dict when the file is there and fresh (dated the report's day or
    the day before), else None."""
    try:
        with open(METRICS_STATS_FILE) as f:
            stats = json.load(f)
        day = date.fromisoformat(str(stats.get("date", "")))
        today = date.fromisoformat(run_date)
        if not (0 <= (today - day).days <= 1):
            return None
        return stats
    except Exception:
        return None


def metrics_stats_line(run_date):
    """The one DA/SS line the evening report always carries
    (owner-approved 2026-11-30): the check run's numbers when they
    reached this report, and a plain statement when they did not -
    so a day on which both sources stayed silent can no longer pass
    unnoticed."""
    stats = load_metrics_stats(run_date)
    if stats is None:
        return ("Domain metrics: no data from today's check run, so today's "
                "DA/SS fills cannot be confirmed from this report.")
    return ("Domain metrics (today's check run): DA updated for %d links, "
            "SS updated for %d links (%d hosts tried, %d hosts failed, "
            "values kept)." % (
                int(stats.get("da_filled", 0) or 0),
                int(stats.get("ss_filled", 0) or 0),
                int(stats.get("hosts_attempted", 0) or 0),
                int(stats.get("failed_hosts", 0) or 0)))


# --------------------------------------------------------------------------
# Sheet state (the complete picture, read fresh at report time)
# --------------------------------------------------------------------------
def _clean_header(h):
    h = (h or "").replace("\u25bc", "").strip().lower()
    return " ".join(h.split())


def sheet_rows_from_values(values):
    """Parse a Backlinks tab grid into (rows, totals). Pure function.

    Each row: num (the sheet's # value), date, target, project, type, url,
    da, ss, link_status, index_status, last_checked, check_note,
    last_index_check, index_note. The legacy placeholder text "Check on Google (site:)" in
    the index note is an old hyperlink label, not a checker comment, so
    it is treated as no note.
    """
    hdr_i = None
    cols = {}
    for i, row in enumerate(values[:15]):
        cleaned = [_clean_header(c) for c in row]
        if "backlink url" in cleaned:
            hdr_i = i
            cols = {name: cleaned.index(name) for name in
                    ("date", "project", "backlink url", "type", "link status",
                     "index status", "last checked", "auto check note",
                     "last index check", "auto index note") if name in cleaned}
            # Optional columns, resolved the same tolerant way as
            # check_links.find_metric_cols: "#" may carry the row number,
            # the spam header reads "SS (spam %)" in the sheet.
            if "#" in cleaned:
                cols["#"] = cleaned.index("#")
            if "da" in cleaned:
                cols["da"] = cleaned.index("da")
            # The Target page header carries a suffix in the sheet
            # ("Target page (your page it points to)"); the attention
            # section needs the value to recognise comment-text rows.
            for j, name in enumerate(cleaned):
                if name == "target page" or name.startswith("target page"):
                    cols["target"] = j
                    break
            for j, name in enumerate(cleaned):
                if name == "ss" or name.startswith("ss") or "spam" in name:
                    cols["ss"] = j
                    break
            break
    if hdr_i is None or "backlink url" not in cols:
        return None

    def cell(row, name):
        i = cols.get(name)
        return (row[i].strip() if i is not None and i < len(row) and row[i] else "")

    # The row number the owner reads is the sheet's own "#" column.
    # Those cells are formulas over the Date column, so a row whose
    # Date is still blank reads back empty - and the fallback must
    # stay in the SAME numbering (an earlier version fell back to the
    # raw sheet row, so one list mixed both systems and a "Row 213"
    # could sit next to a "Row 210" for neighbouring rows). The
    # sheet-row-to-# offset is calibrated from the rows whose # did
    # come back; only if no row carries one does the sheet row stand.
    num_offset = None
    if "#" in cols:
        from collections import Counter
        _offs = Counter()
        for _pos, _row in enumerate(values[hdr_i + 1:]):
            _v = cell(_row, "#")
            if _v.isdigit():
                _offs[(hdr_i + 2 + _pos) - int(_v)] += 1
        if _offs:
            num_offset = _offs.most_common(1)[0][0]

    rows, totals = [], {"total": 0, "live": 0, "gone": 0, "pitched": 0,
                        "rejected": 0, "indexed": 0, "non_indexed": 0, "pending": 0}
    for pos, row in enumerate(values[hdr_i + 1:]):
        url = cell(row, "backlink url")
        if not url:
            continue
        idx_note = cell(row, "auto index note")
        if idx_note.lower().startswith("check on google"):
            idx_note = ""
        num = cell(row, "#")
        if not num.isdigit():
            _sheet_row = hdr_i + 2 + pos  # the 1-based sheet row number
            num = str(_sheet_row - num_offset) if num_offset is not None else str(_sheet_row)
        rows.append({
            "num": num, "date": cell(row, "date"), "target": cell(row, "target"),
            "project": cell(row, "project"), "type": cell(row, "type"), "url": url,
            "da": cell(row, "da"), "ss": cell(row, "ss"),
            "link_status": cell(row, "link status"), "index_status": cell(row, "index status"),
            "last_checked": cell(row, "last checked"), "check_note": cell(row, "auto check note"),
            "last_index_check": cell(row, "last index check"), "index_note": idx_note,
        })
        totals["total"] += 1
        ls = cell(row, "link status").lower()
        if ls == "live":
            totals["live"] += 1
        elif ls == "404":
            totals["gone"] += 1
        elif ls == "pitched":
            totals["pitched"] += 1
        elif ls == "rejected":
            totals["rejected"] += 1
        ix = cell(row, "index status").lower()
        if ix == "indexed":
            totals["indexed"] += 1
        elif ix == "non-indexed":
            totals["non_indexed"] += 1
        elif ix == "pending":
            totals["pending"] += 1
    return rows, totals


def load_sheet_rows():
    """Read the Backlinks tab with the same service account the checkers use.

    Returns (rows, totals) or None when the sheet cannot be read (the report
    then falls back to run data only). Never raises.
    """
    try:
        sheet_id = os.environ.get("SHEET_ID", "").strip()
        raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        if not (sheet_id and raw):
            return None
        import gspread
        from google.oauth2.service_account import Credentials

        creds = Credentials.from_service_account_info(
            json.loads(raw), scopes=["https://www.googleapis.com/auth/spreadsheets"])
        ws = gspread.authorize(creds).open_by_key(sheet_id).worksheet("Backlinks")
        return sheet_rows_from_values(ws.get_all_values())
    except Exception as e:
        print("Report: could not read the sheet (%s: %s); using run data only."
              % (type(e).__name__, e))
        return None


def sheet_totals_lines(totals):
    return [
        "Total backlinks: %d" % totals["total"],
        "Live: %d" % totals["live"],
        "Gone (404): %d" % totals["gone"],
        "Pitched: %d" % totals["pitched"],
        "Rejected: %d" % totals["rejected"],
        "Indexed: %d" % totals["indexed"],
        "Not indexed: %d" % totals["non_indexed"],
        "Index pending: %d" % totals["pending"],
    ]


# --------------------------------------------------------------------------
# Per-checker sections (each checker's work, from the same sheet)
# --------------------------------------------------------------------------
BROWSER_MARK = "(checked in your browser)"
_NOTE_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _note_date(note):
    """The leading YYYY-MM-DD of a checker note, as a date, or None."""
    m = _NOTE_DATE_RE.match(note or "")
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _fresh_notes(row, fresh, want_browser):
    """The row's notes that belong to one checker and are fresh.

    Attribution is per note, not per row: a note is the extension's when it
    carries the "(checked in your browser)" marker, and the script's when
    it does not. A note qualifies when its leading date is in `fresh` (the
    day before, the day of, or the day after the run date). Returns
    [("Live check", note), ...].
    """
    notes = []
    for label, key in (("Live check", "check_note"), ("Index check", "index_note")):
        note = row.get(key) or ""
        if (BROWSER_MARK in note) == want_browser and _note_date(note) in fresh:
            notes.append((label, note))
    return notes


def _section_entries(rows, fresh, want_browser):
    entries = []
    for r in rows:
        notes = _fresh_notes(r, fresh, want_browser)
        if notes:
            entries.append({
                "num": r.get("num", ""), "url": r.get("url", ""),
                "link_status": r.get("link_status", ""),
                "index_status": r.get("index_status", ""),
                "notes": notes,
            })
    return entries


def _status_parts(entries):
    """The "1 confirmed live, 1 not confirmed yet" tail of a count line,
    read from the entries' own link statuses - nothing is guessed."""
    n = len(entries)
    live = sum(1 for e in entries if e["link_status"].lower() == "live")
    gone = sum(1 for e in entries if e["link_status"] == "404")
    parts = []
    if live:
        parts.append("%d confirmed live" % live)
    if gone:
        parts.append("%d marked gone (404)" % gone)
    if n - live - gone:
        parts.append("%d not confirmed yet" % (n - live - gone))
    return ", ".join(parts)


def script_report(rows, run_date):
    """Build the "Script checks" section from parsed sheet rows.

    Pure function - the mirror of extension_report. A row belongs to the
    section when its latest check note or index note does NOT carry the
    extension's browser marker AND that note's leading date falls in the
    three-day window around the run date (the report runs daily, so that
    window is "since the last report"; the day ahead is there because the
    extension stamps its notes with the user's local date, which can run
    one day ahead of the runner's UTC date). A row can appear in both
    sections when its two notes come from different checkers.
    """
    if isinstance(run_date, str):
        run_date = date.fromisoformat(run_date)
    fresh = {run_date - timedelta(days=1), run_date, run_date + timedelta(days=1)}
    entries = _section_entries(rows, fresh, False)
    if not entries:
        summary = "The script has not checked any rows since the last report."
    else:
        n = len(entries)
        summary = ("The script checked %d %s since the last report: %s."
                   % (n, "row" if n == 1 else "rows", _status_parts(entries)))
    return {"summary": summary, "entries": entries}


def extension_report(rows, run_date):
    """Build the "Browser extension checks" section from parsed sheet rows.

    Pure function. A row belongs to the section when its latest check note
    or index note carries the extension's "(checked in your browser)"
    marker AND that note's leading date falls in the three-day window
    around the run date (the report runs daily, so that window is "since
    the last report"; the day ahead is there because the extension stamps
    its notes with the user's local date - Asia/Karachi - which runs one
    day ahead of the runner's UTC date in the early hours).
    The summary counts are read from the rows themselves - nothing is
    guessed. DA/SS coverage counts a row only when BOTH values are filled;
    the sheet does not record which checker filled a cell, so the line
    never names one.
    """
    if isinstance(run_date, str):
        run_date = date.fromisoformat(run_date)
    fresh = {run_date - timedelta(days=1), run_date, run_date + timedelta(days=1)}
    entries = _section_entries(rows, fresh, True)
    filled = sum(1 for r in rows
                 if (r.get("da") or "").strip() and (r.get("ss") or "").strip())
    coverage = "DA/SS is filled for %d of %d rows." % (filled, len(rows))
    if not entries:
        summary = ("The extension has not checked any rows since the last "
                   "report. It runs in your Chrome while Chrome is open.")
    else:
        n = len(entries)
        summary = ("The extension checked %d %s in your browser since the "
                   "last report: %s."
                   % (n, "row" if n == 1 else "rows", _status_parts(entries)))
    return {"summary": summary, "entries": entries, "coverage": coverage}


# --------------------------------------------------------------------------
# Needs attention: rows that have quietly gone stale
# --------------------------------------------------------------------------
_MONTHS_SHORT = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
                 "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
ATTENTION_LINK_DAYS = 10    # a live/gone row unchecked longer than this is listed
ATTENTION_INDEX_DAYS = 10   # a live row un-index-checked longer than this is listed
ATTENTION_VERIFY_DAYS = 30  # an Indexed row is verify-due past this (pairs with B1)


def _cell_date(raw):
    """A sheet date cell as a date, or None. Accepts the forms the
    checkers and the sheet produce: 2026-11-01, 01-Nov-2026, and
    day-first 01/11/2026 (the sheet's own convention - an ambiguous
    slash date is read day first, a date whose second part cannot be a
    month is read month first)."""
    text = (raw or "").strip()
    if not text:
        return None
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})[-/ ]([A-Za-z]{3,})[-/ ](\d{4})", text)
    if m and m.group(2)[:3].lower() in _MONTHS_SHORT:
        try:
            return date(int(m.group(3)), _MONTHS_SHORT[m.group(2)[:3].lower()], int(m.group(1)))
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", text)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            if a > 12:
                return date(y, b, a)   # day first
            if b > 12:
                return date(y, a, b)   # month first
            return date(y, b, a)       # ambiguous: day first, as the sheet writes it
        except ValueError:
            return None
    return None


def _stale(raw, today, days):
    """(is_stale, when_text) for a 'last checked' style cell. A blank
    cell is stale ("never"); an unparseable one is stale too and shown
    as written - no checker can prove the row was reached in time."""
    when = _cell_date(raw)
    if when is None:
        text = (raw or "").strip()
        return True, (text if text else "never")
    return (today - when).days > days, when.isoformat()


def _index_exempt(row):
    """Whether search index rounds do not apply to this row - the same
    exclusions the index checker itself uses: Social Bookmarking and
    Forum rows (their index status follows other evidence), comment
    rows (the Target cell holds the comment text, or the live check
    already recorded the comment link), and files the site itself
    forbids indexing (the gate's own record in the index note)."""
    rtype = (row.get("type") or "").strip().lower()
    if rtype in ("social bookmarking", "forum"):
        return True
    target = (row.get("target") or "").strip()
    if target and not target.lower().startswith(("http://", "https://")):
        return True
    if "comment link found" in (row.get("check_note") or "").lower():
        return True
    if "does not allow indexing" in (row.get("index_note") or "").lower():
        return True
    return False


def attention_lines(rows, run_date):
    """The "Needs attention" lines, computed from the parsed sheet rows.

    Pure function. Four things are surfaced, each with a plain line when
    there is nothing to surface - silence is how a stuck row used to
    hide: (1) Live or gone rows whose link check is over 10 days old
    (or missing); (2) Live rows still waiting on indexing whose index
    check is over 10 days old (or missing), skipping the rows the index
    checker itself skips; (3) Indexed rows past their 30-day verify
    (the B1 list); (4) how many rows' latest live-check note currently
    asks for a manual check.
    """
    if isinstance(run_date, str):
        run_date = date.fromisoformat(run_date)
    stale_link, stale_index, verify_due = [], [], []
    manual = 0
    for r in rows:
        ls = (r.get("link_status") or "").strip().lower()
        ix = (r.get("index_status") or "").strip().lower()
        if ls in ("live", "404"):
            stale, when = _stale(r.get("last_checked"), run_date, ATTENTION_LINK_DAYS)
            if stale:
                stale_link.append((r, when))
        if ls == "live" and ix != "indexed" and not _index_exempt(r):
            added = _cell_date(r.get("date"))
            if added is not None and (run_date - added).days < 7:
                # The row's first index round starts 7 days after its
                # Date (the checker's own gate); a younger row with no
                # index check yet is not overdue, it is not yet due.
                # (Before this gate the section flagged every brand-new
                # row - 17 of them on 2026-12-09, none actually due.)
                pass
            else:
                stale, when = _stale(r.get("last_index_check"), run_date, ATTENTION_INDEX_DAYS)
                if stale:
                    stale_index.append((r, when))
        if ix == "indexed":
            stale, when = _stale(r.get("last_index_check"), run_date, ATTENTION_VERIFY_DAYS)
            if stale:
                verify_due.append((r, when))
        note = r.get("check_note") or ""
        if "Manual check" in note or "Check by hand" in note:
            manual += 1

    def _rows_word(n):
        return "row" if n == 1 else "rows"

    lines = []
    if stale_link:
        lines.append("Link checks overdue: %d %s not checked in over %d days."
                     % (len(stale_link), _rows_word(len(stale_link)), ATTENTION_LINK_DAYS))
        for r, when in stale_link:
            lines.append("Row %s — %s (last checked: %s)" % (r.get("num", ""), r.get("url", ""), when))
    else:
        lines.append("Link checks are up to date: every live or gone row was checked within the last %d days."
                     % ATTENTION_LINK_DAYS)
    if stale_index:
        lines.append("Index checks overdue: %d live %s not index-checked in over %d days."
                     % (len(stale_index), _rows_word(len(stale_index)), ATTENTION_INDEX_DAYS))
        for r, when in stale_index:
            lines.append("Row %s — %s (last index check: %s)" % (r.get("num", ""), r.get("url", ""), when))
    else:
        lines.append("Index checks are up to date: every live row waiting on indexing was checked within the last %d days."
                     % ATTENTION_INDEX_DAYS)
    if verify_due:
        lines.append("Indexed rows due their %d-day verify: %d."
                     % (ATTENTION_VERIFY_DAYS, len(verify_due)))
        for r, when in verify_due:
            lines.append("Row %s — %s (last index check: %s)" % (r.get("num", ""), r.get("url", ""), when))
    else:
        lines.append("No indexed row is due its %d-day verify." % ATTENTION_VERIFY_DAYS)
    lines.append("Rows whose latest live-check note asks for a manual check: %d." % manual)
    return lines


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------
def build_pdf(data, totals, run_date, path=PDF_FILE, sheet=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer,
                                    Table, TableStyle)

    _totals, tabs, manual_rows = collect(data)
    styles = getSampleStyleSheet()
    small = styles["BodyText"]
    small.fontSize = 8
    small.leading = 10

    story = [Paragraph("Backlink Check Report", styles["Title"]),
             Paragraph("Date: %s" % run_date, styles["Normal"]), Spacer(1, 6 * mm)]
    if has_run_data(data):
        # A check run stands behind this report: show what it did. The
        # standalone evening report has no run - its counters would all
        # be zero - so the block is left out entirely and the report
        # flows straight into the sheet-based sections below.
        story.append(Paragraph("Summary - this run", styles["Heading2"]))
        for line in summary_lines(totals, run_date)[2:]:
            story.append(Paragraph(line, styles["Normal"]))
        story.append(Spacer(1, 6 * mm))

    if sheet:
        srows, stotals = sheet
        story.append(Paragraph("All backlinks - current status", styles["Heading2"]))
        for line in sheet_totals_lines(stotals):
            story.append(Paragraph(line, styles["Normal"]))
        if not has_run_data(data):
            # No check run stands behind this report (the evening
            # report): the day's DA/SS outcome still gets its line,
            # from the stats file the check run left behind - or a
            # plain statement that there is no such data.
            story.append(Paragraph(metrics_stats_line(run_date), styles["Normal"]))
        story.append(Spacer(1, 3 * mm))
        rows = [[Paragraph("<b>Page</b>", small), Paragraph("<b>Project</b>", small),
                 Paragraph("<b>Type</b>", small), Paragraph("<b>Link</b>", small),
                 Paragraph("<b>Index</b>", small), Paragraph("<b>Checked</b>", small),
                 Paragraph("<b>Index checked</b>", small)]]
        for r in srows:
            rows.append([Paragraph(r["url"], small), Paragraph(r["project"], small),
                         Paragraph(r["type"], small), Paragraph(r["link_status"], small),
                         Paragraph(r["index_status"], small), Paragraph(r["last_checked"], small),
                         Paragraph(r["last_index_check"], small)])
        table = Table(rows, colWidths=[58 * mm, 26 * mm, 22 * mm, 15 * mm, 19 * mm, 20 * mm, 20 * mm],
                      repeatRows=1)
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8edf3")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story.append(table)
        story.append(Spacer(1, 6 * mm))

        story.append(Paragraph("Latest checker notes", styles["Heading2"]))
        story.append(Paragraph(
            "Both checkers - the server script and the browser extension - write "
            "their notes into the same sheet columns. The latest note for every "
            "backlink is shown here.", styles["Normal"]))
        story.append(Spacer(1, 2 * mm))
        noted = False
        for r in srows:
            if not (r["check_note"] or r["index_note"]):
                continue
            noted = True
            story.append(Paragraph("<b>%s</b>" % r["url"], small))
            if r["check_note"]:
                story.append(Paragraph("Live check: %s" % r["check_note"], small))
            if r["index_note"]:
                story.append(Paragraph("Index check: %s" % r["index_note"], small))
            story.append(Spacer(1, 2 * mm))
        if not noted:
            story.append(Paragraph("None", styles["Normal"]))
        story.append(Spacer(1, 6 * mm))

        def _section_block(heading, section, closing=None):
            story.append(Paragraph(heading, styles["Heading2"]))
            story.append(Paragraph(section["summary"], styles["Normal"]))
            story.append(Spacer(1, 2 * mm))
            for e in section["entries"]:
                story.append(Paragraph("<b>Row %s — %s</b>" % (e["num"], e["url"]), small))
                story.append(Paragraph("Link status: %s. Index status: %s."
                                       % (e["link_status"] or "not set",
                                          e["index_status"] or "not set"), small))
                for label, note in e["notes"]:
                    story.append(Paragraph("%s: %s" % (label, note), small))
                story.append(Spacer(1, 2 * mm))
            if closing:
                story.append(Paragraph(closing, styles["Normal"]))
            story.append(Spacer(1, 6 * mm))

        _section_block("Script checks (automatic, on GitHub)",
                       script_report(srows, run_date))
        ext = extension_report(srows, run_date)
        _section_block("Browser extension checks (in your Chrome)",
                       ext, closing=ext["coverage"])

        story.append(Paragraph("Needs attention", styles["Heading2"]))
        for line in attention_lines(srows, run_date):
            story.append(Paragraph(line, styles["Normal"]))
        story.append(Spacer(1, 6 * mm))

    for tab in tabs:
        if not tab["rows"]:
            continue
        story.append(Paragraph(tab["name"], styles["Heading2"]))
        rows = [[Paragraph("<b>Result</b>", small), Paragraph("<b>Page</b>", small),
                 Paragraph("<b>Detail</b>", small)]]
        for result, url, detail in tab["rows"]:
            rows.append([Paragraph(result, small), Paragraph(url, small), Paragraph(detail, small)])
        table = Table(rows, colWidths=[32 * mm, 78 * mm, 70 * mm], repeatRows=1)
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8edf3")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story.append(table)
        story.append(Spacer(1, 6 * mm))

    story.append(Paragraph("Needs manual check", styles["Heading2"]))
    if manual_rows:
        for r in manual_rows:
            story.append(Paragraph("%s — %s" % (r.get("url", ""), r.get("reason", "")), styles["Normal"]))
    else:
        story.append(Paragraph("None", styles["Normal"]))

    doc = SimpleDocTemplate(path, pagesize=A4,
                            leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm)
    doc.build(story)
    return path


# --------------------------------------------------------------------------
# Email
# --------------------------------------------------------------------------
def send_email(totals, run_date, pdf_path, sheet_totals=None, with_run=True, attention=None):
    to = os.environ.get("REPORT_EMAIL_TO", "").strip()
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_APP_PASSWORD", "").strip()
    if not (to and user and password):
        print("Report email not configured — skipped.")
        return False
    msg = EmailMessage()
    msg["Subject"] = "Backlink Check Report — %s" % run_date
    msg["From"] = user
    msg["To"] = to
    lines = summary_lines(totals, run_date)
    if not with_run:
        lines = lines[:1]  # the title line only: no run, so no run counters
    body = "\n".join(lines)
    if sheet_totals is not None:
        body += "\n\nCurrent status of all backlinks:\n" + "\n".join(sheet_totals_lines(sheet_totals))
        if not with_run:
            body += "\n" + metrics_stats_line(run_date)
    if attention:
        body += "\n\nNeeds attention:\n" + "\n".join(attention)
    body += "\n\nThe full report is attached as a PDF.\n"
    msg.set_content(body)
    with open(pdf_path, "rb") as f:
        msg.add_attachment(f.read(), maintype="application", subtype="pdf", filename="report.pdf")
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.starttls()
        server.login(user, password)
        server.send_message(msg)
    print("Report emailed.")
    return True


def main(dry_run=None):
    if dry_run is None:
        dry_run = (os.environ.get("DRY_RUN", "").lower() in ("true", "1", "yes")
                   or "--dry-run" in sys.argv)
    data = load_data()
    totals, _tabs, _manual = collect(data)
    sheet = load_sheet_rows()
    if totals["checked"] == 0 and not sheet:
        print("Nothing checked — no report email.")
        return 0
    run_date = date.today().isoformat()
    pdf_path = build_pdf(data, totals, run_date, sheet=sheet)
    print("Report built: %s" % pdf_path)
    if dry_run:
        print("DRY RUN: report built, email not sent.")
        return 0
    try:
        send_email(totals, run_date, pdf_path,
                   sheet_totals=sheet[1] if sheet else None,
                   attention=attention_lines(sheet[0], run_date) if sheet else None,
                   with_run=has_run_data(data))
    except Exception as e:
        print("Report email failed: %s: %s" % (type(e).__name__, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
