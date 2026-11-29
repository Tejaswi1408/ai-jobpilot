import asyncio
import logging
import os
import re
from time import monotonic
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from .ai import semantic_similarity
from .automation import COLLECTION, begin_write, collect, ingest, reminders
from .discovery import GmailAlerts, MAX_EMAIL, configured_feeds, posting_id
from .db import (Application, ApplicationEvent, AutomationRun, Candidate, EmailRecord, Job,
                 Match, Notification, Preferences, Resume, Session, Source)
from .matching import Listing, PreferencesModel, Profile, extract_skills, platform_for, score
from .resumes import export, extract, project_evidence

ROOT = Path(__file__).resolve().parents[1]
STATUSES = ["READY_TO_APPLY", "APPLIED", "APPLICATION_VIEWED", "SHORTLISTED_BY_EMPLOYER",
            "INTERVIEW_SCHEDULED", "OFFER_RECEIVED", "REJECTED", "WITHDRAWN", "EXPIRED"]


@asynccontextmanager
async def lifespan(_):
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(config, "head")
    stop = asyncio.Event()
    worker = None if os.getenv("JOBPILOT_DISABLE_AUTOMATION") == "1" else asyncio.create_task(scheduler(stop))
    try:
        yield
    finally:
        stop.set()
        if worker is not None:
            await worker


app = FastAPI(title="AI JobPilot", lifespan=lifespan)


@app.middleware("http")
async def local_origin(request: Request, call_next):
    port = os.getenv("JOBPILOT_PORT", "8000")
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}",
               "http://127.0.0.1:5173", "http://localhost:5173"}
    if request.url.hostname not in {"localhost", "127.0.0.1", "testserver"}:
        return JSONResponse({"detail": "Use the loopback address"}, status_code=403)
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin and origin not in origins:
        return JSONResponse({"detail": "Origin is not allowed"}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def session(request: Request):
    with Session() as db:
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            begin_write(db)
        yield db


def load_settings(db):
    candidate = db.get(Candidate, 1)
    prefs = db.get(Preferences, 1)
    return (Profile.model_validate(candidate.profile) if candidate else Profile(),
            PreferencesModel.model_validate(prefs.settings) if prefs else PreferencesModel())


def get_or_404(db, model, key):
    obj = db.get(model, key)
    if obj is None:
        raise HTTPException(404, "Record not found")
    return obj


def serialize_job(db, job):
    match = db.get(Match, job.id)
    sources = db.scalars(select(Source).where(Source.job_id == job.id)).all()
    return dict(job.listing, id=job.id, discovered=job.discovered.isoformat(),
                recommendation=job.recommendation, match=match.result if match else None,
                sources=[dict(platform=s.platform, url=s.url, provenance=s.provenance,
                              external_id=s.external_id) for s in sources])


def notify(db, key, message):
    if not db.scalar(select(Notification.id).where(Notification.key == key)):
        db.add(Notification(key=key, message=message))


def rescore(db, job, profile, prefs):
    listing = Listing.model_validate(job.listing)
    result = score(listing, profile, prefs, semantic_similarity(listing, profile, prefs.ai_provider))
    db.merge(Match(job_id=job.id, result=result))
    if job.recommendation == "DISCOVERED":
        job.recommendation = "MATCHED"
    if result["shortlist"] and prefs.notifications:
        notify(db, f"match:{job.id}", f"Match for {job.listing['title'] or 'a job'} ({result['score']}%)")
    return result


def import_job(db, listing, provenance="manual"):
    source = db.get(Source, listing.url)
    platform = platform_for(listing.url)
    external_id = listing.external_id or posting_id(listing.url)
    related = db.scalar(select(Source).where(Source.platform == platform, Source.external_id == external_id)
                        .limit(1)) if external_id and platform != "Employer / manual" else None
    fields = [listing.title, listing.company, listing.location]
    words = [" ".join(part.casefold().split()) for part in fields]
    basis = "|".join(words) if all(words) else listing.url
    identity = sha256(basis.encode()).hexdigest()
    origin = source or related
    job = db.get(Job, origin.job_id) if origin else db.scalar(select(Job).where(Job.identity == identity))
    if not origin and job is not None:
        same_platform = list(db.scalars(select(Source).where(
            Source.job_id == job.id, Source.platform == platform)))
        if same_platform:
            identity = sha256(listing.url.encode()).hexdigest()
            job = db.scalar(select(Job).where(Job.identity == identity))
    payload = listing.model_dump(mode="json")
    payload["external_id"] = external_id
    if job is None:
        job = Job(identity=identity, listing=payload)
        db.add(job)
        db.flush()
    else:
        job.listing = {key: (job.listing.get(key) if job.listing.get(key) not in (None, "", []) else val)
                       for key, val in payload.items()}
    if source is None:
        db.add(Source(url=listing.url, job_id=job.id, platform=platform,
                      external_id=external_id or None, provenance=provenance))
    elif external_id and not source.external_id:
        source.external_id = external_id
    rescore(db, job, *load_settings(db))
    return job


class Settings(BaseModel):
    profile: Profile
    preferences: PreferencesModel


@app.get("/api/settings")
def settings(db=Depends(session)):
    profile, preferences = load_settings(db)
    return Settings(profile=profile, preferences=preferences)


@app.put("/api/settings")
def save_settings(values: Settings, db=Depends(session)):
    if values.profile.default_resume is not None:
        get_or_404(db, Resume, values.profile.default_resume)
    db.merge(Candidate(id=1, profile=values.profile.model_dump()))
    db.merge(Preferences(id=1, settings=values.preferences.model_dump()))
    for job in db.scalars(select(Job)):
        rescore(db, job, values.profile, values.preferences)
    db.commit()
    return values


@app.get("/api/jobs")
def jobs(db=Depends(session)):
    return [serialize_job(db, row) for row in db.scalars(select(Job).order_by(Job.id.desc()))]


@app.post("/api/jobs")
def create_job(listing: Listing, db=Depends(session)):
    job = import_job(db, listing)
    db.commit()
    return serialize_job(db, job)


@app.post("/api/demo")
def demo(db=Depends(session)):
    entries = [
        dict(title=".NET Developer", company="Example Imaging", location="Pune, India",
             arrangement="hybrid", description="Build healthcare imaging workflows using DICOM.",
             required_skills=["C#", ".NET", "DICOM", "SQL Server"], min_years=3, max_years=5),
        dict(title="Backend Developer", company="Example Cloud", location="Remote, India",
             arrangement="remote", description="Develop and maintain Python REST APIs.",
             required_skills=["Python", "REST APIs", "Docker"], min_years=3),
        dict(title="Software Engineer", company="Example Labs", location="Pune, India",
             arrangement="hybrid", description="Build a frontend using React and TypeScript.",
             required_skills=["React", "TypeScript"], min_years=5),
    ]
    for index, values in enumerate(entries, 1):
        import_job(db, Listing(url=f"https://example.com/demo/{index}", employment_type="full-time",
                               **values), "synthetic demo")
    db.commit()
    return {"count": len(entries)}


class ListingDetails(BaseModel):
    title: str = Field(default="", max_length=200)
    company: str = Field(default="", max_length=200)
    location: str = Field(default="", max_length=200)
    arrangement: Literal["", "remote", "hybrid", "on-site"] = ""
    employment_type: str = Field(default="", max_length=60)
    description: str = Field(default="", max_length=50000)
    required_skills: list[str] = Field(default_factory=list, max_length=100)
    preferred_skills: list[str] = Field(default_factory=list, max_length=100)
    min_years: float | None = Field(default=None, ge=0, le=60)
    max_years: float | None = Field(default=None, ge=0, le=60)
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    currency: str = Field(default="", pattern="^(|[A-Z]{3})$")
    posted: date | None = None
    deadline: date | None = None


@app.put("/api/jobs/{job_id}/details")
def edit_job(job_id: int, values: ListingDetails, db=Depends(session)):
    job = get_or_404(db, Job, job_id)
    try:
        listing = Listing.model_validate({**job.listing, **values.model_dump(exclude_unset=True)})
    except ValueError as exc:
        raise HTTPException(422, "Check the listing dates and numeric ranges") from exc
    job.listing = listing.model_dump(mode="json")
    rescore(db, job, *load_settings(db))
    db.commit()
    return serialize_job(db, job)


class Recommendation(BaseModel):
    status: Literal["MATCHED", "SHORTLISTED", "HIDDEN"]


@app.patch("/api/jobs/{job_id}")
def recommend(job_id: int, values: Recommendation, db=Depends(session)):
    job = get_or_404(db, Job, job_id)
    job.recommendation = values.status
    db.commit()
    return serialize_job(db, job)


@app.get("/api/resumes")
def resumes(db=Depends(session)):
    return [dict(id=row.id, name=row.name, created=row.created.isoformat())
            for row in db.scalars(select(Resume).order_by(Resume.id.desc()))]


@app.post("/api/resumes")
def upload_resume(file: UploadFile = File(...), db=Depends(session)):
    data = file.file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "Resume exceeds 5 MB")
    name = (file.filename or "resume").replace(chr(92), "/").split("/")[-1][-255:]
    try:
        content = extract(name, data)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except Exception as error:
        raise HTTPException(422, "The resume could not be parsed") from error
    row = Resume(name=name, content=content)
    db.add(row)
    db.commit()
    return resume_detail(row.id, db)


@app.get("/api/resumes/{resume_id}")
def resume_detail(resume_id: int, db=Depends(session)):
    row = get_or_404(db, Resume, resume_id)
    years = list(dict.fromkeys(re.findall(r"\b\d{1,2}\+?\s+years?[^\n.]{0,65}", row.content, re.I)))
    return dict(id=row.id, name=row.name, content=row.content, skills=extract_skills(row.content),
                experience_mentions=years[:10], project_evidence=project_evidence(row.content))


class ResumeVersion(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=150000)


@app.post("/api/resume-versions")
def make_version(values: ResumeVersion, db=Depends(session)):
    row = Resume(**values.model_dump())
    db.add(row)
    db.commit()
    return resume_detail(row.id, db)


@app.get("/api/resumes/{resume_id}/export/{kind}")
def download_resume(resume_id: int, kind: Literal["docx", "pdf"], db=Depends(session)):
    row = get_or_404(db, Resume, resume_id)
    media = ("application/pdf" if kind == "pdf" else
             "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    return Response(export(row.content, kind), media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="resume-{row.id}.{kind}"'})


def resume_evidence(resume, keywords):
    matched = {skill.casefold() for skill in keywords}
    return [line.strip() for line in resume.content.splitlines()
            if any(skill.casefold() in matched for skill in extract_skills(line))][:12] if resume else []


def application_view(row):
    return dict(job_id=row.job_id, status=row.status, resume_id=row.resume_id, **row.details)


@app.get("/api/applications")
def applications(db=Depends(session)):
    return [application_view(row) for row in db.scalars(select(Application))]


@app.post("/api/applications/{job_id}/prepare")
def prepare(job_id: int, db=Depends(session)):
    job = get_or_404(db, Job, job_id)
    row = db.get(Application, job_id)
    if row:
        return application_view(row)
    profile, prefs = load_settings(db)
    result = score(Listing.model_validate(job.listing), profile, prefs)
    title = job.listing["title"] or "open position"
    company = job.listing["company"] or "your company"
    skills = ", ".join(result["matched"])
    summary = f"Software developer with approximately {profile.years:g} years of experience."
    if skills:
        summary += f" Relevant skills include {skills}."
    details = dict(summary=summary,
                   cover_letter=f"Dear hiring team,\n\nI am interested in the {title} role at {company}. "
                   f"{summary} I would welcome the opportunity to discuss how my background fits the role."
                   "\n\nRegards,\n" + (profile.name or "[Your name]"),
                   screening_answers=f"Years of experience: {profile.years:g}\n"
                   f"Notice period: {profile.notice_period or '[Confirm before submitting]'}\n"
                   "Current CTC: [Confirm before submitting]\n"
                   f"Expected CTC: {str(prefs.salary_expected) + ' ' + prefs.currency if prefs.salary_expected is not None else '[Confirm before submitting]'}",
                   checklist=["Review posting and requirements", "Review resume and screening answers",
                              "Submit on the original application page", "Confirm submission in JobPilot"],
                   notes="", recruiter="", channel="", applied_at=None, interview_date=None, follow_up=None)
    if result["missing"]:
        details["checklist"].insert(1, "Verify these listed requirements: " + ", ".join(result["missing"]))
    resume = db.get(Resume, profile.default_resume) if profile.default_resume else None
    details["keyword_suggestions"] = result["matched"]
    details["resume_evidence"] = resume_evidence(resume, result["matched"])
    row = Application(job_id=job_id, resume_id=profile.default_resume, details=details)
    db.add(row)
    db.flush()
    db.add(ApplicationEvent(job_id=job_id, status=row.status))
    db.commit()
    return application_view(row)


@app.post("/api/applications/{job_id}/tailored-resume")
def tailor_resume(job_id: int, db=Depends(session)):
    row = get_or_404(db, Application, job_id)
    if row.resume_id is None:
        raise HTTPException(409, "Select and save a source resume before creating a tailored version")
    original = get_or_404(db, Resume, row.resume_id)
    headline = "Professional summary"
    keywords = ", ".join(row.details.get("keyword_suggestions", []))
    intro = headline + "\n" + row.details["summary"]
    if keywords:
        intro += "\nRelevant skills: " + keywords
    if len(intro) + len(original.content) + 2 > 150000:
        raise HTTPException(422, "This resume is too long to tailor")
    version = Resume(name=("Tailored - " + original.name)[:255],
                     content=intro + "\n\n" + original.content)
    db.add(version)
    db.commit()
    return resume_detail(version.id, db)


class ApplicationUpdate(BaseModel):
    status: str | None = None
    confirmed: bool = False
    resume_id: int | None = None
    cover_letter: str | None = Field(default=None, max_length=20000)
    screening_answers: str | None = Field(default=None, max_length=20000)
    notes: str | None = Field(default=None, max_length=20000)
    recruiter: str | None = Field(default=None, max_length=300)
    channel: str | None = Field(default=None, max_length=100)
    interview_date: date | None = None
    follow_up: date | None = None


@app.patch("/api/applications/{job_id}")
def update_application(job_id: int, update: ApplicationUpdate, db=Depends(session)):
    row = get_or_404(db, Application, job_id)
    values = update.model_dump(mode="json", exclude_unset=True)
    status = values.pop("status", None)
    confirmed = values.pop("confirmed", False)
    if status is not None and status not in STATUSES:
        raise HTTPException(422, "Invalid application status")
    if status == "APPLIED" and not row.details.get("applied_at") and not confirmed:
        raise HTTPException(409, "Confirm that you submitted the application")
    if status in STATUSES[2:7] and not row.details.get("applied_at"):
        raise HTTPException(409, "Record a confirmed submission first")
    if "resume_id" in values:
        resume_id = values.pop("resume_id")
        resume = get_or_404(db, Resume, resume_id) if resume_id is not None else None
        values["resume_evidence"] = resume_evidence(resume, row.details.get("keyword_suggestions", []))
        row.resume_id = resume_id
    details = {**row.details, **values}
    if status == "APPLIED" and not details.get("applied_at"):
        details["applied_at"] = datetime.now(timezone.utc).isoformat()
        details["channel"] = details.get("channel") or "Manual"
    if status and status != row.status:
        row.status = status
        event = ApplicationEvent(job_id=job_id, status=status)
        db.add(event)
        db.flush()
        if load_settings(db)[1].notifications:
            notify(db, f"event:{event.id}", f"Application updated to {status.replace('_', ' ').lower()}")
    row.details = details
    db.commit()
    return application_view(row)


@app.post("/api/applications/{job_id}/submit")
def submit(job_id: int):
    raise HTTPException(403, "Automatic submission requires an authorized provider integration. "
                        "Open the posting to submit manually.")


@app.get("/api/notifications")
def notifications(db=Depends(session)):
    return [dict(id=row.id, message=row.message, read=row.read, created=row.created.isoformat())
            for row in db.scalars(select(Notification).order_by(Notification.id.desc()).limit(100))]


@app.patch("/api/notifications/{notification_id}")
def read_notification(notification_id: int, db=Depends(session)):
    row = get_or_404(db, Notification, notification_id)
    row.read = True
    db.commit()
    return {"read": True}


async def scheduler(stop):
    last_collection = None

    def tick():
        nonlocal last_collection
        with Session() as db:
            prefs = load_settings(db)[1]
        now = monotonic()
        if last_collection is None or now - last_collection >= prefs.interval_minutes * 60:
            last_collection = now
            collect(import_job, notify, load_settings)
        reminders(notify, load_settings)

    while not stop.is_set():
        try:
            await asyncio.to_thread(tick)
        except Exception as exc:
            logging.getLogger(__name__).error("Background task failed (%s)", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), 60)
        except TimeoutError:
            continue


@app.get("/api/sources")
def integration_status(db=Depends(session)):
    try:
        feeds = [provider.name for provider in configured_feeds()]
    except ValueError:
        feeds = ["Invalid employer feed configuration"]
    return dict(gmail=GmailAlerts().configured, feeds=feeds, auto_submit=False, runs=[
        dict(id=row.id, source=row.source, status=row.status, detail=row.detail,
             created=row.created.isoformat())
        for row in db.scalars(select(AutomationRun).order_by(AutomationRun.id.desc()).limit(30))])


@app.post("/api/sources/collect")
def collect_now():
    return collect(import_job, notify, load_settings)


@app.post("/api/sources/email")
def import_email(file: UploadFile = File(...), db=Depends(session)):
    raw = file.file.read(MAX_EMAIL + 1)
    if len(raw) > MAX_EMAIL:
        raise HTTPException(413, "Alert email exceeds 2 MB")
    try:
        result = ingest(db, raw, import_job)
    except ValueError as exc:
        raise HTTPException(422, "Invalid alert email") from exc
    db.commit()
    return result


@app.get("/api/data/export")
def export_data(db=Depends(session)):
    profile, prefs = load_settings(db)
    records = {
        "settings": {"profile": profile.model_dump(), "preferences": prefs.model_dump()},
        "jobs": jobs(db),
        "applications": applications(db),
        "application_events": [
            dict(job_id=row.job_id, status=row.status, created=row.created.isoformat())
            for row in db.scalars(select(ApplicationEvent).order_by(ApplicationEvent.id))],
        "resumes": [resume_detail(row.id, db) for row in db.scalars(select(Resume))],
        "notifications": [dict(id=row.id, message=row.message, read=row.read,
                               created=row.created.isoformat()) for row in db.scalars(select(Notification))],
        "email_ingestion": [dict(key=row.message_key, status=row.status)
                            for row in db.scalars(select(EmailRecord))],
        "sources": integration_status(db),
    }
    return JSONResponse(records, headers={
        "Content-Disposition": 'attachment; filename="jobpilot-export.json"',
        "Cache-Control": "no-store",
    })


class DeleteData(BaseModel):
    confirmation: Literal["DELETE JOBPILOT DATA"]


@app.post("/api/data/delete")
def delete_data(values: DeleteData, db=Depends(session)):
    if not COLLECTION.acquire(blocking=False):
        raise HTTPException(409, "Wait for the active collection to finish")
    try:
        for model in (ApplicationEvent, Application, Match, Source, Job, Resume, Notification,
                      EmailRecord, AutomationRun, Candidate, Preferences):
            db.execute(delete(model))
        db.commit()
    finally:
        COLLECTION.release()
    return {"deleted": True}


if (ROOT / "frontend/dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "frontend/dist", html=True), name="dashboard")
