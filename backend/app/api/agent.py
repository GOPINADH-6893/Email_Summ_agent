from __future__ import annotations

import uuid
from langchain_core.messages import HumanMessage
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.llm import is_llm_configured
from app.db.models import AgentMemory, Document, ExtractedTable, MailAccount, MeetingBrief
from app.db.session import get_db
from app.graphs.meeting_agent_graph import build_meeting_agent_graph, get_checkpointer

router = APIRouter(prefix="/api", tags=["agent"])


class BriefRequest(BaseModel):
    region: str = "China"
    reporting_period: str = "latest"
    meeting_context: str = ""
    prompt: str = ""
    focus_categories: list[str] = []


class ChatRequest(BaseModel):
    question: str
    thread_id: str | None = None
    region: str = "China"
    reporting_period: str = "latest"
    brief_id: str | None = None
    focus_categories: list[str] = []


@router.get("/dashboard")
def get_dashboard_stats(db: Session = Depends(get_db)):
    total_docs = db.query(func.count(Document.id)).scalar() or 0
    total_emails = db.query(func.count(Document.id)).filter(Document.source_type == "email").scalar() or 0
    total_tables = db.query(func.count(ExtractedTable.id)).scalar() or 0
    accounts_count = db.query(func.count(MailAccount.id)).scalar() or 0

    region_rows = (
        db.query(Document.region, func.count(Document.id))
        .group_by(Document.region)
        .all()
    )
    docs_by_region = {r or "unknown": cnt for r, cnt in region_rows}

    recent_uploads = db.query(Document).order_by(Document.created_at.desc()).limit(8).all()
    recent_briefs = db.query(MeetingBrief).order_by(MeetingBrief.created_at.desc()).limit(5).all()

    return {
        "total_documents": total_docs,
        "total_emails": total_emails,
        "total_tables": total_tables,
        "connected_accounts": accounts_count,
        "llm_configured": is_llm_configured(),
        "documents_by_region": docs_by_region,
        "recent_uploads": [
            {
                "id": d.id,
                "filename": d.filename,
                "source_type": d.source_type,
                "region": d.region,
                "reporting_period": d.reporting_period,
                "doc_type": d.doc_type,
                "status": d.status,
                "is_sample": d.is_sample,
                "created_at": d.created_at.isoformat(),
            }
            for d in recent_uploads
        ],
        "recent_briefs": [
            {
                "id": b.id,
                "region": b.region,
                "reporting_period": b.reporting_period,
                "meeting_context": b.meeting_context,
                "thread_id": b.thread_id,
                "created_at": b.created_at.isoformat(),
            }
            for b in recent_briefs
        ],
    }


@router.post("/agent/brief")
def generate_meeting_brief(req: BriefRequest, db: Session = Depends(get_db)):
    thread_id = f"brief-{uuid.uuid4()}"
    user_query = req.prompt.strip() or (
        f"Prepare me for an upcoming meeting with {req.region} covering {req.reporting_period}. "
        f"{req.meeting_context}".strip()
    )

    with get_checkpointer() as checkpointer:
        graph = build_meeting_agent_graph(checkpointer=checkpointer)
        result = graph.invoke(
            {
                "messages": [HumanMessage(content=user_query)],
                "mode": "brief",
                "user_query": user_query,
                "region": req.region,
                "reporting_period": req.reporting_period,
                "meeting_context": req.meeting_context,
                "focus_categories": req.focus_categories,
            },
            config={"configurable": {"thread_id": thread_id}},
        )

    brief_data = result.get("final_brief") or {}
    brief_record = MeetingBrief(
        region=brief_data.get("region", req.region),
        reporting_period=brief_data.get("reporting_period", req.reporting_period),
        meeting_context=req.meeting_context,
        thread_id=thread_id,
        brief_json=brief_data,
    )
    db.add(brief_record)
    db.commit()
    db.refresh(brief_record)

    return {
        "id": brief_record.id,
        "thread_id": thread_id,
        "region": brief_record.region,
        "reporting_period": brief_record.reporting_period,
        "meeting_context": brief_record.meeting_context,
        "created_at": brief_record.created_at.isoformat(),
        **brief_data,
    }


@router.get("/agent/briefs")
def list_briefs(db: Session = Depends(get_db)):
    briefs = db.query(MeetingBrief).order_by(MeetingBrief.created_at.desc()).limit(25).all()
    return [
        {
            "id": b.id,
            "region": b.region,
            "reporting_period": b.reporting_period,
            "meeting_context": b.meeting_context,
            "thread_id": b.thread_id,
            "created_at": b.created_at.isoformat(),
        }
        for b in briefs
    ]


@router.get("/agent/briefs/{brief_id}")
def get_brief(brief_id: str, db: Session = Depends(get_db)):
    b = db.query(MeetingBrief).filter(MeetingBrief.id == brief_id).first()
    if not b:
        raise HTTPException(status_code=404, detail="Meeting brief not found")
    return {
        "id": b.id,
        "thread_id": b.thread_id,
        "created_at": b.created_at.isoformat(),
        **(b.brief_json or {}),
    }


@router.post("/agent/chat")
def ask_documents(req: ChatRequest, db: Session = Depends(get_db)):
    thread_id = req.thread_id
    region = req.region
    period = req.reporting_period
    meeting_context = ""

    if req.brief_id:
        brief = db.query(MeetingBrief).filter(MeetingBrief.id == req.brief_id).first()
        if brief:
            thread_id = thread_id or brief.thread_id
            region = brief.region or region
            period = brief.reporting_period or period
            meeting_context = brief.meeting_context

    if not thread_id:
        thread_id = f"chat-{uuid.uuid4()}"

    with get_checkpointer() as checkpointer:
        graph = build_meeting_agent_graph(checkpointer=checkpointer)
        result = graph.invoke(
            {
                "messages": [HumanMessage(content=req.question)],
                "mode": "chat",
                "user_query": req.question,
                "region": region,
                "reporting_period": period,
                "meeting_context": meeting_context,
                "focus_categories": req.focus_categories,
            },
            config={"configurable": {"thread_id": thread_id}},
        )

    return {
        "thread_id": thread_id,
        "region": result.get("region", region),
        "answer": result.get("final_answer") or "",
        "citations": result.get("citations") or [],
        "correlated_insights": result.get("correlated_insights") or [],
        "tool_trace": result.get("tool_trace") or [],
    }


@router.get("/agent/memories")
def list_memories(db: Session = Depends(get_db)):
    rows = db.query(AgentMemory).order_by(AgentMemory.updated_at.desc()).limit(50).all()
    return [
        {
            "id": r.id,
            "scope": r.scope,
            "memory_key": r.memory_key,
            "content": r.content,
            "updated_at": r.updated_at.isoformat(),
        }
        for r in rows
    ]
