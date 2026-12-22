# Kadvora Project Manager (`project-manager`)

Local-first multi-CLI and multi-API orchestrator, MCP server, and reusable web dashboard (8-room 2D Pixel Art Office including Security SOC and QA & Releases + Kanban Board + Quota-Pool Router & Double Paid-API Protection + Providers + FTS5 Lesson Memory) to coordinate tasks across Antigravity (`agy`), Codex, Claude Code, OpenCode, OpenRouter, Lutheos, OpenUncensored, and any OpenAI-compatible API without losing each tool's native capabilities.

## Stack

- **Backend & CLI (`pm`)**: Python 3.14 (`uv`), FastAPI + Uvicorn, SQLite (WAL + FTS5), Typer, MCP SDK (`stdio`), `httpx`.
- **Frontend**: React 19 + TypeScript + Vite + Tailwind CSS v4 (built into `backend/src/kadvora_pm/static/`, plus static interactive demo in `frontend/dist-demo/`).
- **Reusable global data (outside the repo)**:
  - Config/Roster: `~/.config/kadvora-pm/roster.yaml`
  - Private API keys: `~/.config/kadvora-pm/.env` (`chmod 600`)
  - Database, auth token, and logs: `~/.local/share/kadvora-pm/hub.db` / `hub.token` / `hub.log`

## Commands

- **Dashboard server control (`http://127.0.0.1:4310`)**: `pm start` | `pm stop` | `pm restart` (`--build` to rebuild frontend) | `pm server status` | `pm server logs` | `pm server daemon` (foreground entrypoint for `systemd --user`)
- **Primary CLI**: `pm roster [--json]` | `pm sync` | `pm delegate ...` | `pm resume ...` | `pm lessons search "<query>"` | `pm kanban ...` | `pm usage`
- **Backend lint & tests**: `uv run ruff check backend tests` and `uv run pytest -v` (or `.venv/bin/ruff` / `.venv/bin/pytest` offline)
- **Frontend check, tests & builds**: `cd frontend && npm run typecheck && npm test && npm run build && npm run build:demo`

## Structure & Core Invariants

- `backend/src/kadvora_pm/`: Python core (`config.py`, `db.py`, `routing.py`, `pricing.py`, `quotas.py`, `security.py`, `worktree.py`, `drivers/` incl. `openai_compat.py`, `runner.py`, `server_ctl.py`, `sync.py`, `cli.py`, `mcp_server.py`, `api.py`).
  - **Quota-pool routing & affinity (`routing.py`)**: evaluates live quota pools across all configured CLI & API providers (`0%` exhausted blocked, `<= 15%` low rebalanced), respects each provider's `default_model`, excludes `guardrails.retired_models` (default `["gpt-6.2-sol"]`), separates CLI worktree writers (`kind == "cli"`) from read-only HTTP APIs (`kind == "api"`), classifies actual model family (`gemini`, `openai`, `anthropic`, `open_weights`, `unknown`) for cross-family reviews, and exposes `affinity_policy` (same-chat first on near-ties).
  - **Double paid-API protection (`routing.py`, `runner.py`)**: `billing == "api"` providers are OFF by default (`allow_paid_api_delegation: false`) AND capped by `max_daily_paid_api_usd` (checked both at admission and before dequeuing queued runs).
  - **Strict Hub-and-Spoke (`runner.py`, `drivers/codex.py`)**: `max_depth` defaults to `1`; delegated workers (`origin == "delegated"`) are terminal nodes and cannot call `pm delegate`, `pm resume`, or spawn nested CLI subagents.
  - **FTS5 lesson memory (`db.py`)**: `lessons_fts` (`unicode61 remove_diacritics 2`) indexes project and global lessons with strict cross-project privacy scrubbing on global hits.
- `frontend/`: React + TypeScript SPA ("Kadvora Studio": animated 2D Office, Kanban/Tree Task Board, Live Spend/Quotas, Multi-API Providers, Guardrails & Double Spend Lock, Lessons, plus `demoBackend.ts` for zero-backend browser demo).
- `skills/kadvora-orchestrator/SKILL.md`: portable Director orchestration protocol synchronized via `pm sync`.
- `tests/`: `pytest` suite covering CLI/API drivers, multi-provider quota routing, spend guardrails, Hub-and-Spoke enforcement, FTS5 lesson isolation, Git worktrees/branches, API/SSE, and MCP.

## Git Branch Convention & Constraints

- Workers in `worktree` mode **never edit `main` directly**: they branch from the active branch (e.g. `feature/auth`) into sub-branches `agents/<base-branch-slug>/<role>-<id>` inside `.pm-worktrees/<run-id>`.
- **Security**: never commit `.env`, API keys, `hub.db`, `hub.token`, or private paths/IDs (public MIT repository). Do not delete worktrees or run `git push --force` without explicit confirmation.
- **Frontend validation**: run `cd frontend && npm run typecheck && npm test && npm run build && npm run build:demo` and verify visually (Playwright when available locally, or HTTP/SSE smoke tests).
