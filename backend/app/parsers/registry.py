from __future__ import annotations

from pathlib import Path

from app.parsers.base import ParsedDocument
from app.parsers.docx_parser import parse_docx, parse_txt
from app.parsers.email_parser import parse_eml, parse_msg
from app.parsers.excel_parser import parse_csv, parse_excel
from app.parsers.pdf_parser import parse_pdf
from app.parsers.ppt_parser import parse_pptx

SUPPORTED_EXTENSIONS = {"pdf", "xlsx", "xls", "pptx", "ppt", "docx", "doc", "eml", "msg", "txt", "csv"}


def parse_file_bytes(content_bytes: bytes, filename: str) -> ParsedDocument:
    """Dispatch raw file bytes to the appropriate structure-preserving parser."""
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file type '.{ext}' for file '{filename}'.")

    if ext == "pdf":
        return parse_pdf(content_bytes, filename)
    if ext in {"xlsx", "xls"}:
        return parse_excel(content_bytes, filename, ext)
    if ext in {"pptx", "ppt"}:
        return parse_pptx(content_bytes, filename, ext)
    if ext in {"docx", "doc"}:
        return parse_docx(content_bytes, filename, ext)
    if ext == "eml":
        return parse_eml(content_bytes, filename)
    if ext == "msg":
        return parse_msg(content_bytes, filename)
    if ext == "csv":
        return parse_csv(content_bytes, filename)
    return parse_txt(content_bytes, filename)
