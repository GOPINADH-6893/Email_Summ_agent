from __future__ import annotations

import io
from pptx import Presentation

from app.parsers.base import ParsedChunk, ParsedDocument, ParsedTable


def parse_pptx(content_bytes: bytes, filename: str, ext: str = "pptx") -> ParsedDocument:
    """Parse PowerPoint slide-by-slide extracting titles, body text, speaker notes, and tables."""
    prs = Presentation(io.BytesIO(content_bytes))
    chunks: list[ParsedChunk] = []
    tables: list[ParsedTable] = []
    slide_texts: list[str] = []

    for idx, slide in enumerate(prs.slides, start=1):
        loc = f"Slide {idx}"
        parts: list[str] = [f"[{loc}]"]
        t_idx = 0

        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = "\n".join(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip())
                if txt:
                    parts.append(txt)
            if shape.has_table:
                t_idx += 1
                tbl = shape.table
                raw_rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
                if len(raw_rows) >= 2:
                    headers = [h if h else f"col_{i}" for i, h in enumerate(raw_rows[0])]
                    rows = []
                    for r in raw_rows[1:]:
                        rows.append({headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))})
                    t_loc = f"{loc} Table {t_idx}"
                    tables.append(
                        ParsedTable(
                            location_label=t_loc,
                            table_name=f"{filename}_{t_loc}",
                            columns=headers,
                            rows=rows,
                        )
                    )
                    parts.append(f"Table ({t_loc}): " + " | ".join(headers))

        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"Speaker Notes: {notes}")

        block = "\n".join(parts)
        chunks.append(ParsedChunk(location_label=loc, text=block))
        slide_texts.append(block)

    return ParsedDocument(
        file_type=ext,
        extracted_text="\n\n".join(slide_texts),
        chunks=chunks,
        tables=tables,
        metadata={"slide_count": len(prs.slides)},
    )
