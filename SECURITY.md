# Security Policy

Kadvora Project Manager (`pm`) is a local-first AI agent orchestrator designed to run strictly on your workstation (`127.0.0.1`) while keeping credentials, project repositories, and provider sessions isolated.

## Supported Versions

| Component | Supported Versions | Runtime |
| --- | --- | --- |
| `kadvora-pm` Backend, CLI & MCP Server | `0.1.x` (`main`) | Python `3.14` (`uv`) |
| `kadvora-pm-frontend` Web Dashboard & Live Demo | `0.1.x` (`main`) | Node.js `22+`, React `19` |

## Security Architecture & Guarantees

- **Localhost-Only Binding & Token Auth:** The web dashboard and REST API bind strictly to `127.0.0.1:4310`, require an auto-generated per-user token (`X-Kadvora-Token` from `~/.local/share/kadvora-pm/hub.token`, `chmod 600`), and issue short-lived single-use tickets for SSE streams.
- **Credentials Never Touch Your Repositories:** API keys live outside any Git workspace in `~/.config/kadvora-pm/.env` (`chmod 600`). Delegated child workers never inherit `KADVORA_PM_TOKEN` and cannot escalate project autonomy via MCP.
- **Git Worktree Isolation:** Code-writing workers (`--isolation worktree`) always branch into `.pm-worktrees/<run-id>` on `agents/<base-branch>/<role>-<id>` sub-branches and never edit `main` directly. Merges and discards create automatic backup Git refs (`refs/kadvora-backup/...`).
- **Read-Only Headless Guardrails:** Read-only audits (`--isolation readonly` / `plan`) automatically enforce non-interactive read-only CLI flags and prepend an explicit no-shell guardrail.
- **Anti-Loop & Anti-Double-Execution:** Strict depth limits, per-tree run caps, stall inactivity watchdogs, atomic SQLite state transitions, and exclusive merge locks prevent runaway loops or concurrent edits overwriting completed work.
- **Hard Command Denylist:** Even in autonomous worktree profiles, irreversible shell commands (`git push --force`, `rm -rf /`, `sudo`, `mkfs`, `dd`) are explicitly denied.

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Please report suspected issues privately through [GitHub Security Advisories](https://github.com/kadvora/kadvora-project-manager/security/advisories/new) with:

- Affected component (`backend`, `drivers`, `mcp_server`, `frontend`, or `cli`) and commit SHA
- Clear reproduction steps or proof of concept
- Assessed security impact

### Response Timeline

- **Acknowledgment:** within 48 hours
- **Triage & severity assessment:** within 5 business days
- **Coordinated fix & disclosure:** prioritized by severity, with expedited fixes for command injection, token bypass, path traversal, or secret leakage issues

## Scope

- **In scope:** Local API authentication / CSRF / CORS bypasses, shell or argument injection in CLI drivers, path traversal in worktree/file operations, MCP privilege escalation by child workers, XSS/CSP issues in the web dashboard, and accidental secret exposure in logs or SQLite.
- **Out of scope:** Vulnerabilities inside third-party AI CLIs (`agy`, `codex`, `claude`, `opencode`) or upstream LLM API providers themselves.
