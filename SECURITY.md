# Security Policy

Kadvora Project Manager (`pm`) runs the dashboard and job coordinator on your workstation. Use a trusted machine and treat each connected CLI, MCP client and API endpoint as a party that can receive project data.

## Supported Versions

| Component | Supported Versions | Runtime |
| --- | --- | --- |
| Backend, CLI and MCP server | `0.1.x` (`main`) | Linux or WSL2, Python 3.14 with uv |
| Dashboard and static demo | `0.1.x` (`main`) | React 19, Node.js 22 in CI and 26 for local development |

See [runtime support](CONTRIBUTING.md#runtime-support) for the distinction between package metadata and tested versions.

## Local access and data

- Keep the dashboard on the default `127.0.0.1:4310` interface. Anyone able to load the local dashboard can act through it. Avoid public tunnels, port forwarding and shared access.
- The dashboard sends `X-Kadvora-Token` on protected API requests. The health endpoint is public. The event stream also accepts short-lived tickets. Treat tokens, tickets and stream URLs as private.
- By default, PM stores its generated token in `~/.local/share/kadvora-pm/hub.token` with mode `0600`. Keep provider keys in `~/.config/kadvora-pm/.env` with the same permissions. PM filters known credentials from child environments, passes provider-specific keys only to their matching API driver, and keeps Hub-only enrichment keys (such as `ARTIFICIAL_ANALYSIS_API_KEY`, queried against the Free Tier `/api/v2/language/models/free` endpoint by default) strictly isolated inside the Hub process (excluded from global `os.environ` and listed in `FORBIDDEN_ENV_EXACT`).
- Prompts, results, commands and diffs can contain sensitive content. Review the local database, logs, screenshots and diagnostic output before sharing them. Redact secrets and personal information.
- Register the stdio server only with clients you trust. Its tools can delegate work, update project state and consume provider quota. Review the changes proposed by `pm sync --dry-run` and the [sync notes](README.md#connect-your-coding-tools) before changing user-level configuration.

## Provider permissions

Choose **where work runs** with `--isolation`. A `worktree` gives a CLI worker a separate checkout and branch. It shares Git history and runs on the same host. An `inplace` worker uses your current checkout. Review diffs and warnings before merging or discarding work.

Choose **how a CLI handles approvals** with `--autonomy`. For `readonly` or `--mode plan`, PM enforces terminal-worker restrictions (blocking file writes and nested subagents) and requests the provider's planning or read-only sandbox. These settings take priority over write profiles. Actual tool access depends on the installed client, its configuration and host permissions.

The table describes what [PM's drivers](backend/src/kadvora_pm/drivers/) request with their default sandbox settings. Each column after the first two describes an editable run.

| Provider | Read-only or plan | `supervised` | `project_autonomous` (default) | `full_auto` |
| --- | --- | --- | --- | --- |
| Antigravity | Plan with shell and MCP tools denied | Sandbox with MCP tools denied | Sandbox with shell commands allowed except configured denials, MCP tools denied | Skip permission prompts and pass command deny rules |
| Codex | Read-only sandbox (`--sandbox read-only`, `--disable multi_agent_v2`, read-only local inspection only; optional allowlisted `-c model_reasoning_effort="<low\|medium\|high\|xhigh>"`) | Workspace-write sandbox (subagents disabled) | Automatic approval review via `--approve-for-me` (subagents disabled) | Bypass approvals and sandbox (subagents disabled) |
| Claude Code | Plan | `acceptEdits` | `dontAsk` | Skip permission checks |
| OpenCode | Plan agent | Client defaults | Client defaults | Client defaults |

Use the least access the task needs. Only Antigravity receives PM's explicit command deny rules for autonomous runs. A supervised worker can still edit files. **Avoid `full_auto` for untrusted code or prompts.** Use a separate, restricted environment when you need stronger isolation from the host.

Direct API drivers always use `readonly`. They send the combined prompt to the selected endpoint without a local worktree or shell. PM can include mission and run identifiers, the role, up to eight shared agreements, up to ten unread notices for that role and up to eight custom project columns with their descriptions. Review this content before delegating, including on retries. Share only the excerpts the provider needs.

## Spend guardrails, hub-and-spoke isolation, and retired models

- **Double paid-API spend protection:** Providers billed per token (`billing: "api"`, including `openrouter`, `lutheos`, `openuncensored`, custom OpenAI-compatible endpoints, and `opencode` API runs) are **disabled by default** (`guardrails.allow_paid_api_delegation: false`). Even when enabled in **Settings → Guardrails** (or explicitly authorized for a single run via `--allow-paid-api` / `allow_paid_api=True`), PM enforces `guardrails.max_daily_paid_api_usd` (default `$2.00` UTC/day) both at admission and again before launching queued tasks. Keep `max_daily_paid_api_usd` conservative; concurrent requests already in flight can still report final usage slightly above the threshold.
- **Terminal workers (`max_depth: 1`):** Delegated workers (`origin == "delegated"`) cannot invoke `pm delegate` or `pm resume` to spawn nested workers, preventing runaway delegation loops.
- **Configurable retired models (`guardrails.retired_models`):** Token-inefficient models (default `["gpt-6.2-sol"]`) are excluded from recommendations and rejected at dispatch. Setting `retired_models: []` in `~/.config/kadvora-pm/roster.yaml` explicitly re-enables all models; review historical token burn in **Costs → By Model** before clearing that list.

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Use [GitHub private vulnerability reporting](https://github.com/kadvora/kadvora-project-manager/security/advisories/new) to contact the maintainers. If the private form is unavailable, you can ask for a private contact channel in a public issue. Keep all details of the suspected vulnerability out of that request.

Include the affected component and version or commit, steps to reproduce the issue with fictional data, and the impact you observed. Remove credentials, private paths and customer information from any supporting material.

### Response and coordination

Maintainers review reports as availability permits. There are no guaranteed response or resolution times. We prioritize reports by impact and coordinate fixes and disclosure with the reporter through the private channel.

## Scope

- **In scope:** Local API authentication / CSRF / CORS bypasses, shell or argument injection in CLI drivers, path traversal in worktree/file operations, MCP privilege escalation by child workers, XSS/CSP issues in the web dashboard, and accidental secret exposure in logs or SQLite.
- **Out of scope:** Vulnerabilities inside third-party AI CLIs (`agy`, `codex`, `claude`, `opencode`) or upstream LLM API providers themselves.
