from __future__ import annotations

import shutil
from pathlib import Path
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import (
    AgentMemory,
    Document,
    EmailMetadata,
    ExtractedTable,
    GraphEdge,
    GraphNode,
    MailAccount,
    MeetingBrief,
    SyncJob,
)
from app.db.session import get_db
from app.db.vector_store import get_vector_store
from app.services.ingestion_service import ingest_bytes
from app.services.sample_data import load_china_sample_dataset

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload")
async def upload_documents(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    results = []
    for f in files:
        content = await f.read()
        doc = ingest_bytes(
            db=db,
            content_bytes=content,
            filename=f.filename or "uploaded_file.txt",
            source_type="manual_upload",
        )
        results.append(
            {
                "id": doc.id,
                "filename": doc.filename,
                "file_type": doc.file_type,
                "region": doc.region,
                "reporting_period": doc.reporting_period,
                "doc_type": doc.doc_type,
                "categories": doc.categories,
                "status": doc.status,
                "error_message": doc.error_message,
            }
        )
    return {"uploaded": len(results), "documents": results}


@router.post("/load-sample")
def load_sample_china_data(db: Session = Depends(get_db)):
    docs = load_china_sample_dataset(db)
    return {"loaded": len(docs), "documents": docs}


@router.delete("/clear-samples")
def clear_sample_data(db: Session = Depends(get_db)):
    """Remove synthetic sample documents and rebuild graph cleanly for live Gmail testing."""
    samples = db.query(Document).filter(Document.is_sample.is_(True)).all()
    count = len(samples)
    if count:
        store = get_vector_store()
        for d in samples:
            try:
                store.delete_by_document_id(d.id)
            except Exception:
                pass
            db.delete(d)
        db.query(GraphEdge).delete()
        db.query(GraphNode).delete()
        db.query(MeetingBrief).delete()
        db.commit()
    return {"cleared": count}


@router.post("/clear")
@router.delete("/clear")
def clear_all_stored_data(db: Session = Depends(get_db)):
    """Wipe all stored emails, documents, tables, graph nodes/edges, briefs, memories, and vectors,
    and reset mail sync cursors so the next Sync pulls everything cleanly while keeping OAuth connected."""
    deleted_docs = db.query(Document).count()

    db.query(GraphEdge).delete()
    db.query(GraphNode).delete()
    db.query(EmailMetadata).delete()
    db.query(ExtractedTable).delete()
    db.query(MeetingBrief).delete()
    db.query(AgentMemory).delete()
    db.query(SyncJob).delete()
    db.query(Document).update({Document.parent_email_id: None, Document.superseded_by_doc_id: None})
    db.query(Document).delete()

    # Keep connected Gmail OAuth tokens, but clear sync cursor so next Sync performs a fresh pull
    for acc in db.query(MailAccount).all():
        acc.sync_cursor = None
        acc.last_synced_at = None

    db.commit()

    try:
        get_vector_store().clear_all()
    except Exception:
        pass

    raw_dir = Path(get_settings().raw_files_dir)
    if raw_dir.exists():
        for child in raw_dir.iterdir():
            try:
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
            except Exception:
                pass

    return {"cleared_documents": deleted_docs, "sync_cursors_reset": True}


@router.get("")
def list_documents(
    region: str = Query(default=""),
    reporting_period: str = Query(default=""),
    category: str = Query(default=""),
    source_type: str = Query(default=""),
    search: str = Query(default=""),
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db),
):
    q = db.query(Document)
    if region and region.lower() != "all":
        q = q.filter(Document.region.ilike(f"%{region}%"))
    if reporting_period and reporting_period.lower() != "all":
        q = q.filter(Document.reporting_period.ilike(f"%{reporting_period}%"))
    if source_type and source_type.lower() != "all":
        q = q.filter(Document.source_type == source_type)
    if search.strip():
        q = q.filter(
            or_(
                Document.filename.ilike(f"%{search}%"),
                Document.extracted_text.ilike(f"%{search}%"),
            )
        )

    docs = q.order_by(Document.created_at.desc()).limit(limit).all()
    if category and category.lower() != "all":
        docs = [d for d in docs if category in (d.categories or [])]

    return [
        {
            "id": d.id,
            "filename": d.filename,
            "file_type": d.file_type,
            "source_type": d.source_type,
            "region": d.region,
            "reporting_period": d.reporting_period,
            "doc_type": d.doc_type,
            "data_category": d.data_category,
            "categories": d.categories,
            "metrics": d.metrics,
            "status": d.status,
            "parent_email_id": d.parent_email_id,
            "thread_id": d.thread_id,
            "version_number": d.version_number,
            "is_latest": d.is_latest,
            "superseded_by_doc_id": d.superseded_by_doc_id,
            "supersession_reason": d.supersession_reason,
            "is_sample": d.is_sample,
            "created_at": d.created_at.isoformat(),
        }
        for d in docs
    ]


@router.get("/{doc_id}")
def get_document_detail(doc_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    email_meta = db.query(EmailMetadata).filter(EmailMetadata.document_id == doc.id).first()
    tables = db.query(ExtractedTable).filter(ExtractedTable.document_id == doc.id).all()
    attachments = db.query(Document).filter(Document.parent_email_id == doc.id).all()

    return {
        "id": doc.id,
        "filename": doc.filename,
        "file_type": doc.file_type,
        "source_type": doc.source_type,
        "region": doc.region,
        "reporting_period": doc.reporting_period,
        "doc_type": doc.doc_type,
        "data_category": doc.data_category,
        "categories": doc.categories,
        "metrics": doc.metrics,
        "status": doc.status,
        "error_message": doc.error_message,
        "extracted_text": doc.extracted_text,
        "parent_email_id": doc.parent_email_id,
        "thread_id": doc.thread_id,
        "version_number": doc.version_number,
        "is_latest": doc.is_latest,
        "superseded_by_doc_id": doc.superseded_by_doc_id,
        "supersession_reason": doc.supersession_reason,
        "is_sample": doc.is_sample,
        "created_at": doc.created_at.isoformat(),
        "email_metadata": (
            {
                "subject": email_meta.subject,
                "sender": email_meta.sender,
                "recipients": email_meta.recipients,
                "cc": email_meta.cc,
                "sent_at": email_meta.sent_at.isoformat() if email_meta.sent_at else None,
                "thread_id": email_meta.thread_id,
                "body_text": email_meta.body_text,
            }
            if email_meta
            else None
        ),
        "tables": [
            {
                "id": t.id,
                "location_label": t.location_label,
                "table_name": t.table_name,
                "units": t.units,
                "currency": t.currency,
                "columns": t.columns_json,
                "rows": (t.rows_json or [])[:50],
                "row_count": t.row_count,
            }
            for t in tables
        ],
        "attachments": [
            {"id": a.id, "filename": a.filename, "file_type": a.file_type, "doc_type": a.doc_type}
            for a in attachments
        ],
    }


@router.get("/{doc_id}/download")
def download_original_document(doc_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    path = Path(doc.file_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Original file not found on disk")
    return FileResponse(path=str(path), filename=doc.filename)


@router.delete("/{doc_id}")
def delete_document(doc_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    try:
        get_vector_store().delete_by_document_id(doc_id)
    except Exception:
        pass
    db.delete(doc)
    db.commit()
    return {"deleted": True, "id": doc_id}
