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
