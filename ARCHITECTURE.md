# Architecture

**Kadvora Project Manager (`pm`)** is a local-first orchestration hub, MCP server, and interactive 2D web dashboard that coordinates multiple AI coding CLIs and independent OpenAI-compatible APIs without abstracting away each tool's native capabilities.

## High-Level System Overview

```mermaid
flowchart LR
    User["Developer (Terminal / Browser)"] --> Dir["Director CLI\n(agy · codex · claude · opencode)"]
    Dir -->|"Same-chat cache affinity\n(single-module / exploration)"| Native["In-Chat Session &\nNative Read-Only Subagents"]
    Dir -->|"CLI (pm) or MCP (stdio)"| Router["Quota-Pool & Spend Router\n(routing.py · FTS5 search_lessons)"]
    Router -->|"Validated dispatch\n(max_depth = 1)"| Hub["Execution Core\n(runner.py · worktree.py · security.py)"]
    Hub -->|"Subprocess stream-json"| CLIs["Terminal CLI Workers\n(agy · codex · claude · opencode)"]
    Hub -->|"Async HTTP SSE (readonly)"| APIs["API Drivers (Double Spend Lock)\n(OpenRouter · Lutheos · OpenUncensored · Custom)"]
    CLIs -->|"Worktree mode"| Git[("Git Branches\nagents/<base>/<role>-<id>")]
    APIs -->|"Streamed replies & usage"| Hub
    Hub -->|"WAL + FTS5"| DB[("SQLite WAL + FTS5\n~/.local/share/kadvora-pm/hub.db")]
    DB -->|"Run state, quotas & lessons"| Web["Local FastAPI server\n(pm start / systemd --user)"]
    Web -->|"REST + SSE (/api/events/stream)"| UI["React 19 Dashboard\nhttp://127.0.0.1:4310"]
    UI -->|"Inspect · Resume · Diff & Merge"| User
```

## Execution, Routing Precedence & Permissions

The runner selects a working directory independently of the CLI approval policy. For a new `worktree` run, it checks the Git repository at admission and creates the checkout when a slot opens. A resumed worker reuses its original worktree. An `inplace` worker runs in the project directory.

CLI drivers translate the requested mode and autonomy profile into [provider-specific settings](SECURITY.md#provider-permissions). Direct API drivers (`kind == "api"`) force `readonly` isolation and send the prompt over HTTP; they never open a local worktree or edit files directly.

### Multi-Provider Quota-Pool Routing (`routing.py`)

Both `build_routing_snapshot()` (exposed via `list_available_providers`, `pm roster --json`, and `GET /api/roster`) and `validate_dispatch_eligibility()` share the same deterministic rules across all configured providers (`agy`, `codex`, `claude`, `opencode`, `openrouter`, `lutheos`, `openuncensored`, and custom endpoints):

1. **Capability & Double Paid-API Gate:**
   - Code-writing recommendations (`frontend`, `backend`) only consider installed `kind == "cli"` providers with at least one usable model (`opencode` with an empty model catalog is never recommended with an empty model ID).
   - Providers with `billing == "api"` require **both** `guardrails.allow_paid_api_delegation == true` (or explicit per-run `--allow-paid-api` / `allow_paid_api=True`) **and** current UTC daily API spend below `guardrails.max_daily_paid_api_usd` (re-checked before dequeuing queued runs).
2. **Retired Models & `0%` Quota-Pool Isolation:**
   - Models matching `guardrails.retired_models` (default `["gpt-6.2-sol"]`, honoring explicit `[]` to un-retire all) are filtered and rejected.
   - Multi-pool subscriptions (such as Antigravity's independent `gemini` and `third_party` pools) block only models in an `exhausted` (`0%`) pool while keeping healthy pools eligible. Stale local Codex JSONL telemetry (`> 6h`) degrades cleanly to `unknown` (eligible) instead of blocking dispatch on yesterday's snapshot.
3. **Quota Health & User `default_model` Precedence:**
   - Pools at `0% < remaining_pct <= 15%` are classified `low` and automatically deprioritized when another suitable CLI has `available` (`> 15%`) or `unknown` quota.
   - Within each eligible provider, the user's configured `default_model` takes priority whenever it belongs to a healthy pool, falling back to role-tier preferences (`deep` / `ui` / `fast`).
4. **Model-First Family Classification & Cross-Family Review:**
   - `classify_model_family(provider_id, model)` inspects the **model identifier before the provider** (`gemini`, `openai`, `anthropic`, `open_weights`, or `unknown` for unrecognized custom models), so aggregators like OpenRouter, OpenCode, or Antigravity partner pools never mislabel same-family models as independent cross-family reviewers.
5. **Informed Frontier-Director 3-Tier Routing (`recommended_by_tier`, `model_intelligence`):**
   - Exposes verified $/1M token rates (`input`, `cache_read`, `output`), Artificial Analysis Free indexes (`coding_index`, `intelligence_index`, `output_tokens_per_second`), local `hub.db` first-pass success rates (`N >= 5`), and 3-tier candidates (`architecture_deep`, `coding_standard`, `mechanical_light` such as `gpt-6-luna` at `$0.10/$0.50` or `gemini-4-hydrogen`) without overriding explicit Frontier Director model choices.
6. **Warm-Cache Session Affinity (`affinity_policy`):**
   - Advises the active Director to keep single-module/near-tie tasks and read-only exploration inside its current chat (preserving ~90% prompt-cache discounts) and reserve `pm delegate` for parallel `worktree` execution, bounded mechanical offload to `mechanical_light` executors, low/exhausted quota rebalancing, clear specialist gaps, or cross-family reviews.

## Module Map

### Backend (`backend/src/kadvora_pm/`)

| Module | Responsibility |
| --- | --- |
| `config.py` | Loads `~/.config/kadvora-pm/roster.yaml` and `~/.config/kadvora-pm/.env` (keeping Hub-only secrets out of global `os.environ`), detects installed CLIs, probes live model catalogs, and defines guardrail defaults (`max_depth: 1`, double paid-API protection, `retired_models`). |
| `model_identity.py` & `catalog.py` | Deterministic canonical model resolver (preserving version boundaries and `-abliterated`/`-uncensored` modified-weight tags), local Codex capability reader, and `fcntl.flock`-locked 24h `model_catalog.json` sync across `models.dev`, `OpenRouter`, and `Artificial Analysis API v2 Free` (`/api/v2/language/models/free`). |
| `routing.py` | Deterministic multi-provider quota-pool router, 3-tier & role recommender (`recommended_by_tier`, `recommended_by_role`), compact `model_intelligence` enricher, cross-family reviewer selector, warm-cache `affinity_policy`, and double paid-API spend validator. |
| `db.py` | SQLite WAL persistence (`projects`, `runs`, `run_events`, `messages`, `board_entries`, `lessons`, `lessons_fts`, `kanban_columns`, `mission_templates`), diacritic-insensitive FTS5 lesson search (`unicode61 remove_diacritics 2`) with cross-project privacy scrubbing, UTC daily paid-API spend aggregation, and atomic `BEGIN IMMEDIATE` transitions. |
| `runner.py` | Orchestrates run preparation, strict Hub-and-Spoke terminal worker enforcement (blocking worker-initiated `delegate` and `resume`), anti-double-execution checks, stall watchdogs, streaming ingestion, `kill_run`, `resume`, auto-triage, capped auto-retry, and post-mortems. |
| `drivers/` | Provider adapters (`agy.py`, `codex.py`, `claude.py`, `opencode.py`, `openai_compat.py`, `base.py`). Normalizes stream events, provider-aware read-only headless guardrails (allowing read-only local inspection inside Codex `--sandbox read-only` while disabling nested Codex subagents), and canonical token usage (`cached_tokens <= input_tokens`). |
| `worktree.py` | Isolated Git worktree creation (`agents/<base-slug>/<role>-<id>`), diff previews with sensitive-file warnings, process- and file-locked merges (`fcntl.flock` + `threading.Lock`), and pre-merge/pre-discard backup refs. |
| `pricing.py` | Transparent separation between real pay-as-you-go API spend (`cost_usd`) and subscription-equivalent usage estimates (`estimated_equivalent_usd`), commercial-route rate isolation, and per-run `pricing_snapshot_json` snapshots. |
| `quotas.py` | Live quota and balance polling for CLI subscriptions and API accounts. |
| `security.py` | Generates the local token (`hub.token`, `0600`), validates roster guardrails (including `max_daily_paid_api_usd` and `retired_models`) and provider URLs/env vars, and filters child environments. |
| `api.py` | Serves the compiled dashboard, REST API (including `GET /api/lessons/search`) and SSE stream on `127.0.0.1:4310` by default. Checks `X-Kadvora-Token` and issues short-lived stream tickets. |
| `mcp_server.py` | Model Context Protocol (`stdio`) server exposing quota-aware provider discovery, `search_lessons`, delegation, inbox messaging, shared agreements board, Kanban management, failure resolution, and external run visibility. |
| `cli.py` & `server_ctl.py` | Typer CLI (`pm`, including `pm lessons search` and `pm server daemon`) and idempotent background/`systemd --user` server lifecycle (`start`, `stop`, `restart`, `status`, `logs`, `daemon`). |
| `sync.py` | Updates managed instruction blocks and skill links. Attempts MCP registration for installed Antigravity and an existing OpenCode config. [Codex and Claude Code use manual registration](README.md#connect-your-coding-tools). |

### Frontend (`frontend/src/`)

| Module | Responsibility |
| --- | --- |
| `App.tsx` & `api.ts` | Keeps the authenticated SSE connection at the application level. Selects the in-memory demo backend when built with `VITE_DEMO_MODE=true` or opened with `?demo=1`. |
| `officeLayout.ts` | Pure, unit-tested 8-room floor planner (`Director's Office`, `Meetings`, `Security · SOC`, `Accounting`, `Development`, `QA & Releases`, `HR`, `Café`), strict department routing, sticky seat allocation, and collision-free corridor pathfinding. |
| `officeData.ts` | Deterministic role-based 16-bit character appearance generator (7 outfits, 6 hairstyles, 5 skin tones, 7 accessories), day/dawn/dusk/night phase resolver, and normalized cache-hit formatting. |
| `components/OfficePixelArt.tsx` & `Office2D.tsx` | 16-bit SVG studio canvas with animated characters, scale-locked SVG room plaques, real-time meeting wall clock, adaptive day/night windows, warm lamps, and roaming interactive office cat (*Mishi*). |
| `components/MissionControl.tsx` & `RunInspectorDrawer.tsx` | Dynamic Kanban & mission-tree views, failure triage/retry/resolve flows, live log stream, Diff Gate & Merge approval drawer, and session resume controls. |
| `components/SettingsModal.tsx` | Fixed-height multi-tab project & system settings (`Projects`, `Guardrails`, `System`), including Hub-and-Spoke concurrency limits, Double Paid-API Spend Protection toggle + daily USD hard cap, lighting mode, and EN/ES switcher. |
| `components/CostsView.tsx`, `WeeklyEfficiencyPanel.tsx`, `RosterView.tsx`, `LessonsView.tsx` | Live quota gauges, week-over-week (`7d vs 7d`) 5-metric efficiency & quality scorecard (also embedded in the 2D Office Accounting popup), live 24h catalog & AA index table, multi-API provider configuration, and reusable project/global lessons library. |
| `demoBackend.ts` | Zero-backend in-memory simulator powering the static GitHub Pages Interactive Demo with realistic fictional projects and parity guardrail defaults. |

## Failure Lifecycle, Hub-and-Spoke & Anti-Double-Execution

1. **Strict Hub-and-Spoke (`max_depth = 1`):** Delegated workers are terminal nodes. Worker-initiated `pm delegate` and `pm resume` calls are rejected by `runner.py`, and Codex workers execute with `--disable multi_agent --disable multi_agent_v2` (plus `--no-subagents` on fresh `codex exec` runs).
2. **Provider-Aware Read-Only Guardrails:** CLI drivers inject a headless guardrail automatically whenever `isolation == "readonly"` or `mode == "plan"` (allowing local read-only file inspection inside Codex `--sandbox read-only` while denying shell/MCP side effects).
3. **Automatic Failure Triage:** When a run fails (timeout, inactivity stall, rate limit, crash), `runner.py` classifies the root cause, stores structured triage metadata, and posts a `blocker` notice to the Director's inbox.
4. **Lineage & Auto-Resolution (`--supersedes`):** Retrying a failed or stuck run links `supersedes_run_id` / `superseded_by_run_id`, terminates any still-active predecessor via atomic `claim_run_kill`, vacates its 2D office seat immediately, and marks it `superseded` once the substitute finishes in `done`.
5. **No Work-on-Top-of-Work:** Duplicate active runs (`same project + role + normalized title`) and concurrent `inplace` edits are rejected; late-finishing killed/superseded workers cannot overwrite terminal status; resuming or merging a superseded/dismissed/already-merged run is blocked in both backend and UI.

## Storage & Runtime Files (Outside Git)

Projects share one local hub by default. Set `KADVORA_PM_CONFIG_DIR` and `KADVORA_PM_DATA_DIR` in the launching environment to override these directories.

- **Config & model catalog:** `~/.config/kadvora-pm/roster.yaml`
- **Private API keys (`chmod 600`):** `~/.config/kadvora-pm/.env`
- **Database, 24h model catalog, auth token & logs:** `~/.local/share/kadvora-pm/hub.db`, `model_catalog.json`, `hub.token`, `hub.log`

Git worktrees live under each project's `.pm-worktrees/`. PM also reads a local `.env` in the PM checkout as a fallback. Keep credentials in the user config directory and out of version control.
