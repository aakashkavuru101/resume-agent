import base64
import hashlib
import hmac
import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any, Dict

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

from .models import Profile, stable_hash, utc_now

KDF_ITERATIONS = 600_000


class VaultError(Exception):
    pass


class Vault:
    def __init__(self, path: Path):
        self.path = path
        self.data: Dict[str, Any] = {}
        self._salt = b""

    @property
    def exists(self) -> bool:
        return self.path.exists()

    @staticmethod
    def default_path() -> Path:
        override = os.environ.get("RESUME_AGENT_HOME")
        root = Path(override).expanduser() if override else Path.home() / ".resume-agent"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        return root / "vault.json"

    def create(self, password: str, profile: Profile) -> None:
        if self.exists:
            raise VaultError("The vault already exists; use 'edit-profile' instead.")
        if len(password) < 12:
            raise VaultError("Use a passphrase of at least 12 characters.")
        self._salt = os.urandom(16)
        self.data = {
            "profile": profile.to_dict(),
            "feedback": [],
            "last_report": None,
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        self._write(password)

    def load(self, password: str) -> None:
        try:
            envelope = json.loads(self.path.read_text(encoding="utf-8"))
            self._salt = base64.b64decode(envelope["salt"], validate=True)
            nonce = base64.b64decode(envelope["nonce"], validate=True)
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
            plaintext = AESGCM(self._key(password)).decrypt(nonce, ciphertext, b"resume-agent-v1")
            payload = json.loads(plaintext.decode("utf-8"))
            if envelope.get("version") != 1 or envelope.get("kdf_iterations") != KDF_ITERATIONS:
                raise VaultError("Unsupported vault format.")
            stored_digest = payload.pop("sha256")
            if not hmac.compare_digest(stored_digest, stable_hash(payload)):
                raise VaultError("Vault integrity verification failed.")
            self.data = payload
        except (InvalidTag, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            raise VaultError("Wrong passphrase or damaged vault.") from exc
        except OSError as exc:
            raise VaultError("Cannot read the vault: {}".format(exc)) from exc

    def save(self, password: str) -> None:
        if not self.data or not self._salt:
            raise VaultError("Create or load the vault before saving it.")
        self.data["updated_at"] = utc_now()
        self._write(password)

    @property
    def profile(self) -> Profile:
        return Profile.from_dict(self.data["profile"])

    def _key(self, password: str) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=self._salt,
            iterations=KDF_ITERATIONS,
        )
        return kdf.derive(password.encode("utf-8"))

    def _write(self, password: str) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        nonce = os.urandom(12)
        payload = dict(self.data)
        payload["sha256"] = stable_hash(payload)
        plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ciphertext = AESGCM(self._key(password)).encrypt(nonce, plaintext, b"resume-agent-v1")
        envelope = {
            "version": 1,
            "kdf": "PBKDF2-HMAC-SHA256",
            "kdf_iterations": KDF_ITERATIONS,
            "cipher": "AES-256-GCM",
            "salt": base64.b64encode(self._salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        descriptor, temporary = tempfile.mkstemp(prefix=".vault-", dir=str(self.path.parent))
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(envelope, handle, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)
            os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
