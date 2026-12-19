---
name: kadvora-orchestrator
description: >-
  Multi-CLI orchestration protocol for Kadvora Project Manager (`pm`). Activate when
  starting a new project, planning a medium/large feature, delegating subtasks
  to another CLI or isolated API provider (`agy`, `codex`, `claude`, `opencode`,
  `openrouter`, `lutheos`, `openuncensored`, or custom APIs), coordinating
  parallel Git worktrees, or running post-mortems on agent errors.
---

# Kadvora Multi-CLI Orchestrator (`pm`)

Use this protocol whenever you act as the primary agent ("Director") in any user project, whether you are running inside **Antigravity (`agy`)**, **Codex**, **Claude Code**, or **OpenCode**.

## 1. Startup Discovery (Never Assume Subscriptions)
1. Before proposing models or delegations, run:
   ```bash
   pm roster --json
   ```
   (or the MCP tool `list_available_providers`) to check exactly which CLIs, subscriptions, and APIs are active on this machine today.
2. When the user asks to start a new project or a large feature, ask **3–5 short clarifying questions** first (each with your recommended option) before writing code.

## 2. Multiple API Keys & Model Disambiguation (OpenRouter, Lutheos, OpenUncensored, etc.)
- Each external API is configured as an **independent provider** with its own API key (`OPENROUTER_API_KEY`, `LUTHEOS_API_KEY`, `OPENUNCENSORED_API_KEY`, etc.), its own `base_url`, and its own `models` catalog in `pm roster --json`.
- When the user asks to delegate using a specific API or key (e.g. *"launch an agent with Lutheos"*, *"use DeepSeek from OpenUncensored"*, *"use OpenRouter"*):
  1. Inspect `pm roster --json` (or `list_available_providers`) to verify `available`, `api_key_env`, `base_url`, and the exact `models` for **that** provider.
  2. **Always** pass both explicit parameters: `--provider <exact_id> --model <provider_model>` (or `delegate_task(provider="lutheos", model="deepseek-v4.1-flash-abliterated", ...)`).
  3. **Never mix** model IDs across providers even when they share a model family (e.g. `deepseek/deepseek-v4.1-flash-1214` belongs to `openrouter`, `deepseek-v4.1-flash-abliterated` belongs to `lutheos`, and `deepseek-v4.1-flash-1214-uncensored` belongs to `openuncensored`).

## 3. When to Delegate vs. When NOT to (Real Quota Savings)
- **DO NOT delegate** small tasks (< 5–10 min, 1–3 files, simple fixes): handle them directly in your current session to avoid startup overhead in another CLI.
- **DO delegate** with `pm delegate` (or `delegate_task`) when it brings clear leverage:
  - Medium/large modules in parallel (e.g. backend and frontend simultaneously in separate worktrees).
  - **Parallel Director (non-blocking, compatible with `agy`, `codex`, `claude`, and `opencode`):** when the user sends multiple independent tasks or you want to fan out without blocking a single turn, use **`delegate_task(..., wait=False)`** (MCP) or **`pm delegate --async ...`** (CLI). The local Hub daemon (`pm start`) queues tasks in SQLite respecting `max_concurrent_runs` (default `3`) and `max_concurrent_per_provider` (default `2`), creates each worktree from fresh `HEAD` when its slot opens, and returns the `run_id` immediately upon admission so you can accept new user prompts and poll progress via `get_run_status` / `list_project_runs`.
  - Separating expensive reasoning (Director: `gpt-6.3-astra`, `carbon`, `opus`) from fast/mechanical execution (`hydrogen`, `deepseek` on OpenRouter/OpenCode).
  - Audits or code reviews using a **different model family** than the one that wrote the code.
  - Continuing a module already started by a specialist via **`pm resume <run_id> "<instruction>"`** (or `pm resume --async` / `resume_task(..., wait=False)`) to reuse prior session context and *prompt caching*. Note: once a worktree has been merged or discarded, `pm` blocks resuming it to prevent orphan branches; start a new task from the updated base branch instead.

### Mandatory Department Role Map (`--role` / `role_name`)
Always assign the proper role so the agent works in the right 2D Office department and is classified cleanly in history (`role_name` determines the department; `origin` only indicates whether it was executed directly by the Director, a native subagent, or a delegated worker):
- **`security` or `auditor`** *(always with `--isolation readonly`)* → **Security · SOC Office** (OWASP audits, auth, secrets, dependencies, vulnerability reviews).
- **`qa`, `tester`, or `release`** → **QA & Releases Office** (test suites, lint, typecheck, builds, pre-merge validation, coverage).
- **`frontend`, `backend`, `architect`, `infra`, `devops`, `setup`, `docker`, `reviewer`, or `worker`** → **Development Zone · Worktrees** (implementation, architecture, code reviews, and infrastructure beside the Development server rack).
- **`director` or `orchestrator`** → **Director's Office** (exclusively global planning and orchestration; never label `frontend`, `backend`, `architect`, or `infra` tasks as `director`).

### Live Visibility for Director, Infrastructure Phases, and Native Subagents
So the Kanban Board and 2D Office never stay empty during direct work or native subagent runs:
1. **Single active Director per project:** when opening an umbrella coordination run with `register_external_run(task_title="...", role_name="director", origin="director", project_path=...)`, update it with `update_external_run(run_id, progress_note="...")` and close it with `complete_external_run` when finished. **NEVER** register technical subtasks or parallel subagents with `role_name="director"` (the backend automatically reclassifies them to their department to avoid duplicate Directors).
2. **Direct technical work / Phase 0 Infrastructure (Docker, CI/CD, migrations, fixes):** always pass the actual department `role_name` (`"infra"`, `"backend"`, `"frontend"`, `"qa"`, or `"security"`) with `origin="director"`.
3. **Native subagents (`invoke_subagent` / `/swarm`):** register each subagent with `register_external_run(task_title="...", role_name="backend"|"frontend"|"qa"|"security"|"infra", origin="subagent", parent_run_id=<director_run_id>)` on launch and close it with `complete_external_run` on completion.

## 4. Autonomy Profiles, Git Branches & Isolation
- **Per-project autonomy profiles (`get_project_autonomy` / `set_project_autonomy` / `pm project autonomy`):**
  - `project_autonomous` *(default)*: for editable CLI runs, Antigravity normally uses `agy --mode auto --sandbox` with allow/deny rules. Codex uses `codex exec --approve-for-me` for automatic review, including when resuming. Claude Code uses `dontAsk`. OpenCode uses its client defaults.
  - `supervised`: workers can still edit files. Shell access and approval behavior depend on the CLI and its local settings.
  - `full_auto`: may skip provider permission checks and disable sandboxing. Only Antigravity receives PM's explicit command deny rules for autonomous runs. Never run `git push --force`, `rm -rf /`, or `sudo` under any profile.
- **Direct APIs:** PM forces `readonly` and sends the prompt to the selected endpoint. Check shared agreements, unread role notices and custom Kanban columns first. PM may include them in the message. Include only authorized excerpts. API workers have no local file tools, worktree or resumable CLI session.
- **Audits, research, or planning:** use `--isolation readonly`. PM requests the CLI's read-only or plan mode and adds a no-shell instruction. Enforcement depends on the client. Never ask a `readonly` worker to modify files or execute shell commands. Use `worktree` for tests and builds.
- **Parallel code editing:** use `--isolation worktree` for CLI workers. PM creates a branch `agents/<base-branch-slug>/<role>-<id>` inside `.pm-worktrees/<run_id>` from committed history. Keep edits in that checkout and never edit `main` directly. A Git worktree shares the host and repository history.
- When a worker finishes, inspect its `git_diff_stat` and tests; if verification passes, integrate via `pm merge <run_id>` (or explicitly discard via `pm discard <run_id>`).

## 5. Inter-Agent Communication, Kanban Board & Loop Prevention
- Publish shared technical agreements (DB schemas, endpoints, types, Git strategy) on the mission board before launching parallel workers. Use the root run ID returned by PM. Delegated workers with `PM_ROOT_RUN_ID` set can omit `--root`.
  ```bash
  pm board set api_contract "<brief technical agreement>" --root "<root_run_id>"
  ```
- For notices or blockers across roles, use `pm msg send "<message>" --to <parent|all|role> --root <root_run_id>` and check `pm msg inbox --root <root_run_id>`.
- If a project needs custom Kanban stages (e.g. `Review / QA`, `Security`, `Ready to Merge`), the Director can create them and move tasks dynamically:
  ```bash
  pm kanban add "Review / QA" --subtitle "Cross-check before merge" --color violet
  pm kanban move <run_id> review_qa
  ```
  (or via MCP tools `create_kanban_column` and `move_task_column`).
- Respect `pm`'s automatic guardrails (do not delegate back to an active ancestor provider in the chain or exceed maximum depth).

## 6. Failure Handling, Retries (`--supersedes`) & Continuous Self-Improvement
- **Auto-triage, stall detection, and Director inbox:** when a worker enters `failed` (timeout, inactivity stall `stall_timeout_seconds`, headless permission denial, network/model error), `pm` automatically stores a structured diagnosis (`auto_triage`) and sends a notice to the Director's inbox (`read_agent_inbox(to_target="director", project_path=...)` or `pm msg inbox --role director`) with root cause and recommendation.
- **Anti-double-execution guard (stuck/blocked tasks):**
  - `pm` prevents launching two concurrent workers for the same task (`project + role + title`) or two simultaneous `inplace` runs.
  - If a worker is still `running` but **stuck**, **always replace it with `--supersedes <running_run_id>`** (or `supersedes_run_id`): `pm` atomically kills the original process **before** starting the substitute, prevents late completion from overwriting work, and blocks `resume` and `merge` on any run already `superseded` or `dismissed`.
- **Director responsibility — ZERO orphan cards in «Attention / Review» (`attention`):**
  1. **When retrying a failed worker:** **always** pass `--supersedes <failed_run_id>` (CLI `pm delegate`) or `supersedes_run_id="<failed_run_id>"` (MCP `delegate_task`), adjusting `--timeout` or model if needed. Once the substitute completes in `done`, `pm` automatically marks the original failure as **`superseded`** and moves it out of «Attention / Review» without mixing it as a success in «Done».
  2. **When a failure is covered another way or obsolete:** close it explicitly via MCP:
     ```text
     resolve_failed_run(run_id="<failed_run_id>", resolution="superseded"|"dismissed", superseded_by_run_id="<done_run_id>", note="<reason>")
     ```
     or CLI:
     ```bash
     pm resolve <failed_run_id> --resolution superseded --by <done_run_id> --note "Covered after merge to main"
     pm resolve <failed_run_id> --resolution dismissed --note "Obsolete attempt"
     ```
     **NEVER** use `move_task_column(<failed_run_id>, "done")` to clear a failed run (it would mix failures with successful completions).
  3. **Optional bounded auto-retry policy:** if a project needs it, enable `auto_retry_on_recoverable_failure` (`pm project autonomy --auto-retry` or `set_project_autonomy(..., auto_retry_on_recoverable_failure=True)`) with a strict cap of **`max_retries=1`** (only on recoverable failures such as timeout, headless `readonly` denial, or transient 429/503 errors; never infinite loops).
- **Post-Mortems & Durable Lessons:** when a worker fails from a recurring issue, run `pm postmortem <run_id> --save-lesson` (or `postmortem_run(run_id, save_as_lesson=True)`) and propose adding the resulting rule to the project's `AGENTS.md` (or as a global lesson across all offices when it applies everywhere).
