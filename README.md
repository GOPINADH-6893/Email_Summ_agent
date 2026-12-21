# AI-Powered Meeting Preparation Agent

An AI-powered Meeting Preparation Agent built with **LangGraph**, **FastAPI**, **Pandas**, **PostgreSQL 18**, **ChromaDB**, and **React**. It connects to **Gmail** (with modular support for Outlook later) and also supports manual uploads (`.eml`, `.msg`, `.pdf`, `.xlsx`, `.xls`, `.pptx`, `.ppt`, `.docx`, `.csv`, `.txt`) to analyze thousands of emails and attachments and produce evidence-backed regional meeting briefs and interactive Q&A.

See [ARCHITECTURE_AND_DECISIONS.md](./ARCHITECTURE_AND_DECISIONS.md) for the full architecture diagrams and decision log.

---

## Prerequisites (Native Windows — No Docker)
1. **Python 3.12+** (`py` / Python 3.14 verified)
2. **Node.js 20+** & **npm**
3. **PostgreSQL 18** running locally + **pgAdmin**

---

## 1. Database Setup (pgAdmin)
1. Open **pgAdmin**.
2. Right-click **Databases -> Create -> Database...**
3. Name it `meeting_prep_agent` and save.

---

## 2. Backend Setup
```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
```
Edit `backend/.env` and fill in:
- `GEMINI_API_KEY`
- `DATABASE_URL` (with your PostgreSQL password)
- `GOOGLE_CLIENT_ID` & `GOOGLE_CLIENT_SECRET` (from Google Cloud Console with **Gmail API** enabled and redirect URI `http://localhost:8005/api/mail/gmail/callback`)

Start the backend:
```powershell
uvicorn app.main:app --reload --port 8005
```

---

## 3. Frontend Setup
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5175`.
