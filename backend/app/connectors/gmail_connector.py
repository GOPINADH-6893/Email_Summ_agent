from __future__ import annotations

import base64
import logging
import random
import time
from datetime import datetime, timezone
from email.utils import getaddresses, parsedate_to_datetime
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.connectors.base import SyncSummary
from app.core.config import get_settings
from app.db.models import EmailMetadata, MailAccount, SyncJob
from app.db.session import get_session_factory
from app.db.vector_store import get_vector_store
from app.parsers.base import ParsedAttachment, ParsedEmail
from app.parsers.email_parser import _strip_html
from app.services.ingestion_service import ingest_api_email

logger = logging.getLogger(__name__)


def _execute_with_backoff(request: Any, max_retries: int = 5) -> Any:
    """Execute a Gmail API request with exponential backoff on 403/429 rate limits."""
    for attempt in range(max_retries + 1):
        try:
            return request.execute()
        except HttpError as exc:
            status = getattr(exc.resp, "status", None)
            err_text = str(exc).lower()
            is_rate_limit = status == 429 or (
                status == 403
                and ("ratelimitexceeded" in err_text or "userratelimitexceeded" in err_text or "quota" in err_text)
            )
            if not is_rate_limit or attempt >= max_retries:
                raise
            delay = min(32.0, (2 ** attempt) * 1.5 + random.uniform(0.1, 0.8))
            logger.warning("Gmail API rate limit hit (attempt %d/%d); sleeping %.1fs", attempt + 1, max_retries, delay)
            time.sleep(delay)

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
_PKCE_STATE_VERIFIERS: dict[str, str] = {}


def _client_config(redirect_uri: str | None = None) -> dict[str, Any]:
    settings = get_settings()
    if (
        not settings.google_client_id
        or not settings.google_client_secret
        or settings.google_client_id.startswith("your_")
        or settings.google_client_secret.startswith("your_")
    ):
        raise ValueError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set to real OAuth credentials in backend/.env")
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri or settings.google_redirect_uri],
        }
    }


def _decode_b64url(data: str | None) -> bytes:
    if not data:
        return b""
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _header_map(headers: list[dict[str, str]]) -> dict[str, str]:
    return {h.get("name", "").lower(): h.get("value", "") for h in headers}


def _extract_parts(
    service: Any,
    user_id: str,
    msg_id: str,
    payload: dict[str, Any],
    plain_parts: list[str],
    html_parts: list[str],
    attachments: list[ParsedAttachment],
) -> None:
    mime_type = (payload.get("mimeType") or "").lower()
    filename = payload.get("filename") or ""
    body = payload.get("body") or {}

    if filename and (body.get("attachmentId") or body.get("data")):
        if body.get("data"):
            att_bytes = _decode_b64url(body["data"])
        else:
            att_resp = _execute_with_backoff(
                service.users()
                .messages()
                .attachments()
                .get(userId=user_id, messageId=msg_id, id=body["attachmentId"])
            )
            att_bytes = _decode_b64url(att_resp.get("data"))
        if att_bytes:
            attachments.append(
                ParsedAttachment(
                    filename=filename,
                    content_bytes=att_bytes,
                    content_type=mime_type or "application/octet-stream",
                )
            )
    elif mime_type == "text/plain" and body.get("data"):
        plain_parts.append(_decode_b64url(body["data"]).decode("utf-8", errors="replace"))
    elif mime_type == "text/html" and body.get("data"):
        html_parts.append(_decode_b64url(body["data"]).decode("utf-8", errors="replace"))

    for sub in payload.get("parts") or []:
        _extract_parts(service, user_id, msg_id, sub, plain_parts, html_parts, attachments)


class GmailConnector:
    """Personal & workspace Gmail OAuth2 + incremental historyId sync connector."""

    provider = "gmail"

    def get_authorization_url(self, state: str | None = None, redirect_uri: str | None = None) -> str:
        settings = get_settings()
        effective_redirect = redirect_uri or settings.google_redirect_uri
        flow = Flow.from_client_config(
            _client_config(effective_redirect),
            scopes=GMAIL_SCOPES,
            redirect_uri=effective_redirect,
        )
        auth_url, returned_state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
            state=state,
        )
        if flow.code_verifier and returned_state:
            _PKCE_STATE_VERIFIERS[returned_state] = flow.code_verifier
        return auth_url

    def handle_oauth_callback(
        self, code: str, state: str | None = None, redirect_uri: str | None = None
    ) -> dict[str, Any]:
        settings = get_settings()
        effective_redirect = redirect_uri or settings.google_redirect_uri
        verifier = _PKCE_STATE_VERIFIERS.pop(state, None) if state else None
        flow = Flow.from_client_config(
            _client_config(effective_redirect),
            scopes=GMAIL_SCOPES,
            redirect_uri=effective_redirect,
            code_verifier=verifier,
            autogenerate_code_verifier=False,
        )
        flow.fetch_token(code=code)
        creds = flow.credentials

        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        profile = service.users().getProfile(userId="me").execute()
        email_address = profile.get("emailAddress", "unknown@gmail.com")
        history_id = str(profile.get("historyId") or "")

        creds_dict = {
            "token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": list(creds.scopes or GMAIL_SCOPES),
        }
        return {
            "email_address": email_address,
            "credentials_json": creds_dict,
            "history_id": history_id,
        }

    def _build_credentials(self, account: MailAccount) -> Credentials:
        c = account.credentials_json or {}
        creds = Credentials(
            token=c.get("token"),
            refresh_token=c.get("refresh_token"),
            token_uri=c.get("token_uri") or "https://oauth2.googleapis.com/token",
            client_id=c.get("client_id"),
            client_secret=c.get("client_secret"),
            scopes=c.get("scopes") or GMAIL_SCOPES,
        )
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
        return creds

    def sync_messages(
        self,
        account_id: str,
        job_id: str,
        query_filter: str = "",
        max_messages: int = 1000,
        full_resync: bool = False,
    ) -> SyncSummary:
        SessionLocal = get_session_factory()
        db = SessionLocal()
        try:
            account = db.query(MailAccount).filter(MailAccount.id == account_id).first()
            job = db.query(SyncJob).filter(SyncJob.id == job_id).first()
            if not account or not job:
                raise ValueError("MailAccount or SyncJob not found")

            job.status = "running"
            db.commit()

            creds = self._build_credentials(account)
            # Persist refreshed token if changed
            if creds.token != (account.credentials_json or {}).get("token"):
                updated_creds = dict(account.credentials_json or {})
                updated_creds["token"] = creds.token
                account.credentials_json = updated_creds
                db.commit()

            service = build("gmail", "v1", credentials=creds, cache_discovery=False)
            profile = service.users().getProfile(userId="me").execute()
            latest_history_id = str(profile.get("historyId") or account.sync_cursor or "")

            message_ids: list[str] = []
            used_incremental = False

            # Incremental sync via historyId only when a previous sync completed and full_resync is False
            if account.sync_cursor and not query_filter.strip() and not full_resync:
                try:
                    page_token = None
                    while True:
                        hist = (
                            service.users()
                            .history()
                            .list(
                                userId="me",
                                startHistoryId=account.sync_cursor,
                                historyTypes=["messageAdded"],
                                pageToken=page_token,
                            )
                            .execute()
                        )
                        for rec in hist.get("history", []):
                            for added in rec.get("messagesAdded", []):
                                mid = (added.get("message") or {}).get("id")
                                if mid:
                                    message_ids.append(mid)
                        page_token = hist.get("nextPageToken")
                        if not page_token or len(message_ids) >= max_messages:
                            break
                    used_incremental = True
                except HttpError as exc:
                    if exc.resp.status == 404:
                        logger.info("Gmail historyId expired; falling back to list query.")
                        message_ids = []
                    else:
                        raise

            if not used_incremental:
                page_token = None
                while len(message_ids) < max_messages:
                    batch_limit = min(500, max_messages - len(message_ids))
                    list_kwargs: dict[str, Any] = {
                        "userId": "me",
                        "maxResults": batch_limit,
                        "pageToken": page_token,
                    }
                    if query_filter.strip():
                        list_kwargs["q"] = query_filter.strip()
                    resp = service.users().messages().list(**list_kwargs).execute()
                    for m in resp.get("messages", []):
                        if m.get("id"):
                            message_ids.append(m["id"])
                    page_token = resp.get("nextPageToken")
                    if not page_token:
                        break

            # Deduplicate message IDs preserving order and skip messages already stored in DB
            unique_ids = list(dict.fromkeys(message_ids))[:max_messages]
            existing_provider_ids = {
                row[0]
                for row in db.query(EmailMetadata.provider_message_id)
                .filter(
                    EmailMetadata.account_id == account_id,
                    EmailMetadata.provider_message_id.isnot(None),
                )
                .all()
            }
            pending_ids = [mid for mid in unique_ids if mid not in existing_provider_ids]
            skipped_count = len(unique_ids) - len(pending_ids)
            job.total_estimated = len(unique_ids)
            job.processed_count = skipped_count
            db.commit()

            vector_store = get_vector_store()
            processed = skipped_count
            new_emails = 0
            new_atts = 0

            for idx, msg_id in enumerate(pending_ids):
                if idx > 0:
                    time.sleep(0.08)
                try:
                    full_msg = _execute_with_backoff(
                        service.users().messages().get(userId="me", id=msg_id, format="full")
                    )
                    payload = full_msg.get("payload") or {}
                    headers = _header_map(payload.get("headers") or [])
                    subject = headers.get("subject") or "(No Subject)"
                    sender = headers.get("from") or ""
                    recipients = [addr for _, addr in getaddresses([headers.get("to", "")]) if addr]
                    cc = [addr for _, addr in getaddresses([headers.get("cc", "")]) if addr]
                    internet_msg_id = headers.get("message-id")
                    in_reply_to = headers.get("in-reply-to")
                    references = headers.get("references")

                    sent_at = None
                    if headers.get("date"):
                        try:
                            sent_at = parsedate_to_datetime(headers["date"])
                        except Exception:
                            sent_at = None
                    if sent_at is None and full_msg.get("internalDate"):
                        sent_at = datetime.fromtimestamp(int(full_msg["internalDate"]) / 1000.0, tz=timezone.utc)

                    plain_parts: list[str] = []
                    html_parts: list[str] = []
                    attachments: list[ParsedAttachment] = []
                    _extract_parts(service, "me", msg_id, payload, plain_parts, html_parts, attachments)

                    body_text = "\n".join(plain_parts).strip()
                    if not body_text and html_parts:
                        body_text = _strip_html("\n".join(html_parts))

                    parsed_email = ParsedEmail(
                        subject=subject,
                        sender=sender,
                        recipients=recipients,
                        cc=cc,
                        sent_at=sent_at,
                        internet_message_id=internet_msg_id,
                        thread_id=full_msg.get("threadId"),
                        in_reply_to=in_reply_to,
                        references_header=references,
                        body_text=body_text,
                        attachments=attachments,
                    )
                    _, att_added = ingest_api_email(
                        db=db,
                        parsed_email=parsed_email,
                        account_id=account_id,
                        provider_message_id=msg_id,
                        labels=full_msg.get("labelIds") or [],
                        use_llm_classifier=False,  # Fast rule classification during bulk sync
                        vector_store=vector_store,
                    )
                    new_emails += 1
                    new_atts += att_added
                except Exception as exc:
                    logger.warning("Failed to ingest Gmail message %s: %s", msg_id, exc)
                finally:
                    processed += 1
                    if processed % 10 == 0 or processed == len(unique_ids):
                        job.processed_count = processed
                        job.new_emails_count = new_emails
                        job.new_attachments_count = new_atts
                        db.commit()

            account.sync_cursor = latest_history_id or account.sync_cursor
            account.last_synced_at = datetime.now(timezone.utc)
            job.status = "completed"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()

            return SyncSummary(
                processed_count=processed,
                new_emails_count=new_emails,
                new_attachments_count=new_atts,
                new_cursor=account.sync_cursor,
            )
        except Exception as exc:
            logger.exception("Gmail sync job %s failed", job_id)
            job = db.query(SyncJob).filter(SyncJob.id == job_id).first()
            if job:
                job.status = "failed"
                job.error_message = str(exc)
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
            raise
        finally:
            db.close()

    def fetch_live_query(self, db: Any, query: str, max_results: int = 25) -> dict[str, Any]:
        """On-demand just-in-time fetch for LangGraph agent when fresh mailbox emails are needed."""
        accounts = db.query(MailAccount).filter(MailAccount.provider == "gmail").all()
        if not accounts:
            return {"connected": False, "message": "No Gmail account connected yet.", "fetched_emails": 0, "fetched_attachments": 0}

        total_emails = 0
        total_atts = 0
        vector_store = get_vector_store()
        for account in accounts:
            creds = self._build_credentials(account)
            service = build("gmail", "v1", credentials=creds, cache_discovery=False)
            resp = _execute_with_backoff(
                service.users().messages().list(userId="me", q=query, maxResults=min(max_results, 100))
            )
            for m in resp.get("messages", []):
                msg_id = m.get("id")
                if not msg_id:
                    continue
                full_msg = _execute_with_backoff(
                    service.users().messages().get(userId="me", id=msg_id, format="full")
                )
                payload = full_msg.get("payload") or {}
                headers = _header_map(payload.get("headers") or [])
                subject = headers.get("subject") or "(No Subject)"
                sender = headers.get("from") or ""
                recipients = [addr for _, addr in getaddresses([headers.get("to", "")]) if addr]
                cc = [addr for _, addr in getaddresses([headers.get("cc", "")]) if addr]
                sent_at = None
                if headers.get("date"):
                    try:
                        sent_at = parsedate_to_datetime(headers["date"])
                    except Exception:
                        sent_at = None
                plain_parts: list[str] = []
                html_parts: list[str] = []
                attachments: list[ParsedAttachment] = []
                _extract_parts(service, "me", msg_id, payload, plain_parts, html_parts, attachments)
                body_text = "\n".join(plain_parts).strip() or _strip_html("\n".join(html_parts))
                parsed_email = ParsedEmail(
                    subject=subject,
                    sender=sender,
                    recipients=recipients,
                    cc=cc,
                    sent_at=sent_at,
                    internet_message_id=headers.get("message-id"),
                    thread_id=full_msg.get("threadId"),
                    in_reply_to=headers.get("in-reply-to"),
                    references_header=headers.get("references"),
                    body_text=body_text,
                    attachments=attachments,
                )
                _, att_added = ingest_api_email(
                    db=db,
                    parsed_email=parsed_email,
                    account_id=account.id,
                    provider_message_id=msg_id,
                    labels=full_msg.get("labelIds") or [],
                    use_llm_classifier=False,
                    vector_store=vector_store,
                )
                total_emails += 1
                total_atts += att_added
        return {"connected": True, "fetched_emails": total_emails, "fetched_attachments": total_atts}
