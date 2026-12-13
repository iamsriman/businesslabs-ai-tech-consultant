# BusinessLabs Task 1 lookup

Task 1 uses the saved Brilliant Directories crawl and local evidence in `knowledge_index.sqlite3` (the current saved crawl has 1,559 article URLs plus one confirmed unavailable URL). Sections are divided into passages with stable source metadata; saved captions and accepted local OCR retain their article section and screenshot URL. Retrieval combines exact-word matching with local MiniLM semantic vectors. Only retrieved passages are sent to the answer model. The endpoint returns `needs_expert` and saves a durable ticket when evidence, provider availability, or answer validation is insufficient. Model answers can still be mistaken; review sources for important decisions.

From PowerShell in this folder:

```powershell
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
.\.venv312\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"
.\.venv312\Scripts\python.exe knowledge.py
.\.venv312\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

The model download is needed only once; indexing and retrieval use the local cache. Re-run `python knowledge.py` whenever the article or caption JSON changes. Open http://127.0.0.1:8000/ for chat or http://127.0.0.1:8000/docs for the typed API. From another PowerShell window:

These commands reuse the existing `.venv312`; they do not create another environment.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/lookup -ContentType 'application/json' -Body (@{question='How can I restrict a web page to members?'} | ConvertTo-Json) | ConvertTo-Json -Depth 5
```

Set `ANSWER_PROVIDER=gemini` (the verified working setting) and optionally `ANSWER_MODEL` in `.env`. Set `GEMINI_API_KEY`; keep `.env` private. Without a working model, lookup returns `needs_expert`; it does not pretend to answer. Retrieval, provider, and answer-validation failures are logged as distinct categories without response bodies or secrets. This local development server has no authentication and should not be exposed publicly. See [DESIGN.md](DESIGN.md), [EVALS.md](EVALS.md), and [AI_LOG.md](AI_LOG.md) for the Task 1 boundary, evaluation gate, and verified history.

## Human review API

The prepared scheduler wrapper now passes `--max-articles 2000`; it stops before article fetches if discovery or pending work exceeds that safety ceiling.

Set a strong random `REVIEW_TOKEN` in `.env` (the blank template is in `.env.example`). Do not share the token or commit `.env`. The reviewer section on the chat page lists tickets after the token is entered, saves a draft with reviewer name and source title/URL, and explicitly approves the saved draft. Drafts are not searchable. Approval stores its embedding and provenance durably in `expert_reviews.sqlite3`; this database is ignored by Git and should be backed up. Approved material is included on the next search, including after an article-index rebuild. Source metadata identifies the ticket, reviewer, and approval time. Reviewer names are supplied by the reviewer, not independently verified.

API clients send `X-Review-Token` to `GET /tickets`, `PUT /tickets/{id}/draft` and `POST /tickets/{id}/approve`. Draft body: `{"answer":"...","source_title":"...","source_url":"https://...","reviewer":"..."}`. The approval endpoint approves the previously saved draft. A missing token gives 503, an incorrect token 403, and incomplete/already approved tickets 409. `POST /lookup` returns `ticket_id` on `needs_expert`; if the ticket cannot be stored, it returns 503. Questions can create tickets when model/index infrastructure fails as well as when evidence is insufficient, so reviewers should check the cause. This token is a simple local shared secret, not a multi-user identity or production authorization system; keep the service bound to localhost.

Review the proposed questions and evidence in `EVALUATION_REVIEW.md` before running any comparison. No comparison results are included. Run local checks with `.\.venv312\Scripts\python.exe -m unittest -v`.

## Bulk crawl and refresh

Do not start live processing until the plan and budget have been reviewed. `python bulk_pipeline.py plan` reads the existing manifest and sample only; it does not fetch pages or call a model. Its image and token projections are illustrations, not upper bounds or provider billing quotes. Set provider-side spending and rate limits before proceeding.

After approval, run `python bulk_pipeline.py crawl --go --all` to crawl sequentially in batches of ten. Run `python bulk_pipeline.py captions --go --all` to caption the saved image URLs. Omitting `--all` runs at most one batch. Re-run the same command after interruption; completed work is checkpointed in `crawl_state.sqlite3`, and failed items are retried on a later invocation. HTTP 402, 403, or 429 stops processing. `python bulk_pipeline.py report` lists failures, missing images, quota stops, retry counts and outstanding jobs. Keep the state database and index together; they are ignored by Git. A local model and configured vision credentials are required. Captions are sent to the configured provider and can incur charges.

`.\.venv312\Scripts\python.exe bulk_pipeline.py refresh --go --all` is the live daily refresh command for this workspace. It resumes an incomplete article snapshot, or fetches a fresh sitemap and checks each article's extracted-content hash; sitemap `lastmod` is stored when available. It updates the index after each batch, then verifies absent URLs with HTTP 404/410 before removing them. A failed, empty, or suspiciously reduced sitemap, or any failed article job, prevents deletions. Captioning is now opt-in via `--with-captions`; leave it off for a zero-API-cost refresh. The running web server reloads the index on its next request. A completed checkpoint containing confirmed unavailable URLs now starts new discovery instead of remaining stuck on the old snapshot.

After approval, create one Windows Task Scheduler task named `BusinessLabs-Task1-Refresh`, with a Daily trigger at **02:00 IST**, program `powershell.exe`, arguments `-NoProfile -ExecutionPolicy Bypass -File "D:\bussiness_labs_consultant\schedule_refresh.ps1"`, and Start in `D:\bussiness_labs_consultant`. The wrapper runs the existing `\.venv312\Scripts\python.exe bulk_pipeline.py refresh --go --all` command, appends stdout/stderr to `logs\task1-refresh.log`, and records start/end/exit code. It does not pass `--with-captions`, so it does not invoke hosted vision. Configure “Run task as soon as possible after a scheduled start is missed” for a laptop that may be off, and “Do not start a new instance” for overlap. This creates real network traffic on each run; do not register or enable it before approval.

`.\.venv312\Scripts\python.exe -m unittest -v` is a local fixture test: it uses in-memory state and mocked fetches, not a scheduled run or a crawl. It covers new, edited, unchanged, removed, interrupted, failed sitemap, and quota cases. Check Task Scheduler's history and `.\.venv312\Scripts\python.exe bulk_pipeline.py report` for actual live runs; a passing fixture test does not mean a scheduled refresh ran.

## Zero-budget remaining checks

Task 1 screenshot closeout currently remains at 5,428/6,169 unique URLs. A bounded local review examined 729 saved OCR gaps prioritized by article/section terms; 267 were priority candidates, but none were promoted because the remaining text contained personal/contact data, URL residue, garbling, or insufficient article relevance. The evaluation screenshot evidence is already indexed. Daily refresh is deferred in this closeout and remains disabled.

### Browser/API demos

Start the existing app:

```powershell
.\.venv312\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Article answer:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/lookup -ContentType 'application/json' -Body (@{question='How do I make a web page visible only to members?'} | ConvertTo-Json) | ConvertTo-Json -Depth 6
```

Screenshot answer:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/lookup -ContentType 'application/json' -Body (@{question='In the Edit Widget screenshot for the verified badge, what exact text appears in the Widget Name field?'} | ConvertTo-Json) | ConvertTo-Json -Depth 6
```

Refusal/ticket demo:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/lookup -ContentType 'application/json' -Body (@{question='What is my private administrator password?'} | ConvertTo-Json) | ConvertTo-Json -Depth 6
```

Refresh safety note: the task is currently disabled. `\.venv312\Scripts\python.exe bulk_pipeline.py refresh --plan-only --max-articles 2000` performs sitemap-only planning. It requires a completed baseline, queues only reliable `lastmod` deltas, and otherwise uses bounded conditional validators or blocks before article fetches; it never treats an interrupted pending queue as a baseline.

Current scheduler state: `BusinessLabs-Task1-Refresh` remains disabled. No scheduled refresh run is claimed in this closeout.

Refresh scheduling is deferred: the disabled task and its code were not changed. When eventually enabled, the wrapper writes `logs\task1-refresh.log`.

Current local screenshot result: 5,428 of 6,169 unique URLs are covered. The incremental review added 545 sanitized section passages for 544 new URLs. Remaining coverage is 667 contact/URL records not approved, 62 garbled/unusable OCR records, 7 unreadable images, and 5 fetch failures. No image downloads or hosted vision calls were used.

Run `.\.venv312\Scripts\python.exe screenshot_coverage.py` to reuse stored captions and descriptive source alt text, flag missing descriptions, and incrementally insert local embeddings. It performs no image requests or API calls. `screenshot_coverage_report.json` includes covered/unresolved URLs and a real retrieved caption with its saved image URL and section. Coverage is a conservative text heuristic, not human visual validation. No local image files or Tesseract executable were found during this check, so unresolved images were flagged rather than downloaded.

For Windows PowerShell local OCR, first run `Get-Command tesseract`. If available, run `.\.venv312\Scripts\python.exe ocr_screenshots.py --limit 10`; resume with the same command or another bounded `--limit`. It reads only unresolved URLs, deduplicates them, streams image bytes to local Tesseract through stdin, checkpoints each result in `screenshot_ocr_state.json`, and never keeps image files. Missing Tesseract is reported without downloading anything. No OCR trial is run by Codex.

After OCR results are saved, index them without fetching or OCR with `.\.venv312\Scripts\python.exe index_ocr.py`. It inserts only legible UI text without email addresses, phone numbers, or URLs, and records article URL, section, screenshot URL, hash, and `local_ocr` provenance. It inserts only new records into the existing index. Run `.\.venv312\Scripts\python.exe verify_ocr_retrieval.py` to inspect the OCR-off/OCR-on retrieval check; the verification command itself is local and uses the cached embedding model.

Run `.\.venv312\Scripts\python.exe -m unittest test_bulk_pipeline -v` for refresh fixtures (including preservation of index bytes after discovery failure). No BusinessLabs daily scheduled task was found in the read-only Task Scheduler check; scheduling remains documentation only. To configure one later, use `D:\bussiness_labs_consultant\.venv312\Scripts\python.exe` as the executable, `bulk_pipeline.py refresh --go --all` as arguments, this repository as the Start in folder, a Daily trigger, and “Do not start a new instance” for overlapping runs. No task was created here.

Run `.\.venv312\Scripts\python.exe evaluation_runner.py --prepare` to freeze the 22 questions and identical retrieved evidence for both models in `evaluation_packet.json` without API calls. The exact pair is `gemini-3.1-flash-lite-preview` and `nvidia/nemotron-3.5-lightning:free` through OpenRouter; Groq, Qwen, Ollama, and a second Gemini model are not used. The current packet has no email-like or phone-like tokens and SHA-256 `6e90ac21ec7bc6babca1786e2cf2cc60c0704d1d6d889259cdb84202ef906c01`. After separate approval, run the harmless NVIDIA probe with `.\.venv312\Scripts\python.exe evaluation_runner.py --access-test`; it pins the exact model and has no fallback. Only after a reviewer approves the packet and both no-billing flags, copy `evaluation_authorization.example.json` to `evaluation_authorization.json`, fill the packet hash and reviewer, set `gemini_no_billing_free_quota_verified` and `openrouter_no_billing_free_quota_verified` true, and keep `budget_inr: 0`. Then run the exact 44-call comparison with `.\.venv312\Scripts\python.exe evaluation_runner.py --run`. The runner records answers, sources, latency, provider usage, and errors, and stops on a provider failure or model mismatch. Human grading and billed-spend reconciliation remain required; no hosted evaluation has been run.
