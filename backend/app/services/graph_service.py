from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import networkx as nx
from sqlalchemy.orm import Session

from app.db.models import Document, EmailMetadata, ExtractedTable, GraphEdge, GraphNode
from app.db.vector_store import VectorStore

logger = logging.getLogger(__name__)

_VERSION_NOISE_RE = re.compile(
    r"([_\-\s]+(v\d+(\.\d+)?|rev\d*|final|draft|wip|preliminary|updated|revised|corrected|latest|copy|sample|\(\d+\)))+",
    re.IGNORECASE,
)
_EXPLICIT_VER_RE = re.compile(r"\bv(\d+)\b|\brev[_\-\s]?(\d+)\b", re.IGNORECASE)
_SUPERSEDE_INTENT_RE = re.compile(
    r"\b(ignore\s+(the\s+)?previous|supersed|replac(e|ed|ing)|revised|updated\s+(version|sheet|deck|report|file|numbers)|corrected|final\s+version|use\s+this\s+instead)\b",
    re.IGNORECASE,
)
_DRAFT_INTENT_RE = re.compile(r"\b(draft|wip|preliminary|initial\s+cut)\b", re.IGNORECASE)
_QUOTE_SPLIT_RE = re.compile(r"\n\s*On\s.+?\swrote:\s*\n|\n\s*-----\s*Original Message\s*-----", re.IGNORECASE | re.DOTALL)


def strip_email_quotes(body: str) -> str:
    """Remove quoted reply tails and '>' lines so email embeddings don't duplicate older messages."""
    if not body:
        return ""
    head = _QUOTE_SPLIT_RE.split(body, maxsplit=1)[0]
    lines = [ln for ln in head.splitlines() if not ln.lstrip().startswith(">")]
    return "\n".join(lines).strip()


def compute_normalized_hash(extracted_text: str, tables: list[ExtractedTable] | None = None) -> str:
    """Fingerprint normalized text + table payloads to catch re-saved files with identical content."""
    norm_text = re.sub(r"\s+", " ", (extracted_text or "").lower()).strip()
    table_blobs = []
    for t in tables or []:
        table_blobs.append(
            {
                "cols": [str(c).strip().lower() for c in (t.columns_json or [])],
                "rows": t.rows_json or [],
            }
        )
    payload = json.dumps({"text": norm_text, "tables": table_blobs}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_table_schema_sigs(tables: list[ExtractedTable] | None) -> set[str]:
    if not tables:
        return set()
    return {
        "|".join(sorted(str(c).strip().lower() for c in (t.columns_json or [])))
        for t in tables
        if t.columns_json
    }


def compute_family_key(
    filename: str,
    region: str,
    reporting_period: str,
    file_type: str,
    tables: list[ExtractedTable] | None = None,
) -> str:
    """Build a canonical name-based family key grouping versions of the same logical document."""
    p = Path(filename)
    stem = _VERSION_NOISE_RE.sub("", p.stem).strip(" _-").lower()
    stem = re.sub(r"[^a-z0-9]+", "_", stem).strip("_") or "doc"
    return f"name:{region.lower()}:{file_type}:{stem}"


def _version_stage_score(filename: str, email_context_text: str = "") -> tuple[int, int, bool, bool]:
    blob = f"{filename} {email_context_text}"
    explicit_ver = 0
    for m in _EXPLICIT_VER_RE.finditer(blob):
        num = int(m.group(1) or m.group(2) or 0)
        explicit_ver = max(explicit_ver, num)

    stage = 0
    if re.search(r"\bfinal\b", blob, re.IGNORECASE):
        stage += 20
    if re.search(r"\b(revised|updated|corrected|latest)\b", blob, re.IGNORECASE):
        stage += 15
    if _DRAFT_INTENT_RE.search(blob):
        stage -= 10

    supersede_intent = bool(_SUPERSEDE_INTENT_RE.search(email_context_text) or _SUPERSEDE_INTENT_RE.search(filename))
    draft_intent = bool(_DRAFT_INTENT_RE.search(blob))
    return explicit_ver, stage, supersede_intent, draft_intent


def _upsert_node(
    db: Session,
    node_id: str,
    node_type: str,
    label: str,
    ref_id: str | None = None,
    properties: dict[str, Any] | None = None,
) -> GraphNode:
    node = db.query(GraphNode).filter(GraphNode.id == node_id).first()
    if node:
        node.label = label[:512]
        if ref_id is not None:
            node.ref_id = ref_id
        if properties:
            merged = dict(node.properties_json or {})
            merged.update(properties)
            node.properties_json = merged
    else:
        node = GraphNode(
            id=node_id,
            node_type=node_type,
            label=label[:512],
            ref_id=ref_id,
            properties_json=properties or {},
        )
        db.add(node)
        db.flush()
    return node


def _upsert_edge(
    db: Session,
    source_id: str,
    target_id: str,
    edge_type: str,
    weight: float = 1.0,
    properties: dict[str, Any] | None = None,
) -> None:
    if source_id == target_id:
        return
    edge = (
        db.query(GraphEdge)
        .filter(
            GraphEdge.source_id == source_id,
            GraphEdge.target_id == target_id,
            GraphEdge.edge_type == edge_type,
        )
        .first()
    )
    if edge:
        edge.weight = weight
        if properties:
            merged = dict(edge.properties_json or {})
            merged.update(properties)
            edge.properties_json = merged
    else:
        db.add(
            GraphEdge(
                source_id=source_id,
                target_id=target_id,
                edge_type=edge_type,
                weight=weight,
                properties_json=properties or {},
            )
        )
        db.flush()


def _doc_event_timestamp(db: Session, doc: Document) -> datetime:
    """Resolve effective timestamp from email sent_at, parent email sent_at, or created_at."""
    if doc.email_meta and doc.email_meta.sent_at:
        dt = doc.email_meta.sent_at
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    if doc.parent_email_id:
        parent_em = db.query(EmailMetadata).filter(EmailMetadata.document_id == doc.parent_email_id).first()
        if parent_em and parent_em.sent_at:
            dt = parent_em.sent_at
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    dt = doc.created_at or datetime.now(timezone.utc)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def resolve_version_and_update_graph(
    db: Session,
    doc: Document,
    vector_store: VectorStore | None = None,
) -> dict[str, Any]:
    """Build Email-Attachment-Entity graph edges and resolve duplicate/superseded versions."""
    tables = db.query(ExtractedTable).filter(ExtractedTable.document_id == doc.id).all()
    norm_hash = compute_normalized_hash(doc.extracted_text, tables)
    family_key = compute_family_key(
        filename=doc.filename,
        region=doc.region,
        reporting_period=doc.reporting_period,
        file_type=doc.file_type,
        tables=tables,
    )
    table_sigs = compute_table_schema_sigs(tables)
    doc.normalized_content_hash = norm_hash
    doc.family_key = family_key

    # 1. Create primary Document / Email node
    is_email = doc.source_type == "email"
    doc_node_id = f"email:{doc.id}" if is_email else f"doc:{doc.id}"
    _upsert_node(
        db,
        node_id=doc_node_id,
        node_type="Email" if is_email else "Document",
        label=doc.filename,
        ref_id=doc.id,
        properties={
            "file_type": doc.file_type,
            "source_type": doc.source_type,
            "region": doc.region,
            "reporting_period": doc.reporting_period,
            "family_key": family_key,
            "is_latest": doc.is_latest,
            "version_number": doc.version_number,
        },
    )

    # 2. Mail structural edges (Person, Thread, REPLIES_TO, HAS_ATTACHMENT)
    parent_email_text = ""
    if is_email and doc.email_meta:
        em = doc.email_meta
        parent_email_text = f"{em.subject}\n{em.body_text}"
        if em.sender:
            sender_id = f"person:{em.sender.lower()}"
            _upsert_node(db, sender_id, "Person", em.sender)
            _upsert_edge(db, sender_id, doc_node_id, "SENT")
        for rec in (em.recipients or [])[:10]:
            rec_id = f"person:{rec.lower()}"
            _upsert_node(db, rec_id, "Person", rec)
            _upsert_edge(db, doc_node_id, rec_id, "RECEIVED")
        if em.thread_id:
            t_id = f"thread:{em.thread_id}"
            _upsert_node(db, t_id, "Thread", em.subject, ref_id=em.thread_id)
            _upsert_edge(db, doc_node_id, t_id, "PART_OF")
        if em.in_reply_to:
            parent_em = (
                db.query(EmailMetadata)
                .filter(EmailMetadata.internet_message_id == em.in_reply_to)
                .first()
            )
            if parent_em:
                _upsert_edge(db, doc_node_id, f"email:{parent_em.document_id}", "REPLIES_TO")

    if doc.parent_email_id:
        _upsert_edge(db, f"email:{doc.parent_email_id}", doc_node_id, "HAS_ATTACHMENT")
        parent_em = db.query(EmailMetadata).filter(EmailMetadata.document_id == doc.parent_email_id).first()
        if parent_em:
            parent_email_text = f"{parent_em.subject}\n{parent_em.body_text}"
        if doc.thread_id:
            t_node_id = f"thread:{doc.thread_id}"
            _upsert_node(db, t_node_id, "Thread", f"Thread {doc.thread_id[:24]}", ref_id=doc.thread_id)
            _upsert_edge(db, doc_node_id, t_node_id, "PART_OF")

    # 3. Entity edges (Region, Reporting Period, Business Categories)
    if doc.region and doc.region != "unknown":
        reg_id = f"entity:region:{doc.region}"
        _upsert_node(db, reg_id, "Entity", f"Region: {doc.region}")
        _upsert_edge(db, doc_node_id, reg_id, "MENTIONS")
    if doc.reporting_period and doc.reporting_period != "unknown":
        per_id = f"entity:period:{doc.reporting_period}"
        _upsert_node(db, per_id, "Entity", f"Period: {doc.reporting_period}")
        _upsert_edge(db, doc_node_id, per_id, "MENTIONS")
    for cat in (doc.categories or [])[:5]:
        cat_id = f"entity:category:{cat}"
        _upsert_node(db, cat_id, "Entity", f"Category: {cat}")
        _upsert_edge(db, doc_node_id, cat_id, "MENTIONS")

    # 4. Content-identical & version supersession resolution (for non-email docs / attachments)
    superseded_ids: list[str] = []
    conflict_ids: list[str] = []

    if not is_email:
        # 4a. Identical normalized content check (catches re-saved/forwarded copies)
        same_docs = (
            db.query(Document)
            .filter(
                Document.id != doc.id,
                Document.source_type != "email",
                Document.normalized_content_hash == norm_hash,
            )
            .all()
        )
        for sd in same_docs:
            sd_node = f"doc:{sd.id}"
            _upsert_edge(db, doc_node_id, sd_node, "SAME_CONTENT_AS", properties={"hash": norm_hash[:12]})
            # Never revive an already-seen or already-superseded content duplicate as is_latest=True
            target_id = sd.superseded_by_doc_id or sd.id
            doc.is_latest = False
            doc.superseded_by_doc_id = target_id
            doc.supersession_reason = f"Identical content to existing '{sd.filename}'"
            if vector_store:
                try:
                    vector_store.delete_by_document_id(doc.id)
                except Exception:
                    pass
            _upsert_node(db, doc_node_id, "Document", doc.filename, properties={"is_latest": False})
            db.commit()
            return {"superseded": [], "conflicts": [], "duplicate_of": target_id}

        # 4b. Family / overlapping table schema / same-thread revision check
        potential_docs = (
            db.query(Document)
            .filter(
                Document.id != doc.id,
                Document.source_type != "email",
                Document.is_latest.is_(True),
                Document.file_type == doc.file_type,
                Document.region == doc.region,
            )
            .all()
        )
        new_ver, new_stage, new_sup_intent, _ = _version_stage_score(doc.filename, parent_email_text)
        candidates: list[Document] = []
        for cand in potential_docs:
            if cand.family_key == family_key:
                candidates.append(cand)
                continue
            same_thread = bool(doc.thread_id and doc.thread_id == cand.thread_id)
            if same_thread and new_sup_intent:
                candidates.append(cand)
                continue
            if table_sigs:
                cand_tables = db.query(ExtractedTable).filter(ExtractedTable.document_id == cand.id).all()
                if table_sigs & compute_table_schema_sigs(cand_tables):
                    candidates.append(cand)

        new_ts = _doc_event_timestamp(db, doc)

        for old_doc in candidates:
            old_em_text = ""
            if old_doc.parent_email_id:
                pem = db.query(EmailMetadata).filter(EmailMetadata.document_id == old_doc.parent_email_id).first()
                if pem:
                    old_em_text = f"{pem.subject}\n{pem.body_text}"
            old_ver, old_stage, _, old_draft = _version_stage_score(old_doc.filename, old_em_text)
            old_ts = _doc_event_timestamp(db, old_doc)

            same_thread = bool(doc.thread_id and doc.thread_id == old_doc.thread_id)
            new_wins = (
                new_sup_intent
                or (new_ver > old_ver)
                or (new_stage > old_stage)
                or (old_draft and not _DRAFT_INTENT_RE.search(doc.filename))
                or (same_thread and new_ts >= old_ts)
            )
            old_wins = (old_ver > new_ver) or (old_stage > new_stage and not new_sup_intent)

            old_node_id = f"doc:{old_doc.id}"
            if new_wins and not old_wins:
                reason = (
                    f"Superseded by '{doc.filename}' "
                    f"(v{max(old_doc.version_number + 1, new_ver or 2)}, ts={new_ts.date().isoformat()})"
                )
                old_doc.is_latest = False
                old_doc.superseded_by_doc_id = doc.id
                old_doc.supersession_reason = reason
                doc.version_number = max(doc.version_number, old_doc.version_number + 1)
                _upsert_edge(db, doc_node_id, old_node_id, "SUPERSEDES", properties={"reason": reason})
                _upsert_node(
                    db,
                    old_node_id,
                    "Document",
                    old_doc.filename,
                    properties={"is_latest": False, "version_number": old_doc.version_number},
                )
                _upsert_node(
                    db,
                    doc_node_id,
                    "Document",
                    doc.filename,
                    properties={"is_latest": True, "version_number": doc.version_number},
                )
                if vector_store:
                    try:
                        vector_store.delete_by_document_id(old_doc.id)
                    except Exception:
                        pass
                superseded_ids.append(old_doc.id)
            elif old_wins:
                reason = f"Older/draft version superseded by existing '{old_doc.filename}'"
                doc.is_latest = False
                doc.superseded_by_doc_id = old_doc.id
                doc.supersession_reason = reason
                _upsert_edge(db, old_node_id, doc_node_id, "SUPERSEDES", properties={"reason": reason})
                _upsert_node(db, doc_node_id, "Document", doc.filename, properties={"is_latest": False})
                if vector_store:
                    try:
                        vector_store.delete_by_document_id(doc.id)
                    except Exception:
                        pass
            else:
                # Different threads/sources with differing content & no clear revision signal -> flag conflict!
                c_reason = (
                    f"Conflicting values/content for {doc.region} ({doc.reporting_period}) "
                    f"between '{old_doc.filename}' and '{doc.filename}'"
                )
                _upsert_edge(db, doc_node_id, old_node_id, "CONFLICTS_WITH", properties={"reason": c_reason})
                conflict_ids.append(old_doc.id)

    db.commit()
    return {"superseded": superseded_ids, "conflicts": conflict_ids, "duplicate_of": None}


def build_networkx_graph(db: Session) -> nx.MultiDiGraph:
    """Load PostgreSQL graph_nodes & graph_edges into an in-memory NetworkX MultiDiGraph."""
    G = nx.MultiDiGraph()
    for node in db.query(GraphNode).all():
        G.add_node(
            node.id,
            node_type=node.node_type,
            label=node.label,
            ref_id=node.ref_id,
            **(node.properties_json or {}),
        )
    for edge in db.query(GraphEdge).all():
        G.add_edge(
            edge.source_id,
            edge.target_id,
            key=edge.edge_type,
            edge_type=edge.edge_type,
            weight=edge.weight,
            **(edge.properties_json or {}),
        )
    return G


def traverse_graph(db: Session, query_or_region: str, hops: int = 2) -> dict[str, Any]:
    """Multi-hop NetworkX traversal returning connected emails, latest docs, superseded docs, and conflicts."""
    G = build_networkx_graph(db)
    if G.number_of_nodes() == 0:
        return {"matched_seeds": [], "emails": [], "latest_documents": [], "superseded_documents": [], "conflicts": []}

    tokens = [t.strip().lower() for t in re.split(r"[\s,]+", query_or_region) if len(t.strip()) >= 2]
    seeds: list[str] = []
    for nid, attrs in G.nodes(data=True):
        label = str(attrs.get("label", "")).lower()
        region = str(attrs.get("region", "")).lower()
        if any(tok in label or tok in region or tok in nid.lower() for tok in tokens):
            seeds.append(nid)

    visited: set[str] = set(seeds)
    frontier: set[str] = set(seeds)
    undirected = G.to_undirected()
    for _ in range(max(1, min(hops, 3))):
        next_frontier: set[str] = set()
        for n in frontier:
            if n in undirected:
                for nbr in undirected.neighbors(n):
                    if nbr not in visited:
                        visited.add(nbr)
                        next_frontier.add(nbr)
        frontier = next_frontier

    emails: list[dict[str, Any]] = []
    latest_docs: list[dict[str, Any]] = []
    superseded_docs: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    for nid in visited:
        attrs = G.nodes[nid]
        ntype = attrs.get("node_type")
        if ntype == "Email":
            emails.append({"document_id": attrs.get("ref_id"), "subject": attrs.get("label"), "region": attrs.get("region")})
        elif ntype == "Document":
            entry = {
                "document_id": attrs.get("ref_id"),
                "filename": attrs.get("label"),
                "region": attrs.get("region"),
                "reporting_period": attrs.get("reporting_period"),
                "version_number": attrs.get("version_number", 1),
                "is_latest": attrs.get("is_latest", True),
            }
            if entry["is_latest"]:
                latest_docs.append(entry)
            else:
                superseded_docs.append(entry)

    for u, v, data in G.edges(data=True):
        if data.get("edge_type") == "CONFLICTS_WITH" and (u in visited or v in visited):
            conflicts.append(
                {
                    "source": G.nodes[u].get("label", u),
                    "target": G.nodes[v].get("label", v),
                    "reason": data.get("reason", "Conflicting data across sources"),
                }
            )

    return {
        "matched_seeds": seeds[:10],
        "emails": emails,
        "latest_documents": latest_docs,
        "superseded_documents": superseded_docs,
        "conflicts": conflicts,
    }


def get_subgraph_for_ui(db: Session, region: str = "", limit: int = 160) -> dict[str, Any]:
    """Return nodes, edges, and version/conflict counts formatted for the React Graph Explorer."""
    G = build_networkx_graph(db)
    if G.number_of_nodes() == 0:
        return {"nodes": [], "edges": [], "stats": {"total_nodes": 0, "total_edges": 0, "superseded_count": 0, "conflict_count": 0}}

    selected_nodes: set[str] = set()
    if region and region.lower() not in {"all", ""}:
        reg_low = region.lower()
        for nid, attrs in G.nodes(data=True):
            if nid.lower() == f"entity:region:{reg_low}" or str(attrs.get("region", "")).lower() == reg_low:
                selected_nodes.add(nid)
        # Expand 1 hop around selected nodes to include senders, threads, and superseded links
        undirected = G.to_undirected()
        for n in list(selected_nodes):
            if n in undirected:
                selected_nodes.update(undirected.neighbors(n))
        ordered_nodes = sorted(
            selected_nodes,
            key=lambda n: (
                0 if G.nodes[n].get("node_type") in {"Document", "Email"} else 1,
                -G.degree(n),
            ),
        )[:limit]
    else:
        ordered_nodes = sorted(
            G.nodes(),
            key=lambda n: (
                0 if G.nodes[n].get("node_type") in {"Document", "Email"} else 1,
                -G.degree(n),
            ),
        )[:limit]

    sub = G.subgraph(ordered_nodes)
    nodes_out = []
    superseded_count = 0
    for nid, attrs in sub.nodes(data=True):
        is_latest = attrs.get("is_latest", True)
        if attrs.get("node_type") == "Document" and not is_latest:
            superseded_count += 1
        nodes_out.append(
            {
                "id": nid,
                "node_type": attrs.get("node_type", "Entity"),
                "label": attrs.get("label", nid),
                "ref_id": attrs.get("ref_id"),
                "is_latest": is_latest,
                "version_number": attrs.get("version_number", 1),
                "region": attrs.get("region", ""),
                "reporting_period": attrs.get("reporting_period", ""),
            }
        )

    edges_out = []
    conflict_count = 0
    for u, v, data in sub.edges(data=True):
        etype = data.get("edge_type", "LINK")
        if etype == "CONFLICTS_WITH":
            conflict_count += 1
        edges_out.append(
            {
                "source": u,
                "target": v,
                "edge_type": etype,
                "reason": data.get("reason", ""),
            }
        )

    return {
        "nodes": nodes_out,
        "edges": edges_out,
        "stats": {
            "total_nodes": len(nodes_out),
            "total_edges": len(edges_out),
            "superseded_count": superseded_count,
            "conflict_count": conflict_count,
        },
    }
