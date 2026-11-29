import base64
import hashlib
import os
import re
import time
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from html import unescape
from html.parser import HTMLParser
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import ValidationError

from .matching import Listing, platform_for, safe_url

MAX_EMAIL = 2_000_000
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,80}")
POSTING_PATHS = {
    "LinkedIn": re.compile(r"^/(?:comm/)?jobs/view/(?:[^/]+-)?[0-9]+/?$"),
    "Indeed": re.compile(r"^/(?:viewjob|rc/clk|pagead/clk)/?$"),
    "Naukri": re.compile(r"^/job-listings-[^/]+/?$"),
}
IGNORE_LABEL = re.compile(r"^(?:view|apply|learn more|see|check|click|read|https?://)\b", re.I)
URL = re.compile(r'https://[^\s<>"]+')


class MessageHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.links = []
        self._link = None
        self._words = []
        self._ignore = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self._ignore += 1
        if self._ignore:
            return
        if tag == "a":
            self._link = dict(attrs).get("href")
            self._words = []
        if tag in {"br", "p", "div", "tr", "li"}:
            self.text.append("\n")

    def handle_data(self, data):
        if self._ignore:
            return
        self.text.append(data)
        if self._link:
            self._words.append(data)

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self._ignore = max(0, self._ignore - 1)
        if self._ignore:
            return
        if tag == "a" and self._link:
            self.links.append((self._link, " ".join(" ".join(self._words).split())))
            self._link = None
        if tag in {"p", "div", "tr", "li"}:
            self.text.append("\n")


def html_text(markup):
    parser = MessageHTML()
    parser.feed(unescape(markup))
    return "\n".join(line.strip() for line in "".join(parser.text).splitlines() if line.strip())


def posting_id(url):
    parsed = urlsplit(url)
    platform = platform_for(url)
    if platform == "Indeed":
        value = re.search(r"(?:^|&)jk=([A-Za-z0-9]+)(?:&|$)", parsed.query)
    elif platform == "LinkedIn" and "/jobs/view/" in parsed.path:
        value = re.search(r"(?:/|-)([0-9]+)$", parsed.path)
    elif platform == "Naukri" and parsed.path.startswith("/job-listings-"):
        value = re.search(r"-([0-9]{6,})$", parsed.path)
    else:
        value = None
    return value.group(1) if value else ""


def alert_platform(url):
    platform = platform_for(url)
    path = POSTING_PATHS.get(platform)
    parsed = urlsplit(url)
    if path and path.fullmatch(parsed.path):
        if platform == "Indeed" and not re.search(r"(?:^|&)jk=[A-Za-z0-9]+(?:&|$)", parsed.query):
            return None
        return platform
    return None


def parse_alert(raw):
    if len(raw) > MAX_EMAIL:
        raise ValueError("Alert exceeds 2 MB")
    message = BytesParser(policy=policy.default).parsebytes(raw)
    if not (message.get("Subject") or message.get("From")):
        raise ValueError("Expected an email message with a From or Subject header")
    found = {}
    for part in message.walk():
        kind = part.get_content_type()
        if kind not in {"text/html", "text/plain"} or part.get_content_disposition() == "attachment":
            continue
        content = part.get_content()
        if kind == "text/html":
            parser = MessageHTML()
            parser.feed(content)
            links = parser.links
        else:
            lines = content.splitlines()
            links = [(match.group().rstrip(".,;)"), lines[i - 1].strip() if i else "")
                     for i, line in enumerate(lines) for match in URL.finditer(line)]
        for link, label in links:
            try:
                url = safe_url(link)
                platform = alert_platform(url)
                if not platform:
                    continue
                title = label[:200] if label and not IGNORE_LABEL.search(label) else ""
                previous = found.get(url)
                if previous is None or not previous.title and title:
                    found[url] = Listing(url=url, title=title, external_id=posting_id(url))
            except (ValueError, ValidationError):
                continue
    key = str(message.get("Message-ID") or "").strip()
    return hashlib.sha256(key.encode() if key else raw).hexdigest(), list(found.values())


def request_json(client, method, url, **kwargs):
    for attempt in range(3):
        try:
            response = client.request(method, url, **kwargs)
            if response.status_code == 429:
                response.raise_for_status()
            if response.status_code < 500:
                response.raise_for_status()
                return response.json()
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500 and exc.response.status_code != 429:
                raise
            if exc.response.status_code == 429 or attempt == 2:
                raise
        except httpx.TransportError:
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)
    raise RuntimeError("Request attempts exhausted")


class JobDiscoveryProvider(Protocol):
    name: str

    def collect(self, client: httpx.Client) -> list[Listing]:
        ...


@dataclass(frozen=True)
class EmployerCareerProvider:
    vendor: str
    board: str
    company: str

    @property
    def name(self):
        return f"{self.vendor}:{self.board}"

    def collect(self, client):
        if not TOKEN.fullmatch(self.board):
            raise ValueError("Invalid employer board token")
        if self.vendor == "greenhouse":
            data = request_json(client, "GET",
                                f"https://boards-api.greenhouse.io/v1/boards/{self.board}/jobs",
                                params={"content": "true"})["jobs"]
            return [Listing(url=row["absolute_url"], title=row["title"], company=self.company,
                            location=(row.get("location") or {}).get("name", ""),
                            external_id=str(row["id"]),
                            description=html_text(row.get("content") or "")[:50000]) for row in data]
        if self.vendor not in {"lever", "lever-eu"}:
            raise ValueError("Invalid employer feed vendor")
        host = "api.eu.lever.co" if self.vendor == "lever-eu" else "api.lever.co"
        jobs = []
        for start in range(0, 1000, 100):
            data = request_json(client, "GET", f"https://{host}/v0/postings/{self.board}",
                                params={"mode": "json", "skip": start, "limit": 100})
            for row in data:
                categories = row.get("categories") or {}
                workplace = {"remote": "remote", "hybrid": "hybrid", "on-site": "on-site"}.get(
                    row.get("workplaceType"), "")
                description = "\n".join(filter(None, [row.get("descriptionPlain"),
                                                      row.get("additionalPlain")]))
                jobs.append(Listing(url=row["hostedUrl"], title=row["text"], company=self.company,
                                    location=categories.get("location") or "", external_id=row["id"],
                                    arrangement=workplace, description=description[:50000]))
            if len(data) < 100:
                break
        return jobs


def configured_feeds():
    for value in filter(None, os.getenv("JOBPILOT_EMPLOYER_FEEDS", "").split(";")):
        vendor, board, company = (part.strip() for part in value.split(":", 2))
        yield EmployerCareerProvider(vendor, board, company)


class GmailAlerts:
    name = "Gmail alerts"
    root = "https://gmail.googleapis.com/gmail/v1/users/me/messages"

    def __init__(self):
        self.label = os.getenv("JOBPILOT_GMAIL_LABEL_ID", "")
        self.credentials = {k.lower(): os.getenv(f"JOBPILOT_GMAIL_{k}", "")
                            for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")}

    @property
    def configured(self):
        return bool(self.label and all(self.credentials.values()))

    def collect(self, client, already_processed):
        payload = request_json(client, "POST", "https://oauth2.googleapis.com/token",
                               data={**self.credentials, "grant_type": "refresh_token"})
        headers = {"Authorization": "Bearer " + payload["access_token"]}
        params = {"labelIds": self.label, "maxResults": 100}
        while True:
            page = request_json(client, "GET", self.root, params=params, headers=headers)
            for item in page.get("messages", []):
                identifier = item["id"]
                if not TOKEN.fullmatch(identifier):
                    raise ValueError("Invalid Gmail message identifier")
                key = "gmail:" + identifier
                if already_processed(key):
                    continue
                message = request_json(client, "GET", f"{self.root}/{identifier}",
                                       params={"format": "raw"}, headers=headers)
                raw = message["raw"]
                if len(raw) > 4 * MAX_EMAIL // 3 + 4:
                    yield key, None
                else:
                    yield key, base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
            token = page.get("nextPageToken")
            if not token:
                return
            params["pageToken"] = token
