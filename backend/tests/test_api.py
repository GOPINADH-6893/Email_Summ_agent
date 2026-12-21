from __future__ import annotations

from app.api.agent import (
    BriefRequest,
    ChatRequest,
    generate_meeting_brief,
    get_dashboard_stats,
    ask_documents,
    list_briefs,
)
from app.api.documents import clear_all_stored_data, get_document_detail, list_documents, load_sample_china_data
from app.api.graph import get_knowledge_graph, rebuild_knowledge_graph
from app.db.models import MailAccount
from app.main import health_check


def test_fastapi_endpoints_end_to_end(isolated_env):
    db = isolated_env

    health = health_check()
    assert health["status"] == "ok"

    loaded = load_sample_china_data(db=db)
    assert loaded["loaded"] == 5

    dash = get_dashboard_stats(db=db)
    assert dash["total_documents"] == 9
    assert dash["total_emails"] == 4
    assert dash["documents_by_region"]["China"] == 9

    graph_data = get_knowledge_graph(region="China", limit=160, db=db)
    assert graph_data["stats"]["total_nodes"] > 5
    assert graph_data["stats"]["superseded_count"] >= 1

    docs = list_documents(region="China", reporting_period="", category="", source_type="", search="", limit=50, db=db)
    assert len(docs) == 9

    detail = get_document_detail(doc_id=docs[0]["id"], db=db)
    assert detail["id"] == docs[0]["id"]

    brief_data = generate_meeting_brief(
        BriefRequest(region="China", reporting_period="latest", meeting_context="Monthly sync", prompt=""),
        db=db,
    )
    assert brief_data["region"] == "China"
    assert "Executive Summary" in brief_data["sections"]
    assert len(list_briefs(db=db)) == 1

    chat_data = ask_documents(
        ChatRequest(
            question="What happened to China sales value and inventory?",
            thread_id=brief_data["thread_id"],
            region="China",
            brief_id=brief_data["id"],
        ),
        db=db,
    )
    assert chat_data["thread_id"] == brief_data["thread_id"]
    assert len(chat_data["citations"]) > 0

    # Rebuild graph and confirm non-zero nodes returned cleanly
    rebuilt = rebuild_knowledge_graph(db=db)
    assert rebuilt["rebuilt_documents"] == 9
    assert rebuilt["stats"]["total_nodes"] > 5

    # Strict HCP category filter should skip unrelated Value/Inventory sections & non-HCP tables
    hcp_brief = generate_meeting_brief(
        BriefRequest(
            region="China",
            reporting_period="latest",
            meeting_context="HCP feedback check",
            prompt="",
            focus_categories=["HCP Insights"],
        ),
        db=db,
    )
    assert hcp_brief["sections"]["Value Performance"]["summary"].startswith("Filtered out")
    assert all("v2_FINAL" not in c["filename"] for c in hcp_brief["citations"])

    # Clear all stored data keeps connected MailAccount while resetting cursor & wiping docs/graph
    acc = MailAccount(provider="gmail", email_address="test@example.com", sync_cursor="12345")
    db.add(acc)
    db.commit()

    cleared = clear_all_stored_data(db=db)
    assert cleared["cleared_documents"] == 9
    assert cleared["sync_cursors_reset"] is True
    assert list_documents(region="", reporting_period="", category="", source_type="", search="", limit=50, db=db) == []
    assert get_knowledge_graph(region="", limit=160, db=db)["stats"]["total_nodes"] == 0
    db.refresh(acc)
    assert acc.sync_cursor is None
