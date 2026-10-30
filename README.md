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
- Naye columns khud ban jate hain: **Last checked**, **Auto check note**. Aapka koi data change nahi hota.

## Phase 2: Indexing check

Kin rows ko dekhti hai: Backlinks tab mein **Live** links, aur Blogs, Product Pages, Solution Pages, Case Studies mein **Published** rows, jinka Index status abhi **Indexed** nahi hai. Indexed hone ke baad us row ka index check band ho jata hai (live check weekly chalta rehta hai). 404 wali rows skip hoti hain.

Har tab mein 2 naye columns khud ban jate hain: **Last index check** aur **Auto index note**.

| Page kahan hai | Kya hota hai |
|---|---|
| Aapki apni site (Search Console mein service account ko access hai) | Google Search Console API (free) se check hota hai, har 7 din tab tak jab tak Indexed na ho. Indexed ho to Index status = **Indexed**. Abhi nahi to **Non-indexed** aur wajah "Auto index note" mein. |
| Kisi aur ki site (Medium, guest post ...) | Google free mein ye nahi batata. "Auto index note" mein ek click wala link **"Check on Google (site:)"** aata hai. Aap click karein, agar page result mein dikhe to Index status ko **Indexed** kar dein. Agli run mein link khud hat jata hai. |
| Aapki site, lekin access nahi diya | Note mein "Check on Google (site:) \| no Search Console access yet" aata hai. Access de dein to agli run mein khud automatic ho jata hai. |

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

### C. Phase 2 ke liye (apni sites ka automatic index check)
1. Google Cloud (project `seo-bot`) mein **APIs & Services > Library** > `Google Search Console API` > **Enable**.
2. https://search.google.com/search-console par jayein, apni site chunein > **Settings > Users and permissions > Add user**. Service account ka email daalein, permission **Restricted** rakhein (agar 403 error aaye to **Full** karein). Ye har site ke liye karna hai. Sirf site ka **Owner** user add kar sakta hai.
3. Workflow dobara chalayein (`force` ke saath).

Jin sites ka access nahi milta, un ke liye "Check on Google" wala link kaam aata rahega.

## Agar masla aaye
- `Missing secret`: secret ka naam bilkul wahi hona chahiye jo upar likha hai.
- `SpreadsheetNotFound` ya permission error: Sheet service account ke email ke saath **Editor** ki tarah share nahi hui.
- `API has not been used`: Google Cloud mein wo API enable nahi hui (Sheets ya Search Console).
- Note mein "no Search Console access yet": step C2 baaqi hai ya service account ko us site par add nahi kiya.
- Phase 2 error ke saath run lal (red) ho: phase 1 ka kaam phir bhi save ho chuka hota hai. Error ka message run ke log mein hota hai.
