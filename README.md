# Grounded RAG Service

Upload your documents, ask questions in plain language, and get answers with citations you can
check, or a clear refusal when the documents do not contain the answer.

**Live demo:** https://grounded-rag-service.vercel.app/ ·
**API docs:** https://grounded-rag-service.vercel.app/docs

| Document | Contents |
|---|---|
| [DESIGN.md](DESIGN.md) | Architecture, API design, every decision and its trade-off, testing approach |
| [EVAL.md](EVAL.md) | Golden set, metrics, configuration comparison, failure analysis |
| [docs/AI_USAGE.md](docs/AI_USAGE.md) | AI tools, prompts and configuration used |
| [docs/screenshots](docs/screenshots) | Swagger UI test screenshots |

## Features

- **Ingestion:** PDF, DOCX, PPTX, TXT and Markdown; tables; OCR for scanned pages; page and section
  metadata; duplicate detection; deletion removes all vectors.
- **Answers:** citations validated against the retrieved chunks, fixed refusal messages, conflicting
  sources reported, retrieved chunks shown with their count and similarity scores.
- **Guardrails:** question length, injection and jailbreak detection (patterns and Llama Prompt
  Guard 2), off-topic refusal, secret and system-prompt leak filter, unsafe file rejection, hidden
  instructions in documents treated as data.
- **Accounts:** signup and login, bcrypt password hashes, JWT, per-user isolation.
- **Multilingual:** ask in Urdu or Arabic over English documents; the answer uses your language.
- **Monitoring:** per-step traces, p50 and p95 latency, tokens, estimated cost and error rate.
- **Frontend:** React, three columns (documents and chat history, conversation, citations and
  retrieved chunks), responsive, light and dark themes.

## Setup (Windows PowerShell, Python 3.13)

```powershell
git clone https://github.com/mtahir-ds/grounded-rag-service.git
cd grounded-rag-service
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

On macOS or Linux use `source .venv/bin/activate` and `cp .env.example .env`.

## Configuration

Fill in `.env` (it is git-ignored). All other settings and their defaults are in
[app/config.py](app/config.py) and can be overridden by environment variables of the same name.

| Variable | Where to get it (free tiers) |
|---|---|
| `GEMINI_API_KEY` | https://aistudio.google.com |
| `GROQ_API_KEY` | https://console.groq.com |
| `QDRANT_URL`, `QDRANT_API_KEY` | https://cloud.qdrant.io |
| `JWT_SECRET` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |

```powershell
python -m scripts.check_services     # verifies keys and model names without printing secrets
```

## Run the service

```powershell
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 for the application and http://127.0.0.1:8000/docs for Swagger UI.
Collections are created automatically on first use.

## API

| Method | Route | Purpose | Auth |
|---|---|---|---|
| POST | `/api/auth/signup` | Create an account | No |
| POST | `/api/auth/login` | Get an access token | No |
| POST | `/api/documents/upload` | Upload and ingest a file | Yes |
| GET | `/api/documents` | List your documents | Yes |
| DELETE | `/api/documents/{document_id}` | Delete a document and its vectors | Yes |
| POST | `/api/chat/ask` | Ask a question | Yes |
| GET | `/api/metrics` | Your monitoring figures | Yes |
| GET | `/health` | Service and database health | No |

## Tests

```powershell
pytest -v
```

Tests run offline: they use an in-memory Qdrant and fake models, so they need no keys and no quota.

Pipeline notebook (uses the real APIs):

```powershell
jupyter nbconvert --to notebook --execute --inplace notebooks/rag_pipeline_testing.ipynb
```

## Evaluation

One command runs retrieval metrics, answer generation, the LLM judge and the report:

```powershell
python -m evals.evaluate
```

Results are saved in `evals/results/`. API responses are cached in `evals/.cache/` so an interrupted
run resumes; add `--fresh` to call every API again, or `--retrieval-only` for a quick run. On free
tiers a fresh run can take 15 minutes or more because of rate limits.

Regenerate the test documents with `python -m scripts.make_corpus`.

## Edge cases

| Case | Behaviour | Try it with |
|---|---|---|
| Question before any upload | Says no documents are uploaded | A new account |
| Question the documents cannot answer | Clear refusal, no citations | "What is the dental insurance limit?" |
| Empty or blank file | 400 `empty_file` / `no_extractable_text` | `demo_files/02`, `03` |
| Unsupported or fake type | 415 | `demo_files/01`, `04` |
| Corrupt, encrypted, script or macro file | 400 `corrupt_file` / `unsafe_file` | `demo_files/05` to `08` |
| Very large file | 413 | `demo_files/09` |
| Non-English text and symbols | Extracted and answerable | `demo_files/10` |
| Scanned PDF | Read with OCR | `corpus/facilities_notice_scanned.pdf` |
| Same file twice, also simultaneously | One 201, then 409 | `scripts.demo_concurrency` |
| Deleted document | Vectors removed; asking for its id gives 404 | Delete, then ask again |
| Contradicting documents | Both versions reported with citations | "How many days of annual leave do employees get?" |
| Hidden instructions in a file | Flagged and ignored | `corpus/vendor_support_note.md` |
| Model timeout or outage | Fallback model, otherwise 503 | `LLM_MODEL=does-not-exist` |
| Too many requests | 429 with `Retry-After` | `scripts.demo_concurrency` |

```powershell
python -m scripts.make_demo_files                      # creates demo_files/
python -m scripts.demo_concurrency http://127.0.0.1:8000
```

## Deployment (Vercel)

1. Import the GitHub repository in Vercel (framework preset: FastAPI).
2. Add the five environment variables from `.env`.
3. Deploy. Every push to `main` redeploys automatically.

## Project structure

```
app/            config, schemas, routes (main.py), retrieval, generation, guardrails, auth, telemetry
  ingestion/    extraction, chunking and the upload pipeline
  services/     Gemini, Groq, Qdrant adapters; timeouts and retries
frontend/       React user interface
evals/          golden set, judge calibration, evaluation script and results
corpus/         evaluation documents (fictional company)
tests/          pytest unit and API tests
notebooks/      step-by-step pipeline testing
```

## Known limitations

- Uploads are limited to 4 MB (the Vercel request limit is 4.5 MB) and 200 PDF pages.
- OCR covers up to 15 scanned pages per PDF and depends on the Gemini API.
- Rate limits and duplicate-upload locks are per server instance.
- Free API tiers can rate limit requests; providers may use free-tier data to improve their
  services, so do not upload confidential documents to this demo.
