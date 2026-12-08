import json
import os
from pathlib import Path
from typing import List
from urllib.parse import urlsplit


def private_sources() -> List[str]:
    configured = os.environ.get("RESUME_AGENT_SOURCES_FILE")
    candidates = [Path(configured).expanduser()] if configured else [
        Path.cwd() / "config" / "private_sources.json",
        Path.home() / ".resume-agent" / "sources.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            sources = payload.get("sources", []) if isinstance(payload, dict) else payload
            if not isinstance(sources, list):
                return []
            valid = []
            for source in sources:
                if not isinstance(source, str):
                    continue
                parts = urlsplit(source)
                if parts.scheme in ("http", "https") and parts.hostname and not parts.username:
                    valid.append(source)
            return valid
        except (OSError, json.JSONDecodeError):
            return []
    return []
