#!/usr/bin/env python3
"""
SEO Link Checker: the run report.

Reads report_data.json (written by check_links.py and check_index.py during
the run) AND the current state of the Backlinks tab, and builds report.pdf:
what this run did, the current status of EVERY backlink, and the latest
checker notes. Both checkers - this script and the browser extension - write
their notes into the same sheet columns, so the notes section shows the work
of both. If the sheet cannot be read, the report falls back to the run data
only. The finished PDF is emailed.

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
import smtplib
import sys
from datetime import date
from email.message import EmailMessage

DATA_FILE = os.environ.get("REPORT_DATA", "report_data.json")
PDF_FILE = os.environ.get("REPORT_PDF", "report.pdf")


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


# --------------------------------------------------------------------------
# Sheet state (the complete picture, read fresh at report time)
# --------------------------------------------------------------------------
def _clean_header(h):
    h = (h or "").replace("\u25bc", "").strip().lower()
    return " ".join(h.split())


def sheet_rows_from_values(values):
    """Parse a Backlinks tab grid into (rows, totals). Pure function.

    Each row: project, type, url, link_status, index_status, last_checked,
    check_note, last_index_check, index_note. The legacy placeholder text
    "Check on Google (site:)" in the index note is an old hyperlink label,
    not a checker comment, so it is treated as no note.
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
            break
    if hdr_i is None or "backlink url" not in cols:
        return None

    def cell(row, name):
        i = cols.get(name)
        return (row[i].strip() if i is not None and i < len(row) and row[i] else "")

    rows, totals = [], {"total": 0, "live": 0, "gone": 0, "pitched": 0,
                        "rejected": 0, "indexed": 0, "non_indexed": 0, "pending": 0}
    for row in values[hdr_i + 1:]:
        url = cell(row, "backlink url")
        if not url:
            continue
        idx_note = cell(row, "auto index note")
        if idx_note.lower().startswith("check on google"):
            idx_note = ""
        rows.append({
            "project": cell(row, "project"), "type": cell(row, "type"), "url": url,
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
             Paragraph("Date: %s" % run_date, styles["Normal"]), Spacer(1, 6 * mm),
             Paragraph("Summary - this run", styles["Heading2"])]
    for line in summary_lines(totals, run_date)[2:]:
        story.append(Paragraph(line, styles["Normal"]))
    story.append(Spacer(1, 6 * mm))

    if sheet:
        srows, stotals = sheet
        story.append(Paragraph("All backlinks - current status", styles["Heading2"]))
        for line in sheet_totals_lines(stotals):
            story.append(Paragraph(line, styles["Normal"]))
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
def send_email(totals, run_date, pdf_path, sheet_totals=None):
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
    body = "\n".join(summary_lines(totals, run_date))
    if sheet_totals is not None:
        body += "\n\nCurrent status of all backlinks:\n" + "\n".join(sheet_totals_lines(sheet_totals))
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
                   sheet_totals=sheet[1] if sheet else None)
    except Exception as e:
        print("Report email failed: %s: %s" % (type(e).__name__, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
