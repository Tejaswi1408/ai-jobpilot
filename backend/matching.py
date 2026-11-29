import re
from datetime import date
from typing import Literal
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from pydantic import BaseModel, Field, field_validator, model_validator

SKILLS = ["C#", ".NET", "WinForms", "ASP.NET Core", "ASP.NET", "HTML", "CSS",
          "JavaScript", "jQuery", "AJAX", "REST APIs", "HTTP", "TCP/IP",
          "SQL Server", "MySQL", "Python", "DICOM", "React", "Next.js",
          "TypeScript", "Docker", "n8n"]
ROLES = [".NET Developer", "C# Developer", "ASP.NET Core Developer",
         "Full Stack Developer", "Software Engineer", "Backend Developer",
         "Web Developer", "Software Development Engineer", "AI Integration Engineer"]
WEIGHTS = dict(skills=35, experience=25, title=15, location=10, salary=10, domain=5)
ALIASES = {"dotnet": ".net", "csharp": "c#", "windows forms": "winforms",
           "rest api": "rest apis", "asp.net core mvc": "asp.net core"}


def canonical(skill):
    name = skill.strip().casefold()
    return ALIASES.get(name, name)


def contains(text, phrase):
    return bool(re.search(r"(?<![\w.+#])" + re.escape(phrase.casefold()) +
                          r"(?![\w+#]|\.[\w])", text.casefold()))


def extract_skills(text):
    return [skill for skill in SKILLS if contains(text, skill) or any(
        contains(text, alias) for alias, target in ALIASES.items() if target == canonical(skill))]


def safe_url(value):
    value = value.strip()
    if any(ord(char) < 33 or char == "\\" for char in value):
        raise ValueError("Invalid URL")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Use a public HTTPS job URL")
    if not re.fullmatch(r"(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,63}", parsed.hostname):
        raise ValueError("Use a public HTTPS job URL")
    if parsed.port not in (None, 443) or parsed.hostname.endswith((".local", ".internal")):
        raise ValueError("Use a public HTTPS job URL")
    params = [(key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
              if not key.lower().startswith("utm_") and key not in {"trk", "trackingId", "refId"}]
    return urlunsplit(("https", parsed.hostname.lower(), parsed.path.rstrip("/") or "/",
                       urlencode(sorted(params)), ""))


def platform_for(url):
    host = urlsplit(url).hostname or ""
    for domain, name in (("linkedin.com", "LinkedIn"), ("naukri.com", "Naukri"),
                         ("indeed.com", "Indeed"), ("greenhouse.io", "Greenhouse"),
                         ("lever.co", "Lever")):
        if host == domain or host.endswith("." + domain):
            return name
    return "Employer / manual"


class Listing(BaseModel):
    url: str = Field(max_length=2048)
    title: str = Field(default="", max_length=200)
    company: str = Field(default="", max_length=200)
    location: str = Field(default="", max_length=200)
    arrangement: str = Field(default="", pattern="^(|remote|hybrid|on-site)$")
    employment_type: str = Field(default="", max_length=60)
    description: str = Field(default="", max_length=50000)
    external_id: str = Field(default="", max_length=150)
    min_years: float | None = Field(default=None, ge=0, le=60)
    max_years: float | None = Field(default=None, ge=0, le=60)
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    currency: str = Field(default="", pattern="^(|[A-Z]{3})$")
    required_skills: list[str] = Field(default_factory=list, max_length=100)
    preferred_skills: list[str] = Field(default_factory=list, max_length=100)
    posted: date | None = None
    deadline: date | None = None

    _url = field_validator("url")(safe_url)

    @model_validator(mode="after")
    def ranges(self):
        for low, high in ((self.min_years, self.max_years), (self.salary_min, self.salary_max)):
            if low is not None and high is not None and low > high:
                raise ValueError("Minimum must be at most maximum")
        return self


class Profile(BaseModel):
    name: str = ""
    email: str = ""
    summary: str = ""
    years: float = Field(default=4, ge=0, le=60)
    skills: list[str] = Field(default_factory=lambda: SKILLS[:17])
    employers: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    education: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    domains: list[str] = Field(default_factory=lambda: ["healthcare", "medical imaging", "DICOM"])
    notice_period: str = ""
    default_resume: int | None = None


class PreferencesModel(BaseModel):
    roles: list[str] = Field(default_factory=lambda: list(ROLES))
    locations: list[str] = Field(default_factory=lambda: ["Pune", "India"])
    arrangements: list[str] = Field(default_factory=lambda: ["remote", "hybrid"])
    employment_types: list[str] = Field(default_factory=lambda: ["full-time"])
    min_years: float = Field(default=3, ge=0, le=60)
    max_years: float = Field(default=5, ge=0, le=60)
    salary_min: float | None = Field(default=None, ge=0)
    salary_expected: float | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", pattern="^[A-Z]{3}$")
    shortlist: int = Field(default=80, ge=0, le=100)
    interval_minutes: int = 360
    weights: dict[str, int] = Field(default_factory=lambda: dict(WEIGHTS))
    notifications: bool = True
    ai_provider: Literal["deterministic", "ollama", "openai-compatible"] = "deterministic"

    @model_validator(mode="after")
    def validate_settings(self):
        if (self.weights.keys() != WEIGHTS.keys() or min(self.weights.values()) < 0
                or sum(self.weights.values()) != 100):
            raise ValueError("Use the six matching weights totaling 100")
        if self.min_years > self.max_years or self.interval_minutes not in (30, 60, 360, 1440):
            raise ValueError("Check experience range and collection interval")
        if not set(self.arrangements) <= {"remote", "hybrid", "on-site"}:
            raise ValueError("Unknown work arrangement")
        return self


def score(job, candidate, prefs, semantic=None):
    known = {canonical(skill) for skill in candidate.skills}
    required = list(dict.fromkeys(job.required_skills))
    matched = [skill for skill in required if canonical(skill) in known]
    missing = [skill for skill in required if canonical(skill) not in known]
    experience = None if job.min_years is None and job.max_years is None else (
        (job.min_years is None or job.min_years <= candidate.years and job.min_years <= prefs.max_years)
        and (job.max_years is None or job.max_years >= candidate.years and job.max_years >= prefs.min_years))
    location = None if not job.location or not job.arrangement else (
        job.arrangement in prefs.arrangements and any(
            contains(job.location, p) and (p.casefold() != "india" or job.arrangement == "remote")
            for p in prefs.locations if p.strip()))
    salary_floor = prefs.salary_min if prefs.salary_min is not None else prefs.salary_expected
    salary = None if salary_floor is None or not job.currency or job.salary_max is None else (
        job.currency == prefs.currency and job.salary_max >= salary_floor)
    title = None if not job.title else any(contains(job.title, p) for p in prefs.roles if p.strip())
    domain = None if not job.description else any(
        contains(job.description, p) for p in candidate.domains if p.strip())
    values = dict(skills=len(matched) / len(required) if required else None,
                  experience=experience, title=title, location=location, salary=salary, domain=domain)
    if semantic is not None and domain is not None:
        values["domain"] = round(0.5 * float(domain) + 0.5 * semantic, 3)
    total = round(sum(prefs.weights[k] * (v or 0) for k, v in values.items()))
    category = ("Excellent" if total >= 90 else "Strong" if total >= 80 else
                "Moderate" if total >= 70 else "Low")
    unknown = [key for key, value in values.items() if value is None]
    employment_mismatch = bool(job.employment_type and prefs.employment_types and
                               job.employment_type.casefold() not in prefs.employment_types)
    eligible = not (experience is False or location is False or salary is False or employment_mismatch)
    explanation = f"{len(matched)} of {len(required)} listed required skills match your profile."
    if unknown:
        explanation += " Unscored criteria are " + ", ".join(unknown) + "."
    if semantic is not None:
        explanation += " The domain criterion includes semantic similarity."
    return dict(semantic_similarity=semantic, score=total, category=category, matched=matched, missing=missing, criteria=values,
                unknown=unknown, eligible=eligible, shortlist=eligible and total >= prefs.shortlist,
                explanation=explanation)
