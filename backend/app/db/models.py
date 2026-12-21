from __future__ import annotations

import uuid
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class MailAccount(Base):
    """Connected mail account (Gmail OAuth2, extensible to Outlook Graph)."""

    __tablename__ = "mail_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(32), index=True)  # gmail | outlook
    email_address: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    credentials_json: Mapped[dict] = mapped_column(JSON, default=dict)
    sync_cursor: Mapped[str | None] = mapped_column(String(255), nullable=True)  # Gmail historyId / Graph deltaLink
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    sync_jobs: Mapped[list["SyncJob"]] = relationship(back_populates="account", cascade="all, delete-orphan")


class SyncJob(Base):
    """Background mail synchronization progress tracker."""

    __tablename__ = "sync_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    account_id: Mapped[str] = mapped_column(ForeignKey("mail_accounts.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)  # pending|running|completed|failed
    query_filter: Mapped[str] = mapped_column(String(512), default="")
    total_estimated: Mapped[int] = mapped_column(Integer, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, default=0)
    new_emails_count: Mapped[int] = mapped_column(Integer, default=0)
    new_attachments_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    account: Mapped["MailAccount"] = relationship(back_populates="sync_jobs")


class Document(Base):
    """Ingested email, attachment, or manually uploaded business document."""

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_type: Mapped[str] = mapped_column(String(32), index=True)  # email | attachment | manual_upload
    filename: Mapped[str] = mapped_column(String(512))
    file_type: Mapped[str] = mapped_column(String(32), index=True)  # eml|msg|pdf|xlsx|xls|pptx|ppt|docx|doc|csv|txt
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    normalized_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    family_key: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    superseded_by_doc_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    supersession_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    file_path: Mapped[str] = mapped_column(String(1024))

    region: Mapped[str] = mapped_column(String(128), default="unknown", index=True)
    reporting_period: Mapped[str] = mapped_column(String(64), default="unknown", index=True)
    doc_type: Mapped[str] = mapped_column(String(128), default="unknown", index=True)
    data_category: Mapped[str] = mapped_column(String(64), default="unstructured")  # structured | unstructured | hybrid
    categories: Mapped[list] = mapped_column(JSON, default=list)
    metrics: Mapped[list] = mapped_column(JSON, default=list)

    status: Mapped[str] = mapped_column(String(32), default="processed", index=True)  # pending|processed|failed
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    parent_email_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    thread_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    source_reliability: Mapped[float] = mapped_column(Float, default=0.8)
    is_sample: Mapped[bool] = mapped_column(default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)

    email_meta: Mapped["EmailMetadata | None"] = relationship(
        back_populates="document", cascade="all, delete-orphan", uselist=False
    )
    tables: Mapped[list["ExtractedTable"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class EmailMetadata(Base):
    """Email headers, conversation threading, and body metadata."""

    __tablename__ = "email_metadata"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), unique=True, index=True
    )
    account_id: Mapped[str | None] = mapped_column(
        ForeignKey("mail_accounts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    internet_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    thread_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(512), nullable=True)
    references_header: Mapped[str | None] = mapped_column(Text, nullable=True)
    subject: Mapped[str] = mapped_column(String(1024), default="(No Subject)")
    sender: Mapped[str] = mapped_column(String(512), default="")
    recipients: Mapped[list] = mapped_column(JSON, default=list)
    cc: Mapped[list] = mapped_column(JSON, default=list)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    labels: Mapped[list] = mapped_column(JSON, default=list)
    body_text: Mapped[str] = mapped_column(Text, default="")

    document: Mapped["Document"] = relationship(back_populates="email_meta")


class ExtractedTable(Base):
    """Structured table extracted from Excel, CSV, PDF, or PPTX."""

    __tablename__ = "extracted_tables"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    location_label: Mapped[str] = mapped_column(String(255), default="")  # e.g. "Sheet: Sales" or "Page 3"
    table_name: Mapped[str] = mapped_column(String(255), default="")
    region: Mapped[str] = mapped_column(String(128), default="unknown", index=True)
    reporting_period: Mapped[str] = mapped_column(String(64), default="unknown", index=True)
    units: Mapped[str] = mapped_column(String(64), default="")
    currency: Mapped[str] = mapped_column(String(32), default="")
    columns_json: Mapped[list] = mapped_column(JSON, default=list)
    rows_json: Mapped[list] = mapped_column(JSON, default=list)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    document: Mapped["Document"] = relationship(back_populates="tables")


class MeetingBrief(Base):
    """Generated structured meeting preparation brief."""

    __tablename__ = "meeting_briefs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    region: Mapped[str] = mapped_column(String(128), index=True)
    reporting_period: Mapped[str] = mapped_column(String(64), default="latest")
    meeting_context: Mapped[str] = mapped_column(Text, default="")
    thread_id: Mapped[str] = mapped_column(String(128), index=True)
    brief_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class AgentMemory(Base):
    """Long-term regional/user memory persisted across conversations."""

    __tablename__ = "agent_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    scope: Mapped[str] = mapped_column(String(128), index=True)  # e.g. "region:China", "global"
    memory_key: Mapped[str] = mapped_column(String(255), index=True)
    content: Mapped[str] = mapped_column(Text)
    source_brief_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class GraphNode(Base):
    """Node in the Email-Attachment-Entity Knowledge Graph."""

    __tablename__ = "graph_nodes"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)  # e.g. "doc:<uuid>", "email:<uuid>", "entity:region:China"
    node_type: Mapped[str] = mapped_column(String(64), index=True)  # Person | Thread | Email | Document | Entity
    label: Mapped[str] = mapped_column(String(512))
    ref_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    properties_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class GraphEdge(Base):
    """Directed typed edge connecting emails, threads, attachments, versions, and entities."""

    __tablename__ = "graph_edges"
    __table_args__ = (
        UniqueConstraint("source_id", "target_id", "edge_type", name="uq_graph_edge_triple"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_id: Mapped[str] = mapped_column(ForeignKey("graph_nodes.id", ondelete="CASCADE"), index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("graph_nodes.id", ondelete="CASCADE"), index=True)
    edge_type: Mapped[str] = mapped_column(String(64), index=True)
    # SENT | RECEIVED | PART_OF | REPLIES_TO | HAS_ATTACHMENT | SAME_CONTENT_AS | SUPERSEDES | CONFLICTS_WITH | MENTIONS
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    properties_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
