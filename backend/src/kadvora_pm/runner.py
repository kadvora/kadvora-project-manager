"""Delegation runner: tree propagation, anti-loop guardrails, streaming execution, kill, resume, and post-mortem."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import random
import re
import shlex
import signal
import threading
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import detect_providers, get_db_path, load_custom_pricing, load_roster
from .db import (
    ACTIVE_RUN_STATUSES_SET,
    FINAL_RESOLUTION_STATUSES,
    AdmissionConflictError,
    HubDB,
    short_id,
    utc_now,
)
from .drivers import (
    BaseDriver,
    ParsedEvent,
    RunSpec,
    apply_headless_worker_guardrail,
    get_driver,
)
from .model_identity import resolve_model_identity
from .pricing import compute_cost
from .routing import get_paid_api_protection_state, validate_dispatch_eligibility
from .security import build_isolated_child_env, get_or_create_auth_token, resolve_project_root
from .server_ctl import ensure_server_running
from .worktree import (
    WorktreeError,
    capture_worktree_diff,
    create_worktree,
    discard_worktree,
    find_repo_root,
    get_current_branch,
    get_head_commit,
    merge_agent_branch,
    repo_git_lock,
)

# 16 MiB line limit for NDJSON streaming CLIs (prevents 64 KiB LimitOverrunError on large tool_results)
STREAM_READER_LIMIT = 16 * 1024 * 1024

# Hard ceiling for automatic retries on recoverable failures to prevent quota burn / infinite loops
MAX_AUTO_RETRIES = 1


class GuardrailError(RuntimeError):
    """Raised when a delegation violates cycle, depth, or tree budget guardrails."""


@dataclass
class DelegateRequest:
    provider: str
    task_title: str
    prompt: str
    project_path: str = "."
    model: str | None = None
    effort: str | None = None
    mode: str | None = None
    isolation: str | None = None  # "readonly" | "worktree" | "inplace"
    role_name: str = "worker"
    caller_label: str | None = None
    root_run_id: str | None = None
    parent_run_id: str | None = None
    resume_run_id: str | None = None
    supersedes_run_id: str | None = None
    timeout_seconds: int | None = None
    stall_timeout_seconds: int | None = None
    sandbox: bool = True
    max_budget_usd: float | None = None
    autonomy_profile: str | None = None
    auto_retry_on_recoverable_failure: bool | None = None
    allow_paid_api: bool = False
    retry_count: int = 0


@dataclass
class PreparedDelegation:
    run_id: str
    run_record: dict[str, Any]
    provider_id: str
    driver: BaseDriver
    model: str
    billing_type: str
    spec: RunSpec
    argv: list[str]
    exec_cwd: Path
    worktree_path: str | None
    base_commit: str | None
    timeout_s: int
    roster: dict[str, Any]
    resume_session_id: str | None
    request: DelegateRequest
    stall_timeout_s: int = 0
    max_budget_usd: float | None = None
    auto_retry_on_recoverable_failure: bool = False
    env_snapshot: dict[str, str] | None = None
    needs_worktree_creation: bool = False
    project_dir: Path | None = None
    expected_base_branch: str | None = None
    max_concurrent_runs: int = 3
    max_concurrent_per_provider: int = 2


# In-process registries for immediate termination of CLI subprocesses and HTTP API streaming tasks
_ACTIVE_PROCS: dict[str, asyncio.subprocess.Process] = {}
_ACTIVE_TASKS: dict[str, asyncio.Task[Any]] = {}
_ACTIVE_LOCAL_RUNS: set[str] = set()
# Runs admitted by `prepare_delegation` in this process awaiting `_execute_single_attempt` entry
_RESERVED_LOCAL_RUNS: set[str] = set()
# Serializes concurrent `prepare_delegation` calls offloaded to worker threads via `asyncio.to_thread`
_PREPARE_LOCK = threading.Lock()
# Cross-loop wakeup notification when any slot frees up or a run is killed
_SLOT_WAITERS_LOCK = threading.Lock()
_SLOT_WAITERS: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []
# Global throttle for opportunistic orphan reconciliation from waiting queue slots
_LAST_RECONCILE_LOCK = threading.Lock()
_LAST_RECONCILE_TS: float = 0.0
_WAIT_RECONCILE_INTERVAL_S: float = 2.0


def abandon_prepared_run(
    prepared: PreparedDelegation,
    *,
    reason: str,
    db: HubDB | None = None,
) -> None:
    """Cleanup helper if a caller fails to start `run_prepared_delegation` after `prepare_delegation` committed."""
    hub_db = db or HubDB()
    _RESERVED_LOCAL_RUNS.discard(prepared.run_id)
    with contextlib.suppress(Exception):
        hub_db.finalize_run(
            prepared.run_id,
            {
                "status": "failed",
                "exit_code": 1,
                "finished_at": utc_now(),
                "error_message": f"Failed to start admitted task: {reason[:500]}",
            },
        )
    _notify_slot_waiters()


def _notify_slot_waiters() -> None:
    """Wake all coroutines waiting for a concurrency slot (safe from any thread or event loop)."""
    with _SLOT_WAITERS_LOCK:
        waiters = list(_SLOT_WAITERS)
    for loop, ev in waiters:
        with contextlib.suppress(RuntimeError):
            if loop.is_running():
                loop.call_soon_threadsafe(ev.set)


def _read_proc_stat_fields(pid: int | None) -> tuple[str, str] | None:
    """Return `(state, starttime)` from `/proc/<pid>/stat` for a PID owned by current UID."""
    if not pid or pid <= 1:
        return None
    proc_dir = Path(f"/proc/{pid}")
    stat_file = proc_dir / "stat"
    try:
        if proc_dir.stat().st_uid != os.getuid():
            return None
        raw = stat_file.read_text(encoding="utf-8", errors="replace")
        rparen = raw.rfind(")")
        if rparen < 0:
            return None
        fields = raw[rparen + 2 :].split()
        # After '(comm) ', index 0 is state ('R','S','Z',...) and index 19 is field 22 (starttime)
        if len(fields) > 19:
            return fields[0], fields[19]
    except OSError:
        return None
    return None


def _read_proc_starttime(pid: int | None) -> str | None:
    """Read process starttime (field 22) from /proc/<pid>/stat to guard against PID reuse."""
    parsed = _read_proc_stat_fields(pid)
    return parsed[1] if parsed else None


def _proc_matches_identity(
    pid: int | None,
    expected_starttime: str | None = None,
    expected_provider: str | None = None,
    *,
    ignore_zombie: bool = False,
) -> bool:
    """Verify /proc/<pid> belongs to the current user and matches recorded starttime/provider."""
    if not pid or pid <= 1:
        return False
    parsed = _read_proc_stat_fields(pid)
    if not parsed:
        return False
    state, actual_st = parsed
    if ignore_zombie and state == "Z":
        return False
    if expected_starttime:
        return actual_st == expected_starttime
    if expected_provider:
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", errors="replace").lower()
            return expected_provider.lower() in cmdline
        except OSError:
            return False
    return True


def _pgroup_has_live_members(
    pid: int,
    *,
    expected_starttime: str | None = None,
    expected_provider: str | None = None,
) -> bool:
    """Return True if the verified leader is still non-zombie OR grandchildren remain in process group `pid`."""
    if _proc_matches_identity(
        pid,
        expected_starttime=expected_starttime,
        expected_provider=expected_provider,
        ignore_zombie=True,
    ):
        return True
    # If leader was reaped or became a zombie, check if other children still live in its own session/pgroup
    parsed = _read_proc_stat_fields(pid)
    leader_reused = bool(
        parsed
        and expected_starttime
        and parsed[1] != expected_starttime
    )
    if leader_reused:
        return False
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return False


def _parse_call_chain_providers(call_chain: str) -> list[str]:
    providers: list[str] = []
    for part in call_chain.split(">"):
        token = part.strip()
        if not token:
            continue
        providers.append(token.split(":", 1)[0].strip().lower())
    return providers


def check_guardrails(
    *,
    db: HubDB,
    provider: str,
    root_run_id: str | None,
    depth: int,
    call_chain: str,
    max_depth: int,
    max_runs_per_tree: int,
    allow_same_provider_resume: bool = False,
) -> None:
    """Enforce strict anti-loop, max depth, and tree budget guardrails."""
    if depth > max_depth:
        raise GuardrailError(
            f"Maximum delegation depth exceeded (depth={depth} > max_depth={max_depth}). "
            "Instead of chaining another agent, return the blocker or use `pm msg send --to parent`."
        )

    if not allow_same_provider_resume and call_chain:
        ancestors = _parse_call_chain_providers(call_chain)
        if provider.lower() in ancestors:
            raise GuardrailError(
                f"Cycle blocked: '{provider}' is already active in the ancestor chain ({call_chain}). "
                "To avoid infinite loops, escalate the decision via `pm msg send --to parent` or return it in your response."
            )

    if root_run_id:
        existing_count = db.count_runs_in_tree(root_run_id)
        if existing_count >= max_runs_per_tree:
            raise GuardrailError(
                f"Mission delegation budget reached ({existing_count}/{max_runs_per_tree}). "
                "Consolidate current results or request authorization from the user."
            )
        budget = db.get_tree_budget_status(root_run_id)
        if budget["status"] == "exceeded":
            raise GuardrailError(
                f"Maximum mission budget reached (${budget['spent_usd']:.4f} / ${budget['max_budget_usd']:.2f}). "
                "Increase the limit or review results before launching more agents."
            )


def _compose_mission_context_with_ids(
    db: HubDB,
    root_run_id: str,
    role_name: str,
    run_id: str,
    project_id: str | None = None,
) -> tuple[str, list[str]]:
    """Build compact shared agreements + pending inbox messages + custom Kanban columns.

    Returns `(context_prefix, unread_message_ids)` WITHOUT mutating message read state so
    messages are only marked read AFTER `admit_delegated_run` commits.
    """
    board = db.list_board_entries(root_run_id)
    msgs = db.list_messages(root_run_id=root_run_id, to_target=role_name, unread_only=True, limit=10)
    custom_cols = (
        [c for c in db.list_kanban_columns(project_id) if not c.get("is_system")]
        if project_id
        else []
    )
    if not board and not msgs and not custom_cols:
        return "", []

    parts: list[str] = [
        f"[Kadvora Hub Project Context | root={root_run_id} | run={run_id} | role={role_name}]"
    ]
    if board:
        parts.append("Shared technical agreements:")
        for entry in board[:8]:
            val = entry["value"][:500]
            parts.append(f"- {entry['key']}: {val}")
    if custom_cols:
        parts.append(
            "Available custom Kanban columns (if your task belongs in one, move it with `pm kanban move <run_id> <slug>`):"
        )
        for col in custom_cols[:8]:
            desc = f" — {col['subtitle']}" if col.get("subtitle") else ""
            parts.append(f"- {col['slug']} ({col['title']}){desc}")
    msg_ids: list[str] = []
    if msgs:
        parts.append("Notices addressed to your role:")
        for m in msgs:
            parts.append(f"- From {m['from_label']} ({m['kind']}): {m['body'][:400]}")
            msg_ids.append(m["id"])
    parts.append("---\n")
    return "\n".join(parts), msg_ids


def _compose_mission_context(
    db: HubDB,
    root_run_id: str,
    role_name: str,
    run_id: str,
    project_id: str | None = None,
) -> str:
    """Compatibility helper returning only the formatted mission context prefix."""
    prefix, _ = _compose_mission_context_with_ids(db, root_run_id, role_name, run_id, project_id=project_id)
    return prefix


def prepare_delegation(
    req: DelegateRequest,
    *,
    db: HubDB | None = None,
    env: dict[str, str] | None = None,
) -> PreparedDelegation:
    """Validate provider, guardrails, worktree, and persist the initial run synchronously (thread-safe)."""
    with _PREPARE_LOCK:
        return _prepare_delegation_unlocked(req, db=db, env=env)


def _prepare_delegation_unlocked(
    req: DelegateRequest,
    *,
    db: HubDB | None = None,
    env: dict[str, str] | None = None,
) -> PreparedDelegation:
    hub_db = db or HubDB()
    roster = load_roster()
    guardrails = roster.get("guardrails", {})
    proc_env = dict(os.environ if env is None else env)

    provider_id = req.provider.strip().lower()
    driver = get_driver(provider_id, roster=roster)

    providers_map = {p.id: p for p in detect_providers(roster=roster)}
    pstatus = providers_map.get(provider_id)
    if pstatus and not pstatus.available and not driver.is_api_driver:
        raise RuntimeError(
            f"Provider '{provider_id}' is not available on this machine ({pstatus.note}). "
            "Run `pm roster` to see which providers are active."
        )
    if driver.is_api_driver and hasattr(driver, "resolve_api_key"):
        key_val, key_env = driver.resolve_api_key(proc_env)
        if not key_val:
            raise RuntimeError(
                f"API provider '{provider_id}' is missing the {key_env} key. "
                "Add it in ~/.config/kadvora-pm/.env and run `pm restart`."
            )

    # Resolve model, effort, billing, isolation (treat empty/whitespace req.model as unspecified so retired default_model cannot slip past)
    clean_req_model = (req.model or "").strip()
    driver_default_model = str(getattr(driver, "default_model", "") or "").strip()
    model = (
        clean_req_model
        if clean_req_model
        else ((pstatus.default_model if pstatus else "").strip() or driver_default_model)
    )
    raw_req_effort = (req.effort or "").strip().lower()
    has_explicit_effort = bool(raw_req_effort and raw_req_effort != "inherit")
    effort = (
        raw_req_effort
        if has_explicit_effort
        else (pstatus.default_effort if pstatus else "medium")
    )
    billing_type = pstatus.billing if pstatus else ("api" if driver.is_api_driver else "subscription")

    # Resolve resume target if requested — fast pre-checks (re-verified atomically inside `admit_delegated_run`)
    resume_session_id: str | None = None
    prev_run: dict[str, Any] | None = None
    if req.resume_run_id:
        prev_run = hub_db.get_run(req.resume_run_id)
        if not prev_run:
            raise ValueError(f"Run '{req.resume_run_id}' does not exist for resuming.")
        if prev_run["status"] in ACTIVE_RUN_STATUSES_SET:
            raise GuardrailError(
                f"Run '{req.resume_run_id}' is still active ({prev_run['status']}). "
                "Stop it first or supersede it with `--supersedes` instead of resuming in parallel."
            )
        if prev_run.get("resolution_status") in FINAL_RESOLUTION_STATUSES:
            sub_id = prev_run.get("superseded_by_run_id")
            hint = f" Continue from substitute run '{sub_id}'." if sub_id else ""
            raise GuardrailError(
                f"Cannot resume run '{req.resume_run_id}' because it was already closed as "
                f"'{prev_run['resolution_status']}'. Resuming it would duplicate work.{hint}"
            )
        prev_sub = prev_run.get("superseded_by_run_id")
        if prev_sub:
            sub_row = hub_db.get_run(prev_sub)
            if sub_row and sub_row["status"] in (ACTIVE_RUN_STATUSES_SET | {"done"}):
                raise GuardrailError(
                    f"Cannot resume '{req.resume_run_id}': substitute '{prev_sub}' already exists "
                    f"with status '{sub_row['status']}'."
                )
        resume_session_id = prev_run.get("provider_session_id")
        if not resume_session_id:
            raise RuntimeError(
                f"Run '{req.resume_run_id}' did not capture a resumable session_id from provider '{prev_run['provider']}'."
            )
        provider_id = prev_run["provider"]
        driver = get_driver(provider_id, roster=roster)
        if not getattr(driver, "supports_resume", True):
            raise RuntimeError(f"Provider '{provider_id}' does not support native session resume.")
        pstatus = providers_map.get(provider_id)
        model = clean_req_model or (prev_run["model"] or "").strip() or ((pstatus.default_model if pstatus else "").strip())
        if not has_explicit_effort and prev_run.get("effective_effort"):
            raw_prev_eff = str(prev_run["effective_effort"]).strip().lower()
            if raw_prev_eff and raw_prev_eff != "inherit":
                effort = raw_prev_eff
                has_explicit_effort = provider_id == "codex"
        else:
            effort = (raw_req_effort if has_explicit_effort else "") or prev_run["effort"] or "medium"
        billing_type = pstatus.billing if pstatus else (prev_run.get("billing_type") or ("api" if driver.is_api_driver else "subscription"))

    try:
        validate_dispatch_eligibility(
            provider_id=provider_id,
            model=model,
            billing_type=billing_type,
            allow_paid_api_override=bool(req.allow_paid_api),
            roster=roster,
            db=hub_db,
        )
    except (ValueError, RuntimeError) as exc:
        raise GuardrailError(str(exc)) from exc

    # Resolve project upfront so supersede & duplicate checks can validate project ownership
    project_dir = Path(req.project_path).expanduser().resolve()
    if prev_run and prev_run.get("working_subdir"):
        # Resume in the same scope (subdirectory or linked Git worktree), even when the caller supplied the project root.
        original_root = Path(prev_run["project_root_path"]).resolve()
        raw_ws = Path(prev_run["working_subdir"])
        candidate_dir = raw_ws.resolve() if raw_ws.is_absolute() else (original_root / raw_ws).resolve()
        if (
            (not raw_ws.is_absolute() and not candidate_dir.is_relative_to(original_root))
            or not candidate_dir.exists()
            or not candidate_dir.is_dir()
            or resolve_project_root(candidate_dir) != original_root
        ):
            raise GuardrailError("Cannot resume: original working directory is no longer in this project.")
        project_dir = candidate_dir
    if not project_dir.exists() or not project_dir.is_dir():
        raise ValueError(f"Project path does not exist: {project_dir}")
    project = hub_db.upsert_project(project_dir)
    proj_root_path = Path(project["root_path"]).resolve()
    if project_dir.is_relative_to(proj_root_path):
        rel_subdir = project_dir.relative_to(proj_root_path)
        working_subdir_val: str | None = str(rel_subdir) if rel_subdir.parts else None
    else:
        working_subdir_val = str(project_dir)

    # Resolve supersedes target if requested (or when resuming a previously failed/killed run)
    effective_supersedes_id: str | None = (req.supersedes_run_id or "").strip() or None
    superseded_run: dict[str, Any] | None = None
    if effective_supersedes_id:
        superseded_run = hub_db.get_run(effective_supersedes_id)
        if not superseded_run:
            raise ValueError(f"Run '{effective_supersedes_id}' does not exist to supersede.")
        if superseded_run["project_id"] != project["id"]:
            raise ValueError(
                f"Run '{effective_supersedes_id}' belongs to another project and cannot be superseded here."
            )
        if superseded_run["status"] == "done":
            raise GuardrailError(
                f"Run '{effective_supersedes_id}' already finished in 'done'; no need to supersede it."
            )
        if superseded_run.get("resolution_status") in FINAL_RESOLUTION_STATUSES:
            sub_id = superseded_run.get("superseded_by_run_id")
            hint = f" (substitute: {sub_id})" if sub_id else ""
            raise GuardrailError(
                f"Run '{effective_supersedes_id}' was already closed as '{superseded_run['resolution_status']}'{hint}."
            )
        existing_sub = superseded_run.get("superseded_by_run_id")
        if existing_sub:
            existing_sub_row = hub_db.get_run(existing_sub)
            if existing_sub_row and existing_sub_row["status"] in (ACTIVE_RUN_STATUSES_SET | {"done"}):
                raise GuardrailError(
                    f"Substitute '{existing_sub}' ({existing_sub_row['status']}) already exists for '{effective_supersedes_id}'."
                )
    elif prev_run and prev_run.get("status") in {"failed", "killed"}:
        effective_supersedes_id = prev_run["id"]
        superseded_run = prev_run

    # Derive authoritative tree context (root_run_id, depth, call_chain) from SQLite whenever parent_run_id is known
    parent_run_id = (
        req.parent_run_id
        or proc_env.get("PM_PARENT_RUN_ID")
        or (prev_run["parent_run_id"] if prev_run else None)
        or (superseded_run["parent_run_id"] if superseded_run else None)
    )
    parent_row: dict[str, Any] | None = None
    if parent_run_id:
        parent_row = hub_db.get_run(parent_run_id)
        if req.parent_run_id and not parent_row:
            raise ValueError(f"Parent run '{req.parent_run_id}' does not exist.")

    if parent_row is not None:
        root_run_id = parent_row["root_run_id"]
        if prev_run and parent_row["id"] == prev_run.get("parent_run_id"):
            depth = int(prev_run["depth"])
        elif prev_run:
            depth = max(int(prev_run["depth"]), int(parent_row["depth"]) + 1)
        else:
            depth = int(parent_row["depth"]) + 1
        call_chain = str(parent_row.get("call_chain") or "")
    else:
        root_run_id = (
            req.root_run_id
            or (prev_run["root_run_id"] if prev_run else None)
            or (superseded_run["root_run_id"] if superseded_run else None)
        )
        if root_run_id and not hub_db.get_run(root_run_id):
            root_run_id = req.root_run_id or None
        depth = int(prev_run["depth"]) if prev_run else 0
        call_chain = str(prev_run.get("call_chain") or "") if prev_run else ""

    # Read guardrail limits strictly from roster.yaml (ignore forged PM_MAX_* env overrides)
    max_depth = int(guardrails.get("max_depth", 1))
    max_runs = int(guardrails.get("max_runs_per_tree", 8))

    check_guardrails(
        db=hub_db,
        provider=provider_id,
        root_run_id=root_run_id,
        depth=depth,
        call_chain=call_chain,
        max_depth=max_depth,
        max_runs_per_tree=max_runs,
        allow_same_provider_resume=bool(req.resume_run_id),
    )

    # Strict Hub-and-Spoke policy: delegated workers are terminal nodes and cannot spawn sub-delegations
    # or resume other workers (sync or async via daemon) even when max_depth > 1, unless allow_worker_subdelegation is explicitly enabled.
    caller_worker_id = proc_env.get("PM_PARENT_RUN_ID")
    caller_worker_row = hub_db.get_run(caller_worker_id) if caller_worker_id else None
    explicit_parent_row = hub_db.get_run(req.parent_run_id) if req.parent_run_id else None
    is_worker_caller = (
        (caller_worker_row is not None and str(caller_worker_row.get("origin") or "delegated") == "delegated")
        or (explicit_parent_row is not None and str(explicit_parent_row.get("origin") or "delegated") == "delegated")
        or (
            not req.resume_run_id
            and parent_row is not None
            and str(parent_row.get("origin") or "delegated") == "delegated"
        )
    )
    if is_worker_caller and not bool(guardrails.get("allow_worker_subdelegation", False)):
        raise GuardrailError(
            "Maximum delegation depth / Hub-and-Spoke policy: delegated workers cannot spawn sub-delegations. "
            "Return your result or report a blocker to the Director via `pm msg send --to parent`."
        )

    run_id = short_id("run_")
    effective_root = root_run_id or run_id
    caller_label = (
        req.caller_label
        or proc_env.get("PM_CALLER_LABEL")
        or (f"Run {parent_run_id}" if parent_run_id else "Director / User")
    )
    isolation = req.isolation or (
        prev_run["isolation"]
        if prev_run
        else str(guardrails.get("default_read_isolation", "readonly"))
    )
    if driver.is_api_driver:
        isolation = "readonly"

    # Anti-double-execution: block concurrent duplicate active tasks & concurrent inplace edits
    # (unless explicitly superseding that stuck/active run, which cancels it cleanly below).
    active_dups = hub_db.find_active_duplicate_runs(
        project["id"],
        req.role_name,
        req.task_title,
        exclude_run_id=effective_supersedes_id,
    )
    if active_dups:
        dup = active_dups[0]
        raise GuardrailError(
            f"An active run ({dup['id']}) is already executing this same task "
            f"({req.role_name} · '{dup['task_title']}'). If it is stuck, relaunch with "
            f"`--supersedes {dup['id']}` to stop and replace it automatically without duplicating work."
        )
    if isolation == "inplace":
        active_inplace = hub_db.find_active_inplace_runs(
            project["id"],
            exclude_run_id=effective_supersedes_id,
        )
        if active_inplace:
            raise GuardrailError(
                f"An active agent ({active_inplace[0]['id']}) is already editing this project in `inplace` mode. "
                f"Use `--isolation worktree` or supersede it with `--supersedes {active_inplace[0]['id']}`."
            )

    autonomy_rank = {"supervised": 0, "project_autonomous": 1, "full_auto": 2}
    if req.autonomy_profile and req.autonomy_profile.strip():
        effective_autonomy = req.autonomy_profile.strip().lower()
    else:
        proj_aut = str(
            project.get("autonomy_profile")
            or guardrails.get("default_autonomy_profile", "project_autonomous")
        ).strip().lower()
        prev_aut = str((prev_run or {}).get("autonomy_profile") or "").strip().lower()
        if prev_aut in autonomy_rank and proj_aut in autonomy_rank:
            # Never escalate execution permissions on session resume across external worktrees or consolidated projects
            effective_autonomy = (
                prev_aut if autonomy_rank[prev_aut] <= autonomy_rank[proj_aut] else proj_aut
            )
        else:
            effective_autonomy = prev_aut if prev_aut in autonomy_rank else proj_aut
    if effective_autonomy not in autonomy_rank:
        effective_autonomy = "project_autonomous"

    if req.mode:
        mode = req.mode
    elif isolation == "readonly":
        mode = "plan"
    elif effective_autonomy in {"project_autonomous", "full_auto"}:
        mode = "auto"
    else:
        mode = "accept-edits"
    timeout_s = int(req.timeout_seconds or guardrails.get("default_timeout_seconds", 900))
    if req.stall_timeout_seconds is not None:
        stall_s = max(0, int(req.stall_timeout_seconds))
    else:
        default_stall = int(guardrails.get("default_stall_timeout_seconds", 300))
        stall_s = default_stall if (default_stall > 0 and default_stall < timeout_s) else 0

    # Validate Git repo upfront (fast HTTP 400 if non-git), but DEFER `git worktree add` until a slot is acquired (`starting`)
    # so queued tasks branch off fresh HEAD and cancelled queued tasks never leave orphan worktrees!
    exec_cwd = project_dir
    base_branch: str | None = None
    base_commit: str | None = None
    worktree_path: str | None = None
    branch_name: str | None = None
    needs_worktree_creation = False
    expected_base_branch: str | None = None

    if prev_run and prev_run.get("isolation") == "worktree":
        prev_wt = str(prev_run.get("worktree_path") or "").strip()
        if not prev_wt or not Path(prev_wt).exists():
            raise GuardrailError(
                f"Cannot resume '{prev_run['id']}': its original worktree was discarded or no longer exists on disk. "
                "Start a new task from the base branch."
            )
        exec_cwd = Path(prev_wt)
        worktree_path = prev_wt
        branch_name = prev_run.get("branch_name")
        base_branch = prev_run.get("base_branch")
        base_commit = prev_run.get("base_commit")
    elif isolation == "worktree":
        repo_root = find_repo_root(project_dir)
        if not repo_root:
            raise WorktreeError(
                f"'{project_dir}' is not a valid Git repository (required for --isolation worktree)."
            )
        base_branch = get_current_branch(repo_root)
        base_commit = get_head_commit(repo_root)
        if not base_commit:
            raise WorktreeError(
                f"Git repository at '{repo_root}' has no commits at HEAD yet. Create an initial commit before using worktrees."
            )
        expected_base_branch = base_branch
        needs_worktree_creation = True
    else:
        repo_root = find_repo_root(project_dir)
        if repo_root:
            base_branch = get_current_branch(repo_root)
            base_commit = get_head_commit(repo_root)

    new_chain_token = f"{provider_id}:{model or 'default'}"
    child_chain = f"{call_chain}>{new_chain_token}" if call_chain else new_chain_token

    mission_prefix, context_msg_ids = _compose_mission_context_with_ids(
        hub_db,
        effective_root,
        req.role_name,
        run_id,
        project_id=project["id"],
    )
    effective_prompt = f"{mission_prefix}{req.prompt}" if mission_prefix else req.prompt
    effective_prompt = apply_headless_worker_guardrail(
        effective_prompt,
        is_readonly=(isolation == "readonly" or mode == "plan"),
        is_api_driver=bool(driver.is_api_driver),
    )

    child_env = build_isolated_child_env(
        provider_id=provider_id,
        model=model,
        roster=roster,
        base_env=proc_env,
        pm_vars={
            "PM_ROOT_RUN_ID": effective_root,
            "PM_PARENT_RUN_ID": run_id,
            "PM_DEPTH": str(depth),
            "PM_CALL_CHAIN": child_chain,
            "PM_CALLER_LABEL": f"{provider_id} · {model or 'default'} ({req.role_name})",
            "PM_ROLE_NAME": req.role_name,
        },
    )

    spec = RunSpec(
        provider=provider_id,
        model=model,
        effort=effort,
        mode=mode,
        isolation=isolation,
        prompt=effective_prompt,
        cwd=str(exec_cwd),
        resume_session_id=resume_session_id,
        sandbox=req.sandbox,
        autonomy_profile=effective_autonomy,
        extra_env=child_env,
        timeout_seconds=timeout_s,
        explicit_effort=has_explicit_effort,
    )

    argv = driver.build_command(spec)
    base_ident = resolve_model_identity(provider_id, model)
    if provider_id == "agy":
        effective_effort = base_ident.fixed_effort or (effort if "--effort" in argv else "")
    elif provider_id == "codex":
        effective_effort = effort if (has_explicit_effort and effort != "inherit") else ""
    else:
        effective_effort = ""
    ident = resolve_model_identity(provider_id, model, effective_effort=effective_effort or None)
    stored_effort = effective_effort or ("inherit" if provider_id == "codex" else "")
    api_endpoint = getattr(driver, "completions_url", "") or provider_id
    cmd_preview = (
        shlex.join(argv[:-1] + ["<prompt>"])
        if argv
        else f"HTTP POST {provider_id} → {api_endpoint} ({model or 'default'})"
    )

    effective_budget: float | None = req.max_budget_usd
    if effective_budget is None and parent_row and parent_row.get("max_budget_usd") is not None:
        effective_budget = float(parent_row["max_budget_usd"])
    if effective_budget is None and prev_run and prev_run.get("max_budget_usd") is not None:
        effective_budget = float(prev_run["max_budget_usd"])
    if effective_budget is None and root_run_id:
        root_row = hub_db.get_run(root_run_id)
        if root_row and root_row.get("max_budget_usd") is not None:
            effective_budget = float(root_row["max_budget_usd"])
    if effective_budget is None and guardrails.get("default_max_budget_usd"):
        effective_budget = float(guardrails["default_max_budget_usd"])

    effective_auto_retry = (
        bool(req.auto_retry_on_recoverable_failure)
        if req.auto_retry_on_recoverable_failure is not None
        else bool(project.get("auto_retry_on_recoverable_failure", False))
    )
    effective_retry_count = max(0, int(req.retry_count))
    max_concurrent_runs = max(1, int(guardrails.get("max_concurrent_runs", 3)))
    max_concurrent_per_provider = max(1, int(guardrails.get("max_concurrent_per_provider", 2)))
    owner_pid = os.getpid()
    owner_starttime = _read_proc_starttime(owner_pid)

    # Atomic SQLite `BEGIN IMMEDIATE` admission: verifies all guardrails/duplicates/double-resume
    # and inserts the new `queued` run BEFORE killing an active superseded worker!
    try:
        run_record = hub_db.admit_delegated_run(
            {
                "id": run_id,
                "project_id": project["id"],
                "root_run_id": effective_root,
                "parent_run_id": parent_run_id,
                "depth": depth,
                "call_chain": child_chain,
                "caller_label": caller_label,
                "role_name": req.role_name,
                "provider": provider_id,
                "model": model,
                "effort": stored_effort,
                "effective_effort": effective_effort,
                "task_tier": ident.task_tier,
                "mode": mode,
                "isolation": isolation,
                "billing_type": billing_type,
                "provider_session_id": resume_session_id,
                "task_title": req.task_title,
                "prompt": req.prompt,
                "command_preview": cmd_preview,
                "status": "queued",
                "base_branch": base_branch,
                "base_commit": base_commit,
                "worktree_path": worktree_path,
                "working_subdir": working_subdir_val if isolation != "worktree" else None,
                "branch_name": branch_name,
                "max_budget_usd": effective_budget,
                "origin": "delegated",
                "autonomy_profile": effective_autonomy,
                "supersedes_run_id": effective_supersedes_id,
                "resumed_from_run_id": req.resume_run_id,
                "retry_count": effective_retry_count,
                "owner_pid": owner_pid,
                "owner_starttime": owner_starttime,
            },
            max_runs_per_tree=max_runs,
            exclude_run_id=effective_supersedes_id,
            resume_run_id=req.resume_run_id,
            resume_session_id=resume_session_id,
            supersedes_run_id=effective_supersedes_id,
        )
    except AdmissionConflictError as exc:
        raise GuardrailError(str(exc)) from exc

    # Reserve locally BEFORE any post-admission side effects; if anything raises after commit, finalize as `failed`.
    _RESERVED_LOCAL_RUNS.add(run_id)
    try:
        if context_msg_ids:
            hub_db.mark_messages_read(context_msg_ids)

        # ONLY AFTER the successor run is safely committed in SQLite (and any active target was atomically
        # transitioned to `killed` + `superseded_by_run_id=run_id` inside `admit_delegated_run`),
        # terminate the target's OS process / async task and capture partial diff!
        if effective_supersedes_id and superseded_run:
            refreshed_sup = hub_db.get_run(effective_supersedes_id)
            sup_err_low = str((refreshed_sup or {}).get("error_message") or "").lower()
            killed_by_us = bool(
                refreshed_sup
                and refreshed_sup["status"] == "killed"
                and str(refreshed_sup.get("superseded_by_run_id") or "") == run_id
                and (
                    f"superseded by {run_id}".lower() in sup_err_low
                    or f"sustituido por {run_id}".lower() in sup_err_low
                )
            )
            if killed_by_us:
                with contextlib.suppress(ValueError):
                    kill_run(
                        effective_supersedes_id,
                        reason=f"Automatically stopped because it was superseded by {run_id}",
                        db=hub_db,
                    )
                hub_db.append_event(
                    effective_supersedes_id,
                    "error",
                    f"Agent automatically stopped because it was superseded by {run_id}",
                    {"retry_run_id": run_id, "resolution_status": "retried"},
                )
            else:
                hub_db.append_event(
                    effective_supersedes_id,
                    "status",
                    f"Retry launched ({run_id})",
                    {"retry_run_id": run_id, "resolution_status": "retried"},
                )

        hub_db.append_event(
            run_id,
            "status",
            f"Queued ({provider_id} · {model or 'default'} · {isolation})",
            {
                "provider": provider_id,
                "model": model,
                "effort": effort,
                "isolation": isolation,
                "branch_name": branch_name,
                "base_branch": base_branch,
                "resumed_from": req.resume_run_id,
                "supersedes_run_id": effective_supersedes_id,
                "retry_count": effective_retry_count,
                "stall_timeout_seconds": stall_s,
                "max_concurrent_runs": max_concurrent_runs,
                "max_concurrent_per_provider": max_concurrent_per_provider,
            },
        )

        if parent_run_id or caller_label:
            hub_db.create_message(
                root_run_id=effective_root,
                project_id=project["id"],
                from_run_id=parent_run_id,
                from_label=caller_label,
                to_target=req.role_name,
                kind="handoff",
                body=f"Task assigned ({provider_id}/{model or 'default'}): {req.task_title}",
            )

        return PreparedDelegation(
            run_id=run_id,
            run_record=run_record,
            provider_id=provider_id,
            driver=driver,
            model=model,
            billing_type=billing_type,
            spec=spec,
            argv=argv,
            exec_cwd=exec_cwd,
            worktree_path=worktree_path,
            base_commit=base_commit,
            timeout_s=timeout_s,
            stall_timeout_s=stall_s,
            roster=roster,
            resume_session_id=resume_session_id,
            request=req,
            max_budget_usd=run_record["max_budget_usd"],
            auto_retry_on_recoverable_failure=effective_auto_retry,
            env_snapshot=dict(env) if env is not None else None,
            needs_worktree_creation=needs_worktree_creation,
            project_dir=project_dir,
            expected_base_branch=expected_base_branch,
            max_concurrent_runs=max_concurrent_runs,
            max_concurrent_per_provider=max_concurrent_per_provider,
        )
    except BaseException as exc:
        _RESERVED_LOCAL_RUNS.discard(run_id)
        with contextlib.suppress(Exception):
            hub_db.finalize_run(
                run_id,
                {
                    "status": "failed",
                    "exit_code": 1,
                    "finished_at": utc_now(),
                    "error_message": f"Failed after SQLite admission: {str(exc)[:500]}",
                },
            )
        _notify_slot_waiters()
        raise


LIVE_METRICS_FLUSH_INTERVAL_S = 1.5


async def run_prepared_delegation(
    prepared: PreparedDelegation,
    *,
    db: HubDB | None = None,
) -> dict[str, Any]:
    """Execute a prepared delegation (and any 1/1 auto-retry iteratively — ZERO recursion, ZERO slot deadlock)."""
    hub_db = db or HubDB()
    current: PreparedDelegation | None = prepared
    last_result = prepared.run_record
    while current is not None:
        last_result, next_retry = await _execute_single_attempt(current, db=hub_db)
        current = next_retry
    return last_result


def _maybe_reconcile_orphans_throttled(db: HubDB) -> int:
    """Run orphan reconciliation at most once every `_WAIT_RECONCILE_INTERVAL_S` across waiting tasks."""
    global _LAST_RECONCILE_TS
    now = time.monotonic()
    with _LAST_RECONCILE_LOCK:
        if (now - _LAST_RECONCILE_TS) < _WAIT_RECONCILE_INTERVAL_S:
            return 0
        _LAST_RECONCILE_TS = now
    return reconcile_orphan_runs(db=db)


async def _wait_for_slot(
    prepared: PreparedDelegation,
    *,
    db: HubDB,
) -> tuple[bool, str]:
    """Wait until this `queued` run acquires a global + per-provider SQLite slot (`queued -> starting`), or is killed.

    Uses adaptive backoff with jitter (reset immediately on cross-loop wakeup) AND triggers throttled
    dead-owner orphan reconciliation so a SIGKILL'd external CLI can never head-of-line deadlock the FIFO queue.
    """
    run_id = prepared.run_id
    owner_pid = os.getpid()
    owner_starttime = _read_proc_starttime(owner_pid)
    loop = asyncio.get_running_loop()
    wake_ev = asyncio.Event()
    waiter_entry = (loop, wake_ev)
    with _SLOT_WAITERS_LOCK:
        _SLOT_WAITERS.append(waiter_entry)
    wait_started = time.monotonic()
    backoff = 0.15
    try:
        while True:
            wake_ev.clear()
            # Pre-slot paid-API spend protection check so capped/disabled queued runs never acquire a slot or enter `starting`
            if prepared.billing_type == "api":
                fresh_roster = await asyncio.to_thread(load_roster)
                paid_state = await asyncio.to_thread(get_paid_api_protection_state, roster=fresh_roster, db=db)
                if (not paid_state["allow_paid_api_delegation"] and not prepared.request.allow_paid_api) or paid_state["daily_cap_reached"]:
                    cap_msg = (
                        f"Paid API spend protection stopped queued launch (${paid_state['spent_today_usd']:.2f} / "
                        f"${paid_state['max_daily_paid_api_usd']:.2f} USD daily cap)."
                    )
                    _, did_stop = await asyncio.to_thread(db.claim_run_kill, run_id, cap_msg)
                    if did_stop:
                        await asyncio.to_thread(
                            db.append_event, run_id, "warning", cap_msg, {**paid_state, "paid_api_cutoff": True}
                        )
                    return False, "status:killed"

            acquired, reason = await asyncio.to_thread(
                db.try_acquire_run_slot,
                run_id,
                max_global=prepared.max_concurrent_runs,
                max_per_provider=prepared.max_concurrent_per_provider,
                owner_pid=owner_pid,
                owner_starttime=owner_starttime,
            )
            if acquired:
                return True, "acquired"
            if reason == "missing" or reason.startswith("status:"):
                return False, reason

            # If blocked behind another run in FIFO or full slots for >= 2s, opportunistically reap dead owners!
            if (
                reason in {"behind_in_fifo", "global_full", "provider_full"}
                and (time.monotonic() - wait_started) >= _WAIT_RECONCILE_INTERVAL_S
            ):
                reaped = await asyncio.to_thread(_maybe_reconcile_orphans_throttled, db)
                if reaped > 0:
                    backoff = 0.15
                    continue

            wait_s = backoff * random.uniform(0.85, 1.15)
            woke = False
            try:
                await asyncio.wait_for(wake_ev.wait(), timeout=wait_s)
                woke = True
            except TimeoutError:
                pass
            if woke:
                backoff = 0.15
            else:
                backoff = min(0.60, backoff * 1.35)
    finally:
        with _SLOT_WAITERS_LOCK:
            with contextlib.suppress(ValueError):
                _SLOT_WAITERS.remove(waiter_entry)


async def _stop_before_launch(
    db: HubDB, run_id: str, budget: dict[str, Any],
) -> dict[str, Any] | None:
    if budget["status"] != "exceeded":
        return None
    message = (
        "Mission budget exhausted before launch "
        f"(${budget['spent_usd']:.4f} / ${budget['max_budget_usd']:.4f})."
    )
    row, stopped = await asyncio.to_thread(db.claim_run_kill, run_id, message)
    if stopped:
        await asyncio.to_thread(
            db.append_event, run_id, "warning", message, {**budget, "budget_cutoff": True},
        )
    return row


async def _execute_single_attempt(
    prepared: PreparedDelegation,
    *,
    db: HubDB,
) -> tuple[dict[str, Any], PreparedDelegation | None]:
    """Acquire concurrency slot, provision deferred worktree in `starting`, stream to completion, release slot."""
    hub_db = db
    run_id = prepared.run_id
    run_record = prepared.run_record
    provider_id = prepared.provider_id
    driver = prepared.driver
    model = prepared.model
    spec = prepared.spec
    argv = prepared.argv
    exec_cwd = prepared.exec_cwd
    worktree_path = prepared.worktree_path
    base_commit = prepared.base_commit
    timeout_s = prepared.timeout_s
    roster = prepared.roster
    child_env = spec.extra_env
    root_run_id = str(run_record.get("root_run_id") or run_id)
    custom_pricing = load_custom_pricing(roster)

    created_wt_info: Any = None
    running_transitioned = False

    _ACTIVE_LOCAL_RUNS.add(run_id)
    _RESERVED_LOCAL_RUNS.discard(run_id)
    try:
        # 1. Acquire global + per-provider concurrency slot (`queued -> starting`)
        if run_record.get("status") == "queued":
            acquired, reason = await _wait_for_slot(prepared, db=hub_db)
            if not acquired:
                latest = await asyncio.to_thread(hub_db.get_run, run_id)
                return (latest or run_record), None

        budget = await asyncio.to_thread(hub_db.get_tree_budget_status, root_run_id)
        if stopped := await _stop_before_launch(hub_db, run_id, budget):
            return stopped, None

        if prepared.billing_type == "api":
            fresh_roster = await asyncio.to_thread(load_roster)
            paid_state = await asyncio.to_thread(get_paid_api_protection_state, roster=fresh_roster, db=hub_db)
            if (not paid_state["allow_paid_api_delegation"] and not prepared.request.allow_paid_api) or paid_state["daily_cap_reached"]:
                cap_msg = (
                    f"Paid API spend protection stopped launch (${paid_state['spent_today_usd']:.2f} / "
                    f"${paid_state['max_daily_paid_api_usd']:.2f} USD daily cap)."
                )
                row, did_stop = await asyncio.to_thread(hub_db.claim_run_kill, run_id, cap_msg)
                if did_stop:
                    await asyncio.to_thread(
                        hub_db.append_event, run_id, "warning", cap_msg, {**paid_state, "paid_api_cutoff": True}
                    )
                if row:
                    return row, None

        # 2. Provision deferred worktree during `starting`, verifying cancellation & branch consistency
        if prepared.needs_worktree_creation and prepared.project_dir is not None:
            pre_prov = await asyncio.to_thread(hub_db.get_run, run_id)
            if not pre_prov or pre_prov["status"] != "starting":
                return (pre_prov or run_record), None

            def _provision_worktree_sync() -> tuple[Any, str | None]:
                repo_root = find_repo_root(prepared.project_dir or Path("."))
                if not repo_root:
                    raise WorktreeError(
                        f"'{prepared.project_dir}' is no longer a valid Git repository while provisioning worktree."
                    )
                with repo_git_lock(repo_root):
                    curr_branch = get_current_branch(repo_root)
                    if (
                        prepared.expected_base_branch
                        and prepared.expected_base_branch != "HEAD"
                        and curr_branch
                        and curr_branch != prepared.expected_base_branch
                    ):
                        raise WorktreeError(
                            f"Active branch changed from '{prepared.expected_base_branch}' to '{curr_branch}' while the task "
                            "was queued. Relaunch the task on the current branch to avoid mixing changes."
                        )
                    wt_info = create_worktree(
                        prepared.project_dir or Path("."),
                        run_id=run_id,
                        role_name=prepared.request.role_name,
                    )
                    return wt_info, curr_branch

            prov_fut = asyncio.ensure_future(asyncio.to_thread(_provision_worktree_sync))
            try:
                wt, _ = await prov_fut
                created_wt_info = wt
            except asyncio.CancelledError:
                # Shield in-flight `git worktree add` to completion so we can clean it up without leaving orphans!
                with contextlib.suppress(BaseException):
                    wt_done, _ = await asyncio.shield(prov_fut)
                    if wt_done is not None:
                        await asyncio.to_thread(
                            discard_worktree,
                            prepared.project_dir,
                            worktree_path=wt_done.worktree_path,
                            branch_name=wt_done.branch_name,
                        )
                raise
            except Exception as exc:
                err_msg = str(exc)[:600]
                await asyncio.to_thread(
                    hub_db.finalize_run,
                    run_id,
                    {
                        "status": "failed",
                        "exit_code": 1,
                        "finished_at": utc_now(),
                        "error_message": err_msg,
                    },
                )
                await asyncio.to_thread(hub_db.append_event, run_id, "error", err_msg[:160], {"stage": "starting"})
                await asyncio.to_thread(auto_triage_failed_run, run_id, timeout_s=timeout_s, db=hub_db, notify_director=True)
                return ((await asyncio.to_thread(hub_db.get_run, run_id)) or run_record), None

            exec_cwd = wt.worktree_path
            worktree_path = str(wt.worktree_path)
            base_commit = wt.base_commit
            spec = replace(spec, cwd=worktree_path)
            argv = driver.build_command(spec)
            api_endpoint = getattr(driver, "completions_url", "") or provider_id
            cmd_preview = (
                shlex.join(argv[:-1] + ["<prompt>"])
                if argv
                else f"HTTP POST {provider_id} → {api_endpoint} ({model or 'default'})"
            )
            transitioned = await asyncio.to_thread(
                hub_db.transition_starting_to_running,
                run_id,
                updates={
                    "worktree_path": worktree_path,
                    "branch_name": wt.branch_name,
                    "base_branch": wt.base_branch,
                    "base_commit": wt.base_commit,
                    "command_preview": cmd_preview,
                },
            )
            if transitioned is None:
                # Killed during `git worktree add`: perform compensatory cleanup so zero orphan worktree remains on disk!
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(
                        discard_worktree,
                        prepared.project_dir,
                        worktree_path=wt.worktree_path,
                        branch_name=wt.branch_name,
                    )
                await asyncio.to_thread(hub_db.clear_worktree_path, worktree_path, fallback_run_id=run_id)
                latest_k = await asyncio.to_thread(hub_db.get_run, run_id)
                return (latest_k or run_record), None
            running_transitioned = True
            run_record = transitioned
            await asyncio.to_thread(
                hub_db.append_event,
                run_id,
                "status",
                f"Started in worktree ({wt.branch_name} from {wt.base_branch})",
                {"branch_name": wt.branch_name, "base_branch": wt.base_branch, "base_commit": wt.base_commit},
            )
        else:
            if worktree_path:
                def _start_existing_worktree_sync() -> tuple[dict[str, Any] | None, str]:
                    wt_obj = Path(worktree_path)
                    repo_root = find_repo_root(prepared.project_dir) or (
                        find_repo_root(wt_obj.parent) if wt_obj.parent.exists() else None
                    )
                    lock_ctx = repo_git_lock(repo_root) if repo_root is not None else contextlib.nullcontext()
                    with lock_ctx:
                        cur_row = hub_db.get_run(run_id)
                        if not cur_row or cur_row.get("status") != "starting":
                            return None, ""
                        if not wt_obj.exists():
                            return (
                                None,
                                f"Worktree '{worktree_path}' was removed before execution started.",
                            )
                        merged_peer = hub_db.find_merged_run_in_lineage(run_id)
                        if merged_peer:
                            return (
                                None,
                                f"This thread's branch was already merged in {merged_peer['id']} before resume started.",
                            )
                        return hub_db.transition_starting_to_running(run_id), ""

                transitioned, start_err = await asyncio.to_thread(_start_existing_worktree_sync)
                if start_err:
                    await asyncio.to_thread(
                        hub_db.finalize_run,
                        run_id,
                        {
                            "status": "failed",
                            "exit_code": 1,
                            "finished_at": utc_now(),
                            "error_message": start_err,
                        },
                    )
                    await asyncio.to_thread(hub_db.append_event, run_id, "error", start_err[:160], {"stage": "starting"})
                    return ((await asyncio.to_thread(hub_db.get_run, run_id)) or run_record), None
            elif spec.isolation == "inplace":
                def _start_inplace_sync() -> dict[str, Any] | None:
                    repo_root = find_repo_root(prepared.project_dir)
                    if repo_root is None:
                        return hub_db.transition_starting_to_running(run_id)
                    with repo_git_lock(repo_root):
                        cur_row = hub_db.get_run(run_id)
                        if not cur_row or cur_row.get("status") != "starting":
                            return None
                        return hub_db.transition_starting_to_running(run_id)

                transitioned = await asyncio.to_thread(_start_inplace_sync)
            else:
                transitioned = await asyncio.to_thread(hub_db.transition_starting_to_running, run_id)

            if transitioned is None:
                latest_k = await asyncio.to_thread(hub_db.get_run, run_id)
                return (latest_k or run_record), None
            running_transitioned = True
            run_record = transitioned
            await asyncio.to_thread(
                hub_db.append_event,
                run_id,
                "status",
                f"Started ({provider_id} · {model or 'default'} · {spec.isolation})",
                {"provider": provider_id, "model": model, "isolation": spec.isolation},
            )

        prepared = replace(
            prepared,
            run_record=run_record,
            spec=spec,
            argv=argv,
            exec_cwd=exec_cwd,
            worktree_path=worktree_path,
            base_commit=base_commit,
            needs_worktree_creation=False,
        )
        return await _stream_running_attempt(
            prepared=prepared,
            hub_db=hub_db,
            run_record=run_record,
            spec=spec,
            argv=argv,
            exec_cwd=exec_cwd,
            worktree_path=worktree_path,
            base_commit=base_commit,
            child_env=child_env,
            root_run_id=root_run_id,
            custom_pricing=custom_pricing,
        )
    except asyncio.CancelledError:
        if created_wt_info is not None and not running_transitioned and prepared.project_dir is not None:
            with contextlib.suppress(BaseException):
                await asyncio.to_thread(
                    discard_worktree,
                    prepared.project_dir,
                    worktree_path=created_wt_info.worktree_path,
                    branch_name=created_wt_info.branch_name,
                )
                await asyncio.to_thread(hub_db.clear_worktree_path, str(created_wt_info.worktree_path), fallback_run_id=run_id)
        latest_c = await asyncio.to_thread(hub_db.get_run, run_id)
        if latest_c and latest_c["status"] in ACTIVE_RUN_STATUSES_SET:
            await asyncio.to_thread(
                hub_db.finalize_run,
                run_id,
                {
                    "status": "killed",
                    "exit_code": -15,
                    "finished_at": utc_now(),
                    "error_message": "Execution cancelled (client or server interrupted).",
                },
            )
            await asyncio.to_thread(hub_db.append_event, run_id, "error", "Execution cancelled", {"cancelled": True})
        raise
    except Exception as exc:
        if created_wt_info is not None and not running_transitioned and prepared.project_dir is not None:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(
                    discard_worktree,
                    prepared.project_dir,
                    worktree_path=created_wt_info.worktree_path,
                    branch_name=created_wt_info.branch_name,
                )
                await asyncio.to_thread(hub_db.clear_worktree_path, str(created_wt_info.worktree_path), fallback_run_id=run_id)
        err_msg = str(exc)[:600]
        latest_e = await asyncio.to_thread(hub_db.get_run, run_id)
        if latest_e and latest_e["status"] in ACTIVE_RUN_STATUSES_SET:
            await asyncio.to_thread(
                hub_db.finalize_run,
                run_id,
                {
                    "status": "failed",
                    "exit_code": 1,
                    "finished_at": utc_now(),
                    "error_message": err_msg,
                },
            )
            await asyncio.to_thread(hub_db.append_event, run_id, "error", err_msg[:160], {"exception": repr(exc)})
            with contextlib.suppress(Exception):
                await asyncio.to_thread(auto_triage_failed_run, run_id, timeout_s=timeout_s, db=hub_db, notify_director=True)
        return ((await asyncio.to_thread(hub_db.get_run, run_id)) or run_record), None
    finally:
        _ACTIVE_LOCAL_RUNS.discard(run_id)
        _RESERVED_LOCAL_RUNS.discard(run_id)
        _notify_slot_waiters()


async def _stream_running_attempt(
    *,
    prepared: PreparedDelegation,
    hub_db: HubDB,
    run_record: dict[str, Any],
    spec: RunSpec,
    argv: list[str],
    exec_cwd: Path,
    worktree_path: str | None,
    base_commit: str | None,
    child_env: dict[str, str],
    root_run_id: str,
    custom_pricing: dict[str, Any],
) -> tuple[dict[str, Any], PreparedDelegation | None]:
    run_id = prepared.run_id
    provider_id = prepared.provider_id
    driver = prepared.driver
    model = prepared.model
    billing_type = prepared.billing_type
    timeout_s = prepared.timeout_s
    stall_s = prepared.stall_timeout_s
    roster = prepared.roster
    resume_session_id = prepared.resume_session_id
    # Serializes per-run DB writes offloaded to threads so timeout/cancel finalization never races in-flight writes
    db_lock = asyncio.Lock()

    async def _db_call(fn: Any, *args: Any, **kwargs: Any) -> Any:
        async with db_lock:
            return await asyncio.to_thread(fn, *args, **kwargs)

    budget_warned = False
    budget_exceeded = False
    budget_exceeded_msg = ""
    stalled_triggered = False
    saw_terminal_error = False
    last_event_was_error = False
    last_substantive_kind = ""
    pending_unanswered_tool = ""
    last_activity_ts = time.monotonic()

    t0 = time.monotonic()
    input_tokens = 0
    output_tokens = 0
    cached_tokens = 0
    reported_cost: float | None = None
    captured_session_id: str | None = resume_session_id
    last_live_flush_ts = t0
    last_flushed_session: str | None = resume_session_id
    last_flushed_metrics: tuple[int, int, int, float | None] = (0, 0, 0, None)
    text_turns: list[list[str]] = [[]]
    stream_text_buf: list[str] = []
    final_summary = ""
    error_lines: list[str] = []
    exit_code: int | None = 0
    final_status = "done"

    async def _maybe_flush_live_metrics(*, force: bool = False) -> None:
        """Batch live token + live cost persistence (~1.5s) for both CLI and API drivers, and refresh sibling spend."""
        nonlocal max_budget_usd
        nonlocal last_live_flush_ts, last_flushed_session, last_flushed_metrics, prior_tree_spend
        session_changed = bool(captured_session_id and captured_session_id != last_flushed_session)
        curr_metrics = (input_tokens, output_tokens, cached_tokens, reported_cost)
        metrics_changed = curr_metrics != last_flushed_metrics and (
            input_tokens > 0 or output_tokens > 0 or cached_tokens > 0 or reported_cost is not None
        )
        now_mono = time.monotonic()
        interval_elapsed = (now_mono - last_live_flush_ts) >= LIVE_METRICS_FLUSH_INTERVAL_S
        should_flush_metrics = session_changed or (metrics_changed and (force or interval_elapsed))
        should_refresh_budget = force or interval_elapsed
        if not should_flush_metrics and not should_refresh_budget:
            return
        if should_flush_metrics:
            live_cost = compute_cost(
                model=model,
                provider_id=provider_id,
                billing_type=billing_type,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_tokens=cached_tokens,
                reported_cost_usd=reported_cost,
                custom_pricing=custom_pricing,
            )
            await _db_call(
                hub_db.update_run,
                run_id,
                {
                    "provider_session_id": captured_session_id,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "cached_tokens": cached_tokens,
                    "cost_usd": live_cost.cost_usd,
                    "estimated_equivalent_usd": live_cost.estimated_equivalent_usd,
                    "cost_source": live_cost.cost_source,
                    "pricing_snapshot_json": live_cost.snapshot_json(),
                },
            )
            last_flushed_session = captured_session_id
            last_flushed_metrics = curr_metrics
        if should_refresh_budget:
            tree_stat = await _db_call(hub_db.get_tree_budget_status, root_run_id, exclude_run_id=run_id)
            prior_tree_spend = tree_stat["spent_usd"]
            max_budget_usd = tree_stat["max_budget_usd"]
        last_live_flush_ts = now_mono

    async def _check_live_budget() -> bool:
        """Check live spend against max_budget_usd; emit 80% warning and return True if >= 100% exceeded."""
        nonlocal budget_warned, budget_exceeded, budget_exceeded_msg, final_status, exit_code
        if not max_budget_usd or max_budget_usd <= 0:
            return False
        live_cost = compute_cost(
            model=model,
            provider_id=provider_id,
            billing_type=billing_type,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            reported_cost_usd=reported_cost,
            custom_pricing=custom_pricing,
        )
        run_spend = live_cost.cost_usd if billing_type == "api" else live_cost.estimated_equivalent_usd
        total_spend = round(prior_tree_spend + run_spend, 6)
        pct = (total_spend / max_budget_usd) * 100.0

        if pct >= 80.0 and not budget_warned:
            budget_warned = True
            warn_msg = (
                f"Budget alert ({pct:.0f}%): ${total_spend:.4f} / ${max_budget_usd:.2f} USD "
                f"in mission {root_run_id}."
            )
            await _db_call(
                hub_db.append_event,
                run_id,
                "warning",
                warn_msg[:160],
                {"spent_usd": total_spend, "max_budget_usd": max_budget_usd, "pct": round(pct, 1)},
            )
            await _db_call(
                hub_db.create_message,
                root_run_id=root_run_id,
                from_run_id=run_id,
                from_label="Accounting · Budget",
                to_target="director",
                kind="blocker",
                body=warn_msg,
            )

        if total_spend >= max_budget_usd and not budget_exceeded:
            budget_exceeded = True
            budget_exceeded_msg = (
                f"Automatic budget cutoff (100%): ${total_spend:.4f} / ${max_budget_usd:.2f} USD."
            )
            final_status = "killed"
            exit_code = -15
            error_lines.append(budget_exceeded_msg)
            await _db_call(
                hub_db.append_event,
                run_id,
                "error",
                budget_exceeded_msg[:160],
                {"spent_usd": total_spend, "max_budget_usd": max_budget_usd, "budget_cutoff": True},
            )
            return True
        return budget_exceeded

    async def _flush_stream_text() -> None:
        if not stream_text_buf:
            return
        combined = "".join(stream_text_buf).strip()
        stream_text_buf.clear()
        if combined:
            preview = combined.splitlines()[0][:140]
            await _db_call(hub_db.append_event, run_id, "text", preview, {"text": combined[:2000]})

    async def _apply_parsed(ev: ParsedEvent) -> None:
        nonlocal input_tokens, output_tokens, cached_tokens, reported_cost
        nonlocal captured_session_id, final_summary, final_status
        nonlocal last_activity_ts, saw_terminal_error, last_event_was_error
        nonlocal last_substantive_kind, pending_unanswered_tool
        last_activity_ts = time.monotonic()
        if ev.session_id:
            captured_session_id = ev.session_id
        if ev.input_tokens is not None:
            input_tokens = max(input_tokens, ev.input_tokens)
        if ev.output_tokens is not None:
            output_tokens = max(output_tokens, ev.output_tokens)
        if ev.cached_tokens is not None:
            cached_tokens = max(cached_tokens, ev.cached_tokens)
        if ev.cost_usd is not None:
            reported_cost = ev.cost_usd
        if ev.kind in {"tool_call", "subagent_spawn"}:
            if text_turns[-1]:
                text_turns.append([])
            tool_label = str((ev.payload or {}).get("tool") or ev.title or "tool")
            pending_unanswered_tool = tool_label
            last_substantive_kind = ev.kind
        elif ev.kind == "tool_result":
            if text_turns[-1]:
                text_turns.append([])
            pending_unanswered_tool = ""
            last_substantive_kind = "tool_result"
        if ev.text_delta:
            text_turns[-1].append(ev.text_delta)
            if ev.text_delta.strip():
                pending_unanswered_tool = ""
                last_substantive_kind = "text"
        if ev.final_summary:
            final_summary = ev.final_summary
            if ev.final_summary.strip():
                pending_unanswered_tool = ""
        if ev.is_error:
            last_event_was_error = True
            last_substantive_kind = "error"
            error_lines.append(ev.title)
            payload_err = (ev.payload or {}).get("error")
            if isinstance(payload_err, str) and payload_err.strip() and payload_err.strip() != ev.title:
                error_lines.append(payload_err.strip())
            ev_status = str((ev.payload or {}).get("status") or "").upper()
            if ev.kind == "error" and (ev_status in {"ERROR", "FAILED", "CANCELLED"} or ev.final_summary is not None):
                saw_terminal_error = True
        elif ev.kind in {"text", "done"}:
            last_event_was_error = False

        # Buffer small streaming text deltas so API/CLI Stream tab shows readable real lines without flooding SQLite
        if ev.kind == "text":
            delta = ev.text_delta or ""
            if delta:
                stream_text_buf.append(delta)
                buf_len = sum(len(x) for x in stream_text_buf)
                if "\n" in delta or buf_len >= 120:
                    await _flush_stream_text()
            return

        await _flush_stream_text()
        await _db_call(hub_db.append_event, run_id, ev.kind, ev.title[:160], ev.payload)

    # Provisioning can take time. Recheck before either provider entry point.
    budget = await _db_call(hub_db.get_tree_budget_status, root_run_id, exclude_run_id=run_id)
    if stopped := await _stop_before_launch(hub_db, run_id, budget):
        return stopped, None
    max_budget_usd = budget["max_budget_usd"]
    prior_tree_spend = budget["spent_usd"]
    pre_state = await _db_call(hub_db.get_run, run_id)
    if pre_state and pre_state["status"] == "killed":
        return pre_state, None

    try:
        if driver.is_api_driver:
            async def _consume_api_stream() -> None:
                nonlocal final_status, exit_code
                ev_counter = 0
                async for ev in driver.stream_api(spec):
                    await _apply_parsed(ev)
                    await _maybe_flush_live_metrics()
                    ev_counter += 1
                    if ev.is_error:
                        final_status = "failed"
                        exit_code = 1
                    if await _check_live_budget():
                        break
                    # Periodically check for cross-process `pm kill` so API streaming stops promptly
                    if ev_counter % 8 == 0:
                        db_row = await _db_call(hub_db.get_run, run_id)
                        if db_row and db_row["status"] == "killed":
                            final_status = "killed"
                            exit_code = -15
                            break

            api_stream_task = asyncio.create_task(_consume_api_stream())
            _ACTIVE_TASKS[run_id] = api_stream_task
            try:
                await asyncio.wait_for(api_stream_task, timeout=timeout_s)
            except TimeoutError:
                exit_code = -15
                final_status = "failed"
                error_lines.append(f"Timeout exceeded ({timeout_s}s)")
                await _db_call(hub_db.append_event, run_id, "error", f"Timeout exceeded ({timeout_s}s)", {})
            except asyncio.CancelledError:
                latest_cancel = await _db_call(hub_db.get_run, run_id)
                if api_stream_task.cancelled() and latest_cancel and latest_cancel["status"] == "killed":
                    final_status = "killed"
                    exit_code = -15
                else:
                    raise
            finally:
                if not api_stream_task.done():
                    api_stream_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await api_stream_task
                if _ACTIVE_TASKS.get(run_id) is api_stream_task:
                    _ACTIVE_TASKS.pop(run_id, None)
                await _flush_stream_text()
            latest_api = await _db_call(hub_db.get_run, run_id)
            if budget_exceeded or (latest_api and latest_api["status"] == "killed"):
                final_status = "killed"
        else:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(exec_cwd),
                env=child_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
                limit=STREAM_READER_LIMIT,
            )
            _ACTIVE_PROCS[run_id] = proc
            proc_starttime = _read_proc_starttime(proc.pid)
            await _db_call(hub_db.update_run, run_id, {"pid": proc.pid, "pid_starttime": proc_starttime})

            # Guard against a concurrent `kill_run` that raced between prepare and subprocess spawn
            post_spawn = await _db_call(hub_db.get_run, run_id)
            if post_spawn and post_spawn["status"] == "killed":
                await _terminate_pid_group_async(proc.pid, expected_starttime=proc_starttime, wait_kill=True)

            async def _read_stdout() -> None:
                nonlocal last_activity_ts
                assert proc.stdout is not None
                while True:
                    raw = await proc.stdout.readline()
                    if not raw:
                        break
                    last_activity_ts = time.monotonic()
                    line = raw.decode("utf-8", errors="replace")
                    for ev in driver.parse_line(line):
                        await _apply_parsed(ev)
                        await _maybe_flush_live_metrics()
                        if await _check_live_budget():
                            await _terminate_pid_group_async(
                                proc.pid, expected_starttime=proc_starttime, wait_kill=True
                            )
                            return

            async def _read_stderr() -> None:
                nonlocal last_activity_ts
                assert proc.stderr is not None
                while True:
                    raw = await proc.stderr.readline()
                    if not raw:
                        break
                    last_activity_ts = time.monotonic()
                    line = raw.decode("utf-8", errors="replace").strip()
                    if line:
                        error_lines.append(line)
                        if len(error_lines) <= 40:
                            await _db_call(hub_db.append_event, run_id, "stderr", line[:160], {"line": line})

            async def _stall_watchdog() -> None:
                nonlocal stalled_triggered, exit_code, final_status
                poll_interval = min(1.0, max(0.05, stall_s / 4.0)) if stall_s > 0 else 1.5
                while proc.returncode is None:
                    await asyncio.sleep(poll_interval)
                    if proc.returncode is not None:
                        return
                    # Flush any pending live metrics & refresh sibling budget even during silent pauses
                    await _maybe_flush_live_metrics()
                    if await _check_live_budget():
                        await _terminate_pid_group_async(
                            proc.pid, expected_starttime=proc_starttime, wait_kill=True
                        )
                        return
                    if stall_s > 0:
                        idle = time.monotonic() - last_activity_ts
                        if idle >= stall_s:
                            stalled_triggered = True
                            exit_code = -15
                            final_status = "failed"
                            stall_msg = f"Worker stalled with no activity ({stall_s}s)"
                            error_lines.append(stall_msg)
                            await _db_call(
                                hub_db.append_event,
                                run_id,
                                "error",
                                stall_msg,
                                {"stall_timeout_seconds": stall_s, "idle_seconds": round(idle, 1)},
                            )
                            await _terminate_pid_group_async(
                                proc.pid, expected_starttime=proc_starttime, wait_kill=True
                            )
                            return

            watchdog_task: asyncio.Task[None] | None = asyncio.create_task(_stall_watchdog())
            try:
                await asyncio.wait_for(
                    asyncio.gather(_read_stdout(), _read_stderr(), proc.wait()),
                    timeout=timeout_s,
                )
                if not stalled_triggered:
                    exit_code = proc.returncode
            except TimeoutError:
                await _terminate_pid_group_async(proc.pid, expected_starttime=proc_starttime, wait_kill=True)
                exit_code = -15
                final_status = "failed"
                error_lines.append(f"Timeout exceeded ({timeout_s}s)")
                await _db_call(hub_db.append_event, run_id, "error", f"Timeout exceeded ({timeout_s}s)", {})
            finally:
                if watchdog_task is not None and not watchdog_task.done():
                    watchdog_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await watchdog_task
                await _flush_stream_text()
                # Guarantee zero orphan subprocesses on any exception, cancellation, or error
                if proc.returncode is None:
                    await _terminate_pid_group_async(proc.pid, expected_starttime=proc_starttime, wait_kill=True)
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(proc.wait(), timeout=2.0)
                _ACTIVE_PROCS.pop(run_id, None)

            # Check if run was killed externally or stopped by budget cap while running
            latest = await _db_call(hub_db.get_run, run_id)
            if budget_exceeded or (latest and latest["status"] == "killed"):
                final_status = "killed"
            elif stalled_triggered or saw_terminal_error or exit_code != 0:
                final_status = "failed"
    except asyncio.CancelledError:
        latest_c = await _db_call(hub_db.get_run, run_id)
        if latest_c and latest_c["status"] in ACTIVE_RUN_STATUSES_SET:
            cancel_cost = compute_cost(
                model=model,
                provider_id=provider_id,
                billing_type=billing_type,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_tokens=cached_tokens,
                reported_cost_usd=reported_cost,
                custom_pricing=custom_pricing,
            )
            await _db_call(
                hub_db.finalize_run,
                run_id,
                {
                    "status": "killed",
                    "provider_session_id": captured_session_id,
                    "exit_code": -15,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "cached_tokens": cached_tokens,
                    "cost_usd": cancel_cost.cost_usd,
                    "estimated_equivalent_usd": cancel_cost.estimated_equivalent_usd,
                    "cost_source": cancel_cost.cost_source,
                    "pricing_snapshot_json": cancel_cost.snapshot_json(),
                    "duration_ms": int((time.monotonic() - t0) * 1000),
                    "finished_at": utc_now(),
                    "error_message": "Execution cancelled (client or server interrupted).",
                },
            )
            await _db_call(hub_db.append_event, run_id, "error", "Execution cancelled", {"cancelled": True})
        raise
    except Exception as exc:
        final_status = "failed"
        exit_code = 1
        error_lines.append(str(exc))
        await _db_call(hub_db.append_event, run_id, "error", str(exc)[:160], {"exception": repr(exc)})

    duration_ms = int((time.monotonic() - t0) * 1000)
    cost = compute_cost(
        model=model,
        provider_id=provider_id,
        billing_type=billing_type,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
        reported_cost_usd=reported_cost,
        custom_pricing=custom_pricing,
    )

    diff_stat, diff_full = ("", "")
    if worktree_path:
        diff_stat, diff_full = await asyncio.to_thread(
            capture_worktree_diff, Path(worktree_path), base_commit=base_commit
        )

    if final_summary:
        summary_text = final_summary.strip()
    else:
        non_empty_turns = ["".join(seg).strip() for seg in text_turns if "".join(seg).strip()]
        if (
            len(non_empty_turns) >= 2
            and len(non_empty_turns[-1]) >= 160
            and all(len(prev) < 280 for prev in non_empty_turns[:-1])
        ):
            # Drop brief pre-tool narration (e.g. OpenCode "One last check:") when final report is substantive
            summary_text = non_empty_turns[-1]
        else:
            summary_text = "\n\n".join(non_empty_turns)
    if len(summary_text) > 12_000:
        summary_text = summary_text[:12_000] + "\n... [summary truncated]"

    # Catch headless `agy` silent exit 0 when a tool requested interactive permission (command OR mcp) or aborted
    # immediately after an unanswered tool_call without producing a final response.
    has_mcp_perm_error = any(
        'required the "mcp" permission' in ln.lower() or "mcp permission" in ln.lower()
        for ln in error_lines
    )
    has_cmd_perm_error = any(
        'required the "command" permission' in ln.lower()
        or 'required the "shell" permission' in ln.lower()
        or 'required the "write" permission' in ln.lower()
        or "not allowed in plan mode" in ln.lower()
        for ln in error_lines
    )
    has_no_output_error = not summary_text and any("no output produced" in ln.lower() for ln in error_lines)
    aborted_on_mcp_perm = has_mcp_perm_error and (len(summary_text) < 250 or last_event_was_error)
    aborted_on_cmd_perm = has_cmd_perm_error and (len(summary_text) < 250 or last_event_was_error)
    silent_unanswered_tool_abort = bool(
        not final_summary.strip()
        and pending_unanswered_tool
        and last_substantive_kind in {"tool_call", "subagent_spawn"}
        and len(summary_text) < 250
    )
    if (
        final_status == "done"
        and provider_id == "agy"
        and exit_code == 0
        and (aborted_on_mcp_perm or aborted_on_cmd_perm or has_no_output_error or silent_unanswered_tool_abort)
    ):
        final_status = "failed"
        diff_hint = (
            " Note: the worktree retains changes on disk; inspect the diff before relaunching or discarding."
            if diff_stat
            else ""
        )
        if aborted_on_mcp_perm or (silent_unanswered_tool_abort and "mcp" in pending_unanswered_tool.lower()):
            msg = (
                "Antigravity headless aborted the task because a tool requested interactive MCP permission "
                "(`call_mcp_tool`). Headless workers must not invoke MCP/Playwright tools; "
                f"leave browser visual QA to the Director or a QA subagent.{diff_hint}"
            )
        elif aborted_on_cmd_perm:
            if spec.isolation == "readonly":
                msg = (
                    "Antigravity headless aborted the task because a tool requested interactive command "
                    "permission in `readonly` mode. Restrict the task to reading files or use `--isolation worktree`."
                )
            elif spec.autonomy_profile == "project_autonomous":
                msg = (
                    "Antigravity headless aborted the task because a tool requested interactive command "
                    f"permission blocked by sandbox/deny rules in `project_autonomous`.{diff_hint}"
                )
            else:
                msg = (
                    "Antigravity headless aborted the task because a tool requested interactive command "
                    "permission. Switch the project profile to `project_autonomous` (for worktrees) "
                    f"or restrict the task to reading files if `readonly`.{diff_hint}"
                )
        elif silent_unanswered_tool_abort:
            msg = (
                f"Antigravity headless silently aborted after invoking '{pending_unanswered_tool}' "
                f"without a response or final report (likely an interactive permission denial in `{spec.isolation}` mode).{diff_hint}"
            )
        else:
            msg = (
                "Antigravity headless exited without output (`no output produced`), "
                f"typically due to an interactive permission denial in `{spec.isolation}` mode.{diff_hint}"
            )
        error_lines.append(msg)
        await _db_call(
            hub_db.append_event,
            run_id,
            "error",
            msg[:160],
            {
                "stderr_tail": error_lines[-4:],
                "unanswered_tool": pending_unanswered_tool or None,
                "has_git_diff": bool(diff_stat),
            },
        )

    error_summary = "\n".join(error_lines[-12:]) if final_status in {"failed", "killed"} else ""

    updated = await _db_call(
        hub_db.finalize_run,
        run_id,
        {
            "status": final_status,
            "provider_session_id": captured_session_id,
            "exit_code": exit_code,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_tokens": cached_tokens,
            "cost_usd": cost.cost_usd,
            "estimated_equivalent_usd": cost.estimated_equivalent_usd,
            "cost_source": cost.cost_source,
            "pricing_snapshot_json": cost.snapshot_json(),
            "duration_ms": duration_ms,
            "finished_at": utc_now(),
            "summary": summary_text,
            "git_diff_stat": diff_stat,
            "git_diff": diff_full,
            "error_message": error_summary,
        },
    )

    effective_status = updated["status"] if updated else final_status
    await _db_call(
        hub_db.append_event,
        run_id,
        "done" if effective_status == "done" else "error",
        f"Final status: {effective_status} ({duration_ms / 1000:.1f}s)",
        {
            "exit_code": exit_code,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost.cost_usd,
            "estimated_equivalent_usd": cost.estimated_equivalent_usd,
        },
    )

    if effective_status == "done":
        allow_matching = bool(roster.get("guardrails", {}).get("auto_resolve_matching_failures", True))
        resolved_runs = await asyncio.to_thread(
            hub_db.auto_resolve_superseded_runs,
            run_id,
            allow_matching_title_heuristic=allow_matching,
        )
        if resolved_runs:
            resolved_ids = [r["id"] for r in resolved_runs]
            await asyncio.to_thread(
                hub_db.append_event,
                run_id,
                "status",
                f"Auto-resolved {len(resolved_ids)} failed card(s): {', '.join(resolved_ids)}",
                {"auto_resolved_run_ids": resolved_ids},
            )
        latest_done = (await asyncio.to_thread(hub_db.get_run, run_id)) or updated or run_record
        if (
            spec.isolation == "worktree"
            and diff_stat.strip()
            and latest_done.get("worktree_path")
            and latest_done.get("branch_name")
            and not latest_done.get("merged_at")
        ):
            stat_lines = [ln.strip() for ln in diff_stat.strip().splitlines() if ln.strip()]
            stat_brief = stat_lines[-1][:140] if stat_lines else "pending changes"
            target_b = latest_done.get("base_branch") or "HEAD"
            await asyncio.to_thread(
                hub_db.create_message,
                root_run_id=root_run_id,
                project_id=latest_done["project_id"],
                from_run_id=run_id,
                from_label=f"{latest_done.get('role_name') or 'worker'} ({run_id})",
                to_target="director",
                kind="handoff",
                body=(
                    f"Worktree branch pending merge: `{latest_done['branch_name']}` → `{target_b}` "
                    f"({stat_brief}). Review the Diff Gate in the dashboard or run `pm merge {run_id}` "
                    f"(or `pm discard {run_id}`)."
                ),
            )
        return latest_done, None

    if effective_status == "failed":
        latest_after = await asyncio.to_thread(hub_db.get_run, run_id)
        # If this run was already superseded by a completed substitute while shutting down, auto-resolve silently
        existing_sub_id = latest_after.get("superseded_by_run_id") if latest_after else None
        if existing_sub_id:
            sub_row = await asyncio.to_thread(hub_db.get_run, existing_sub_id)
            if sub_row and sub_row["status"] == "done":
                await asyncio.to_thread(
                    hub_db.resolve_failed_run,
                    run_id,
                    resolution="superseded",
                    superseded_by_run_id=existing_sub_id,
                    note=f"Automatically superseded by {existing_sub_id} (already completed).",
                    actor_label="Runner",
                )
                return ((await asyncio.to_thread(hub_db.get_run, run_id)) or updated or run_record), None

        triage = await asyncio.to_thread(
            auto_triage_failed_run,
            run_id,
            timeout_s=timeout_s,
            db=hub_db,
            notify_director=True,
        )
        # Re-read fresh DB row before considering auto-retry so a concurrent kill or manual supersede never retries!
        fresh_row = await asyncio.to_thread(hub_db.get_run, run_id)
        can_auto_retry = bool(
            fresh_row
            and fresh_row["status"] == "failed"
            and fresh_row.get("resolution_status") is None
            and not fresh_row.get("superseded_by_run_id")
        )
        existing_retry_count = int(run_record.get("retry_count") or 0)
        chain_depth = await asyncio.to_thread(hub_db.count_retry_chain_depth, run_id)
        if (
            can_auto_retry
            # A fresh delegation would abandon the resumed session and its worktree.
            and not run_record.get("resumed_from_run_id")
            and prepared.auto_retry_on_recoverable_failure
            and triage.get("recoverable")
            and existing_retry_count < MAX_AUTO_RETRIES
            and chain_depth < MAX_AUTO_RETRIES
        ):
            retry_prompt = prepared.request.prompt
            if triage.get("failure_category") == "headless_permission_denied" and spec.isolation == "readonly":
                retry_prompt = (
                    "[Automatic retry notice 1/1: the previous attempt failed by requesting a terminal command "
                    "in headless readonly mode. DO NOT invoke shell commands or terminal tools; read files "
                    "directly and deliver your response.]\n\n"
                    + retry_prompt
                )
            elif triage.get("failure_category") == "headless_mcp_permission_denied":
                retry_prompt = (
                    "[Automatic retry notice 1/1: the previous attempt failed by invoking an MCP tool "
                    "(`call_mcp_tool` / Playwright) in headless mode. DO NOT invoke MCP tools; complete your work "
                    "using only file/terminal tools and deliver your response.]\n\n"
                    + retry_prompt
                )
            retry_timeout = triage.get("suggested_timeout_seconds") or timeout_s
            retry_req = replace(
                prepared.request,
                prompt=retry_prompt,
                root_run_id=root_run_id,
                parent_run_id=run_record.get("parent_run_id"),
                resume_run_id=None,
                supersedes_run_id=run_id,
                timeout_seconds=retry_timeout,
                auto_retry_on_recoverable_failure=False,
                retry_count=existing_retry_count + 1,
            )
            try:
                retry_prepared = await asyncio.to_thread(
                    prepare_delegation, retry_req, db=hub_db, env=prepared.env_snapshot
                )
            except (GuardrailError, WorktreeError, ValueError, RuntimeError) as exc:
                await asyncio.to_thread(
                    hub_db.append_event,
                    run_id,
                    "warning",
                    f"Auto-retry blocked by guardrail: {str(exc)[:130]}",
                    {"auto_retry_blocked": str(exc)},
                )
            else:
                await asyncio.to_thread(
                    hub_db.create_message,
                    root_run_id=root_run_id,
                    project_id=run_record["project_id"],
                    from_run_id=run_id,
                    from_label="Auto-Retry (1/1)",
                    to_target="director",
                    kind="handoff",
                    body=(
                        f"Automatic retry (1/{MAX_AUTO_RETRIES}) launched as {retry_prepared.run_id} "
                        f"to supersede recoverable failure {run_id} ({triage.get('failure_category')}, "
                        f"timeout={retry_timeout}s)."
                    ),
                )
                # Return `retry_prepared` iteratively so this attempt exits cleanly and releases its slot FIRST!
                return ((await asyncio.to_thread(hub_db.get_run, run_id)) or updated or run_record), retry_prepared

    return ((await asyncio.to_thread(hub_db.get_run, run_id)) or updated or run_record), None


async def execute_delegation(
    req: DelegateRequest,
    *,
    db: HubDB | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Execute a delegated CLI or API run, streaming normalized events into SQLite."""
    hub_db = db or HubDB()
    prepared = await asyncio.to_thread(prepare_delegation, req, db=hub_db, env=env)
    return await run_prepared_delegation(prepared, db=hub_db)


async def _terminate_pid_group_async(
    pid: int | None,
    *,
    expected_starttime: str | None = None,
    expected_provider: str | None = None,
    wait_kill: bool = False,
) -> bool:
    """Non-blocking async process-group termination (uses `asyncio.sleep`, never stalls the event loop)."""
    if not pid or pid <= 1:
        return False
    if expected_starttime or expected_provider:
        if not _proc_matches_identity(
            pid,
            expected_starttime=expected_starttime,
            expected_provider=expected_provider,
        ):
            return False

    sent = False
    try:
        os.killpg(pid, signal.SIGTERM)
        sent = True
    except ProcessLookupError:
        return False
    except PermissionError:
        try:
            os.kill(pid, signal.SIGTERM)
            sent = True
        except Exception:
            return False

    if sent and wait_kill:
        try:
            for _ in range(8):
                if not _pgroup_has_live_members(
                    pid, expected_starttime=expected_starttime, expected_provider=expected_provider
                ):
                    return True
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            # Escalate immediately to SIGKILL on cancellation so zero subprocesses leak on shutdown!
            if _pgroup_has_live_members(
                pid, expected_starttime=expected_starttime, expected_provider=expected_provider
            ):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except PermissionError:
                    with contextlib.suppress(OSError):
                        os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            raise
        if _pgroup_has_live_members(
            pid, expected_starttime=expected_starttime, expected_provider=expected_provider
        ):
            try:
                os.killpg(pid, signal.SIGKILL)
            except PermissionError:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    return sent


def _terminate_pid_group(
    pid: int | None,
    *,
    expected_starttime: str | None = None,
    expected_provider: str | None = None,
    wait_kill: bool = False,
) -> bool:
    if not pid or pid <= 1:
        return False
    if expected_starttime or expected_provider:
        if not _proc_matches_identity(
            pid,
            expected_starttime=expected_starttime,
            expected_provider=expected_provider,
        ):
            return False

    sent = False
    try:
        os.killpg(pid, signal.SIGTERM)
        sent = True
    except ProcessLookupError:
        return False
    except PermissionError:
        try:
            os.kill(pid, signal.SIGTERM)
            sent = True
        except Exception:
            return False

    if sent and wait_kill:
        for _ in range(8):
            if not _pgroup_has_live_members(
                pid, expected_starttime=expected_starttime, expected_provider=expected_provider
            ):
                return True
            time.sleep(0.05)
        if _pgroup_has_live_members(
            pid, expected_starttime=expected_starttime, expected_provider=expected_provider
        ):
            try:
                os.killpg(pid, signal.SIGKILL)
            except PermissionError:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    return sent


def _resolve_daemon_url(hub_url: str | None = None) -> str:
    if hub_url and hub_url.strip():
        candidate = hub_url.strip().rstrip("/")
    else:
        env_url = os.environ.get("KADVORA_PM_URL", "").strip()
        if env_url:
            candidate = env_url.rstrip("/")
        else:
            host = os.environ.get("KADVORA_PM_HOST", "127.0.0.1").strip() or "127.0.0.1"
            port = os.environ.get("KADVORA_PM_PORT", "4310").strip() or "4310"
            candidate = f"http://{host}:{port}"

    parsed = urlparse(candidate)
    host_low = (parsed.hostname or "").strip().lower()
    try:
        port_num = parsed.port
    except ValueError as exc:
        raise ValueError(f"Invalid port in Hub daemon URL ('{candidate}').") from exc
    if (
        parsed.scheme != "http"
        or host_low not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or (port_num is not None and not (1 <= port_num <= 65535))
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            f"Hub daemon URL rejected for security ('{candidate}'): "
            "only http://127.0.0.1:<port>, http://localhost:<port>, or http://[::1]:<port> is allowed."
        )
    return candidate


def _verify_daemon_db_identity(
    base_url: str,
    *,
    db: HubDB,
    auto_start: bool = True,
) -> None:
    """Verify the target Hub daemon is healthy AND connected to the exact same `db_id` (prevents test leaks).

    When `auto_start=True` and the local loopback daemon is unreachable for the current default DB path,
    attempts a single race-free `ensure_server_running()` boot before retrying `/api/health`.
    """
    expected_db_id = db.get_db_id()

    def _probe_health() -> dict[str, Any]:
        resp = httpx.get(f"{base_url}/api/health", timeout=2.0)
        resp.raise_for_status()
        return resp.json()

    try:
        health = _probe_health()
    except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError, OSError) as exc:
        parsed = urlparse(base_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 4310
        same_default_db = db.db_path.resolve() == get_db_path().resolve()
        can_boot = auto_start and same_default_db and host in {"127.0.0.1", "localhost"}
        if not can_boot:
            raise RuntimeError(
                f"No active Hub daemon found at {base_url} for parallel async tasks (`--async` / `wait=False`). "
                "Start the local server with `pm start` and try again."
            ) from exc
        try:
            ensure_server_running(host=host, port=port)
            health = _probe_health()
        except Exception as boot_exc:
            raise RuntimeError(
                f"No active Hub daemon found at {base_url} and auto-start failed ({boot_exc}). "
                "Start the local server with `pm start` and try again."
            ) from boot_exc
    except Exception as exc:
        raise RuntimeError(
            f"No active Hub daemon found at {base_url} for parallel async tasks (`--async` / `wait=False`). "
            "Start the local server with `pm start` and try again."
        ) from exc

    remote_db_id = str(health.get("db_id") or "")
    if remote_db_id != expected_db_id:
        raise RuntimeError(
            f"Hub daemon at {base_url} uses a different database (db_id={remote_db_id or 'unknown'} != {expected_db_id}). "
            "Run `pm restart` or use `wait=True` to avoid mixing instances."
        )


def dispatch_async_via_daemon(
    req: DelegateRequest,
    *,
    db: HubDB | None = None,
    hub_url: str | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Enqueue a delegated task on the local Hub daemon (`wait=False` / `--async`) and return after admission.

    Verifies loopback URL + `db_id` on `/api/health`, authenticates with `X-Kadvora-Token`, and explicitly forwards
    `PM_PARENT_RUN_ID` / `PM_ROOT_RUN_ID` so child-depth & anti-cycle guardrails remain intact over HTTP.
    """
    hub_db = db or HubDB()
    base_url = _resolve_daemon_url(hub_url)
    _verify_daemon_db_identity(base_url, db=hub_db)

    proc_env = dict(os.environ if env is None else env)
    parent_run_id = req.parent_run_id or proc_env.get("PM_PARENT_RUN_ID") or None
    root_run_id = req.root_run_id or proc_env.get("PM_ROOT_RUN_ID") or None
    caller_label = req.caller_label or proc_env.get("PM_CALLER_LABEL") or "Director Async"

    payload: dict[str, Any] = {
        "provider": req.provider,
        "task_title": req.task_title,
        "prompt": req.prompt,
        "project_path": str(Path(req.project_path).expanduser().resolve()),
        "model": req.model,
        "effort": req.effort,
        "mode": req.mode,
        "isolation": req.isolation,
        "sandbox": req.sandbox,
        "role_name": req.role_name,
        "caller_label": caller_label,
        "root_run_id": root_run_id,
        "parent_run_id": parent_run_id,
        "supersedes_run_id": req.supersedes_run_id,
        "timeout_seconds": req.timeout_seconds,
        "stall_timeout_seconds": req.stall_timeout_seconds,
        "max_budget_usd": req.max_budget_usd,
        "autonomy_profile": req.autonomy_profile,
        "auto_retry_on_recoverable_failure": req.auto_retry_on_recoverable_failure,
        "allow_paid_api": bool(req.allow_paid_api),
    }
    token = get_or_create_auth_token()
    try:
        resp = httpx.post(
            f"{base_url}/api/delegate",
            json=payload,
            headers={"X-Kadvora-Token": token},
            timeout=15.0,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(
            f"Connection error dispatching async task to {base_url}: {exc}"
        ) from exc
    if resp.status_code == 409:
        detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise GuardrailError(str(detail))
    if resp.status_code == 400:
        detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise ValueError(str(detail))
    if not resp.is_success:
        raise RuntimeError(f"Error dispatching async task to {base_url} (HTTP {resp.status_code}): {resp.text[:300]}")
    body = resp.json()
    body["async"] = True
    return body


def resume_async_via_daemon(
    run_id: str,
    prompt: str,
    *,
    caller_label: str = "Director Async",
    parent_run_id: str | None = None,
    root_run_id: str | None = None,
    db: HubDB | None = None,
    hub_url: str | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Enqueue a multi-turn resume on the local Hub daemon (`wait=False` / `--async`) and return after admission."""
    hub_db = db or HubDB()
    base_url = _resolve_daemon_url(hub_url)
    _verify_daemon_db_identity(base_url, db=hub_db)

    proc_env = dict(os.environ if env is None else env)
    eff_parent = parent_run_id or proc_env.get("PM_PARENT_RUN_ID") or None
    eff_root = root_run_id or proc_env.get("PM_ROOT_RUN_ID") or None
    eff_caller = caller_label or proc_env.get("PM_CALLER_LABEL") or "Director Async"

    token = get_or_create_auth_token()
    try:
        resp = httpx.post(
            f"{base_url}/api/runs/{run_id}/resume",
            json={
                "prompt": prompt,
                "caller_label": eff_caller,
                "parent_run_id": eff_parent,
                "root_run_id": eff_root,
            },
            headers={"X-Kadvora-Token": token},
            timeout=15.0,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(
            f"Connection error resuming async task on {base_url}: {exc}"
        ) from exc
    if resp.status_code == 409:
        detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise GuardrailError(str(detail))
    if resp.status_code in (400, 404):
        detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        raise ValueError(str(detail))
    if not resp.is_success:
        raise RuntimeError(f"Error resuming async task on {base_url} (HTTP {resp.status_code}): {resp.text[:300]}")
    body = resp.json()
    body["async"] = True
    return body


def _cleanup_orphaned_starting_worktree(run: dict[str, Any]) -> None:
    """Clean any deterministic `.pm-worktrees/<run_id>` directory left behind by a crash mid-`starting`."""
    if run.get("isolation") != "worktree":
        return
    proj_root_raw = str(run.get("project_root_path") or "").strip()
    if not proj_root_raw:
        return
    repo_root = find_repo_root(Path(proj_root_raw))
    if not repo_root:
        return
    candidate_wt = repo_root / ".pm-worktrees" / str(run["id"])
    if not candidate_wt.exists():
        return
    branch_name = run.get("branch_name")
    if not branch_name:
        detected = get_current_branch(candidate_wt)
        if detected and detected.startswith("agents/"):
            branch_name = detected
    with contextlib.suppress(Exception):
        discard_worktree(repo_root, worktree_path=candidate_wt, branch_name=branch_name)


def reconcile_orphan_runs(
    db: HubDB | None = None,
    *,
    self_orphan_grace_seconds: float = 5.0,
) -> int:
    """Paginated reconciliation of stale `queued`/`starting`/`running` delegated runs whose owner process died."""
    hub_db = db or HubDB()
    reconciled = 0
    my_pid = os.getpid()
    my_st = _read_proc_starttime(my_pid)
    now_dt = datetime.now(UTC)

    for run in hub_db.iter_active_delegated_runs(batch_size=200):
        run_id = run["id"]
        if (
            run_id in _ACTIVE_PROCS
            or run_id in _ACTIVE_TASKS
            or run_id in _ACTIVE_LOCAL_RUNS
            or run_id in _RESERVED_LOCAL_RUNS
        ):
            continue
        if run.get("origin") in {"director", "subagent"} or run.get("isolation") == "external":
            continue

        status = str(run.get("status") or "")
        owner_pid = run.get("owner_pid")
        owner_starttime = run.get("owner_starttime")
        if owner_pid:
            owner_alive = _proc_matches_identity(
                int(owner_pid),
                expected_starttime=owner_starttime,
                ignore_zombie=True,
            )
            # Detect leaked self-owned runs (e.g. crashed/abandoned task in THIS process outside active/reserved sets)
            if owner_alive and int(owner_pid) == my_pid and (not owner_starttime or owner_starttime == my_st):
                ts_raw = str(run.get("updated_at") or run.get("started_at") or "")
                try:
                    age_s = (now_dt - datetime.fromisoformat(ts_raw)).total_seconds()
                except Exception:
                    age_s = self_orphan_grace_seconds
                if age_s >= self_orphan_grace_seconds:
                    owner_alive = False
            if owner_alive:
                # Owned by another still-living CLI/MCP process (e.g. standalone `pm delegate`) — never touch!
                continue
            # Owner process is confirmed dead (or leaked in this process)! Stop any surviving child session cleanly.
            child_pid = run.get("pid")
            child_st = run.get("pid_starttime")
            if child_pid:
                _terminate_pid_group(
                    int(child_pid),
                    expected_starttime=child_st,
                    expected_provider=None if child_st else run.get("provider"),
                    wait_kill=True,
                )
            if status == "starting":
                _cleanup_orphaned_starting_worktree(run)
            msg = (
                "Queue interrupted (owner process stopped before starting the task)."
                if status == "queued"
                else "Process interrupted (server restarted or shut down while the agent was still active)."
            )
            hub_db.finalize_run(
                run_id,
                {
                    "status": "failed",
                    "finished_at": utc_now(),
                    "error_message": msg,
                },
            )
            hub_db.append_event(run_id, "error", msg, {"reconciled": True, "prior_status": status})
            auto_triage_failed_run(run_id, db=hub_db, notify_director=True)
            reconciled += 1
            continue

        # Legacy rows without `owner_pid`: preserve previous subprocess-liveness check
        if status == "queued":
            continue
        pid = run.get("pid")
        starttime = run.get("pid_starttime")
        alive = bool(
            pid
            and _proc_matches_identity(
                int(pid),
                expected_starttime=starttime,
                expected_provider=None if starttime else run.get("provider"),
            )
        )
        if not alive:
            if status == "starting":
                _cleanup_orphaned_starting_worktree(run)
            msg = "Process interrupted (server restarted or shut down while the agent was still active)."
            hub_db.finalize_run(
                run_id,
                {
                    "status": "failed",
                    "finished_at": utc_now(),
                    "error_message": msg,
                },
            )
            hub_db.append_event(run_id, "error", msg, {"reconciled": True, "prior_status": status})
            auto_triage_failed_run(run_id, db=hub_db, notify_director=True)
            reconciled += 1
    if reconciled > 0:
        _notify_slot_waiters()
    return reconciled


def kill_run(run_id: str, reason: str = "Stopped by user", *, db: HubDB | None = None) -> dict[str, Any]:
    """Atomically transition an active run to `killed`, terminate its process/API task, and record partial diff."""
    hub_db = db or HubDB()
    claimed, transitioned = hub_db.claim_run_kill(run_id, reason)
    if not claimed:
        raise ValueError(f"Run not found: {run_id}")

    proc = _ACTIVE_PROCS.get(run_id)
    terminated = False
    if proc and proc.returncode is None:
        terminated = _terminate_pid_group(
            proc.pid,
            expected_starttime=claimed.get("pid_starttime"),
            wait_kill=True,
        )
    elif claimed.get("pid"):
        terminated = _terminate_pid_group(
            int(claimed["pid"]),
            expected_starttime=claimed.get("pid_starttime"),
            expected_provider=None if claimed.get("pid_starttime") else claimed.get("provider"),
            wait_kill=True,
        )

    active_task = _ACTIVE_TASKS.get(run_id)
    if active_task is not None and not active_task.done():
        try:
            task_loop = active_task.get_loop()
            if task_loop.is_running():
                task_loop.call_soon_threadsafe(active_task.cancel)
            else:
                active_task.cancel()
        except RuntimeError:
            active_task.cancel()
        terminated = True

    diff_stat, diff_full = (claimed.get("git_diff_stat", ""), claimed.get("git_diff", ""))
    if claimed.get("worktree_path") and Path(claimed["worktree_path"]).exists():
        diff_stat, diff_full = capture_worktree_diff(
            Path(claimed["worktree_path"]),
            base_commit=claimed.get("base_commit"),
        )

    if transitioned:
        hub_db.append_event(
            run_id,
            "error",
            f"Agent stopped (Kill): {reason}",
            {"terminated_process": terminated, "reason": reason},
        )

    updated = hub_db.update_run(
        run_id,
        {
            "git_diff_stat": diff_stat,
            "git_diff": diff_full,
        },
    )
    _notify_slot_waiters()
    return updated or claimed


def _classify_failure(
    run: dict[str, Any],
    dedup_errors: list[str],
    *,
    timeout_s: int | None = None,
) -> dict[str, Any]:
    """Classify failure root cause, recoverability, and actionable remediation recommendation."""
    run_id = run["id"]
    provider = run.get("provider") or "agy"
    model = run.get("model") or "default"
    isolation = run.get("isolation") or "readonly"
    combined = "\n".join([str(run.get("error_message") or ""), *dedup_errors]).lower()

    if any(
        token in combined
        for token in (
            'required the "mcp" permission',
            "mcp permission",
            "interactive mcp permission",
            "permiso interactivo de mcp",
            "call_mcp_tool",
        )
    ):
        has_diff = bool(str(run.get("git_diff_stat") or "").strip())
        if has_diff:
            return {
                "failure_category": "headless_mcp_permission_denied",
                "recoverable": False,
                "suggested_timeout_seconds": None,
                "recommendation": (
                    "Worker attempted to invoke an MCP tool (e.g. Playwright) in headless mode after editing files. "
                    "The worktree retains changes on disk: review and verify the existing diff instead of re-running "
                    "from scratch, then close this card with `resolve_failed_run` after integrating."
                ),
                "rule_hint": (
                    f"- **Do not invoke MCP tools in headless workers ({provider}/{model})**: "
                    f"delegated workers should validate via terminal tests/builds and leave Playwright/MCP to the Director or a QA subagent."
                ),
            }
        return {
            "failure_category": "headless_mcp_permission_denied",
            "recoverable": True,
            "suggested_timeout_seconds": None,
            "recommendation": (
                f"Worker attempted to invoke an interactive MCP tool (`call_mcp_tool`) in headless mode. "
                f"Relaunch with `--supersedes {run_id}` explicitly instructing it not to invoke MCP/Playwright."
            ),
            "rule_hint": (
                f"- **Do not invoke MCP tools in headless workers ({provider}/{model})**: "
                f"delegated workers must avoid `call_mcp_tool`/Playwright in headless mode."
            ),
        }

    if any(
        token in combined
        for token in (
            'required the "command" permission',
            'required the "shell" permission',
            'required the "write" permission',
            "no output produced",
            "interactive command permission",
            "interactive permission",
            "permiso interactivo",
            "silently aborted after invoking",
            "abortó silenciosamente tras invocar",
            "auto-denied",
            "not allowed in plan mode",
        )
    ):
        if isolation == "readonly":
            return {
                "failure_category": "headless_permission_denied",
                "recoverable": True,
                "suggested_timeout_seconds": None,
                "recommendation": (
                    f"Worker in `readonly` mode attempted to run a terminal command in headless mode (auto-denied). "
                    f"Relaunch with `--supersedes {run_id}` without terminal commands or switch to `--isolation worktree` if shell access is required."
                ),
                "rule_hint": (
                    f"- **Avoid terminal commands in `--isolation readonly` ({provider}/{model})**: "
                    f"in headless `plan/readonly` mode commands are auto-denied; limit the prompt to file reads or delegate in `worktree`."
                ),
            }
        autonomy_now = str(run.get("autonomy_profile") or "").strip().lower()
        if autonomy_now == "project_autonomous":
            return {
                "failure_category": "headless_permission_denied",
                "recoverable": False,
                "suggested_timeout_seconds": None,
                "recommendation": (
                    f"Permission denied in headless mode under `project_autonomous` (sandbox/deny rule or tool not covered by `command(*)`). "
                    f"Inspect the last invoked tool and any partial diff, then relaunch with a scoped command using `--supersedes {run_id}`."
                ),
                "rule_hint": (
                    f"- **Headless permissions for {run.get('role_name') or 'worker'} ({provider}/{model})**: "
                    f"under `project_autonomous` only safe worktree commands are allowed; avoid interactive tools or denied commands."
                ),
            }
        return {
            "failure_category": "headless_permission_denied",
            "recoverable": False,
            "suggested_timeout_seconds": None,
            "recommendation": (
                f"Interactive permission denied in headless mode. Switch project autonomy to `project_autonomous` "
                f"(`pm project autonomy project_autonomous`) and relaunch with `--supersedes {run_id}`."
            ),
            "rule_hint": (
                f"- **Headless permissions for {run.get('role_name') or 'worker'} ({provider}/{model})**: "
                f"use the `project_autonomous` profile in worktrees so tests/linters run without interactive blocks."
            ),
        }

    if (
        "worker stalled" in combined
        or "no activity" in combined
        or "worker atascado" in combined
        or "sin actividad" in combined
    ):
        match = re.search(r"(?:no\s+activity|sin\s+actividad)\s*\((\d+)s\)", combined)
        prev_stall = int(match.group(1)) if match else (timeout_s or 300)
        suggested_timeout = min(max(prev_stall * 2, prev_stall + 180), 1800)
        return {
            "failure_category": "stalled_no_output",
            "recoverable": True,
            "suggested_timeout_seconds": suggested_timeout,
            "recommendation": (
                f"Worker was stopped automatically after stalling with no output ({prev_stall}s). "
                f"Relaunch with `--supersedes {run_id} --timeout {suggested_timeout}` or narrow the task scope."
            ),
            "rule_hint": (
                f"- **Prevent output stalls in {run.get('role_name') or 'worker'} ({provider}/{model})**: "
                f"scope files and prompt in '{run['task_title'][:70]}' so the worker emits continuous progress."
            ),
        }

    if (
        "timeout exceeded" in combined
        or "timeout excedido" in combined
        or "timed out" in combined
        or (run.get("exit_code") == -15 and "timeout" in combined)
    ):
        detected_timeout = timeout_s
        if detected_timeout is None:
            match = re.search(r"timeout\s+(?:exceeded|excedido)\s*\((\d+)s\)", combined)
            if match:
                detected_timeout = int(match.group(1))
        prev_t = detected_timeout if (detected_timeout and detected_timeout > 0) else 300
        suggested_timeout = min(max(prev_t * 2, prev_t + 180), 1800)
        return {
            "failure_category": "timeout",
            "recoverable": True,
            "suggested_timeout_seconds": suggested_timeout,
            "recommendation": (
                f"Timeout exceeded ({prev_t}s). Relaunch with `--supersedes {run_id} --timeout {suggested_timeout}` "
                f"or split the scope into smaller subtasks."
            ),
            "rule_hint": (
                f"- **Tune timeout and scope for {run.get('role_name') or 'worker'} ({provider}/{model})**: "
                f"task '{run['task_title'][:70]}' hit {prev_t}s; use `--timeout {suggested_timeout}` or narrow target files."
            ),
        }

    if re.search(
        r"\b(http\s*(429|502|503|504)|status[=:\s]+(429|502|503|504)|error\s*(429|502|503|504))\b",
        combined,
    ) or any(
        token in combined
        for token in (
            "rate limit",
            "too many requests",
            "overloaded",
            "temporarily unavailable",
            "connection reset",
            "broken pipe",
            "readtimeout",
        )
    ):
        return {
            "failure_category": "transient_api_error",
            "recoverable": True,
            "suggested_timeout_seconds": None,
            "recommendation": (
                f"Transient network or quota error on {provider}/{model}. "
                f"Relaunch with `--supersedes {run_id}` or switch to another model/provider."
            ),
            "rule_hint": None,
        }

    if re.search(r"\b(http\s*(401|403)|status[=:\s]+(401|403)|error\s*(401|403))\b", combined) or any(
        token in combined
        for token in (
            "unknown model",
            "invalid model",
            "model not found",
            "unauthorized",
            "api key",
            "unrecognized arguments",
            "unknown option",
            "not found in path",
            "no encontrado en path",
        )
    ):
        return {
            "failure_category": "config_or_model_error",
            "recoverable": False,
            "suggested_timeout_seconds": None,
            "recommendation": (
                f"Model, flag, or credential error on {provider}. Check `pm roster --json` "
                f"and relaunch with `--supersedes {run_id}` using a valid model."
            ),
            "rule_hint": None,
        }

    if (
        "process interrupted" in combined
        or "server restarted" in combined
        or "queue interrupted" in combined
        or "proceso interrumpido" in combined
        or "servidor se reinició" in combined
    ):
        return {
            "failure_category": "process_interrupted",
            "recoverable": False,
            "suggested_timeout_seconds": None,
            "recommendation": (
                f"Process interrupted by server restart or shutdown. Relaunch with `--supersedes {run_id}` "
                f"or close the card via `resolve_failed_run`."
            ),
            "rule_hint": None,
        }

    return {
        "failure_category": "execution_error",
        "recoverable": False,
        "suggested_timeout_seconds": None,
        "recommendation": (
            f"Execution failure on {provider}/{model}. Review the Post-Mortem, relaunch with `--supersedes {run_id}`, "
            f"or resolve cleanly with `resolve_failed_run` if already covered."
        ),
        "rule_hint": None,
    }


def _build_retry_cli_hint(run: dict[str, Any], suggested_timeout: int | None) -> str:
    parts = [
        "pm delegate",
        f"--provider {run.get('provider') or 'agy'}",
        f"--role {run.get('role_name') or 'worker'}",
        f"--isolation {run.get('isolation') or 'readonly'}",
        f"--supersedes {run['id']}",
    ]
    if run.get("model"):
        parts.append(f"--model {run['model']}")
    if suggested_timeout:
        parts.append(f"--timeout {suggested_timeout}")
    parts.append(f"--task {shlex.quote(str(run.get('task_title') or 'Retry')[:80])}")
    parts.append('"<prompt>"')
    return " ".join(parts)


def generate_postmortem(
    run_id: str,
    *,
    save_as_lesson: bool = False,
    timeout_s: int | None = None,
    db: HubDB | None = None,
) -> dict[str, Any]:
    """Build a structured failure/kill post-mortem with root cause, recommendation, and AGENTS.md rule snippet."""
    hub_db = db or HubDB()
    run = hub_db.get_run(run_id)
    if not run:
        raise ValueError(f"Run not found: {run_id}")

    events = hub_db.list_events(run_id, limit=400)
    error_events = [e for e in events if e["kind"] in {"error", "stderr"}]
    tool_events = [e for e in events if e["kind"] in {"tool_call", "subagent_spawn"}]

    recent_errors = [e["title"] for e in error_events[-6:] if e.get("title")]
    if run.get("error_message"):
        recent_errors.append(run["error_message"])

    # Deduplicate keeping order
    dedup_errors = list(dict.fromkeys(err.strip() for err in recent_errors if err.strip()))
    last_tools = [e["title"] for e in tool_events[-5:]]

    diagnosis = _classify_failure(run, dedup_errors, timeout_s=timeout_s)

    if run["status"] == "killed":
        root_cause = f"Manually stopped ({run.get('error_message') or 'no reason specified'})."
    elif dedup_errors:
        root_cause = f"Failure in {run['provider']} ({run['model'] or 'default'}): {dedup_errors[0][:240]}"
    else:
        root_cause = f"Run ended with status '{run['status']}' (exit_code={run.get('exit_code')})."

    # Build concise, actionable rule suggestion
    scope_hint = f"{run['role_name']} tasks" if run.get("role_name") else "delegations"
    rule_snippet = diagnosis.get("rule_hint") or (
        f"- **Avoid in {scope_hint} ({run['provider']}/{run['model'] or 'default'})**: "
        f"validate context and commands before closing changes after failure in '{run['task_title']}' "
        f"({dedup_errors[0][:140] if dedup_errors else run['status']})."
    )

    if run.get("resumed_from_run_id") and run.get("provider_session_id"):
        suggested_retry_cmd = f'pm resume {run_id} "<prompt>"'
        diagnosis["recommendation"] = (
            f"Review this failed turn and use `pm resume {run_id}` to continue in the same session. "
            "Automatic retry is disabled for resumed turns."
        )
    else:
        suggested_retry_cmd = _build_retry_cli_hint(run, diagnosis.get("suggested_timeout_seconds"))

    report: dict[str, Any] = {
        "run_id": run_id,
        "project_id": run["project_id"],
        "project_name": run.get("project_name", ""),
        "task_title": run["task_title"],
        "provider": run["provider"],
        "model": run["model"],
        "status": run["status"],
        "branch_name": run.get("branch_name"),
        "worktree_path": run.get("worktree_path"),
        "failure_category": diagnosis["failure_category"],
        "recoverable": bool(diagnosis["recoverable"]),
        "root_cause": root_cause,
        "recommendation": diagnosis["recommendation"],
        "suggested_timeout_seconds": diagnosis.get("suggested_timeout_seconds"),
        "suggested_retry_command": suggested_retry_cmd,
        "errors": dedup_errors,
        "last_tools": last_tools,
        "git_diff_stat": run.get("git_diff_stat", ""),
        "suggested_lesson_title": f"Post-mortem: {run['task_title'][:80]}",
        "suggested_rule_snippet": rule_snippet,
        "generated_at": utc_now(),
    }

    hub_db.update_run(
        run_id,
        {
            "auto_postmortem_done": 1,
            "auto_triage_json": json.dumps(report, ensure_ascii=False),
        },
    )

    if save_as_lesson:
        lesson = hub_db.create_lesson(
            project_id=run["project_id"],
            run_id=run_id,
            title=report["suggested_lesson_title"],
            root_cause=root_cause,
            rule_snippet=rule_snippet,
        )
        report["saved_lesson"] = lesson

    return report


def auto_triage_failed_run(
    run_id: str,
    *,
    timeout_s: int | None = None,
    db: HubDB | None = None,
    notify_director: bool = True,
) -> dict[str, Any]:
    """Run structured auto-triage on a failed worker and deliver an automatic alert to the Director's inbox."""
    hub_db = db or HubDB()
    run = hub_db.get_run(run_id)
    if not run:
        raise ValueError(f"Run not found: {run_id}")

    report = generate_postmortem(run_id, save_as_lesson=False, timeout_s=timeout_s, db=hub_db)
    hub_db.append_event(
        run_id,
        "warning",
        f"Auto-triage ({report['failure_category']}): {report['recommendation'][:130]}",
        {
            "failure_category": report["failure_category"],
            "recoverable": report["recoverable"],
            "suggested_timeout_seconds": report.get("suggested_timeout_seconds"),
        },
    )

    if notify_director:
        msg_body = (
            f"Worker failure {run_id} ({run['provider']}/{run['model'] or 'default'} · role {run.get('role_name') or 'worker'} · "
            f"project {run.get('project_name') or run['project_id']}): {report['root_cause']} "
            f"| Recommendation: {report['recommendation']} "
        )
        if not run.get("resumed_from_run_id"):
            msg_body += (
                f"| Clean closure: pass `--supersedes {run_id}` when retrying or call `resolve_failed_run(run_id='{run_id}', resolution='superseded'|'dismissed')`."
            )
        msg = hub_db.create_message(
            root_run_id=str(run.get("root_run_id") or run_id),
            project_id=run["project_id"],
            from_run_id=run_id,
            from_label=f"Auto-Triage · {run.get('role_name') or 'worker'}",
            to_target="director",
            kind="blocker",
            body=msg_body,
        )
        report["director_message_id"] = msg["id"]

    return report


def merge_run_with_lock(
    run_id: str,
    *,
    squash: bool = False,
    cleanup: bool = True,
    db: HubDB | None = None,
) -> dict[str, Any]:
    """Serialize logical merge validation, Git integration, and DB completion under one repository lock."""
    hub_db = db or HubDB()
    initial = hub_db.validate_run_mergeable(run_id)
    repo_root = Path(initial["project_root_path"])
    with repo_git_lock(repo_root):
        run = hub_db.validate_run_mergeable(run_id)
        res = merge_agent_branch(
            repo_root,
            branch_name=run["branch_name"],
            target_branch=run["base_branch"],
            worktree_path=Path(run["worktree_path"]) if run.get("worktree_path") else None,
            base_commit=run.get("base_commit"),
            run_id=run_id,
            squash=squash,
            cleanup=cleanup,
        )
        updates: dict[str, Any] = {"merged_at": utc_now()}
        if "_final_diff" in res:
            updates["git_diff"] = res.pop("_final_diff")
            updates["git_diff_stat"] = res.pop("_final_diff_stat", "")
        if "_final_diff_manifest" in res:
            manifest = res.pop("_final_diff_manifest")
            if isinstance(manifest, list):
                updates["git_diff_manifest"] = json.dumps(manifest, ensure_ascii=False)
        hub_db.update_run(run_id, updates)
        if res.get("worktree_cleaned"):
            hub_db.clear_worktree_path(run.get("worktree_path"), fallback_run_id=run_id)
        hub_db.append_event(run_id, "status", f"Merge completed into {run['base_branch']}", res)
        return res


def discard_run_with_lock(
    run_id: str,
    *,
    db: HubDB | None = None,
) -> dict[str, Any]:
    """Serialize logical discard validation, backup snapshot/removal, and DB clearing under one repository lock."""
    hub_db = db or HubDB()
    initial = hub_db.validate_run_discardable(run_id)
    repo_root = Path(initial["project_root_path"])
    with repo_git_lock(repo_root):
        run = hub_db.validate_run_discardable(run_id)
        res = discard_worktree(
            repo_root,
            worktree_path=Path(run["worktree_path"]) if run.get("worktree_path") else None,
            branch_name=run.get("branch_name"),
        )
        hub_db.clear_worktree_path(run.get("worktree_path"), fallback_run_id=run_id)
        hub_db.append_event(run_id, "status", "Worktree discarded (with backup ref)", res)
        return res


__all__ = [
    "DelegateRequest",
    "GuardrailError",
    "MAX_AUTO_RETRIES",
    "PreparedDelegation",
    "WorktreeError",
    "abandon_prepared_run",
    "auto_triage_failed_run",
    "check_guardrails",
    "discard_run_with_lock",
    "dispatch_async_via_daemon",
    "execute_delegation",
    "generate_postmortem",
    "kill_run",
    "merge_run_with_lock",
    "prepare_delegation",
    "reconcile_orphan_runs",
    "resume_async_via_daemon",
    "run_prepared_delegation",
]
