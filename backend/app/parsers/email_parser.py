from __future__ import annotations

import email
import html
import io
import re
from email import policy
from email.utils import getaddresses, parsedate_to_datetime

from app.parsers.base import ParsedAttachment, ParsedChunk, ParsedDocument, ParsedEmail

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_address_list(header_val: str | None) -> list[str]:
    if not header_val:
        return []
    return [addr for _, addr in getaddresses([header_val]) if addr]


def parse_eml(content_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse .eml RFC-2822 email preserving headers, thread linkage, body, and attachments."""
    msg = email.message_from_bytes(content_bytes, policy=policy.default)
    subject = str(msg.get("Subject") or "(No Subject)")
    sender = str(msg.get("From") or "")
    recipients = _parse_address_list(msg.get("To"))
    cc = _parse_address_list(msg.get("Cc"))
    message_id = msg.get("Message-ID")
    in_reply_to = msg.get("In-Reply-To")
    references = msg.get("References")

    sent_at = None
    raw_date = msg.get("Date")
    if raw_date:
        try:
            sent_at = parsedate_to_datetime(raw_date)
        except Exception:
            sent_at = None

    # Derive stable thread_id from root Reference -> In-Reply-To -> Message-ID
    thread_id = None
    if references:
        first_ref = references.strip().split()[0]
        thread_id = first_ref
    elif in_reply_to:
        thread_id = in_reply_to.strip()
    elif message_id:
        thread_id = message_id.strip()

    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[ParsedAttachment] = []

    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get_content_disposition() or "").lower()
            ctype = str(part.get_content_type() or "").lower()
            att_name = part.get_filename()

            if disp == "attachment" or att_name:
                payload = part.get_payload(decode=True)
                if payload:
                    attachments.append(
                        ParsedAttachment(
                            filename=att_name or "attachment.bin",
                            content_bytes=payload,
                            content_type=ctype,
                        )
                    )
            elif ctype == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    plain_parts.append(payload.decode(charset, errors="replace"))
            elif ctype == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    html_parts.append(payload.decode(charset, errors="replace"))
    else:
        payload = msg.get_payload(decode=True) or b""
        charset = msg.get_content_charset() or "utf-8"
        text_val = payload.decode(charset, errors="replace")
        if msg.get_content_type() == "text/html":
            html_parts.append(text_val)
        else:
            plain_parts.append(text_val)

    body_text = "\n".join(plain_parts).strip()
    if not body_text and html_parts:
        body_text = _strip_html("\n".join(html_parts))

    header_block = (
        f"Subject: {subject}\n"
        f"From: {sender}\n"
        f"To: {', '.join(recipients)}\n"
        f"Date: {sent_at.isoformat() if sent_at else 'unknown'}\n"
        f"Attachments: {', '.join(a.filename for a in attachments) if attachments else 'None'}"
    )
    full_text = f"{header_block}\n\n{body_text}".strip()

    parsed_email = ParsedEmail(
        subject=subject,
        sender=sender,
        recipients=recipients,
        cc=cc,
        sent_at=sent_at,
        internet_message_id=message_id.strip() if message_id else None,
        thread_id=thread_id,
        in_reply_to=in_reply_to.strip() if in_reply_to else None,
        references_header=references,
        body_text=body_text,
        attachments=attachments,
    )
    return ParsedDocument(
        file_type="eml",
        extracted_text=full_text,
        chunks=[ParsedChunk(location_label=f"Email: {subject}", text=full_text)],
        email=parsed_email,
        metadata={"attachment_count": len(attachments), "thread_id": thread_id},
    )


def parse_msg(content_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse Outlook .msg binary file via extract-msg."""
    import extract_msg

    msg = extract_msg.Message(io.BytesIO(content_bytes))
    try:
        subject = msg.subject or "(No Subject)"
        sender = msg.sender or ""
        to_list = [x.strip() for x in (msg.to or "").split(";") if x.strip()]
        cc_list = [x.strip() for x in (msg.cc or "").split(";") if x.strip()]
        body_text = (msg.body or "").strip()
        sent_at = msg.date if hasattr(msg, "date") else None
        message_id = getattr(msg, "messageId", None)

        attachments: list[ParsedAttachment] = []
        for att in getattr(msg, "attachments", []):
            att_name = getattr(att, "longFilename", None) or getattr(att, "shortFilename", None) or "attachment.bin"
            data = getattr(att, "data", None)
            if isinstance(data, bytes):
                attachments.append(ParsedAttachment(filename=att_name, content_bytes=data))

        header_block = f"Subject: {subject}\nFrom: {sender}\nTo: {', '.join(to_list)}\nDate: {sent_at}"
        full_text = f"{header_block}\n\n{body_text}".strip()

        parsed_email = ParsedEmail(
            subject=subject,
            sender=sender,
            recipients=to_list,
            cc=cc_list,
            sent_at=sent_at if hasattr(sent_at, "isoformat") else None,
            internet_message_id=message_id,
            thread_id=message_id,
            body_text=body_text,
            attachments=attachments,
        )
        return ParsedDocument(
            file_type="msg",
            extracted_text=full_text,
            chunks=[ParsedChunk(location_label=f"Email: {subject}", text=full_text)],
            email=parsed_email,
            metadata={"attachment_count": len(attachments)},
        )
    finally:
        msg.close()
