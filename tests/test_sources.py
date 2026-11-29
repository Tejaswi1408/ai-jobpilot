import base64
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.discovery import EmployerCareerProvider, GmailAlerts, parse_alert, request_json

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("name,count", [("linkedin", 2), ("naukri", 1), ("indeed", 1)])
def test_synthetic_alerts(name, count):
    raw = (FIXTURES / f"{name}.eml").read_bytes()
    _, rows = parse_alert(raw)
    assert len(rows) == count
    assert all(row.title and row.url.startswith("https://") and not row.company for row in rows)
    with TestClient(app) as client:
        body = {"file": (name + ".eml", raw)}
        first = client.post("/api/sources/email", files=body)
        assert first.json() == {"imported": count, "status": "processed"}
        assert client.post("/api/sources/email", files=body).json()["status"] == "duplicate"


def test_greenhouse_normalization():
    def handle(request):
        assert request.url.params["content"] == "true"
        return httpx.Response(200, json={"jobs": [{"id": 10, "title": "Developer",
            "location": {"name": "Pune"}, "absolute_url": "https://boards.greenhouse.io/test/jobs/10",
            "content": "&lt;p&gt;Build APIs&lt;/p&gt;"}]})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        jobs = EmployerCareerProvider("greenhouse", "test", "Example Co").collect(client)
    assert jobs[0].description == "Build APIs"
    assert jobs[0].external_id == "10"


def test_gmail_oauth_ingestion(monkeypatch):
    for key, val in {"LABEL_ID": "Label_1", "CLIENT_ID": "client",
                     "CLIENT_SECRET": "secret", "REFRESH_TOKEN": "refresh"}.items():
        monkeypatch.setenv("JOBPILOT_GMAIL_" + key, val)
    raw = (FIXTURES / "linkedin.eml").read_bytes()

    def handle(request):
        if request.method == "POST":
            assert request.url.host == "oauth2.googleapis.com"
            assert b"grant_type=refresh_token" in request.content
            return httpx.Response(200, json={"access_token": "access"})
        assert request.headers["Authorization"] == "Bearer access"
        if request.url.path.endswith("/messages"):
            assert request.url.params["labelIds"] == "Label_1"
            return httpx.Response(200, json={"messages": [{"id": "old"}, {"id": "new"}]})
        assert request.url.path.endswith("/new")
        assert request.url.params["format"] == "raw"
        return httpx.Response(200, json={"raw": base64.urlsafe_b64encode(raw).decode().rstrip("=")})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert list(GmailAlerts().collect(client, lambda key: key == "gmail:old")) == [("gmail:new", raw)]


def test_transient_errors_retried(monkeypatch):
    attempts = iter([503, 200])
    monkeypatch.setattr("backend.discovery.time.sleep", lambda _: None)
    with httpx.Client(transport=httpx.MockTransport(
            lambda _: httpx.Response(next(attempts), json={"found": True}))) as client:
        assert request_json(client, "GET", "https://example.com") == {"found": True}
