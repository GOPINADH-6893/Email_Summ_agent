from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.models import Document, GraphEdge, GraphNode
from app.db.session import get_db
from app.db.vector_store import VectorChunk, get_vector_store
from app.services.graph_service import get_subgraph_for_ui, resolve_version_and_update_graph

router = APIRouter(prefix="/api/graph", tags=["graph"])


@router.get("")
def get_knowledge_graph(
    region: str = Query(default=""),
    limit: int = Query(default=160, le=500),
    db: Session = Depends(get_db),
):
    return get_subgraph_for_ui(db=db, region=region, limit=limit)


@router.post("/rebuild")
def rebuild_knowledge_graph(db: Session = Depends(get_db)):
    """Rebuild graph nodes, edges, and version supersession links from all persisted documents."""
    db.query(GraphEdge).delete()
    db.query(GraphNode).delete()
    docs = db.query(Document).order_by(Document.created_at.asc()).all()
    for d in docs:
        d.is_latest = True
        d.superseded_by_doc_id = None
        d.supersession_reason = None
        d.version_number = 1
    db.commit()

    store = get_vector_store()

    # Backfill vector chunks for any previously saved documents that missed indexing
    indexed_fn = getattr(store, "indexed_document_ids", None)
    if callable(indexed_fn):
        already_indexed = indexed_fn()
        pending_chunks = [
            VectorChunk(
                chunk_id=f"{d.id}::0",
                text=(d.extracted_text or "")[:6000],
                metadata={
                    "document_id": d.id,
                    "filename": d.filename,
                    "source_type": d.source_type,
                    "region": d.region,
                    "reporting_period": d.reporting_period,
                    "doc_type": d.doc_type,
                    "categories": d.categories,
                    "location_label": d.filename,
                    "thread_id": d.thread_id or "",
                    "parent_email_id": d.parent_email_id or "",
                    "source_reliability": d.source_reliability,
                    "is_sample": d.is_sample,
                },
            )
            for d in docs
            if d.id not in already_indexed and (d.extracted_text or "").strip()
        ]
        for start in range(0, len(pending_chunks), 25):
            store.add_chunks(pending_chunks[start : start + 25])

    rebuilt = 0
    for d in docs:
        resolve_version_and_update_graph(db=db, doc=d, vector_store=store)
        rebuilt += 1
    return {"rebuilt_documents": rebuilt}
