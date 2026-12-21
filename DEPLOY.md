# Free 24/7 Cloud Deployment Guide (Render Free + Neon Postgres)

Deploy the entire **AI-Powered Meeting Preparation Agent** (React UI + FastAPI + LangGraph + Pandas + PostgreSQL + `pgvector`) for **$0/month** with a permanent HTTPS URL and **no laptop required**.

---

## Architecture on Free Cloud
- **Database & Vectors:** **Neon** (`raspy-night-10408794`) — already linked and initialized with all application tables, LangGraph `PostgresSaver` checkpoint tables, and `pgvector` (`document_chunks`).
- **Full-Stack Web App:** **Render Free Web Service** (`https://render.com`) using [render.yaml](./render.yaml) and [Dockerfile](./Dockerfile) (`VECTOR_BACKEND=pgvector` omits `chromadb`/`onnxruntime` so memory stays well under Render's 512 MB limit).

---

## Step 1: Push Project to GitHub (2 mins)
Ensure secrets stay out of Git (`.gitignore` already excludes `.env`, `backend/.env`, `.env.local`, and `.neon`):
```powershell
cd C:\Users\GopinadhYaga\Downloads\Side_agent
git init
git add .
git commit -m "Ready for Render + Neon deployment"
```
Create a new repository on **`https://github.com/new`** (public or private), then push:
```powershell
git remote add origin https://github.com/<your-github-username>/<repo-name>.git
git branch -M main
git push -u origin main
```

---

## Step 2: Deploy on Render Free ($0, No Credit Card)
1. Sign up / log in at **`https://dashboard.render.com/`** using GitHub.
2. Click **New → Blueprint** (or **New → Web Service** → connect your GitHub repo).
3. Render automatically reads [render.yaml](./render.yaml) (`plan: free`, Docker runtime, `VECTOR_BACKEND=pgvector`, `GOOGLE_REDIRECT_URI=auto`, `FRONTEND_URL=auto`).
4. When prompted for the **5 secret environment variables**, paste:
   - `DATABASE_URL` → copy from your local `.env.local` file (your Neon connection string)
   - `GEMINI_API_KEY` → from your `backend/.env`
   - `NVIDIA_API_KEY` → from your `backend/.env`
   - `GOOGLE_CLIENT_ID` → from your `backend/.env`
   - `GOOGLE_CLIENT_SECRET` → from your `backend/.env`
5. Click **Apply / Deploy**. Once built, Render gives you a permanent HTTPS link:
   `https://<your-service>.onrender.com`

---

## Step 3: Add Render Callback URL to Google Cloud Console (1 min)
In **Google Cloud Console → Credentials → your OAuth Web Client → Authorized redirect URIs**, add:
```text
https://<your-service>.onrender.com/api/mail/gmail/callback
```
Because `GOOGLE_REDIRECT_URI=auto` and `FRONTEND_URL=auto` are set, Gmail OAuth works on both your Render URL and localhost automatically.

*(Note: Render's Free Web Service sleeps after 15 minutes of inactivity and wakes up in ~40 seconds on the first request; all emails, tables, graph edges, memory, and vectors persist permanently in Neon.)*
