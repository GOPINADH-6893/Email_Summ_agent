from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Document, EmailMetadata, ExtractedTable
from app.db.vector_store import VectorChunk, VectorStore, get_vector_store
from app.parsers.base import ParsedEmail
from app.parsers.registry import SUPPORTED_EXTENSIONS, parse_file_bytes
from app.services.classifier import classify_document
from app.services.graph_service import resolve_version_and_update_graph, strip_email_quotes

logger = logging.getLogger(__name__)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _save_raw_file(content_bytes: bytes, content_hash: str, filename: str) -> str:
    settings = get_settings()
    safe_name = Path(filename).name.replace(" ", "_")
    target_dir = Path(settings.raw_files_dir) / content_hash[:2]
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{content_hash[:12]}_{safe_name}"
    if not target_path.exists():
        target_path.write_bytes(content_bytes)
    return str(target_path)


def ingest_bytes(
    db: Session,
    content_bytes: bytes,
    filename: str,
    source_type: str = "manual_upload",
    parent_email_id: str | None = None,
    inherited_thread_id: str | None = None,
    inherited_region: str | None = None,
    inherited_period: str | None = None,
    account_id: str | None = None,
    provider_message_id: str | None = None,
    is_sample: bool = False,
    use_llm_classifier: bool = True,
    vector_store: VectorStore | None = None,
) -> Document:
    """Ingest a file (email or standalone document), deduplicate, parse, classify, and index."""
    content_hash = _sha256(content_bytes)

    # Deduplicate exact binary file for attachments/manual uploads
    existing = (
        db.query(Document)
        .filter(Document.content_hash == content_hash, Document.filename == filename)
        .first()
    )
    if existing:
        return existing

    raw_path = _save_raw_file(content_bytes, content_hash, filename)
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in SUPPORTED_EXTENSIONS:
        doc = Document(
            source_type=source_type,
            filename=filename,
            file_type=ext or "bin",
            content_hash=content_hash,
            file_path=raw_path,
            status="failed",
            error_message=f"Unsupported extension '.{ext}'",
            parent_email_id=parent_email_id,
            thread_id=inherited_thread_id,
            is_sample=is_sample,
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        return doc

    parsed = parse_file_bytes(content_bytes, filename)
    if parsed.email is not None:
        cleaned_body = strip_email_quotes(parsed.email.body_text)
        parsed.email.body_text = cleaned_body
        header_only = (
            f"Subject: {parsed.email.subject}\nFrom: {parsed.email.sender}\n"
            f"To: {', '.join(parsed.email.recipients)}\n"
            f"Date: {parsed.email.sent_at.isoformat() if parsed.email.sent_at else 'unknown'}"
        )
        parsed.extracted_text = f"{header_only}\n\n{cleaned_body}".strip()
        if parsed.chunks:
            parsed.chunks[0].text = parsed.extracted_text
    classification = classify_document(
        parsed,
        filename=filename,
        use_llm=use_llm_classifier,
        inherited_region=inherited_region,
        inherited_period=inherited_period,
    )

    thread_id = inherited_thread_id or (parsed.email.thread_id if parsed.email else None)
    doc = Document(
        source_type="email" if parsed.email is not None else source_type,
        filename=filename,
        file_type=parsed.file_type,
        content_hash=content_hash,
        file_path=raw_path,
        region=classification.region,
        reporting_period=classification.reporting_period,
        doc_type=classification.doc_type,
        data_category=classification.data_category,
        categories=classification.categories,
        metrics=classification.metrics,
        status="processed",
        extracted_text=parsed.extracted_text,
        metadata_json=parsed.metadata,
        parent_email_id=parent_email_id,
        thread_id=thread_id,
        source_reliability=classification.source_reliability,
        is_sample=is_sample,
    )
    db.add(doc)
    db.flush()

    if parsed.email is not None:
        em = EmailMetadata(
            document_id=doc.id,
            account_id=account_id,
            provider_message_id=provider_message_id,
            internet_message_id=parsed.email.internet_message_id,
            thread_id=parsed.email.thread_id,
            in_reply_to=parsed.email.in_reply_to,
            references_header=parsed.email.references_header,
            subject=parsed.email.subject,
            sender=parsed.email.sender,
            recipients=parsed.email.recipients,
            cc=parsed.email.cc,
            sent_at=parsed.email.sent_at,
            body_text=parsed.email.body_text,
        )
        db.add(em)

    for tbl in parsed.tables:
        db.add(
            ExtractedTable(
                document_id=doc.id,
                location_label=tbl.location_label,
                table_name=tbl.table_name,
                region=tbl.region if tbl.region != "unknown" else classification.region,
                reporting_period=(
                    tbl.reporting_period if tbl.reporting_period != "unknown" else classification.reporting_period
                ),
                units=tbl.units,
                currency=tbl.currency,
                columns_json=tbl.columns,
                rows_json=tbl.rows,
                row_count=len(tbl.rows),
            )
        )

    db.commit()
    db.refresh(doc)

    # Index chunks into VectorStore
    store = vector_store or get_vector_store()
    chunks = [
        VectorChunk(
            chunk_id=f"{doc.id}::{idx}",
            text=chunk.text,
            metadata={
                "document_id": doc.id,
                "filename": doc.filename,
                "source_type": doc.source_type,
                "region": doc.region,
                "reporting_period": doc.reporting_period,
                "doc_type": doc.doc_type,
                "categories": doc.categories,
                "location_label": chunk.location_label,
                "thread_id": doc.thread_id or "",
                "parent_email_id": doc.parent_email_id or "",
                "source_reliability": doc.source_reliability,
                "is_sample": doc.is_sample,
            },
        )
        for idx, chunk in enumerate(parsed.chunks)
        if chunk.text.strip()
    ]
    if chunks:
        try:
            store.add_chunks(chunks)
        except Exception as exc:
            logger.error("Failed to index chunks for %s: %s", doc.filename, exc)

    # Resolve content-identical / version supersession & update Knowledge Graph
    try:
        resolve_version_and_update_graph(db=db, doc=doc, vector_store=store)
    except Exception as exc:
        logger.warning("Graph/version resolution failed for %s: %s", doc.filename, exc)

    # Recursively ingest attachments linked to this email
    if parsed.email and parsed.email.attachments:
        for att in parsed.email.attachments:
            try:
                ingest_bytes(
                    db=db,
                    content_bytes=att.content_bytes,
                    filename=att.filename,
                    source_type="attachment",
                    parent_email_id=doc.id,
                    inherited_thread_id=thread_id,
                    inherited_region=doc.region,
                    inherited_period=doc.reporting_period,
                    account_id=account_id,
                    is_sample=is_sample,
                    use_llm_classifier=use_llm_classifier,
                    vector_store=store,
                )
            except Exception as exc:
                logger.warning("Attachment '%s' from email '%s' failed: %s", att.filename, doc.filename, exc)

    return doc


def ingest_api_email(
    db: Session,
    parsed_email: ParsedEmail,
    account_id: str,
    provider_message_id: str,
    labels: list[str] | None = None,
    use_llm_classifier: bool = False,
    vector_store: VectorStore | None = None,
) -> tuple[Document, int]:
    """Ingest a live email fetched from Gmail/Outlook API plus its attachments."""
    if parsed_email.internet_message_id:
        existing_meta = (
            db.query(EmailMetadata)
            .filter(
                EmailMetadata.account_id == account_id,
                EmailMetadata.internet_message_id == parsed_email.internet_message_id,
            )
            .first()
        )
        if existing_meta:
            existing_doc = db.query(Document).filter(Document.id == existing_meta.document_id).first()
            if existing_doc:
                return existing_doc, 0

    existing_provider = (
        db.query(EmailMetadata)
        .filter(
            EmailMetadata.account_id == account_id,
            EmailMetadata.provider_message_id == provider_message_id,
        )
        .first()
    )
    if existing_provider:
        existing_doc = db.query(Document).filter(Document.id == existing_provider.document_id).first()
        if existing_doc:
            return existing_doc, 0

    cleaned_body = strip_email_quotes(parsed_email.body_text)
    header_block = (
        f"Subject: {parsed_email.subject}\n"
        f"From: {parsed_email.sender}\n"
        f"To: {', '.join(parsed_email.recipients)}\n"
        f"Date: {parsed_email.sent_at.isoformat() if parsed_email.sent_at else 'unknown'}\n"
        f"Attachments: {', '.join(a.filename for a in parsed_email.attachments) if parsed_email.attachments else 'None'}"
    )
    full_text = f"{header_block}\n\n{cleaned_body}".strip()
    raw_bytes = full_text.encode("utf-8", errors="replace")
    content_hash = _sha256(raw_bytes)
    safe_subject = "".join(c if c.isalnum() or c in " -_" else "_" for c in parsed_email.subject)[:60].strip() or "email"
    virtual_filename = f"{safe_subject}_{provider_message_id[:8]}.eml.txt"
    raw_path = _save_raw_file(raw_bytes, content_hash, virtual_filename)

    from app.parsers.base import ParsedChunk, ParsedDocument

    pseudo_parsed = ParsedDocument(
        file_type="eml",
        extracted_text=full_text,
        chunks=[ParsedChunk(location_label=f"Email: {parsed_email.subject}", text=full_text)],
        email=parsed_email,
        metadata={"provider_message_id": provider_message_id, "labels": labels or []},
    )
    classification = classify_document(pseudo_parsed, filename=virtual_filename, use_llm=use_llm_classifier)

    doc = Document(
        id=str(uuid.uuid4()),
        source_type="email",
        filename=f"[Email] {parsed_email.subject}",
        file_type="eml",
        content_hash=content_hash,
        file_path=raw_path,
        region=classification.region,
        reporting_period=classification.reporting_period,
        doc_type="Email Conversation",
        data_category="unstructured",
        categories=classification.categories,
        metrics=classification.metrics,
        status="processed",
        extracted_text=full_text,
        metadata_json={"provider_message_id": provider_message_id, "labels": labels or []},
        thread_id=parsed_email.thread_id,
        source_reliability=0.75,
        is_sample=False,
    )
    db.add(doc)
    db.flush()

    db.add(
        EmailMetadata(
            document_id=doc.id,
            account_id=account_id,
            provider_message_id=provider_message_id,
            internet_message_id=parsed_email.internet_message_id,
            thread_id=parsed_email.thread_id,
            in_reply_to=parsed_email.in_reply_to,
            references_header=parsed_email.references_header,
            subject=parsed_email.subject,
            sender=parsed_email.sender,
            recipients=parsed_email.recipients,
            cc=parsed_email.cc,
            sent_at=parsed_email.sent_at,
            labels=labels or [],
            body_text=parsed_email.body_text,
        )
    )
    db.commit()
    db.refresh(doc)

    store = vector_store or get_vector_store()
    try:
        store.add_chunks(
            [
                VectorChunk(
                    chunk_id=f"{doc.id}::0",
                    text=full_text,
                    metadata={
                        "document_id": doc.id,
                        "filename": doc.filename,
                        "source_type": "email",
                        "region": doc.region,
                        "reporting_period": doc.reporting_period,
                        "doc_type": doc.doc_type,
                        "categories": doc.categories,
                        "location_label": f"Email: {parsed_email.subject}",
                        "thread_id": parsed_email.thread_id or "",
                        "source_reliability": 0.75,
                        "is_sample": False,
                    },
                )
            ]
        )
    except Exception as exc:
        logger.error("Vector indexing failed for Gmail message %s: %s", provider_message_id, exc)

    try:
        resolve_version_and_update_graph(db=db, doc=doc, vector_store=store)
    except Exception as exc:
        logger.warning("Graph update failed for Gmail message %s: %s", provider_message_id, exc)

    att_count = 0
    for att in parsed_email.attachments:
        ext = Path(att.filename).suffix.lower().lstrip(".")
        if ext not in SUPPORTED_EXTENSIONS:
            continue
        try:
            ingest_bytes(
                db=db,
                content_bytes=att.content_bytes,
                filename=att.filename,
                source_type="attachment",
                parent_email_id=doc.id,
                inherited_thread_id=parsed_email.thread_id,
                inherited_region=doc.region,
                inherited_period=doc.reporting_period,
                account_id=account_id,
                is_sample=False,
                use_llm_classifier=use_llm_classifier,
                vector_store=store,
            )
            att_count += 1
        except Exception as exc:
            logger.warning("Failed to ingest attachment %s: %s", att.filename, exc)

    return doc, att_count
