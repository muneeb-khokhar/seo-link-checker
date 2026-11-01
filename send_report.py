#!/usr/bin/env python3
"""
SEO Link Checker: the run report.

Reads report_data.json (written by check_links.py and check_index.py during
the run), builds report.pdf - a short summary in plain, simple English plus
one small table per tab - and emails it.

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
    }
    manual_rows = list(p1.get("manual_rows", []))
    return totals, tabs, manual_rows


def summary_lines(totals, run_date):
    return [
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


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------
def build_pdf(data, totals, run_date, path=PDF_FILE):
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
             Paragraph("Summary", styles["Heading2"])]
    for line in summary_lines(totals, run_date)[2:]:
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
def send_email(totals, run_date, pdf_path):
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
    msg.set_content("\n".join(summary_lines(totals, run_date)) +
                    "\n\nThe full report is attached as a PDF.\n")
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
    if totals["checked"] == 0:
        print("Nothing checked — no report email.")
        return 0
    run_date = date.today().isoformat()
    pdf_path = build_pdf(data, totals, run_date)
    print("Report built: %s" % pdf_path)
    if dry_run:
        print("DRY RUN: report built, email not sent.")
        return 0
    try:
        send_email(totals, run_date, pdf_path)
    except Exception as e:
        print("Report email failed: %s: %s" % (type(e).__name__, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
