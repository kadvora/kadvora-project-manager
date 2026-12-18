# Kadvora Project Manager (`project-manager`)

Local-first multi-CLI and multi-API orchestrator, MCP server, and reusable web dashboard (8-room 2D Pixel Art Office including Security SOC and QA & Releases + Kanban Board + Live Spend/Quotas + Providers + Lessons) to delegate tasks across Antigravity (`agy`), Codex, Claude Code, OpenCode, OpenRouter, Lutheos, OpenUncensored, and any OpenAI-compatible API without losing each tool's native capabilities.

## Stack

- **Backend & CLI (`pm`)**: Python 3.14 (`uv`), FastAPI + Uvicorn, SQLite (WAL), Typer, MCP SDK (`stdio`), `httpx`.
- **Frontend**: React 19 + TypeScript + Vite + Tailwind CSS v4 (built into `backend/src/kadvora_pm/static/`).
- **Reusable global data (outside the repo)**:
  - Config/Roster: `~/.config/kadvora-pm/roster.yaml`
  - Private API keys: `~/.config/kadvora-pm/.env` (`chmod 600`)
  - Database and logs: `~/.local/share/kadvora-pm/hub.db` / `hub.log`

## Commands

- **Dashboard server control (`http://127.0.0.1:4310`)**: `pm start` | `pm stop` | `pm restart` (`--build` to rebuild frontend) | `pm server status` | `pm server logs` (or `./start.sh` in the foreground)
- **Primary CLI**: `pm roster` | `pm sync` | `pm delegate ...` | `pm resume ...` | `pm kanban ...` | `pm usage`
- **Backend tests**: `uv run pytest -v` (or `.venv/bin/pytest -v` offline)
- **Backend lint**: `uv run ruff check backend tests` (or `.venv/bin/ruff check backend tests`)
- **Frontend dev / check / build**: `cd frontend && npm run typecheck && npm run build`

## Structure

- `backend/src/kadvora_pm/`: Python core (`config.py`, `db.py`, `pricing.py`, `quotas.py`, `worktree.py`, `drivers/` incl. `openai_compat.py`, `runner.py`, `server_ctl.py`, `sync.py`, `cli.py`, `mcp_server.py`, `api.py`).
- `frontend/`: React + TypeScript SPA ("Kadvora Studio": animated 2D Office, Kanban/Tree Task Board, Live Spend/Quotas, Multi-API Providers, Lessons).
- `skills/kadvora-orchestrator/SKILL.md`: portable skill synchronized via `pm sync`.
- `tests/`: `pytest` suite covering CLI/API drivers, quotas/models, anti-loop guardrails, Git worktrees/branches, API/SSE, and MCP.

## Git Branch Convention & Constraints

- Workers in `worktree` mode **never edit `main` directly**: they branch from the active branch (e.g. `feature/auth`) into sub-branches `agents/<base-branch-slug>/<role>-<id>` inside `.pm-worktrees/<run-id>`.
- **Security**: never commit `.env`, API keys, or `hub.db`. Do not delete worktrees or run `git push --force` without explicit confirmation.
- **Frontend validation**: run `cd frontend && npm run typecheck && npm test && npm run build && npm run build:demo` and verify visually (Playwright when available locally, or HTTP/SSE smoke tests).
