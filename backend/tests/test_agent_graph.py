from __future__ import annotations

from langchain_core.messages import HumanMessage

from app.graphs.meeting_agent_graph import BRIEF_SECTIONS, build_meeting_agent_graph, get_checkpointer
from app.services.sample_data import load_china_sample_dataset


def test_meeting_brief_generation_and_followup_chat_memory(isolated_env):
    db = isolated_env
    load_china_sample_dataset(db)

    thread_id = "test-china-thread-1"
    with get_checkpointer() as checkpointer:
        graph = build_meeting_agent_graph(checkpointer=checkpointer)

        # 1. Generate 13-section meeting brief
        brief_res = graph.invoke(
            {
                "messages": [HumanMessage(content="Prepare me for my upcoming meeting with China covering the latest monthly performance.")],
                "mode": "brief",
                "user_query": "Prepare me for my upcoming meeting with China covering the latest monthly performance.",
                "region": "China",
                "reporting_period": "latest",
                "meeting_context": "Monthly review",
            },
            config={"configurable": {"thread_id": thread_id}},
        )

        brief = brief_res["final_brief"]
        assert brief is not None
        assert brief["region"] == "China"
        for section_name in BRIEF_SECTIONS:
            assert section_name in brief["sections"]
        assert len(brief["citations"]) > 0
        assert len(brief["quant_findings"] if "quant_findings" in brief else brief_res["quant_findings"]["highlights"]) > 0

        # 2. Follow-up conversational query using same thread_id memory
        chat_res = graph.invoke(
            {
                "messages": [HumanMessage(content="Why has China sales value declined and what did emails say about inventory?")],
                "mode": "chat",
                "user_query": "Why has China sales value declined and what did emails say about inventory?",
                "region": "China",
                "reporting_period": "latest",
            },
            config={"configurable": {"thread_id": thread_id}},
        )

        assert chat_res["final_answer"]
        assert len(chat_res["citations"]) > 0
