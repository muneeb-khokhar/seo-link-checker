# SEO Link Checker (Phase 1: live / 404, Phase 2: indexing, Report: PDF email)

This script runs every day on GitHub's servers (even when your computer is off) and does three things: checks links for live/404, checks their indexing, and emails a PDF report of the run. Phase 1 and Phase 2 run as separate scheduled jobs.

## Phase 1: Live / 404 check on the Backlinks tab

The script tries to open each page in this order — if the first method fails, it tries the next:

1. **Normal fetch** — fetches the page with a browser-like (Chrome) identity.
2. **Alternate host form** — if the site returns 403, the www. / non-www. form is tried once.
3. **Real browser** — if the page still does not open, or opens but the link cannot be confirmed in the plain HTML (because it is built with JavaScript), the page is opened once in a real Chromium browser (Playwright). If the site shows the browser a bot-check/captcha page, the script stops there — challenges are never solved or bypassed.
4. **Reader service** — finally, the page is read through a public reader service (r.jina.ai), which returns the page as text/Markdown; if your site's link is found in it, the link is confirmed Live. This service works on many blocked or JavaScript-heavy sites, but it does not open every blocked site — some sites block this service too. When that happens, this step counts as "not available", not as evidence against the page.

| Page result | Link status | Index status | In the note column |
|---|---|---|---|
| Page opened by any method and your site's link is present | Live | (Pending if it came back from 404 and was Non-indexed) | "Link found." ("checked in a real browser" if confirmed in the browser, "confirmed through a reader service" if via the reader) |
| Page 404 or 410 | 404 | Non-indexed | "Page returned 404." |
| Every method failed — page could not be confirmed | unchanged | unchanged | "Manual check: ..." (with the reason) |
| Timeout or site down (5xx) | unchanged | unchanged | "Will try again tomorrow" |

- **Daily retry:** any row whose last result was not confirmed (its note says "Manual check" or "Check by hand") is checked again in **every daily run** until Live or 404 is confirmed. Confirmed rows are re-checked every 7 days.
- `Pitched` and `Rejected` rows are skipped - nothing is published on them yet, so there is nothing to check. A row with an empty URL is skipped.
- Columns used: **Last checked** and **Auto check note**. The script never writes to your own **Notes** column.

## Phase 2: Indexing check - search evidence first, the browser extension completes the round

Which rows are checked: **Live** links on the Backlinks tab. Every backlink runs on its own dates: the live check happens within 24 hours (Phase 1), and indexing rounds start **7 days after the row's Date**. Once a row is Indexed, its index checks stop (live checks continue). Pitched and Rejected rows are left completely alone. **Social Bookmarking** rows are never index-checked (live check only).

One round works like this:

1. **The script checks first.** It searches the page's exact URL on **Bing** and **DuckDuckGo**, two ways each (the exact URL, and a `site:` search). If the page is found anywhere, the row is set **Indexed** at once.
2. **If it is not found**, the script only records its check in the Auto index note - it does not set Non-indexed itself.
3. **The browser extension checks next** (the Backlink Checker extension in the owner's Chrome): Google and Bing, two ways each, then the same again an hour later. If the page is still not found, the extension sets **Non-indexed** from the combined record kept in the note.
4. A Non-indexed row repeats the whole round every 7 days until it becomes Indexed. If a search errors or the sources disagree, that never counts as "not found" - the round simply stays open.

Special cases:

- **Comment rows (Forum, and Community comments)** are not judged by search. Live means the owner's comment (pasted into the Target page column) is found in the thread; Indexed / Non-indexed then depends on whether that comment contains the link. A comment that is not found on two checks on different days marks the row 404.
- **PDF Submission rows** are indexed through the same search rounds - unless the hosting site forbids indexing the file (an `X-Robots-Tag: noindex` header, or a robots.txt rule for its path). Then the check is skipped with a note and no status, and re-evaluated on the weekly pass.

Two columns are used: **Last index check** and **Auto index note**. The script never adds columns or changes the sheet's layout: if one of its columns is missing, the tab is skipped and the run log says why. The script never writes to your own **Notes** column.

## What "Manual check" means

"Manual check" in the note means: the script tried every method (normal fetch, alternate host form, real browser, reader service) but could not confirm the page — for example, the site blocked the server in every way. Such a row:

- keeps being re-checked automatically in every daily run, and
- appears in the **"Needs manual check"** section of the PDF report, so you can open it in your own browser if you want to.

## Report: PDF email

At the end of the daily run, the script builds a **PDF report** and emails it. The report has three parts: (1) a plain-language summary of what this run did (how many pages were checked, how many Live, how many 404, how many waiting for manual check, how many newly Indexed / Non-indexed); (2) the current status of **every** backlink, read fresh from the sheet at report time - totals plus one row per backlink; and (3) the latest checker notes for every backlink. Both checkers - the server script and the browser extension - write their notes into the same sheet columns, so the work of both appears in the report. If the sheet cannot be read, the report falls back to the run data only.

The email is sent only when all three secrets are set (see Setup below). The recipient's email address is **not printed anywhere** in the PDF or the email text.

**To change the report email:** Repo > **Settings > Secrets and variables > Actions** > **Edit** `REPORT_EMAIL_TO` and enter the new email. No code change is needed; from the next run, reports go to the new address.

## Setup (one time only)

### A. Google service account (gives the script access to the Sheet)
1. Go to https://console.cloud.google.com and create a new project (name: `seo-bot`).
2. In **APIs & Services > Library**, find `Google Sheets API` and **Enable** it.
3. **IAM & Admin > Service Accounts > Create service account** (name: `link-checker`), press **Done**. No role is needed.
4. Open the service account > **Keys > Add key > Create new key > JSON**. A `.json` file will download. Do not share it with anyone.
5. Copy the service account's email (`...@...iam.gserviceaccount.com`). Open the Google Sheet > **Share** > add this email as **Editor**.

### B. GitHub
1. On GitHub, create a **New repository**, name it `seo-link-checker`, keep it **Private**.
2. Upload the files. Create the workflow files under `.github/workflows/` (`link-check.yml` and `index-check.yml`) on GitHub via **Add file > Create new file** (the hidden folder does not upload by drag-and-drop).
3. In the repo, create these secrets via **Settings > Secrets and variables > Actions > New repository secret**:
   - `SHEET_ID` = the ID from the Sheet's URL
   - `GOOGLE_SERVICE_ACCOUNT_JSON` = the full content of the downloaded `.json` file
   - For the report email (all three are required, otherwise the report is only built as a PDF and no email is sent):
     - `REPORT_EMAIL_TO` = the email that should receive the report
     - `SMTP_USER` = the sending Gmail address
     - `SMTP_APP_PASSWORD` = that Gmail account's **App Password** (created under Google Account > Security > 2-Step Verification > App passwords; the normal password will not work)
4. The three report secrets must also be written in the `index-check.yml` workflow file, in the `env:` of its check step (the report is sent at the end of the Phase 2 run):
   ```yaml
   REPORT_EMAIL_TO: ${{ secrets.REPORT_EMAIL_TO }}
   SMTP_USER: ${{ secrets.SMTP_USER }}
   SMTP_APP_PASSWORD: ${{ secrets.SMTP_APP_PASSWORD }}
   ```
5. **Actions** tab > **Backlink link checker** > **Run workflow**, tick `force` and run it.

### C. For Phase 2
Nothing is needed. Phase 2 does not use the Search Console API; indexing follows the round described above, together with the Backlink Checker browser extension.

## Troubleshooting
- `Missing secret`: the secret name must be exactly as written above.
- `SpreadsheetNotFound` or a permission error: the Sheet has not been shared with the service account email as **Editor**.
- `API has not been used`: the Google Sheets API has not been enabled in Google Cloud.
- `Report email not configured — skipped.`: one of the three report secrets is not set, or not written in the workflow `env:`.
- If a run goes red with a Phase 2 error: Phase 1's work is still saved. The error message is in the run log. A report or email failure does not make the run red — it is only noted in the log.

## Dry run (test without changing anything)
On GitHub, run **Actions > Backlink link checker > Run workflow** with `dry_run` ticked: the script runs the full check and shows in the log what would have changed (including Index status changes), but writes nothing to the sheet. The report PDF is built but no email is sent. Locally: `python check_links.py --dry-run`. To build only the report separately: `python send_report.py`.
