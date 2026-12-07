# Design

Numbers quoted here come from [EVAL.md](EVAL.md).

## 1. Architecture

```mermaid
flowchart LR
  UI[React UI] --> API[FastAPI routes]
  API --> AUTH[Auth and rate limit]
  API --> ING[Ingestion service]
  API --> ANS[Answer service]
  ING --> V[Upload checks] --> X[Extract and OCR] --> C[Chunk] --> E[Embed]
  E --> Q[(Qdrant: chunks, documents, users, traces)]
  ANS --> G[Question guardrails]
  ANS --> R[Retriever] --> Q
  ANS --> L[LLM chain] --> O[Output and citation checks]
  ANS --> T[Telemetry] --> Q
```

| Layer | Module | Responsibility |
|---|---|---|
| Settings | `app/config.py` | All constants; secrets from environment variables |
| Models | `app/schemas.py` | Pydantic request, response and storage models |
| Routes | `app/main.py` | HTTP only, each route calls one service |
| Wiring | `app/dependencies.py` | Builds services; tests inject offline replacements |
| Ingestion | `app/ingestion/` | Extraction, chunking, upload pipeline |
| Retrieval | `app/retrieval.py` | Query embedding, search, threshold, optional hybrid |
| Generation | `app/generation.py` | Prompt, citations, refusals |
| Guardrails | `app/guardrails.py` | Upload, input and output checks |
| Adapters | `app/services/` | Gemini, Groq, Qdrant, timeouts and retries |

**Upload flow:** validate name, size, type and safety → SHA-256 → reject duplicate (409) → extract
(OCR for scanned pages) → chunk → embed in batches → store vectors, then the registry entry. If a
write fails, the partial chunks are removed.

**Question flow:** authenticate and rate limit → validate length → injection patterns → in parallel,
Prompt Guard and retrieval → build numbered sources → LLM → leak check → citation check → response
with citations, retrieved chunks, scores, tokens and timings → trace stored.

## 2. Decisions

### Corpus

- **Chosen:** 8 synthetic documents in 5 file types about one fictional company.
- **Why:** facts are known exactly, nothing is confidential, and hard cases are planted on purpose:
  contradicting versions, tables, a scanned page, hidden injection, long unheaded text.
- **Rejected:** public documents (unknown licences, slower to label), personal files (privacy).
- **Trade-off:** cleaner and smaller than real corpora, so scores are optimistic.

### Text extraction

| Type | Library | Location metadata | Special handling |
|---|---|---|---|
| PDF | PyMuPDF | Page | Tables found and rendered as rows; repeated headers and footers removed; pages with images and no text are OCRed |
| DOCX | python-docx | Heading section | Body order kept, tables rendered as rows |
| PPTX | python-pptx | Slide and title | Tables and speaker notes |
| TXT, MD | Standard library | Markdown heading | UTF-8 with fallback; code fences respected |

- **OCR:** Gemini vision. I planned Tesseract, but Vercel cannot install system binaries. It reads
  non-English text too, at the cost of sending page images to the API and spending quota.
- **Rejected:** Tesseract (cannot deploy), cloud document services (cost), plain-text-only extraction
  (loses tables and scans).

### Chunking

- **Chosen:** LangChain `RecursiveCharacterTextSplitter`, 500 tokens with 80 overlap, applied inside
  each page, slide or section so citations stay precise. Tokens are estimated as 4 characters, which
  avoids a tokenizer download; for Urdu and Arabic the estimate is less accurate.
- **Why:** measured. 500/80 answered 100% correctly; 150/30 scored 0.956; 800/100 retrieved the same
  as 500/80 because most sections are shorter than the limit.
- **Rejected:** fixed-width splitting (cuts sentences), semantic chunking (extra embedding calls).
- **Trade-off:** 500 tokens uses about 36% more input tokens than 150 (1256 vs 920) for better answers.

### Embedding model

- **Chosen:** `gemini-embedding-2`, 1,536 dimensions, with its task prefixes for documents and queries.
- **Why:** multilingual (Urdu and Arabic questions over English text reached recall@5 of 1.0), free
  tier, no local model, configurable size.
- **Rejected:** local sentence-transformers (too large for serverless, cold starts), 3,072 dimensions
  (twice the storage), 768 dimensions (less headroom; not benchmarked). Groq offers no embeddings.
- **Trade-off:** network latency, quota and provider dependency. Changing the model means re-ingesting.

### Vector database

- **Chosen:** Qdrant Cloud free cluster. Cosine similarity, HNSW index (Qdrant default), keyword
  payload indexes on `owner_id` and `document_id`.
- **Metadata:** chunk id, document id, owner, file name, page, section, position, text, suspicious flag.
- **Why:** filtered search enforces user isolation inside the query; the same database holds the
  document registry, users and traces, so the serverless app keeps nothing on disk. The in-memory
  mode makes tests and evaluation run offline.
- **Rejected:** FAISS (no persistence or filtering server), ChromaDB (needs a persistent disk),
  Pinecone (less control, no local mode), a separate SQL database (another service to run).
- **Scaling:** larger cluster with shards and replicas, tenant-optimised indexes, scalar
  quantisation. For heavy account or analytics use, move users and traces to a relational database.

### Retrieval

- **Chosen:** dense search, top 5, threshold 0.55, optional document filter.
- **Why:** recall@5 was 1.0. Hybrid improved hit@1 but lowered recall@5, added 34% more context and,
  with small chunks, hurt cross-language ranking. It remains available (`RETRIEVAL_MODE=hybrid`).
- **Rejected:** cross-encoder reranker (another model or API for little gain at recall 1.0), higher
  threshold (answerable and unanswerable scores overlap).
- **Trade-off:** no reranker means paraphrases sometimes rank second.

### LLM

- **Chosen:** `gemini-3.5-flash-lite`, then `gemini-3.1-flash-lite`, then Groq `openai/gpt-oss-20b`.
- **Why:** the planned `gemini-3.8-flash` succeeded in 0 of 5 requests; Flash-Lite in 5 of 5 (median
  616 ms). A failing model is skipped for 60 seconds.
- **Quality:** correctness and faithfulness 1.0 on the golden set.
- **Latency:** p50 796 ms, p95 1088 ms for the model step.
- **Cost:** free tier. At estimated list prices of $0.30 and $2.50 per million input and output
  tokens, 1,256 in and 44 out is about **$0.0005 per question**.
- **Context window:** far larger than the roughly 1,300 tokens used per question.
- **Privacy:** question and retrieved passages are sent to the provider, and free-tier data may be
  used to improve services. For confidential data use a paid tier or a self-hosted model.
- **Rejected:** larger models (cost, quota), local models (hardware, cannot run on Vercel).

### Prompt design

[app/generation.py](app/generation.py) holds the prompt.

- Answer only from numbered sources and cite every factual sentence.
- Sources are delimited, escaped so text cannot close its block, and declared untrusted.
- JSON output with a status: `answered`, `not_found`, `off_topic` or `refused`.
- Report conflicting sources; state which part of a multi-part question is unsupported.
- Answer in the language of the question.
- The code does not trust the model: invalid citations are removed, an answer without a valid
  citation becomes a refusal, and refusal texts are fixed strings.
- **General knowledge is deliberately not used.** The brief allows it, but mixing it in would make
  claims unverifiable. With web search enabled the model may use search results instead, always
  cited and labelled as web content (see below).
- **Trade-off:** strictness can refuse questions that a looser prompt would answer.

### Agentic web search

When the documents cannot answer, the model may search the web. This is the only change in
behaviour from the submitted pipeline and it is off unless `TAVILY_API_KEY` is set.

- **Flow:** the retrieved passages (possibly none) and the question go to the model together with one
  tool, `web_search(query)`. The model either answers from the passages, calls the tool once and
  answers from the results, or says that neither source can answer. After a search, the next turn
  cannot call tools again, so cost and latency are bounded at two model turns and one search.
- **Why the LLM decides, not a rule:** a similarity threshold cannot tell "not covered" from
  "covered". In the evaluation, "What is the dental insurance limit?" retrieved three chunks scoring
  0.5552 to 0.5725, above the 0.55 threshold, although no document mentions dental cover, while
  answerable questions can score barely higher. Scores also differ by language and corpus, and a
  keyword list misses paraphrases. Only the model reads the passages next to the question, so it can
  see that they are on topic but do not contain the answer, or that only part of a question is
  covered. The assignment also requires the decision to be made through tool calling.
- **Tool choice, Tavily:** free tier (1,000 credits a month, no card), one HTTPS call, and structured
  results (title, URL, text) that I number, filter and show separately. Rejected: Groq's built-in
  browser search and Gemini's Google Search grounding, because the search happens inside the
  model, so the results cannot be numbered, filtered for injected instructions, or kept apart from
  document citations; scraping DuckDuckGo, which is unreliable from serverless IP addresses.
- **Separation:** document citations are `[1]`, web citations are `[W1]`. Web citations are
  validated like document ones, a web result cited as `[1]` is removed, an answer that uses the web
  starts with a fixed label written by the code, and the interface lists web results under their own
  heading beside the retrieved chunks.
- **Untrusted results:** the query is written from the question only. Results keep at most 1,200
  characters, must be `http(s)` pages, are de-duplicated, and are dropped if they contain
  instruction-like text. They are wrapped in blocks their text cannot close and declared data in the
  prompt. A failed search is reported as a warning and the model is told not to guess.
- **Models:** the same Gemini to Gemini to Groq chain, with provider-neutral messages so a fallback
  can continue a conversation that another model started. JSON mode cannot be combined with tools,
  so these turns ask for JSON in the prompt and parse it leniently.
- **Trade-offs:** the question text (as a search query) leaves the service; the decision is not
  deterministic, so it is measured in [EVAL.md](EVAL.md) rather than assumed; a searched answer costs
  one more model turn and the search call.

### Backend and frontend

- **FastAPI:** async, Pydantic validation, automatic OpenAPI. Rejected Flask (no built-in
  validation) and Django (more than needed).
- **React with htm, vendored locally:** component UI with no Node build, deployed with the API on one
  origin (no CORS), and a strict content security policy. Rejected Next.js or Vite (second build and
  deployment). Trade-off: no TypeScript or bundling.
- **Layout:** documents and chat history on the left, the conversation in the centre, and the
  selected answer's citations, retrieved chunks, count and scores on the right.
- **Chat history:** stored in the browser (`localStorage`, per user), so no conversation is kept on
  the server. Answers that used a deleted document are removed from it. Trade-off: history does not
  follow the user to another device, stays on that computer after logout, and each question is
  answered without earlier turns.
- **Vercel:** free, deploys from GitHub. Render did not load for me. Trade-offs: 4.5 MB request
  limit, cold starts, no system packages, per-instance memory.

## 3. API design

REST resources under `/api`, JSON everywhere except the multipart upload.

| Route | Success | Errors |
|---|---|---|
| `POST /api/auth/signup` | 201 | 409, 422, 429, 503 |
| `POST /api/auth/login` | 200 | 401, 422, 429, 503 |
| `POST /api/documents/upload` | 201 | 400, 401, 409, 413, 415, 422, 429, 503 |
| `GET /api/documents` | 200 | 401, 429, 503 |
| `DELETE /api/documents/{id}` | 204 | 401, 404, 422, 429, 503 |
| `POST /api/chat/ask` | 200 | 400, 401, 404, 422, 429, 503 |
| `GET /api/metrics` | 200 | 401, 429, 503 |
| `GET /health` | 200 | 503 |

Every error has one shape: `{"error": {"code", "message", "request_id"}}`. A "not found in the
documents" result is a 200, because the request succeeded. Another user's document returns 404, so
ids reveal nothing.

## 4. Guardrails

| Risk | Control |
|---|---|
| Empty or long question | 422 (maximum 1,000 characters) |
| Injection or jailbreak | Patterns, then multilingual Prompt Guard 2: 400 `blocked_question` |
| Off-topic or rule-seeking request | Model status, fixed refusal |
| Invented citations or facts | Citation validation, uncited answers refused, unmatched figures flagged |
| Leaked prompt or keys | Output scan for secrets, key patterns and prompt text |
| Malicious files | Type and content check, size and page limits, zip bomb, macro, PDF script, embedded file and password checks |
| Instructions inside documents | Flagged, delimited, treated as data |
| Abuse | Per-user and per-address rate limits |
| Account attacks | bcrypt, expiring JWT, same response and timing for unknown users |

Prompt Guard **fails open** if unavailable, so an outage does not stop all questions; the other
layers remain. Pattern matching and classifiers can be bypassed, so no single layer is trusted.

## 5. Reliability

- Every external call has a timeout and retries with exponential backoff for transient errors only.
- Provider failures become 429 or 503 with safe messages; unexpected errors become a logged 500.
- Embedding batches and OCR pages run concurrently with a limit; CPU-bound parsing runs in threads.
- Deterministic document ids make repeated and simultaneous uploads idempotent.
- Logs carry request id, status and latency, never questions, documents or secrets.

## 6. Testing approach

1. **Notebook first** ([rag_pipeline_testing.ipynb](notebooks/rag_pipeline_testing.ipynb)): each
   stage against the real APIs, to see actual extraction, scores and answers.
2. **pytest:** unit tests for ingestion, citations, guardrails, language detection and fallback, and
   API tests through `TestClient`, covering success and expected failures (400, 401, 404, 409, 413,
   415, 422, 429, 503).

pytest uses an in-memory Qdrant and fake embedder, LLM and classifier: fast, repeatable and free of
quota. It therefore cannot detect provider changes; the notebook, `check_services` and the evaluation
cover the real integrations.

## 7. Known limitations and next steps

- Rate limits and locks are per instance; use a shared store such as Redis.
- Large files need direct-to-storage upload and a background queue.
- No token revocation or password reset.
- Add recency metadata for conflicting versions, and a reranker for larger corpora.
