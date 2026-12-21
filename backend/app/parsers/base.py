from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class ParsedTable:
    location_label: str
    table_name: str
    columns: list[str]
    rows: list[dict[str, Any]]
    units: str = ""
    currency: str = ""
    reporting_period: str = "unknown"
    region: str = "unknown"


@dataclass
class ParsedAttachment:
    filename: str
    content_bytes: bytes
    content_type: str = "application/octet-stream"


@dataclass
class ParsedEmail:
    subject: str
    sender: str
    recipients: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    sent_at: datetime | None = None
    internet_message_id: str | None = None
    thread_id: str | None = None
    in_reply_to: str | None = None
    references_header: str | None = None
    body_text: str = ""
    attachments: list[ParsedAttachment] = field(default_factory=list)


@dataclass
class ParsedChunk:
    location_label: str
    text: str


@dataclass
class ParsedDocument:
    file_type: str
    extracted_text: str
    chunks: list[ParsedChunk] = field(default_factory=list)
    tables: list[ParsedTable] = field(default_factory=list)
    email: ParsedEmail | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
