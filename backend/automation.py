import os
from datetime import datetime, timedelta, timezone
from smtplib import SMTP, SMTP_SSL
from ssl import create_default_context
from email.message import EmailMessage
from threading import Lock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session as SessionType

from .db import Application, AutomationRun, EmailRecord, Job, Match, Notification, Session
from .discovery import GmailAlerts, configured_feeds, parse_alert

COLLECTION = Lock()


def begin_write(db):
    if db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))


def ingest(db: SessionType, raw: bytes | None, import_job, key: str | None = None):
    if raw is None:
        db.merge(EmailRecord(message_key=key, status="oversize"))
        return dict(imported=0, status="oversize")
    try:
        digest, listings = parse_alert(raw)
    except ValueError:
        if key is None:
            raise
        db.merge(EmailRecord(message_key=key, status="invalid"))
        return dict(imported=0, status="invalid")
    message_key = "eml:" + digest
    if db.get(EmailRecord, message_key):
        if key:
            db.merge(EmailRecord(message_key=key, status="duplicate"))
        return dict(imported=0, status="duplicate")
    status = "processed" if listings else "no direct links"
    for job in listings:
        import_job(db, job, "Gmail alert" if key else "Imported alert email")
    db.add(EmailRecord(message_key=message_key, status=status))
    if key:
        db.merge(EmailRecord(message_key=key, status=status))
    return dict(imported=len(listings), status=status)


def collect(import_job, notify, load_settings):
    if not COLLECTION.acquire(blocking=False):
        return {"running": True, "sources": []}
    runs = []

    def execute(name, operation):
        try:
            total = operation()
            status, detail = "completed", f"{total} listings processed"
        except httpx.HTTPStatusError as exc:
            status, detail = "failed", f"Provider returned HTTP {exc.response.status_code}"
        except Exception as exc:
            status, detail = "failed", f"Provider error ({type(exc).__name__})"
        with Session.begin() as db:
            begin_write(db)
            run = AutomationRun(source=name, status=status, detail=detail)
            db.add(run)
            db.flush()
            if status == "failed" and load_settings(db)[1].notifications:
                notify(db, f"automation:{run.id}", f"{name}: {detail}")
        runs.append(dict(source=name, status=status, detail=detail))

    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            try:
                providers = list(configured_feeds())
            except ValueError:
                def invalid():
                    raise ValueError("Invalid feed configuration")
                execute("Employer feeds", invalid)
                providers = []
            for provider in providers:
                def run_provider():
                    rows = provider.collect(client)
                    for row in rows:
                        with Session.begin() as db:
                            begin_write(db)
                            import_job(db, row, provider.name)
                    return len(rows)
                execute(provider.name, run_provider)
            gmail = GmailAlerts()
            if gmail.configured:
                def run_gmail():
                    def processed(key):
                        with Session() as db:
                            return db.get(EmailRecord, key) is not None
                    total = 0
                    for key, raw in gmail.collect(client, processed):
                        with Session.begin() as db:
                            begin_write(db)
                            total += ingest(db, raw, import_job, key)["imported"]
                    return total
                execute(gmail.name, run_gmail)
        return {"running": False, "sources": runs}
    finally:
        COLLECTION.release()


def send_summary(content):
    host = os.getenv("JOBPILOT_SMTP_HOST", "")
    recipient = os.getenv("JOBPILOT_SMTP_TO", "")
    sender = os.getenv("JOBPILOT_SMTP_FROM", "")
    if not all((host, recipient, sender)):
        return
    username = os.getenv("JOBPILOT_SMTP_USER", "")
    password = os.getenv("JOBPILOT_SMTP_PASSWORD", "")
    tls = os.getenv("JOBPILOT_SMTP_TLS", "starttls")
    message = EmailMessage()
    message["From"], message["To"] = sender, recipient
    message["Subject"] = "AI JobPilot daily summary"
    message.set_content(content)
    port = int(os.getenv("JOBPILOT_SMTP_PORT", "465" if tls == "ssl" else "587"))
    context = create_default_context()
    if tls not in {"ssl", "starttls"}:
        raise ValueError("SMTP requires TLS")
    connection = (SMTP_SSL(host, port, context=context, timeout=10) if tls == "ssl" else
                  SMTP(host, port, timeout=10))
    with connection as smtp:
        if tls == "starttls":
            smtp.starttls(context=context)
        if username:
            smtp.login(username, password)
        smtp.send_message(message)


def reminders(notify, load_settings):
    try:
        zone = ZoneInfo(os.getenv("JOBPILOT_TIMEZONE", "Asia/Kolkata"))
    except ZoneInfoNotFoundError:
        zone = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(zone)
    today = now.date().isoformat()
    soon = (now.date() + timedelta(days=2)).isoformat()
    summary = None
    with Session.begin() as db:
        begin_write(db)
        if not load_settings(db)[1].notifications:
            return
        jobs = list(db.scalars(select(Job).where(Job.recommendation != "HIDDEN")))
        apps = {row.job_id: row for row in db.scalars(select(Application))}
        recent = []
        for job in jobs:
            title = job.listing["title"] or "Untitled listing"
            deadline = job.listing.get("deadline")
            application = apps.get(job.id)
            if deadline and today <= deadline <= soon and not (
                    application and (application.details.get("applied_at") or
                                     application.status in {"REJECTED", "WITHDRAWN", "EXPIRED"})):
                notify(db, f"deadline:{job.id}:{deadline}", f"{title} application closes on {deadline}")
            if application and application.status not in {"REJECTED", "WITHDRAWN", "EXPIRED", "OFFER_RECEIVED"}:
                for key, label in (("interview_date", "Interview"), ("follow_up", "Follow-up")):
                    event = application.details.get(key)
                    if event and today <= event <= soon:
                        notify(db, f"{key}:{job.id}:{event}", f"{label} for {title} on {event}")
            match = db.get(Match, job.id)
            since = now.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
            if job.discovered >= since and match and match.result["shortlist"]:
                recent.append((match.result["score"], title))
        key = f"daily:{today}"
        if now.hour >= 8 and not db.scalar(select(Notification.id).where(Notification.key == key)):
            entries = [f"{title} ({value}%)" for value, title in sorted(recent, reverse=True)[:8]]
            summary = "Top new matches: " + ", ".join(entries) if entries else "No new matches above your threshold."
            notify(db, key, summary)
    if summary:
        try:
            send_summary(summary)
        except Exception as exc:
            with Session.begin() as db:
                begin_write(db)
                notify(db, f"smtp:{today}", f"Daily summary email failed ({type(exc).__name__})")
