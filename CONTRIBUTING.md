# Contributing to Kadvora Project Manager

Thank you for your interest in improving **Kadvora Project Manager (`pm`)**!

## Choose how to contribute

Search [existing issues](https://github.com/kadvora/kadvora-project-manager/issues) first. If you find the same problem, add your reproduction steps there. Otherwise, [open an issue](https://github.com/kadvora/kadvora-project-manager/issues/new/choose) and choose a bug report, feature request or documentation correction. Use fictional examples and remove private paths, prompts and credentials.

For a suspected vulnerability, follow the [private reporting instructions](SECURITY.md#reporting-a-vulnerability). For a code change, work on a branch and describe how to verify the result in your [pull request](.github/pull_request_template.md).

## Runtime support

Use Linux or WSL2 for the full application. CI runs on Ubuntu. The backend uses POSIX file locks and Linux process information from `/proc`. Native Windows and macOS are outside the tested backend configuration.

| Tool | Development and verification |
| --- | --- |
| Python and uv | Use Python 3.14, as pinned in [`.python-version`](.python-version) and exercised in CI. [Package metadata](pyproject.toml) permits Python 3.12 and later. CI does not verify 3.12 or 3.13. |
| Node.js and npm | [`.node-version`](.node-version) pins Node.js 26 for local development. [CI](.github/workflows/ci.yml) and the [demo workflow](.github/workflows/pages.yml) use Node.js 22. Use `npm ci` with the committed lockfile. |
| Git | Worktree tasks require a repository with at least one commit. New workers start from committed files. |

## Local development setup

Run these commands in Bash. If you have already cloned the repository, start with `uv sync --frozen` at its root.

```bash
git clone https://github.com/kadvora/kadvora-project-manager.git
cd kadvora-project-manager

# Backend dependencies
uv sync --frozen

# Frontend dependencies & initial build
(cd frontend && npm ci && npm run build)
```

Start the dashboard for development. Global CLI sync and provider credentials are optional for UI work. Use [the static demo](README.md#try-the-local-demo) for testing with fictional data.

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

Maintainers can use the [release checklist](docs/RELEASING.md) to prepare the repository profile, demo and release notes.
