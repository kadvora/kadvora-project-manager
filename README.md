<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/kadvora-mark-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/kadvora-mark-light.svg" />
  <img src="docs/assets/kadvora-mark-light.svg" alt="Kadvora" width="72" height="72" />
</picture>

# Kadvora Project Manager (`pm`)

**Orchestrate all your AI coding CLIs and APIs from one living 2D studio.**

Local-first multi-CLI & multi-API orchestrator, **MCP server**, and visual **2D Pixel Art Office + Kanban dashboard** for **Antigravity (`agy`)**, **Codex**, **Claude Code**, **OpenCode**, **OpenRouter**, **Lutheos**, **OpenUncensored**, and any OpenAI-compatible API — without losing each tool's native power.

[![Live Interactive Demo](https://img.shields.io/badge/Live%20Demo-Interactive%20Sandbox-D97706?logo=githubpages&logoColor=white)](https://kadvora.github.io/kadvora-project-manager/)
[![CI](https://github.com/kadvora/kadvora-project-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/kadvora/kadvora-project-manager/actions/workflows/ci.yml)
[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![React 19](https://img.shields.io/badge/React-19%20%2B%20TypeScript-0284C7?logo=react&logoColor=white)](frontend/package.json)
[![MCP Ready](https://img.shields.io/badge/MCP-stdio%20Server-0F766E)](backend/src/kadvora_pm/mcp_server.py)
[![License: MIT](https://img.shields.io/badge/License-MIT-1E293B)](LICENSE)

[**Launch Live Interactive Demo →**](https://kadvora.github.io/kadvora-project-manager/)

</div>

![Kadvora Project Manager — 2D Pixel Art Office (Day Mode)](docs/assets/office-day.png)

---

## Why Kadvora Project Manager?

Running parallel AI agents across subscriptions and pay-as-you-go APIs quickly turns into scattered terminals, conflicting edits on `main`, forgotten failed runs, and blind token spend. **Kadvora Project Manager** gives your Director CLI a single command & MCP hub to dispatch specialists into isolated Git worktrees, watch them work live inside an 8-room 2D office, track quotas and cache savings, and review diffs before anything merges.

## What You Get

| Area | What it does |
| --- | --- |
| **Living 2D Pixel Art Office** | 8 dedicated departments (*Director, Meetings, Security SOC, Accounting, Development, QA & Releases, HR, Café*) with diverse 16-bit role-based characters, real-time wall clock, adaptive dawn/day/dusk/night lighting, and an interactive office cat (*Mishi*). |
| **Multi-CLI + Multi-API Hub** | Coordinates local CLI subscriptions (`agy`, `codex`, `claude`, `opencode`) alongside isolated OpenAI-compatible APIs (**OpenRouter**, **Lutheos**, **OpenUncensored**, or custom endpoints) with separate keys and live model discovery. |
| **Parallel Dispatch & Diff Gate** | Launch concurrent workers from the **Parallel Quick Dispatch** bar into isolated `.pm-worktrees/` (`agents/<branch>/<role>-<id>`) — never editing `main` directly. Track **Pending Merges**, inspect diffs & sensitive-file warnings, and squash-merge or discard with automatic backup refs. |
| **Failure Lifecycle & Anti-Double-Work** | Automatic root-cause triage, Director inbox alerts, `--supersedes` lineage auto-resolution, stall inactivity watchdogs, and hard locks preventing duplicate active tasks or stale runs overwriting completed work. |
| **Live Quotas, Costs & Cache Tracking** | Separates real API spend from subscription-equivalent value, monitors rolling subscription quotas, and computes normalized cache-hit savings across providers. |
| **Project Settings, MCP & Lessons** | Customize per-project icons/colors, autonomy profiles, concurrency guardrails, and live **EN / ES** UI language in Settings; coordinate via `pm mcp` and convert post-mortems into reusable project or global rules in 1 click. |

## Security & Isolation Guarantees

- **Localhost-Only & Token Protected:** Dashboard and API bind strictly to `127.0.0.1:4310` with per-user `X-Kadvora-Token` authentication and ephemeral SSE stream tickets.
- **Zero Secrets in Git:** API keys live outside your repos in `~/.config/kadvora-pm/.env` (`chmod 600`); SQLite state and logs stay in `~/.local/share/kadvora-pm/`.
- **Strict Read-Only Audits:** `--isolation readonly` automatically enforces read-only CLI flags and injects a headless no-shell guardrail to prevent accidental commands.
- **Atomic Concurrency Guardrails:** Depth limits, per-tree run caps, exclusive merge locks, and automatic termination of superseded stuck workers prevent runaway loops or conflicting merges.

---

## Screenshots & Guides

<details>
<summary><strong>Preview More Screens</strong> — Night Mode, Kanban & Quick Dispatch, Diff Gate, Quotas & Settings</summary>
<br />

**2D Office — Night Mode (starry windows & warm radial lamp lighting)**
![Kadvora Project Manager — 2D Office Night Mode](docs/assets/office-night.png)

**Kanban Mission Control — Parallel quick dispatch, 1-click failure triage & resolved history**
![Kadvora Project Manager — Kanban Mission Control](docs/assets/kanban-board.png)

**Safe Review & Merge Gate — Unified diff, sensitive-file check & backup-protected merge**
![Kadvora Project Manager — Safe Review and Merge Gate](docs/assets/diff-gate.png)

**Quotas, API Spend & Cache Savings — Live provider gauges and per-prompt breakdown**
![Kadvora Project Manager — Costs and Quotas](docs/assets/costs-quotas.png)

**Settings — Per-project icons & colors, autonomy policies, concurrency guardrails & EN/ES UI**
![Kadvora Project Manager — Settings Modal](docs/assets/settings-modal.png)

</details>

<details>
<summary><strong>Quick Start</strong> — Install & launch in 60 seconds</summary>
<br />

Prerequisites: **Python 3.14** (`uv`), **Node.js 22+**, and **Git**.

```bash
# 1. Clone and install backend + frontend
git clone git@github.com:kadvora/kadvora-project-manager.git
cd kadvora-project-manager
uv sync
cd frontend && npm ci && npm run build && cd ..

# 2. Expose the global `pm` command (if ~/.local/bin is in PATH)
ln -sf "$(pwd)/.venv/bin/pm" ~/.local/bin/pm

# 3. Sync global instructions, `kadvora-orchestrator` skill & MCP server across your CLIs
pm sync

# 4. Inspect detected CLIs/APIs and start the local dashboard (http://127.0.0.1:4310)
pm roster
pm start
```

</details>

<details>
<summary><strong>Multi-API Key Setup</strong> — Isolated <code>.env</code> & custom OpenAI-compatible endpoints</summary>
<br />

Each API provider uses its own environment variable, base URL, and model catalog so models from the same family never collide. Create `~/.config/kadvora-pm/.env` (template in [`.env.example`](.env.example)):

```bash
mkdir -p ~/.config/kadvora-pm
cat << 'EOF' > ~/.config/kadvora-pm/.env
OPENROUTER_API_KEY=sk-or-...
# Optional: if your standard OpenRouter key cannot read /api/v1/credits
# OPENROUTER_MANAGEMENT_KEY=sk-or-mgmt-...

LUTHEOS_API_KEY=lrsk-...
OPENUNCENSORED_API_KEY=...
EOF
chmod 600 ~/.config/kadvora-pm/.env
pm restart
```

| Provider ID (`--provider`) | Endpoint | Environment Variable | Default Model |
| :--- | :--- | :--- | :--- |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `deepseek/deepseek-v4.1-flash-1214` |
| `lutheos` | `https://lutheos.com/v1` | `LUTHEOS_API_KEY` | `deepseek-v4.1-flash-abliterated` |
| `openuncensored` | `https://api.openuncensored.com/v1` | `OPENUNCENSORED_API_KEY` | `deepseek-v4.1-flash-1214-uncensored` |

From the web UI (**Providers → Discover Models** / **+ Add API**) you can refresh live catalogs or register any custom OpenAI-compatible provider in one click.

</details>

<details>
<summary><strong>CLI & Orchestration Reference</strong> — Server control, delegation, worktrees & Kanban</summary>
<br />

```bash
# Local dashboard server (http://127.0.0.1:4310)
pm start                     # Start in background (or cleanly restart)
pm server status             # Show PID, health, URL & log path
pm server logs               # Tail recent hub logs
pm restart [--build]         # Reload config/.env (and rebuild SPA with --build)
pm stop                      # Stop cleanly

# Discovery & global sync
pm roster [--json]
pm sync

# Delegate tasks, retry cleanly & resume sessions with full context/cache
pm delegate "<prompt>" --provider agy --role backend --isolation worktree
pm delegate "<prompt>" --provider lutheos --role reviewer --isolation readonly
pm delegate "<prompt>" --supersedes <failed_run_id> --timeout 360
pm resume <run_id> "<follow-up instruction>"

# Inspection, recovery, worktrees & post-mortems
pm status [run_id]
pm kill <run_id> --reason "Superseded by updated approach"
pm resolve <failed_run_id> --resolution dismissed --note "Covered in main"
pm postmortem <run_id> --save-lesson
pm merge <run_id> [--squash]
pm discard <run_id>

# Shared technical agreements, messaging & dynamic Kanban
pm board set api_contract "POST /v2/webhooks requires HMAC signature"
pm board get
pm msg send "Contract ready on board" --to all
pm msg inbox
pm kanban list
pm kanban add "QA Gate" --subtitle "Cross-review" --color cyan
pm kanban move <run_id> qa_gate

# Usage analytics & MCP stdio server
pm usage --days 30
pm mcp
```

</details>

<details>
<summary><strong>Development, Tests & Local Demo Build</strong></summary>
<br />

```bash
# Backend lint & test suite
uv run ruff check backend tests
uv run pytest -v

# Frontend typecheck, unit tests, production build & static browser demo
cd frontend
npm run typecheck
npm test
npm run build
npm run build:demo
```

For full module maps, SQLite WAL schema, and failure-lifecycle invariants, see [ARCHITECTURE.md](ARCHITECTURE.md).

</details>

---

<div align="center">
  Built by <strong>Kadvora</strong> · <a href="SECURITY.md">Security Policy</a> · <a href="ARCHITECTURE.md">Architecture</a> · <a href="CONTRIBUTING.md">Contributing</a> · <a href="LICENSE">MIT License</a>
</div>
