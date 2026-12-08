import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence

from .models import Job, Match, Profile
from .ranking import RankingError, _find_response, build_prompt, matches_from_response

PROVIDERS = {
    "byok-anthropic": {
        "environment": "ANTHROPIC_API_KEY",
        "model_environment": "RESUME_AGENT_ANTHROPIC_MODEL",
        "default_model": "claude-sonnet-4-5",
        "url": "https://api.anthropic.com/v1/messages",
    },
    "byok-openai": {
        "environment": "OPENAI_API_KEY",
        "model_environment": "RESUME_AGENT_OPENAI_MODEL",
        "default_model": "gpt-4.1-mini",
        "url": "https://api.openai.com/v1/chat/completions",
    },
}


def rank_with_api(provider: str, profile: Profile, jobs: Sequence[Job], api_key: Optional[str]) -> List[Match]:
    settings = PROVIDERS[provider]
    key = api_key or os.environ.get(settings["environment"], "")
    if not key:
        raise RankingError("BYOK requires {} in the environment or the GUI key field; the key is never saved.".format(settings["environment"]))
    model = os.environ.get(settings["model_environment"], settings["default_model"])
    matches = []
    for start in range(0, len(jobs), 8):
        chunk = list(jobs[start:start + 8])
        prompt = build_prompt(profile, chunk)
        response = _request(provider, settings["url"], key, model, prompt)
        text = _response_text(provider, response)
        parsed = _find_response(text)
        if parsed is None:
            raise RankingError(provider + " returned no valid ranking object.")
        matches.extend(matches_from_response(parsed, chunk, provider))
    return sorted(matches, key=lambda match: (-match.fit_score, match.job.title))


def _request(provider: str, url: str, key: str, model: str, prompt: str) -> Dict[str, Any]:
    if provider == "byok-anthropic":
        payload = {
            "model": model,
            "max_tokens": 4096,
            "temperature": 0,
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    else:
        payload = {
            "model": model,
            "temperature": 0,
            "max_tokens": 4096,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "You rank jobs and return only the requested JSON object."},
                {"role": "user", "content": prompt},
            ],
        }
        headers = {"Authorization": "Bearer " + key}
    headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        message = "HTTP {}".format(exc.code)
        try:
            body = json.loads(exc.read(4096).decode("utf-8"))
            if isinstance(body.get("error"), dict):
                message += ": " + str(body["error"].get("message", ""))[:300]
        except (ValueError, UnicodeError):
            pass
        raise RankingError(provider + " request failed: " + message) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RankingError(provider + " request failed: {}".format(exc)) from None


def _response_text(provider: str, response: Dict[str, Any]) -> str:
    try:
        if provider == "byok-anthropic":
            return "".join(block.get("text", "") for block in response["content"] if block.get("type") == "text")
        return response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RankingError(provider + " returned an unrecognized response shape.") from exc
