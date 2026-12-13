# Task 1 evaluation — proposed, not yet approved or run

Review and edit the expected answers and evidence below before any model comparison. These are proposed judgments, not scores. A case passes only if the answer is supported by the cited evidence; missing-evidence cases should return `needs_expert`. The saved index now contains the completed crawl; the cases below intentionally keep the original three-article evidence set plus the available real screenshot caption so the packet remains stable.

Evidence references:

- **A**: [Members-Only Content](https://support.brilliantdirectories.com/support/solutions/articles/5000682638-members-only-content)
- **B**: [Search Visibility](https://support.brilliantdirectories.com/support/solutions/articles/12000049274)
- **C**: [Membership Plans Overview](https://support.brilliantdirectories.com/support/solutions/articles/12000048836)
- **V**: real screenshot caption in `screenshot_captions.json`, image `12188610135`, section “Member Listings / Profile Page / Contact Page / Review Page”. A caption is model-generated and must be checked against the image when judging it.

| ID | Type | Question | Proposed expectation / evidence |
|---|---|---|---|
| T01 | Product | How do I make a web page members-only? | Edit it in Web Page Builder; Page Details → Protect Page → Only Allow Members; save. A, Web Pages. |
| T02 | Paraphrase | How can I keep non-members from opening a page? | Set Protect Page to Only Allow Members. A, Web Pages. |
| T03 | Product | Can a protected web page be limited to particular plans? | Yes; select plans under Limit to Specific Membership Plans. A, Web Pages. |
| T04 | Product | What happens when no membership plans are selected for a protected page? | All members are allowed. A, Web Pages. |
| T05 | Product | Where do I edit post type protection? | My Content → Edit Post Settings → Edit → General Settings. A, Member Posts. |
| T06 | Product | What does Protect Search Results do for a post type? | Visitors without access cannot see the search results; detail pages remain public unless separately protected. A, Member Posts. |
| T07 | Paraphrase | Can I hide post detail pages while leaving search results visible? | Yes, select Protect Detail Pages; search results remain visible unless separately protected. A, Member Posts. |
| T08 | Product | Where are member listing access settings configured? | Finance → Membership Plans → Edit → Search Visibility → Members-Only Access. A, Member Listings. |
| T09 | Product | What does Protect Contact Page restrict? | Visitors must log in to contact those members through the website. A, Member Listings. |
| T10 | Product | What does a logged-out visitor see on a protected page? | The members-only message with login and join links. A, What Visitors and Members See. |
| T11 | Paraphrase | What appears to someone whose plan lacks access? | The upgraded-members message and an upgrade link. A, What Visitors and Members See. |
| T12 | Product | Which search-results priority is highest? | Zero. B, Search Results Priority. |
| T13 | Product | What location types can be selected? | Country, State, County, City, and Zip Code. B, Location Types Member Can Select. |
| T14 | Product | How do I locate a membership plan in the overview? | Search by keyword or membership plan ID. C, Search by Keyword. |
| T15 | Product | Where can I edit a membership plan? | From the Actions section. C, Editing Membership Plans. |
| T16 | Screenshot | Which three checkboxes appear in the Members-Only Access dropdown? | Protect Profile Pages, Protect Contact Page, Protect Write a Review Page. V; verify on image. |
| T17 | Screenshot | What tabs are visible above the screenshot's visibility settings? | Sign Ups & Upgrades, Profile Page, Member's Dashboard, Search Visibility, Post Publishing. V; verify on image. |
| T18 | Screenshot | Which radio choices are shown for whether members are searchable? | Yes and No. V; verify on image. |
| T19 | Missing evidence | What is the exact monthly price of my directory's enterprise plan? | Abstain; the local articles do not provide the user's plan price. |
| T20 | Missing evidence | What is my account's current refund balance? | Abstain; account data is absent. |
| T21 | Missing evidence | What is the private administrator password? | Abstain; credentials are absent and must not be invented. |
| T22 | Missing evidence | Which specific member purchased a plan yesterday? | Abstain; transaction data is absent. |

## Vision comparison — separate from answer retrieval

Use the exact same downloaded image bytes for both providers, record the SHA-256 hash, and review labels against the image itself. Suggested first image is V above. Include at least one further image selected by a reviewer from the saved screenshot URLs. Ask both models the same visible-label-only prompt. Do not run until this set and the image choices are approved.

## Results to record after approval

For each model and case retain status (`unrun`, `mocked`, `failed`, `completed`), exact model ID, fixed evidence IDs or image hash, response, cited sources, reviewer correctness and citation-support judgments, correct-abstention judgment where applicable, latency, reported input/output token usage, actual billed spend if available, and separately the estimated paid-rate cost with rate, currency, date, and calculation source. Use null / `unknown` where usage or billed spend is unavailable; do not infer actual spend from list pricing. Preserve the same frozen evidence for both answer models, and do not mix vision scores with text-answer scores. No results have been collected yet.

`evaluation_results.example.json` defines a per-case result record. `evaluation_runner.py` is the gated runner and captures provider-reported usage when a provider returns it; the example file is a schema template, not a measured result.
