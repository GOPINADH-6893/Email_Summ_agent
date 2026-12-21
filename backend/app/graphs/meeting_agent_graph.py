from __future__ import annotations

import json
import logging
import re
from contextlib import contextmanager
from typing import Any, Iterator

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.core.config import get_settings
from app.core.llm import extract_response_text, get_chat_model, invoke_with_retry, is_llm_configured
from app.db.models import AgentMemory, Document, EmailMetadata
from app.db.session import get_session_factory
from app.db.vector_store import get_vector_store
from app.graphs.state import MeetingAgentState
from app.graphs.tools import AGENT_TOOLS
from app.services.graph_service import traverse_graph
from app.services.quant_engine import analyze_region_tables

logger = logging.getLogger(__name__)

BRIEF_SECTIONS = [
    "Executive Summary",
    "Regional Business Overview",
    "Value Performance",
    "Volume Performance",
    "Inventory Position",
    "Historical Trends",
    "Important Business Developments",
    "HCP Insights",
    "Regional Team Feedback",
    "Important Email Discussions",
    "Risks and Opportunities",
    "Key Talking Points",
    "Suggested Questions for the Meeting",
]

_TOOL_MAP = {t.name: t for t in AGENT_TOOLS}
_FALLBACK_MEMORY = MemorySaver()


@contextmanager
def get_checkpointer() -> Iterator[Any]:
    """Yield a PostgresSaver checkpointer in production, falling back to MemorySaver if unavailable."""
    settings = get_settings()
    if settings.database_url.startswith("postgres"):
        from contextlib import ExitStack

        stack = ExitStack()
        try:
            from langgraph.checkpoint.postgres import PostgresSaver

            saver = stack.enter_context(PostgresSaver.from_conn_string(settings.psycopg_conninfo))
            saver.setup()
        except Exception as exc:
            stack.close()
            logger.warning("PostgresSaver unavailable (%s); falling back to MemorySaver.", exc)
        else:
            with stack:
                yield saver
            return
    yield _FALLBACK_MEMORY


def _extract_json_block(text: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.DOTALL).strip()
    try:
        return json.loads(cleaned)
    except Exception:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                return None
    return None


_FOCUS_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Value": ("value", "revenue", "net sales", "sales value", "gmv", "asp", "margin", "price"),
    "Volume": ("volume", "units", "packs", "cases", "qty", "quantity", "shipments", "sell-out", "sell-in"),
    "Inventory": ("inventory", "stock", "doh", "days on hand", "cover", "overstock", "stockout", "destocking"),
    "Sales Performance": ("sales performance", "sales", "target", "attainment", "quota", "mom", "yoy"),
    "HCP Insights": ("hcp", "physician", "doctor", "kol", "medical", "hospital", "clinic", "prescrib", "speaker", "cme", "formulary"),
    "Market Updates": ("market", "competitor", "vbp", "tender", "regulation", "policy", "reimbursement", "share"),
    "Regional Feedback": ("feedback", "regional team", "field team", "distributor", "rep feedback", "bottleneck"),
    "Business Risks": ("risk", "concern", "delay", "shortage", "pressure", "headwind", "compliance", "audit", "warning"),
    "Opportunities": ("opportunity", "opportunities", "upside", "launch", "expansion", "acceleration", "growth driver"),
}
_QUANT_CATEGORIES = {"Value", "Volume", "Inventory", "Sales Performance"}


def _clean_excerpt(text: str, limit: int = 240) -> str:
    """Strip email header scaffolding and HTML noise so fallback insights stay readable."""
    if not text:
        return ""
    lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip()
        and not re.match(r"^(Subject|From|To|Cc|Date|Attachments)\s*:", ln.strip(), re.IGNORECASE)
        and "<!--[if" not in ln
    ]
    cleaned = re.sub(r"\s+", " ", " ".join(lines)).strip()
    return cleaned[:limit] + ("..." if len(cleaned) > limit else "")


def _doc_matches_focus(categories_val: Any, text_blob: str, focus_categories: list[str]) -> bool:
    """Strictly check whether a document, chunk, or email belongs to any active focus category."""
    if not focus_categories:
        return True
    if isinstance(categories_val, str):
        doc_cats = {c.strip().lower() for c in categories_val.split(",") if c.strip()}
    else:
        doc_cats = {str(c).strip().lower() for c in (categories_val or []) if str(c).strip()}
    wanted_low = {c.strip().lower() for c in focus_categories if c.strip()}
    if doc_cats & wanted_low:
        return True
    low = (text_blob or "").lower()
    for cat in focus_categories:
        for kw in _FOCUS_CATEGORY_KEYWORDS.get(cat, (cat.lower(),)):
            if kw in low:
                return True
    return False


def _infer_focus_categories(explicit_categories: list[str], meeting_context: str, user_query: str) -> list[str]:
    clean_explicit = [c.strip() for c in (explicit_categories or []) if c and c.strip().lower() != "all"]
    if clean_explicit:
        return clean_explicit

    # Infer narrow focus only when prompt/context targets specific topics rather than a full brief
    raw_custom = (user_query or "").strip()
    if not raw_custom or "monthly commercial, inventory & hcp" in raw_custom.lower() or "covering latest" in raw_custom.lower():
        return []
    q_low = raw_custom.lower()
    if any(w in q_low for w in ("full brief", "all topics", "everything", "monthly performance", "comprehensive")):
        return []
    matched = [
        cat
        for cat, kws in _FOCUS_CATEGORY_KEYWORDS.items()
        if any(kw in q_low for kw in kws)
    ]
    return matched


def _detect_query_intent(
    user_query: str,
    region: str,
    reporting_period: str,
    meeting_context: str = "",
    explicit_categories: list[str] | None = None,
) -> dict[str, Any]:
    q_low = user_query.lower()
    detected_region = region
    if not detected_region or detected_region.lower() in {"unknown", ""}:
        for candidate in ("China", "Japan", "India", "APAC", "EMEA", "North America", "LATAM"):
            if candidate.lower() in q_low:
                detected_region = candidate
                break

    detected_period = reporting_period or "latest"
    m_iso = re.search(r"\b(20\d{2}[-/](?:0[1-9]|1[0-2]|Q[1-4]))\b", user_query, re.IGNORECASE)
    if m_iso and (not reporting_period or reporting_period in {"latest", "unknown"}):
        detected_period = m_iso.group(1).upper()

    focus_cats = _infer_focus_categories(explicit_categories or [], meeting_context, user_query)

    quant_terms = ("value", "volume", "sales", "revenue", "inventory", "stock", "doh", "trend", "mom", "yoy", "change", "decline", "growth", "month", "performance", "brief", "prepare")
    qual_terms = ("why", "email", "hcp", "feedback", "risk", "opportunity", "discussion", "team", "market", "reason", "concern", "brief", "prepare", "report", "show me")

    needs_quant = any(t in q_low for t in quant_terms) or not q_low.strip()
    needs_qual = any(t in q_low for t in qual_terms) or not q_low.strip()
    if focus_cats:
        needs_quant = bool(set(focus_cats) & _QUANT_CATEGORIES) or any(
            t in q_low for t in ("value", "volume", "sales", "revenue", "inventory", "doh", "table", "excel", "number")
        )
        needs_qual = True
    if not needs_quant and not needs_qual:
        needs_quant = True
        needs_qual = True

    return {
        "region": detected_region or "China",
        "reporting_period": detected_period,
        "focus_categories": focus_cats,
        "needs_quantitative": needs_quant,
        "needs_qualitative": needs_qual,
    }


def understand_query_node(state: MeetingAgentState) -> dict[str, Any]:
    """Identify target region, period, focus topics, routing flags, and recall persistent memory."""
    user_query = state.get("user_query") or ""
    if not user_query and state.get("messages"):
        last = state["messages"][-1]
        user_query = str(last.content)

    intent = _detect_query_intent(
        user_query=user_query,
        region=state.get("region", ""),
        reporting_period=state.get("reporting_period", ""),
        meeting_context=state.get("meeting_context", ""),
        explicit_categories=state.get("focus_categories") or [],
    )
    region = intent["region"]

    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        mems = (
            db.query(AgentMemory)
            .filter(AgentMemory.scope.in_([f"region:{region}", "global"]))
            .order_by(AgentMemory.updated_at.desc())
            .limit(10)
            .all()
        )
        recalled = [{"scope": m.scope, "key": m.memory_key, "content": m.content} for m in mems]
    finally:
        db.close()

    return {
        "user_query": user_query,
        "region": region,
        "reporting_period": intent["reporting_period"],
        "focus_categories": intent["focus_categories"],
        "needs_quantitative": intent["needs_quantitative"],
        "needs_qualitative": intent["needs_qualitative"],
        "recalled_memories": recalled,
        "tool_trace": [],
    }


def route_analysis_branch(state: MeetingAgentState) -> str:
    """Conditional routing based on quantitative vs qualitative needs."""
    nq = state.get("needs_quantitative", True)
    nl = state.get("needs_qualitative", True)
    if nq and nl:
        return "hybrid"
    if nq:
        return "quantitative"
    return "qualitative"


def quant_analysis_node(state: MeetingAgentState) -> dict[str, Any]:
    """Deterministic Python/Pandas quantitative analysis node."""
    region = state.get("region", "")
    period = state.get("reporting_period", "")
    focus_categories = state.get("focus_categories") or []
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        res = analyze_region_tables(
            db=db,
            region=region,
            reporting_period=period,
            focus_categories=focus_categories or None,
        )
    finally:
        db.close()

    trace = list(state.get("tool_trace") or [])
    trace.append(
        {
            "tool": "run_pandas_analysis",
            "args": {"region": region, "reporting_period": period, "focus_categories": focus_categories},
            "result_summary": f"Analyzed {res.get('tables_analyzed', 0)} structured table(s).",
        }
    )
    citations = list(state.get("citations") or []) + list(res.get("citations") or [])
    return {"quant_findings": res, "citations": citations, "tool_trace": trace}


def qual_and_tool_agent_node(state: MeetingAgentState) -> dict[str, Any]:
    """Retrieve qualitative evidence across emails/docs strictly respecting region & focus filters."""
    region = state.get("region", "")
    period = state.get("reporting_period", "")
    user_query = state.get("user_query", "")
    focus_categories = state.get("focus_categories") or []
    mode = state.get("mode", "brief")
    trace = list(state.get("tool_trace") or [])
    citations = list(state.get("citations") or [])

    # 1. Baseline hybrid retrieval strictly honoring region & focus_categories filters
    store = get_vector_store()
    where = {"region": region} if region and region.lower() not in {"all", "unknown", ""} else None
    focus_text = " ".join(focus_categories) if focus_categories else "sales volume inventory HCP feedback risks opportunities"
    search_q = f"{region} {focus_text} {user_query}".strip()
    chunks = store.query(query_text=search_q, top_k=24 if focus_categories else 12, where=where)

    qual_findings: list[dict[str, Any]] = []
    seen_chunks = set()
    for c in chunks:
        if focus_categories and not _doc_matches_focus(
            c.metadata.get("categories"),
            f"{c.metadata.get('filename', '')}\n{c.metadata.get('location_label', '')}\n{c.text}",
            focus_categories,
        ):
            continue
        key = (c.metadata.get("document_id"), c.metadata.get("location_label"))
        if key in seen_chunks:
            continue
        seen_chunks.add(key)
        qual_findings.append(
            {
                "document_id": c.metadata.get("document_id"),
                "filename": c.metadata.get("filename"),
                "source_type": c.metadata.get("source_type"),
                "location_label": c.metadata.get("location_label"),
                "region": c.metadata.get("region"),
                "reporting_period": c.metadata.get("reporting_period"),
                "categories": c.metadata.get("categories", ""),
                "text": c.text[:1200],
            }
        )
        citations.append(
            {
                "document_id": c.metadata.get("document_id"),
                "filename": c.metadata.get("filename"),
                "location_label": c.metadata.get("location_label"),
                "source_type": c.metadata.get("source_type"),
                "reporting_period": c.metadata.get("reporting_period"),
                "region": c.metadata.get("region"),
            }
        )

    # Fetch recent email threads + Graph-RAG connected latest docs strictly matching region & focus_categories
    SessionLocal = get_session_factory()
    db = SessionLocal()
    email_threads: list[dict[str, Any]] = []
    graph_summary: dict[str, Any] = {}
    try:
        graph_summary = traverse_graph(db=db, query_or_region=region or search_q, hops=2)
        for ld in graph_summary.get("latest_documents", []):
            did = ld.get("document_id")
            if not did:
                continue
            if focus_categories:
                doc_obj = db.query(Document).filter(Document.id == did).first()
                if doc_obj and not _doc_matches_focus(
                    doc_obj.categories,
                    f"{doc_obj.filename}\n{doc_obj.extracted_text[:800]}",
                    focus_categories,
                ):
                    continue
            citations.append(
                {
                    "document_id": did,
                    "filename": ld.get("filename") or "Document",
                    "location_label": f"Knowledge Graph (v{ld.get('version_number', 1)})",
                    "source_type": "attachment",
                    "reporting_period": ld.get("reporting_period", "unknown"),
                    "region": ld.get("region", region),
                }
            )

        eq = db.query(EmailMetadata, Document).join(Document, EmailMetadata.document_id == Document.id)
        if region and region.lower() not in {"all", "unknown", ""}:
            eq = eq.filter(
                (Document.region.ilike(f"%{region}%"))
                | (EmailMetadata.subject.ilike(f"%{region}%"))
                | (EmailMetadata.body_text.ilike(f"%{region}%"))
            )
        rows = eq.order_by(EmailMetadata.sent_at.desc().nullslast()).limit(45 if focus_categories else 12).all()
        for em, doc in rows:
            if focus_categories and not _doc_matches_focus(
                doc.categories,
                f"{em.subject}\n{em.body_text}",
                focus_categories,
            ):
                continue
            email_threads.append(
                {
                    "document_id": doc.id,
                    "thread_id": em.thread_id or doc.thread_id,
                    "subject": em.subject,
                    "sender": em.sender,
                    "sent_at": em.sent_at.isoformat() if em.sent_at else "unknown",
                    "categories": doc.categories or [],
                    "body_excerpt": (em.body_text or "")[:900],
                }
            )
            citations.append(
                {
                    "document_id": doc.id,
                    "filename": doc.filename,
                    "location_label": f"Email: {em.subject}",
                    "source_type": "email",
                    "reporting_period": doc.reporting_period,
                    "region": doc.region,
                }
            )
            if len(email_threads) >= 12:
                break
    finally:
        db.close()

    trace.append(
        {
            "tool": "hybrid_and_graph_retrieval",
            "args": {"region": region, "query": search_q[:120]},
            "result_summary": (
                f"Retrieved {len(qual_findings)} chunks, {len(email_threads)} emails, "
                f"{len(graph_summary.get('latest_documents', []))} latest graph docs "
                f"({len(graph_summary.get('superseded_documents', []))} old versions excluded)."
            ),
        }
    )

    # 2. Agentic tool-calling loop when LLM API key is configured
    # Run tool loop in chat mode, or in brief mode when baseline evidence is sparse
    run_tool_loop = is_llm_configured() and (mode == "chat" or len(qual_findings) < 3)
    if run_tool_loop:
        try:
            llm = get_chat_model(temperature=0.0).bind_tools(AGENT_TOOLS)
            system_msg = SystemMessage(
                content=(
                    "You are an enterprise Meeting Preparation Research Agent. "
                    "Use your tools to inspect emails, threads, attachments, and Pandas tables for the requested region/question. "
                    "Never invent numbers—call run_pandas_analysis or query_structured_tables for metrics. "
                    "When you have gathered sufficient cross-document evidence (within 1-2 tool steps), summarize what you found concisely."
                )
            )
            prompt_msg = HumanMessage(
                content=(
                    f"Mode: {mode}\n"
                    f"Region: {region}\n"
                    f"Reporting Period: {period}\n"
                    f"Meeting Context: {state.get('meeting_context', '')}\n"
                    f"User Request: {user_query}\n"
                    f"Baseline hits: {len(qual_findings)} chunks, {len(email_threads)} emails."
                )
            )
            convo: list[Any] = [system_msg, prompt_msg]
            for _ in range(2):
                ai_msg = invoke_with_retry(llm, convo, tools=AGENT_TOOLS, temperature=0.0)
                convo.append(ai_msg)
                tool_calls = getattr(ai_msg, "tool_calls", None) or []
                if not tool_calls:
                    break
                for tc in tool_calls:
                    tname = tc.get("name", "")
                    targs = tc.get("args") or {}
                    tool_fn = _TOOL_MAP.get(tname)
                    if not tool_fn:
                        output = json.dumps({"error": f"Unknown tool {tname}"})
                    else:
                        try:
                            output = str(tool_fn.invoke(targs))
                        except Exception as t_exc:
                            output = json.dumps({"error": str(t_exc)})
                    trace.append(
                        {
                            "tool": tname,
                            "args": targs,
                            "result_summary": output[:240],
                        }
                    )
                    # Capture any document_ids returned by tool calls
                    try:
                        parsed_out = json.loads(output)
                        items = parsed_out if isinstance(parsed_out, list) else parsed_out.get("citations", []) if isinstance(parsed_out, dict) else []
                        for item in items:
                            if isinstance(item, dict) and item.get("document_id"):
                                citations.append(
                                    {
                                        "document_id": item["document_id"],
                                        "filename": item.get("filename") or item.get("subject") or "Source",
                                        "location_label": item.get("location_label") or item.get("subject") or "Document",
                                        "source_type": item.get("source_type") or "document",
                                        "reporting_period": item.get("reporting_period", "unknown"),
                                        "region": item.get("region", region),
                                    }
                                )
                    except Exception:
                        pass
                    convo.append(ToolMessage(content=output, tool_call_id=tc.get("id", tname)))
        except Exception as exc:
            logger.warning("Agent tool loop skipped/fell back to baseline evidence: %s", exc)

    return {
        "qual_findings": qual_findings,
        "email_threads": email_threads,
        "citations": citations,
        "tool_trace": trace,
    }


def hybrid_gather_node(state: MeetingAgentState) -> dict[str, Any]:
    """Run both deterministic Pandas analysis and qualitative tool retrieval."""
    q_res = quant_analysis_node(state)
    merged_state = dict(state)
    merged_state.update(q_res)
    l_res = qual_and_tool_agent_node(merged_state)  # type: ignore[arg-type]
    return {
        "quant_findings": q_res["quant_findings"],
        "qual_findings": l_res["qual_findings"],
        "email_threads": l_res["email_threads"],
        "citations": l_res["citations"],
        "tool_trace": l_res["tool_trace"],
    }


def correlate_and_verify_node(state: MeetingAgentState) -> dict[str, Any]:
    """Cross-document correlation with epistemic tagging and DB citation verification."""
    quant = state.get("quant_findings") or {}
    qual = state.get("qual_findings") or []
    emails = state.get("email_threads") or []
    raw_citations = state.get("citations") or []

    # Deduplicate & verify every citation against PostgreSQL documents table
    SessionLocal = get_session_factory()
    db = SessionLocal()
    verified_citations: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen_cit = set()
    try:
        doc_ids = list({c.get("document_id") for c in raw_citations if c.get("document_id")})
        valid_docs = {
            d.id: d for d in db.query(Document).filter(Document.id.in_(doc_ids)).all()
        } if doc_ids else {}

        for c in raw_citations:
            did = c.get("document_id")
            loc = c.get("location_label") or ""
            if not did or did not in valid_docs:
                continue
            key = (did, loc)
            if key in seen_cit:
                continue
            seen_cit.add(key)
            doc_obj = valid_docs[did]
            verified_citations.append(
                {
                    "document_id": did,
                    "filename": doc_obj.filename,
                    "location_label": loc,
                    "source_type": doc_obj.source_type,
                    "reporting_period": doc_obj.reporting_period,
                    "region": doc_obj.region,
                    "is_sample": doc_obj.is_sample,
                }
            )
    finally:
        db.close()

    if not verified_citations:
        warnings.append("No matching source documents were found in the repository for this query.")

    correlated_insights: list[dict[str, Any]] = []
    focus_categories = state.get("focus_categories") or []

    # Cross-document LLM synthesis if configured (with JSON mode for reliability)
    if is_llm_configured() and (quant.get("highlights") or qual or emails):
        try:
            llm = get_chat_model(temperature=0.1, json_mode=True)
            sys_prompt = (
                "You are a senior Cross-Document Business Intelligence Analyst preparing a regional leadership brief.\n"
                "Synthesize WHAT changed, WHY it happened (drivers/root causes from emails/reports), and SO WHAT (commercial implication or action).\n"
                "CRITICAL RULES:\n"
                "1. NEVER output bare numbers alone — every observation MUST be a clear, meaningful business insight with supporting numbers woven into context.\n"
                "2. Never invent or alter numerical values, and never present correlation as confirmed causation.\n"
                "3. Respect the requested focus categories strictly; ignore off-topic personal emails (promotions, security alerts, tickets).\n"
                "4. Tag every observation with epistemic_type in ['VERIFIED_FACT', 'SOURCE_REPORTED_EXPLANATION', 'AI_INTERPRETATION'].\n"
                "Return STRICT JSON: {\"insights\": [{\"epistemic_type\": ..., \"observation\": ..., \"supporting_sources\": [...]}]}"
            )
            evidence_payload = {
                "region": state.get("region"),
                "focus_categories": focus_categories,
                "quant_highlights": quant.get("highlights", []),
                "qual_snippets": [{"file": q["filename"], "loc": q["location_label"], "text": _clean_excerpt(q["text"], 450)} for q in qual[:6]],
                "emails": [{"subject": e["subject"], "sender": e["sender"], "excerpt": _clean_excerpt(e["body_excerpt"], 400)} for e in emails[:6]],
            }
            resp = invoke_with_retry(
                llm,
                [SystemMessage(content=sys_prompt), HumanMessage(content=json.dumps(evidence_payload, ensure_ascii=False))],
                json_mode=True,
            )
            parsed = _extract_json_block(extract_response_text(resp))
            if parsed and isinstance(parsed.get("insights"), list):
                correlated_insights = parsed["insights"]
        except Exception as exc:
            logger.warning("Cross-document LLM correlation fallback used: %s", exc)

    if not correlated_insights:
        for hl in quant.get("highlights", [])[:4]:
            correlated_insights.append(
                {
                    "epistemic_type": "VERIFIED_FACT",
                    "observation": hl,
                    "supporting_sources": [c["filename"] for c in verified_citations[:3]],
                }
            )
        for e in emails[:3]:
            snippet = _clean_excerpt(e["body_excerpt"], 220)
            if snippet:
                correlated_insights.append(
                    {
                        "epistemic_type": "SOURCE_REPORTED_EXPLANATION",
                        "observation": f"From '{e['subject']}' ({e['sender']}): {snippet}",
                        "supporting_sources": [e["subject"]],
                    }
                )

    return {
        "citations": verified_citations,
        "correlated_insights": correlated_insights,
        "verification_warnings": warnings,
    }


def route_output_mode(state: MeetingAgentState) -> str:
    return "brief" if state.get("mode", "brief") == "brief" else "chat"


def generate_brief_node(state: MeetingAgentState) -> dict[str, Any]:
    """Generate the structured 13-section meeting preparation brief."""
    region = state.get("region", "China")
    period = state.get("reporting_period", "latest")
    context = state.get("meeting_context", "")
    focus_categories = state.get("focus_categories") or []
    quant = state.get("quant_findings") or {}
    qual = state.get("qual_findings") or []
    emails = state.get("email_threads") or []
    insights = state.get("correlated_insights") or []
    citations = state.get("citations") or []
    memories = state.get("recalled_memories") or []

    sections_dict: dict[str, Any] = {}

    if is_llm_configured() and citations:
        try:
            llm = get_chat_model(temperature=0.15, json_mode=True)
            focus_rule = (
                f"STRICT FOCUS FILTER ACTIVE: User requested ONLY these topics: {focus_categories}. "
                "Keep all relevant insights focused strictly on these topics, and for unrelated sections state "
                "'Filtered out under active topic focus.' unless supporting evidence directly overlaps."
                if focus_categories
                else "Cover all sections supported by evidence."
            )
            sys_prompt = (
                "Generate an executive, decision-ready Meeting Preparation Brief as STRICT JSON.\n"
                f"Required top-level JSON object key: \"sections\", containing ALL 13 keys exactly:\n{json.dumps(BRIEF_SECTIONS)}\n"
                f"{focus_rule}\n"
                "CRITICAL INSIGHT QUALITY RULES:\n"
                "- Do NOT just dump raw numbers or email headers ('Subject:/From:/Date:').\n"
                "- Every section must explain *why metrics moved*, *commercial impact*, *field/HCP signals*, and *recommended decisions* with exact numbers woven in as supporting evidence.\n"
                "- Distinguish Verified Facts vs Source-Reported Explanations vs AI Interpretations.\n"
                "- Ignore unrelated non-business emails (promotions, security notices, tickets) if any appear.\n"
                "Each section object must have:\n"
                "- \"summary\": 2-4 sentences of clear executive narrative insight (or 'No supporting data available in current documents.' if absent).\n"
                "- \"key_points\": 2-5 actionable bullet insights (never bare numbers alone).\n"
                "- \"sources\": list of source filenames or email subjects used."
            )
            payload = {
                "region": region,
                "reporting_period": period,
                "meeting_context": context,
                "focus_categories": focus_categories,
                "recalled_memories": memories,
                "quantitative_analysis": quant,
                "correlated_insights": insights,
                "qualitative_excerpts": [
                    {"filename": q["filename"], "location": q["location_label"], "text": _clean_excerpt(q["text"], 550)}
                    for q in qual[:8]
                ],
                "email_discussions": [
                    {"subject": e["subject"], "sender": e["sender"], "date": e["sent_at"], "excerpt": _clean_excerpt(e["body_excerpt"], 500)}
                    for e in emails[:8]
                ],
            }
            resp = invoke_with_retry(
                llm,
                [SystemMessage(content=sys_prompt), HumanMessage(content=json.dumps(payload, ensure_ascii=False))],
                json_mode=True,
            )
            parsed = _extract_json_block(extract_response_text(resp))
            if parsed and isinstance(parsed.get("sections"), dict):
                sections_dict = parsed["sections"]
        except Exception as exc:
            logger.warning("LLM brief generation failed; building structured fallback brief: %s", exc)

    # Structured section-matched fallback (no generic repeated blocks or raw headers)
    if not sections_dict:
        hl = quant.get("highlights") or []
        src_names = list(dict.fromkeys(c["filename"] for c in citations))[:8]
        all_clean_items: list[tuple[str, str]] = []
        for e in emails:
            txt = _clean_excerpt(e["body_excerpt"], 220)
            if txt:
                all_clean_items.append((e["subject"], f"{e['subject']}: {txt}"))
        for q in qual:
            txt = _clean_excerpt(q["text"], 220)
            if txt:
                all_clean_items.append((q["filename"], f"{q['filename']}: {txt}"))

        def _pick_by_kw(kws: tuple[str, ...], limit: int = 3) -> list[str]:
            picked = [line for _, line in all_clean_items if any(k in line.lower() for k in kws)]
            return list(dict.fromkeys(picked))[:limit]

        section_kw_map: dict[str, tuple[str, ...]] = {
            "HCP Insights": ("hcp", "physician", "doctor", "kol", "medical", "hospital", "formulary", "speaker", "cme"),
            "Regional Team Feedback": ("feedback", "field", "regional", "shanghai", "beijing", "distributor", "team"),
            "Important Business Developments": ("launch", "tender", "vbp", "expansion", "pricing", "action plan", "tier-2"),
            "Risks and Opportunities": ("risk", "concern", "delay", "shortage", "pressure", "opportunit", "upside", "compliance"),
            "Value Performance": ("sales value", "revenue", "asp", "cny", "usd", "margin"),
            "Volume Performance": ("volume", "units", "packs", "sell-in", "sell-out"),
            "Inventory Position": ("inventory", "stock", "doh", "days on hand", "destocking"),
        }

        for sec in BRIEF_SECTIONS:
            if focus_categories and sec not in {"Executive Summary", "Key Talking Points", "Suggested Questions for the Meeting"}:
                sec_cat_match = any(
                    fc.lower() in sec.lower()
                    or (fc == "Inventory" and "Inventory" in sec)
                    or (fc == "Sales Performance" and ("Value" in sec or "Volume" in sec or "Trends" in sec))
                    or (fc == "Market Updates" and "Developments" in sec)
                    or (fc in {"Business Risks", "Opportunities"} and "Risks" in sec)
                    for fc in focus_categories
                )
                if not sec_cat_match:
                    sections_dict[sec] = {
                        "summary": f"Filtered out under active focus: {', '.join(focus_categories)}.",
                        "key_points": [],
                        "sources": [],
                    }
                    continue

            if sec == "Executive Summary":
                top_insights = [i.get("observation", "") for i in insights[:3] if i.get("observation")]
                summary = (
                    f"Executive brief for {region} ({period})"
                    + (f" focused on {', '.join(focus_categories)}" if focus_categories else "")
                    + f": evaluated {quant.get('tables_analyzed', 0)} structured table(s) and {len(citations)} verified source reference(s)."
                )
                bullets = top_insights or hl[:3] or [line for _, line in all_clean_items[:3]]
            elif sec in {"Value Performance", "Volume Performance", "Inventory Position", "Historical Trends"}:
                matched_hl = [h for h in hl if any(k in h.lower() for k in section_kw_map.get(sec, ()))] or hl
                bullets = matched_hl[:4] or _pick_by_kw(section_kw_map.get(sec, ()))
                summary = bullets[0] if bullets else "No supporting quantitative tables available for this section."
            elif sec == "Important Email Discussions":
                bullets = [f"{e['subject']} ({e['sender']}): {_clean_excerpt(e['body_excerpt'], 180)}" for e in emails[:4]]
                summary = f"Summarized {len(emails)} matching email thread(s) for {region}." if emails else "No matching email discussions found."
            else:
                kws = section_kw_map.get(sec, ())
                bullets = _pick_by_kw(kws) if kws else [i.get("observation", "") for i in insights[:3] if i.get("observation")]
                summary = bullets[0] if bullets else "No supporting details found for this section in current filtered documents."
            sections_dict[sec] = {"summary": summary, "key_points": bullets, "sources": src_names if bullets else []}
    else:
        for sec in BRIEF_SECTIONS:
            if sec not in sections_dict:
                sections_dict[sec] = {
                    "summary": "No supporting data available in current documents.",
                    "key_points": [],
                    "sources": [],
                }

    # Save brief summary into persistent regional memory
    if citations:
        SessionLocal = get_session_factory()
        db = SessionLocal()
        try:
            scope = f"region:{region}"
            key = f"latest_brief_{period}"
            exec_summary = (sections_dict.get("Executive Summary") or {}).get("summary", "")[:500]
            existing = db.query(AgentMemory).filter(AgentMemory.scope == scope, AgentMemory.memory_key == key).first()
            if existing:
                existing.content = exec_summary
            else:
                db.add(AgentMemory(scope=scope, memory_key=key, content=exec_summary))
            db.commit()
        except Exception as exc:
            logger.warning("Failed to save regional memory: %s", exc)
        finally:
            db.close()

    brief_obj = {
        "region": region,
        "reporting_period": period,
        "meeting_context": context,
        "sections": sections_dict,
        "correlated_insights": insights,
        "citations": citations,
        "verification_warnings": state.get("verification_warnings") or [],
        "tool_trace": state.get("tool_trace") or [],
    }
    return {
        "final_brief": brief_obj,
        "messages": [AIMessage(content=f"Generated 13-section meeting brief for {region} ({period}).")],
    }


def generate_chat_node(state: MeetingAgentState) -> dict[str, Any]:
    """Generate evidence-backed conversational follow-up response."""
    query = state.get("user_query", "")
    region = state.get("region", "")
    quant = state.get("quant_findings") or {}
    qual = state.get("qual_findings") or []
    emails = state.get("email_threads") or []
    insights = state.get("correlated_insights") or []
    citations = state.get("citations") or []

    answer = ""
    if is_llm_configured() and citations:
        try:
            llm = get_chat_model(temperature=0.15)
            history_msgs = [m for m in (state.get("messages") or [])[-8:]]
            sys_prompt = (
                "You are an enterprise Meeting Preparation Assistant. Answer the user's follow-up question "
                "strictly using the retrieved evidence below. Every factual claim MUST cite the source filename "
                "or email subject + sender/date. Never fabricate numbers or missing details."
            )
            evidence = {
                "region": region,
                "quant_highlights": quant.get("highlights", []),
                "correlated_insights": insights,
                "qual_excerpts": [
                    {"document_id": q["document_id"], "filename": q["filename"], "location": q["location_label"], "text": q["text"][:700]}
                    for q in qual[:8]
                ],
                "emails": [
                    {"document_id": e["document_id"], "subject": e["subject"], "sender": e["sender"], "date": e["sent_at"], "excerpt": e["body_excerpt"][:700]}
                    for e in emails[:8]
                ],
            }
            resp = invoke_with_retry(
                llm,
                [
                    SystemMessage(content=sys_prompt),
                    *history_msgs,
                    HumanMessage(content=f"Question: {query}\n\nVerified Evidence:\n{json.dumps(evidence, ensure_ascii=False)}"),
                ],
            )
            answer = extract_response_text(resp)
        except Exception as exc:
            logger.warning("LLM chat response fallback used: %s", exc)

    if not answer:
        if not citations:
            answer = f"No supporting documents or emails were found in the database for '{query}'."
        else:
            lines = [f"Based on {len(citations)} verified source(s) for {region}:"]
            for hl in quant.get("highlights", [])[:4]:
                lines.append(f"- [Quantitative] {hl}")
            for e in emails[:3]:
                lines.append(f"- [Email: {e['subject']} | {e['sender']} | {e['sent_at']}] {e['body_excerpt'][:200]}...")
            for q in qual[:3]:
                lines.append(f"- [{q['filename']} - {q['location_label']}] {q['text'][:200]}...")
            answer = "\n".join(lines)

    return {
        "final_answer": answer,
        "messages": [AIMessage(content=answer)],
    }


def build_meeting_agent_graph(checkpointer: Any = None):
    """Build and compile the conditional LangGraph Meeting Prep & Q&A workflow."""
    builder = StateGraph(MeetingAgentState)
    builder.add_node("understand_query", understand_query_node)
    builder.add_node("quant_analysis", quant_analysis_node)
    builder.add_node("qual_and_tool_agent", qual_and_tool_agent_node)
    builder.add_node("hybrid_gather", hybrid_gather_node)
    builder.add_node("correlate_and_verify", correlate_and_verify_node)
    builder.add_node("generate_brief", generate_brief_node)
    builder.add_node("generate_chat", generate_chat_node)

    builder.add_edge(START, "understand_query")
    builder.add_conditional_edges(
        "understand_query",
        route_analysis_branch,
        {
            "quantitative": "quant_analysis",
            "qualitative": "qual_and_tool_agent",
            "hybrid": "hybrid_gather",
        },
    )
    builder.add_edge("quant_analysis", "correlate_and_verify")
    builder.add_edge("qual_and_tool_agent", "correlate_and_verify")
    builder.add_edge("hybrid_gather", "correlate_and_verify")

    builder.add_conditional_edges(
        "correlate_and_verify",
        route_output_mode,
        {
            "brief": "generate_brief",
            "chat": "generate_chat",
        },
    )
    builder.add_edge("generate_brief", END)
    builder.add_edge("generate_chat", END)

    return builder.compile(checkpointer=checkpointer)
