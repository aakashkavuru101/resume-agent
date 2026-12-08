import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMETERS = {"fbclid", "gclid", "ref", "source"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMETERS
    ]
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", urlencode(query), "")
    )


def job_id(url: str) -> str:
    return hashlib.sha256(canonical_url(url).encode("utf-8")).hexdigest()[:16]


def stable_hash(value: Any) -> str:
    import json

    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass
class Profile:
    name: str = ""
    target_roles: List[str] = field(default_factory=list)
    skills: List[str] = field(default_factory=list)
    resume: str = ""
    work_history: str = ""
    projects: str = ""
    interests: List[str] = field(default_factory=list)
    experience_years: Optional[float] = None
    locations: List[str] = field(default_factory=lambda: ["Tokyo", "Remote Japan"])
    languages: List[str] = field(default_factory=list)
    work_authorization: str = ""
    minimum_salary_jpy: Optional[int] = None
    conditions: str = ""
    sources: List[str] = field(default_factory=list)
    allowed_domains: List[str] = field(default_factory=list)
    provider: str = "claude"

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Profile":
        fields = cls.__dataclass_fields__
        return cls(**{key: value for key, value in data.items() if key in fields})

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def missing_questions(self) -> Dict[str, str]:
        questions = {}
        if not self.target_roles:
            questions["target_roles"] = "What roles are you targeting? (comma-separated)"
        if not self.skills:
            questions["skills"] = "What are your main skills? (comma-separated)"
        if not (self.resume.strip() or self.work_history.strip()):
            questions["resume"] = "Please provide your resume or work history."
        if not self.sources:
            questions["sources"] = "Which job-board or company career-page URLs should I search?"
        return questions


@dataclass
class Job:
    title: str
    company: str
    url: str
    source: str
    description: str
    id: str = ""

    def __post_init__(self) -> None:
        self.url = canonical_url(self.url)
        self.title = clean_text(self.title, 300) or "Untitled role"
        self.company = clean_text(self.company, 200) or urlsplit(self.url).netloc
        self.description = clean_text(self.description, 12000)
        if not self.id:
            self.id = job_id(self.url)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Job":
        return cls(**{key: data[key] for key in ("title", "company", "url", "source", "description", "id") if key in data})

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Match:
    job: Job
    fit_score: int
    tier: str
    reasons: List[str]
    gaps: List[str]
    success_probability: Optional[float] = None
    prediction_status: str = "insufficient_data"
    features: List[float] = field(default_factory=list, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        result.pop("features", None)
        return result


def clean_text(value: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", value or "").strip()
    return text[:limit]
