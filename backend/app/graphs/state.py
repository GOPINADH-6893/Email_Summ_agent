from __future__ import annotations

from typing import Annotated, Any, TypedDict
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class MeetingAgentState(TypedDict, total=False):
    """Shared LangGraph state for Meeting Brief Generation & Conversational Follow-up."""

    messages: Annotated[list[BaseMessage], add_messages]
    mode: str  # "brief" | "chat"
    user_query: str
    region: str
    reporting_period: str
    meeting_context: str
    focus_categories: list[str]

    # Routing flags
    needs_quantitative: bool
    needs_qualitative: bool

    # Evidence & memory
    recalled_memories: list[dict[str, Any]]
    quant_findings: dict[str, Any]
    qual_findings: list[dict[str, Any]]
    email_threads: list[dict[str, Any]]
    citations: list[dict[str, Any]]
    tool_trace: list[dict[str, Any]]

    # Synthesis & Verification
    correlated_insights: list[dict[str, Any]]
    verification_warnings: list[str]
    final_brief: dict[str, Any] | None
    final_answer: str | None
