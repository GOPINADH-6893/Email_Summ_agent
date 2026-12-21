from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.llm import extract_response_text, get_chat_model, invoke_with_retry, is_llm_configured
from app.parsers.base import ParsedDocument

logger = logging.getLogger(__name__)

STANDARD_CATEGORIES = [
    "Value",
    "Volume",
    "Inventory",
    "Sales Performance",
    "HCP Insights",
    "Market Updates",
    "Regional Feedback",
    "Business Risks",
    "Opportunities",
]

# Dynamic region aliases; unknown if not found rather than guessing.
_REGION_PATTERNS: dict[str, re.Pattern[str]] = {
    "China": re.compile(r"\b(china|prc|shanghai|beijing|guangzhou|shenzhen|cn\s+region)\b", re.IGNORECASE),
    "Japan": re.compile(r"\b(japan|tokyo|osaka|jp\s+region)\b", re.IGNORECASE),
    "India": re.compile(r"\b(india|mumbai|delhi|bangalore|bengaluru)\b", re.IGNORECASE),
    "APAC": re.compile(r"\b(apac|asia[\s-]pacific)\b", re.IGNORECASE),
    "EMEA": re.compile(r"\b(emea|europe|uk|germany|france)\b", re.IGNORECASE),
    "North America": re.compile(r"\b(north\s+america|usa|united\s+states|canada)\b", re.IGNORECASE),
    "LATAM": re.compile(r"\b(latam|latin\s+america|brazil|mexico)\b", re.IGNORECASE),
}

_PERIOD_MONTH_YEAR_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"[\s\-_,]+(20\d{2})\b",
    re.IGNORECASE,
)
_PERIOD_ISO_RE = re.compile(r"\b(20\d{2})[-/](0[1-9]|1[0-2])\b")
_PERIOD_QUARTER_RE = re.compile(r"\b(Q[1-4])[\s\-_]*(20\d{2})\b|\b(20\d{2})[\s\-_]*(Q[1-4])\b", re.IGNORECASE)

_CATEGORY_KEYWORDS: dict[str, re.Pattern[str]] = {
    "Value": re.compile(r"\b(revenue|sales\s+value|net\s+sales|gmv|cny|usd|rmb|margin|asp|price)\b", re.IGNORECASE),
    "Volume": re.compile(r"\b(volume|units?|packs?|boxes?|cases?|shipments?|sell[- ]?out|sell[- ]?in)\b", re.IGNORECASE),
    "Inventory": re.compile(r"\b(inventory|stock|doh|days\s+on\s+hand|months?\s+of\s+cover|channel\s+stock|overstock|stockout)\b", re.IGNORECASE),
    "Sales Performance": re.compile(r"\b(sales\s+performance|target|quota|attainment|mom|yoy|growth|decline|variance)\b", re.IGNORECASE),
    "HCP Insights": re.compile(r"\b(hcp|physician|doctor|prescrib|hospital|kol|medical\s+affairs|engagement|clinic)\b", re.IGNORECASE),
    "Market Updates": re.compile(r"\b(market|competitor|vbp|tender|regulation|policy|nmpa|reimbursement|share)\b", re.IGNORECASE),
    "Regional Feedback": re.compile(r"\b(feedback|regional\s+team|field\s+team|distributor|rep\s+feedback|channel\s+partner)\b", re.IGNORECASE),
    "Business Risks": re.compile(r"\b(risk|concern|delay|shortage|pressure|headwind|escalation|compliance|audit)\b", re.IGNORECASE),
    "Opportunities": re.compile(r"\b(opportunit|upside|launch|expansion|win|partnership|growth\s+driver|tailwind)\b", re.IGNORECASE),
}

_METRIC_KEYWORDS = [
    ("Sales Value", re.compile(r"\b(sales\s+value|revenue|net\s+sales)\b", re.IGNORECASE)),
    ("Sales Volume", re.compile(r"\b(volume|units?|cases?|packs?)\b", re.IGNORECASE)),
    ("Inventory Position", re.compile(r"\b(inventory|stock|doh|days\s+on\s+hand|cover)\b", re.IGNORECASE)),
    ("MoM Change", re.compile(r"\b(mom|month[\s-]over[\s-]month)\b", re.IGNORECASE)),
    ("YoY Change", re.compile(r"\b(yoy|year[\s-]over[\s-]year)\b", re.IGNORECASE)),
    ("Market Share", re.compile(r"\b(market\s+share)\b", re.IGNORECASE)),
    ("HCP Reach", re.compile(r"\b(hcp\s+reach|hcp\s+engagement|calls?)\b", re.IGNORECASE)),
]

_MONTH_MAP = {
    "jan": "01", "january": "01", "feb": "02", "february": "02", "mar": "03", "march": "03",
    "apr": "04", "april": "04", "may": "05", "jun": "06", "june": "06",
    "jul": "07", "july": "07", "aug": "08", "august": "08", "sep": "09", "september": "09",
    "oct": "10", "october": "10", "nov": "11", "november": "11", "dec": "12", "december": "12",
}


@dataclass
class ClassificationResult:
    region: str = "unknown"
    reporting_period: str = "unknown"
    doc_type: str = "unknown"
    data_category: str = "unstructured"
    categories: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)
    source_reliability: float = 0.8


def _detect_region(text: str) -> str:
    matches = [name for name, pat in _REGION_PATTERNS.items() if pat.search(text)]
    if not matches:
        return "unknown"
    # Prefer specific country over macro-region if both appear
    for specific in ("China", "Japan", "India"):
        if specific in matches:
            return specific
    return matches[0]


def _detect_period(text: str) -> str:
    iso = _PERIOD_ISO_RE.search(text)
    if iso:
        return f"{iso.group(1)}-{iso.group(2)}"
    my = _PERIOD_MONTH_YEAR_RE.search(text)
    if my:
        m = _MONTH_MAP.get(my.group(1).lower(), "01")
        return f"{my.group(2)}-{m}"
    q = _PERIOD_QUARTER_RE.search(text)
    if q:
        if q.group(1) and q.group(2):
            return f"{q.group(2)}-{q.group(1).upper()}"
        if q.group(3) and q.group(4):
            return f"{q.group(3)}-{q.group(4).upper()}"
    return "unknown"


def _infer_doc_type(parsed: ParsedDocument, filename: str) -> tuple[str, float]:
    fname = filename.lower()
    if parsed.email is not None:
        return "Email Conversation", 0.75
    if parsed.file_type in {"xlsx", "xls", "csv"}:
        if "inventory" in fname or "stock" in fname:
            return "Inventory Report", 0.95
        return "Structured Business Report", 0.95
    if parsed.file_type in {"pptx", "ppt"}:
        return "Presentation Deck", 0.88
    if parsed.file_type == "pdf":
        if "hcp" in fname or "medical" in fname:
            return "HCP Report", 0.90
        return "PDF Business Report", 0.88
    if parsed.file_type in {"docx", "doc"}:
        return "Word Document / Memo", 0.85
    return "Text Document", 0.75


def classify_document(
    parsed: ParsedDocument,
    filename: str,
    use_llm: bool = True,
    inherited_region: str | None = None,
    inherited_period: str | None = None,
) -> ClassificationResult:
    """Rule-first multi-label classification with optional LLM refinement."""
    sample_text = f"{filename}\n{parsed.extracted_text[:4500]}"

    region = _detect_region(sample_text)
    if region == "unknown" and inherited_region and inherited_region != "unknown":
        region = inherited_region

    period = _detect_period(sample_text)
    if period == "unknown" and inherited_period and inherited_period != "unknown":
        period = inherited_period

    categories = [cat for cat, pat in _CATEGORY_KEYWORDS.items() if pat.search(sample_text)]
    metrics = [m_name for m_name, pat in _METRIC_KEYWORDS if pat.search(sample_text)]
    doc_type, reliability = _infer_doc_type(parsed, filename)

    if parsed.tables and parsed.extracted_text.strip():
        data_category = "hybrid" if parsed.file_type in {"pdf", "pptx", "docx"} else "structured"
    elif parsed.tables:
        data_category = "structured"
    else:
        data_category = "unstructured"

    # Use LLM only when needed to refine ambiguous classification (saves free-tier quota during bulk mail sync)
    needs_llm = use_llm and is_llm_configured() and (not categories or region == "unknown" or period == "unknown")
    if needs_llm:
        try:
            llm = get_chat_model(temperature=0.0)
            sys_prompt = (
                "You classify business documents. Return ONLY valid JSON with keys: "
                "region (string, 'unknown' if unclear — never guess), "
                "reporting_period (string like '2026-10' or '2026-Q3', or 'unknown' if unclear — never guess), "
                f"categories (list chosen from {STANDARD_CATEGORIES}), "
                "metrics (list of key business metrics mentioned)."
            )
            resp = invoke_with_retry(
                llm,
                [
                    SystemMessage(content=sys_prompt),
                    HumanMessage(content=f"Filename: {filename}\n\nExcerpt:\n{parsed.extracted_text[:3000]}"),
                ],
            )
            raw = extract_response_text(resp)
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
            data = json.loads(raw)
            if region == "unknown" and isinstance(data.get("region"), str) and data["region"].strip():
                region = data["region"].strip()
            if period == "unknown" and isinstance(data.get("reporting_period"), str) and data["reporting_period"].strip():
                period = data["reporting_period"].strip()
            if isinstance(data.get("categories"), list):
                merged = list(dict.fromkeys(categories + [c for c in data["categories"] if c in STANDARD_CATEGORIES]))
                categories = merged
            if isinstance(data.get("metrics"), list):
                metrics = list(dict.fromkeys(metrics + [str(m) for m in data["metrics"] if m]))
        except Exception as exc:
            logger.warning("LLM classification skipped for %s: %s", filename, exc)

    return ClassificationResult(
        region=region or "unknown",
        reporting_period=period or "unknown",
        doc_type=doc_type,
        data_category=data_category,
        categories=categories,
        metrics=metrics,
        source_reliability=reliability,
    )
