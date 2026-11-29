from io import BytesIO

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from backend.app import app
from backend.db import engine
from backend.matching import Listing, PreferencesModel, Profile, score


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def test_migration(client):
    tables = set(inspect(engine).get_table_names())
    assert {"jobs", "resumes", "applications", "application_events", "alembic_version"} <= tables


def test_full_workflow(client):
    document = Document()
    document.add_paragraph("Worked on DICOM and C# integrations.")
    data = BytesIO()
    document.save(data)
    response = client.post("/api/resumes", files={"file": ("cv.docx", data.getvalue())})
    assert response.status_code == 200, response.text
    resume = response.json()
    assert {"DICOM", "C#"} <= set(resume["skills"])
    for kind in ("pdf", "docx"):
        assert client.get(f"/api/resumes/{resume['id']}/export/{kind}").status_code == 200
    settings = client.get("/api/settings").json()
    settings["profile"]["default_resume"] = resume["id"]
    assert client.put("/api/settings", json=settings).status_code == 200
    payload = dict(url="https://www.linkedin.com/jobs/view/100?utm_source=mail",
                   title=".NET Developer", company="Test Imaging", location="Pune",
                   arrangement="hybrid", description="Healthcare and DICOM",
                   required_skills=["C#", ".NET", "DICOM"], min_years=3, max_years=5)
    job = client.post("/api/jobs", json=payload).json()
    assert job["match"]["score"] == 90
    payload["url"] = "https://www.indeed.com/viewjob?jk=100"
    duplicate = client.post("/api/jobs", json=payload).json()
    assert duplicate["id"] == job["id"]
    assert {s["platform"] for s in duplicate["sources"]} == {"LinkedIn", "Indeed"}
    job_id = job["id"]
    assert client.patch(f"/api/jobs/{job_id}", json={"status": "SHORTLISTED"}).status_code == 200
    route = f"/api/applications/{job_id}"
    preparation = client.post(route + "/prepare").json()
    assert preparation["resume_id"] == resume["id"]
    assert preparation["applied_at"] is None
    assert "[Confirm before submitting]" in preparation["screening_answers"]
    assert client.post(route + "/prepare").json() == preparation
    assert client.post(route + "/submit").status_code == 403
    assert client.patch(route, json={"status": "APPLIED"}).status_code == 409
    assert client.patch(route, json={"status": "INTERVIEW_SCHEDULED"}).status_code == 409
    assert client.patch(route, json={"status": "APPLIED", "confirmed": True}).json()["applied_at"]
    assert client.patch(route, json={"status": "INTERVIEW_SCHEDULED"}).status_code == 200


def test_validation(client):
    assert client.post("/api/jobs", json={"url": "javascript:alert(1)"}).status_code == 422
    assert client.post("/api/jobs", json={"url": "https://example.com", "min_years": 5, "max_years": 3}).status_code == 422
    assert client.post("/api/resumes", files={"file": ("fake.pdf", b"not a PDF")}).status_code == 422
    assert client.post("/api/demo", headers={"Origin": "https://example.com"}).status_code == 403


def test_missing_data_and_skill_aliases():
    prefs = PreferencesModel()
    candidate = Profile(skills=["C#", "WinForms"])
    job = Listing(url="https://example.com")
    result = score(job, candidate, prefs)
    assert result["score"] == 0 and len(result["unknown"]) == 6
    job.required_skills = ["Windows Forms", "C++"]
    result = score(job, candidate, prefs)
    assert result["matched"] == ["Windows Forms"]
    assert result["missing"] == ["C++"]
    assert result["score"] == 18
