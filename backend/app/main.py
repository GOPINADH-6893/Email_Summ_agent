from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import agent, documents, graph, mail
from app.core.config import get_settings
from app.db.session import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_directories()
    try:
        init_db()
        logger.info("Database tables initialized successfully.")
    except Exception as exc:
        logger.warning("Database initialization deferred or failed at startup: %s", exc)
    yield


app = FastAPI(
    title="AI-Powered Meeting Preparation Agent",
    version="0.1.0",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        settings.frontend_url,
        "http://localhost:5175",
        "http://127.0.0.1:5175",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(mail.router)
app.include_router(documents.router)
app.include_router(agent.router)
app.include_router(graph.router)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": settings.app_name, "llm_provider": settings.llm_provider}


_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if (_FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(_FRONTEND_DIST / "assets")), name="frontend-assets")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API endpoint not found")
    if not _FRONTEND_DIST.is_dir():
        raise HTTPException(status_code=404, detail="Frontend build not found; run npm run build in frontend/")
    candidate = (_FRONTEND_DIST / full_path).resolve()
    if full_path and candidate.is_file() and _FRONTEND_DIST.resolve() in candidate.parents:
        return FileResponse(str(candidate))
    index_file = _FRONTEND_DIST / "index.html"
    if not index_file.is_file():
        raise HTTPException(status_code=404, detail="index.html not found")
    return FileResponse(str(index_file))
