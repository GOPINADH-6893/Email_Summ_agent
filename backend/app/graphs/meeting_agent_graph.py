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


def _detect_query_intent(user_query: str, region: str, reporting_period: str) -> dict[str, Any]:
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

    quant_terms = ("value", "volume", "sales", "revenue", "inventory", "stock", "doh", "trend", "mom", "yoy", "change", "decline", "growth", "month", "performance", "brief", "prepare")
    qual_terms = ("why", "email", "hcp", "feedback", "risk", "opportunity", "discussion", "team", "market", "reason", "concern", "brief", "prepare", "report", "show me")

    needs_quant = any(t in q_low for t in quant_terms) or not q_low.strip()
    needs_qual = any(t in q_low for t in qual_terms) or not q_low.strip()
    if not needs_quant and not needs_qual:
        needs_quant = True
        needs_qual = True

    return {
        "region": detected_region or "China",
        "reporting_period": detected_period,
        "needs_quantitative": needs_quant,
        "needs_qualitative": needs_qual,
    }


def understand_query_node(state: MeetingAgentState) -> dict[str, Any]:
    """Identify target region, period, routing flags, and recall persistent memory."""
    user_query = state.get("user_query") or ""
    if not user_query and state.get("messages"):
        last = state["messages"][-1]
        user_query = str(last.content)

    intent = _detect_query_intent(
        user_query=user_query,
        region=state.get("region", ""),
        reporting_period=state.get("reporting_period", ""),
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
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        res = analyze_region_tables(db=db, region=region, reporting_period=period)
    finally:
        db.close()

    trace = list(state.get("tool_trace") or [])
    trace.append(
        {
            "tool": "run_pandas_analysis",
            "args": {"region": region, "reporting_period": period},
            "result_summary": f"Analyzed {res.get('tables_analyzed', 0)} structured table(s).",
        }
    )
    citations = list(state.get("citations") or []) + list(res.get("citations") or [])
    return {"quant_findings": res, "citations": citations, "tool_trace": trace}


def qual_and_tool_agent_node(state: MeetingAgentState) -> dict[str, Any]:
    """Retrieve qualitative evidence across emails/docs and optionally invoke LangGraph tools."""
    region = state.get("region", "")
    period = state.get("reporting_period", "")
    user_query = state.get("user_query", "")
    mode = state.get("mode", "brief")
    trace = list(state.get("tool_trace") or [])
    citations = list(state.get("citations") or [])

    # 1. Baseline hybrid retrieval (always runs fast & deterministically)
    store = get_vector_store()
    where = {"region": region} if region and region.lower() not in {"all", "unknown", ""} else None
    search_q = user_query or f"{region} {period} sales volume inventory HCP feedback risks opportunities"
    chunks = store.query(query_text=search_q, top_k=10, where=where)
    if not chunks and where is not None:
        chunks = store.query(query_text=search_q, top_k=10)

    qual_findings: list[dict[str, Any]] = []
    seen_chunks = set()
    for c in chunks:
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

    # Fetch recent email threads + Graph-RAG connected latest docs for the region
    SessionLocal = get_session_factory()
    db = SessionLocal()
    email_threads: list[dict[str, Any]] = []
    graph_summary: dict[str, Any] = {}
    try:
        graph_summary = traverse_graph(db=db, query_or_region=region or search_q, hops=2)
        for ld in graph_summary.get("latest_documents", []):
            if ld.get("document_id"):
                citations.append(
                    {
                        "document_id": ld["document_id"],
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
        rows = eq.order_by(EmailMetadata.sent_at.desc().nullslast()).limit(12).all()
        for em, doc in rows:
            email_threads.append(
                {
                    "document_id": doc.id,
                    "thread_id": em.thread_id or doc.thread_id,
                    "subject": em.subject,
                    "sender": em.sender,
                    "sent_at": em.sent_at.isoformat() if em.sent_at else "unknown",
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
    # Build verified fact observations from Pandas highlights
    for hl in quant.get("highlights", [])[:6]:
        correlated_insights.append(
            {
                "epistemic_type": "VERIFIED_FACT",
                "observation": hl,
                "supporting_sources": [c["filename"] for c in verified_citations[:3]],
            }
        )

    # Cross-document LLM synthesis if configured
    if is_llm_configured() and (quant.get("highlights") or qual or emails):
        try:
            llm = get_chat_model(temperature=0.1)
            sys_prompt = (
                "You are a Cross-Document Business Intelligence Analyst. "
                "Connect quantitative facts (Excel/CSV) with qualitative reports (PDF/PPTX) and email discussions. "
                "CRITICAL RULES:\n"
                "1. Never invent or alter numerical values.\n"
                "2. Never present correlation as confirmed causation.\n"
                "3. Tag every observation with epistemic_type in ['VERIFIED_FACT', 'SOURCE_REPORTED_EXPLANATION', 'AI_INTERPRETATION'].\n"
                "Return JSON: {\"insights\": [{\"epistemic_type\": ..., \"observation\": ..., \"supporting_sources\": [...]}]}"
            )
            evidence_payload = {
                "quant_highlights": quant.get("highlights", []),
                "qual_snippets": [{"file": q["filename"], "loc": q["location_label"], "text": q["text"][:500]} for q in qual[:6]],
                "emails": [{"subject": e["subject"], "sender": e["sender"], "excerpt": e["body_excerpt"][:400]} for e in emails[:6]],
            }
            resp = invoke_with_retry(
                llm,
                [SystemMessage(content=sys_prompt), HumanMessage(content=json.dumps(evidence_payload, ensure_ascii=False))],
            )
            parsed = _extract_json_block(extract_response_text(resp))
            if parsed and isinstance(parsed.get("insights"), list):
                correlated_insights = parsed["insights"]
        except Exception as exc:
            logger.warning("Cross-document LLM correlation fallback used: %s", exc)

    if not correlated_insights and (qual or emails):
        for e in emails[:3]:
            correlated_insights.append(
                {
                    "epistemic_type": "SOURCE_REPORTED_EXPLANATION",
                    "observation": f"Email '{e['subject']}' from {e['sender']}: {e['body_excerpt'][:220]}",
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
    quant = state.get("quant_findings") or {}
    qual = state.get("qual_findings") or []
    emails = state.get("email_threads") or []
    insights = state.get("correlated_insights") or []
    citations = state.get("citations") or []
    memories = state.get("recalled_memories") or []

    sections_dict: dict[str, Any] = {}

    if is_llm_configured() and citations:
        try:
            llm = get_chat_model(temperature=0.15)
            sys_prompt = (
                "Generate an executive, evidence-backed Meeting Preparation Brief as STRICT JSON.\n"
                f"Required top-level JSON object key: \"sections\", containing ALL 13 keys exactly:\n{json.dumps(BRIEF_SECTIONS)}\n"
                "Each section value must be an object with:\n"
                "- \"summary\": concise, number-backed narrative (explicitly state 'No supporting data available in current documents.' if absent — never invent).\n"
                "- \"key_points\": list of bullet strings with exact numbers/periods/comparisons where available.\n"
                "- \"sources\": list of source filenames or email subjects used.\n"
                "Distinguish clearly between Verified Facts, Source-Reported Explanations, and AI Interpretations."
            )
            payload = {
                "region": region,
                "reporting_period": period,
                "meeting_context": context,
                "recalled_memories": memories,
                "quantitative_analysis": quant,
                "correlated_insights": insights,
                "qualitative_excerpts": [
                    {"filename": q["filename"], "location": q["location_label"], "text": q["text"][:600]}
                    for q in qual[:8]
                ],
                "email_discussions": [
                    {"subject": e["subject"], "sender": e["sender"], "date": e["sent_at"], "excerpt": e["body_excerpt"][:500]}
                    for e in emails[:8]
                ],
            }
            resp = invoke_with_retry(
                llm,
                [SystemMessage(content=sys_prompt), HumanMessage(content=json.dumps(payload, ensure_ascii=False))],
            )
            parsed = _extract_json_block(extract_response_text(resp))
            if parsed and isinstance(parsed.get("sections"), dict):
                sections_dict = parsed["sections"]
        except Exception as exc:
            logger.warning("LLM brief generation failed; building deterministic brief: %s", exc)

    # Deterministic fallback / gap-filler ensuring all 13 sections always exist
    if not sections_dict:
        hl = quant.get("highlights") or []
        email_bullets = [f"{e['subject']} ({e['sender']}): {e['body_excerpt'][:180]}" for e in emails[:4]]
        doc_bullets = [f"{q['filename']} [{q['location_label']}]: {q['text'][:180]}" for q in qual[:4]]
        src_names = list(dict.fromkeys(c["filename"] for c in citations))[:8]
        for sec in BRIEF_SECTIONS:
            if sec == "Executive Summary":
                summary = (
                    f"Meeting brief for {region} (period: {period}). "
                    + (f"Analyzed {quant.get('tables_analyzed', 0)} structured tables and {len(citations)} source references." if citations else "No supporting documents found.")
                )
                bullets = hl[:4] or doc_bullets[:3]
            elif sec in {"Value Performance", "Volume Performance", "Inventory Position", "Historical Trends"}:
                summary = "Quantitative metrics extracted deterministically via Pandas." if hl else "No quantitative tables available for this section."
                bullets = hl
            elif sec == "Important Email Discussions":
                summary = f"Found {len(emails)} relevant email message(s)." if emails else "No email conversations found for this region."
                bullets = email_bullets
            else:
                summary = "Synthesized from uploaded reports and emails." if doc_bullets else "No supporting data available in current documents."
                bullets = doc_bullets[:3]
            sections_dict[sec] = {"summary": summary, "key_points": bullets, "sources": src_names}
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
