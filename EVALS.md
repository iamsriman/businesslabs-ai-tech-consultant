# Task 1 evaluation status

The frozen packet contains 22 reviewed cases: 12 product, 3 paraphrase, 3 screenshot, and 4 missing-evidence refusal cases. Packet SHA-256: `6e90ac21ec7bc6babca1786e2cf2cc60c0704d1d6d889259cdb84202ef906c01`. All 22 remain `unrun`.

Comparison status: **PENDING**. The evaluation pair is exactly:

- Gemini: `gemini-3.1-flash-lite-preview`
- OpenRouter: `nvidia/nemotron-3.5-lightning:free`

The runner plans 44 calls (22 per model), uses the same frozen questions and retrieved evidence, pins the exact model IDs, has no provider/model fallback, and stops on a provider failure or model mismatch. Groq, Qwen, Ollama, and a second Gemini model are not used. The live chatbot remains `ANSWER_PROVIDER=gemini`.

One approved NVIDIA access attempt was made; no 44-call evaluation was made. The request reached OpenRouter without an HTTP error, but the returned message content was `null` and the probe crashed before recording the numeric HTTP status, returned model ID, or provider cost. Those fields are therefore **unverified**, not zero. No retry was made without further approval. `evaluation_authorization.json` remains absent.

The runner reads `GEMINI_API_KEY` and `OPENROUTER_API_KEY` from local `.env`; values are never printed or written to results.

Local packet safety checks passed: no email-like or phone-like tokens were found, all evidence is from the existing public article/index records, and the packet hash is unchanged. The exact one-call probe is:

```powershell
.\.venv312\Scripts\python.exe evaluation_runner.py --access-test
```

It must report `nvidia/nemotron-3.5-lightning:free` as the returned model. Before running it, approval is required. Before the 44-call run, create the authorization file yourself from the example with the reviewed packet hash, reviewer, `budget_inr: 0`, and both flags true:

```json
{
  "gemini_no_billing_free_quota_verified": true,
  "openrouter_no_billing_free_quota_verified": true
}
```

Then run:

```powershell
.\.venv312\Scripts\python.exe evaluation_runner.py --run
```

The runner records each answer, retrieved evidence IDs, sources returned by the model, latency, provider-reported usage, errors, actual billed spend, and estimated paid-rate cost. Human grading must fill correctness, citation support, and refusal scores; missing data is not converted to zero.

Screenshot evidence remains conservative at 5,428 / 6,169 unique URLs covered, with 741 unresolved (667 contact/URL records not approved, 62 garbled/unusable, 7 unreadable, and 5 failed). No image or hosted vision work was done here.

Daily refresh is **DEFERRED**. The scheduler and refresh code were not changed or enabled.
