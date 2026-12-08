import base64
import hmac
import json
import secrets
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from .agent import AgentError, JobAgent
from .browser import BrowserError
from .documents import DocumentError, detect_languages, extract_document, folder_resume
from .excel_export import ExportError, export_master
from .learning import OUTCOMES
from .models import Profile
from .ranking import RankingError
from .vault import Vault, VaultError


class GuiState:
    def __init__(self, vault_path: Path, resume_folder: Path):
        self.vault_path = vault_path
        self.vault = Vault(vault_path)
        self.resume_folder = resume_folder
        self.password: Optional[str] = None
        self.vault_lock = threading.RLock()
        self.state_lock = threading.RLock()
        self.running = False
        self.message = "Ready"
        self.report: Optional[Dict[str, Any]] = None
        self.server: Optional[ThreadingHTTPServer] = None

    @property
    def unlocked(self) -> bool:
        return self.password is not None

    def payload(self) -> Dict[str, Any]:
        from .cli import DEFAULT_SOURCES

        with self.state_lock:
            running = self.running
            message = self.message
            report = self.report
        master_path = self.vault_path.parent / "master-jobs.xlsx"
        result = {
            "vault_exists": self.vault.exists,
            "unlocked": self.unlocked,
            "running": running,
            "message": message,
            "master_path": str(master_path) if master_path.is_file() else None,
            "master_exists": master_path.is_file(),
            "master_destination": str(master_path),
            "resume_folder": str(self.resume_folder),
            "report": report,
        }
        if not self.vault.exists:
            result["default_profile"] = Profile(sources=DEFAULT_SOURCES).to_dict()
        if self.unlocked:
            profile = self.vault.profile
            result["profile"] = profile.to_dict()
            result["resume_read"] = {"characters": len(profile.resume or profile.work_history), "languages": detect_languages(profile.resume or profile.work_history)}
            if report is None:
                try:
                    result["report"] = JobAgent(self.vault, self.password or "").last_report()
                except AgentError:
                    result["report"] = None
        return result


class HttpProblem(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _handler(state: GuiState, token: str, static: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ResumeAgent/0.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _authorized_path(self) -> bool:
            path = urlsplit(self.path).path
            expected = "/" + token
            return path == expected or path.startswith(expected + "/")

        def _headers(self, content_type: str, length: int) -> None:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

        def _bytes(self, content: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self._headers(content_type, len(content))
            self.end_headers()
            self.wfile.write(content)

        def _json(self, value: Any, status: int = 200) -> None:
            self._bytes(json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

        def _static(self, name: str, content_type: str) -> None:
            try:
                self._bytes((static / name).read_bytes(), content_type)
            except OSError:
                self._json({"error": "Interface asset unavailable"}, 404)

        def do_GET(self) -> None:
            if not hmac.compare_digest(urlsplit(self.path).path.split("/")[1], token):
                self._json({"error": "Not found"}, 404)
                return
            path = urlsplit(self.path).path
            suffix = path[len(token) + 1:]
            if suffix in ("", "/"):
                self._static("index.html", "text/html; charset=utf-8")
            elif suffix == "/app.js":
                self._static("app.js", "text/javascript; charset=utf-8")
            elif suffix == "/style.css":
                self._static("style.css", "text/css; charset=utf-8")
            elif suffix == "/api/state":
                self._json(state.payload())
            else:
                self._json({"error": "Not found"}, 404)

        def _body(self) -> Dict[str, Any]:
            if not hmac.compare_digest(self.headers.get("X-Resume-Agent-Token", ""), token):
                raise HttpProblem(403, "Invalid GUI session token.")
            host = self.headers.get("Host", "")
            if not host.startswith("127.0.0.1:") and not host.startswith("localhost:"):
                raise HttpProblem(403, "Only the local GUI is allowed.")
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + host:
                raise HttpProblem(403, "Cross-origin requests are not allowed.")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise HttpProblem(400, "Invalid request size.") from exc
            if length <= 0 or length > 15 * 1024 * 1024:
                raise HttpProblem(400, "Request is empty or too large.")
            try:
                value = json.loads(self.rfile.read(length).decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise HttpProblem(400, "Invalid JSON request.") from exc
            if not isinstance(value, dict):
                raise HttpProblem(400, "Expected a JSON object.")
            return value

        def do_POST(self) -> None:
            if not self._authorized_path():
                self._json({"error": "Not found"}, 404)
                return
            try:
                body = self._body()
                route = urlsplit(self.path).path[len(token) + 1:]
                if route == "/api/unlock":
                    with state.vault_lock:
                        state.vault.load(str(body.get("password", "")))
                        state.password = str(body.get("password", ""))
                    self._json(state.payload())
                    return
                if route == "/api/resume/extract":
                    filename = Path(str(body.get("filename", ""))).name
                    try:
                        content = base64.b64decode(body.get("data_base64", ""), validate=True)
                    except (ValueError, TypeError) as exc:
                        raise DocumentError("Invalid uploaded document data.") from exc
                    text = extract_document(filename, content)
                    self._json({"filename": filename, "text": text, "character_count": len(text), "languages": detect_languages(text)})
                    return
                if route == "/api/resume/folder":
                    filename, text, path = folder_resume(state.resume_folder)
                    self._json({"filename": filename, "text": text, "path": str(path), "character_count": len(text), "languages": detect_languages(text)})
                    return
                self._require_unlocked()
                if route == "/api/profile":
                    self._save_profile(body)
                elif route == "/api/run":
                    self._start_run(body)
                elif route == "/api/export":
                    with state.vault_lock:
                        result = export_master(state.vault.data, state.vault_path.parent / "master-jobs.xlsx")
                        state.message = "Excel master updated: {} jobs from {} runs.".format(result["jobs"], result["runs"])
                    self._json(result)
                elif route == "/api/reveal":
                    master = state.vault_path.parent / "master-jobs.xlsx"
                    if not master.is_file():
                        raise ExportError("The Excel master has not been created yet. Run a search and select Update Excel master.")
                    if sys.platform == "darwin":
                        subprocess.Popen(["open", str(master.parent)])
                    elif sys.platform == "win32":
                        subprocess.Popen(["explorer", "/select,{}".format(master)])
                    else:
                        subprocess.Popen(["xdg-open", str(master.parent)])
                    self._json({"message": "Opened the workbook location."})
                elif route == "/api/feedback":
                    with state.vault_lock:
                        JobAgent(state.vault, state.password or "").feedback(
                            str(body.get("job_id", "")), str(body.get("outcome", "")), str(body.get("notes", ""))
                        )
                    self._json({"message": "Feedback encrypted and saved."})
                elif route == "/api/stop":
                    if state.running:
                        raise HttpProblem(409, "Wait for the active run to finish before stopping.")
                    self._json({"message": "Agent stopped. You can close this tab."})
                    threading.Thread(target=state.server.shutdown, daemon=True).start()
                else:
                    self._json({"error": "Not found"}, 404)
            except HttpProblem as exc:
                self._json({"error": exc.message}, exc.status)
            except (VaultError, DocumentError, AgentError, BrowserError, RankingError, ExportError, ValueError) as exc:
                self._json({"error": str(exc)}, 400)
            except Exception:
                self._json({"error": "The GUI operation failed unexpectedly. No changes were confirmed."}, 500)

        def _require_unlocked(self) -> None:
            if not state.unlocked:
                if state.vault.exists:
                    raise HttpProblem(401, "Unlock the vault first.")
                if urlsplit(self.path).path.endswith("/api/profile"):
                    return
                raise HttpProblem(401, "Create and save your profile first.")

        def _save_profile(self, body: Dict[str, Any]) -> None:
            values = body.get("profile")
            if not isinstance(values, dict):
                raise HttpProblem(400, "Profile data is missing.")
            allowed = set(Profile.__dataclass_fields__)
            profile = Profile.from_dict({key: value for key, value in values.items() if key in allowed})
            _validate_profile(profile)
            with state.vault_lock:
                if state.vault.exists:
                    state.vault.data["profile"] = profile.to_dict()
                    state.vault.save(state.password or "")
                else:
                    password = str(body.get("password", ""))
                    if password != str(body.get("confirm_password", "")):
                        raise VaultError("Passphrases do not match.")
                    state.vault.create(password, profile)
                    state.password = password
                state.message = "Profile saved in the encrypted vault."
            self._json(state.payload())

        def _start_run(self, body: Dict[str, Any]) -> None:
            with state.state_lock:
                if state.running:
                    raise HttpProblem(409, "A job search is already running.")
                state.running = True
                state.message = "Good morning — searching and ranking jobs…"
            provider = str(body.get("provider") or state.vault.profile.provider)
            max_jobs = int(body.get("max_jobs", 8))
            max_depth = int(body.get("max_depth", 2))
            if not 1 <= max_jobs <= 50 or not 1 <= max_depth <= 4:
                with state.state_lock:
                    state.running = False
                raise HttpProblem(400, "Use 1-50 jobs and a depth of 1-4.")
            api_key = str(body.get("api_key", "")) or None
            thread = threading.Thread(target=_run_agent, args=(state, provider, max_jobs, max_depth, api_key), daemon=True)
            thread.start()
            self._json({"message": "Job search started.", "running": True}, 202)

    return Handler


def _validate_profile(profile: Profile) -> None:
    missing = profile.missing_questions()
    if missing:
        raise AgentError(" ".join(missing.values()))
    if profile.provider not in ("claude", "codex", "opencode", "heuristic", "byok-anthropic", "byok-openai"):
        raise AgentError("Choose a subscription, heuristic, or supported BYOK provider.")
    if profile.experience_years is not None and profile.experience_years < 0:
        raise AgentError("Experience years cannot be negative.")
    if profile.minimum_salary_jpy is not None and profile.minimum_salary_jpy < 0:
        raise AgentError("Minimum salary cannot be negative.")
    for source in profile.sources:
        parts = urlsplit(source)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            raise AgentError("Every source must be an HTTP(S) URL without embedded credentials.")


def _run_agent(state: GuiState, provider: str, max_jobs: int, max_depth: int, api_key: Optional[str]) -> None:
    try:
        with state.vault_lock:
            report = JobAgent(state.vault, state.password or "").run(provider, max_jobs, max_depth, api_key)
        with state.state_lock:
            state.report = report
            state.message = "Report ready. Review it below or update the Excel master."
    except Exception as exc:
        with state.state_lock:
            state.message = "Run failed: {}".format(exc)
    finally:
        with state.state_lock:
            state.running = False


def run_gui(vault_path: Path, port: int = 0, open_browser: bool = True) -> int:
    resume_folder = Path.cwd() / "resume"
    resume_folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    state = GuiState(vault_path, resume_folder)
    token = secrets.token_urlsafe(32)
    static = Path(__file__).parent / "static"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), _handler(state, token, static))
    except OSError as exc:
        raise AgentError("Cannot start the GUI on port {}: {}".format(port, exc)) from exc
    state.server = server
    url = "http://127.0.0.1:{}/{}/".format(server.server_port, token)
    print("Resume Agent GUI: " + url)
    print("The session URL protects your local vault. Keep it private; it expires when the GUI stops.")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
