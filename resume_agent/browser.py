import json
import os
import re
import shutil
import subprocess
from html import unescape
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urljoin, urlsplit

from .models import Job, canonical_url, clean_text

JOB_PATH = re.compile(r"job|career|project|position|opening|recruit|vacanc|採用|求人|募集", re.I)
SKIP_PATH = re.compile(r"login|signin|signup|apply|application|privacy|terms|contact", re.I)


class BrowserError(Exception):
    pass


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: List[Tuple[str, str]] = []
        self._href: Optional[str] = None
        self._text: List[str] = []
        self.site_name = ""
        self.job_posting: Dict[str, Any] = {}
        self._json_ld = False
        self._json_text: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        values = dict(attrs)
        if tag == "a" and values.get("href"):
            self._href = values["href"] or ""
            self._text = []
        elif tag == "meta" and values.get("property") == "og:site_name":
            self.site_name = values.get("content") or ""
        elif tag == "div" and "RecruitmentOpenPageView" in values.get("data-react-class", ""):
            try:
                self.job_posting = _talentio_job_posting(json.loads(values.get("data-react-props", "{}"))) or self.job_posting
            except json.JSONDecodeError:
                pass
        elif tag == "script" and values.get("type") == "application/ld+json":
            self._json_ld = True
            self._json_text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)
        if self._json_ld:
            self._json_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href is not None:
            self.links.append((self._href, clean_text(" ".join(self._text), 300)))
            self._href = None
            self._text = []
        elif tag == "script" and self._json_ld:
            try:
                self.job_posting = _find_job_posting(json.loads("".join(self._json_text))) or self.job_posting
            except json.JSONDecodeError:
                pass
            self._json_ld = False
            self._json_text = []


def _find_job_posting(value: Any) -> Optional[Dict[str, Any]]:
    if isinstance(value, dict):
        kind = value.get("@type")
        if kind == "JobPosting" or isinstance(kind, list) and "JobPosting" in kind:
            return value
        for child in value.values():
            found = _find_job_posting(child)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_job_posting(child)
            if found is not None:
                return found
    return None


def _html_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return clean_text(unescape(re.sub(r"<[^>]+>", " ", value)), 50000)


def _talentio_job_posting(props: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    page = props.get("recruitmentOpenPage")
    if not isinstance(page, dict) or not page.get("name"):
        return None
    sections = []
    details = list(page.get("requisitionDetails") or []) + list(page.get("jobDescriptionDetails") or [])
    for detail in details:
        if not isinstance(detail, dict):
            continue
        value = detail.get("value", "")
        if isinstance(value, list):
            value = "\n".join(str(item) for item in value)
        sections.append(str(detail.get("name", "")) + "\n" + str(value))
    return {
        "@type": "JobPosting",
        "title": page["name"],
        "description": "\n\n".join(sections),
        "url": page.get("publishedUrl", ""),
    }


def _company_from_title(title: str) -> str:
    match = re.search(r"([぀-ヿ一-鿿A-Za-z0-9]+株式会社|株式会社[^/|｜–—-]+)", title)
    if match:
        company = match.group(1).split("の", 1)[0].strip()
        return re.sub(r"\s+(?:採用情報|求人一覧|採用|jobs?).*$", "", company, flags=re.I).strip()
    return ""


class AgentFastBrowser:
    def __init__(
        self,
        sources: Sequence[str],
        allowed_domains: Sequence[str],
        session: str,
        executable: str = "agent-fast",
        timeout: int = 90,
    ) -> None:
        if shutil.which(executable) is None:
            raise BrowserError("agent-fast is not installed or not on PATH.")
        self.session = session
        self.executable = executable
        self.timeout = timeout
        domains = set(allowed_domains)
        for source in sources:
            parts = urlsplit(source)
            if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
                raise BrowserError("Sources must be valid HTTP(S) URLs without embedded credentials.")
            domains.add(parts.hostname)
        self.domains = sorted(domain for domain in domains if domain)
        self.base = [
            executable,
            "--session",
            session,
            "--allowed-domains",
            ",".join(self.domains),
            "--max-output",
            "100000",
        ]

    def close(self) -> None:
        subprocess.run(
            [self.executable, "--session", self.session, "close"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )

    def _run(self, *arguments: str) -> Dict:
        env = os.environ.copy()
        env.pop("AGENT_FAST_API_KEY", None)
        try:
            result = subprocess.run(
                self.base + list(arguments),
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
                env=env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise BrowserError("agent-fast {} failed: {}".format(arguments[0], exc)) from exc
        try:
            response = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            message = result.stderr.strip()[-500:] or "invalid JSON response"
            raise BrowserError("agent-fast {}: {}".format(arguments[0], message)) from exc
        if result.returncode != 0 or not response.get("success"):
            error = response.get("error") or result.stderr.strip()[-500:] or "unknown error"
            raise BrowserError("agent-fast {}: {}".format(arguments[0], error))
        return response.get("data") or {}

    def read_page(self, url: str) -> Tuple[str, str, str, PageParser]:
        opened = self._run("open", url)
        html = self._run("get", "html", "body").get("html", "")
        page = self._run("read")
        parser = PageParser()
        parser.feed(html)
        final_url = page.get("finalUrl") or opened.get("url") or url
        return opened.get("title") or "", final_url, page.get("content") or "", parser

    def _domain_allowed(self, url: str) -> bool:
        host = (urlsplit(url).hostname or "").lower()
        for domain in self.domains:
            domain = domain.lower()
            if domain.startswith("*.") and (host == domain[2:] or host.endswith("." + domain[2:])):
                return True
            if host == domain:
                return True
        return False

    @staticmethod
    def _is_job_page(url: str, anchor: str, title: str, content: str, roles: Sequence[str]) -> bool:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        segments = [segment for segment in parts.path.split("/") if segment]
        if host.endswith("wantedly.com"):
            return len(segments) == 2 and segments[0] == "projects" and segments[1].isdigit()
        if host == "herp.careers":
            return len(segments) == 5 and segments[:2] == ["careers", "companies"] and segments[3] == "jobs"
        if host == "hrmos.co":
            return len(segments) == 4 and segments[0] == "pages" and segments[2] == "jobs"
        if host == "open.talentio.com":
            return len(segments) == 6 and segments[0] == "r" and segments[2] == "c" and segments[4] == "pages"
        role_terms = set(re.findall(r"[a-zA-Z0-9+#.]{3,}", " ".join(roles).lower()))
        anchor_title_terms = set(re.findall(r"[a-zA-Z0-9+#.]{3,}", (anchor + " " + title).lower()))
        role_match = bool(role_terms & anchor_title_terms) or any(
            len(role) > 2 and role.lower() in (anchor + " " + title).lower() for role in roles
        )
        if "gh_jid" in parts.query or "lever-origin" in parts.query:
            return True
        generic_title = re.search(r"求人一覧|採用情報$|jobs?\s*(?:in|openings?|$)|careers?$", title, re.I)
        job_evidence = re.search(r"仕事内容|職務内容|応募資格|求人概要|responsibilities|requirements|qualifications", content, re.I)
        if host == "jobs.lever.co" and len(segments) >= 2 and job_evidence:
            return True
        if job_evidence and JOB_PATH.search(parts.path) and len(segments) >= 2 and not generic_title:
            return True
        for index, segment in enumerate(segments):
            if JOB_PATH.fullmatch(segment):
                remainder = segments[index + 1:]
                if remainder and role_match:
                    return True
                return len(remainder) >= 2 or (len(remainder) == 1 and remainder[0].isdigit())
        return False

    @staticmethod
    def _candidate_score(url: str, anchor: str, roles: Sequence[str]) -> int:
        parts = urlsplit(url)
        haystack = (parts.path + " " + parts.query + " " + anchor).lower()
        if SKIP_PATH.search(parts.path):
            return 0
        score = 0
        if JOB_PATH.search(haystack):
            score += 3
        role_terms = set(re.findall(r"[a-zA-Z0-9+#.]{2,}", " ".join(roles).lower()))
        role_text = anchor.split("株式会社", 1)[0]
        anchor_terms = set(re.findall(r"[a-zA-Z0-9+#.]{2,}", role_text.lower()))
        overlap = role_terms & anchor_terms
        if "ai" in role_terms and re.search(r"(?<![a-z])ai", role_text.lower()):
            overlap.add("ai")
        if "engineer" in role_terms and "エンジニア" in role_text:
            overlap.add("engineer")
        if "developer" in role_terms and "開発" in role_text:
            overlap.add("developer")
        if overlap:
            score += 2 + min(len(overlap), 3)
        for role in roles:
            if len(role) > 2 and role.lower() in anchor.lower():
                score += 3
        return score

    def scrape(
        self,
        sources: Sequence[str],
        roles: Sequence[str],
        max_jobs: int = 12,
        max_depth: int = 2,
        max_pages: int = 30,
    ) -> Tuple[List[Job], List[str]]:
        jobs: Dict[str, Job] = {}
        job_counts: Dict[int, int] = {}
        warnings: List[str] = []
        visited: Set[str] = set()
        queue: List[Tuple[str, int, str, int]] = [
            (canonical_url(url), 0, "", index) for index, url in enumerate(sources)
        ]
        source_quota = max(1, (max_jobs + len(sources) - 1) // max(1, len(sources)))
        pages = 0
        try:
            while queue and len(jobs) < max_jobs and pages < max_pages:
                url, depth, anchor, origin = queue.pop(0)
                if url in visited or job_counts.get(origin, 0) >= source_quota:
                    continue
                visited.add(url)
                if not self._domain_allowed(url):
                    continue
                pages += 1
                try:
                    title, final_url, content, parser = self.read_page(url)
                except BrowserError as exc:
                    warnings.append("{}: {}".format(url, exc))
                    continue
                if title == "Just a moment..." or "performing security verification" in content.lower():
                    warnings.append("{}: anti-bot verification requires human attention; no jobs were read".format(final_url))
                    continue
                source = urlsplit(final_url).netloc
                page_title = title
                posting = parser.job_posting
                if posting:
                    title = str(posting.get("title") or title)
                    content = _html_text(posting.get("description")) or content
                is_job = bool(posting) or self._is_job_page(final_url, anchor, title, content, roles)
                if len(content.strip()) >= 40 and is_job:
                    title_parts = re.split(r"\s*[|｜–—]\s*", title)
                    organization = posting.get("hiringOrganization", {}) if posting else {}
                    company = organization.get("name", "") if isinstance(organization, dict) else ""
                    company = company or parser.site_name or _company_from_title(page_title) or _company_from_title(title)
                    job_title = title or anchor
                    at_company = re.search(r"\s+at\s+(.+?)(?:\s+in\s+Japan)?$", title, re.I)
                    if not company and at_company:
                        company = at_company.group(1)
                    if at_company:
                        job_title = title[:at_company.start()]
                    elif source == "herp.careers" and anchor and len(anchor) <= 150:
                        job_title = anchor
                    elif " - 株式会社" in title:
                        job_title = title.split(" - 株式会社", 1)[0]
                    elif title_parts and _company_from_title(title_parts[0]) and len(title_parts) > 1:
                        job_title = title_parts[1]
                    elif len(title_parts) >= 2:
                        job_title = title_parts[0]
                        company = company or title_parts[-1]
                    job = Job(
                        title=job_title,
                        company=company or source,
                        url=final_url,
                        source=source,
                        description=content,
                    )
                    jobs[job.id] = job
                    job_counts[origin] = job_counts.get(origin, 0) + 1
                if depth < max_depth:
                    candidates = []
                    for href, link_text in parser.links:
                        linked = canonical_url(urljoin(final_url, href))
                        if urlsplit(linked).scheme not in ("http", "https"):
                            continue
                        if linked in visited or not self._domain_allowed(linked):
                            continue
                        score = self._candidate_score(linked, link_text, roles)
                        if score:
                            candidates.append((score, linked, link_text))
                    candidates.sort(key=lambda item: (-item[0], item[1]))
                    for _, linked, link_text in candidates[: max_jobs * 2]:
                        queue.append((linked, depth + 1, link_text, origin))
        finally:
            self.close()
        return list(jobs.values())[:max_jobs], warnings
