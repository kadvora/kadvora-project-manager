<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/kadvora-mark-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/kadvora-mark-light.svg" />
  <img src="docs/assets/kadvora-mark-light.svg" alt="Kadvora" width="72" height="72" />
</picture>

# Kadvora Project Manager (`pm`)

**Orchestrate all your AI coding CLIs and APIs from one living 2D studio.**

Coordinate **Antigravity (`agy`), Codex, Claude Code and OpenCode** from a local CLI, MCP server or **2D office and Kanban dashboard**. Send prompts directly to OpenRouter, Lutheos, OpenUncensored and other compatible API endpoints.

[![CI](https://github.com/kadvora/kadvora-project-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/kadvora/kadvora-project-manager/actions/workflows/ci.yml)
[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![React 19](https://img.shields.io/badge/React-19%20%2B%20TypeScript-0284C7?logo=react&logoColor=white)](frontend/package.json)
[![MCP Ready](https://img.shields.io/badge/MCP-stdio%20Server-0F766E)](backend/src/kadvora_pm/mcp_server.py)
[![License: MIT](https://img.shields.io/badge/License-MIT-1E293B)](LICENSE)

[**Try the live demo**](https://kadvora.github.io/kadvora-project-manager/) · [**Run the demo locally**](#try-the-local-demo) · [**Start the dashboard**](#quick-start)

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
| **Parallel Dispatch & Diff Gate** | Run CLI workers on separate Git branches in `.pm-worktrees/`. Track **Pending Merges**, inspect diffs and sensitive-file warnings, then merge or discard the changes. |
| **Failure Lifecycle & Anti-Double-Work** | Automatic root-cause triage, Director inbox alerts, `--supersedes` lineage auto-resolution, stall inactivity watchdogs, and hard locks preventing duplicate active tasks or stale runs overwriting completed work. |
| **Live Quotas, Costs & Cache Tracking** | Distinguishes reported and estimated API costs from subscription-equivalent value, monitors rolling subscription quotas, and computes normalized cache-hit savings across providers. |
| **Project Settings, MCP & Lessons** | Customize per-project icons/colors, autonomy profiles, concurrency guardrails, and live **EN / ES** UI language in Settings; coordinate via `pm mcp` and convert post-mortems into reusable project or global rules in 1 click. |

## Before you delegate

The dashboard runs locally. Your chosen CLI or API provider may send prompts and project content to a remote service and incur charges. Keep credentials out of prompts and review the [permissions by provider](SECURITY.md#provider-permissions) before granting write access.

| Task | Choose | What happens |
| --- | --- | --- |
| Review or plan | `--isolation readonly` | PM requests the CLI's read-only or planning mode and instructs the agent to avoid shell commands. Enforcement varies by CLI. |
| Edit code or run tests | `--isolation worktree` | PM starts a CLI worker in a separate checkout from committed Git history. Uncommitted edits stay in the original checkout. Review the diff before merging. |
| Edit the current checkout | `--isolation inplace` | The worker can change your current files directly. Use only when you intend to share that working directory. |

PM can prepend mission agreements, unread notices addressed to the role and the project's custom Kanban columns to your prompt. Review these entries before choosing a provider. Direct API providers receive the combined text in read-only mode. Include the relevant excerpts yourself. They have no local file tools or resumable CLI session.

Only adjustable Antigravity models receive a separate `--effort` option. A level in the model ID takes precedence. Other drivers omit this setting. The stored effort records a preference. Provider acceptance is unconfirmed.

Mission budgets use the lowest positive limit across linked tasks. They count reported or estimated API costs and subscription equivalents. Missing prices and delayed usage reports can leave spending uncounted. Concurrent requests may exceed the cap before PM sees their usage.

If a resumed turn fails, review the latest failed turn and run `pm resume <run_id> "<follow-up>"` to keep its session and checkout. Automatic retries apply only to fresh delegations.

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

## Try the local demo

Explore the office, Kanban and merge review with fictional data. Use Git, Node.js 22 or 26 with npm, and Python 3 to serve the static files. No API key, agent login or running PM server is required. If you have a clone, start at its root and skip the first two commands.

```bash
git clone https://github.com/kadvora/kadvora-project-manager.git
cd kadvora-project-manager
(cd frontend && npm ci && npm run build:demo)
python3 -m http.server 4378 --bind 127.0.0.1 --directory frontend/dist-demo
```

Open [the demo](http://127.0.0.1:4378/) and press Ctrl+C in the terminal to stop it. If you already have the dashboard running, open [demo mode](http://127.0.0.1:4310/?demo=1) instead.

The dashboard and demo serve their fonts locally. The bundled Latin subsets of Bricolage Grotesque, Inter and JetBrains Mono have their own [SIL Open Font Licenses](frontend/public/brand/fonts/).

## Quick start

Use **Linux or WSL2** with Bash, Git, uv, Python 3.14 and Node.js with npm. CI runs on Ubuntu with Node.js 22. The local development pin is Node.js 26. See [runtime support](CONTRIBUTING.md#runtime-support) for details.

From an existing clone, skip the first two commands and run the rest from the repository root.

```bash
git clone https://github.com/kadvora/kadvora-project-manager.git
cd kadvora-project-manager
uv sync --frozen
(cd frontend && npm ci && npm run build)
source .venv/bin/activate
pm roster
pm start
pm server status
```

Open [the dashboard](http://127.0.0.1:4310/). The virtual environment provides `pm` in this shell. In a new shell, activate it again or call the absolute path to `.venv/bin/pm`. Run `pm stop` to stop the server. To delegate real work, sign in to a supported CLI or configure an API provider below.

## Connect your coding tools

This step is optional. From the PM repository root, preview user-level changes first.

```bash
pm sync --dry-run
```

Run `pm sync` only if you want to update the managed instruction blocks and skill links. It can also create or replace a `~/.local/bin/pm` symlink when that directory exists. The preview omits this symlink operation. Check any existing link before syncing.

| Client | MCP registration |
| --- | --- |
| Antigravity | When `agy` is installed, sync checks for `kadvora-pm` and attempts to add it if missing. |
| OpenCode | Sync updates the MCP entry in an existing, valid `~/.config/opencode/opencode.json`. Check the sync output for skipped entries. |
| Codex and Claude Code | Sync handles instructions and skills. Register the stdio server separately using the commands below. |

Use the block for your client from the PM repository root. Check the list first and skip registration if the correct entry already exists. The absolute path lets the client launch PM from other projects.

**[Codex](https://developers.openai.com/codex/mcp/)**

```bash
codex mcp list
codex mcp add kadvora-pm -- "$PWD/.venv/bin/pm" mcp
```

**[Claude Code](https://code.claude.com/docs/en/mcp)** (user scope)

```bash
claude mcp list
claude mcp add --transport stdio --scope user kadvora-pm -- "$PWD/.venv/bin/pm" mcp
```

Open a new client session and verify that `kadvora-pm` exposes `list_available_providers`. If you move the checkout, update the registered path.

<details>
<summary><strong>Multi-API Key Setup</strong> — Isolated <code>.env</code> & custom OpenAI-compatible endpoints</summary>
<br />

From the PM repository root, create a private config file from [`.env.example`](.env.example). This preserves an existing file.

```bash
config_dir="${KADVORA_PM_CONFIG_DIR:-$HOME/.config/kadvora-pm}"
(
  set -eC
  umask 077
  mkdir -p "$config_dir"
  if [[ -L "$config_dir/.env" || ( -e "$config_dir/.env" && ! -f "$config_dir/.env" ) ]]; then
    echo "Check the .env path. Expected a regular file." >&2
    exit 1
  fi
  if [ ! -e "$config_dir/.env" ]; then
    cat .env.example > "$config_dir/.env"
  fi
  chmod 600 "$config_dir/.env"
)
```

If the command succeeds, edit `$config_dir/.env` in your editor. Set only the keys you need, one `NAME=value` per line. Keep the file outside Git. Restart the dashboard after saving and check provider availability.

```bash
pm restart
pm roster
```

| Provider ID (`--provider`) | Endpoint | Environment Variable | Default Model |
| :--- | :--- | :--- | :--- |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `deepseek/deepseek-v4.1-flash-1214` |
| `lutheos` | `https://lutheos.com/v1` | `LUTHEOS_API_KEY` | `deepseek-v4.1-flash-abliterated` |
| `openuncensored` | `https://api.openuncensored.com/v1` | `OPENUNCENSORED_API_KEY` | `deepseek-v4.1-flash-1214-uncensored` |

These are the bundled defaults. Check `pm roster --json` for current model IDs. In **Providers**, use **Discover Models** to refresh catalogs or **+ Add API** to register a compatible endpoint.

</details>

<details>
<summary><strong>CLI & Orchestration Reference</strong> — Server control, delegation, worktrees & Kanban</summary>
<br />

Run commands individually from the target project. Replace the angle-bracket placeholders and omit the brackets around optional arguments. Use `pm status --json` to find a task's `id` and its mission's `root_run_id`.

```text
# Local dashboard server (http://127.0.0.1:4310)
pm start                     # Start in background (or cleanly restart)
pm server status             # Check PID, health and URL
pm server logs               # Tail recent hub logs
pm restart [--build]         # Reload config/.env (and rebuild SPA with --build)
pm stop                      # Stop cleanly

# Discovery & global sync
pm roster [--json]
pm sync --dry-run

# Delegate tasks, replace a failed run or resume a supported CLI session
pm delegate "<prompt>" --provider agy --model <model_id> --role backend --isolation worktree
pm delegate "<prompt with excerpts>" --provider openrouter --model <model_id> --role reviewer --isolation readonly
pm delegate "<prompt>" --provider <provider_id> --model <model_id> --isolation <isolation> --supersedes <failed_run_id> --timeout 360
pm resume <run_id> "<follow-up instruction>"

# Inspection, recovery, worktrees & post-mortems
pm status [run_id] [--json]
pm kill <run_id> --reason "Superseded by updated approach"
pm resolve <failed_run_id> --resolution dismissed --note "Covered in main"
pm postmortem <run_id> --save-lesson
pm merge <run_id> [--squash] [--keep-worktree]
pm discard <run_id>

# Shared technical agreements, messaging & dynamic Kanban
pm board set api_contract "POST /v2/webhooks requires HMAC signature" --root <root_run_id>
pm board get --root <root_run_id>
pm msg send "Contract ready on board" --to all --root <root_run_id>
pm msg inbox --root <root_run_id>
pm kanban list
pm kanban add "QA Gate" --subtitle "Cross-review" --color cyan
pm kanban move <run_id> qa_gate

# Usage analytics & MCP stdio server
pm usage --days 30
pm mcp
```

Delegated workers inherit `PM_ROOT_RUN_ID` and can omit `--root`. In a standalone terminal, supply it for board operations and sending messages. Without a mission filter, the inbox can include other missions.

Review changes before merging or discarding. By default, a successful merge attempts to remove the worktree and temporary branch. Use `--keep-worktree` to retain them. Replacing an active task with `--supersedes` stops it.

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
