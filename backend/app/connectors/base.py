from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class SyncSummary:
    processed_count: int
    new_emails_count: int
    new_attachments_count: int
    new_cursor: str | None = None


class MailConnector(Protocol):
    """Modular mail connector protocol (Gmail now, Outlook Graph pluggable later)."""

    provider: str

    def get_authorization_url(self, state: str | None = None) -> str: ...
    def handle_oauth_callback(self, code: str) -> dict: ...
    def sync_messages(
        self,
        account_id: str,
        job_id: str,
        query_filter: str = "",
        max_messages: int = 1000,
    ) -> SyncSummary: ...
