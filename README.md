# Resume Agent

**English** · [日本語](README.ja.md)

[![CI](https://github.com/aakashkavuru101/resume-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/aakashkavuru101/resume-agent/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Local first](https://img.shields.io/badge/Privacy-Local--first-4056D6)](#privacy-and-security)
[![BYOK optional](https://img.shields.io/badge/BYOK-Optional-7A5AF8)](#optional-byok)

A local-first graphical agent that finds and ranks jobs in Japan using your resume, work history, projects, interests, and search conditions. It supports nested career-page crawling through [`agent-fast`](https://github.com/aakashkavuru101/agent-fast), subscription-based coding CLIs, optional BYOK ranking, feedback-driven predictions, and manually triggered Excel exports.

## Highlights

- Local browser GUI; no interactive terminal questionnaire.
- PDF, DOCX, TXT, and Markdown resume upload, or a drop-in `resume/` folder.
- Nested scraping of job boards and direct employer career pages.
- Three fit tiers with reasons and missing qualifications.
- Claude Code, Codex, or OpenCode subscriptions without API keys.
- Optional Anthropic or OpenAI BYOK; keys are never persisted.
- Fully local heuristic ranking when remote inference is not wanted.
- Encrypted profile, reports, run history, and feedback.
- Local logistic-regression predictions after sufficient real outcomes.
- Cumulative Excel master updated only when you explicitly request it.
- English and Japanese documentation.

## Requirements

- Python 3.9 or newer and [`uv`](https://docs.astral.sh/uv/).
- Node.js 24 or newer and a Chromium-based browser.
- [`agent-fast`](https://github.com/aakashkavuru101/agent-fast):

```bash
npm install -g @aakashkavuru101/agent-fast
agent-fast doctor
```

For model ranking, use at least one of these:

- An authenticated Claude Code, Codex, or OpenCode CLI.
- Your own Anthropic or OpenAI API key.
- No model account: choose the built-in `heuristic` ranker.

## Install and start

```bash
git clone https://github.com/aakashkavuru101/resume-agent.git
cd resume-agent
uv sync
uv run resume-agent gui
```

The GUI opens in your browser. It listens only on `127.0.0.1` and selects a **random available port** by default. The printed session URL contains a temporary access token; keep it private and do not share it. It expires when the GUI stops.

If your browser does not open, copy the printed local session URL yourself.

## Add your resume

Use **Choose resume file** in the GUI, or place one file in the project’s `resume/` folder:

```text
resume/resume.pdf
resume/resume.docx
resume/resume.txt
resume/resume.md
```

Then select **Load from resume folder**. The extracted text is shown for review before it is saved in the encrypted vault. Uploaded documents are not copied into plaintext storage. A file you manually place in `resume/` remains your original local file.

Scanned PDFs need OCR before upload. The `resume/` directory is excluded from Git.

## Configure private job sources

Public installations start without any owner-specific job boards or employer URLs. Add your own sources using either method:

1. Reveal **Private job sources** in the GUI and enter board searches or direct company career URLs.
2. Copy the generic template and edit it locally:

```bash
cp config/sources.example.json config/private_sources.json
```

```json
{
  "sources": [
    "https://example.com/jobs",
    "https://example.org/company/careers"
  ]
}
```

`config/private_sources.json` is excluded from Git. The GUI keeps sources collapsed until you explicitly reveal them. Existing encrypted profiles remain locked until you enter their passphrase.

## Run a search

In the GUI:

1. Save your encrypted profile.
2. Select **Good morning**.
3. Review ranked jobs, complete descriptions, reasons, and gaps.
4. Record outcomes such as `applied`, `interview`, or `offer`.
5. Select **Update Excel master** only when you want to update the workbook.
6. Select **good evening** to stop the local server.

Equivalent CLI workflow:

```bash
uv run resume-agent run --provider claude --max-jobs 8
uv run resume-agent update-master
```

The default workbook is `master-jobs.xlsx` beside the local vault. Workbook files are excluded from Git and are never uploaded by this project.

## Ranking options

### Existing subscription — no API key

Choose `claude`, `codex`, or `opencode`. The agent invokes the installed CLI using its existing login and removes API-key environment variables from those subprocesses.

### Optional BYOK

Choose `byok-anthropic` or `byok-openai` in the GUI and enter the key in the password field. The key is sent directly to the selected provider for that run and is not written to the vault, reports, Excel, logs, browser storage, or Git.

Environment variables are also supported:

```bash
export ANTHROPIC_API_KEY='your-key'
uv run resume-agent run --provider byok-anthropic
```

```bash
export OPENAI_API_KEY='your-key'
uv run resume-agent run --provider byok-openai
```

Optional model overrides:

```bash
export RESUME_AGENT_ANTHROPIC_MODEL='your-model'
export RESUME_AGENT_OPENAI_MODEL='your-model'
```

BYOK uses provider billing and sends the minimized matching context to that provider. It is entirely optional.

### Local-only ranking

Choose `heuristic` to keep ranking on your computer. This avoids remote model inference but uses simpler keyword-based matching.

## Privacy and security

- Vault: AES-256-GCM with a passphrase-derived key using PBKDF2-HMAC-SHA256.
- SHA-256 integrity hashes and canonical job/report identifiers.
- Vault permissions restricted to the current user.
- GUI bound to loopback with a random port, per-session token, origin checks, and restrictive browser security headers.
- Uploaded resume contents are encrypted only after you save the profile.
- Job text is treated as untrusted content in ranking prompts.
- No job applications are submitted automatically.
- API keys are never persisted by the application.
- Excel files have owner-only filesystem permissions but are **not encrypted**. Resume and profile fields are not exported.
- Manual notes in the Excel master are preserved during later exports.
- Anti-bot challenges are reported, not bypassed.

A remote subscription or BYOK provider receives the minimized matching context required for ranking. Use `heuristic` for local-only ranking.

## Learning and predictions

The local model is an L2-regularized logistic regression trained on your outcome history. It does not produce a numerical estimate until there are at least 10 decisive outcomes, including at least two positive and two negative outcomes. Estimates describe historical patterns, not guarantees or employer decisions.

## Excel workbook

Manual export creates or updates four sheets:

- **Jobs** — latest full job details and current ranking.
- **Run History** — every job’s ranking in every stored run.
- **Runs** — provider, timestamps, model status, and warnings.
- **Feedback** — your recorded outcomes and notes.

## Development checks

```bash
uv sync --frozen
uv run python -m compileall -q resume_agent
node --check resume_agent/static/app.js
uv run resume-agent --help
uv build
```

## License

[MIT](LICENSE) © 2026 Aakash Kavuru
