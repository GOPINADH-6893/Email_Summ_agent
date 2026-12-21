from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.db.models import Document, ExtractedTable, GraphEdge

_NUM_CLEAN_RE = re.compile(r"[,$¥€£\s]")


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)) and not pd.isna(val):
        return float(val)
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "null", "n/a", "-", "--"}:
        return None
    is_pct = s.endswith("%")
    s = _NUM_CLEAN_RE.sub("", s.rstrip("%"))
    try:
        num = float(s)
        return num
    except ValueError:
        return None


def _classify_col(col_name: str) -> str | None:
    c = col_name.lower()
    if any(k in c for k in ("period", "month", "quarter", "date", "week", "year")):
        return "period"
    if any(k in c for k in ("sales_value", "sales value", "revenue", "value", "net_sales", "gmv")):
        return "value"
    if any(k in c for k in ("volume", "units", "packs", "cases", "qty", "quantity", "shipments")):
        return "volume"
    if any(k in c for k in ("doh", "days_on_hand", "days on hand", "cover", "inventory", "stock")):
        return "inventory"
    if any(k in c for k in ("segment", "product", "brand", "sku", "channel", "city", "province", "distributor", "category")):
        return "dimension"
    return None


@dataclass
class TableSummary:
    table_id: str
    document_id: str
    filename: str
    location_label: str
    region: str
    reporting_period: str
    units: str
    currency: str
    row_count: int
    metrics_computed: dict[str, Any] = field(default_factory=dict)
    period_comparisons: list[dict[str, Any]] = field(default_factory=list)
    segment_drivers: list[dict[str, Any]] = field(default_factory=list)
    anomalies: list[str] = field(default_factory=list)
    data_quality_notes: list[str] = field(default_factory=list)


_CATEGORY_TABLE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "HCP Insights": ("hcp", "physician", "doctor", "kol", "medical", "hospital", "clinic", "prescrib", "speaker", "cme"),
    "Inventory": ("inventory", "stock", "doh", "days_on_hand", "days on hand", "cover"),
    "Value": ("value", "revenue", "net_sales", "sales value", "gmv", "asp", "margin"),
    "Volume": ("volume", "units", "packs", "cases", "qty", "quantity", "shipments"),
    "Sales Performance": ("sales", "revenue", "target", "attainment", "value", "volume"),
    "Market Updates": ("market", "share", "competitor", "vbp", "tender", "price"),
    "Regional Feedback": ("feedback", "region", "city", "province", "distributor", "team"),
    "Business Risks": ("risk", "shortage", "delay", "overstock", "stockout", "doh"),
    "Opportunities": ("opportunity", "upside", "launch", "growth", "tier-2", "tier 2"),
}


def _table_matches_categories(tbl: ExtractedTable, doc: Document, focus_categories: list[str]) -> bool:
    doc_cats = {str(c).strip().lower() for c in (doc.categories or [])}
    wanted_low = {c.strip().lower() for c in focus_categories if c.strip()}
    if doc_cats & wanted_low:
        return True
    blob = " ".join(
        [
            doc.filename or "",
            tbl.table_name or "",
            tbl.location_label or "",
            " ".join(str(col) for col in (tbl.columns_json or [])),
        ]
    ).lower()
    for cat in focus_categories:
        for kw in _CATEGORY_TABLE_KEYWORDS.get(cat, (cat.lower(),)):
            if kw in blob:
                return True
    return False


def analyze_region_tables(
    db: Session,
    region: str = "",
    reporting_period: str = "",
    focus_categories: list[str] | None = None,
) -> dict[str, Any]:
    """Run deterministic Pandas quantitative analysis across latest (non-superseded) extracted tables."""
    q = (
        db.query(ExtractedTable, Document)
        .join(Document, ExtractedTable.document_id == Document.id)
        .filter(Document.is_latest.is_(True))
    )
    if region and region.lower() not in {"all", "unknown", ""}:
        q = q.filter(
            (ExtractedTable.region.ilike(f"%{region}%")) | (Document.region.ilike(f"%{region}%"))
        )
    if reporting_period and reporting_period.lower() not in {"all", "latest", "unknown", ""}:
        q = q.filter(
            (ExtractedTable.reporting_period.ilike(f"%{reporting_period}%"))
            | (Document.reporting_period.ilike(f"%{reporting_period}%"))
            | (ExtractedTable.reporting_period == "unknown")
        )

    records = q.order_by(Document.created_at.desc()).all()
    if focus_categories:
        records = [(tbl, doc) for tbl, doc in records if _table_matches_categories(tbl, doc, focus_categories)]
    if not records:
        return {
            "tables_analyzed": 0,
            "summary": "No structured tables found matching the selected region, period, and focus topics.",
            "table_summaries": [],
            "citations": [],
        }

    table_summaries: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    aggregated_highlights: list[str] = []

    for tbl, doc in records:
        df = pd.DataFrame(tbl.rows_json or [])
        if df.empty:
            continue

        col_roles: dict[str, list[str]] = {
            "period": [],
            "value": [],
            "volume": [],
            "inventory": [],
            "dimension": [],
        }
        for col in df.columns:
            role = _classify_col(str(col))
            if role:
                col_roles[role].append(str(col))

        metrics_computed: dict[str, Any] = {}
        period_comparisons: list[dict[str, Any]] = []
        segment_drivers: list[dict[str, Any]] = []
        anomalies: list[str] = []
        dq_notes: list[str] = []

        # Convert numeric columns
        numeric_cols = col_roles["value"] + col_roles["volume"] + col_roles["inventory"]
        for ncol in numeric_cols:
            converted = df[ncol].apply(_to_float)
            missing_cnt = int(converted.isna().sum())
            if missing_cnt > 0:
                dq_notes.append(f"Column '{ncol}' has {missing_cnt} missing/non-numeric value(s).")
            df[f"__num_{ncol}"] = converted

            valid = converted.dropna()
            if not valid.empty:
                metrics_computed[ncol] = {
                    "sum": round(float(valid.sum()), 2),
                    "mean": round(float(valid.mean()), 2),
                    "min": round(float(valid.min()), 2),
                    "max": round(float(valid.max()), 2),
                    "count": int(len(valid)),
                }

        # Period-over-period analysis if period column exists
        if col_roles["period"] and numeric_cols:
            pcol = col_roles["period"][0]
            grouped = df.groupby(pcol, dropna=True)[[f"__num_{c}" for c in numeric_cols]].sum(min_count=1)
            # Sort periods chronologically when ISO-like or lexicographical
            grouped = grouped.sort_index()
            periods = [str(idx) for idx in grouped.index]
            if len(periods) >= 2:
                prev_p, curr_p = periods[-2], periods[-1]
                for ncol in numeric_cols:
                    num_col = f"__num_{ncol}"
                    prev_val = grouped.loc[grouped.index[-2], num_col]
                    curr_val = grouped.loc[grouped.index[-1], num_col]
                    if pd.notna(prev_val) and pd.notna(curr_val):
                        diff = float(curr_val) - float(prev_val)
                        pct = (diff / float(prev_val) * 100.0) if float(prev_val) != 0 else None
                        comp = {
                            "metric": ncol,
                            "previous_period": prev_p,
                            "current_period": curr_p,
                            "previous_value": round(float(prev_val), 2),
                            "current_value": round(float(curr_val), 2),
                            "absolute_change": round(diff, 2),
                            "pct_change": round(pct, 2) if pct is not None else None,
                            "units": tbl.units,
                            "currency": tbl.currency,
                        }
                        period_comparisons.append(comp)
                        pct_str = f"{comp['pct_change']:+.2f}%" if comp["pct_change"] is not None else "N/A"
                        direction = "increased" if diff > 0 else "declined" if diff < 0 else "remained flat"
                        unit_label = f" {tbl.currency}" if tbl.currency else (f" {tbl.units}" if tbl.units else "")
                        aggregated_highlights.append(
                            f"{ncol} {direction} by {pct_str} from {comp['previous_value']:,.2f}{unit_label} ({prev_p}) "
                            f"to {comp['current_value']:,.2f}{unit_label} ({curr_p}) [Source: {doc.filename} · {tbl.location_label}]."
                        )
                        if pct is not None and abs(pct) >= 15.0:
                            anomalies.append(
                                f"Significant {pct_str} swing in '{ncol}' between {prev_p} and {curr_p}."
                            )

        # Segment / dimension breakdown for latest period (or overall)
        if col_roles["dimension"] and numeric_cols:
            dcol = col_roles["dimension"][0]
            target_df = df
            if col_roles["period"]:
                pcol = col_roles["period"][0]
                latest_p = sorted(df[pcol].dropna().astype(str).unique())[-1] if not df[pcol].dropna().empty else None
                if latest_p:
                    target_df = df[df[pcol].astype(str) == latest_p]
            primary_num = f"__num_{numeric_cols[0]}"
            seg = (
                target_df.groupby(dcol, dropna=True)[primary_num]
                .sum(min_count=1)
                .dropna()
                .sort_values(ascending=False)
            )
            for seg_name, val in seg.items():
                segment_drivers.append(
                    {
                        "dimension": dcol,
                        "segment": str(seg_name),
                        "metric": numeric_cols[0],
                        "value": round(float(val), 2),
                    }
                )

        # Inventory threshold checks (DOH / cover)
        for icol in col_roles["inventory"]:
            if "doh" in icol.lower() or "day" in icol.lower() or "cover" in icol.lower():
                vals = df[f"__num_{icol}"].dropna()
                if not vals.empty:
                    max_doh = float(vals.max())
                    min_doh = float(vals.min())
                    if max_doh > 60:
                        anomalies.append(f"High inventory buildup detected: max {icol} = {max_doh:.1f} days.")
                    if min_doh < 15:
                        anomalies.append(f"Low inventory / stockout risk detected: min {icol} = {min_doh:.1f} days.")

        summary_obj = TableSummary(
            table_id=tbl.id,
            document_id=doc.id,
            filename=doc.filename,
            location_label=tbl.location_label,
            region=tbl.region,
            reporting_period=tbl.reporting_period,
            units=tbl.units,
            currency=tbl.currency,
            row_count=tbl.row_count,
            metrics_computed=metrics_computed,
            period_comparisons=period_comparisons,
            segment_drivers=segment_drivers[:10],
            anomalies=anomalies,
            data_quality_notes=dq_notes,
        )
        table_summaries.append(summary_obj.__dict__)
        citations.append(
            {
                "document_id": doc.id,
                "filename": doc.filename,
                "location_label": tbl.location_label,
                "source_type": doc.source_type,
                "reporting_period": tbl.reporting_period,
                "region": tbl.region,
            }
        )

    doc_node_ids = [f"doc:{c['document_id']}" for c in citations]
    conflicts = []
    if doc_node_ids:
        c_edges = (
            db.query(GraphEdge)
            .filter(
                GraphEdge.edge_type == "CONFLICTS_WITH",
                (GraphEdge.source_id.in_(doc_node_ids)) | (GraphEdge.target_id.in_(doc_node_ids)),
            )
            .all()
        )
        conflicts = [str((e.properties_json or {}).get("reason", "Conflicting table versions detected")) for e in c_edges]

    return {
        "tables_analyzed": len(table_summaries),
        "highlights": aggregated_highlights,
        "table_summaries": table_summaries,
        "citations": citations,
        "conflicts": conflicts,
    }
