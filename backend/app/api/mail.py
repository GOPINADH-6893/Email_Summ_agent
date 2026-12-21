from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.connectors.gmail_connector import GmailConnector
from app.core.config import get_settings
from app.db.models import MailAccount, SyncJob
from app.db.session import get_db

router = APIRouter(prefix="/api/mail", tags=["mail"])


def _resolve_oauth_urls(request: Request) -> tuple[str, str]:
    """Return (callback_redirect_uri, post_auth_frontend_url) respecting reverse proxies."""
    settings = get_settings()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    is_local = host.startswith("localhost") or host.startswith("127.0.0.1")

    if settings.google_redirect_uri.lower() == "auto" or ("localhost" in settings.google_redirect_uri and not is_local):
        callback_uri = f"{proto}://{host}/api/mail/gmail/callback"
    else:
        callback_uri = settings.google_redirect_uri

    if settings.frontend_url.lower() == "auto" or ("localhost" in settings.frontend_url and not is_local):
        post_auth_url = f"{proto}://{host}/documents?connected=gmail"
    else:
        post_auth_url = f"{settings.frontend_url.rstrip('/')}/documents?connected=gmail"
    return callback_uri, post_auth_url


class SyncRequest(BaseModel):
    account_id: str
    query_filter: str = ""
    max_messages: int = 500
    full_resync: bool = False


@router.get("/accounts")
def list_mail_accounts(db: Session = Depends(get_db)):
    accounts = db.query(MailAccount).order_by(MailAccount.created_at.desc()).all()
    return [
        {
            "id": a.id,
            "provider": a.provider,
            "email_address": a.email_address,
            "last_synced_at": a.last_synced_at.isoformat() if a.last_synced_at else None,
            "has_cursor": bool(a.sync_cursor),
            "created_at": a.created_at.isoformat(),
        }
        for a in accounts
    ]


@router.get("/gmail/auth-url")
def get_gmail_auth_url(request: Request):
    connector = GmailConnector()
    callback_uri, _ = _resolve_oauth_urls(request)
    try:
        url = connector.get_authorization_url(redirect_uri=callback_uri)
        return {"auth_url": url}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/gmail/callback")
def gmail_oauth_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    code: str = Query(...),
    state: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    connector = GmailConnector()
    callback_uri, post_auth_url = _resolve_oauth_urls(request)
    try:
        info = connector.handle_oauth_callback(code, state=state, redirect_uri=callback_uri)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Gmail OAuth failed: {exc}") from exc

    account = db.query(MailAccount).filter(MailAccount.email_address == info["email_address"]).first()
    is_new_or_never_synced = False
    if account:
        account.credentials_json = info["credentials_json"]
        if account.last_synced_at is None:
            account.sync_cursor = None
            is_new_or_never_synced = True
    else:
        # Leave sync_cursor=None so the initial sync performs a full messages.list backfill
        account = MailAccount(
            provider="gmail",
            email_address=info["email_address"],
            credentials_json=info["credentials_json"],
            sync_cursor=None,
        )
        db.add(account)
        is_new_or_never_synced = True
    db.commit()
    db.refresh(account)

    if is_new_or_never_synced:
        job = SyncJob(account_id=account.id, status="pending", query_filter="")
        db.add(job)
        db.commit()
        db.refresh(job)
        background_tasks.add_task(
            connector.sync_messages,
            account_id=account.id,
            job_id=job.id,
            query_filter="",
            max_messages=250,
            full_resync=True,
        )

    return RedirectResponse(url=post_auth_url)


@router.post("/sync")
def trigger_mail_sync(
    req: SyncRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    account = db.query(MailAccount).filter(MailAccount.id == req.account_id).first()
    if not account:
        raise HTTPException(status_code=404, detail="Mail account not found")
    if account.provider != "gmail":
        raise HTTPException(status_code=400, detail=f"Provider '{account.provider}' connector is not active yet.")

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)
    active_job = (
        db.query(SyncJob)
        .filter(
            SyncJob.account_id == account.id,
            SyncJob.status.in_(["pending", "running"]),
            SyncJob.started_at >= cutoff,
        )
        .order_by(SyncJob.started_at.desc())
        .first()
    )
    if active_job:
        return {
            "job_id": active_job.id,
            "status": active_job.status,
            "account_id": account.id,
        }

    job = SyncJob(
        account_id=account.id,
        status="pending",
        query_filter=req.query_filter,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    connector = GmailConnector()
    background_tasks.add_task(
        connector.sync_messages,
        account_id=account.id,
        job_id=job.id,
        query_filter=req.query_filter,
        max_messages=max(1, min(req.max_messages, 5000)),
        full_resync=req.full_resync,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "account_id": account.id,
    }


@router.get("/sync-jobs")
def list_sync_jobs(db: Session = Depends(get_db)):
    jobs = db.query(SyncJob).order_by(SyncJob.started_at.desc()).limit(20).all()
    return [
        {
            "id": j.id,
            "account_id": j.account_id,
            "status": j.status,
            "query_filter": j.query_filter,
            "total_estimated": j.total_estimated,
            "processed_count": j.processed_count,
            "new_emails_count": j.new_emails_count,
            "new_attachments_count": j.new_attachments_count,
            "error_message": j.error_message,
            "started_at": j.started_at.isoformat(),
            "completed_at": j.completed_at.isoformat() if j.completed_at else None,
        }
        for j in jobs
    ]


@router.get("/sync-jobs/{job_id}")
def get_sync_job(job_id: str, db: Session = Depends(get_db)):
    j = db.query(SyncJob).filter(SyncJob.id == job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail="Sync job not found")
    return {
        "id": j.id,
        "account_id": j.account_id,
        "status": j.status,
        "query_filter": j.query_filter,
        "total_estimated": j.total_estimated,
        "processed_count": j.processed_count,
        "new_emails_count": j.new_emails_count,
        "new_attachments_count": j.new_attachments_count,
        "error_message": j.error_message,
        "started_at": j.started_at.isoformat(),
        "completed_at": j.completed_at.isoformat() if j.completed_at else None,
    }
