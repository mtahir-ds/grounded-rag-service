# Grounded RAG Service

Upload your documents, ask questions in plain language, and get answers with
citations, or a clear refusal when the documents do not contain the answer.

> Work in progress. Full setup, usage, evaluation and deployment notes follow.

## Quick start (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env   # then fill in your keys
python -m scripts.check_services
```
