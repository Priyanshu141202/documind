from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    # Infrastructure
    database_url: str
    redis_url: str

    # Auth
    jwt_secret: str = "change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24

    # LLM (answers + summaries). Two providers are supported:
    #   "anthropic" -> Anthropic API (paid)
    #   "openai"    -> any OpenAI-compatible API (Google Gemini, Groq, OpenRouter, ... many have a free tier)
    llm_provider: str = "anthropic"
    llm_model: str = "claude-haiku-5-5"
    anthropic_api_key: str = ""
    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    # Reasoning models (e.g. gpt-oss on Groq) spend part of max_tokens on hidden thinking.
    # Extra headroom keeps answers from being cut off; effort "low" makes them faster.
    llm_extra_tokens: int = 800
    llm_reasoning_effort: str = ""   # "", "low", "medium" or "high" (only sent when set)
    # "llm" = a tiny LLM call decides specific/broad; "keywords" = free, no extra LLM call
    router_mode: str = "llm"
    # Fewer/smaller summary calls = friendlier to free-tier rate limits
    max_summary_sections: int = 12
    summary_group_chars: int = 8000

    # Embeddings (local model, no API key needed)
    embed_model: str = "BAAI/bge-small-en-v1.5"
    embed_dim: int = 384

    # Files
    storage_dir: str = str(BASE_DIR / "storage")
    max_upload_mb: int = 50

    # RAG tuning
    chunk_size: int = 1000      # characters per chunk
    chunk_overlap: int = 150    # characters shared between neighbouring chunks
    top_k: int = 6              # chunks sent to the LLM for specific questions

    # Cost tracking (USD per million tokens) - set to your model's pricing
    price_input_per_mtok: float = 1.0
    price_output_per_mtok: float = 5.0

    cors_origins: str = "http://localhost:5173"

    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")


settings = Settings()
