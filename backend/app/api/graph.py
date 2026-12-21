from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.models import Document, GraphEdge, GraphNode
from app.db.session import get_db
from app.db.vector_store import get_vector_store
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
    store = None
    try:
        store = get_vector_store()
    except Exception:
        store = None

    db.query(GraphEdge).delete()
    db.query(GraphNode).delete()
    docs = db.query(Document).order_by(Document.created_at.asc()).all()
    for d in docs:
        d.is_latest = True
        d.superseded_by_doc_id = None
        d.supersession_reason = None
        d.version_number = 1
    db.commit()

    rebuilt = 0
    for d in docs:
        resolve_version_and_update_graph(db=db, doc=d, vector_store=store)
        rebuilt += 1
    graph_snapshot = get_subgraph_for_ui(db=db, region="", limit=160)
    return {"rebuilt_documents": rebuilt, "stats": graph_snapshot["stats"]}
