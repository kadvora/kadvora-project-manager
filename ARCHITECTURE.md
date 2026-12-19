# Architecture

**Kadvora Project Manager (`pm`)** is a local-first orchestration hub, MCP server, and interactive 2D web dashboard that coordinates multiple AI coding CLIs and independent OpenAI-compatible APIs without abstracting away each tool's native capabilities.

## High-Level System Overview

```mermaid
flowchart LR
    User["Developer (Terminal / Browser)"] --> Dir["Director CLI\n(agy / codex / claude / opencode)"]
    Dir -->|"CLI (pm) or MCP (stdio)"| Hub["Kadvora Project Manager Core\n(runner.py · worktree.py · security.py)"]
    Hub -->|"Subprocess stream-json"| CLIs["CLI Drivers\n(agy · codex · claude · opencode)"]
    Hub -->|"Async HTTP SSE"| APIs["API Drivers\n(OpenRouter · Lutheos · OpenUncensored · Custom)"]
    CLIs -->|"Worktree mode only"| Git[("Git Branches\nagents/<base>/<role>-<id>")]
    APIs -->|"Streamed replies and usage"| Hub
    Hub -->|"WAL transactions"| DB[("SQLite WAL\n~/.local/share/kadvora-pm/hub.db")]
    DB -->|"Run state and events"| Web["Local FastAPI server"]
    Web -->|"REST + SSE (/api/events/stream)"| UI["React 19 Dashboard\nhttp://127.0.0.1:4310"]
    UI -->|"Inspect · Resume · Diff & Merge"| User
```

## Execution and permissions

The runner selects a working directory independently of the CLI approval policy. For a new `worktree` run, it checks the Git repository at admission and creates the checkout when a slot opens. A resumed worker reuses its original worktree. An `inplace` worker runs in the project directory.

CLI drivers translate the requested mode and autonomy profile into [provider-specific settings](SECURITY.md#provider-permissions). Direct API drivers force read-only isolation and send the prompt over HTTP. They do not open a local CLI session, create a worktree or read project files on the model's behalf.

## Module Map

### Backend (`backend/src/kadvora_pm/`)

| Module | Responsibility |
| --- | --- |
| `config.py` | Loads `~/.config/kadvora-pm/roster.yaml` and `~/.config/kadvora-pm/.env`, detects installed CLIs, probes live model catalogs, and enforces guardrail defaults. |
| `db.py` | SQLite WAL persistence (`projects`, `runs`, `run_events`, `messages`, `board_entries`, `lessons`, `kanban_columns`, `mission_templates`), idempotent startup migrations, and atomic `BEGIN IMMEDIATE` state transitions. |
| `runner.py` | Orchestrates run preparation, anti-loop & anti-double-execution checks, stall inactivity watchdogs, streaming event ingestion, `kill_run`, `resume`, auto-triage on failure, capped auto-retry, and post-mortem generation. |
| `drivers/` | Provider adapters (`agy.py`, `codex.py`, `claude.py`, `opencode.py`, `openai_compat.py`, `base.py`). Normalizes stream events, read-only headless guardrails, and canonical token usage (`cached_tokens <= input_tokens`). |
| `worktree.py` | Isolated Git worktree creation (`agents/<base-slug>/<role>-<id>`), diff previews with sensitive-file warnings, process- and file-locked merges (`fcntl.flock` + `threading.Lock`), and pre-merge/pre-discard backup refs. |
| `pricing.py` | Transparent separation between real pay-as-you-go API spend (`cost_usd`) and subscription-equivalent usage estimates (`estimated_equivalent_usd`). |
| `quotas.py` | Live quota and balance polling for CLI subscriptions and API accounts. |
| `security.py` | Generates the local token (`hub.token`, `0600`), validates provider settings and filters child environments. |
| `api.py` | Serves the compiled dashboard, REST API and SSE stream on `127.0.0.1:4310` by default. Checks `X-Kadvora-Token` and issues short-lived stream tickets. |
| `mcp_server.py` | Model Context Protocol (`stdio`) server exposing delegation, inbox messaging, shared agreements board, Kanban management, failure resolution, and external run visibility. |
| `cli.py` & `server_ctl.py` | Typer CLI (`pm`) and idempotent background server lifecycle (`start`, `stop`, `restart`, `status`, `logs`). |
| `sync.py` | Updates managed instruction blocks and skill links. Attempts MCP registration for installed Antigravity and an existing OpenCode config. [Codex and Claude Code use manual registration](README.md#connect-your-coding-tools). |

### Frontend (`frontend/src/`)

| Module | Responsibility |
| --- | --- |
| `App.tsx` & `api.ts` | Keeps the authenticated SSE connection at the application level. Selects the in-memory demo backend when built with `VITE_DEMO_MODE=true` or opened with `?demo=1`. |
| `officeLayout.ts` | Pure, unit-tested 8-room floor planner (`Director's Office`, `Meetings`, `Security · SOC`, `Accounting`, `Development`, `QA & Releases`, `HR`, `Café`), strict department routing, sticky seat allocation, and collision-free corridor pathfinding. |
| `officeData.ts` | Deterministic role-based 16-bit character appearance generator (7 outfits, 6 hairstyles, 5 skin tones, 7 accessories), day/dawn/dusk/night phase resolver, and normalized cache-hit formatting. |
| `components/OfficePixelArt.tsx` & `Office2D.tsx` | 16-bit SVG studio canvas with animated characters, scale-locked SVG room plaques, real-time meeting wall clock, adaptive day/night windows, warm lamps, and roaming interactive office cat (*Mishi*). |
| `components/MissionControl.tsx` & `RunInspectorDrawer.tsx` | Dynamic Kanban & mission-tree views, failure triage/retry/resolve flows, live log stream, Diff Gate & Merge approval drawer, and session resume controls. |
| `components/CostsView.tsx`, `RosterView.tsx`, `LessonsView.tsx` | Live quota gauges, token/cache efficiency breakdown, multi-API provider configuration, and reusable project/global lessons library. |
| `demoBackend.ts` | Zero-backend in-memory simulator powering the static GitHub Pages Interactive Demo with realistic fictional projects and zero private user data. |

## Failure Lifecycle & Anti-Double-Execution

1. **Preventable Read-Only Failures:** CLI drivers inject a concise no-shell guardrail automatically whenever `isolation == "readonly"` or `mode == "plan"`.
2. **Automatic Failure Triage:** When a run fails (timeout, inactivity stall, rate limit, crash), `runner.py` classifies the root cause, stores structured triage metadata, and posts a `blocker` notice to the Director's inbox.
3. **Lineage & Auto-Resolution (`--supersedes`):** Retrying a failed or stuck run links `supersedes_run_id` / `superseded_by_run_id`.
   - If the replaced run is still active/stuck, `prepare_delegation` **kills it first** via atomic `claim_run_kill` before launching the substitute.
   - While retried, the old failure vacates its 2D office seat immediately.
   - When the substitute finishes in `done`, the original run is automatically marked `resolution_status = "superseded"` and moved out of *Attention / Review* without polluting *Done*.
4. **No Work-on-Top-of-Work:** Duplicate active runs (`same project + role + normalized title`) and concurrent `inplace` edits are rejected; late-finishing killed/superseded workers cannot overwrite terminal status; resuming or merging a superseded/dismissed/already-merged run is blocked in both backend and UI.

## Storage & Runtime Files (Outside Git)

Projects share one local hub by default. Set `KADVORA_PM_CONFIG_DIR` and `KADVORA_PM_DATA_DIR` in the launching environment to override these directories.

- **Config & model catalog:** `~/.config/kadvora-pm/roster.yaml`
- **Private API keys (`chmod 600`):** `~/.config/kadvora-pm/.env`
- **Database, auth token & logs:** `~/.local/share/kadvora-pm/hub.db`, `hub.token`, `hub.log`

Git worktrees live under each project's `.pm-worktrees/`. PM also reads a local `.env` in the PM checkout as a fallback. Keep credentials in the user config directory and out of version control.
