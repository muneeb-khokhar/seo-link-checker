# SEO Link Checker (Phase 1: live / 404, Phase 2: indexing)

Ye script har din GitHub ke server par chalti hai (aapka computer off ho tab bhi) aur do kaam karti hai.

## Phase 1: Backlinks tab ka live / 404 check

Sirf wahi links dekhti hai jinko last check hue 7 din ya zyada ho gaye (ya jo kabhi check nahi hue).

| Page ka natija | Link status | Index status | Note column mein |
|---|---|---|---|
| Page khula aur aapki site ka link maujood | Live | (404 se wapas aaya ho aur Non-indexed ho to Pending) | "Link found." |
| Page 404 ya 410 | 404 | Non-indexed | "Page returned 404." |
| Site bot ko block kare (403) | badla nahi jata | badla nahi jata | "Check by hand" |
| Page khula par link nahi mila | badla nahi jata | badla nahi jata | "Check by hand" |
| Timeout ya site down (5xx) | badla nahi jata | badla nahi jata | "Will try again tomorrow" |

- `Rejected` wali rows skip hoti hain. URL khali ho to row skip hoti hai.
- Script apni pehchan ek aam browser (Chrome) jaisi bhejti hai. Agar site 403 de to page ka dusra host form (www. ke saath ya baghair) ek dafa try hota hai — wahan khul jaye to normal check hota hai.
- Phir bhi page na khule, ya page khule lekin link plain HTML mein confirm na ho (JavaScript se banta ho), to script page ko ek dafa **asal Chromium browser** (Playwright) mein khol kar dekhti hai. Browser mein link mil jaye to Live, warna note mein "Check by hand" hi rehta hai. Agar site browser ko bhi bot-check/captcha wala page dikhaye to script wahan ruk jati hai — challenge solve ya bypass nahi hota, row manual hi rehti hai. Kuch bari sites (masalan Medium) server ki IP dekh kar hi rok deti hain; aisi rows ka final faisla browser par haath se check karke hota hai.
- Naye columns khud ban jate hain: **Last checked**, **Auto check note**. Aapka koi data change nahi hota.

## Phase 2: Indexing check

Kin rows ko dekhti hai: Backlinks tab mein **Live** links, aur Blogs, Product Pages, Solution Pages, Case Studies mein **Published** rows, jinka Index status abhi **Indexed** nahi hai. Indexed hone ke baad us row ka index check band ho jata hai (live check weekly chalta rehta hai). 404 wali rows skip hoti hain.

Har tab mein 2 naye columns khud ban jate hain: **Last index check** aur **Auto index note**.

| Page kahan hai | Kya hota hai |
|---|---|
| Har site — apni ho ya kisi aur ki | Index status ka faisla hamesha insaan karta hai; script khud Index status kabhi nahi badalti. Script har 7 din **Last index check** ki date lagati hai aur "Auto index note" mein click wala link **"Check on Google (site:)"** rakhti hai. Aap click karein, agar page result mein dikhe to Index status ko **Indexed** kar dein. Indexed hone ke baad agli run mein link khud hat jata hai. Apni sites ke pages ka asal index status Search Console ke andar sab se sahi dikhta hai — wahan dekh kar button lagayein. |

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
3. Repo mein **Settings > Secrets and variables > Actions > New repository secret** se 2 secrets banayein:
   - `SHEET_ID` = Sheet ke URL ka ID
   - `GOOGLE_SERVICE_ACCOUNT_JSON` = downloaded `.json` file ka poora content
4. **Actions** tab > **Backlink link checker** > **Run workflow**, `force` tick karein aur chalayein.

### C. Phase 2 ke liye
Kuch nahi chahiye. Phase 2 ab Search Console API istemal nahi karti — har site (apni bhi) manual check par hai, jaisa upar table mein likha hai. Google Cloud mein Search Console API enable karna ya service account ko Search Console mein add karna zaroori nahi.

## Agar masla aaye
- `Missing secret`: secret ka naam bilkul wahi hona chahiye jo upar likha hai.
- `SpreadsheetNotFound` ya permission error: Sheet service account ke email ke saath **Editor** ki tarah share nahi hui.
- `API has not been used`: Google Cloud mein Google Sheets API enable nahi hui.
- Phase 2 error ke saath run lal (red) ho: phase 1 ka kaam phir bhi save ho chuka hota hai. Error ka message run ke log mein hota hai.

## Dry run (bina kuch badle test)
GitHub par **Actions > Backlink link checker > Run workflow** mein `dry_run` tick karke chalayein: script poori check karegi, log mein batayegi ke kya kya badalna tha, lekin sheet mein kuch write nahi karegi. Local par: `python check_links.py --dry-run`.
