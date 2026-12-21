from __future__ import annotations

import io
from docx import Document as DocxDocument

from app.parsers.base import ParsedChunk, ParsedDocument, ParsedTable


def parse_docx(content_bytes: bytes, filename: str, ext: str = "docx") -> ParsedDocument:
    """Parse Word documents extracting paragraphs and embedded tables."""
    doc = DocxDocument(io.BytesIO(content_bytes))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    tables: list[ParsedTable] = []
    chunks: list[ParsedChunk] = []

    # Group paragraphs into ~1200-char chunks to preserve context
    buf: list[str] = []
    buf_len = 0
    sec_num = 1
    for para in paragraphs:
        buf.append(para)
        buf_len += len(para)
        if buf_len >= 1200:
            chunks.append(ParsedChunk(location_label=f"Section {sec_num}", text="\n".join(buf)))
            sec_num += 1
            buf, buf_len = [], 0
    if buf:
        chunks.append(ParsedChunk(location_label=f"Section {sec_num}", text="\n".join(buf)))

    for t_idx, tbl in enumerate(doc.tables, start=1):
        raw_rows = [[c.text.strip() for c in row.cells] for row in tbl.rows]
        if len(raw_rows) >= 2:
            headers = [h if h else f"col_{i}" for i, h in enumerate(raw_rows[0])]
            rows = [{headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))} for r in raw_rows[1:]]
            loc = f"Document Table {t_idx}"
            tables.append(
                ParsedTable(
                    location_label=loc,
                    table_name=f"{filename}_{loc}",
                    columns=headers,
                    rows=rows,
                )
            )

    return ParsedDocument(
        file_type=ext,
        extracted_text="\n".join(paragraphs),
        chunks=chunks,
        tables=tables,
        metadata={"paragraph_count": len(paragraphs), "table_count": len(tables)},
    )


def parse_txt(content_bytes: bytes, filename: str) -> ParsedDocument:
    text = content_bytes.decode("utf-8", errors="replace")
    chunks: list[ParsedChunk] = []
    step = 1500
    for i in range(0, max(1, len(text)), step):
        part = text[i : i + step].strip()
        if part:
            chunks.append(ParsedChunk(location_label=f"Excerpt {i // step + 1}", text=part))
    return ParsedDocument(
        file_type="txt",
        extracted_text=text,
        chunks=chunks,
        tables=[],
        metadata={"char_count": len(text)},
    )
