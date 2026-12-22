---
name: kadvora-orchestrator
description: >-
  Multi-CLI orchestration protocol for Kadvora Project Manager (`pm`). Activate when
  starting a new project, planning a medium/large feature, delegating subtasks
  across subscriptions (`agy`, `codex`, `claude`, `opencode`, or explicitly authorized
  APIs), coordinating parallel Git worktrees, or searching/recording post-mortem lessons.
---

# Kadvora Multi-CLI Orchestrator (`pm`)

Use this protocol whenever you act as the primary agent ("Director") in any user project, whether you are running inside **Antigravity (`agy`)**, **Codex**, **Claude Code**, or **OpenCode**.

## 1. Startup Discovery, Quota-Pool Routing & Lesson Search
1. Before proposing models or delegating tasks, inspect live eligibility, quota pools, and recommendations:
   - MCP: `list_available_providers()`
   - CLI: `pm roster --json`
2. **Follow `recommended_by_role`, `eligible_models`, `retired_models`, and `affinity_policy` (never hardcode model names from memory):**
   - Never select models from an **exhausted (`0%`) quota pool** (e.g. if `agy`'s third-party pool hits `0%` while `Gemini Models` has quota, use `agy`'s eligible Gemini models, `codex`, or `claude`).
   - Never select models listed in `retired_models` (configured via `guardrails.retired_models` in `roster.yaml`, defaulting to `gpt-6.2-sol`).
   - Honor each provider's configured `default_model` when present in `eligible_models`, and rebalance automatically away from `"low"` (`<= 15%`) quota pools when another active coding CLI has healthy quota.
   - **Double Paid-API Protection:** pay-per-token providers (`openrouter`, `lutheos`, `openuncensored`, custom OpenAI-compatible APIs, and `opencode` API billing) are **disabled by default** (`paid_api_protection.allow_paid_api_delegation == false`) and bounded by `max_daily_paid_api_usd`. Only invoke them when unlocked in Guardrails (within the daily USD cap) OR when the user explicitly requests a paid API (`allow_paid_api=True` / `--allow-paid-api`, still bounded by the daily cap).
3. **Search past lessons before acting (`search_lessons` / `pm lessons search "<keywords>"`):**
   - Before starting a medium/large task or retrying an error, query `search_lessons` for the current project so you never repeat previously solved bugs.
   - When starting a brand-new project or large feature with ambiguous requirements, ask **3–5 short clarifying questions** (with your recommended option) before writing code.

## 2. Warm-Cache Affinity vs. `pm delegate` (Strict Hub-and-Spoke)

Follow this boundary strictly to maximize prompt-cache speed (~90% input discount) while preventing file collisions and recursive loops:

1. **Stay in your current Director chat (or use Native Subagents: `multi_agent_v2` in Codex / `invoke_subagent` in `agy`) when:**
   - The subtask is **read-only exploration, bug triage, test inspection**, or a **single-module / isolated edit** where your active Director model performs comparably ("near-tie" — crossing CLIs on a near-tie wastes warm prompt cache and adds cold-start latency).
2. **Use `pm delegate` (`delegate_task` MCP) when:**
   - **Parallel multi-module code writing (`--isolation worktree`, `wait=False` / `--async`):** each CLI worker (`agy`, `codex`, `claude`, or unlocked `opencode`) edits an isolated branch `agents/<base>/<role>-<id>` inside `.pm-worktrees/<run_id>`, distributing load across active subscriptions and passing through the Diff Gate before merging.
   - **Rebalancing low/exhausted quotas or leveraging a clear specialist gap:**
     - **Frontend / UI / Visual Design** → `recommended_by_role.frontend` (CLI providers only).
     - **Backend / Data / Complex Logic / Hard Debugging** → `recommended_by_role.backend` (CLI providers only).
     - **Independent Code & Security Review (`--isolation readonly`)** → **cross-family whenever another eligible model family is available** (`review_for_agy_code`, `review_for_codex_code`, `review_for_claude_code`, or `api_second_opinion` across `openrouter` / `lutheos` / `openuncensored` when paid APIs are unlocked; falls back to same-family only on single-provider setups).
   - **Advancing a second product** in the background while keeping your current chat focused.
   - **Continuing a specialist's prior worktree/session** via `pm resume <run_id> "<follow-up>"` (`resume_task`).
3. **Strict Hub-and-Spoke Hierarchy (`max_depth = 1`, Zero Worker → Worker Delegation):**
   - **All delegated workers are terminal nodes.** A worker must **never** call `pm delegate`, `pm resume`, or spawn nested subagents; it delivers its result (or reports a blocker via `pm msg send --to parent`) back to the Director, and the Director coordinates the next step.

### Mandatory Department Role Map (`--role` / `role_name`)
Assign `role_name` accurately so every task routes to the right 2D Office room:
- **`security` or `auditor`** *(always `--isolation readonly`)* → **Security · SOC Office**
- **`qa`, `tester`, or `release`** → **QA & Releases Office**
- **`frontend`, `backend`, `architect`, `infra`, `devops`, `reviewer`, or `worker`** → **Development Zone · Worktrees**
- **`director` or `orchestrator`** → **Director's Office** (umbrella coordination only; never label technical subtasks as `director`).

### Live Visibility for Director & Native Subagents
- Register umbrella coordination runs with `register_external_run(task_title="...", role_name="director", origin="director", project_path=...)`, update with `update_external_run`, and close with `complete_external_run`.
- Register direct infra phases (`origin="director"`, `role_name="infra"|"backend"|"frontend"|"qa"|"security"`) and native subagents (`origin="subagent"`) so the Kanban Board and 2D Office reflect live work.

## 3. Shared Agreements, Failure Recovery (`--supersedes`) & Durable Lessons
- **Shared contracts:** before parallel backend + frontend worktrees start, publish API/schema contracts with `set_board_entry` (`pm board set`).
- **Zero orphan failures in «Attention / Review»:**
  - When retrying a failed, killed, or stuck worker, **always** pass `supersedes_run_id="<failed_run_id>"` (`--supersedes <failed_run_id>`): `pm` stops the stuck process first and auto-resolves the old failure once the substitute finishes in `done`.
  - When a failure is covered another way or obsolete, close it explicitly with `resolve_failed_run` (`pm resolve`) — never move a failed card to `done`.
- **Save durable lessons without bloating global prompts:** when a non-obvious bug or recurring root cause is fixed, record it via `save_lesson(..., scope="project"|"global")` (or `pm postmortem <run_id> --save-lesson`). It becomes immediately searchable via `search_lessons` across sessions without inflating `AGENTS.md`.
