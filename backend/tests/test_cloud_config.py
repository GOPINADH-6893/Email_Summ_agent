from __future__ import annotations

from starlette.requests import Request

from app.api.mail import _resolve_oauth_urls
from app.core.config import Settings, get_settings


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
