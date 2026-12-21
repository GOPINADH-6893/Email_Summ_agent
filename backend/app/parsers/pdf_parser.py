from __future__ import annotations

import io
import pdfplumber

from app.parsers.base import ParsedChunk, ParsedDocument, ParsedTable


def parse_pdf(content_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse PDF page-by-page extracting text and structured tables."""
    chunks: list[ParsedChunk] = []
    tables: list[ParsedTable] = []
    all_pages_text: list[str] = []

    with pdfplumber.open(io.BytesIO(content_bytes)) as pdf:
        page_count = len(pdf.pages)
        for idx, page in enumerate(pdf.pages, start=1):
            loc = f"Page {idx}"
            page_text = (page.extract_text() or "").strip()

            extracted_tables = page.extract_tables() or []
            table_summaries: list[str] = []
            for t_idx, raw_table in enumerate(extracted_tables, start=1):
                cleaned = [[(c or "").strip() for c in row] for row in raw_table if any(c for c in row)]
                if len(cleaned) < 2:
                    continue
                headers = [h if h else f"col_{i}" for i, h in enumerate(cleaned[0])]
                rows = []
                for r in cleaned[1:]:
                    padded = r + [""] * (len(headers) - len(r))
                    rows.append({headers[i]: padded[i] for i in range(len(headers))})
                if rows:
                    t_loc = f"{loc} Table {t_idx}"
                    tables.append(
                        ParsedTable(
                            location_label=t_loc,
                            table_name=f"{filename}_{t_loc}",
                            columns=headers,
                            rows=rows,
                        )
                    )
                    table_summaries.append(f"[{t_loc}] Columns: {', '.join(headers)} ({len(rows)} rows)")

            combined = f"[{loc}]\n{page_text}"
            if table_summaries:
                combined += "\n" + "\n".join(table_summaries)
            if page_text or table_summaries:
                chunks.append(ParsedChunk(location_label=loc, text=combined))
                all_pages_text.append(combined)

    return ParsedDocument(
        file_type="pdf",
        extracted_text="\n\n".join(all_pages_text),
        chunks=chunks,
        tables=tables,
        metadata={"page_count": page_count},
    )
