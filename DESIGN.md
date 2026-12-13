# BusinessLabs Task 1 design

Task 1 is a local, source-grounded knowledge service. The crawler starts from the Brilliant Directories sitemap manifest, fetches article pages sequentially, and stores each successful article in `crawl_state.sqlite3` with its URL, title, category, folder, section content, and instructional screenshot links. Freshdesk breadcrumbs preserve the category → folder → article relationship supplied by each article page. Confirmed HTTP 404/410 pages are stored as unavailable and are not indexed.

The retrieval index is `knowledge_index.sqlite3`. Each section becomes a stable-ID passage with article metadata. Saved captions and accepted local OCR are separate evidence kinds with screenshot URLs and hashes. The local MiniLM model supplies vectors; keyword matching is combined with semantic retrieval. Refresh updates changed/new passages, carries forward supplemental OCR/coverage evidence only for live article/image URLs, removes confirmed deleted article and image evidence, and leaves the existing index untouched when discovery fails or is incomplete.

`app.py` is the HTTP boundary for Tasks 2 and 3. Callers use `POST /lookup` with `{ "question": "..." }`; the response retains `answer`, `sources`, and `status` (`answered` or `needs_expert`) and may include `ticket_id`. Retrieval happens before the provider call. Provider failures are logged as provider failures and use the safe fallback without being described as missing evidence. Unsupported or invalidly cited answers also fall back. A fallback creates a durable expert ticket; drafts are private, and approval stores searchable answer text plus reviewer/source provenance.

`ANSWER_PROVIDER=gemini` is explicit in `.env` because an earlier automatic Groq selection returned HTTP 403. Keys remain private. The UI is a client of the same HTTP route and has no separate answer path.

The evaluation runner is isolated from the live provider. Its exact comparison pair is `gemini-3.1-flash-lite-preview` and `nvidia/nemotron-3.5-lightning:free` through OpenRouter. It sends the same frozen public evidence and instruction to both models, pins the exact NVIDIA model, rejects a different reported model, and has no fallback to Groq, Qwen, Ollama, or another Gemini model. A separate `--access-test` probe must be approved before the 44-call run; the existing authorization gate still requires the packet hash, reviewer, both no-billing flags, and `budget_inr: 0`.

Daily refresh is documented but not enabled:

```powershell
.\.venv312\Scripts\python.exe bulk_pipeline.py refresh --go --all
```

It uses the checkpoint, small sequential batches, backoff, and no image captioning unless `--with-captions` is explicitly supplied.

The prepared Windows wrapper is `schedule_refresh.ps1`. The task `BusinessLabs-Task1-Refresh` is registered at 02:00 IST, writing `logs/task1-refresh.log`. It passes a 2,000-URL safety ceiling and stops before article fetches if discovery or pending work exceeds it. Task Scheduler is configured to run as soon as possible after a missed start, allow battery starts, and ignore overlapping runs.

Refresh now requires an explicitly completed `refresh_baseline` and `refresh_baseline_articles` snapshot. It compares reliable sitemap `lastmod` values to queue only additions/edits, identifies removals for confirmation, and returns a bounded conditional-revalidation plan when validators exist. Missing baseline or unreliable metadata without validators blocks before article fetches. The registered task is currently disabled pending creation of a trustworthy baseline.

Saved OCR that passed local redaction, readability, and article/section relevance checks is inserted incrementally with stable IDs. The current URL-level screenshot coverage is 5,428 of 6,169; unresolved records remain excluded from retrieval.
