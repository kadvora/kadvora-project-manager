<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/kadvora-mark-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/kadvora-mark-light.svg" />
  <img src="docs/assets/kadvora-mark-light.svg" alt="Kadvora" width="72" height="72" />
</picture>

# Kadvora Project Manager (`pm`)

**Orchestrate all your AI coding CLIs and APIs from one living 2D studio.**

Coordinate **Antigravity (`agy`), Codex, Claude Code and OpenCode** from a local CLI, MCP server or **2D office and Kanban dashboard**. Route across live subscription quota pools, search past post-mortem lessons automatically, and lock pay-per-token APIs (**OpenRouter, Lutheos, OpenUncensored** and custom endpoints) behind double spend protection.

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

Running parallel AI agents across subscriptions and pay-as-you-go APIs quickly turns into scattered terminals, conflicting edits on `main`, `0%` quota errors, repeated bugs across projects, and surprise token bills. **Kadvora Project Manager** gives your active Director CLI a single command & MCP hub to route specialists by live quota and role, isolate parallel code edits in Git worktrees, prevent recurring mistakes via built-in SQLite FTS5 lesson search, watch agents work live inside an 8-room 2D office, and review every diff before merging.

## What You Get

| Area | What it does |
| --- | --- |
| **Living 2D Pixel Art Office** | 8 dedicated departments (*Director, Meetings, Security SOC, Accounting, Development, QA & Releases, HR, Café*) with diverse 16-bit role-based characters, real-time wall clock, adaptive dawn/day/dusk/night lighting, and an interactive office cat (*Mishi*). |
| **Quota-Pool & 3-Tier Router** | Evaluates live quota pools and a **24h Live Model Intelligence & Pricing Catalog** (`models.dev` + `OpenRouter` + optional `Artificial Analysis API v2 Free` + local `hub.db` reliability) across **Antigravity (`agy`), Codex, Claude Code, OpenCode**, and API providers: blocks `0%` exhausted pools and retired models, guides Frontier Directors across 3 tiers (`architecture_deep`, `coding_standard`, `mechanical_light` such as `gpt-6-luna` or `gemini-4-hydrogen`), pairs cross-family reviewers, and preserves warm-cache affinity. |
| **Double Paid-API Spend Lock** | Pay-per-token APIs (**OpenRouter**, **Lutheos**, **OpenUncensored**, custom OpenAI-compatible endpoints, and **OpenCode** API runs) ship **OFF by default** and are guarded by a configurable **daily USD spend cap** (`max_daily_paid_api_usd`) that blocks new paid-API launches once recorded daily spend reaches your limit. |
| **Parallel Dispatch & Diff Gate** | Run terminal CLI workers (`max_depth = 1`, zero nested worker loops) on separate Git branches in `.pm-worktrees/`. Track **Pending Merges**, inspect diffs and sensitive-file warnings, then merge or discard changes cleanly. |
| **FTS5 Lesson Memory & Triage** | Instant diacritic-insensitive SQLite FTS5 lesson search (`search_lessons` / `pm lessons search`) with cross-project privacy isolation, automatic failure triage, `--supersedes` retry auto-resolution, and 1-click post-mortem rules. |
| **Live Quotas, 7d Scorecard & Costs** | Separates real API spend from subscription-equivalent value, evaluates **Week-over-Week Efficiency & Quality (`7d vs 7d`)** both in CLI (`pm usage --compare --days 7`) and inside the **Accounting Popup** & **Costs & Usage** dashboard, displays live $/1M rates and AA Coding/Intelligence indexes, and supports live **EN / ES** UI language. |

## How Dispatch, Affinity & Guardrails Work

```mermaid
flowchart TD
    Task["Developer Request in Active Director Chat\n(agy · codex · claude · opencode)"] --> Affinity{"Single-module edit,\nexploration, or near-tie?"}
    Affinity -->|"Yes — keep ~90% warm prompt cache"| InChat["Stay in Active Director Chat\n(or native in-chat read-only subagent)"]
    Affinity -->|"No — parallel modules, <=15% quota,\nspecialist gap, or cross-family review"| Lessons["1. Search FTS5 Lesson Memory\n(search_lessons / pm lessons search)"]
    Lessons --> Router["2. Quota-Pool & Double Spend Gate\n• Block 0% pools & retired_models\n• Rebalance <=15% pools · Honor default_model\n• Paid APIs: OFF by default + Daily USD Cap"]
    Router -->|"Write code (--isolation worktree)"| CLIWorkers["Terminal CLI Workers (max_depth = 1)\nagy · codex · claude · opencode\nIsolated branch in .pm-worktrees/<run_id>"]
    Router -->|"Audit & 2nd opinion (--isolation readonly)"| Reviewers["Cross-Family Reviewers (CLI or Unlocked API)\ncodex <-> agy <-> claude · OpenRouter · Lutheos · OpenUncensored"]
    CLIWorkers --> DiffGate["3. Safe Review & Diff Gate\nUnified diff + sensitive-file check -> Merge or Discard"]
    Reviewers --> Report["Structured Audit Report -> Director"]
    DiffGate --> SaveLesson["Optional Post-Mortem -> Durable Project / Global Lesson"]
```

## Before you delegate

The dashboard runs locally on `127.0.0.1:4310`. Your chosen CLI or API provider may send prompts and project content to a remote service. Keep credentials out of prompts and review the [permissions and spend guardrails](SECURITY.md#provider-permissions) before granting write access or enabling paid APIs.

| Task | Choose | What happens |
| --- | --- | --- |
| Review, audit or plan | `--isolation readonly` | PM requests the CLI's planning or read-only sandbox (e.g. `--mode plan` in Antigravity/Claude, `--sandbox read-only` with local read-only file inspection in Codex) and blocks writes and nested subagents. |
| Edit code or run tests | `--isolation worktree` | PM starts a terminal CLI worker (`max_depth = 1`) in a separate checkout from committed Git history. Uncommitted edits stay in your original checkout. Review the diff before merging. |
| Edit the current checkout | `--isolation inplace` | The worker can change your current files directly. Use only when you intend to share that working directory. |

- **Double paid-API protection:** Direct HTTP API providers (`openrouter`, `lutheos`, `openuncensored`, custom endpoints) always run in `readonly` mode with no local file tools, and all `billing: "api"` providers are **blocked by default**. Unlock them globally in **Settings → Guardrails** (**Allow automatic pay-per-token API usage**) or pass `--allow-paid-api` for an explicit one-off run; in both cases, PM stops new paid-API launches once recorded daily spend reaches your **Max daily spend cap when enabled (USD)** (in-flight requests report final cost upon completion).
- **Effort & mission budgets:** Adjustable Antigravity models receive `--effort`, and Codex models accept explicit reasoning effort overrides (`inherit`, `low`, `medium`, `high`, `xhigh` via safe `-c model_reasoning_effort="<level>"`). Mission budgets count reported or estimated API costs and subscription equivalents backed by per-run pricing snapshots; concurrent requests already in flight may report usage slightly above a cap.
- **Resuming vs. retrying:** To continue a specialist's existing worktree session, run `pm resume <run_id> "<follow-up>"`. To replace a failed or stuck worker cleanly, pass `--supersedes <failed_run_id>`.

---

## Screenshots & Guides

<details>
<summary><strong>Preview More Screens</strong> — Night Mode, Kanban & Quick Dispatch, Diff Gate, Quotas, Guardrails & Settings</summary>
<br />

**2D Office — Night Mode (starry windows & warm radial lamp lighting)**
![Kadvora Project Manager — 2D Office Night Mode](docs/assets/office-night.png)

**Kanban Mission Control — Parallel quick dispatch, 1-click failure triage & resolved history**
![Kadvora Project Manager — Kanban Mission Control](docs/assets/kanban-board.png)

**Safe Review & Merge Gate — Unified diff, sensitive-file check & backup-protected merge**
![Kadvora Project Manager — Safe Review and Merge Gate](docs/assets/diff-gate.png)

**Quotas, API Spend & Cache Savings — Live provider gauges and per-model breakdown**
![Kadvora Project Manager — Costs and Quotas](docs/assets/costs-quotas.png)

**Guardrails — Hub-and-Spoke depth limit (`max_depth = 1`), concurrency & Double Paid-API Spend Protection**
![Kadvora Project Manager — Guardrails and Double Paid-API Protection](docs/assets/guardrails-modal.png)

**Project Settings — Per-project icons & colors, autonomy policies & live EN/ES UI**
![Kadvora Project Manager — Settings Modal](docs/assets/settings-modal.png)

</details>

## Try the local demo

Explore the office, Kanban, spend guardrails and merge review with fictional data. Use Git, Node.js 22 or 26 with npm, and Python 3 to serve the static files. No API key, agent login or running PM server is required. If you have a clone, start at its root and skip the first two commands.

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

Open [the dashboard](http://127.0.0.1:4310/). The virtual environment provides `pm` in this shell. In a new shell, activate it again or call `.venv/bin/pm` (or `~/.local/bin/pm` after running `pm sync`). Run `pm stop` to stop the server. If you manage an always-on user service with `systemd --user`, point `ExecStart` at `.venv/bin/pm server daemon`; `pm start`, `pm restart`, and `pm stop` automatically coordinate with an active `kadvora-pm.service` unit when present.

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

Open a new client session and verify that `kadvora-pm` exposes `list_available_providers` and `search_lessons`. If you move the checkout, update the registered path.

<details>
<summary><strong>Multi-API Key Setup</strong> — Isolated <code>.env</code>, double spend lock & custom OpenAI-compatible endpoints</summary>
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

By default, pay-per-token API providers remain locked (`allow_paid_api_delegation: false`) even after an API key is configured. Enable **Allow automatic pay-per-token API usage** and set your **Max daily spend cap when enabled (USD)** in **Settings → Guardrails** (or pass `--allow-paid-api` on an explicit CLI invocation). You may also add an optional `ARTIFICIAL_ANALYSIS_API_KEY` (Free Tier `/api/v2/language/models/free`, never exposed to worker subprocesses) to enrich the 24h model catalog with Coding/Intelligence indexes and output tok/s. In **Providers**, use **Discover Models** to refresh catalogs or **+ Add API** to register a compatible HTTPS endpoint.

</details>

<details>
<summary><strong>CLI & Orchestration Reference</strong> — Server control, quota routing, lessons, delegation & Kanban</summary>
<br />

Run commands individually from the target project. Replace the angle-bracket placeholders and omit the brackets around optional arguments. Use `pm status --json` to find a task's `id` and its mission's `root_run_id`.

```text
# Local dashboard server (http://127.0.0.1:4310)
pm start                     # Start in background (or via systemd --user if active)
pm server status             # Check PID, health and URL
pm server logs               # Tail recent hub logs
pm server daemon             # Run foreground server (for systemd --user units)
pm restart [--build]         # Reload config/.env (and rebuild SPA with --build)
pm stop                      # Stop cleanly

# Quota-aware discovery, lesson search & global sync
pm roster [--json]           # Live providers, quota pools, recommended_by_role & affinity_policy
pm lessons search "<query>"  # Search project + global post-mortem lessons via SQLite FTS5
pm sync --dry-run            # Preview managed instructions & skill symlinks

# Delegate tasks, authorize a one-off paid API run, replace a failure or resume a CLI session
pm delegate "<prompt>" --provider agy --model <model_id> --role frontend --isolation worktree
pm delegate "<prompt>" --provider codex --model <model_id> --role backend --isolation worktree
pm delegate "<prompt with excerpts>" --provider openrouter --model <model_id> --role reviewer --isolation readonly --allow-paid-api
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

# Usage analytics, 7d-vs-7d efficiency scorecard, 24h model catalog & MCP server
pm usage --days 30
pm usage --compare --days 7  # Week-over-week cost/resolved task, first-pass & rework scorecard
pm catalog status            # Inspect 24h live catalog sources (models.dev, OpenRouter, AA Free)
pm catalog refresh           # Force non-blocking 24h catalog sync
pm mcp
```

Delegated workers inherit `PM_ROOT_RUN_ID` and are terminal nodes (`max_depth = 1`): they can read/post mission messages, but cannot spawn nested `pm delegate` or `pm resume` tasks. In a standalone terminal, supply `--root` for board operations and sending messages.

Review changes before merging or discarding. By default, a successful merge attempts to remove the worktree and temporary branch. Use `--keep-worktree` to retain them. Replacing an active task with `--supersedes` stops it first.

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

For full module maps, multi-provider quota routing precedence, SQLite WAL + FTS5 schema, and failure-lifecycle invariants, see [ARCHITECTURE.md](ARCHITECTURE.md).

</details>

---

<div align="center">
  Built by <strong>Kadvora</strong> · <a href="SECURITY.md">Security Policy</a> · <a href="ARCHITECTURE.md">Architecture</a> · <a href="CONTRIBUTING.md">Contributing</a> · <a href="LICENSE">MIT License</a>
</div>
