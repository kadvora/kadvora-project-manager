"""Comprehensive regression tests for worker failure lifecycle, auto-triage, superseding resolution,
capped auto-retry (max_retries=1), readonly headless guardrails, REST/MCP/CLI endpoints, and SQLite migration."""

from __future__ import annotations

import asyncio
import sqlite3
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from kadvora_pm import mcp_server
from kadvora_pm.api import create_app
from kadvora_pm.cli import app as cli_app
from kadvora_pm.db import HubDB
from kadvora_pm.drivers import (
    READONLY_HEADLESS_GUARDRAIL_MARKER,
    RunSpec,
    get_driver,
)
from kadvora_pm.runner import DelegateRequest, GuardrailError, execute_delegation, kill_run


def _write_scenario_agy(bin_dir: Path) -> Path:
    """Create a deterministic fake `agy` CLI that responds based on prompt markers."""
    script = bin_dir / "agy"
    script.write_text(
        """#!/usr/bin/env python3
import json, os, sys, time

args = sys.argv[1:]
prompt = args[-1] if args else ""
state_file = os.environ.get("FAKE_AGY_STATE_FILE", "")
call_num = 1
if state_file:
    try:
        call_num = int(open(state_file, encoding="utf-8").read().strip() or "0") + 1
    except FileNotFoundError:
        call_num = 1
    with open(state_file, "w", encoding="utf-8") as fh:
        fh.write(str(call_num))

if "ALWAYS_TIMEOUT" in prompt:
    print(json.dumps({"event": "init", "conversation_id": f"conv-t-{call_num}"}), flush=True)
    time.sleep(5)
    sys.exit(0)

if "FAIL_ONCE_TIMEOUT" in prompt and call_num == 1:
    print(json.dumps({"event": "init", "conversation_id": "conv-t1"}), flush=True)
    time.sleep(5)
    sys.exit(0)

if "FAIL_HEADLESS_DENY" in prompt and (call_num == 1 or "ALWAYS_DENY" in prompt):
    print('jetski: no output produced — a tool required the "command" permission', file=sys.stderr, flush=True)
    sys.exit(0)

if "NON_RECOVERABLE_MODEL_ERROR" in prompt:
    print("Error: unknown model 'bogus-model-99'", file=sys.stderr, flush=True)
    sys.exit(1)

print(json.dumps({"event": "init", "conversation_id": f"conv-ok-{call_num}"}), flush=True)
print(json.dumps({
    "event": "result",
    "result": {
        "conversation_id": f"conv-ok-{call_num}",
        "status": "SUCCESS",
        "response": f"Completado intento #{call_num}",
        "usage": {"input_tokens": 500, "output_tokens": 120},
    },
}), flush=True)
sys.exit(0)
""",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def test_readonly_headless_guardrail_injected_on_cli_drivers_only() -> None:
    def _spec(provider: str, isolation: str, prompt: str = "Audita auth") -> RunSpec:
        return RunSpec(
            provider=provider,
            model="gemini-4-neon-high" if provider == "agy" else "gpt-6.3-astra",
            effort="high",
            mode="plan" if isolation == "readonly" else "auto",
            isolation=isolation,
            prompt=prompt,
            cwd="/tmp",
            sandbox=True,
        )

    for pid in ("agy", "codex", "claude", "opencode"):
        drv = get_driver(pid)
        cmd_ro = drv.build_command(_spec(pid, "readonly"))
        prompt_arg = cmd_ro[-1]
        assert READONLY_HEADLESS_GUARDRAIL_MARKER in prompt_arg
        assert "FORBIDDEN" in prompt_arg
        assert "Audita auth" in prompt_arg

        # Idempotent: calling again with already-prefixed prompt never duplicates marker
        cmd_ro_2 = drv.build_command(_spec(pid, "readonly", prompt=prompt_arg))
        assert cmd_ro_2[-1].count(READONLY_HEADLESS_GUARDRAIL_MARKER) == 1

        # Worktree mode must NOT get the readonly no-shell restriction
        cmd_wt = drv.build_command(_spec(pid, "worktree"))
        assert READONLY_HEADLESS_GUARDRAIL_MARKER not in cmd_wt[-1]
        assert cmd_wt[-1] == "Audita auth"


def test_safe_sqlite_migration_from_legacy_hub_db(tmp_path: Path) -> None:
    """Existing hub.db created before failure-lifecycle columns must migrate cleanly without data loss."""
    legacy_db_path = tmp_path / "legacy_hub.db"
    conn = sqlite3.connect(str(legacy_db_path))
    conn.executescript(
        """
        CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            root_path TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        );
        CREATE TABLE runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            root_run_id TEXT NOT NULL,
            parent_run_id TEXT,
            depth INTEGER NOT NULL DEFAULT 0,
            call_chain TEXT NOT NULL DEFAULT '',
            caller_label TEXT NOT NULL DEFAULT 'Usuario',
            role_name TEXT NOT NULL DEFAULT 'worker',
            provider TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '',
            effort TEXT NOT NULL DEFAULT 'medium',
            mode TEXT NOT NULL DEFAULT 'accept-edits',
            isolation TEXT NOT NULL DEFAULT 'readonly',
            billing_type TEXT NOT NULL DEFAULT 'subscription',
            provider_session_id TEXT,
            task_title TEXT NOT NULL,
            prompt TEXT NOT NULL,
            command_preview TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'queued',
            base_branch TEXT,
            base_commit TEXT,
            worktree_path TEXT,
            branch_name TEXT,
            pid INTEGER,
            exit_code INTEGER,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cached_tokens INTEGER NOT NULL DEFAULT 0,
            cost_usd REAL NOT NULL DEFAULT 0.0,
            estimated_equivalent_usd REAL NOT NULL DEFAULT 0.0,
            cost_source TEXT NOT NULL DEFAULT 'unknown',
            duration_ms INTEGER NOT NULL DEFAULT 0,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            summary TEXT NOT NULL DEFAULT '',
            git_diff_stat TEXT NOT NULL DEFAULT '',
            git_diff TEXT NOT NULL DEFAULT '',
            error_message TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE messages (
            id TEXT PRIMARY KEY,
            root_run_id TEXT NOT NULL,
            from_run_id TEXT,
            from_label TEXT NOT NULL,
            to_target TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'note',
            body TEXT NOT NULL,
            read_at TEXT,
            created_at TEXT NOT NULL
        );
        INSERT INTO projects (id, name, root_path, created_at, last_seen_at)
        VALUES ('prj_old', 'portfolio', '/tmp/portfolio', '2026-12-01T10:00:00+00:00', '2026-12-01T10:00:00+00:00');
        INSERT INTO runs (id, project_id, root_run_id, provider, model, task_title, prompt, status, started_at, error_message)
        VALUES ('run_old_fail', 'prj_old', 'run_old_fail', 'agy', 'claude-opus-5-5-high', 'Auditar portfolio', 'Lee archivos', 'failed', '2026-12-01T10:01:00+00:00', 'Timeout excedido (180s)');
        INSERT INTO runs (id, project_id, root_run_id, provider, model, task_title, prompt, status, started_at, error_message)
        VALUES ('run_old_done_fail', 'prj_old', 'run_old_done_fail', 'agy', 'neon', 'Fallo legacy en done', 'Prueba', 'failed', '2026-12-01T10:01:30+00:00', 'Error antiguo');
        INSERT INTO messages (id, root_run_id, from_label, to_target, kind, body, created_at)
        VALUES ('msg_old', 'run_old_fail', 'Director', 'all', 'note', 'Mensaje legacy', '2026-12-01T10:02:00+00:00');
        """
    )
    conn.execute("ALTER TABLE runs ADD COLUMN kanban_column TEXT")
    conn.execute("UPDATE runs SET kanban_column = 'done' WHERE id = 'run_old_done_fail'")
    conn.commit()
    conn.close()

    # Initialize HubDB on top of the legacy DB
    db = HubDB(legacy_db_path)

    # Verify new columns exist and legacy rows were preserved intact
    proj = db.get_project("prj_old")
    assert proj is not None
    assert proj["name"] == "portfolio"
    assert proj["autonomy_profile"] == "project_autonomous"
    assert proj["auto_retry_on_recoverable_failure"] is False

    old_run = db.get_run("run_old_fail")
    assert old_run is not None
    assert old_run["status"] == "failed"
    assert old_run["supersedes_run_id"] is None
    assert old_run["superseded_by_run_id"] is None
    assert old_run["resolution_status"] is None
    assert old_run["resolution_note"] == ""
    assert old_run["auto_postmortem_done"] is False
    assert old_run["auto_triage"] is None
    assert old_run["retry_count"] == 0

    # Legacy failed run parked in `done` is cleanly migrated to `superseded` and removed from `done`
    migrated_done_fail = db.get_run("run_old_done_fail")
    assert migrated_done_fail is not None
    assert migrated_done_fail["status"] == "failed"
    assert migrated_done_fail["resolution_status"] == "superseded"
    assert migrated_done_fail["kanban_column"] is None

    msgs = db.list_messages(root_run_id="run_old_fail")
    assert len(msgs) == 1 and msgs[0]["id"] == "msg_old"
    assert msgs[0]["project_id"] is None

    # Running init_schema a second time must remain 100% idempotent
    db.init_schema()
    resolved = db.resolve_failed_run("run_old_fail", resolution="dismissed", note="Limpieza post-migración")
    assert resolved["resolution_status"] == "dismissed"
    assert resolved["resolution_note"] == "Limpieza post-migración"


async def test_auto_triage_on_failure_and_supersedes_auto_resolution(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_scenario_agy(fake_bin)
    state_file = tmp_path / "agy_state.txt"

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FAKE_AGY_STATE_FILE", str(state_file))

    proj_dir = tmp_path / "portfolio"
    proj_dir.mkdir()
    db = HubDB(tmp_path / "data" / "hub.db")

    # Case A: readonly headless permission denial -> fails, triggers auto-triage + Director inbox alert
    failed_a = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="claude-opus-5-5-high",
            isolation="readonly",
            role_name="security",
            task_title="Auditar headers de portfolio",
            prompt="FAIL_HEADLESS_DENY ALWAYS_DENY",
            project_path=str(proj_dir),
        ),
        db=db,
    )
    assert failed_a["status"] == "failed"
    assert failed_a["auto_postmortem_done"] is True
    assert failed_a["auto_triage"] is not None
    assert failed_a["auto_triage"]["failure_category"] == "headless_permission_denied"
    assert failed_a["auto_triage"]["recoverable"] is True

    director_msgs = db.list_messages(
        root_run_id=failed_a["root_run_id"],
        project_id=failed_a["project_id"],
        to_target="director",
    )
    assert len(director_msgs) >= 1
    assert any(failed_a["id"] in m["body"] and "--supersedes" in m["body"] for m in director_msgs)

    # Case B: timeout failure -> auto-triage classifies timeout & recommends higher timeout
    failed_b = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="gemini-4-carbon-high",
            isolation="readonly",
            role_name="architect",
            task_title="Revisar arquitectura portfolio",
            prompt="ALWAYS_TIMEOUT",
            project_path=str(proj_dir),
            timeout_seconds=1,
        ),
        db=db,
    )
    assert failed_b["status"] == "failed"
    assert failed_b["auto_postmortem_done"] is True
    assert failed_b["auto_triage"]["failure_category"] == "timeout"
    assert failed_b["auto_triage"]["suggested_timeout_seconds"] >= 180

    # Retrying Case A with explicit `supersedes_run_id` auto-resolves failed_a to `superseded` on `done`
    retry_a = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="claude-opus-5-5-high",
            isolation="readonly",
            role_name="security",
            task_title="Reintento auditoría headers (título distinto)",
            prompt="Audita solo leyendo archivos",
            project_path=str(proj_dir),
            supersedes_run_id=failed_a["id"],
        ),
        db=db,
    )
    assert retry_a["status"] == "done"
    assert retry_a["supersedes_run_id"] == failed_a["id"]

    refreshed_a = db.get_run(failed_a["id"])
    assert refreshed_a is not None
    assert refreshed_a["status"] == "failed"  # NEVER falsified as `done`!
    assert refreshed_a["resolution_status"] == "superseded"
    assert refreshed_a["superseded_by_run_id"] == retry_a["id"]
    assert refreshed_a["kanban_column"] is None

    # Unrelated Case B MUST remain unresolved in attention until explicitly superseded or resolved
    refreshed_b = db.get_run(failed_b["id"])
    assert refreshed_b is not None
    assert refreshed_b["resolution_status"] is None

    # Conservative matching-title heuristic: relaunching exact same role + normalized title without --supersedes
    # also resolves Case B automatically once completed
    retry_b = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="gemini-4-neon-high",
            isolation="readonly",
            role_name="architect",
            task_title="Reintento: Revisar arquitectura portfolio",
            prompt="Analiza los componentes principales",
            project_path=str(proj_dir),
        ),
        db=db,
    )
    assert retry_b["status"] == "done"
    refreshed_b2 = db.get_run(failed_b["id"])
    assert refreshed_b2 is not None
    assert refreshed_b2["resolution_status"] == "superseded"
    assert refreshed_b2["superseded_by_run_id"] == retry_b["id"]

    # Transitive superseding chain: C1 fails -> C2 supersedes C1 & fails -> C3 supersedes C2 & succeeds via MCP
    c1 = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="neon",
            isolation="readonly",
            role_name="qa",
            task_title="Cadena intento 1",
            prompt="NON_RECOVERABLE_MODEL_ERROR",
            project_path=str(proj_dir),
        ),
        db=db,
    )
    assert c1["status"] == "failed"
    c2 = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="neon",
            isolation="readonly",
            role_name="qa",
            task_title="Cadena intento 2",
            prompt="NON_RECOVERABLE_MODEL_ERROR",
            project_path=str(proj_dir),
            supersedes_run_id=c1["id"],
        ),
        db=db,
    )
    assert c2["status"] == "failed"
    assert db.get_run(c1["id"])["resolution_status"] == "retried"

    c3_mcp = await mcp_server.delegate_task(
        provider="agy",
        task_title="Cadena intento 3 exitoso",
        prompt="Ejecuta auditoría limpia",
        project_path=str(proj_dir),
        isolation="readonly",
        role_name="qa",
        supersedes_run_id=c2["id"],
    )
    assert c3_mcp["status"] == "done"
    assert c3_mcp["supersedes_run_id"] == c2["id"]
    for old_id in (c1["id"], c2["id"]):
        old_row = db.get_run(old_id)
        assert old_row is not None
        assert old_row["resolution_status"] == "superseded"
        assert old_row["superseded_by_run_id"] == c3_mcp["run_id"]


async def test_capped_auto_retry_succeeds_once_and_never_loops_infinitely(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_scenario_agy(fake_bin)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    proj_dir = tmp_path / "retry-proj"
    proj_dir.mkdir()
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(proj_dir, name="retry-proj")
    db.update_project_policy(proj["id"], auto_retry_on_recoverable_failure=True)

    # 1. Recoverable failure that succeeds on retry #1 -> total 2 runs, original auto-superseded!
    state1 = tmp_path / "state1.txt"
    monkeypatch.setenv("FAKE_AGY_STATE_FILE", str(state1))
    result_ok = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="gemini-4-neon-high",
            isolation="readonly",
            role_name="qa",
            task_title="Auditar pruebas con timeout recuperable",
            prompt="FAIL_ONCE_TIMEOUT",
            project_path=str(proj_dir),
            timeout_seconds=1,
        ),
        db=db,
    )
    assert result_ok["status"] == "done"
    assert result_ok["retry_count"] == 1
    assert result_ok["supersedes_run_id"] is not None

    orig_1 = db.get_run(result_ok["supersedes_run_id"])
    assert orig_1 is not None
    assert orig_1["status"] == "failed"
    assert orig_1["resolution_status"] == "superseded"
    assert orig_1["superseded_by_run_id"] == result_ok["id"]

    # 2. Persistent recoverable failure -> STRICT max_retries=1 cap (2 runs total, NEVER infinite loop!)
    state2 = tmp_path / "state2.txt"
    monkeypatch.setenv("FAKE_AGY_STATE_FILE", str(state2))
    before_count = len(db.list_runs(project_id=proj["id"]))

    result_capped = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="claude-opus-5-5-high",
            isolation="readonly",
            role_name="security",
            task_title="Fallo persistente headless",
            prompt="FAIL_HEADLESS_DENY ALWAYS_DENY",
            project_path=str(proj_dir),
        ),
        db=db,
    )
    after_count = len(db.list_runs(project_id=proj["id"]))
    assert after_count - before_count == 2  # Original attempt + strictly 1 auto-retry
    assert result_capped["status"] == "failed"
    assert result_capped["retry_count"] == 1
    assert int(state2.read_text(encoding="utf-8").strip()) == 2

    # 3. Non-recoverable error (invalid model) -> ZERO auto-retries (only 1 run!)
    state3 = tmp_path / "state3.txt"
    monkeypatch.setenv("FAKE_AGY_STATE_FILE", str(state3))
    before_nonrec = len(db.list_runs(project_id=proj["id"]))
    result_nonrec = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="bogus-model-99",
            isolation="readonly",
            role_name="backend",
            task_title="Modelo inválido",
            prompt="NON_RECOVERABLE_MODEL_ERROR",
            project_path=str(proj_dir),
        ),
        db=db,
    )
    assert result_nonrec["status"] == "failed"
    assert result_nonrec["auto_triage"]["failure_category"] == "config_or_model_error"
    assert result_nonrec["auto_triage"]["recoverable"] is False
    assert len(db.list_runs(project_id=proj["id"])) - before_nonrec == 1


def test_resolve_failed_run_via_rest_mcp_and_cli_plus_delegate_alias(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_scenario_agy(fake_bin)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    proj_dir = tmp_path / "portfolio"
    proj_dir.mkdir()
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(proj_dir, name="portfolio")

    r_fail_api = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "claude-opus-5-5-high",
            "role_name": "security",
            "task_title": "Fallo API",
            "prompt": "Audita",
            "status": "failed",
            "kanban_column": "attention",
            "error_message": 'required the "command" permission',
        }
    )
    r_fail_mcp = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "gemini-4-carbon-high",
            "role_name": "architect",
            "task_title": "Fallo MCP",
            "prompt": "Lee repo",
            "status": "failed",
            "error_message": "Timeout excedido (180s)",
        }
    )
    r_fail_cli = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "gemini-4-neon-high",
            "role_name": "frontend",
            "task_title": "Fallo CLI",
            "prompt": "Revisa CSS",
            "status": "killed",
            "error_message": "Detenido manualmente",
        }
    )
    r_done = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "gemini-4-neon-high",
            "role_name": "security",
            "task_title": "Auditoría completada",
            "prompt": "Audita sin shell",
            "status": "done",
        }
    )

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # 1. REST POST /api/runs/{id}/resolve rejects invalid resolution, self-superseding, and done runs
    assert (
        client.post(f"/api/runs/{r_fail_api['id']}/resolve", json={"resolution": "done"}).status_code
        == 400
    )
    # Moving a failed run into `done` via Kanban move API or MCP MUST be blocked
    assert (
        client.post(f"/api/runs/{r_fail_api['id']}/kanban", json={"column_slug": "done"}).status_code
        == 400
    )
    assert "error" in mcp_server.move_task_column(r_fail_api["id"], "done")
    assert (
        client.post(
            f"/api/runs/{r_fail_api['id']}/resolve",
            json={"resolution": "superseded", "superseded_by_run_id": r_fail_api["id"]},
        ).status_code
        == 400
    )
    assert (
        client.post(f"/api/runs/{r_done['id']}/resolve", json={"resolution": "dismissed"}).status_code
        == 400
    )

    # Valid REST resolution as `superseded`
    res_api = client.post(
        f"/api/runs/{r_fail_api['id']}/resolve",
        json={
            "resolution": "superseded",
            "superseded_by_run_id": r_done["id"],
            "note": "Cubierto por auditoría exitosa",
        },
    )
    assert res_api.status_code == 200
    body_api = res_api.json()["run"]
    assert body_api["resolution_status"] == "superseded"
    assert body_api["superseded_by_run_id"] == r_done["id"]
    assert body_api["kanban_column"] is None

    # 2. MCP `resolve_failed_run` resolves as `dismissed` and handles errors cleanly
    mcp_err = mcp_server.resolve_failed_run(r_done["id"], resolution="dismissed")
    assert "error" in mcp_err

    mcp_ok = mcp_server.resolve_failed_run(
        r_fail_mcp["id"],
        resolution="dismissed",
        note="Timeout antiguo ya no aplica tras refactor",
    )
    assert mcp_ok["resolution_status"] == "dismissed"
    assert mcp_ok["kanban_column"] is None
    assert "Timeout antiguo" in mcp_ok["resolution_note"]

    # 3. REST `POST /api/delegate` alias accepts `supersedes_run_id` and `timeout_seconds`
    del_res = client.post(
        "/api/delegate",
        json={
            "provider": "agy",
            "task_title": "Reintento vía /api/delegate",
            "prompt": "Ejecuta revisión limpia",
            "project_path": str(proj_dir),
            "isolation": "readonly",
            "role_name": "frontend",
            "supersedes_run_id": r_fail_cli["id"],
            "timeout_seconds": 360,
        },
    )
    assert del_res.status_code == 200
    assert del_res.json()["supersedes_run_id"] == r_fail_cli["id"]

    # 4. REST project policy endpoint toggles auto_retry_on_recoverable_failure
    pol_res = client.put(
        f"/api/projects/{proj['id']}/policy",
        json={"auto_retry_on_recoverable_failure": True},
    )
    assert pol_res.status_code == 200
    assert pol_res.json()["project"]["auto_retry_on_recoverable_failure"] is True

    # 5. CLI `pm resolve` and `pm delegate --supersedes`
    runner = CliRunner()
    r_fail_cli2 = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "qa",
            "task_title": "Fallo para CLI resolve",
            "prompt": "Test",
            "status": "failed",
        }
    )
    cli_res = runner.invoke(
        cli_app,
        ["resolve", r_fail_cli2["id"], "--resolution", "dismissed", "--note", "Cerrado por CLI"],
    )
    assert cli_res.exit_code == 0, cli_res.output
    assert db.get_run(r_fail_cli2["id"])["resolution_status"] == "dismissed"

    r_fail_cli3 = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "qa",
            "task_title": "Fallo sustituido por CLI delegate",
            "prompt": "Test",
            "status": "failed",
        }
    )
    cli_del = runner.invoke(
        cli_app,
        [
            "delegate",
            "Ejecuta verificación readonly",
            "--provider",
            "agy",
            "--isolation",
            "readonly",
            "--role",
            "qa",
            "--project",
            str(proj_dir),
            "--task",
            "Reintento CLI exitoso",
            "--supersedes",
            r_fail_cli3["id"],
            "--json",
        ],
    )
    assert cli_del.exit_code == 0, cli_del.output
    updated_cli3 = db.get_run(r_fail_cli3["id"])
    assert updated_cli3 is not None
    assert updated_cli3["resolution_status"] == "superseded"
    assert updated_cli3["superseded_by_run_id"] is not None


async def test_stuck_task_anti_double_execution_supersedes_active_blocks_duplicate_resume_and_merge(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify end-to-end protection against the stuck-task 'work on top of work' hazard."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_scenario_agy(fake_bin)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    proj_dir = tmp_path / "portfolio-stuck"
    proj_dir.mkdir()
    db = HubDB(tmp_path / "data" / "hub.db")

    # 1. Start Worker A that hangs silently (ALWAYS_TIMEOUT sleeps 5s)
    stuck_task = asyncio.create_task(
        execute_delegation(
            DelegateRequest(
                provider="agy",
                model="gemini-4-carbon-high",
                isolation="readonly",
                role_name="backend",
                task_title="Implementar webhook de pagos",
                prompt="ALWAYS_TIMEOUT",
                project_path=str(proj_dir),
                timeout_seconds=15,
                stall_timeout_seconds=0,
            ),
            db=db,
        )
    )
    run_a_id = None
    for _ in range(40):
        await asyncio.sleep(0.05)
        running = db.list_runs(status="running")
        if running and running[0].get("pid"):
            run_a_id = running[0]["id"]
            break
    assert run_a_id is not None

    # 2. Launching a duplicate active task WITHOUT --supersedes MUST be blocked (GuardrailError / 409)
    with pytest.raises(GuardrailError, match="An active run"):
        await execute_delegation(
            DelegateRequest(
                provider="agy",
                model="gemini-4-neon-high",
                isolation="readonly",
                role_name="backend",
                task_title="Implementar webhook de pagos",
                prompt="Haz el webhook",
                project_path=str(proj_dir),
            ),
            db=db,
        )

    # 3. Launching substitute B WITH --supersedes A automatically kills stuck A BEFORE B runs!
    run_b = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="gemini-4-neon-high",
            isolation="readonly",
            role_name="backend",
            task_title="Implementar webhook de pagos",
            prompt="Implementa limpio y rápido",
            project_path=str(proj_dir),
            supersedes_run_id=run_a_id,
        ),
        db=db,
    )
    run_a_finished = await stuck_task
    assert run_b["status"] == "done"
    assert run_b["supersedes_run_id"] == run_a_id
    assert run_a_finished["status"] == "killed"

    refreshed_a = db.get_run(run_a_id)
    assert refreshed_a is not None
    assert refreshed_a["status"] == "killed"
    assert refreshed_a["resolution_status"] == "superseded"
    assert refreshed_a["superseded_by_run_id"] == run_b["id"]

    # 4. A late finalize_run trying to flip superseded/killed A back to `done` MUST be rejected atomically
    late = db.finalize_run(run_a_id, {"status": "done", "summary": "Tarde pero completado"})
    assert late is not None
    assert late["status"] == "killed"
    assert late["resolution_status"] == "superseded"

    # 5. Resuming superseded A MUST be blocked (no waking up superseded work!)
    db.update_run(run_a_id, {"provider_session_id": "conv-a-stale"})
    with pytest.raises(GuardrailError, match="duplicate work|already closed"):
        await execute_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Intentar reanudar A",
                prompt="Sigue",
                project_path=str(proj_dir),
                resume_run_id=run_a_id,
            ),
            db=db,
        )
    mcp_resume_err = await mcp_server.resume_task(run_a_id, "Sigue", project_path=str(proj_dir))
    assert "error" in mcp_resume_err

    # 6. Merging a superseded/killed run OR killing an already-done run MUST be blocked (409)
    db.update_run(run_a_id, {"branch_name": "agents/main/backend-a", "base_branch": "main"})
    db.update_run(run_b["id"], {"branch_name": "agents/main/backend-b", "base_branch": "main", "merged_at": "2026-12-17T12:00:00+00:00"})
    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    assert client.post(f"/api/runs/{run_a_id}/merge", json={"squash": False}).status_code == 409
    assert client.post(f"/api/runs/{run_b['id']}/merge", json={"squash": False}).status_code == 409
    assert client.post(f"/api/runs/{run_b['id']}/kill", json={"reason": "tarde"}).status_code == 409
    assert db.get_run(run_b["id"])["status"] == "done"
    with pytest.raises(ValueError, match="terminal status"):
        kill_run(run_b["id"], reason="tarde", db=db)

    # 7. Delegated child workers (PM_PARENT_RUN_ID set) cannot escalate project autonomy via MCP
    monkeypatch.setenv("PM_PARENT_RUN_ID", run_b["id"])
    denied = mcp_server.set_project_autonomy("full_auto", project_path=str(proj_dir))
    assert "error" in denied and "access denied" in denied["error"].lower()


async def test_stall_inactivity_watchdog_kills_hung_worker_early_and_triages(
    tmp_path: Path, monkeypatch
) -> None:
    """A worker producing zero output for `stall_timeout_seconds` is killed early and auto-triaged."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_scenario_agy(fake_bin)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    proj_dir = tmp_path / "stall-proj"
    proj_dir.mkdir()
    db = HubDB(tmp_path / "data" / "hub.db")

    stalled = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="gemini-4-carbon-high",
            isolation="readonly",
            role_name="architect",
            task_title="Worker silencioso atascado",
            prompt="ALWAYS_TIMEOUT",
            project_path=str(proj_dir),
            timeout_seconds=15,
            stall_timeout_seconds=1,
        ),
        db=db,
    )
    assert stalled["status"] == "failed"
    assert stalled["duration_ms"] < 6000  # Killed by ~1s stall watchdog, NOT waiting 15s wall-clock!
    assert stalled["auto_postmortem_done"] is True
    assert stalled["auto_triage"]["failure_category"] == "stalled_no_output"
    assert stalled["auto_triage"]["recoverable"] is True
    msgs = db.list_messages(root_run_id=stalled["root_run_id"], to_target="director")
    assert any(stalled["id"] in m["body"] for m in msgs)


def test_english_unification_legacy_compatibility_safeguards(tmp_path: Path) -> None:
    """Verify all 5 hidden couplings & legacy Spanish hub.db / AGENTS.md compatibility safeguards."""
    from kadvora_pm.db import normalize_task_title_for_matching
    from kadvora_pm.runner import _classify_failure

    db = HubDB(tmp_path / "hub.db")
    proj_dir = tmp_path / "legacy-compat-proj"
    proj_dir.mkdir()
    proj = db.upsert_project(proj_dir)

    # 1. kill_run_endpoint returns HTTP 404 (not 409) for unknown run_id with English "Run not found"
    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})
    missing_kill = client.post("/api/runs/run_missing_404/kill", json={"reason": "test"})
    assert missing_kill.status_code == 404
    assert "not found" in missing_kill.json()["detail"].lower()

    # 2. _classify_failure handles BOTH new English strings AND legacy Spanish hub.db errors
    base_run = {
        "id": "run_compat_1",
        "provider": "agy",
        "model": "gemini-4-neon-high",
        "isolation": "readonly",
        "role_name": "security",
        "task_title": "Audit auth flow",
        "git_diff_stat": "",
    }
    assert _classify_failure({**base_run, "error_message": "Timeout exceeded (120s)"}, [])["failure_category"] == "timeout"
    assert _classify_failure({**base_run, "error_message": "Timeout excedido (120s)"}, [])["failure_category"] == "timeout"
    assert _classify_failure({**base_run, "error_message": "Worker stalled with no activity (90s)"}, [])["failure_category"] == "stalled_no_output"
    assert _classify_failure({**base_run, "error_message": "Worker atascado sin actividad (90s)"}, [])["failure_category"] == "stalled_no_output"
    assert _classify_failure({**base_run, "error_message": "Process interrupted (server restarted)."}, [])["failure_category"] == "process_interrupted"
    assert _classify_failure({**base_run, "error_message": "Proceso interrumpido (el servidor se reinició)."}, [])["failure_category"] == "process_interrupted"
    assert _classify_failure({**base_run, "error_message": "interactive MCP permission"}, [])["failure_category"] == "headless_mcp_permission_denied"
    assert _classify_failure({**base_run, "error_message": "permiso interactivo de MCP"}, [])["failure_category"] == "headless_mcp_permission_denied"

    # 3. apply_lesson appends under legacy `## Lecciones aprendidas (Kadvora Hub)` without creating duplicate header
    agents_md = proj_dir / "AGENTS.md"
    agents_md.write_text("# Legacy Project\n\n## Lecciones aprendidas (Kadvora Hub)\n\n- Old rule.\n", encoding="utf-8")
    lesson = db.create_lesson(
        project_id=proj["id"],
        title="Avoid shell in readonly",
        root_cause="Auto-denied",
        rule_snippet="- Never run shell commands in readonly audits.",
    )
    res_apply = client.post(f"/api/lessons/{lesson['id']}/apply")
    assert res_apply.status_code == 200
    updated_agents = agents_md.read_text(encoding="utf-8")
    assert "## Lecciones aprendidas (Kadvora Hub)" in updated_agents
    assert "## Lessons Learned (Kadvora Hub)" not in updated_agents
    assert "- Never run shell commands in readonly audits." in updated_agents

    # 4. normalize_task_title_for_matching strips both new English `Follow-up:` and legacy Spanish `Continuación:`
    assert normalize_task_title_for_matching("Follow-up: Audit API routes") == "audit api routes"
    assert normalize_task_title_for_matching("Continuación: Audit API routes") == "audit api routes"
    assert normalize_task_title_for_matching("Retry: Follow-up: Audit API routes") == "audit api routes"

    # 5. Builtin Kanban columns & templates are seeded in clean English
    cols = db.list_kanban_columns(proj["id"])
    col_by_slug = {c["slug"]: c for c in cols}
    assert col_by_slug["queued"]["title"] == "Queued / Plan"
    assert col_by_slug["done"]["title"] == "Done"
    assert col_by_slug["done"]["created_by"] == "System"
    templates = db.list_templates()
    tpl_ids = {t["id"]: t for t in templates}
    assert tpl_ids["tpl_fullstack_feature"]["name"] == "Full-Stack Feature Pipeline"


