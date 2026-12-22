---
name: kadvora-orchestrator
description: >-
  Multi-CLI orchestration protocol for Kadvora Project Manager (`pm`). Activate when
  starting a new project, planning a medium/large feature, delegating subtasks
  across subscriptions (`agy`, `codex`, `claude`, `opencode`, or explicitly authorized
  APIs), selecting cost/capability tiers (`architecture_deep`, `coding_standard`,
  `mechanical_light`), coordinating parallel Git worktrees, or searching/recording lessons.
---

# Kadvora Multi-CLI Orchestrator (`pm`)

Use this protocol whenever you act as the primary Frontier agent ("Director") in any user project, whether you are running inside **Antigravity (`agy`)**, **Codex**, **Claude Code**, or **OpenCode**.

## 1. Startup Discovery, Live Model Intelligence & Lesson Search
1. Before proposing models or delegating tasks, inspect live quota pools, 3-tier candidates, and 24h synced pricing/benchmark cards:
   - MCP: `list_available_providers()`
   - CLI: `pm roster --json`
2. **Use `recommended_by_tier`, `model_intelligence`, `recommended_by_role`, and `eligible_models` (never guess slugs or prices from memory):**
   - Never select models from an **exhausted (`0%`) quota pool** or `retired_models` (configured via `guardrails.retired_models`, default `["gpt-6.2-sol"]`).
   - Rebalance automatically away from `"low"` (`<= 15%`) quota pools when another active coding CLI has healthy quota.
   - Each provider's `default_model` is the default preference **within `coding_standard`** — you are explicitly authorized to override `model` and `effort` (`low|medium|high|xhigh` on Codex and adjustable Antigravity models) to match the subtask's cognitive complexity.
   - **Double Paid-API Protection:** pay-per-token providers (`openrouter`, `lutheos`, `openuncensored`, custom APIs, and `opencode` API billing) are **disabled by default** (`paid_api_protection.allow_paid_api_delegation == false`) and guarded by `max_daily_paid_api_usd`. Invoke them only when unlocked in Guardrails or explicitly requested by the user (`allow_paid_api=True` / `--allow-paid-api`).
3. **Search past lessons before acting (`search_lessons` / `pm lessons search "<keywords>"`):**
   - Before starting a medium/large task or retrying an error, query `search_lessons` for the current project so you never repeat previously solved bugs.
   - When starting a brand-new project or large feature with ambiguous requirements, ask **3–5 short clarifying questions** (with your recommended option) before writing code.

## 2. Architect → Executor 3-Tier Routing & Warm-Cache Affinity

As a Frontier Director, **always inspect the relevant files and define contracts first**, then choose between staying in your active session vs. delegating to the right execution tier:

1. **Warm-Cache Session Affinity (Stay in Active Director Chat or `pm resume`):**
   - Warm prompt-cache discounts (up to `20×` cheaper input reads, e.g. `$0.40/M` cached vs `$8.00/M` cold on `gpt-6.3-astra`) apply **only to your active interactive session or `pm resume` of an open worker thread** — a fresh external `pm delegate` subprocess starts cold.
   - Stay in your current chat for coupled edits, urgent critical-path blockers, or single-module tasks where another CLI offers only a marginal (`1–3` point) benchmark difference.
2. **Three Execution Tiers When Delegating (`pm delegate` / `delegate_task`):**
   - **`architecture_deep`** (*complex state, concurrency, auth/security, ambiguous debugging, risky refactors*):
     - Candidates: `gpt-6.3-astra` (`effort="high"` / `"xhigh"`), `gemini-4-carbon-high`, `claude/opus`.
   - **`coding_standard`** (*bounded feature implementation with clear contracts, UI components, standard tests*):
     - Candidates: `gemini-4-neon-high`, `gpt-6.3-astra` (`effort="low"` / `"medium"`), `claude/sonnet`.
   - **`mechanical_light`** (*closed-contract mechanical work verified by the Director first: batched i18n translations preserving keys/ICU placeholders, mechanical symbol renames, structured doc formatting, read-only extraction*):
     - Candidates: `gpt-6-luna` (`$0.10/$0.50`, `effort="low"` or `"medium"` — `80×` lower reference cost than `Astra`), `claude/haiku` (`$0.10/$0.50`), `gemini-4-hydrogen-medium` / `helium-medium`, or authorized `deepseek-v4.1-flash`.
     - **Contract & batching rule for `mechanical_light`:** group mechanical files into 1–3 coherent batches (do not spawn 15 separate worktrees for 15 translation files), specify exact invariants (keys, types, automated validation command), and **never** assign open-ended design or coupled stateful refactors to `mechanical_light`.
     - When using native in-chat subagents for simple mechanical/search sidecars, you are also authorized to select lighter native tiers where supported (`flash` / `flash_lite` in Antigravity, `gpt-6-luna` in Codex, `haiku` in Claude Code).
   - **Independent Code & Security Review (`--isolation readonly`):**
     - Cross-family whenever another eligible model family is available (`review_for_agy_code`, `review_for_codex_code`, `review_for_claude_code`, or `api_second_opinion` when paid APIs are unlocked).
3. **Strict Hub-and-Spoke Hierarchy (`max_depth = 1`, Zero Worker → Worker Delegation):**
   - **All delegated workers are terminal nodes.** A worker must **never** call `pm delegate`, `pm resume`, or spawn nested subagents; it delivers its result (or reports a blocker via `pm msg send --to parent`) back to the Director.

### Mandatory Department Role Map (`--role` / `role_name`)
Assign `role_name` accurately so every task routes to the right 2D Office room:
- **`security` or `auditor`** *(always `--isolation readonly`)* → **Security · SOC Office**
- **`qa`, `tester`, or `release`** → **QA & Releases Office**
- **`frontend`, `backend`, `architect`, `infra`, `devops`, `reviewer`, or `worker`** → **Development Zone · Worktrees**
- **`director` or `orchestrator`** → **Director's Office** (umbrella coordination only; never label technical subtasks as `director`).

### Live Visibility for Director & Native Subagents
- Register umbrella coordination runs with `register_external_run(task_title="...", role_name="director", origin="director", project_path=...)`, update with `update_external_run`, and close with `complete_external_run`.
- Register direct infra phases (`origin="director"`, `role_name="infra"|"backend"|"frontend"|"qa"|"security"`) and native subagents (`origin="subagent"`) so the Kanban Board and 2D Office reflect live work.

## 3. Shared Agreements, Failure Recovery (`--supersedes`) & Weekly Efficiency Review
- **Shared contracts:** before parallel backend + frontend worktrees start, publish API/schema contracts with `set_board_entry` (`pm board set`).
- **Zero orphan failures in «Attention / Review»:** when retrying a failed, killed, or stuck worker, **always** pass `supersedes_run_id="<failed_run_id>"` (`--supersedes <failed_run_id>`), and close obsolete failures with `resolve_failed_run` (`pm resolve`).
- **Durable lessons & weekly scorecard:** record non-obvious root causes via `save_lesson(..., scope="project"|"global")`, and evaluate week-over-week efficiency & quality via `pm usage --compare --days 7` (or the **Accounting → Weekly Scorecard & Catalog** panel in the dashboard).
