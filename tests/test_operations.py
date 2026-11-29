from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import httpx
from fastapi.testclient import TestClient

from backend.app import app, load_settings, notify
from backend.automation import reminders
from backend.discovery import EmployerCareerProvider


def test_simultaneous_imports_and_distinct_postings(monkeypatch):
    monkeypatch.setenv("JOBPILOT_DISABLE_AUTOMATION", "1")
    payload = dict(url="https://www.linkedin.com/jobs/view/543210", title="Software Engineer",
                   company="Concurrent Example", location="Pune")
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=4) as pool:
        def job_id(_):
            result = client.post("/api/jobs", json=payload)
            assert result.status_code == 200, result.text
            return result.json()["id"]

        ids = list(pool.map(job_id, range(4)))
        assert len(set(ids)) == 1
        alternate = client.post("/api/jobs", json={
            "url": "https://www.linkedin.com/comm/jobs/view/software-engineer-543210"})
        assert alternate.json()["id"] == ids[0]
        distinct = client.post("/api/jobs", json={**payload,
            "url": "https://www.linkedin.com/jobs/view/543211"})
        assert distinct.status_code == 200
        assert distinct.json()["id"] != ids[0]


def test_tailored_resume_keeps_default_and_original(monkeypatch):
    monkeypatch.setenv("JOBPILOT_DISABLE_AUTOMATION", "1")
    with TestClient(app) as client:
        content = "Work on C# and DICOM integrations."
        original = client.post("/api/resume-versions", json={
            "name": "Source resume", "content": content}).json()
        settings = client.get("/api/settings").json()
        settings["profile"]["default_resume"] = original["id"]
        assert client.put("/api/settings", json=settings).status_code == 200
        job = client.post("/api/jobs", json={
            "title": ".NET Developer", "company": "Tailoring Example",
            "required_skills": ["C#", "DICOM", "Kubernetes"], "location": "Pune",
            "url": "https://example.org/jobs/tailoring",
        }).json()
        client.post(f"/api/applications/{job['id']}/prepare")
        version = client.post(f"/api/applications/{job['id']}/tailored-resume").json()
        assert version["id"] != original["id"] and version["content"].endswith(content)
        assert "Kubernetes" not in version["content"]
        assert client.get("/api/settings").json()["profile"]["default_resume"] == original["id"]
        assert client.get(f"/api/resumes/{original['id']}").json()["content"] == content


def test_deadline_reminder_once_and_export(monkeypatch):
    monkeypatch.setenv("JOBPILOT_DISABLE_AUTOMATION", "1")
    due = (date.today() + timedelta(days=1)).isoformat()
    with TestClient(app) as client:
        job = client.post("/api/jobs", json={"title": "Deadline Example",
            "url": "https://example.org/deadline", "deadline": due}).json()
        reminders(notify, load_settings)
        reminders(notify, load_settings)
        notices = client.get("/api/notifications").json()
        assert sum(f"Deadline Example application closes on {due}" == n["message"] for n in notices) == 1
        export = client.get("/api/data/export")
        assert export.status_code == 200
        assert job["id"] in {item["id"] for item in export.json()["jobs"]}
        assert client.post("/api/data/delete", json={"confirmation": "wrong"}).status_code == 422


def test_lever_multi_page_normalization():
    posting = {
        "id": "example-id", "text": "Backend Developer",
        "hostedUrl": "https://jobs.lever.co/example/entry",
        "categories": {"location": "India"}, "workplaceType": "remote",
        "descriptionPlain": "Backend development",
    }
    starts = []
    def handle(request):
        start = int(request.url.params["skip"])
        starts.append(start)
        return httpx.Response(200, json=[posting] * 100 if start == 0 else [])
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        rows = EmployerCareerProvider("lever", "example", "Employer").collect(client)
    assert starts == [0, 100]
    assert rows[0].arrangement == "remote" and rows[0].location == "India"
