# SEO Link Checker (Phase 1: live / 404, Phase 2: indexing, Report: PDF email)

This script runs on GitHub's servers in **one single run every day — at 13:00 PKT** (even when your computer is off) — and does three jobs together: the live/404 check of the links, their indexing check, and the run's PDF report email.

## Phase 1: Live / 404 check of the Backlinks tab

The script tries to open the page in this order — if the first method fails, it tries the next:

1. **Plain fetch** — fetching the page with a browser (Chrome) identity.
2. **Alternate host form** — if the site returns 403, the form with / without `www.` is tried once.
3. **Real browser** — if the page still does not open, or opens but the link cannot be confirmed in the plain HTML (because it is built with JavaScript), the page is opened once in a real Chromium browser (Playwright). If the site shows the browser a bot-check/captcha page, the script stops there — the challenge is never solved or bypassed.
4. **Reader service** — finally, the page is read through a public reader service (r.jina.ai), which returns the page's text/Markdown; if your site's link is found in it, Live is confirmed. This service works on many blocked or JavaScript-heavy sites, but it cannot open every blocked site — some sites block this service too. If that happens, this step counts as "not available", not as evidence against the page.

| Page result | Link status | Index status | In the note column |
|---|---|---|---|
| Page opened by any method and your site's link is present | Live | Pending if the Index cell was empty (a link that came back from 404 and was Non-indexed also returns to Pending) | "Link found." (if confirmed by the browser: "checked in a real browser"; if by the reader step: "confirmed in a plain-text copy of the page") |
| Page returned 404 or 410 | 404 | Non-indexed | "The page is gone (404)." |
| Every method failed — the page could not be confirmed | unchanged | unchanged | "Manual check: ..." (with the reason) |
| Timeout, or the site is down (5xx) | unchanged | unchanged | "It will be tried again tomorrow" |

- **Live and Pending together:** whenever a row is Live — newly, or kept Live on a re-check — and its Index status cell is still empty, the same write sets Index status to **Pending**, so the index rounds have a status to start from. This never applies to Social Bookmarking rows (indexing is off for them), never replaces a verdict the same check already set (a comment link decides Indexed / Non-indexed itself), and never applies to a PDF file the site forbids indexing — phase 2's gate gives such a file no Index status at all, only its skip note.
- **Daily retry:** a row whose last result stayed unconfirmed (its note says "Manual check" or "Check by hand") is checked again in **every daily run** until Live or 404 is confirmed. Confirmed rows are re-checked every 3 days.
- **Order:** never-checked rows first, then the longest-unchecked, so new rows at the bottom are not left out when the time budget ends.
- **Dead pages that still open:** a page that opens but shows "account suspended", "disabled", "page not found" or similar is marked 404. A private dashboard or settings address is never called Live; the note asks for the public address.
- **No Target page:** the script looks for any link to the project's own site and says in the note whether it found one.
- Rows marked `Rejected` are skipped. A row with an empty URL is skipped.
- The columns used must already exist in the sheet — the script never changes the layout and never creates a column: **Link status**, **Last checked**, **Auto check note**. If a required column is missing, that tab is skipped and the reason is written in the log. Your own **Notes** column is never read and never written by the script.

## Phase 2: Indexing check — in rounds, from search evidence

The scope is only the **Backlinks tab**. Every row runs on its own **Date**: index rounds start at **Date+7**, and after a row becomes Non-indexed they repeat every **7 days** until the row is **Indexed**. Once a row is Indexed, its index checks stop (its live checks continue). Rows with a 404 are skipped, and Social Bookmarking rows have no index rounds. For Forum and community-comment rows, indexing is decided by the link inside their comment — these search rounds do not apply to them.

In each round the script searches the page's exact URL and a `site:` search on **two separate sources**: **Bing** and **DuckDuckGo**. Each source's answer is one of: **FOUND** (the exact URL is present in the results), **NOT_FOUND** (the search ran fine and the URL was not found), or **ERROR** (the search could not run at all — block/timeout).

Before the round, the script tests each search engine with well-known pages. An engine that cannot find them is not used that day; if none works, no Index status or note is touched. From GitHub's network neither engine passes this test (2026-12-28), so index checks depend on the browser extension.

- **FOUND** on either source → the script sets **Indexed** right away.
- Found nowhere → the script **only writes a note** (a dated not-found record) — **the script never sets Non-indexed itself**. The Non-indexed decision is made by the checker extension: after its own Google + Bing check and a re-check 60 minutes later, it sets the status by combining that with the script's record.
- An **ERROR** or a disagreement between the two sources never counts as "not found" — the row is checked again in the next round.

Principle: a status changes only when the evidence supports it. If the evidence is incomplete or conflicting, the script does not guess.

The columns must already exist: **Index status**, **Last index check**, **Auto index note** — the script never creates a column; if a required column is missing, the tab is skipped and the reason appears in the log. Your own **Notes** column is never read and never written by the script.

## What "Manual check" means

"Manual check" in a note means: the script tried every method (plain fetch, alternate host form, real browser, reader service) but the page still could not be confirmed — for example, the site blocked the server in every way. Such a row:

- keeps being checked **by itself** in every daily run, and
- appears in the **"Needs manual check"** section of the PDF report, so you can open it in a browser yourself if you wish.

## Report: PDF email

The report step builds a **PDF report** from the sheet's current state and emails it (provided the sheet could be read): a plain-language summary (how many pages were checked, how many Live, how many 404, how many are waiting on a manual check, how many newly became Indexed / Non-indexed) and a complete table of the **current status of all backlinks** — not only the rows that changed in that run.

The day's **one** report email goes out in the **evening**, not at the end of the check run: the 12:30 PKT check workflow runs with `LINK_CHECK_NO_EMAIL=1`, so the checks write the sheet but send no email, and a separate evening step runs `python send_report.py` on its own. By then the sheet holds the day's script results **and** the extension's results, so the single PDF covers both. (A manual or local run without that variable still builds and emails the report at the end of the run, as before.)

Inside the PDF, each checker's work since the last report gets its own section, built fresh from the sheet. **"Script checks (automatic, on GitHub)"** lists every row whose latest sheet note carries **no** browser marker and is dated today or yesterday; **"Browser extension checks (in your Chrome)"** lists every row whose latest sheet note carries the extension's "(checked in your browser)" marker, dated today or yesterday. Attribution is per note, so a row can appear in both sections when its two notes come from different checkers. Each section shows the row number, link/index status and the note itself, opened by a one-line count of what it confirmed. If a checker checked nothing since the last report, its section says so plainly — it is never left out. The extension section ends with a DA/SS coverage line ("DA/SS is filled for X of Y rows"); the sheet does not record which checker filled a DA/SS cell, so the line never credits one of them.

The email is sent only when all three secrets are set (see Setup below). The recipient's email address is **never printed** anywhere in the PDF or the email text.

**To change the report email address:** in the repo go to **Settings > Secrets and variables > Actions**, **Edit** the `REPORT_EMAIL_TO` secret and enter the new address. No code change is needed; from the next run the report goes to the new address.

## Setup (one time only)

### A. Google service account (gives the script its path to the Sheet)
1. Go to https://console.cloud.google.com and create a new project (name: `seo-bot`).
2. In **APIs & Services > Library**, find `Google Sheets API` and **Enable** it.
3. Go to **IAM & Admin > Service Accounts > Create service account** (name: `link-checker`) and press **Done**. No role is needed.
4. Open the created service account > **Keys > Add key > Create new key > JSON**. A `.json` file will download. Do not give it to anyone.
5. Copy the service account's email (`...@...iam.gserviceaccount.com`). Open the Google Sheet > **Share** > add this email as an **Editor**.

### B. GitHub
1. On GitHub create a **New repository** named `seo-link-checker`, kept **Private**.
2. Upload the files. Create `.github/workflows/link-check.yml` on GitHub via **Add file > Create new file** (a hidden folder does not upload by dragging).
3. In the repo, create these secrets via **Settings > Secrets and variables > Actions > New repository secret**:
   - `SHEET_ID` = the ID from the Sheet's URL
   - `GOOGLE_SERVICE_ACCOUNT_JSON` = the full contents of the downloaded `.json` file
   - For the report email (all three are required, otherwise the report is only built as a PDF and no email is sent):
     - `REPORT_EMAIL_TO` = the address the report should go to
     - `SMTP_USER` = the sending Gmail address
     - `SMTP_APP_PASSWORD` = that Gmail account's **App Password** (created under Google Account > Security > 2-Step Verification > App passwords; a normal password will not work)
4. The three report secrets must also be written in the workflow file, in the `env:` of the `Check links and update the sheet` step:
   ```yaml
   REPORT_EMAIL_TO: ${{ secrets.REPORT_EMAIL_TO }}
   SMTP_USER: ${{ secrets.SMTP_USER }}
   SMTP_APP_PASSWORD: ${{ secrets.SMTP_APP_PASSWORD }}
   ```
5. On the **Actions** tab > **Backlink link checker** > **Run workflow**, tick `force` and run it.

### C. For Phase 2
Nothing is needed. Phase 2 does not use the Search Console API; the indexing decision is made from web-search evidence as described above.

## Troubleshooting
- `Missing secret`: the secret's name must be exactly the one written above.
- `SpreadsheetNotFound` or a permission error: the Sheet has not been shared with the service account's email as an **Editor**.
- `API has not been used`: the Google Sheets API is not enabled in Google Cloud.
- `Report email not configured — skipped.`: one of the three report secrets is not set, or is not written in the workflow's `env:`.
- If a run turns red (failed) with a Phase 2 error: Phase 1's work has still been saved. The error message is in the run's log. A report that fails to build, or an email that fails to send, does not turn a run red — that is only noted in the log.

## Dry run (test without changing anything)
On GitHub, under **Actions > Backlink link checker > Run workflow**, tick `dry_run` and run: the script performs the full check and reports in the log what it would have changed (including Index status changes), but writes nothing to the sheet. The report PDF is built but no email is sent. Locally: `python check_links.py --dry-run`. To build only the report separately: `python send_report.py`.

## Domain metrics: DA / SS auto-fill (part of Phase 1, added 2026-11-02)

Since the owner's instruction of 2 Nov 2026, Phase 1 does one more job in the **same run**: for every row it actually checks, it also refreshes that row's **DA** and **Spam Score** and writes them into the sheet's existing **DA** and **SS** columns as plain numbers (DA 0–100; SS is the percent value, e.g. `1` for 1%). Rows whose DA or SS cell is still empty are retried on **every** run until filled, even when their live check is not due — nothing is left pending. This expands the columns the automation may write from six to **eight** — the original six plus DA and SS. Every other field rule is unchanged: the owner's own **Notes** column is never read or written, and the sheet layout is never modified.

How it works:

- The metric host is the Backlink URL's hostname, with subdomains kept (`news.bangboxonline.com`) and `www.` stripped.
- All unique hosts of a run are fetched in **one batch**: the script opens the source once for its form token and submits a single request for up to 50 hosts.
- **Sources, in order:** values already in the sheet for the same site; [dapacheckhub.com](https://dapacheckhub.com/); [seoparadox.com](https://seoparadox.com/da-pa-checker) (200 domains a day). All are free Moz data with no account. A subdomain takes its root domain's value, except blogspot.com. Only empty cells are filled.
- **Source:** [dapacheckhub.com](https://dapacheckhub.com/) — a free checker (no account, no API key) that serves real Moz data. Verified against the sheet's own values on 2026-11-02: it returned DA 95 / Spam 1 for medium.com, exactly the sheet's DA 95 for the Medium row.
- **Write rule:** a DA or SS cell is written only when the source returns a plausible fresh value (a number from 0 to 100). Each value is judged on its own — if Spam Score is missing but DA is present, DA alone is written.
- **Keep-old-on-failure:** if a host fails or the source answers "Free limit reached", the existing cell values are left untouched. No value is ever guessed or blanked.
- **Free-limit behaviour:** the source answers instantly for domains already in its cache; fresh (uncached) domains can come back as "Free limit reached" with no values. Those rows keep their old values and are retried on the very next run — a row with an empty DA or SS cell is attempted on every run until it is filled, and when the 50-host batch cap forces a choice, those empty-cell hosts are fetched ahead of the checked rows' refresh. In a dry run the fetch still happens and the would-be values are printed in the log, but nothing is written.
- **Report:** the run's `report_data.json` phase-1 payload carries `metrics` (`hosts_attempted`, `da_filled`, `ss_filled`, `failed_hosts`), and when at least one host was attempted the PDF/email summary gains one line, e.g. "Domain metrics: DA updated for 3 links, SS updated for 2 links (1 hosts failed, values kept)."

Fallback sources were vetted on 2026-11-02 and **none passed**, so the metrics step ships with the single primary source above:

- **Solvid bulk DA/PA checker** — rejected: its endpoint requires a Cloudflare Turnstile token (a captcha response) with every submission, which this system never provides.
- **websiteseochecker.com** — rejected: bulk checks require an account and paid credit packs; it fails the free / no-login test.
- **da-checker.org** — rejected earlier: captcha-protected.

If the primary source is ever down or changes shape, the run simply keeps the existing DA/SS values and reports the failed hosts — the live/index checks are not affected.

**Second channel (checker extension, added 2026-11-02):** rows this step leaves empty are also picked up by the Backlink Checker browser extension (v1.0.19+). After its own checks it opens Moz's own free Domain Analysis page (`moz.com/domain-analysis?site=<host>`, no account needed) in the owner's Chrome, reads the Domain Authority and Spam Score from the page, and fills only the cells that are still empty — at most 2 hosts per cycle and 3 hosts per day, respecting Moz's free allowance. Verified live on 2026-11-02: it filled SS 3 for news.bangboxonline.com (DA 37 already present) and SS 1 for medium.com (DA 95 already present), matching Moz's own displayed values exactly. If that page shows a login wall, captcha, or limit message, the host is skipped for the day — nothing is solved or bypassed.
