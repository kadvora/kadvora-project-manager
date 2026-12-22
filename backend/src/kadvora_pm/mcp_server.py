"""MCP stdio server exposing Kadvora Project Manager tools to any MCP-compatible CLI."""

from __future__ import annotations

import asyncio
import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from .catalog import get_catalog_status_summary, refresh_model_catalog
from .config import detect_providers, load_local_env, load_roster
from .db import HubDB
from .routing import build_routing_snapshot
from .runner import (
    DelegateRequest,
    GuardrailError,
    dispatch_async_via_daemon,
    execute_delegation,
    generate_postmortem,
    kill_run,
    resume_async_via_daemon,
)

mcp = MCPServer("kadvora-pm")
load_local_env()


@mcp.tool()
def list_available_providers(probe_versions: bool = False) -> dict[str, Any]:
    """List all configured CLI/API providers, live quota pools, 3-tier recommendations (`architecture_deep`, `coding_standard`, `mechanical_light`), model pricing/benchmark intelligence, warm-cache affinity, and spend protection."""
    roster = load_roster()
    prov_objs = detect_providers(roster=roster, probe_versions=probe_versions)
    routing = build_routing_snapshot(roster=roster, providers=prov_objs)
    return {
        "providers": routing["providers"],
        "recommended_by_role": routing["recommended_by_role"],
        "recommended_by_tier": routing["recommended_by_tier"],
        "model_intelligence": routing["model_intelligence"],
        "catalog_status": routing["catalog_status"],
        "paid_api_protection": routing["paid_api_protection"],
        "affinity_policy": routing["affinity_policy"],
        "retired_models": routing["retired_models"],
        "guardrails": roster.get("guardrails", {}),
    }


@mcp.tool()
def refresh_live_model_catalog(force: bool = True) -> dict[str, Any]:
    """Refresh or inspect the 24h live model pricing & Artificial Analysis v2 benchmark catalog."""
    refresh_model_catalog(force=force)
    roster = load_roster()
    pairs: list[tuple[str, str]] = []
    for p in detect_providers(roster=roster):
        for m in ([p.default_model] if p.default_model else []) + list(p.models or []):
            if m:
                pairs.append((p.id, m))
    return get_catalog_status_summary(roster_models=pairs)


@mcp.tool()
async def delegate_task(
    provider: str,
    task_title: str,
    prompt: str,
    project_path: str = ".",
    model: str | None = None,
    effort: str | None = None,
    isolation: str = "worktree",
    role_name: str = "worker",
    caller_label: str = "MCP Director",
    parent_run_id: str | None = None,
    root_run_id: str | None = None,
    supersedes_run_id: str | None = None,
    timeout_seconds: int | None = None,
    stall_timeout_seconds: int | None = None,
    autonomy_profile: str | None = None,
    auto_retry_on_recoverable_failure: bool | None = None,
    allow_paid_api: bool = False,
    wait: bool = True,
) -> dict[str, Any]:
    """Delegate a task to a specific local CLI or isolated API provider (e.g. agy, codex, claude, opencode, openrouter, lutheos, openuncensored). Always call list_available_providers first and follow its `recommended_by_role` and `eligible_models` (never pick models from exhausted 0% quota pools). Paid API providers (`billing='api'`) are OFF by default; pass `allow_paid_api=True` ONLY when the user explicitly requests a paid API provider. Set role_name accurately so the agent routes to the right office department: 'security'/'auditor' (Security SOC, use isolation='readonly'), 'qa'/'tester'/'release' (QA & Releases), 'frontend'/'backend'/'architect'/'infra'/'devops'/'reviewer'/'worker' (Development), 'director' (Director's Office, orchestration only). Set `wait=False` to enqueue non-blockingly on the local Hub daemon. When retrying a failed, killed, or stuck worker, ALWAYS pass `supersedes_run_id`."""
    req = DelegateRequest(
        provider=provider,
        task_title=task_title,
        prompt=prompt,
        project_path=project_path,
        model=model,
        effort=effort,
        isolation=isolation,
        role_name=role_name,
        caller_label=caller_label,
        parent_run_id=parent_run_id,
        root_run_id=root_run_id,
        supersedes_run_id=supersedes_run_id,
        timeout_seconds=timeout_seconds,
        stall_timeout_seconds=stall_timeout_seconds,
        autonomy_profile=autonomy_profile,
        auto_retry_on_recoverable_failure=auto_retry_on_recoverable_failure,
        allow_paid_api=allow_paid_api,
    )
    if not wait:
        try:
            return await asyncio.to_thread(dispatch_async_via_daemon, req)
        except (GuardrailError, ValueError, RuntimeError) as exc:
            return {"error": str(exc)}
    try:
        run = await execute_delegation(req)
    except (GuardrailError, ValueError, RuntimeError) as exc:
        return {"error": str(exc)}
    return {
        "run_id": run["id"],
        "root_run_id": run["root_run_id"],
        "status": run["status"],
        "provider": run["provider"],
        "model": run["model"],
        "provider_session_id": run.get("provider_session_id"),
        "branch_name": run.get("branch_name"),
        "worktree_path": run.get("worktree_path"),
        "supersedes_run_id": run.get("supersedes_run_id"),
        "superseded_by_run_id": run.get("superseded_by_run_id"),
        "resolution_status": run.get("resolution_status"),
        "input_tokens": run.get("input_tokens", 0),
        "output_tokens": run.get("output_tokens", 0),
        "cost_usd": run.get("cost_usd", 0.0),
        "estimated_equivalent_usd": run.get("estimated_equivalent_usd", 0.0),
        "git_diff_stat": run.get("git_diff_stat", ""),
        "summary": run.get("summary", ""),
        "error_message": run.get("error_message", ""),
        "auto_triage": run.get("auto_triage"),
    }


@mcp.tool()
async def resume_task(
    run_id: str,
    prompt: str,
    project_path: str = ".",
    caller_label: str = "MCP Director",
    wait: bool = True,
) -> dict[str, Any]:
    """Continue a previous delegated agent session by run_id without losing its conversation context. Pass `wait=False` to enqueue asynchronously on the local Hub daemon."""
    if not wait:
        try:
            return await asyncio.to_thread(
                resume_async_via_daemon,
                run_id,
                prompt,
                caller_label=caller_label,
            )
        except (GuardrailError, ValueError, RuntimeError) as exc:
            return {"error": str(exc)}
    db = HubDB()
    prev = db.get_run(run_id)
    if not prev:
        return {"error": f"Run not found: {run_id}"}
    prev_title = str(prev.get("task_title") or "")
    follow_title = (
        prev_title
        if prev_title.startswith(("Continuación:", "Follow-up:"))
        else f"Follow-up: {prev_title}"
    )
    req = DelegateRequest(
        provider=prev["provider"],
        task_title=follow_title,
        prompt=prompt,
        project_path=prev.get("project_root_path") or project_path,
        role_name=prev.get("role_name", "worker"),
        caller_label=caller_label,
        resume_run_id=run_id,
    )
    try:
        run = await execute_delegation(req, db=db)
    except (GuardrailError, ValueError, RuntimeError) as exc:
        return {"error": str(exc)}
    return {
        "run_id": run["id"],
        "resumed_from": run_id,
        "status": run["status"],
        "summary": run.get("summary", ""),
        "git_diff_stat": run.get("git_diff_stat", ""),
        "error_message": run.get("error_message", ""),
    }


def _compact_event_payload(payload: Any) -> Any:
    """Strip oversized tool schemas and truncate bulky fields from MCP event payloads."""
    if not isinstance(payload, dict):
        return payload
    out: dict[str, Any] = {}
    for k, v in payload.items():
        if k == "tools" and isinstance(v, list):
            out["tools_count"] = len(v)
            continue
        if k in {"system_prompt", "raw"} and isinstance(v, str) and len(v) > 300:
            out[k] = v[:300] + "... [truncated]"
            continue
        if isinstance(v, str) and len(v) > 500:
            out[k] = v[:500] + "... [truncated]"
        elif isinstance(v, dict):
            sub: dict[str, Any] = {}
            for sk, sv in list(v.items())[:16]:
                if isinstance(sv, str) and len(sv) > 300:
                    sub[sk] = sv[:300] + "... [truncated]"
                else:
                    sub[sk] = sv
            out[k] = sub
        elif isinstance(v, list) and len(v) > 12:
            out[k] = v[:12]
            out[f"{k}_total"] = len(v)
        else:
            out[k] = v
    return out


def _compact_run_for_list(run: dict[str, Any]) -> dict[str, Any]:
    """Return a token-efficient projection of a run for parallel MCP polling."""
    summary = str(run.get("summary") or "")
    prompt = str(run.get("prompt") or "")
    return {
        "id": run["id"],
        "project_id": run.get("project_id"),
        "project_name": run.get("project_name"),
        "root_run_id": run.get("root_run_id"),
        "parent_run_id": run.get("parent_run_id"),
        "role_name": run.get("role_name"),
        "origin": run.get("origin"),
        "provider": run.get("provider"),
        "model": run.get("model"),
        "isolation": run.get("isolation"),
        "task_title": run.get("task_title"),
        "status": run.get("status"),
        "kanban_column": run.get("kanban_column"),
        "branch_name": run.get("branch_name"),
        "worktree_path": run.get("worktree_path"),
        "provider_session_id": run.get("provider_session_id"),
        "input_tokens": run.get("input_tokens", 0),
        "output_tokens": run.get("output_tokens", 0),
        "cached_tokens": run.get("cached_tokens", 0),
        "cost_usd": run.get("cost_usd", 0.0),
        "estimated_equivalent_usd": run.get("estimated_equivalent_usd", 0.0),
        "duration_ms": run.get("duration_ms", 0),
        "queued_duration_ms": run.get("queued_duration_ms", 0),
        "started_at": run.get("started_at"),
        "execution_started_at": run.get("execution_started_at"),
        "finished_at": run.get("finished_at"),
        "git_diff_stat": run.get("git_diff_stat", ""),
        "error_message": run.get("error_message", ""),
        "supersedes_run_id": run.get("supersedes_run_id"),
        "superseded_by_run_id": run.get("superseded_by_run_id"),
        "resumed_from_run_id": run.get("resumed_from_run_id"),
        "resolution_status": run.get("resolution_status"),
        "merged_at": run.get("merged_at"),
        "prompt_preview": (prompt[:200] + "…") if len(prompt) > 200 else prompt,
        "summary_preview": (summary[:400] + "…") if len(summary) > 400 else summary,
    }


@mcp.tool()
def get_run_status(run_id: str, verbose: bool = False) -> dict[str, Any]:
    """Inspect a run's live status, recent tool calls, tokens, and diff summary. Defaults to compact payloads (`verbose=False`, omitting raw `git_diff`, full `prompt`, and huge `init.tools` arrays); pass `verbose=True` for raw fields."""
    db = HubDB()
    run = db.get_run(run_id)
    if not run:
        return {"error": f"Run not found: {run_id}"}
    events = db.list_events(run_id, limit=40)[-20:]
    if verbose:
        return {"run": run, "recent_events": events}

    compact_run = dict(run)
    raw_diff = str(compact_run.pop("git_diff", "") or "")
    compact_run["has_git_diff"] = bool(raw_diff)
    raw_prompt = str(compact_run.get("prompt") or "")
    if len(raw_prompt) > 300:
        compact_run["prompt"] = raw_prompt[:300] + "... [truncated; pass verbose=True for full prompt]"
        compact_run["prompt_truncated"] = True
    compact_events = [
        {
            **ev,
            "payload": _compact_event_payload(ev.get("payload")),
        }
        for ev in events
    ]
    return {"run": compact_run, "recent_events": compact_events}


@mcp.tool()
def list_project_runs(
    project_path: str | None = None,
    limit: int = 20,
    light: bool = True,
) -> list[dict[str, Any]]:
    """List recent delegated runs globally or filtered by project path. Defaults to compact payloads (`light=True`, no `git_diff` and trimmed previews); pass `light=False` for full DB records."""
    db = HubDB()
    project_id = None
    if project_path:
        proj = db.upsert_project(project_path)
        project_id = proj["id"]
    if light:
        runs = db.list_runs_light(project_id=project_id, limit=limit)
        return [_compact_run_for_list(r) for r in runs]
    return db.list_runs(project_id=project_id, limit=limit)


@mcp.tool()
def stop_run(run_id: str, reason: str = "Stopped via MCP") -> dict[str, Any]:
    """Terminate a running delegated agent cleanly and preserve its worktree for post-mortem."""
    try:
        return kill_run(run_id, reason=reason)
    except ValueError as exc:
        return {"error": str(exc)}


@mcp.tool()
def postmortem_run(run_id: str, save_as_lesson: bool = False) -> dict[str, Any]:
    """Generate a structured post-mortem for a failed or killed run."""
    return generate_postmortem(run_id, save_as_lesson=save_as_lesson)


@mcp.tool()
def resolve_failed_run(
    run_id: str,
    resolution: str = "superseded",
    superseded_by_run_id: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Resolve an obsolete failed or killed run as 'superseded' or 'dismissed' so it exits 'Attention / Review' cleanly without mixing into 'Done'. Never use move_task_column(..., 'done') for failed runs."""
    db = HubDB()
    try:
        updated = db.resolve_failed_run(
            run_id,
            resolution=resolution,
            superseded_by_run_id=superseded_by_run_id,
            note=note,
            actor_label="MCP Director",
        )
    except (KeyError, ValueError) as exc:
        return {"error": str(exc)}
    return {
        "run_id": updated["id"],
        "status": updated["status"],
        "resolution_status": updated.get("resolution_status"),
        "superseded_by_run_id": updated.get("superseded_by_run_id"),
        "resolution_note": updated.get("resolution_note", ""),
        "kanban_column": updated.get("kanban_column"),
    }


@mcp.tool()
def send_agent_message(
    root_run_id: str,
    to_target: str,
    body: str,
    from_label: str = "Agent",
    kind: str = "note",
) -> dict[str, Any]:
    """Send a directed message to another agent role, run_id, 'parent', or 'all' within a mission."""
    db = HubDB()
    return db.create_message(
        root_run_id=root_run_id,
        from_label=from_label,
        to_target=to_target,
        body=body,
        kind=kind,
    )


@mcp.tool()
def read_agent_inbox(
    root_run_id: str | None = None,
    to_target: str | None = None,
    project_path: str | None = None,
) -> list[dict[str, Any]]:
    """Read messages sent within a mission or project (optionally filtered by recipient role such as 'director' or 'parent')."""
    db = HubDB()
    project_id = None
    if project_path:
        proj = db.upsert_project(project_path)
        project_id = proj["id"]
    return db.list_messages(root_run_id=root_run_id, project_id=project_id, to_target=to_target)


@mcp.tool()
def set_board_entry(
    root_run_id: str,
    key: str,
    value: str,
    updated_by_label: str = "Director",
) -> dict[str, Any]:
    """Publish or update a shared contract/decision on the mission board (e.g. api_contract, db_schema)."""
    db = HubDB()
    return db.set_board_entry(
        root_run_id=root_run_id,
        key=key,
        value=value,
        updated_by_label=updated_by_label,
    )


@mcp.tool()
def get_board(root_run_id: str) -> list[dict[str, Any]]:
    """Read all shared contract entries on a mission board."""
    db = HubDB()
    return db.list_board_entries(root_run_id)


@mcp.tool()
def get_usage_summary(days: int = 30) -> dict[str, Any]:
    """Return token consumption, reported and estimated API costs, and subscription-equivalent usage summary."""
    db = HubDB()
    return db.get_usage_summary(days=days)


@mcp.tool()
def list_kanban_columns(project_path: str = ".") -> list[dict[str, Any]]:
    """List all Kanban board columns (base + custom stages) for a project."""
    db = HubDB()
    proj = db.upsert_project(project_path)
    return db.list_kanban_columns(project_id=proj["id"])


@mcp.tool()
def create_kanban_column(
    title: str,
    project_path: str = ".",
    subtitle: str = "",
    color: str = "indigo",
    slug: str | None = None,
    created_by: str = "Director",
) -> dict[str, Any]:
    """Create a custom Kanban column (e.g. 'Review / QA', 'Blocked', 'Ready to Merge') so agents can organize project workflow better."""
    db = HubDB()
    proj = db.upsert_project(project_path)
    return db.create_kanban_column(
        project_id=proj["id"],
        title=title,
        subtitle=subtitle,
        color=color,
        slug=slug,
        created_by=created_by,
    )


@mcp.tool()
def move_task_column(run_id: str, column_slug: str) -> dict[str, Any]:
    """Move a delegated task card to a specific Kanban column slug (or 'auto' to follow run status). Never accepts 'done' for failed/killed runs — use resolve_failed_run instead."""
    db = HubDB()
    try:
        updated = db.move_run_kanban_column(run_id, column_slug)
    except ValueError as exc:
        return {"error": str(exc)}
    if not updated:
        return {"error": f"Run not found: {run_id}"}
    return {"run_id": run_id, "kanban_column": updated.get("kanban_column")}


@mcp.tool()
def register_external_run(
    task_title: str,
    role_name: str,
    project_path: str = ".",
    origin: str = "",
    provider: str = "agy",
    model: str = "",
    effort: str = "",
    billing_type: str = "",
    prompt: str = "",
    caller_label: str = "Director",
    root_run_id: str | None = None,
    parent_run_id: str | None = None,
    kanban_column: str | None = None,
    branch_name: str | None = None,
    supersedes_run_id: str | None = None,
) -> dict[str, Any]:
    """Register direct Director work or a native subagent (`invoke_subagent`/`swarm`) in Kanban & 2D Office without spawning an external CLI subprocess.

    `role_name` is REQUIRED and ALWAYS decides the 2D Office department:
    - 'director' -> Director's Office (ONLY 1 active director run per project; use `update_external_run` to update it, NEVER register subtasks/subagents as 'director'!).
    - 'frontend' | 'backend' | 'fullstack' | 'architect' | 'infra' | 'devops' | 'reviewer' | 'worker' -> Development (6 desks).
    - 'qa' | 'tester' | 'release' -> QA & Releases.
    - 'security' | 'auditor' -> Security SOC.
    `origin` ('director' for direct work, 'subagent' for native subagents) defaults to 'director' for executive roles and 'subagent' for specialist roles. Always close with `complete_external_run` when finished."""
    db = HubDB()
    try:
        run = db.register_external_run(
            project_path=project_path,
            task_title=task_title,
            role_name=role_name,
            origin=origin,
            provider=provider,
            model=model,
            effort=effort,
            billing_type=billing_type,
            prompt=prompt,
            caller_label=caller_label,
            root_run_id=root_run_id,
            parent_run_id=parent_run_id,
            kanban_column=kanban_column,
            branch_name=branch_name,
            supersedes_run_id=supersedes_run_id,
        )
    except ValueError as exc:
        return {"error": str(exc)}
    resp: dict[str, Any] = {
        "run_id": run["id"],
        "root_run_id": run["root_run_id"],
        "parent_run_id": run.get("parent_run_id"),
        "project_id": run["project_id"],
        "role_name": run["role_name"],
        "origin": run.get("origin", origin),
        "status": run["status"],
    }
    if run.get("role_reclassified_from"):
        resp["role_reclassified_from"] = run["role_reclassified_from"]
        resp["notice"] = run.get("role_reclassified_reason")
    return resp


@mcp.tool()
def update_external_run(
    run_id: str,
    progress_note: str = "",
    task_title: str | None = None,
    role_name: str | None = None,
    kanban_column: str | None = None,
    summary: str | None = None,
    git_diff_stat: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cached_tokens: int | None = None,
) -> dict[str, Any]:
    """Append a live progress milestone, update task title/column, or report token/diff metrics for an active Director or native subagent run."""
    db = HubDB()
    try:
        run = db.update_external_run(
            run_id,
            progress_note=progress_note,
            task_title=task_title,
            role_name=role_name,
            kanban_column=kanban_column,
            summary=summary,
            git_diff_stat=git_diff_stat,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
        )
    except KeyError as exc:
        return {"error": str(exc)}
    return {
        "run_id": run["id"],
        "status": run["status"],
        "task_title": run["task_title"],
        "kanban_column": run.get("kanban_column"),
    }


@mcp.tool()
def complete_external_run(
    run_id: str,
    status: str = "done",
    summary: str = "",
    error_message: str = "",
    git_diff_stat: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cached_tokens: int | None = None,
) -> dict[str, Any]:
    """Complete a tracked Director or native subagent run (status: 'done'|'failed'|'killed'). Moves the card to Done and walks the avatar to Café when done."""
    db = HubDB()
    try:
        run = db.complete_external_run(
            run_id,
            status=status,
            summary=summary,
            error_message=error_message,
            git_diff_stat=git_diff_stat,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
        )
    except (KeyError, ValueError) as exc:
        return {"error": str(exc)}
    return {
        "run_id": run["id"],
        "status": run["status"],
        "duration_ms": run.get("duration_ms", 0),
        "kanban_column": run.get("kanban_column"),
    }


@mcp.tool()
def get_project_autonomy(project_path: str = ".") -> dict[str, Any]:
    """Return the active autonomy/permissions profile and auto-retry policy for a project."""
    db = HubDB()
    proj = db.upsert_project(project_path)
    return {
        "project_id": proj["id"],
        "project_name": proj["name"],
        "autonomy_profile": proj.get("autonomy_profile", "project_autonomous"),
        "auto_retry_on_recoverable_failure": bool(proj.get("auto_retry_on_recoverable_failure", False)),
    }


@mcp.tool()
def set_project_autonomy(
    autonomy_profile: str,
    project_path: str = ".",
    auto_retry_on_recoverable_failure: bool | None = None,
) -> dict[str, Any]:
    """Set a project's autonomy profile ('supervised' | 'project_autonomous' | 'full_auto') and optional capped auto-retry policy (max_retries=1). Restricted to top-level Directors (delegated child workers cannot escalate autonomy)."""
    if os.environ.get("PM_PARENT_RUN_ID"):
        return {
            "error": "Access denied: a delegated worker cannot modify project autonomy or policy."
        }
    db = HubDB()
    proj = db.upsert_project(project_path)
    try:
        updated = db.update_project_autonomy(
            proj["id"],
            autonomy_profile,
            auto_retry_on_recoverable_failure=auto_retry_on_recoverable_failure,
        )
    except ValueError as exc:
        return {"error": str(exc)}
    return {
        "project_id": updated["id"],
        "project_name": updated["name"],
        "autonomy_profile": updated["autonomy_profile"],
        "auto_retry_on_recoverable_failure": bool(updated.get("auto_retry_on_recoverable_failure", False)),
    }


@mcp.tool()
def save_lesson(
    project_path: str,
    title: str,
    root_cause: str,
    rule_snippet: str,
    run_id: str | None = None,
    scope: str = "project",
) -> dict[str, Any]:
    """Record a durable post-mortem lesson for a project (scope: 'project' or 'global'). Indexed automatically in SQLite FTS5 for `search_lessons`."""
    db = HubDB()
    proj = db.upsert_project(project_path)
    return db.create_lesson(
        project_id=proj["id"],
        run_id=run_id,
        title=title,
        root_cause=root_cause,
        rule_snippet=rule_snippet,
        scope=scope,
    )


@mcp.tool()
def search_lessons(
    query: str = "",
    project_path: str = ".",
    limit: int = 5,
) -> dict[str, Any]:
    """Search relevant past errors, root causes, and durable lessons (global + current project only; private lessons of other products are never exposed). Call this before starting non-trivial tasks or retrying failures."""
    db = HubDB()
    proj = db.upsert_project(project_path)
    matches = db.search_lessons(query, project_id=proj["id"], include_global=True, limit=limit)
    return {
        "project_id": proj["id"],
        "project_name": proj["name"],
        "query": query,
        "count": len(matches),
        "lessons": [
            {
                "id": item["id"],
                "scope": item["scope"],
                "title": item["title"],
                "root_cause": item["root_cause"],
                "rule_snippet": item["rule_snippet"],
                "created_at": item["created_at"],
            }
            for item in matches
        ],
    }


def run_mcp_server() -> None:
    mcp.run(transport="stdio")
