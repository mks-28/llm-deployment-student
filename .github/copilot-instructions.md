# Copilot Instructions for llm-deployment-student

Purpose: Help AI coding agents work productively in this repo by capturing the project’s architecture, workflows, and concrete conventions.

## Big picture
- This is a small Flask service exposing three endpoints:
  - `POST /api/build`: Generate a minimal single‑file HTML app based on a brief/checks, push to a new GitHub repo, then notify an evaluator.
  - `POST /api/revise`: Same as build, intended for subsequent rounds; regenerates and re‑pushes.
  - `GET /health`: Simple health check.
- Generation uses OpenAI SDK pointed at an AIPipe-compatible endpoint (`base_url=https://aipipe.org/openai/v1`, model `gpt-4o-mini`). Output is returned as a single HTML document string.
- GitHub integration: creates a public repo per task (`task-{task_id}`), commits `index.html`, `README.md`, `LICENSE`, pushes to `main`, and attempts to enable GitHub Pages.
- Evaluation hook: posts JSON with repo details to an external `evaluation_url`, with simple retry backoff (1,2,4,8s).

Key files
- `app.py`: Entire service implementation (Flask app, OpenAI/AIPipe call, GitHub automation, evaluation notify).
- `requirements.txt`: Flask + OpenAI + requests + gunicorn + dotenv + httpx pinning.

## Runtime, config, and secrets
- Required env vars: `GITHUB_TOKEN`, `GITHUB_USERNAME`, `AIPIPE_TOKEN` (OpenAI-compatible), optional `STUDENT_SECRET` (defaults `my-secret-key`).
- Local dev loads `.env` via `python-dotenv`.
- The service refuses to start if `GITHUB_TOKEN` or `GITHUB_USERNAME` are missing (see `__main__`).

## Developer workflows
- Run local server (debug, port 8000): use Flask’s app entrypoint in `app.py`.
- Deployable via gunicorn for production: `gunicorn -w 2 -b 0.0.0.0:8000 app:app` (ensure env vars are set).
- Health check: `GET /health` -> `{ "status": "ok" }`.
- Example build request payload (JSON):
  ```json
  {
    "secret": "<STUDENT_SECRET>",
    "email": "user@example.com",
    "task": "t123",
    "round": 1,
    "nonce": "abc",
    "brief": "Create a page that ...",
    "checks": ["Contains a button", "Fetches a URL"],
    "attachments": [{"name":"data.csv","url":"https://..."}],
    "evaluation_url": "https://.../evaluate"
  }
  ```
- Typical flow when a request arrives:
  1) Verify `secret` matches `STUDENT_SECRET`.
  2) Generate HTML via `generate_app_code(brief, checks, attachments)`.
  3) Create README via `generate_readme`.
  4) Create/push GitHub repo with `create_github_repo` and return URLs.
  5) POST to `evaluation_url` with repo info (retry on failure).

## Patterns and conventions
- Generated app is a single self-contained file (`index.html`) with inline CSS and JS—no build toolchain.
- Repo naming: `task-{task_id}`; public visibility; default branch `main`.
- Git identity is set locally to `Student <student@example.com>` when committing.
- Error handling returns `{ "error": str(e) }` with HTTP 500 on uncaught exceptions; invalid secret -> 400.
- Minimal retry/backoff is implemented only for evaluation notify; other external calls are fail-fast (raise on bad status or subprocess error).

## Integration points
- AIPipe/OpenAI: `OpenAI(api_key=AIPIPE_TOKEN, base_url=...)`, chat.completions with `model="gpt-4o-mini"` and a single user message. If you change model or provider, preserve the OpenAI-compatible call shape.
- GitHub: REST API v3 to create repos; git via subprocess for init/commit/push; remote uses token in URL. Pages enablement is attempted via `POST /repos/{owner}/{repo}/pages`.
- Evaluator: external HTTP POST with `email/task/round/nonce` and repo metadata; 10s timeout per attempt.

## What to be careful about
- Secrets in logs: avoid printing tokens or remote URLs that embed the token; current code uses token in remote URL for `git push`.
- Idempotency: `create_github_repo` tolerates 422 (repo exists) but still re-inits/pushes new content to the same name in a temp dir; pushing will overwrite history on the remote main branch.
- Attachments: `generate_app_code` only passes attachment metadata into the prompt; the generated HTML must implement any fetching logic itself.
- Pages enablement is best-effort; API may require additional setup/permissions; code ignores non-200s here.

## Small, safe improvements agents can make
- Add input validation and explicit error messages for missing JSON fields.
- Replace token-in-URL with a credential helper or GITHUB_TOKEN via header using GitHub API for content writes.
- Log structured events without secrets; include task/round/commit SHA.
- Add minimal tests for `/health` and happy-path of `/api/build` with mocks for OpenAI, GitHub, and requests.

## Examples and references
- Endpoints and flow live in `app.py`.
- Dependency pins in `requirements.txt`.
- Service starts on port 8000 by default in `__main__`.
