# SEO Link Checker (Phase 1: live / 404, Phase 2: indexing, Report: PDF email)

Ye script har din GitHub ke server par chalti hai (aapka computer off ho tab bhi) aur teen kaam karti hai: links ka live/404 check, un ka index check, aur run ki PDF report email.

## Phase 1: Backlinks tab ka live / 404 check

Script page ko is tartib se kholne ki koshish karti hai — pehla tareeqa na chale to agla:

1. **Aam fetch** — browser (Chrome) jaisi pehchan ke saath page lena.
2. **Dusra host form** — site 403 de to www. ke saath / baghair wala form ek dafa try hota hai.
3. **Asal browser** — page phir bhi na khule, ya khule lekin link plain HTML mein confirm na ho (JavaScript se banta ho), to page ek dafa asal Chromium browser (Playwright) mein khulta hai. Site browser ko bot-check/captcha wala page dikhaye to script wahan ruk jati hai — challenge solve ya bypass nahi hota.
4. **Reader service** — aakhir mein page ek public reader service (r.jina.ai) se parha jata hai, jo page ka text/Markdown deti hai; us mein aapki site ka link mil jaye to Live confirm ho jata hai. Ye service bohat si blocked ya JavaScript wali sites par kaam karti hai, lekin har blocked site nahi kholti — kuch sites is service ko bhi block kar deti hain. Waisa ho to ye step "available nahi" samjha jata hai, page ke khilaf saboot nahi.

| Page ka natija | Link status | Index status | Note column mein |
|---|---|---|---|
| Kisi bhi tareeqay se page khula aur aapki site ka link maujood | Live | (404 se wapas aaya ho aur Non-indexed ho to Pending) | "Link found." (browser se confirm ho to "checked in a real browser", reader se ho to "confirmed through a reader service") |
| Page 404 ya 410 | 404 | Non-indexed | "Page returned 404." |
| Har tareeqa fail — page confirm na ho saka | badla nahi jata | badla nahi jata | "Manual check: ..." (wajah ke saath) |
| Timeout ya site down (5xx) | badla nahi jata | badla nahi jata | "Will try again tomorrow" |

- **Rozana dobara koshish:** jis row ka aakhri natija confirm na hua ho (note mein "Manual check" ya "Check by hand") wo **har roz ki run** mein dobara check hoti hai, jab tak Live ya 404 confirm na ho jaye. Confirm shuda rows ka check 7 din ke waqfay se hota hai.
- `Rejected` wali rows skip hoti hain. URL khali ho to row skip hoti hai.
- Columns jo istemal hote hain: **Last checked**, **Auto check note** (na hon to khud ban jate hain). Aapke apne **Notes** column ko script kabhi nahi likhti.

## Phase 2: Indexing check — khud faisla, search ke saboot se

Kin rows ko dekhti hai: Backlinks tab mein **Live** links, aur Blogs, Product Pages, Solution Pages, Case Studies mein **Published** rows, jinka Index status abhi **Indexed** nahi hai. Indexed hone ke baad us row ka index check band ho jata hai (live check chalta rehta hai). 404 wali rows skip hoti hain.

Har due row ke liye script page ka exact URL **do alag sources** par search karti hai: **Bing** aur **DuckDuckGo**. Har source ka jawab hota hai: **FOUND** (exact URL results mein maujood), **NOT_FOUND** (search theek chali, URL nahi mila), ya **ERROR** (search chal hi nahi saki — block/timeout).

| Dono sources ka jawab | Index status | Note |
|---|---|---|
| FOUND + FOUND | **Indexed** | "Indexed — confirmed in web search (2 sources)." |
| FOUND + ERROR | **Indexed** | "Indexed — confirmed in web search (1 source; other source unavailable)." |
| FOUND + NOT_FOUND (ikhtilaf) | badla nahi jata | "Index check: conflicting search results — will re-check." — row agli run mein dobara check hoti hai |
| NOT_FOUND + NOT_FOUND, pehli dafa | badla nahi jata | "Not found in web search yet (miss 1) — will re-check." — row agli run mein dobara check hoti hai |
| NOT_FOUND + NOT_FOUND, dusri dafa lagatar | **Non-indexed** | "Non-indexed — not found in web search after repeated checks." |
| ERROR + ERROR | badla nahi jata, date bhi nahi lagti | "Index check could not run — will retry." |

Usool: status sirf tab badalta hai jab saboot us ke haq mein ho. Saboot adhoora ya mukhalif ho to script andaza nahi lagati — row agli run mein dobara check ho jati hai.

Har tab mein 2 columns istemal hote hain: **Last index check** aur **Auto index note** (na hon to khud ban jate hain). Aapke apne **Notes** column ko script kabhi nahi likhti.

## "Manual check" ka matlab

Note mein **"Manual check"** ka matlab hai: script ne saare tareeqay azma liye (aam fetch, dusra host form, asal browser, reader service) lekin page confirm nahi ho saka — masalan site ne server ko har tareeqay se block kar diya. Aisi row:

- roz ki run mein **khud dobara** check hoti rehti hai, aur
- PDF report ke **"Needs manual check"** hisse mein aa jati hai, taake chaahein to aap khud browser mein khol kar dekh saken.

## Report: PDF email

Har run ke aakhir mein, agar us run mein kuch check hua ho, script ek **PDF report** banati hai: aasan alfaz mein khulasa (kitne pages check hue, kitne Live, kitne 404, kitne manual check ke muntazir, kitne naye Indexed / Non-indexed hue) aur har tab ki ahem rows ki chhoti table. Kuch check hi na hua ho to koi email nahi jati.

Email sirf tab jati hai jab teeno secrets set hon (neeche Setup dekhein). PDF ya email ke text mein **report wasool karne wale ka email address kahin print nahi hota**.

**Report wali email badalna ho to:** Repo > **Settings > Secrets and variables > Actions** > `REPORT_EMAIL_TO` ko **Edit** karke nayi email likh dein. Code mein kuch badalna nahi padta; agli run se report nayi email par jayegi.

## Setup (sirf ek baar)

### A. Google service account (script ko Sheet tak raasta dene ke liye)
1. https://console.cloud.google.com par jayein, naya project banayein (naam: `seo-bot`).
2. **APIs & Services > Library** mein `Google Sheets API` dhoondein aur **Enable** karein.
3. **IAM & Admin > Service Accounts > Create service account** (naam: `link-checker`), **Done** dabayein. Koi role nahi chahiye.
4. Bani hui service account kholein > **Keys > Add key > Create new key > JSON**. Ek `.json` file download hogi. Isko kisi ko na dein.
5. Service account ka email copy karein (`...@...iam.gserviceaccount.com`). Google Sheet kholein > **Share** > ye email **Editor** ki tarah add karein.

### B. GitHub
1. GitHub par **New repository** banayein, naam `seo-link-checker`, **Private** rakhein.
2. Files upload karein. `.github/workflows/link-check.yml` GitHub par **Add file > Create new file** se banayein (chhupa hua folder drag se upload nahi hota).
3. Repo mein **Settings > Secrets and variables > Actions > New repository secret** se ye secrets banayein:
   - `SHEET_ID` = Sheet ke URL ka ID
   - `GOOGLE_SERVICE_ACCOUNT_JSON` = downloaded `.json` file ka poora content
   - Report email ke liye (teeno lazmi hain, warna report sirf PDF ban kar reh jati hai, email nahi jati):
     - `REPORT_EMAIL_TO` = jis email par report jaye
     - `SMTP_USER` = bhejne wala Gmail address
     - `SMTP_APP_PASSWORD` = us Gmail account ka **App Password** (Google Account > Security > 2-Step Verification > App passwords se banta hai; aam password kaam nahi karega)
4. Workflow file mein teeno report secrets ko `Check links and update the sheet` step ke `env:` mein bhi likhna hai:
   ```yaml
   REPORT_EMAIL_TO: ${{ secrets.REPORT_EMAIL_TO }}
   SMTP_USER: ${{ secrets.SMTP_USER }}
   SMTP_APP_PASSWORD: ${{ secrets.SMTP_APP_PASSWORD }}
   ```
5. **Actions** tab > **Backlink link checker** > **Run workflow**, `force` tick karein aur chalayein.

### C. Phase 2 ke liye
Kuch nahi chahiye. Phase 2 Search Console API istemal nahi karti; index ka faisla upar wali table ke mutabiq search ke saboot se khud hota hai.

## Agar masla aaye
- `Missing secret`: secret ka naam bilkul wahi hona chahiye jo upar likha hai.
- `SpreadsheetNotFound` ya permission error: Sheet service account ke email ke saath **Editor** ki tarah share nahi hui.
- `API has not been used`: Google Cloud mein Google Sheets API enable nahi hui.
- `Report email not configured — skipped.`: teeno report secrets mein se koi ek bhi set nahi, ya workflow ke `env:` mein nahi likha gaya.
- Phase 2 error ke saath run lal (red) ho: phase 1 ka kaam phir bhi save ho chuka hota hai. Error ka message run ke log mein hota hai. Report na banne ya email fail hone se run lal nahi hoti — wo sirf log mein note ho jata hai.

## Dry run (bina kuch badle test)
GitHub par **Actions > Backlink link checker > Run workflow** mein `dry_run` tick karke chalayein: script poori check karegi, log mein batayegi ke kya kya badalna tha (Index status ki tabdeeliyan bhi), lekin sheet mein kuch write nahi karegi. Report ki PDF banegi lekin email nahi jayegi. Local par: `python check_links.py --dry-run`. Sirf report alag se banani ho to: `python send_report.py`.

## Domain metrics: DA / SS auto-fill (part of Phase 1, added 2026-11-02)

Since the owner's instruction of 2 Nov 2026, Phase 1 does one more job in the **same run**: for every row it actually checks, it also refreshes that row's **DA** and **Spam Score** and writes them into the sheet's existing **DA** and **SS** columns as plain numbers (DA 0–100; SS is the percent value, e.g. `1` for 1%). Rows whose DA or SS cell is still empty are retried on **every** run until filled, even when their live check is not due — nothing is left pending. This expands the columns the automation may write from six to **eight** — the original six plus DA and SS. Every other field rule is unchanged: the owner's own **Notes** column is never read or written, and the sheet layout is never modified.

How it works:

- The metric host is the Backlink URL's hostname, with subdomains kept (`news.bangboxonline.com`) and `www.` stripped.
- All unique hosts of a run are fetched in **one batch**: the script opens the source once for its form token and submits a single request for up to 50 hosts.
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
