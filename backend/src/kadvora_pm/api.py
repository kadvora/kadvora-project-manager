"""FastAPI REST + SSE server and SPA static host for the reusable local Kadvora Project Manager."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .config import detect_providers, load_local_env, load_roster, save_roster
from .db import HubDB, utc_now
from .quotas import discover_live_models, get_all_quotas, invalidate_quota_cache
from .routing import build_routing_snapshot
from .runner import (
    DelegateRequest,
    GuardrailError,
    PreparedDelegation,
    WorktreeError,
    abandon_prepared_run,
    discard_run_with_lock,
    generate_postmortem,
    kill_run,
    merge_run_with_lock,
    prepare_delegation,
    reconcile_orphan_runs,
    run_prepared_delegation,
)
from .security import (
    get_or_create_auth_token,
    validate_project_path,
    validate_roster_payload,
)
from .server_ctl import strip_pm_env
from .sync import append_global_lesson, sync_all_clis
from .worktree import preview_worktree_diff

logger = logging.getLogger("kadvora_pm.api")

STATIC_DIR = Path(__file__).resolve().parent / "static"
SSE_TICKET_TTL_SECONDS = 300.0
SSE_TICKET_MAX_ENTRIES = 256


class CreateRunPayload(BaseModel):
    provider: str
    task_title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1)
    project_path: str = "."
    model: str | None = None
    effort: str | None = None
    mode: str | None = None
    isolation: str | None = None
    sandbox: bool = True
    role_name: str = "worker"
    caller_label: str = "Web Dashboard"
    root_run_id: str | None = None
    parent_run_id: str | None = None
    supersedes_run_id: str | None = None
    timeout_seconds: int | None = Field(default=None, ge=10, le=7200)
    stall_timeout_seconds: int | None = Field(default=None, ge=0, le=3600)
    max_budget_usd: float | None = Field(default=None, gt=0, le=10000)
    autonomy_profile: str | None = None
    auto_retry_on_recoverable_failure: bool | None = None
    allow_paid_api: bool = False


class UpdateProjectAutonomyPayload(BaseModel):
    autonomy_profile: str = Field(min_length=1, max_length=40)
    auto_retry_on_recoverable_failure: bool | None = None


class UpdateProjectPolicyPayload(BaseModel):
    autonomy_profile: str | None = Field(default=None, min_length=1, max_length=40)
    auto_retry_on_recoverable_failure: bool | None = None


class UpdateProjectPayload(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    icon: str | None = Field(default=None, max_length=40)
    color: str | None = Field(default=None, max_length=24)
    autonomy_profile: str | None = Field(default=None, min_length=1, max_length=40)
    auto_retry_on_recoverable_failure: bool | None = None


class ResolveRunPayload(BaseModel):
    resolution: str = Field(default="superseded", min_length=1, max_length=32)
    superseded_by_run_id: str | None = None
    note: str = Field(default="", max_length=500)
    actor_label: str = Field(default="Web Dashboard", max_length=80)


class RegisterExternalRunPayload(BaseModel):
    project_path: str = "."
    task_title: str = Field(min_length=1, max_length=200)
    role_name: str = ""
    origin: str = ""  # "director" | "subagent" (auto-resolved from role if empty)
    provider: str = "agy"
    model: str = ""
    effort: str = ""
    billing_type: str = ""
    prompt: str = ""
    caller_label: str = "Director"
    root_run_id: str | None = None
    parent_run_id: str | None = None
    kanban_column: str | None = None
    branch_name: str | None = None
    supersedes_run_id: str | None = None


class UpdateExternalRunPayload(BaseModel):
    progress_note: str = ""
    task_title: str | None = None
    role_name: str | None = None
    kanban_column: str | None = None
    summary: str | None = None
    git_diff_stat: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None


class CompleteExternalRunPayload(BaseModel):
    status: str = "done"  # "done" | "failed" | "killed"
    summary: str = ""
    error_message: str = ""
    git_diff_stat: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None


class ResumeRunPayload(BaseModel):
    prompt: str = Field(min_length=1)
    caller_label: str = "Web Dashboard"
    parent_run_id: str | None = None
    root_run_id: str | None = None


class KillRunPayload(BaseModel):
    reason: str = "Stopped from dashboard"


class PostMortemPayload(BaseModel):
    save_as_lesson: bool = False


class MergePayload(BaseModel):
    squash: bool = False
    cleanup: bool = True


class MessagePayload(BaseModel):
    from_label: str = "Director"
    to_target: str = "all"
    body: str = Field(min_length=1)
    kind: str = "note"
    from_run_id: str | None = None


class BoardPayload(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1)
    updated_by_label: str = "Director"
    updated_by_run_id: str | None = None


class LessonPayload(BaseModel):
    project_id: str
    title: str = Field(min_length=1)
    root_cause: str = Field(min_length=1)
    rule_snippet: str = Field(min_length=1)
    run_id: str | None = None
    scope: str = "project"


class ApplyLessonPayload(BaseModel):
    scope: str = "project"


class KanbanColumnPayload(BaseModel):
    project_id: str
    title: str = Field(min_length=1, max_length=60)
    subtitle: str = Field(default="", max_length=120)
    color: str = "indigo"
    slug: str | None = None
    position: int | None = None
    created_by: str = "User"


class MoveRunColumnPayload(BaseModel):
    column_slug: str | None = None


class ArchiveRunPayload(BaseModel):
    archived: bool = True


class RosterUpdatePayload(BaseModel):
    roster: dict[str, Any]


class TemplateStepPayload(BaseModel):
    role_name: str = Field(min_length=1, max_length=40)
    provider: str = "agy"
    model: str = ""
    isolation: str = "worktree"
    parallel_group: int = Field(default=1, ge=1, le=20)
    task_title: str = Field(min_length=1, max_length=200)
    prompt_template: str = Field(min_length=1)


class CreateTemplatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=400)
    category: str = Field(default="custom", max_length=40)
    default_budget_usd: float | None = Field(default=None, gt=0, le=10000)
    steps: list[TemplateStepPayload] = Field(min_length=1, max_length=12)
    kanban_columns: list[dict[str, str]] = Field(default_factory=list)
    board_agreements: list[dict[str, str]] = Field(default_factory=list)


class LaunchTemplatePayload(BaseModel):
    project_path: str = Field(min_length=1)
    goal: str = Field(min_length=1, max_length=1200)
    max_budget_usd: float | None = Field(default=None, gt=0, le=10000)
    provider_override: str | None = None
    autonomy_profile: str | None = None
    caller_label: str = "Director · Template"


# Keep strong references to background tasks spawned from the UI
_BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()


def _track_task(task: asyncio.Task[Any]) -> None:
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)


def create_app(
    db: HubDB | None = None,
    *,
    auth_token: str | None = None,
    require_auth: bool = True,
) -> FastAPI:
    load_local_env()
    resolved_token = get_or_create_auth_token(override=auth_token)
    shared_db: HubDB | None = db
    sse_tickets: dict[str, float] = {}

    def get_db() -> HubDB:
        nonlocal shared_db
        if shared_db is None:
            shared_db = HubDB()
        return shared_db

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            hub_db = await asyncio.to_thread(get_db)
            await asyncio.to_thread(reconcile_orphan_runs, hub_db)
        except Exception:
            logger.exception("Error reconciling orphan runs on startup")

        async def _catalog_refresh_loop() -> None:
            from .catalog import is_catalog_stale, refresh_model_catalog

            await asyncio.sleep(2.5)
            while True:
                try:
                    if is_catalog_stale():
                        await asyncio.to_thread(refresh_model_catalog, force=False)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.debug("Background model catalog check skipped", exc_info=True)
                await asyncio.sleep(6 * 3600)

        if not os.environ.get("PYTEST_CURRENT_TEST"):
            cat_task = asyncio.create_task(_catalog_refresh_loop())
            _BACKGROUND_TASKS.add(cat_task)
            cat_task.add_done_callback(_BACKGROUND_TASKS.discard)

        try:
            yield
        finally:
            pending = [t for t in list(_BACKGROUND_TASKS) if not t.done()]
            if pending:
                for t in pending:
                    t.cancel()
                _done, still_pending = await asyncio.wait(pending, timeout=2.2)
                if still_pending:
                    logger.warning(
                        "Some background tasks (%d) did not finish within 2.2s during shutdown.",
                        len(still_pending),
                    )

    app = FastAPI(title="Kadvora Project Manager", version=__version__, lifespan=_lifespan)
    app.state.auth_token = resolved_token

    def _prune_tickets(now: float) -> None:
        expired = [k for k, exp in sse_tickets.items() if exp <= now]
        for k in expired:
            sse_tickets.pop(k, None)
        while len(sse_tickets) >= SSE_TICKET_MAX_ENTRIES:
            oldest = min(sse_tickets, key=sse_tickets.__getitem__)
            sse_tickets.pop(oldest, None)

    @app.middleware("http")
    async def _local_auth_middleware(request: Request, call_next: Any) -> Any:
        if not require_auth:
            return await call_next(request)
        path = request.url.path
        if not path.startswith("/api/") or request.method == "OPTIONS" or path == "/api/health":
            return await call_next(request)

        header_token = request.headers.get("X-Kadvora-Token", "")
        if header_token and secrets.compare_digest(header_token, resolved_token):
            return await call_next(request)

        if path == "/api/events/stream":
            ticket = request.query_params.get("ticket", "")
            now = time.monotonic()
            if ticket and sse_tickets.get(ticket, 0.0) > now:
                return await call_next(request)

        return JSONResponse(
            status_code=401,
            content={"detail": "Unauthorized: missing or invalid X-Kadvora-Token."},
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4310",
            "http://localhost:4310",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Kadvora-Token", "Accept"],
        expose_headers=["X-Hub-Revision", "X-Hub-Epoch"],
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"],
    )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "db_id": get_db().get_db_id()}

    @app.get("/api/auth/check")
    def auth_check() -> dict[str, bool]:
        return {"authenticated": True}

    @app.post("/api/auth/sse-ticket")
    def create_sse_ticket() -> dict[str, Any]:
        now = time.monotonic()
        _prune_tickets(now)
        ticket = secrets.token_urlsafe(24)
        sse_tickets[ticket] = now + SSE_TICKET_TTL_SECONDS
        return {"ticket": ticket, "expires_in": int(SSE_TICKET_TTL_SECONDS)}

    @app.get("/api/roster")
    def get_roster_endpoint(probe_versions: bool = False) -> dict[str, Any]:
        roster = load_roster()
        prov_objs = detect_providers(roster=roster, probe_versions=probe_versions)
        routing = build_routing_snapshot(roster=roster, providers=prov_objs, db=get_db())
        return {
            "providers": routing["providers"],
            "guardrails": roster.get("guardrails", {}),
            "recommended_by_role": routing["recommended_by_role"],
            "recommended_by_tier": routing["recommended_by_tier"],
            "model_intelligence": routing["model_intelligence"],
            "catalog_status": routing["catalog_status"],
            "paid_api_protection": routing["paid_api_protection"],
            "affinity_policy": routing["affinity_policy"],
            "retired_models": routing["retired_models"],
            "roster": roster,
        }

    @app.put("/api/roster")
    def put_roster_endpoint(payload: RosterUpdatePayload) -> dict[str, Any]:
        try:
            validated = validate_roster_payload(payload.roster)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        save_roster(validated)
        invalidate_quota_cache()
        roster = load_roster()
        providers = [p.to_dict() for p in detect_providers(roster=roster)]
        return {"status": "saved", "providers": providers, "roster": roster}

    @app.post("/api/roster/discover")
    def discover_roster_models_endpoint() -> dict[str, Any]:
        discovered = discover_live_models()
        roster = load_roster()
        providers_cfg = roster.setdefault("providers", {})
        updated_ids: list[str] = []
        for pid, models_list in discovered.items():
            if pid in providers_cfg and isinstance(providers_cfg[pid], dict):
                ids = [m["id"] for m in models_list]
                if ids:
                    providers_cfg[pid]["models"] = ids
                    cur_default = str(providers_cfg[pid].get("default_model") or "").strip()
                    if not cur_default or (pid == "agy" and cur_default not in ids):
                        preferred = None
                        if cur_default:
                            cur_low = cur_default.lower()
                            preferred = next((m for m in ids if f"-{cur_low}-high" in m.lower()), None) or next(
                                (m for m in ids if cur_low in m.lower()), None
                            )
                        if not preferred and pid == "lutheos":
                            preferred = next((m for m in ids if "deepseek-v4.1-flash-abliterated" in m), None)
                        if not preferred and pid in {"openrouter", "openuncensored"}:
                            preferred = next((m for m in ids if "deepseek-v4.1-flash-1214" in m), None)
                        providers_cfg[pid]["default_model"] = preferred or ids[0]
                    updated_ids.append(pid)
        if updated_ids:
            save_roster(roster)
        providers = [p.to_dict() for p in detect_providers(roster=roster)]
        return {
            "status": "ok",
            "updated_providers": updated_ids,
            "discovered": discovered,
            "providers": providers,
            "roster": roster,
        }

    @app.get("/api/quotas")
    def quotas_endpoint(refresh: bool = False) -> dict[str, Any]:
        return get_all_quotas(force_refresh=refresh)

    @app.post("/api/sync")
    def run_sync_endpoint(sync_all: bool = False) -> dict[str, Any]:
        actions = [a.to_dict() for a in sync_all_clis(sync_all=sync_all)]
        return {"status": "ok", "actions": actions}

    @app.get("/api/projects")
    def list_projects_endpoint() -> list[dict[str, Any]]:
        return get_db().list_projects()

    @app.put("/api/projects/{project_id}/autonomy")
    def update_project_autonomy_endpoint(
        project_id: str,
        payload: UpdateProjectAutonomyPayload,
    ) -> dict[str, Any]:
        try:
            proj = get_db().update_project_autonomy(
                project_id,
                payload.autonomy_profile,
                auto_retry_on_recoverable_failure=payload.auto_retry_on_recoverable_failure,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "updated", "project": proj}

    @app.put("/api/projects/{project_id}/policy")
    def update_project_policy_endpoint(
        project_id: str,
        payload: UpdateProjectPolicyPayload,
    ) -> dict[str, Any]:
        try:
            proj = get_db().update_project_policy(
                project_id,
                autonomy_profile=payload.autonomy_profile,
                auto_retry_on_recoverable_failure=payload.auto_retry_on_recoverable_failure,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "updated", "project": proj}

    @app.patch("/api/projects/{project_id}")
    def update_project_endpoint(
        project_id: str,
        payload: UpdateProjectPayload,
    ) -> dict[str, Any]:
        try:
            proj = get_db().update_project(
                project_id,
                name=payload.name,
                icon=payload.icon,
                color=payload.color,
                autonomy_profile=payload.autonomy_profile,
                auto_retry_on_recoverable_failure=payload.auto_retry_on_recoverable_failure,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "updated", "project": proj}

    @app.get("/api/projects/discover")
    def discover_projects_endpoint() -> list[dict[str, Any]]:
        """List registered projects plus Git/workspace directories inside ~/projects for quick selection."""
        registered = get_db().list_projects()
        seen: dict[str, dict[str, Any]] = {}
        for p in registered:
            rp = str(Path(p["root_path"]).expanduser().resolve())
            seen[rp] = {
                "name": p["name"],
                "root_path": rp,
                "is_git": (Path(rp) / ".git").exists(),
                "registered": True,
            }

        projects_root = Path.home() / "projects"
        skip_names = {".git", "node_modules", ".venv", "__pycache__", ".pm-worktrees", "dist", "build"}
        if projects_root.exists() and projects_root.is_dir():
            for child in sorted(projects_root.iterdir(), key=lambda x: x.name.lower()):
                if not child.is_dir() or child.name.startswith(".") or child.name in skip_names:
                    continue
                if (child / ".git").exists():
                    rp = str(child.resolve())
                    seen.setdefault(
                        rp,
                        {"name": child.name, "root_path": rp, "is_git": True, "registered": False},
                    )
                    continue
                # Check depth-2 project folders (e.g. ~/projects/kadvora/project-manager)
                found_nested = False
                try:
                    for sub in sorted(child.iterdir(), key=lambda x: x.name.lower()):
                        if not sub.is_dir() or sub.name.startswith(".") or sub.name in skip_names:
                            continue
                        if (sub / ".git").exists() or (sub / "pyproject.toml").exists() or (sub / "package.json").exists():
                            found_nested = True
                            rp = str(sub.resolve())
                            seen.setdefault(
                                rp,
                                {
                                    "name": f"{child.name}/{sub.name}",
                                    "root_path": rp,
                                    "is_git": (sub / ".git").exists(),
                                    "registered": False,
                                },
                            )
                except OSError:
                    pass
                if not found_nested:
                    rp = str(child.resolve())
                    seen.setdefault(
                        rp,
                        {"name": child.name, "root_path": rp, "is_git": False, "registered": False},
                    )

        return sorted(seen.values(), key=lambda x: (not x["registered"], x["name"].lower()))

    @app.get("/api/runs")
    def list_runs_endpoint(
        response: Response,
        project_id: str | None = None,
        status: str | None = None,
        provider: str | None = None,
        root_run_id: str | None = None,
        limit: int = Query(default=100, ge=1, le=500),
        light: bool = False,
        dashboard: bool = False,
        history_project: str | None = None,
        offset: int = Query(default=0, ge=0),
    ) -> list[dict[str, Any]]:
        if dashboard and any((project_id, status, provider, root_run_id)):
            raise HTTPException(400, "Dashboard mode uses history_project and global live work.")
        runs, rev, epoch = get_db().list_runs_with_revision(
            project_id=project_id,
            status=status,
            provider=provider,
            root_run_id=root_run_id,
            limit=limit,
            light=light,
            dashboard=dashboard,
            history_project=history_project,
            offset=offset,
        )
        response.headers["X-Hub-Revision"] = str(rev)
        if epoch:
            response.headers["X-Hub-Epoch"] = epoch
        return runs

    @app.get("/api/runs/{run_id}")
    def get_run_endpoint(run_id: str) -> dict[str, Any]:
        hub_db = get_db()
        run = hub_db.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
        events = hub_db.list_events(run_id, limit=500)
        return {"run": run, "events": events}

    async def _spawn_delegated_run(payload: CreateRunPayload) -> dict[str, Any]:
        hub_db = get_db()
        roster = await asyncio.to_thread(load_roster)

        try:
            safe_dir = await asyncio.to_thread(validate_project_path, payload.project_path, db=hub_db, roster=roster)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        req = DelegateRequest(
            provider=payload.provider,
            task_title=payload.task_title,
            prompt=payload.prompt,
            project_path=str(safe_dir),
            model=payload.model,
            effort=payload.effort,
            mode=payload.mode,
            isolation=payload.isolation,
            sandbox=payload.sandbox,
            role_name=payload.role_name,
            caller_label=payload.caller_label,
            root_run_id=payload.root_run_id,
            parent_run_id=payload.parent_run_id,
            supersedes_run_id=payload.supersedes_run_id,
            timeout_seconds=payload.timeout_seconds,
            stall_timeout_seconds=payload.stall_timeout_seconds,
            max_budget_usd=payload.max_budget_usd,
            autonomy_profile=payload.autonomy_profile,
            auto_retry_on_recoverable_failure=payload.auto_retry_on_recoverable_failure,
            allow_paid_api=payload.allow_paid_api,
        )

        # Prepare in worker thread with clean env (no inherited PM_* vars) so errors return immediately without blocking event loop
        try:
            prepared = await asyncio.to_thread(prepare_delegation, req, db=hub_db, env=strip_pm_env())
        except GuardrailError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (WorktreeError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        async def _runner() -> None:
            try:
                await run_prepared_delegation(prepared, db=hub_db)
            except Exception as exc:
                logger.exception("Unexpected error running %s", prepared.run_id)
                await asyncio.to_thread(
                    hub_db.finalize_run,
                    prepared.run_id,
                    {
                        "status": "failed",
                        "finished_at": utc_now(),
                        "error_message": str(exc)[:600],
                    },
                )
                await asyncio.to_thread(
                    hub_db.append_event, prepared.run_id, "error", str(exc)[:160], {"exception": repr(exc)}
                )

        try:
            task = asyncio.create_task(_runner())
            _track_task(task)
        except BaseException as exc:
            await asyncio.to_thread(abandon_prepared_run, prepared, reason=str(exc), db=hub_db)
            raise
        return {
            "status": "started",
            "run_status": prepared.run_record.get("status", "queued"),
            "run_id": prepared.run_id,
            "root_run_id": prepared.run_record["root_run_id"],
            "supersedes_run_id": prepared.run_record.get("supersedes_run_id"),
            "provider": prepared.provider_id,
            "task_title": payload.task_title,
        }

    @app.post("/api/runs")
    async def create_run_endpoint(payload: CreateRunPayload) -> dict[str, Any]:
        return await _spawn_delegated_run(payload)

    @app.post("/api/delegate")
    async def delegate_run_endpoint(payload: CreateRunPayload) -> dict[str, Any]:
        return await _spawn_delegated_run(payload)

    @app.post("/api/runs/{run_id}/resolve")
    def resolve_failed_run_endpoint(run_id: str, payload: ResolveRunPayload) -> dict[str, Any]:
        try:
            updated = get_db().resolve_failed_run(
                run_id,
                resolution=payload.resolution,
                superseded_by_run_id=payload.superseded_by_run_id,
                note=payload.note,
                actor_label=payload.actor_label,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "resolved", "run": updated}

    @app.post("/api/runs/external")
    def register_external_run_endpoint(payload: RegisterExternalRunPayload) -> dict[str, Any]:
        hub_db = get_db()
        try:
            safe_dir = validate_project_path(payload.project_path, db=hub_db, roster=load_roster())
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        try:
            run = hub_db.register_external_run(
                project_path=safe_dir,
                task_title=payload.task_title,
                role_name=payload.role_name,
                origin=payload.origin,
                provider=payload.provider,
                model=payload.model,
                effort=payload.effort,
                billing_type=payload.billing_type,
                prompt=payload.prompt,
                caller_label=payload.caller_label,
                root_run_id=payload.root_run_id,
                parent_run_id=payload.parent_run_id,
                kanban_column=payload.kanban_column,
                branch_name=payload.branch_name,
                supersedes_run_id=payload.supersedes_run_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "registered", "run": run}

    @app.patch("/api/runs/{run_id}/external")
    def update_external_run_endpoint(run_id: str, payload: UpdateExternalRunPayload) -> dict[str, Any]:
        try:
            run = get_db().update_external_run(
                run_id,
                progress_note=payload.progress_note,
                task_title=payload.task_title,
                role_name=payload.role_name,
                kanban_column=payload.kanban_column,
                summary=payload.summary,
                git_diff_stat=payload.git_diff_stat,
                input_tokens=payload.input_tokens,
                output_tokens=payload.output_tokens,
                cached_tokens=payload.cached_tokens,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": "updated", "run": run}

    @app.post("/api/runs/{run_id}/complete")
    def complete_external_run_endpoint(run_id: str, payload: CompleteExternalRunPayload) -> dict[str, Any]:
        try:
            run = get_db().complete_external_run(
                run_id,
                status=payload.status,
                summary=payload.summary,
                error_message=payload.error_message,
                git_diff_stat=payload.git_diff_stat,
                input_tokens=payload.input_tokens,
                output_tokens=payload.output_tokens,
                cached_tokens=payload.cached_tokens,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"status": "completed", "run": run}

    @app.post("/api/runs/{run_id}/resume")
    async def resume_run_endpoint(run_id: str, payload: ResumeRunPayload) -> dict[str, Any]:
        hub_db = get_db()
        prev = await asyncio.to_thread(hub_db.get_run, run_id)
        if not prev:
            raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
        if not prev.get("provider_session_id"):
            raise HTTPException(
                status_code=400,
                detail="This run did not capture a resumable provider session_id.",
            )

        prev_title = str(prev.get("task_title") or "")
        follow_title = (
            prev_title
            if prev_title.startswith(("Continuación:", "Follow-up:"))
            else f"Follow-up: {prev_title}"
        )
        req = DelegateRequest(
            provider=prev["provider"],
            task_title=follow_title,
            prompt=payload.prompt,
            project_path=prev.get("project_root_path") or ".",
            role_name=prev.get("role_name", "worker"),
            caller_label=payload.caller_label,
            parent_run_id=payload.parent_run_id,
            root_run_id=payload.root_run_id,
            resume_run_id=run_id,
        )

        try:
            prepared = await asyncio.to_thread(prepare_delegation, req, db=hub_db, env=strip_pm_env())
        except GuardrailError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (WorktreeError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        async def _runner() -> None:
            try:
                await run_prepared_delegation(prepared, db=hub_db)
            except Exception as exc:
                logger.exception("Error inesperado reanudando run %s", prepared.run_id)
                await asyncio.to_thread(
                    hub_db.finalize_run,
                    prepared.run_id,
                    {
                        "status": "failed",
                        "finished_at": utc_now(),
                        "error_message": str(exc)[:600],
                    },
                )
                await asyncio.to_thread(
                    hub_db.append_event, prepared.run_id, "error", str(exc)[:160], {"exception": repr(exc)}
                )

        try:
            task = asyncio.create_task(_runner())
            _track_task(task)
        except BaseException as exc:
            await asyncio.to_thread(abandon_prepared_run, prepared, reason=str(exc), db=hub_db)
            raise
        return {"status": "resuming", "run_id": prepared.run_id, "resumed_from": run_id}

    @app.post("/api/runs/{run_id}/kill")
    def kill_run_endpoint(run_id: str, payload: KillRunPayload) -> dict[str, Any]:
        try:
            return kill_run(run_id, reason=payload.reason, db=get_db())
        except ValueError as exc:
            msg = str(exc)
            if "not found" in msg.lower() or "no encontrado" in msg.lower():
                raise HTTPException(status_code=404, detail=msg) from exc
            raise HTTPException(status_code=409, detail=msg) from exc

    @app.post("/api/runs/{run_id}/postmortem")
    def postmortem_endpoint(run_id: str, payload: PostMortemPayload) -> dict[str, Any]:
        try:
            return generate_postmortem(
                run_id,
                save_as_lesson=payload.save_as_lesson,
                db=get_db(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/runs/{run_id}/diff-preview")
    def diff_preview_endpoint(run_id: str, squash: bool = False) -> dict[str, Any]:
        hub_db = get_db()
        run = hub_db.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
        proj_root = Path(run["project_root_path"]) if run.get("project_root_path") else Path(".")
        already_merged = bool(run.get("merged_at") or hub_db.find_merged_run_in_lineage(run_id))
        # Once integrated, render the persisted historical diff rather than live post-merge edits from a kept worktree
        wt_path = Path(run["worktree_path"]) if (run.get("worktree_path") and not already_merged) else None
        stored_manifest: list[dict[str, Any]] | None = None
        raw_manifest = run.get("git_diff_manifest") or ""
        if raw_manifest:
            try:
                parsed_manifest = json.loads(raw_manifest)
                if isinstance(parsed_manifest, list):
                    stored_manifest = parsed_manifest
            except (ValueError, TypeError):
                stored_manifest = None
        preview = preview_worktree_diff(
            proj_root,
            worktree_path=wt_path,
            branch_name=run.get("branch_name"),
            target_branch=run.get("base_branch"),
            base_commit=run.get("base_commit"),
            stored_diff=run.get("git_diff") or "",
            stored_diff_stat=run.get("git_diff_stat") or "",
            stored_diff_manifest=stored_manifest,
            squash=squash,
        )
        preview["run_id"] = run_id
        preview["run_status"] = run.get("status", "")
        preview["already_merged"] = already_merged
        if already_merged:
            preview["can_merge"] = False
            preview["warnings"] = []
            preview["warning_codes"] = []
        else:
            try:
                hub_db.validate_run_mergeable(run_id)
            except ValueError as exc:
                preview["can_merge"] = False
                warnings_list = list(preview.get("warnings") or [])
                warning_codes_list = list(preview.get("warning_codes") or [])
                msg = str(exc)
                if msg not in warnings_list:
                    warnings_list.insert(0, msg)
                    code = str(getattr(exc, "code", "") or "merge_validation")
                    params = getattr(exc, "params", None)
                    entry: dict[str, Any] = {"code": code, "message": msg}
                    if isinstance(params, dict) and params:
                        entry["params"] = params
                    warning_codes_list.insert(0, entry)
                preview["warnings"] = warnings_list
                preview["warning_codes"] = warning_codes_list
        return preview

    @app.post("/api/runs/{run_id}/merge")
    def merge_run_endpoint(run_id: str, payload: MergePayload) -> dict[str, Any]:
        try:
            return merge_run_with_lock(
                run_id,
                squash=payload.squash,
                cleanup=payload.cleanup,
                db=get_db(),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, WorktreeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/runs/{run_id}/discard")
    def discard_run_endpoint(run_id: str) -> dict[str, Any]:
        try:
            return discard_run_with_lock(run_id, db=get_db())
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, WorktreeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/missions/{root_run_id}")
    def get_mission_endpoint(root_run_id: str, light: bool = False) -> dict[str, Any]:
        return get_db().get_mission_tree(root_run_id, light=light)

    @app.post("/api/missions/{root_run_id}/messages")
    def post_message_endpoint(root_run_id: str, payload: MessagePayload) -> dict[str, Any]:
        return get_db().create_message(
            root_run_id=root_run_id,
            from_run_id=payload.from_run_id,
            from_label=payload.from_label,
            to_target=payload.to_target,
            kind=payload.kind,
            body=payload.body,
        )

    @app.post("/api/missions/{root_run_id}/board")
    def post_board_endpoint(root_run_id: str, payload: BoardPayload) -> dict[str, Any]:
        return get_db().set_board_entry(
            root_run_id=root_run_id,
            key=payload.key,
            value=payload.value,
            updated_by_label=payload.updated_by_label,
            updated_by_run_id=payload.updated_by_run_id,
        )

    @app.get("/api/board")
    def list_board_endpoint(
        root_run_id: str | None = None,
        limit: int = Query(default=120, ge=1, le=300),
    ) -> list[dict[str, Any]]:
        return get_db().list_board_entries(root_run_id=root_run_id, limit=limit)

    @app.get("/api/messages")
    def list_messages_endpoint(
        root_run_id: str | None = None,
        project_id: str | None = None,
        to_target: str | None = None,
        limit: int = Query(default=60, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        return get_db().list_messages(
            root_run_id=root_run_id,
            project_id=project_id,
            to_target=to_target,
            limit=limit,
        )

    @app.get("/api/usage")
    def usage_endpoint(
        project_id: str | None = None,
        days: int = Query(default=30, ge=1, le=365),
        search: str = Query(default="", max_length=300),
        provider: str | None = None,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return get_db().get_usage_summary(
            project_id=project_id, days=days, search=search, provider=provider, limit=limit, offset=offset
        )

    @app.get("/api/usage/compare")
    def usage_compare_endpoint(
        project_id: str | None = None,
        days: int = Query(default=7, ge=1, le=90),
        normalize_prices: bool = Query(default=True),
    ) -> dict[str, Any]:
        return get_db().get_usage_comparison(
            days=days,
            project_id=project_id,
            normalize_prices=normalize_prices,
        )

    def _build_catalog_api_response() -> dict[str, Any]:
        from .catalog import get_catalog_status_summary
        from .routing import build_routing_snapshot, is_retired_model

        hub_db = get_db()
        roster = load_roster()
        prov_objs = detect_providers(roster=roster)
        routing = build_routing_snapshot(roster=roster, providers=prov_objs, db=hub_db)
        local_stats = hub_db.get_local_model_stats(days=60)

        active_pairs: set[tuple[str, str]] = set()
        ordered_pairs: list[tuple[str, str]] = []
        for card in routing.get("model_intelligence") or []:
            pid_low = str(card.get("provider") or "").lower()
            mid_str = str(card.get("model") or "")
            if pid_low and mid_str and not is_retired_model(mid_str, roster=roster):
                active_pairs.add((pid_low, mid_str))
                ordered_pairs.append((pid_low, mid_str))

        for p in prov_objs:
            pid_low = p.id.lower()
            if p.default_model and not is_retired_model(p.default_model, roster=roster):
                active_pairs.add((pid_low, p.default_model))
                ordered_pairs.append((pid_low, p.default_model))
            for m in p.models or []:
                if m and not is_retired_model(m, roster=roster):
                    if (pid_low, m) in local_stats:
                        active_pairs.add((pid_low, m))
                    ordered_pairs.append((pid_low, m))

        summary = get_catalog_status_summary(roster_models=ordered_pairs)
        for entry in summary["models"]:
            key = (entry["provider"].lower(), entry["model"])
            entry["is_active"] = key in active_pairs
            entry["local"] = local_stats.get(key) or {
                "sample_size": 0,
                "confident": False,
                "first_pass_success_rate": None,
                "median_equivalent_usd": None,
            }

        summary["models"].sort(
            key=lambda e: (
                0 if e.get("is_active") else 1,
                0 if (e.get("aa") and (e["aa"].get("intelligence_index") is not None or e["aa"].get("output_tokens_per_second") is not None)) else 1,
                -(int((e.get("local") or {}).get("sample_size") or 0)),
            )
        )
        return summary

    @app.get("/api/catalog")
    def get_catalog_endpoint() -> dict[str, Any]:
        return _build_catalog_api_response()

    @app.post("/api/catalog/refresh")
    async def refresh_catalog_endpoint() -> dict[str, Any]:
        from .catalog import refresh_model_catalog

        await asyncio.to_thread(refresh_model_catalog, force=True)
        return await asyncio.to_thread(_build_catalog_api_response)

    @app.get("/api/kanban/columns")
    def list_kanban_columns_endpoint(project_id: str | None = None) -> list[dict[str, Any]]:
        return get_db().list_kanban_columns(project_id=project_id)

    @app.post("/api/kanban/columns")
    def create_kanban_column_endpoint(payload: KanbanColumnPayload) -> dict[str, Any]:
        hub_db = get_db()
        if not hub_db.get_project(payload.project_id):
            raise HTTPException(status_code=404, detail=f"Project not found: {payload.project_id}")
        try:
            return hub_db.create_kanban_column(
                project_id=payload.project_id,
                title=payload.title,
                subtitle=payload.subtitle,
                color=payload.color,
                slug=payload.slug,
                position=payload.position,
                created_by=payload.created_by,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/kanban/columns/{column_id}")
    def delete_kanban_column_endpoint(column_id: str) -> dict[str, Any]:
        try:
            removed = get_db().delete_kanban_column(column_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "deleted", "column": removed}

    @app.post("/api/runs/{run_id}/kanban")
    def move_run_kanban_endpoint(run_id: str, payload: MoveRunColumnPayload) -> dict[str, Any]:
        hub_db = get_db()
        if not hub_db.get_run(run_id):
            raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
        try:
            updated = hub_db.move_run_kanban_column(run_id, payload.column_slug)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "moved", "run": updated}

    @app.post("/api/runs/{run_id}/archive")
    def archive_run_endpoint(run_id: str, payload: ArchiveRunPayload | None = None) -> dict[str, Any]:
        hub_db = get_db()
        if not hub_db.get_run(run_id):
            raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
        archived = payload.archived if payload is not None else True
        updated = hub_db.set_run_archived(run_id, archived=archived)
        return {"status": "archived" if archived else "restored", "run": updated}

    @app.get("/api/lessons")
    def list_lessons_endpoint(
        project_id: str | None = None,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        return get_db().list_lessons(project_id=project_id, include_global=include_global)

    @app.get("/api/lessons/search")
    def search_lessons_endpoint(
        q: str = "",
        project_id: str | None = None,
        include_global: bool = True,
        limit: int = Query(default=5, ge=1, le=25),
    ) -> list[dict[str, Any]]:
        return get_db().search_lessons(q, project_id=project_id, include_global=include_global, limit=limit)

    @app.post("/api/lessons")
    def create_lesson_endpoint(payload: LessonPayload) -> dict[str, Any]:
        return get_db().create_lesson(
            project_id=payload.project_id,
            run_id=payload.run_id,
            title=payload.title,
            root_cause=payload.root_cause,
            rule_snippet=payload.rule_snippet,
            scope=payload.scope,
        )

    @app.post("/api/lessons/{lesson_id}/apply")
    def apply_lesson_endpoint(
        lesson_id: str,
        payload: ApplyLessonPayload | None = None,
    ) -> dict[str, Any]:
        hub_db = get_db()
        lesson = hub_db.get_lesson(lesson_id)
        if not lesson:
            raise HTTPException(status_code=404, detail=f"Lesson not found: {lesson_id}")
        target_scope = payload.scope if payload is not None else "project"

        if target_scope == "global":
            try:
                global_path = append_global_lesson(lesson["rule_snippet"])
                actions = sync_all_clis()
            except OSError as exc:
                raise HTTPException(
                    status_code=500,
                    detail=f"Could not save/sync global lesson: {exc}",
                ) from exc
            hub_db.mark_lesson_applied_global(lesson_id)
            return {
                "status": "applied_global",
                "scope": "global",
                "path": str(global_path),
                "synced": [a.to_dict() for a in actions],
            }

        project_root = Path(lesson["project_root_path"]).expanduser().resolve()
        if not project_root.exists() or not project_root.is_dir():
            raise HTTPException(
                status_code=400,
                detail=f"Project directory no longer exists: {project_root}",
            )
        agents_md = project_root / "AGENTS.md"
        try:
            existing = agents_md.read_text(encoding="utf-8") if agents_md.exists() else "# AGENTS.md\n"
            snippet = lesson["rule_snippet"].strip()
            if snippet not in existing:
                section_header = "## Lessons Learned (Kadvora Project Manager)"
                known_headers = (
                    section_header,
                    "## Lessons Learned (Kadvora Hub)",
                    "## Lecciones aprendidas (Kadvora Hub)",
                )
                if any(header in existing for header in known_headers):
                    new_text = existing.rstrip() + f"\n{snippet}\n"
                else:
                    new_text = existing.rstrip() + f"\n\n{section_header}\n\n{snippet}\n"
                agents_md.write_text(new_text, encoding="utf-8")
        except OSError as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Could not write to {agents_md}: {exc}",
            ) from exc
        hub_db.mark_lesson_applied(lesson_id)
        return {"status": "applied", "scope": "project", "path": str(agents_md)}

    @app.get("/api/templates")
    def list_templates_endpoint() -> list[dict[str, Any]]:
        return get_db().list_templates()

    @app.post("/api/templates")
    def create_template_endpoint(payload: CreateTemplatePayload) -> dict[str, Any]:
        try:
            return get_db().create_template(
                name=payload.name,
                description=payload.description,
                category=payload.category,
                default_budget_usd=payload.default_budget_usd,
                steps=[s.model_dump() for s in payload.steps],
                kanban_columns=payload.kanban_columns,
                board_agreements=payload.board_agreements,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/templates/{template_id}")
    def delete_template_endpoint(template_id: str) -> dict[str, Any]:
        try:
            removed = get_db().delete_template(template_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "deleted", "template": removed}

    @app.post("/api/templates/{template_id}/launch")
    async def launch_template_endpoint(
        template_id: str,
        payload: LaunchTemplatePayload,
    ) -> dict[str, Any]:
        hub_db = get_db()
        tpl = await asyncio.to_thread(hub_db.get_template, template_id)
        if not tpl:
            raise HTTPException(status_code=404, detail=f"Template not found: {template_id}")

        roster = await asyncio.to_thread(load_roster)
        try:
            safe_dir = await asyncio.to_thread(validate_project_path, payload.project_path, db=hub_db, roster=roster)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        steps = tpl.get("steps") or []
        if not steps:
            raise HTTPException(status_code=400, detail="Template contains no executable steps.")

        limit = int(roster.get("guardrails", {}).get("max_runs_per_tree", 8))
        if len(steps) > limit:
            raise HTTPException(409, f"Template needs {len(steps)} runs. Mission limit is {limit}.")

        detected = await asyncio.to_thread(detect_providers, roster=roster)
        available = {p.id: p for p in detected if p.available}
        override = (payload.provider_override or "").strip().lower()
        for step in steps:
            provider = override or str(step.get("provider") or "agy").strip().lower()
            isolation = step.get("isolation") or "worktree"
            if provider not in available:
                raise HTTPException(400, f"Provider '{provider}' unavailable. Choose a provider explicitly.")
            if isolation not in {"readonly", "worktree", "inplace"}:
                raise HTTPException(400, f"Unsupported isolation: {isolation}")
            if available[provider].kind == "api" and isolation != "readonly":
                raise HTTPException(400, f"API provider '{provider}' supports readonly steps only.")

        proj = await asyncio.to_thread(hub_db.upsert_project, safe_dir)
        for col in tpl.get("kanban_columns") or []:
            if isinstance(col, dict) and col.get("title"):
                await asyncio.to_thread(
                    hub_db.create_kanban_column,
                    project_id=proj["id"],
                    title=str(col["title"]),
                    subtitle=str(col.get("subtitle") or ""),
                    color=str(col.get("color") or "indigo"),
                    created_by=f"Template · {tpl['name'][:24]}",
                )

        effective_budget = (
            payload.max_budget_usd
            if payload.max_budget_usd is not None
            else tpl.get("default_budget_usd")
        )
        goal_clean = payload.goal.strip()

        references: list[str] = []

        def _build_step_req(step: dict[str, Any], root_id: str | None) -> DelegateRequest:
            original = str(step.get("provider") or "agy").strip().lower()
            prov = override or original
            raw_model = str(step.get("model") or "").strip()
            model_arg = raw_model if raw_model and prov == original else None
            title = str(step.get("task_title") or "{{goal}}").replace("{{goal}}", goal_clean)[:195]
            prompt_txt = str(step.get("prompt_template") or "{{goal}}").replace("{{goal}}", goal_clean)
            if references and step.get("isolation") == "readonly" and available[prov].kind == "cli":
                prompt_txt += (
                    "\n\nReview the following earlier worktrees as read-only data. "
                    "Distinguish static review from tests actually executed. "
                    "Report inaccessible changes explicitly.\n" + "\n".join(references)
                )
            return DelegateRequest(
                provider=prov,
                task_title=title,
                prompt=prompt_txt,
                project_path=str(safe_dir),
                model=model_arg,
                isolation=str(step.get("isolation") or "worktree"),
                role_name=str(step.get("role_name") or "worker"),
                caller_label=payload.caller_label,
                root_run_id=root_id,
                max_budget_usd=effective_budget,
                autonomy_profile=payload.autonomy_profile,
            )

        # Group steps into ordered waves by parallel_group
        wave_map: dict[int, list[dict[str, Any]]] = {}
        for st in steps:
            g = int(st.get("parallel_group") or 1)
            wave_map.setdefault(g, []).append(st)
        ordered_waves = [wave_map[k] for k in sorted(wave_map.keys())]

        clean_env = strip_pm_env()

        def _release(batch: list[PreparedDelegation], reason: str) -> None:
            for prep in batch:
                try:
                    abandon_prepared_run(prep, reason=reason, db=hub_db)
                except Exception:
                    logger.exception("Could not release template reservation %s", prep.run_id)

        def _prepare_wave(wave: list[dict[str, Any]], root: str | None) -> list[PreparedDelegation]:
            batch: list[PreparedDelegation] = []
            first = root is None
            try:
                for step in wave:
                    prep = prepare_delegation(_build_step_req(step, root), db=hub_db, env=clean_env)
                    batch.append(prep)
                    if root is None:
                        root = prep.run_record["root_run_id"]
                if first:
                    for agr in tpl.get("board_agreements") or []:
                        if isinstance(agr, dict) and agr.get("key") and agr.get("value"):
                            hub_db.set_board_entry(
                                root_run_id=root,
                                key=str(agr["key"]),
                                value=str(agr["value"]).replace("{{goal}}", goal_clean),
                                updated_by_label=f"Template · {tpl['name']}",
                            )
                return batch
            except BaseException as exc:
                _release(batch, str(exc))
                raise

        async def _reserve(wave: list[dict[str, Any]], root: str | None = None) -> list[PreparedDelegation]:
            # Cancelling the caller cannot stop SQLite admissions on a worker thread.
            pending = asyncio.create_task(asyncio.to_thread(_prepare_wave, wave, root))
            try:
                return await asyncio.shield(pending)
            except asyncio.CancelledError:
                batch = await pending
                await asyncio.to_thread(_release, batch, "Launch cancelled")
                raise

        try:
            wave1_prepared = await _reserve(ordered_waves[0])
        except GuardrailError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (WorktreeError, ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        mission_root_id = wave1_prepared[0].run_record["root_run_id"]

        async def _block(reason: str) -> None:
            await asyncio.to_thread(
                hub_db.create_message,
                root_run_id=mission_root_id,
                from_label=f"Template · {tpl['name']}",
                to_target="director",
                kind="blocker",
                body=f"Pipeline stopped: {reason[:500]}",
            )

        async def _pipeline_runner() -> None:
            batch = wave1_prepared
            try:
                for index, wave in enumerate(ordered_waves):
                    if index:
                        if effective_budget:
                            budget = await asyncio.to_thread(hub_db.get_tree_budget_status, mission_root_id)
                            if budget["status"] == "exceeded":
                                await _block("mission budget exceeded")
                                return
                        batch = await _reserve(wave, mission_root_id)

                    results = await asyncio.gather(
                        *(run_prepared_delegation(p, db=hub_db) for p in batch),
                        return_exceptions=True,
                    )
                    failures = []
                    for prep, result in zip(batch, results, strict=True):
                        if not isinstance(result, dict) or result.get("status") != "done":
                            status = result.get("status") if isinstance(result, dict) else "execution error"
                            failures.append(f"{prep.run_id} ({status})")
                            if not isinstance(result, dict):
                                await asyncio.to_thread(_release, [prep], "Execution error")
                        elif result.get("worktree_path"):
                            reference = {
                                "run": result.get("id", prep.run_id),
                                "branch": result.get("branch_name"),
                                "worktree": result["worktree_path"],
                                "diff_stat": (result.get("git_diff_stat") or "")[:800],
                            }
                            references.append(json.dumps(reference, ensure_ascii=False))
                    if failures:
                        await _block(", ".join(failures))
                        return
            except Exception as exc:
                logger.exception("Error running template pipeline %s", template_id)
                await _block(str(exc))

        pipeline = _pipeline_runner()
        try:
            task = asyncio.create_task(pipeline)
        except BaseException as exc:
            pipeline.close()
            await asyncio.to_thread(_release, wave1_prepared, str(exc))
            raise
        _track_task(task)
        return {
            "status": "launched",
            "template_id": template_id,
            "template_name": tpl["name"],
            "root_run_id": mission_root_id,
            "total_steps": len(steps),
            "wave_count": len(ordered_waves),
            "first_wave_run_ids": [p.run_id for p in wave1_prepared],
        }

    @app.get("/api/events/stream")
    async def sse_stream(
        once: bool = False, history_project: str | None = None, offset: int = Query(default=0, ge=0)
    ) -> StreamingResponse:
        hub_db = get_db()

        async def _generator() -> AsyncIterator[str]:
            last_id, last_rev, snapshot = await asyncio.to_thread(
                hub_db.get_sse_snapshot, runs_limit=100, history_project=history_project, offset=offset
            )
            yield f"event: snapshot\ndata: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
            if once:
                return

            ticks = 0
            while True:
                await asyncio.sleep(0.5)
                ticks += 1
                last_id, last_rev, update = await asyncio.to_thread(
                    hub_db.poll_sse_delta, last_id, last_rev, runs_limit=100, history_project=history_project, offset=offset
                )
                if update is not None:
                    yield f"event: update\ndata: {json.dumps(update, ensure_ascii=False)}\n\n"
                elif ticks % 20 == 0:
                    yield ": keepalive\n\n"

        return StreamingResponse(
            _generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.exception_handler(GuardrailError)
    async def _guardrail_handler(_req: Any, exc: GuardrailError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.get("/assets/{asset_path:path}")
    def serve_static_asset(asset_path: str) -> Any:
        assets_root = (STATIC_DIR / "assets").resolve()
        candidate = (assets_root / asset_path).resolve()
        if not candidate.is_relative_to(assets_root) or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Asset not found")
        return FileResponse(str(candidate), headers={"Cache-Control": "no-cache, must-revalidate"})

    @app.get("/brand/{asset_path:path}")
    def serve_brand_asset(asset_path: str) -> Any:
        brand_root = (STATIC_DIR / "brand").resolve()
        candidate = (brand_root / asset_path).resolve()
        if not candidate.is_relative_to(brand_root) or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Brand asset not found")
        return FileResponse(str(candidate), headers={"Cache-Control": "no-cache, must-revalidate"})

    _ROOT_PUBLIC_FILES: dict[str, str] = {
        "favicon.svg": "image/svg+xml",
        "favicon.ico": "image/x-icon",
        "favicon-16x16.png": "image/png",
        "favicon-32x32.png": "image/png",
        "favicon-48x48.png": "image/png",
        "apple-touch-icon.png": "image/png",
        "icon-192.png": "image/png",
        "icon-512.png": "image/png",
        "icon-512-maskable.png": "image/png",
        "og-image-1200x630.png": "image/png",
        "site.webmanifest": "application/manifest+json",
    }

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str) -> Any:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if full_path in _ROOT_PUBLIC_FILES:
            public_file = (STATIC_DIR / full_path).resolve()
            if public_file.is_relative_to(STATIC_DIR.resolve()) and public_file.is_file():
                return FileResponse(
                    str(public_file),
                    media_type=_ROOT_PUBLIC_FILES[full_path],
                    headers={"Cache-Control": "no-cache, must-revalidate"},
                )
            raise HTTPException(status_code=404, detail="Public file not found")
        index_html = STATIC_DIR / "index.html"
        if index_html.exists():
            html = index_html.read_text(encoding="utf-8")
            meta_tag = f'<meta name="kadvora-token" content="{resolved_token}" />'
            if "</head>" in html:
                html = html.replace("</head>", f"    {meta_tag}\n  </head>", 1)
            else:
                html = meta_tag + html
            return HTMLResponse(content=html, headers={"Cache-Control": "no-store"})
        return {
            "service": "Kadvora Project Manager",
            "status": "api-only",
            "hint": "Build the frontend with `cd frontend && npm run build` or `./start.sh --build`.",
        }

    return app


app = create_app()
