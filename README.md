# BusinessLabs sample lookup

This indexes only the three articles in `brilliant_directories_articles.json` and non-mock captions in `screenshot_captions.json`. Sections are divided into passages and stored with source metadata and local MiniLM vectors in `knowledge_index.sqlite3`. Retrieval combines semantic similarity and word matching; selected passages are sent to the answer model. The endpoint returns `needs_expert` when it cannot produce a supported answer. Model answers can still be mistaken; review sources for important decisions.

From PowerShell in this folder:

```powershell
python -m pip install -r requirements.txt
python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"
python knowledge.py
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

The model download is needed only once; indexing and retrieval use the local cache. Re-run `python knowledge.py` whenever the article or caption JSON changes. Open http://127.0.0.1:8000/ for chat or http://127.0.0.1:8000/docs for the typed API. From another PowerShell window:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/lookup -ContentType 'application/json' -Body (@{question='How can I restrict a web page to members?'} | ConvertTo-Json) | ConvertTo-Json -Depth 5
```

Set `ANSWER_PROVIDER` (`gemini` or `groq`) and optionally `ANSWER_MODEL` in `.env`; leave them blank to use the configured vision provider and its default model. Set the corresponding `GEMINI_API_KEY` or `GROQ_API_KEY`. Without a working model, lookup returns `needs_expert`; it does not pretend to answer. Keep `.env` private. This local development server has no authentication and should not be exposed publicly.

Run checks with `python -m unittest -v`.

## Bulk crawl and refresh

Do not start live processing until the plan and budget have been reviewed. `python bulk_pipeline.py plan` reads the existing manifest and sample only; it does not fetch pages or call a model. Its image and token projections are illustrations, not upper bounds or provider billing quotes. Set provider-side spending and rate limits before proceeding.

After approval, run `python bulk_pipeline.py crawl --go --all` to crawl sequentially in batches of ten. Run `python bulk_pipeline.py captions --go --all` to caption the saved image URLs. Omitting `--all` runs at most one batch. Re-run the same command after interruption; completed work is checkpointed in `crawl_state.sqlite3`, and failed items are retried on a later invocation. HTTP 402, 403, or 429 stops processing. `python bulk_pipeline.py report` lists failures, missing images, quota stops, retry counts and outstanding jobs. Keep the state database and index together; they are ignored by Git. A local model and configured vision credentials are required. Captions are sent to the configured provider and can incur charges.

`python bulk_pipeline.py refresh --go --all` is the live daily refresh command. It resumes an incomplete article snapshot, or fetches a fresh sitemap and checks each article's extracted-content hash; sitemap `lastmod` is stored when available. It updates the index after each batch, then verifies absent URLs with HTTP 404/410 before removing them. A failed, empty, or suspiciously reduced sitemap, or any failed article job, prevents deletions. Image URLs are revisited on refresh and unchanged image hashes reuse captions. A failure may need a later `captions` run; inspect the report. The running web server reloads the index on its next request.

After approval, to schedule daily on Windows, create a Task Scheduler task with a Daily trigger and action: program `powershell.exe`, arguments `-NoProfile -Command "Set-Location -LiteralPath 'D:\bussiness_labs_consultant'; python bulk_pipeline.py refresh --go --all"`. Set the task's working account to one with access to this folder, Python, the local model cache, and `.env`; capture task output externally if desired. This creates real network and model traffic on every scheduled run. Do not create or enable the task before approval.

`python -m unittest -v` is a local fixture test: it uses in-memory state and mocked fetches, not a scheduled run or a crawl. It covers new, edited, unchanged, removed, interrupted, failed sitemap, and quota cases. Check Task Scheduler's history and `python bulk_pipeline.py report` for actual live runs; a passing fixture test does not mean a scheduled refresh ran.
