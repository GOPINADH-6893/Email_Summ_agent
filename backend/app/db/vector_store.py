from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.config import get_settings
from app.core.llm import get_embeddings_model, is_llm_configured

logger = logging.getLogger(__name__)


@dataclass
class VectorChunk:
    chunk_id: str
    text: str
    metadata: dict[str, Any]
    score: float = 0.0


class VectorStore(Protocol):
    """Storage-agnostic interface so ChromaDB and pgvector are cleanly swappable."""

    def add_chunks(self, chunks: list[VectorChunk]) -> None: ...
    def query(
        self,
        query_text: str,
        top_k: int = 8,
        where: dict[str, Any] | None = None,
    ) -> list[VectorChunk]: ...
    def delete_by_document_id(self, document_id: str) -> None: ...
    def clear_all(self) -> None: ...


class DeterministicHashEmbedding:
    """Offline fallback embedding when no API key is configured (for local tests)."""

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in text.lower().split():
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:2], "big") % self.dim
            vec[idx] += 1.0
        norm = sum(v * v for v in vec) ** 0.5 or 1.0
        return [v / norm for v in vec]


class ChromaVectorStore:
    """Embedded ChromaDB vector store (zero external server or Docker required)."""

    def __init__(self, persist_dir: str | None = None, collection_name: str = "meeting_prep_chunks") -> None:
        import chromadb

        settings = get_settings()
        path = persist_dir or settings.chroma_persist_dir
        self._client = chromadb.PersistentClient(path=path)
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def _get_embedder(self):
        if is_llm_configured():
            try:
                return get_embeddings_model()
            except Exception as exc:
                logger.warning("Falling back to local hash embeddings: %s", exc)
        return DeterministicHashEmbedding()

    def add_chunks(self, chunks: list[VectorChunk]) -> None:
        if not chunks:
            return
        embedder = self._get_embedder()
        texts = [c.text for c in chunks]
        embeddings = embedder.embed_documents(texts)
        ids = [c.chunk_id for c in chunks]
        metadatas = [_sanitize_metadata(c.metadata) for c in chunks]
        self._collection.upsert(
            ids=ids,
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
        )

    def query(
        self,
        query_text: str,
        top_k: int = 8,
        where: dict[str, Any] | None = None,
    ) -> list[VectorChunk]:
        if self._collection.count() == 0:
            return []
        embedder = self._get_embedder()
        q_emb = embedder.embed_query(query_text)
        kwargs: dict[str, Any] = {
            "query_embeddings": [q_emb],
            "n_results": min(top_k, self._collection.count()),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where
        try:
            res = self._collection.query(**kwargs)
        except Exception as exc:
            logger.warning("Chroma filtered query failed (%s); retrying unfiltered.", exc)
            kwargs.pop("where", None)
            res = self._collection.query(**kwargs)

        out: list[VectorChunk] = []
        ids = res.get("ids", [[]])[0]
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        dists = res.get("distances", [[]])[0]
        for cid, txt, meta, dist in zip(ids, docs, metas, dists):
            out.append(
                VectorChunk(
                    chunk_id=cid,
                    text=txt or "",
                    metadata=meta or {},
                    score=max(0.0, 1.0 - float(dist or 0.0)),
                )
            )
        return out

    def delete_by_document_id(self, document_id: str) -> None:
        self._collection.delete(where={"document_id": document_id})

    def clear_all(self) -> None:
        name = self._collection.name
        self._client.delete_collection(name=name)
        self._collection = self._client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
        )


def _sanitize_metadata(meta: dict[str, Any]) -> dict[str, Any]:
    """Ensure ChromaDB metadata values are primitives (str, int, float, bool)."""
    clean: dict[str, Any] = {}
    for k, v in meta.items():
        if v is None:
            continue
        if isinstance(v, (str, int, float, bool)):
            clean[k] = v
        elif isinstance(v, list):
            clean[k] = ", ".join(str(x) for x in v)
        else:
            clean[k] = str(v)
    return clean


class PgVectorStore:
    """PostgreSQL + pgvector store for persistent cloud deployments (e.g. Neon / Supabase)."""

    def __init__(self, conninfo: str | None = None) -> None:
        import psycopg

        self._psycopg = psycopg
        self._conninfo = conninfo or get_settings().psycopg_conninfo
        self._ensure_schema()

    def _get_embedder(self):
        if is_llm_configured():
            try:
                return get_embeddings_model()
            except Exception as exc:
                logger.warning("Falling back to local hash embeddings: %s", exc)
        return DeterministicHashEmbedding()

    def _ensure_schema(self) -> None:
        with self._psycopg.connect(self._conninfo, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS document_chunks (
                        chunk_id TEXT PRIMARY KEY,
                        document_id TEXT NOT NULL,
                        content TEXT NOT NULL,
                        metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                        embedding vector NOT NULL,
                        dim INTEGER NOT NULL
                    )
                    """
                )
                cur.execute("CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id ON document_chunks (document_id)")

    def add_chunks(self, chunks: list[VectorChunk]) -> None:
        if not chunks:
            return
        import json

        embedder = self._get_embedder()
        texts = [c.text for c in chunks]
        embeddings = embedder.embed_documents(texts)

        with self._psycopg.connect(self._conninfo, autocommit=True) as conn:
            with conn.cursor() as cur:
                for chunk, emb in zip(chunks, embeddings):
                    meta = _sanitize_metadata(chunk.metadata)
                    doc_id = str(meta.get("document_id") or "")
                    vec_literal = "[" + ",".join(f"{float(x):.6f}" for x in emb) + "]"
                    cur.execute(
                        """
                        INSERT INTO document_chunks (chunk_id, document_id, content, metadata_json, embedding, dim)
                        VALUES (%s, %s, %s, %s::jsonb, %s::vector, %s)
                        ON CONFLICT (chunk_id) DO UPDATE SET
                            document_id = EXCLUDED.document_id,
                            content = EXCLUDED.content,
                            metadata_json = EXCLUDED.metadata_json,
                            embedding = EXCLUDED.embedding,
                            dim = EXCLUDED.dim
                        """,
                        (chunk.chunk_id, doc_id, chunk.text, json.dumps(meta), vec_literal, len(emb)),
                    )

    def query(
        self,
        query_text: str,
        top_k: int = 8,
        where: dict[str, Any] | None = None,
    ) -> list[VectorChunk]:
        embedder = self._get_embedder()
        q_emb = embedder.embed_query(query_text)
        vec_literal = "[" + ",".join(f"{float(x):.6f}" for x in q_emb) + "]"
        dim = len(q_emb)

        filter_sql = "dim = %s"
        params: list[Any] = [vec_literal, dim]
        if where:
            if "$and" in where and isinstance(where["$and"], list):
                for cond in where["$and"]:
                    for k, v in cond.items():
                        filter_sql += " AND metadata_json ->> %s = %s"
                        params.extend([str(k), str(v)])
            else:
                for k, v in where.items():
                    filter_sql += " AND metadata_json ->> %s = %s"
                    params.extend([str(k), str(v)])

        params.extend([vec_literal, top_k])
        sql = f"""
            SELECT chunk_id, content, metadata_json, (1 - (embedding <=> %s::vector)) AS score
            FROM document_chunks
            WHERE {filter_sql}
            ORDER BY embedding <=> %s::vector ASC
            LIMIT %s
        """
        with self._psycopg.connect(self._conninfo) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()

        return [
            VectorChunk(
                chunk_id=r[0],
                text=r[1] or "",
                metadata=r[2] or {},
                score=max(0.0, float(r[3] or 0.0)),
            )
            for r in rows
        ]

    def delete_by_document_id(self, document_id: str) -> None:
        with self._psycopg.connect(self._conninfo, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM document_chunks WHERE document_id = %s", (document_id,))

    def clear_all(self) -> None:
        with self._psycopg.connect(self._conninfo, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("TRUNCATE TABLE document_chunks")

    def indexed_document_ids(self) -> set[str]:
        with self._psycopg.connect(self._conninfo) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT DISTINCT document_id FROM document_chunks WHERE document_id <> ''")
                return {str(r[0]) for r in cur.fetchall()}


_vector_store: VectorStore | None = None


def get_vector_store() -> VectorStore:
    global _vector_store
    if _vector_store is None:
        settings = get_settings()
        backend = settings.vector_backend.strip().lower()
        if backend == "pgvector":
            _vector_store = PgVectorStore()
        else:
            try:
                _vector_store = ChromaVectorStore()
            except ImportError as exc:
                if settings.database_url.startswith("postgres"):
                    logger.warning(
                        "VECTOR_BACKEND=%s requested but chromadb is unavailable (%s); using PgVectorStore.",
                        settings.vector_backend,
                        exc,
                    )
                    _vector_store = PgVectorStore()
                else:
                    raise
    return _vector_store
