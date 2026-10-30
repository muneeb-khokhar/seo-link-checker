# SEO Link Checker (Phase 1: live / 404)

Ye script har din GitHub ke server par chalti hai (aapka computer off ho tab bhi).
Ye aapki Google Sheet ke **Backlinks** tab ko check karti hai aur sirf wahi links dekhti hai
jinko last check hue 7 din ya zyada ho gaye (ya jo kabhi check nahi hue).

## Script kya karti hai

| Page ka natija | Link status | Index status | Note column mein |
|---|---|---|---|
| Page khula aur aapki site ka link maujood | Live | (404 se wapas aaya ho aur Non-indexed ho to Pending) | "Link found." |
| Page 404 ya 410 | 404 | Non-indexed | "Page returned 404." |
| Site bot ko block kare (403) | badla nahi jata | badla nahi jata | "Check by hand" |
| Page khula par link nahi mila | badla nahi jata | badla nahi jata | "Check by hand" |
| Timeout ya site down (5xx) | badla nahi jata | badla nahi jata | "Will try again tomorrow" |

- `Rejected` wali rows skip hoti hain. URL khali ho to row skip hoti hai.
- Do naye column khud ban jate hain: **Last checked** aur **Auto check note**. Aapka koi data change nahi hota.
- Dashboard ke numbers khud update ho jate hain, kyunke wo Link status aur Index status se bante hain.
- Indexing ka check (phase 2) abhi isme shamil nahi hai.

## Setup (sirf ek baar)

### A. Google service account (script ko Sheet tak raasta dene ke liye)
1. https://console.cloud.google.com par jayein, naya project banayein (naam: `seo-bot`).
2. **APIs & Services > Library** mein `Google Sheets API` dhoondein aur **Enable** karein.
3. **IAM & Admin > Service Accounts > Create service account** (naam: `link-checker`), **Done** dabayein. Koi role nahi chahiye.
4. Bani hui service account kholein > **Keys > Add key > Create new key > JSON**. Ek `.json` file download hogi. Isko kisi ko na dein.
5. Service account ka email copy karein (`...@...iam.gserviceaccount.com`). Google Sheet kholein > **Share** > ye email **Editor** ki tarah add karein.

### B. GitHub
1. GitHub par **New repository** banayein, naam `seo-link-checker`, **Private** rakhein.
2. Is folder ki saari files upload karein. `.github/workflows/link-check.yml` apne folder path ke saath upload honi chahiye.
3. Repo mein **Settings > Secrets and variables > Actions > New repository secret** se 2 secrets banayein:
   - `SHEET_ID` = Sheet ke URL ka ID: `1RszmI685CebQ9L4k6kVWaJNwLfJK40Qzgmj70Agr5-k`
   - `GOOGLE_SERVICE_ACCOUNT_JSON` = downloaded `.json` file ka poora content paste karein
4. **Actions** tab > **Backlink link checker** > **Run workflow**, `force` ko tick karein aur **Run workflow** dabayein. 1 se 2 minute mein Sheet mein Last checked aur Auto check note bhar jayenge.

Iske baad ye roz 07:30 (Pakistan time) khud chalti rahegi.

## Agar masla aaye
- `Missing secret`: secret ka naam bilkul wahi hona chahiye jo upar likha hai.
- `SpreadsheetNotFound` ya permission error: Sheet service account ke email ke saath **Editor** ki tarah share nahi hui.
- `API has not been used`: Google Cloud mein Google Sheets API enable nahi hui. Agar phir bhi error aaye to Google Drive API bhi enable kar dein.
