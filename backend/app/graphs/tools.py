from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool
from sqlalchemy import or_

from app.connectors.gmail_connector import GmailConnector
from app.db.models import AgentMemory, Document, EmailMetadata, ExtractedTable
from app.db.session import get_session_factory
from app.db.vector_store import get_vector_store
from app.services.graph_service import traverse_graph
from app.services.quant_engine import analyze_region_tables


@tool
def search_emails_and_threads(query: str, region: str = "", limit: int = 8) -> str:
    """Search synced Gmail/email conversations by keyword, subject, sender, or region.
    Returns matching emails with document_id, thread_id, subject, sender, date, attachments, and excerpt."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        q = (
            db.query(EmailMetadata, Document)
            .join(Document, EmailMetadata.document_id == Document.id)
        )
        if region and region.lower() not in {"all", "unknown", ""}:
            q = q.filter(
                or_(
                    Document.region.ilike(f"%{region}%"),
                    EmailMetadata.subject.ilike(f"%{region}%"),
                    EmailMetadata.body_text.ilike(f"%{region}%"),
                )
            )
        if query.strip():
            tokens = [t.strip() for t in query.split() if len(t.strip()) >= 3][:4]
            if tokens:
                conds = []
                for tok in tokens:
                    conds.append(EmailMetadata.subject.ilike(f"%{tok}%"))
                    conds.append(EmailMetadata.body_text.ilike(f"%{tok}%"))
                    conds.append(EmailMetadata.sender.ilike(f"%{tok}%"))
                q = q.filter(or_(*conds))

        rows = q.order_by(EmailMetadata.sent_at.desc().nullslast()).limit(limit).all()
        results: list[dict[str, Any]] = []
        for em, doc in rows:
            atts = db.query(Document).filter(Document.parent_email_id == doc.id).all()
            results.append(
                {
                    "document_id": doc.id,
                    "thread_id": em.thread_id or doc.thread_id,
                    "subject": em.subject,
                    "sender": em.sender,
                    "sent_at": em.sent_at.isoformat() if em.sent_at else "unknown",
                    "region": doc.region,
                    "reporting_period": doc.reporting_period,
                    "attachments": [{"document_id": a.id, "filename": a.filename} for a in atts],
                    "excerpt": (em.body_text or doc.extracted_text)[:600],
                }
            )
        return json.dumps(results, ensure_ascii=False)
    finally:
        db.close()


@tool
def get_email_thread(thread_id: str) -> str:
    """Retrieve the full chronological email conversation and linked attachments for a given thread_id."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        rows = (
            db.query(EmailMetadata, Document)
            .join(Document, EmailMetadata.document_id == Document.id)
            .filter(or_(EmailMetadata.thread_id == thread_id, Document.thread_id == thread_id))
            .order_by(EmailMetadata.sent_at.asc().nullslast())
            .all()
        )
        messages = []
        for em, doc in rows:
            atts = db.query(Document).filter(Document.parent_email_id == doc.id).all()
            messages.append(
                {
                    "document_id": doc.id,
                    "subject": em.subject,
                    "sender": em.sender,
                    "recipients": em.recipients,
                    "sent_at": em.sent_at.isoformat() if em.sent_at else "unknown",
                    "body": em.body_text[:1800],
                    "attachments": [
                        {"document_id": a.id, "filename": a.filename, "doc_type": a.doc_type}
                        for a in atts
                    ],
                }
            )
        return json.dumps(messages, ensure_ascii=False)
    finally:
        db.close()


@tool
def search_document_chunks(query: str, region: str = "", reporting_period: str = "", top_k: int = 8) -> str:
    """Semantic search across PDFs, PowerPoint slides, Word docs, Excel summaries, and email chunks."""
    store = get_vector_store()
    where: dict[str, Any] | None = None
    filters = []
    if region and region.lower() not in {"all", "unknown", ""}:
        filters.append({"region": region})
    if reporting_period and reporting_period.lower() not in {"all", "latest", "unknown", ""}:
        filters.append({"reporting_period": reporting_period})
    if len(filters) == 1:
        where = filters[0]
    elif len(filters) > 1:
        where = {"$and": filters}

    chunks = store.query(query_text=query, top_k=top_k, where=where)
    # Also fallback to unfiltered if region filter returned nothing (e.g. mixed-region decks)
    if not chunks and where is not None:
        chunks = store.query(query_text=query, top_k=top_k)

    out = [
        {
            "document_id": c.metadata.get("document_id"),
            "filename": c.metadata.get("filename"),
            "source_type": c.metadata.get("source_type"),
            "location_label": c.metadata.get("location_label"),
            "region": c.metadata.get("region"),
            "reporting_period": c.metadata.get("reporting_period"),
            "score": round(c.score, 3),
            "text": c.text[:1000],
        }
        for c in chunks
    ]
    return json.dumps(out, ensure_ascii=False)


@tool
def query_structured_tables(region: str = "", reporting_period: str = "", limit: int = 8) -> str:
    """Inspect extracted Excel, CSV, PDF, and PowerPoint tables with column names, units, currency, and sample rows."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        q = (
        db.query(ExtractedTable, Document)
        .join(Document, ExtractedTable.document_id == Document.id)
        .filter(Document.is_latest.is_(True))
    )
        if region and region.lower() not in {"all", "unknown", ""}:
            q = q.filter(
                or_(ExtractedTable.region.ilike(f"%{region}%"), Document.region.ilike(f"%{region}%"))
            )
        if reporting_period and reporting_period.lower() not in {"all", "latest", "unknown", ""}:
            q = q.filter(
                or_(
                    ExtractedTable.reporting_period.ilike(f"%{reporting_period}%"),
                    Document.reporting_period.ilike(f"%{reporting_period}%"),
                    ExtractedTable.reporting_period == "unknown",
                )
            )
        rows = q.order_by(Document.created_at.desc()).limit(limit).all()
        out = [
            {
                "table_id": t.id,
                "document_id": d.id,
                "filename": d.filename,
                "location_label": t.location_label,
                "region": t.region,
                "reporting_period": t.reporting_period,
                "units": t.units,
                "currency": t.currency,
                "columns": t.columns_json,
                "sample_rows": (t.rows_json or [])[:8],
            }
            for t, d in rows
        ]
        return json.dumps(out, ensure_ascii=False)
    finally:
        db.close()


@tool
def run_pandas_analysis(region: str = "", reporting_period: str = "") -> str:
    """Run deterministic Python/Pandas quantitative calculations (MoM/YoY deltas, inventory positions, drivers, anomalies).
    Always use this tool for numerical analysis instead of calculating manually."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        res = analyze_region_tables(db=db, region=region, reporting_period=reporting_period)
        return json.dumps(res, ensure_ascii=False)
    finally:
        db.close()


@tool
def recall_memory(scope: str = "global") -> str:
    """Recall long-term regional or user preferences/notes from persistent PostgreSQL memory."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        rows = (
            db.query(AgentMemory)
            .filter(or_(AgentMemory.scope == scope, AgentMemory.scope == "global"))
            .order_by(AgentMemory.updated_at.desc())
            .limit(15)
            .all()
        )
        return json.dumps(
            [{"scope": r.scope, "key": r.memory_key, "content": r.content} for r in rows],
            ensure_ascii=False,
        )
    finally:
        db.close()


@tool
def save_memory(scope: str, memory_key: str, content: str) -> str:
    """Save an important long-term regional fact or user preference to PostgreSQL memory."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        existing = (
            db.query(AgentMemory)
            .filter(AgentMemory.scope == scope, AgentMemory.memory_key == memory_key)
            .first()
        )
        if existing:
            existing.content = content
        else:
            db.add(AgentMemory(scope=scope, memory_key=memory_key, content=content))
        db.commit()
        return json.dumps({"saved": True, "scope": scope, "key": memory_key})
    finally:
        db.close()


@tool
def traverse_knowledge_graph(entity_or_query: str, hops: int = 2) -> str:
    """Traverse the Email-Thread-Attachment-Version Knowledge Graph using NetworkX.
    Discovers connected emails, latest non-superseded attachments, superseded drafts, and metric conflicts."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        res = traverse_graph(db=db, query_or_region=entity_or_query, hops=hops)
        return json.dumps(res, ensure_ascii=False)
    finally:
        db.close()


@tool
def fetch_live_gmail_emails(query: str, max_results: int = 25) -> str:
    """Fetch and ingest fresh matching emails and their attachments directly from the connected Gmail account."""
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        res = GmailConnector().fetch_live_query(db=db, query=query, max_results=max_results)
        return json.dumps(res, ensure_ascii=False)
    finally:
        db.close()


AGENT_TOOLS = [
    traverse_knowledge_graph,
    fetch_live_gmail_emails,
    search_emails_and_threads,
    get_email_thread,
    search_document_chunks,
    query_structured_tables,
    run_pandas_analysis,
    recall_memory,
    save_memory,
]
