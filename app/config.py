"""Application settings and constants.

Every tunable value lives here. Secrets are read only from environment
variables (or a local, git-ignored ``.env`` file).
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Typed settings; each field can be overridden by an environment variable."""

    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    # Secrets
    gemini_api_key: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")
    qdrant_url: str = ""
    qdrant_api_key: SecretStr = SecretStr("")
    jwt_secret: SecretStr = SecretStr("")
    tavily_api_key: SecretStr = SecretStr("")  # web search tool; optional

    # Models
    # Answer models are tried in order: primary, Gemini fallback, then Groq
    llm_model: str = "gemini-3.5-flash-lite"  # chosen from the availability probe, see EVAL.md
    gemini_fallback_model: str = "gemini-3.1-flash-lite"
    fallback_llm_model: str = "openai/gpt-oss-20b"  # Groq
    judge_model: str = "openai/gpt-oss-120b"  # Groq, independent of the answering model
    prompt_guard_model: str = "meta-llama/llama-prompt-guard-2-86m"  # Groq
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 1536

    # Qdrant collections
    chunks_collection: str = "rag_chunks"
    documents_collection: str = "rag_documents"
    users_collection: str = "rag_users"
    traces_collection: str = "rag_traces"

    # Monitoring: USD per million (input, output) tokens at paid-tier list prices.
    # Estimates used only for cost reporting; check the providers' pricing pages.
    model_prices: dict[str, tuple[float, float]] = {
        "gemini-3.5-flash-lite": (0.30, 2.50),
        "gemini-3.1-flash-lite": (0.25, 1.50),
        "openai/gpt-oss-20b": (0.075, 0.30),
    }
    metrics_window: int = 500  # most recent questions summarised per user

    # Chunking (token counts are estimated from characters)
    chunk_size_tokens: int = 500
    chunk_overlap_tokens: int = 80
    chars_per_token: int = 4

    # Retrieval
    top_k: int = 5
    score_threshold: float = 0.55  # below every answerable top score in the evaluation
    retrieval_mode: str = "dense"  # "dense" or "hybrid" (dense + keyword fusion)
    hybrid_candidates: int = 20

    # Answer generation and guardrails
    llm_attempt_timeout_seconds: float = 10.0  # per model, before falling back
    model_cooldown_seconds: float = 60.0  # skip a failing model for this long
    llm_temperature: float = 0.1
    max_answer_tokens: int = 2000
    prompt_guard_enabled: bool = True
    prompt_guard_threshold: float = 0.9

    # Agentic web search: the model may call a web_search tool when the documents are not enough
    web_search_enabled: bool = True  # takes effect only when TAVILY_API_KEY is set
    web_search_max_results: int = 5
    web_search_timeout_seconds: float = 10.0
    web_snippet_chars: int = 1200  # per result, limits prompt size and injection surface

    # Limits (Vercel rejects request bodies above 4.5 MB)
    max_upload_mb: int = 4
    max_pages: int = 200
    max_chunks_per_document: int = 600
    max_question_chars: int = 1000
    rate_limit_per_minute: int = 60
    auth_rate_limit_per_minute: int = 10

    # External call resilience
    request_timeout_seconds: float = 30.0
    max_retries: int = 3
    embedding_batch_size: int = 32
    max_concurrency: int = 4

    # Authentication
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60

    log_level: str = "INFO"

    @property
    def web_search_ready(self) -> bool:
        """True when the web search tool can be offered to the model."""
        return self.web_search_enabled and bool(self.tavily_api_key.get_secret_value())


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance."""
    return Settings()
