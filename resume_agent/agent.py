import os
from typing import Any, Dict, List, Optional

from .browser import AgentFastBrowser, BrowserError
from .learning import OUTCOMES, attach_predictions
from .models import Match, stable_hash, utc_now
from .ranking import rank_jobs
from .vault import Vault, VaultError


class AgentError(Exception):
    pass


class JobAgent:
    def __init__(self, vault: Vault, password: str):
        self.vault = vault
        self.password = password

    def run(self, provider: Optional[str] = None, max_jobs: int = 12, max_depth: int = 2, api_key: Optional[str] = None) -> Dict[str, Any]:
        profile = self.vault.profile
        missing = profile.missing_questions()
        if missing:
            raise AgentError("Profile information is missing: " + " ".join(missing.values()))
        selected_provider = provider or profile.provider
        browser = AgentFastBrowser(
            profile.sources,
            profile.allowed_domains,
            session="resume-agent-{}".format(os.getpid()),
        )
        jobs, warnings = browser.scrape(
            profile.sources,
            profile.target_roles,
            max_jobs=max_jobs,
            max_depth=max_depth,
            max_pages=max(10, max_jobs * 3),
        )
        matches = rank_jobs(profile, jobs, selected_provider, api_key) if jobs else []
        latest_decisive = {}
        for row in self.vault.data.get("feedback", []):
            if row.get("outcome") in ("interview", "offer", "rejected", "not_interested"):
                latest_decisive[row.get("job_id")] = row
        learning = attach_predictions(profile, matches, list(latest_decisive.values()))
        generated_at = utc_now()
        public_matches = [match.to_dict() for match in matches]
        report = {
            "generated_at": generated_at,
            "provider": selected_provider,
            "browser": "agent-fast",
            "matches": public_matches,
            "learning": learning,
            "warnings": warnings,
        }
        report["report_id"] = stable_hash(report)[:20]
        stored_matches = []
        for match in matches:
            row = match.to_dict()
            row["features"] = match.features
            stored_matches.append(row)
        stored = dict(report)
        stored["matches"] = stored_matches
        self.vault.data["last_report"] = stored
        history = self.vault.data.setdefault("reports", [])
        if not any(row.get("report_id") == stored["report_id"] for row in history):
            history.append(stored)
        self.vault.save(self.password)
        return report

    def last_report(self) -> Dict[str, Any]:
        report = self.vault.data.get("last_report")
        if not report:
            raise AgentError("No report exists yet. Say 'Good morning' or use 'run'.")
        clean = dict(report)
        matches = []
        for row in report.get("matches", []):
            public = dict(row)
            public.pop("features", None)
            matches.append(public)
        clean["matches"] = matches
        return clean

    def feedback(self, identifier: str, outcome: str, notes: str = "") -> None:
        if outcome not in OUTCOMES:
            raise AgentError("Outcome must be one of: " + ", ".join(sorted(OUTCOMES)))
        report = self.vault.data.get("last_report") or {}
        selected = None
        for row in report.get("matches", []):
            job = row.get("job", {})
            if identifier in (row.get("id"), job.get("id")) or identifier == job.get("url"):
                selected = row
                break
        if selected is None:
            raise AgentError("That job ID is not in the last report.")
        if not selected.get("features"):
            raise AgentError("This report has no learning features; rerun it before recording feedback.")
        self.vault.data.setdefault("feedback", []).append({
            "job_id": selected["job"]["id"],
            "url": selected["job"]["url"],
            "outcome": outcome,
            "notes": notes[:1000],
            "features": selected["features"],
            "recorded_at": utc_now(),
        })
        self.vault.save(self.password)
