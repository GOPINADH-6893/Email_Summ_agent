from __future__ import annotations

import io
import re
from typing import Any

import pandas as pd

from app.parsers.base import ParsedChunk, ParsedDocument, ParsedTable

_CURRENCY_RE = re.compile(r"\b(USD|CNY|RMB|EUR|GBP|JPY|\$|¥|€)\b", re.IGNORECASE)
_UNITS_RE = re.compile(r"\b(units?|cases?|packs?|boxes?|kg|tons?|mt|k\s*units?|millions?|thousands?)\b", re.IGNORECASE)


def _clean_cell(val: Any) -> Any:
    if pd.isna(val):
        return None
    if hasattr(val, "item"):
        return val.item()
    return val


def _detect_hints(text: str) -> tuple[str, str]:
    currency = ""
    units = ""
    cm = _CURRENCY_RE.search(text)
    if cm:
        currency = cm.group(1).upper()
    um = _UNITS_RE.search(text)
    if um:
        units = um.group(1)
    return currency, units


def _df_to_parsed_table(df: pd.DataFrame, location_label: str, table_name: str, context_text: str = "") -> ParsedTable | None:
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.empty:
        return None
    columns = [str(c).strip() if str(c).strip() else f"col_{i}" for i, c in enumerate(df.columns)]
    df.columns = columns
    rows: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        row_dict = {col: _clean_cell(row[col]) for col in columns}
        if any(v is not None and str(v).strip() != "" for v in row_dict.values()):
            rows.append(row_dict)
    if not rows:
        return None

    header_blob = " ".join(columns) + " " + context_text
    currency, units = _detect_hints(header_blob)
    return ParsedTable(
        location_label=location_label,
        table_name=table_name,
        columns=columns,
        rows=rows,
        units=units,
        currency=currency,
    )


def parse_excel(content_bytes: bytes, filename: str, ext: str) -> ParsedDocument:
    """Parse .xlsx/.xls workbooks sheet-by-sheet preserving exact numeric tables."""
    engine = "xlrd" if ext == "xls" else "openpyxl"
    bio = io.BytesIO(content_bytes)
    xl = pd.ExcelFile(bio, engine=engine)

    tables: list[ParsedTable] = []
    chunks: list[ParsedChunk] = []
    text_parts: list[str] = []

    for sheet_name in xl.sheet_names:
        bio.seek(0)
        raw_df = pd.read_excel(bio, sheet_name=sheet_name, header=None, engine=engine)
        if raw_df.dropna(how="all").empty:
            continue

        # Detect header row: first row with >= 2 non-null values and mostly strings
        header_idx = 0
        preamble_lines: list[str] = []
        for idx in range(min(6, len(raw_df))):
            row_vals = [v for v in raw_df.iloc[idx].tolist() if pd.notna(v) and str(v).strip() != ""]
            if len(row_vals) >= 2 and sum(isinstance(v, str) for v in row_vals) >= len(row_vals) / 2:
                header_idx = idx
                break
            if row_vals:
                preamble_lines.append(" | ".join(str(v) for v in row_vals))

        bio.seek(0)
        df = pd.read_excel(bio, sheet_name=sheet_name, header=header_idx, engine=engine)
        preamble = "\n".join(preamble_lines)
        loc = f"Sheet: {sheet_name}"
        table = _df_to_parsed_table(df, location_label=loc, table_name=sheet_name, context_text=preamble)
        if table:
            tables.append(table)

        preview_md = df.dropna(how="all").head(40).to_string(index=False)
        section_text = f"[{loc}]\n"
        if preamble:
            section_text += f"Context: {preamble}\n"
        section_text += preview_md
        chunks.append(ParsedChunk(location_label=loc, text=section_text))
        text_parts.append(section_text)

    return ParsedDocument(
        file_type=ext,
        extracted_text="\n\n".join(text_parts),
        chunks=chunks,
        tables=tables,
        metadata={"sheet_count": len(xl.sheet_names), "sheets": xl.sheet_names},
    )


def parse_csv(content_bytes: bytes, filename: str) -> ParsedDocument:
    """Parse CSV preserving structured table and summary text."""
    text = content_bytes.decode("utf-8", errors="replace")
    df = pd.read_csv(io.StringIO(text))
    table = _df_to_parsed_table(df, location_label="CSV Table", table_name=filename)
    preview = df.head(50).to_string(index=False)
    return ParsedDocument(
        file_type="csv",
        extracted_text=preview,
        chunks=[ParsedChunk(location_label="CSV Table", text=preview)],
        tables=[table] if table else [],
        metadata={"row_count": len(df)},
    )
