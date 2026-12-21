from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "AI-Powered Meeting Preparation Agent"
    app_env: str = "development"
    frontend_url: str = "http://localhost:5175"

    # LLM & Embeddings
    llm_provider: str = "gemini"  # gemini | nim
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.6-flash"
    gemini_embedding_model: str = "gemini-embedding-001"

    nvidia_api_key: str = ""
    nim_model: str = "meta/llama-3.1-70b-instruct"
    nim_embedding_model: str = "nvidia/nv-embedqa-e5-v5"

    # Database (PostgreSQL 18)
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/meeting_prep_agent"

    # Vector & File Storage
    vector_backend: str = "chroma"  # chroma | pgvector
    chroma_persist_dir: str = "./data/chroma"
    raw_files_dir: str = "./data/raw_files"

    # Gmail OAuth2
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8005/api/mail/gmail/callback"

    def ensure_directories(self) -> None:
        Path(self.chroma_persist_dir).mkdir(parents=True, exist_ok=True)
        Path(self.raw_files_dir).mkdir(parents=True, exist_ok=True)

    @property
    def sqlalchemy_database_url(self) -> str:
        """Ensure SQLAlchemy uses psycopg v3 even if cloud provider gives postgresql:// or postgres://."""
        url = self.database_url
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url

    @property
    def psycopg_conninfo(self) -> str:
        """Return raw psycopg connection string (without +psycopg SQLAlchemy dialect)."""
        url = self.database_url
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        return url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
