from __future__ import annotations

from collections.abc import Generator
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.models import Base

_engine = None
_SessionLocal = None


def _build_engine(url: str):
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **kwargs)


def get_engine(database_url: str | None = None):
    global _engine
    if database_url:
        return _build_engine(database_url)
    if _engine is None:
        settings = get_settings()
        _engine = _build_engine(settings.sqlalchemy_database_url)
    return _engine


def get_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    global _SessionLocal
    if database_url:
        return sessionmaker(bind=get_engine(database_url), autoflush=False, autocommit=False)
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, autocommit=False)
    return _SessionLocal


def init_db(database_url: str | None = None) -> None:
    """Create all application tables and apply lightweight additive migrations."""
    engine = get_engine(database_url)
    Base.metadata.create_all(bind=engine)
    # Safe additive column migrations for existing PostgreSQL / SQLite deployments
    alter_statements = [
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS normalized_content_hash VARCHAR(64)",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS family_key VARCHAR(255)",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS version_number INTEGER DEFAULT 1",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS is_latest BOOLEAN DEFAULT TRUE",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS superseded_by_doc_id VARCHAR(36)",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS supersession_reason VARCHAR(512)",
    ]
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for stmt in alter_statements:
                conn.execute(text(stmt))


def get_db() -> Generator[Session, None, None]:
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()
