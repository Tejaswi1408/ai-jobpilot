import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, create_engine, event, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

load_dotenv()
database = os.getenv("DATABASE_URL", "sqlite:///data/jobpilot.db")
if database.startswith("sqlite:///") and ":memory:" not in database:
    Path(database.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(database, pool_pre_ping=True, hide_parameters=True)
if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def sqlite_options(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA secure_delete=ON")
        connection.execute("PRAGMA busy_timeout=5000")

Session = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Candidate(Base):
    __tablename__ = "candidate_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile: Mapped[dict] = mapped_column(JSON)


class Preferences(Base):
    __tablename__ = "job_search_preferences"
    id: Mapped[int] = mapped_column(primary_key=True)
    settings: Mapped[dict] = mapped_column(JSON)


class Resume(Base):
    __tablename__ = "resumes"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    created: Mapped[object] = mapped_column(DateTime, server_default=func.now())


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    identity: Mapped[str] = mapped_column(String(64), unique=True)
    listing: Mapped[dict] = mapped_column(JSON)
    recommendation: Mapped[str] = mapped_column(String(32), default="DISCOVERED")
    discovered: Mapped[object] = mapped_column(DateTime, server_default=func.now(), index=True)


class Source(Base):
    __tablename__ = "job_sources"
    url: Mapped[str] = mapped_column(String(2048), primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(80))
    provenance: Mapped[str] = mapped_column(String(200))
    external_id: Mapped[str | None] = mapped_column(String(150))


class Match(Base):
    __tablename__ = "job_matches"
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    result: Mapped[dict] = mapped_column(JSON)


class Application(Base):
    __tablename__ = "applications"
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True)
    resume_id: Mapped[int | None] = mapped_column(ForeignKey("resumes.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(40), default="READY_TO_APPLY", index=True)
    details: Mapped[dict] = mapped_column(JSON)


class ApplicationEvent(Base):
    __tablename__ = "application_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("applications.job_id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(40))
    created: Mapped[object] = mapped_column(DateTime, server_default=func.now())


class EmailRecord(Base):
    __tablename__ = "email_ingestion_records"
    message_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    status: Mapped[str] = mapped_column(String(30))


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(200), unique=True)
    message: Mapped[str] = mapped_column(Text)
    read: Mapped[bool] = mapped_column(default=False)
    created: Mapped[object] = mapped_column(DateTime, server_default=func.now())


class AutomationRun(Base):
    __tablename__ = "automation_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(24))
    detail: Mapped[str] = mapped_column(Text)
    created: Mapped[object] = mapped_column(DateTime, server_default=func.now())
