from __future__ import annotations

from starlette.requests import Request
import pytest

from app.api.mail import _resolve_oauth_urls
from app.core.config import Settings, get_settings
from app.db import vector_store as vs_mod
from app.graphs import meeting_agent_graph as graph_mod


def test_database_url_normalization():
    s1 = Settings(database_url="postgres://user:pass@ep-123.neon.tech/neondb?sslmode=require")
    assert s1.sqlalchemy_database_url.startswith("postgresql+psycopg://user:pass@")
    assert s1.psycopg_conninfo.startswith("postgresql://user:pass@")

    s2 = Settings(database_url="postgresql://user:pass@localhost:5432/meeting_prep_agent")
    assert s2.sqlalchemy_database_url == "postgresql+psycopg://user:pass@localhost:5432/meeting_prep_agent"


def test_proxy_aware_oauth_redirect(monkeypatch):
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost:8005/api/mail/gmail/callback")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:5175")
    get_settings.cache_clear()

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/mail/gmail/auth-url",
        "scheme": "http",
        "server": ("127.0.0.1", 7860),
        "headers": [
            (b"host", b"yaga-meeting-prep.hf.space"),
            (b"x-forwarded-proto", b"https"),
        ],
    }
    req = Request(scope)
    cb, post_auth = _resolve_oauth_urls(req)
    assert cb == "https://yaga-meeting-prep.hf.space/api/mail/gmail/callback"
    assert post_auth == "https://yaga-meeting-prep.hf.space/documents?connected=gmail"
    get_settings.cache_clear()


def test_vector_store_falls_back_to_pgvector_without_chromadb(monkeypatch):
    monkeypatch.setenv("VECTOR_BACKEND", "chroma")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/neondb")
    get_settings.cache_clear()
    monkeypatch.setattr(vs_mod, "_vector_store", None)

    def _raise_import_error(*args, **kwargs):
        raise ImportError("No module named 'chromadb'")

    class _FakePgVectorStore:
        pass

    monkeypatch.setattr(vs_mod, "ChromaVectorStore", _raise_import_error)
    monkeypatch.setattr(vs_mod, "PgVectorStore", _FakePgVectorStore)

    store = vs_mod.get_vector_store()
    assert isinstance(store, _FakePgVectorStore)
    monkeypatch.setattr(vs_mod, "_vector_store", None)
    get_settings.cache_clear()


def test_checkpointer_propagates_inner_exception_without_generator_runtime_error(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/neondb")
    get_settings.cache_clear()

    class _FakeSaver:
        def setup(self):
            return None

    from contextlib import contextmanager

    @contextmanager
    def _fake_from_conn_string(_conn):
        yield _FakeSaver()

    import langgraph.checkpoint.postgres as pg_cp

    monkeypatch.setattr(pg_cp.PostgresSaver, "from_conn_string", _fake_from_conn_string)

    with pytest.raises(ValueError, match="boom inside block"):
        with graph_mod.get_checkpointer() as cp:
            assert cp is not None
            raise ValueError("boom inside block")

    get_settings.cache_clear()
