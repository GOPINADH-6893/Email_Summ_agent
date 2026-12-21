from __future__ import annotations

import os
from pathlib import Path
import pytest

from app.core.config import get_settings
from app.db import session as db_session
from app.db import vector_store as vs_mod


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Configure an isolated SQLite DB, ChromaDB dir, and raw files dir per test."""
    db_file = tmp_path / "test_meeting_prep.db"
    chroma_dir = tmp_path / "chroma"
    raw_dir = tmp_path / "raw_files"

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("CHROMA_PERSIST_DIR", str(chroma_dir))
    monkeypatch.setenv("RAW_FILES_DIR", str(raw_dir))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("NVIDIA_API_KEY", "")

    get_settings.cache_clear()
    db_session._engine = None
    db_session._SessionLocal = None
    vs_mod._vector_store = None

    db_session.init_db()
    factory = db_session.get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()
        get_settings.cache_clear()
        db_session._engine = None
        db_session._SessionLocal = None
        vs_mod._vector_store = None
