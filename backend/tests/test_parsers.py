from __future__ import annotations

from app.db.models import Document, EmailMetadata, ExtractedTable, GraphEdge
from app.services.sample_data import load_china_sample_dataset


def test_sample_ingestion_parses_all_formats_and_links_attachments(isolated_env):
    db = isolated_env
    loaded = load_china_sample_dataset(db)
    assert len(loaded) == 5  # 4 .eml emails + 1 .csv

    docs = db.query(Document).all()
    # 4 emails + 4 attachments (v1_DRAFT.xlsx, v2_FINAL.xlsx, .docx, .pptx) + 1 csv = 9 documents
    assert len(docs) == 9

    emails = db.query(EmailMetadata).all()
    assert len(emails) == 4

    # Verify thread linkage across draft -> final -> reply emails
    thread_ids = {e.thread_id for e in emails if e.thread_id}
    assert "<china-oct-001@example.com>" in thread_ids

    # Verify v1_DRAFT.xlsx was superseded by v2_FINAL.xlsx
    draft_doc = db.query(Document).filter(Document.filename.like("%v1_DRAFT%")).first()
    final_doc = db.query(Document).filter(Document.filename.like("%v2_FINAL%")).first()
    assert draft_doc is not None and final_doc is not None
    assert draft_doc.is_latest is False
    assert final_doc.is_latest is True
    assert draft_doc.superseded_by_doc_id == final_doc.id
    assert final_doc.version_number >= 2

    # Verify SUPERSEDES graph edge exists
    sup_edges = db.query(GraphEdge).filter(GraphEdge.edge_type == "SUPERSEDES").all()
    assert len(sup_edges) >= 1

    # Verify attachments link back to parent_email_id
    attachments = [d for d in docs if d.source_type == "attachment"]
    assert len(attachments) == 4
    assert all(a.parent_email_id is not None for a in attachments)
    assert all(a.region == "China" for a in docs)

    # Verify Excel + CSV structured tables were extracted
    tables = db.query(ExtractedTable).all()
    assert len(tables) >= 4
