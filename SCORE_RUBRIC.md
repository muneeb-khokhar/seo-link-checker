# Content Score rubric — Backlinks "Score" (K) and "Score detail" (Q)

The score judges the published article behind one backlink row: how
original, complete, substantial and clean it is. It is a content-health
floor, not a ranking prediction. Both checker systems (the script and
the browser extension) compute the SAME score from this spec: same
components, same bands, same detail sentences. Any change here must be
mirrored in both implementations in the same change.

## Scope and timing

- Only article-like Types are scored: **Blog Submission,
  Guest Posting, Web 2.0, Press Release, Podcast, Google Stack**.
  Every other Type is never scored.
- A row is scored only when its own check in the same run actually
  read the article's content: a plain fetch that answered 200, a
  browser render, a reader-service copy, or a second look that
  reached the page. No extra page fetch is ever made for scoring.
- A row whose verdict is "gone" (404), or whose page no method could
  see (manual / retry), is never scored. Comment-text rows (the
  Target cell holds pasted comment text instead of a URL) are never
  scored, whatever their Type: there is no target page and no single
  article page to judge.
- A row is re-scored whenever its content is freshly read. If the
  computed Score and Score detail are identical to what the sheet
  already holds, nothing is written.
- Writes go through the header-based column lookup, never fixed
  letters: "Score" takes a NUMBER (an integer 0–100), "Score detail"
  takes the text. The owner's own "Notes" column is never touched.

## Main-text extraction

From the HTML the check already holds:

1. Page facts are read from the page as served: the `<title>` text,
   the meta description, and the number of `<h1>` elements.
2. Target-link anchors are collected from the whole page, the same
   anchors the link check itself accepts (same host AND same path as
   the sheet's target page; redirect wrappers unwrapped).
3. The main container is the `<article>`, `<main>` or content-named
   element (`article-content`, `post-content`, `entry-content`,
   `post-body`, `article-body`, `content-body`, `story-body` in its
   id/class) holding the most words (at least 40), else the `<body>`.
   Headings for the brief component are the headings inside that
   container, collected before boilerplate is stripped.
4. Boilerplate is then removed inside the container: `nav`, `footer`,
   `aside`, `form`, `script`, `style`, `noscript`, `iframe`,
   `button`, `select`, `textarea` — plus `header` only when the
   container is the `<body>` fallback (inside an article element the
   header is the article's own title block and stays).
5. The main text is the container's remaining text, whitespace
   single-spaced. Word count = whitespace-split tokens containing at
   least one letter or digit. Sentences = segments split on `. ! ?`
   that contain at least one word; average sentence length = word
   count / sentence count. Outbound links, images and lists are
   counted inside the stripped container.

From a reader-service copy (plain Markdown text, when no HTML could
be obtained): the title comes from the leading `Title:` line,
headings from `#` lines, links and images from the Markdown syntax,
and the main text is the copy with that syntax removed. The meta
description cannot be seen in a copy: that sub-check scores 0 and
the detail says it could not be checked.

## Components (100 points)

Each component's points are rounded to the nearest whole number,
halves rounded up; the Score is the sum of the five rounded
components, clamped to 0–100.

### 1. Uniqueness — 25 points

The article's main text is compared with the corpus of OTHER
article rows read in the SAME RUN. This is a stateless v1 limit: an
article is only ever compared with articles read in the same run,
never with a stored archive.

Primary measure: embedding cosine (all-MiniLM-L6-v2) between the two
main texts; a row's similarity is the MAXIMUM over the corpus. Points
are piecewise-linear through these anchors:

| cosine | >= 0.95 | 0.80 | 0.65 | 0.50 | <= 0.50 |
| points | 0 | 5 | 15 | 25 | 25 |

So a near-duplicate (cosine >= 0.80) earns 0–5 points, and a clearly
different article (cosine < 0.50) earns the full 25. (Bench anchors:
a reworded duplicate measured 0.894; a same-topic article with a
different angle measured 0.506.)

Fallback, when embeddings are unavailable in the run (or for one
text): word containment — the share of the shorter text's distinct
normalized words that also appear in the other text. Word overlap
runs on a lower scale than cosine, so it has its own anchors:

| containment | >= 0.90 | 0.75 | 0.55 | 0.40 | <= 0.40 |
| points | 0 | 5 | 15 | 25 | 25 |

A row's similarity is the maximum over its pairs; the method named
in the detail is the method of the pair that produced that maximum.
When the corpus is empty (the only article read in the run), the
component scores the full 25 and the detail says there was nothing
to compare it with.

### 2. Brief completeness — 25 points

The topic is the sheet's Keyword / anchor, normalized. When the
anchor is a bare URL or domain, the topic is derived from the target
page's path slug instead (dashes and underscores become spaces,
pure numbers dropped). When no topic can be derived, the three
topic sub-checks score 0 and the detail says the topic coverage
could not be judged.

A topic "appears" in a field when the normalized phrase is a
substring of the field's normalized text, or — for phrases of 3+
words — at least 60% of its words appear in the field; for phrases
of 1–2 words, all of its words must appear.

- Topic in the page title or in an H1: 8
- Topic in at least one heading: 5
- Topic in the opening (the first 120 words of the main text): 5
- Heading structure: 3+ headings: 7; 2 headings: 4; 1 heading: 2;
  0 headings: 0
- Keyword stuffing deduction: exact-phrase occurrences in the main
  text above 1.5 per 100 words deduct 5; above 3.0 per 100 words
  deduct 10 (not cumulative). The component is floored at 0.

### 3. Links in the article — 20 points

- The target link is present on the page (the check's own matcher):
  10. Absent: 0, and no other sub-check in this component applies.
- Anchor quality of the FIRST target anchor in document order:
  - natural / varied anchor text: 6
  - the bare web address (naked URL): 4
  - the exact keyword as the anchor: 3
  - a generic anchor ("click here", "here", "read more", "learn
    more", "this page", "this site", "link", "website", "visit",
    "more", or no anchor text at all): 2
- Repetition deduction: target anchors sharing the judged anchor's
  normalized text — 3 of them deduct 1; 4 or more deduct 3.
- Outbound sanity: links inside the main container to hosts other
  than the page's own host and the target's host (anchor links,
  mailto/tel and javascript links excluded): up to 15: 4; 16–30: 3;
  31–50: 1; more than 50: 0.

### 4. Substance — 20 points

- Word count of the main text: 14 points, piecewise-linear through
  (0 words, 0), (300, 5), (600, 10), (900, 13), (1200, 14); 1200+
  words stay at 14.
- Readability proxy, average sentence length: 3 points — 10–22
  words: 3; 7–9.9 or 22.1–28: 2; 5–6.9 or 28.1–35: 1; anything
  else: 0. Fewer than 3 sentences scores 0 (too little to judge).
- Concrete specifics: 3 points — evidence = digit tokens in the
  main text, plus 3 when a list (ul/ol) with 3+ items exists in the
  container. Evidence 3+: 3 points; 1–2: 1 point; 0: 0.

### 5. Page hygiene — 10 points

- Title tag: present and 10–70 characters: 3; present outside that
  band: 1; missing: 0.
- Meta description: present and 40+ characters: 3; present but
  shorter: 1; missing (or unseeable in a reader copy): 0.
- Exactly one H1 on the page: 2; zero or several: 0.
- Images in the main container: no images: 2; more than half carry
  non-empty alt text: 2; at least one but at most half: 1; images
  exist and none carries alt text: 0.

## Score detail sentences

One sentence per component, in the order Uniqueness, Brief, Links,
Substance, Hygiene, joined with spaces. Every component's sentence
is always present — a finding is never dropped to save space.
`{n}` is a whole number; similarities are printed with two
decimals; a quoted anchor is cut at 60 characters.

Uniqueness:
- No corpus: `Uniqueness: the only article checked in this run, so there was nothing to compare it with.`
- Cosine < 0.50: `Uniqueness: clearly different from your other articles.`
- Cosine 0.50–0.65: `Uniqueness: some overlap with another of your articles (similarity {s}), but it is mostly different.`
- Cosine 0.65–0.80: `Uniqueness: quite close to another of your articles (similarity {s}); parts of it may repeat.`
- Cosine >= 0.80: `Uniqueness: very close to another article you published (similarity {s}); it may be counted as a duplicate.`
- Fallback (word overlap): the same bands on containment
  (< 0.40 / 0.40–0.55 / 0.55–0.75 / >= 0.75) with `(word overlap {s})`
  in place of `(similarity {s})`, and this trailer appended:
  ` Checked by word overlap because the matching model was unavailable.`

Brief:
- No topic: `Brief: no keyword is set in the sheet, so the topic coverage could not be judged.`
- Hits are listed from [the title, the opening, {n} heading(s)]:
  `Brief: the keyword is in the title, the opening and 4 headings.`
- Some misses: `Brief: the keyword is in 2 headings, but it is missing from the title and the opening.`
- All missed: `Brief: the keyword does not appear in the title, the opening or any heading.`
- Fewer than 3 headings, appended: ` The article has only {n} headings.` (or ` The article has no headings.`)
- Stuffing deducted, appended: ` The keyword is repeated too often ({k} times in {w} words).`

Links:
- Absent: `Links: your link is not on the page, so this part scores nothing until the link is added.`
- Natural: `Links: your link is present with a natural anchor ("{anchor}").`
- Exact keyword: `Links: your link is present, but the anchor is the exact keyword ("{anchor}"), which looks over-optimized.`
- Naked URL: `Links: your link is present as the bare web address.`
- Generic: `Links: your link is present, but the anchor ("{anchor}") does not say where it goes.` (with no anchor text: `Links: your link is present, but its anchor has no text, so it does not say where it goes.`)
- Repetition (3+ same anchors), appended: ` The same anchor is used {n} times.`
- Outbound above 15, appended: ` The article also carries {n} links to other sites.` — above 30: ` The article also carries {n} links to other sites, which is a lot.`

Substance:
- Under 300 words: `Substance: only {n} words, which is thin.`
- Otherwise: `Substance: {n} words` plus, when at least 3 sentences
  could be judged, a readability phrase for the average sentence
  length: `, easy to read.` (10–22) / `, in short, choppy
  sentences.` (7–9.9) / `, in very short, broken sentences.`
  (5–6.9) / `, in long sentences.` (22.1–28) / `, in very long
  sentences.` (28.1–35) / `, in extremely long sentences.` (over
  35) / no phrase at all (under 5 — the sentence simply ends `.`).
- No specifics (evidence 0), appended: ` It has no numbers or lists to make it concrete.`

Hygiene:
- Everything in place, with images: `Hygiene: title, description, one main heading and image alt text are all in place.`
- Everything in place, no images: `Hygiene: title, description and one main heading are in place; the article has no images.`
- Otherwise `Hygiene: ` + the applicable fragments, comma-joined
  with a final "and", in this order:
  - `the title is missing`
  - `the title is {n} characters (best is 10 to 70)`
  - `the description is missing`
  - `the description is short ({n} characters)`
  - `the description could not be checked from the plain-text copy`
  - `there is no main heading (H1)`
  - `there are {n} main headings (H1) instead of one`
  - `{k} of {m} images have no alt text`
