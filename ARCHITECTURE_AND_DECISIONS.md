# Architecture & Engineering Decisions Log

This living document tracks every architectural decision, data flow, schema design, and incremental change made in the **AI-Powered Meeting Preparation Agent** project.

---

## 1. System Overview & Core Flow

The system is an AI-powered regional meeting preparation & email intelligence platform built with **FastAPI**, **LangGraph**, **Pandas**, **PostgreSQL 18**, **ChromaDB**, and **React**.

```mermaid
flowchart TB
    subgraph Sources["Mail & Document Sources"]
        Gmail["Personal / Enterprise Gmail (OAuth2 + historyId)"]
        Outlook["Outlook / Graph (Future Connector)"]
        Manual["Manual Upload (.eml/.msg/.pdf/.xlsx/.pptx/.docx/.csv/.txt)"]
    end

    subgraph Ingestion["Ingestion & Classification Pipeline"]
        Sync["Incremental Mail Sync Worker"]
        Parse["Format-Specific Parsers (Structure & Tables Preserved)"]
        Classify["Rule-First + LLM Multi-Label Classifier"]
    end

    subgraph Storage["Persistence Layer (Native Windows, No Docker)"]
        PG["PostgreSQL 18 (Metadata, Email Threads, Extracted Tables, Briefs, LangGraph Memory)"]
        Vec["Embedded ChromaDB (Semantic Chunks via VectorStore Interface)"]
        Raw["Local File Store (SHA-256 Deduplicated Attachments)"]
    end

    subgraph Agent["LangGraph Tool-Using Meeting Prep & Q&A Agent"]
        Memory["PostgresSaver Checkpointer + Long-Term Agent Memories"]
        Tools["Tools: search_emails, get_thread, search_chunks, query_tables, run_pandas_analysis, memory"]
        Corr["Cross-Document Correlation + Epistemic Tagging"]
        Verify["Source Citation Verification"]
        Out["13-Section Meeting Brief / Conversational Q&A"]
    end

    Gmail & Outlook & Manual --> Sync --> Parse --> Classify
    Classify --> PG & Vec & Raw
    PG & Vec --> Tools
    Memory <--> Tools --> Corr --> Verify --> Out
```

---

## 2. Decision Log

| Date | ID | Decision | Rationale | Alternatives Considered |
|---|---|---|---|---|
| 2026-12-10 | ADR-001 | **Native Windows Stack (No Docker)** | Local PostgreSQL 18 (`postgresql-x64-18`) is already running with pgAdmin, Python 3.14.3 and Node 26.13 are installed. Avoiding Docker removes friction. | Docker Compose |
| 2026-12-10 | ADR-002 | **PostgreSQL 18 + Embedded ChromaDB behind `VectorStore` abstraction** | `pgvector` (`vector.control`) is not pre-installed in the local PostgreSQL 18 `share/extension` directory. Embedded ChromaDB runs in-process with zero setup while PostgreSQL 18 handles relational metadata, structured tables, sync cursors, and LangGraph checkpoint memory. Switching to `pgvector` later only requires adding a `PgVectorStore` adapter and toggling `VECTOR_BACKEND`. | Installing/compiling `pgvector` for PG18 on Windows; SQLite-only |
| 2026-12-10 | ADR-003 | **Google Gemini Free Tier primary + NVIDIA NIM fallback** | Configured via `LLM_PROVIDER=gemini|nim` in `core/llm.py` with retry/backoff to handle free-tier rate limits smoothly. | OpenAI / Ollama |
| 2026-12-10 | ADR-004 | **Gmail OAuth2 First, Modular `MailConnector` Interface** | User requested connecting personal Gmail first while keeping Outlook (Microsoft Graph) pluggable via a shared `MailConnector` protocol. | Hardcoding Gmail directly into API routes |
| 2026-12-10 | ADR-005 | **Deterministic Pandas Math (`run_pandas_analysis`)** | LLMs must never compute financial/inventory metrics. All deltas, MoM/YoY percentages, inventory days/positions, and missing-metric checks are calculated in Pandas over `extracted_tables`. | Asking the LLM to compute numbers from text |
| 2026-12-10 | ADR-006 | **Epistemic Tagging & Source Verification** | Cross-document findings explicitly separate `VERIFIED_FACT`, `SOURCE_REPORTED_EXPLANATION`, and `AI_INTERPRETATION`, preventing correlation from being presented as confirmed causation. | Unstructured prose summaries |
| 2026-12-10 | ADR-007 | **Rule-First + Optional LLM Classification** | Deterministic keyword/header rules extract email threads, currencies, dates, and obvious regions/categories first, minimizing LLM calls when syncing thousands of emails on free-tier API keys. | Calling LLM on every email chunk indiscriminately |

---

## 3. Change History

- **Step 1 (Init)**: Created `ARCHITECTURE_AND_DECISIONS.md`, `README.md`, `.gitignore`, `backend/pyproject.toml`, and `backend/.env.example`.
- **Step 2 (Database & Storage)**: Implemented PostgreSQL 18 SQLAlchemy models (`mail_accounts`, `sync_jobs`, `documents`, `email_metadata`, `extracted_tables`, `meeting_briefs`, `agent_memories`) in `backend/app/db/models.py` and `VectorStore` interface with embedded ChromaDB (`backend/app/db/vector_store.py`).
- **Step 3 (Mail Connector & Parsers)**: Implemented personal Gmail OAuth2 & incremental `historyId` sync (`backend/app/connectors/gmail_connector.py`), structure-preserving parsers for PDF, XLSX/XLS, PPTX/PPT, DOCX/DOC, EML/MSG, CSV, and TXT (`backend/app/parsers/`), rule-first + LLM classifier (`backend/app/services/classifier.py`), and deduplicating ingestion pipeline (`backend/app/services/ingestion_service.py`).
- **Step 4 (LangGraph Agent & Pandas Engine)**: Implemented deterministic Pandas analysis (`backend/app/services/quant_engine.py`), LangGraph tools (`backend/app/graphs/tools.py`), and conditional `MeetingAgentState` workflow with `PostgresSaver` memory and epistemic tagging (`backend/app/graphs/meeting_agent_graph.py`).
- **Step 5 (FastAPI API & Synthetic Data)**: Implemented `/api/mail/*`, `/api/documents/*`, `/api/dashboard`, `/api/agent/brief`, and `/api/agent/chat` endpoints plus synthetic China POC sample generator (`backend/app/services/sample_data.py`).
- **Step 6 (React Frontend)**: Built Dashboard, Mail & Documents (Gmail OAuth + sync progress + multi-upload + preview drawer), Meeting Preparation (13-section brief + cross-document insights), and Ask Your Documents (conversational Q&A with thread memory & citations).
- **Step 7 (Verification)**: Verified React production bundle (`tsc -b && vite build`), replaced deprecated `ExcelFile.parse` with `pd.read_excel`, and added full `pytest` coverage across parsers, Pandas quantitative engine, LangGraph workflow, and FastAPI HTTP routes.
- **Step 8 (Port & Local DB Setup)**: Updated backend port to `8005` (`GOOGLE_REDIRECT_URI=http://localhost:8005/api/mail/gmail/callback`) and frontend port to `5175` (`FRONTEND_URL=http://localhost:5175`, Vite proxy -> `8005`).
- **Step 9 (Mail-First Graph & Version Resolution)**: Added `graph_nodes` and `graph_edges` in PostgreSQL 18 + NetworkX traversal (`backend/app/services/graph_service.py`), normalized content & family-key version resolution (`SUPERSEDES`, `SAME_CONTENT_AS`, `CONFLICTS_WITH`), quoted-reply stripping, `is_latest` filtering in Pandas/ChromaDB, on-demand `fetch_live_gmail_emails` & `traverse_knowledge_graph` LangGraph tools, Mail-First UI, and interactive React Knowledge Graph Explorer (`GraphExplorerPage.tsx`).
- **Step 10 (Gmail OAuth2 PKCE State Fix)**: Preserved `google-auth-oauthlib` 1.5.0 PKCE `code_verifier` across `authorization_url` -> `/api/mail/gmail/callback` keyed by OAuth `state` in `gmail_connector.py`.
- **Step 11 (Browser E2E & LLM Fallback Resilience)**: Browser E2E testing caught `gemini-3.8-flash` `503 UNAVAILABLE` / free-tier 20-req/day `429` exhaustion stalling retries. Switched default to `gemini-3.6-flash` with `max_retries=0`, added a 10-minute per-model circuit breaker rotating through `gemini-3.6-flash -> gemini-3.5-flash -> gemini-3.5-flash-lite -> NVIDIA NIM` in `backend/app/core/llm.py`, and avoided redundant tool-loop LLM calls in `brief` mode when baseline hybrid + Graph-RAG retrieval already gathered evidence.
- **Step 12 (Gmail Initial Backfill & 16-Email Live Test Pack)**: Fixed `gmail_oauth_callback` setting `sync_cursor` prematurely before initial backfill (which caused `history.list` to return 0 historical emails), added auto-sync on OAuth connect + `full_resync` backfill toggle + `DELETE /api/documents/clear-samples`, and created `seed_gmail_smtp.py` exporting/sending 16 China HCP & Business test emails.
- **Step 13 (Single-Port SPA Serving for Cloudflare Tunnel)**: Updated `backend/app/main.py` to serve `frontend/dist` directly on port `8005` alongside `/api/*` so a single `cloudflared` tunnel URL serves the entire application cleanly.
- **Step 14 (Multi-Region 15-Email & Excel Test Pack)**: Created `seed_multiregion_smtp.py` exporting and sending 15 emails across Japan (with `v1_DRAFT -> v2_FINAL`), India (low-inventory `<15 DOH` alert), EMEA, North America, and LATAM (high-inventory `>60 DOH` alert), each with its own `.xlsx` attachment; added all 7 regions to `GraphExplorerPage.tsx`, `ChatPage.tsx`, `MeetingPrepPage.tsx`, and `DocumentsPage.tsx`.
- **Step 15 (Free 24/7 Cloud Deployment Support)**: Implemented `PgVectorStore` in `backend/app/db/vector_store.py` (`VECTOR_BACKEND=pgvector`), proxy-aware dynamic Gmail OAuth2 redirect URLs (`GOOGLE_REDIRECT_URI=auto`, `FRONTEND_URL=auto`) in `backend/app/api/mail.py`, cloud-safe `DATABASE_URL` normalization & `bootstrap.py`, multi-stage `Dockerfile` (port `7860` for Hugging Face Spaces 16 GB Free tier), `.dockerignore`, and `DEPLOY.md` for Neon + Hugging Face Spaces.
- **Step 16 (Neon CLI, Skills, MCP & Project Link)**: Installed `neon` CLI (`9.22.2`), linked project `raspy-night-10408794` (`production` branch `br-dark-bonus-bl6dfh0i`) in org `org-shy-wildflower-90646293` via `neon init -y --agent antigravity`, installed all 7 Neon user-level agent skills (`neon`, `neon-ai-gateway`, `neon-auth`, `neon-functions`, `neon-object-storage`, `neon-postgres`, `neon-realtime`), configured the Neon MCP server in `mcp_config.json`, generated `neon.ts` + `.env.local`, and preserved `backend/.env` untouched.
- **Step 17 (Render Free + Neon pgvector Optimization)**: Moved `chromadb` to optional `[local]`/`[dev]` extras in `backend/pyproject.toml`, updated `Dockerfile` (`PORT=10000`, `VECTOR_BACKEND=pgvector`) for Render's 512 MB free tier, created `render.yaml`, updated `DEPLOY.md`, and initialized + verified `pgvector` and all tables on the linked Neon `production` database.
