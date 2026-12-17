# Contributing to Kadvora Project Manager

Thank you for your interest in improving **Kadvora Project Manager (`pm`)**!

## Local Development Setup

Prerequisites: **Python 3.14** (`uv`), **Node.js 22+**, and **Git**.

```bash
git clone git@github.com:kadvora/kadvora-project-manager.git
cd kadvora-project-manager

# Backend dependencies
uv sync

# Frontend dependencies & initial build
cd frontend && npm ci && npm run build && cd ..
```

Run the local dashboard while developing:

```bash
# Backend + compiled SPA at http://127.0.0.1:4310
uv run pm start

# Optional: Vite HMR dev server at http://127.0.0.1:5173 (proxies /api to :4310)
cd frontend && npm run dev
```

## Verification Checklist (Required Before Opening a PR)

Every pull request must pass the full automated suite cleanly:

```bash
# Backend lint & pytest suite
uv run ruff check backend tests
uv run pytest -v

# Frontend typecheck, unit tests, production build & static demo build
cd frontend
npm run typecheck
npm test
npm run build
npm run build:demo
```

## Guidelines

- **Keep secrets out of Git:** Never commit `.env`, `hub.db`, `hub.token`, API keys, or `.pm-worktrees/`.
- **Preserve backward-compatible SQLite migrations:** Any new column in `backend/src/kadvora_pm/db.py` must be added via idempotent startup migration without breaking existing `~/.local/share/kadvora-pm/hub.db` databases.
- **Respect Office 2D spatial invariants:** Any change to room coordinates, seating, or routing in `frontend/src/officeLayout.ts` must keep all assertions in `frontend/tests/officeLayout.test.ts` passing (zero overlapping nameplates, strict department boundaries).
- **Avoid destructive defaults:** Never add `window.confirm()`, force-push workflows, or automatic edits to `main`.
- **Update docs when behavior changes:** If you add CLI flags, MCP tools, or orchestration policies, update `skills/kadvora-orchestrator/SKILL.md`, `ARCHITECTURE.md`, and `README.md` accordingly.
