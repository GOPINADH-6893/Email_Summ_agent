from __future__ import annotations

from app.db.models import Document, GraphEdge
from app.services.graph_service import get_subgraph_for_ui, traverse_graph
from app.services.ingestion_service import ingest_bytes
from app.services.sample_data import load_china_sample_dataset


def test_same_content_deduplication_and_graph_traversal(isolated_env):
    db = isolated_env
    load_china_sample_dataset(db)

    # Ingest a renamed copy with identical normalized text content
    text_a = b"China October 2026 Regional Summary: Shanghai inventory days increased to 71."
    doc_a = ingest_bytes(db, text_a, "China_Note_Copy1.txt", use_llm_classifier=False)
    doc_b = ingest_bytes(db, b"  China   October 2026 Regional Summary: Shanghai inventory days increased to 71.\n", "China_Note_Copy2_Resaved.txt", use_llm_classifier=False)

    assert doc_a.is_latest is True
    assert doc_b.is_latest is False
    assert doc_b.superseded_by_doc_id == doc_a.id

    same_edges = db.query(GraphEdge).filter(GraphEdge.edge_type == "SAME_CONTENT_AS").all()
    assert len(same_edges) >= 1

    trav = traverse_graph(db, "China", hops=2)
    assert len(trav["emails"]) == 4
    assert len(trav["superseded_documents"]) >= 2  # v1_DRAFT + Copy2
    assert any("v2_FINAL" in d["filename"] for d in trav["latest_documents"])

    ui_graph = get_subgraph_for_ui(db, region="China")
    assert ui_graph["stats"]["total_nodes"] > 5
    assert ui_graph["stats"]["superseded_count"] >= 2
