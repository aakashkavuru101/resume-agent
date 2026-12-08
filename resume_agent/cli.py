import argparse
import getpass
import json
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from .agent import AgentError, JobAgent
from .browser import BrowserError
from .excel_export import ExportError, export_master
from .models import Profile
from .ranking import RankingError
from .sources import private_sources
from .vault import Vault, VaultError

DEFAULT_SOURCES = private_sources()


def _ask(label: str, default: str = "") -> str:
    suffix = " [{}]".format(default) if default else ""
    value = input(label + suffix + ": ").strip()
    return value or default


def _list(label: str, default: Optional[List[str]] = None) -> List[str]:
    values = _ask(label, ", ".join(default or []))
    return [item.strip() for item in values.split(",") if item.strip()]


def _multiline(label: str, default: str = "") -> str:
    print(label + " (finish with a single '.' on a new line)")
    if default:
        print("[press '.' alone to keep the existing text]")
    lines = []
    while True:
        line = input()
        if line == ".":
            break
        lines.append(line)
    return "\n".join(lines).strip() if lines else default


def _profile_wizard(existing: Optional[Profile] = None) -> Profile:
    old = existing or Profile()
    print("Your profile is encrypted locally. With claude/codex/opencode, a minimized matching context")
    print("is sent through your existing CLI login. BYOK uses your key in memory; 'heuristic' is local-only.")
    profile = Profile(
        name=_ask("Name (optional, never sent for ranking)", old.name),
        target_roles=_list("Target roles", old.target_roles),
        skills=_list("Skills", old.skills),
        experience_years=float(_ask("Years of experience", str(old.experience_years or "")) or 0),
        locations=_list("Preferred locations / remote constraints", old.locations),
        languages=_list("Languages and levels", old.languages),
        work_authorization=_ask("Work authorization / visa needs", old.work_authorization),
        conditions=_ask("Other must-have conditions", old.conditions),
        sources=_list("Job board or company career-page URLs", old.sources or DEFAULT_SOURCES),
        allowed_domains=_list("Additional domains allowed for nested job links (optional)", old.allowed_domains),
        provider=_ask("Ranker: claude, codex, opencode, heuristic, byok-anthropic, or byok-openai", old.provider),
    )
    if profile.provider not in ("claude", "codex", "opencode", "heuristic", "byok-anthropic", "byok-openai"):
        raise AgentError("Unsupported ranker.")
    profile.resume = _multiline("Resume / work history", old.resume or old.work_history)
    profile.projects = _multiline("Projects and interests (optional)", old.projects)
    profile.interests = _list("Interest keywords", old.interests)
    salary = _ask("Minimum annual salary in JPY (optional)", str(old.minimum_salary_jpy or ""))
    profile.minimum_salary_jpy = int(salary) if salary else None
    return profile


def _password(confirm: bool = False) -> str:
    password = getpass.getpass("Vault passphrase: ")
    if confirm and password != getpass.getpass("Confirm passphrase: "):
        raise VaultError("Passphrases do not match.")
    return password


def _load(path: Path) -> tuple:
    vault = Vault(path)
    if not vault.exists:
        raise VaultError("No vault exists. Run 'resume-agent setup' first.")
    password = _password()
    vault.load(password)
    return vault, password


def _fill_missing(profile: Profile) -> Profile:
    questions = profile.missing_questions()
    for field, question in questions.items():
        if field in ("target_roles", "skills", "sources"):
            setattr(profile, field, _list(question))
        else:
            setattr(profile, field, _ask(question))
    return profile


def _print_report(report: dict) -> None:
    print("\nReport {} — {} via {}".format(report["report_id"], report["generated_at"], report["provider"]))
    print("Browser: agent-fast | Jobs: {}".format(len(report["matches"])))
    for index, match in enumerate(report["matches"], 1):
        job = match["job"]
        print("\n{}. {} — {}".format(index, job["title"], job["company"]))
        print("   {} | Fit: {}/100 | ID: {}".format(match["tier"], match["fit_score"], job["id"]))
        print("   " + job["url"])
        if match.get("success_probability") is not None:
            print("   Historical success estimate: {:.1%} ({})".format(match["success_probability"], match["prediction_status"]))
        else:
            print("   Success estimate: insufficient feedback data")
        for reason in match.get("reasons", []):
            print("   + " + reason)
        for gap in match.get("gaps", []):
            print("   - " + gap)
    learning = report.get("learning", {})
    print("\nLearning: {} usable outcomes; model status: {}".format(learning.get("training_samples", 0), learning.get("status", "unknown")))
    for warning in report.get("warnings", []):
        print("Warning: " + warning, file=sys.stderr)


def _output(report: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_report(report)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="resume-agent",
        description="Private Japanese job search using agent-fast and an existing subscription CLI; no API keys.",
    )
    parser.add_argument("--vault", type=Path, default=Vault.default_path(), help="encrypted vault path")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup", help="create an encrypted profile interactively")
    commands.add_parser("edit-profile", help="decrypt and edit your profile")
    commands.add_parser("status", help="show local tool and vault availability")
    gui = commands.add_parser("gui", help="open the local graphical interface")
    gui.add_argument("--port", type=int, default=0, help="localhost port (default: random available port)")
    gui.add_argument("--no-browser", action="store_true", help="print the GUI URL without opening a browser")
    run = commands.add_parser("run", help="run one job search")
    run.add_argument("--trigger", default="Good morning", help="required start phrase")
    run.add_argument("--provider", choices=["claude", "codex", "opencode", "heuristic", "byok-anthropic", "byok-openai"])
    run.add_argument("--max-jobs", type=int, default=12)
    run.add_argument("--max-depth", type=int, default=2, help="nested link depth")
    run.add_argument("--json", action="store_true")
    listen = commands.add_parser("listen", help="start on 'Good morning', exit on 'good evening'")
    listen.add_argument("--provider", choices=["claude", "codex", "opencode", "heuristic", "byok-anthropic", "byok-openai"])
    listen.add_argument("--max-jobs", type=int, default=12)
    listen.add_argument("--max-depth", type=int, default=2)
    last = commands.add_parser("last", help="show the encrypted last report")
    last.add_argument("--json", action="store_true")
    feedback = commands.add_parser("feedback", help="record an outcome for local learning")
    feedback.add_argument("job_id", help="job ID shown in the last report")
    feedback.add_argument("outcome", choices=["applied", "interview", "offer", "rejected", "not_interested"])
    feedback.add_argument("--notes", default="")
    update = commands.add_parser(
        "update-master", aliases=["export-excel"], help="manually export all reports to the cumulative Excel master"
    )
    update.add_argument("--output", type=Path, help="workbook path (default: master-jobs.xlsx beside the vault)")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "status":
            print(json.dumps({
                "vault_exists": args.vault.exists(),
                "vault_path": str(args.vault),
                "agent_fast": shutil.which("agent-fast"),
                "claude": shutil.which("claude"),
                "codex": shutil.which("codex"),
                "opencode": shutil.which("opencode"),
                "master_workbook": str(args.vault.parent / "master-jobs.xlsx"),
                "master_exists": (args.vault.parent / "master-jobs.xlsx").exists(),
            }, indent=2))
            return 0
        if args.command == "gui":
            from .gui import run_gui
            return run_gui(args.vault, args.port, not args.no_browser)
        if args.command == "setup":
            vault = Vault(args.vault)
            profile = _profile_wizard()
            password = _password(confirm=True)
            vault.create(password, profile)
            print("Encrypted profile created at {}".format(args.vault))
            return 0
        vault, password = _load(args.vault)
        agent = JobAgent(vault, password)
        if args.command in ("update-master", "export-excel"):
            result = export_master(vault.data, args.output or args.vault.parent / "master-jobs.xlsx")
            print("Master workbook updated: {path} ({jobs} jobs, {runs} runs, {feedback_rows} feedback rows)".format(**result))
        elif args.command == "edit-profile":
            vault.data["profile"] = _profile_wizard(vault.profile).to_dict()
            vault.save(password)
            print("Encrypted profile updated.")
        elif args.command == "run":
            if " ".join(args.trigger.strip().lower().split()) != "good morning":
                raise AgentError("Start the agent with the trigger 'Good morning'.")
            profile = vault.profile
            if profile.missing_questions():
                if not sys.stdin.isatty():
                    raise AgentError("More information is needed: " + " ".join(profile.missing_questions().values()))
                vault.data["profile"] = _fill_missing(profile).to_dict()
                vault.save(password)
            if not 1 <= args.max_jobs <= 50 or not 1 <= args.max_depth <= 4:
                raise AgentError("Use 1-50 jobs and a nested depth of 1-4.")
            report = agent.run(args.provider, args.max_jobs, args.max_depth)
            _output(report, args.json)
        elif args.command == "listen":
            print("Agent ready. Say 'Good morning' to search, 'update master sheet' to export Excel, or 'good evening' to stop.")
            while True:
                message = input("> ").strip()
                trigger = " ".join(message.lower().split())
                if trigger == "good evening":
                    print("Agent stopped. Good evening.")
                    break
                if trigger in ("update master sheet", "update master", "export excel"):
                    result = export_master(vault.data, args.vault.parent / "master-jobs.xlsx")
                    print("Master workbook updated: {path} ({jobs} jobs, {runs} runs)".format(**result))
                    continue
                if trigger != "good morning":
                    print("Say 'Good morning', 'update master sheet', or 'good evening'.")
                    continue
                profile = vault.profile
                if profile.missing_questions():
                    vault.data["profile"] = _fill_missing(profile).to_dict()
                    vault.save(password)
                report = agent.run(args.provider, args.max_jobs, args.max_depth)
                _print_report(report)
                print("\nListening again. Say 'Good morning', 'update master sheet', or 'good evening'.")
        elif args.command == "last":
            _output(agent.last_report(), args.json)
        elif args.command == "feedback":
            agent.feedback(args.job_id, args.outcome, args.notes)
            print("Feedback encrypted and saved. It will affect predictions after the next run.")
        return 0
    except (VaultError, BrowserError, RankingError, AgentError, ExportError, ValueError) as exc:
        print("Error: {}".format(exc), file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
