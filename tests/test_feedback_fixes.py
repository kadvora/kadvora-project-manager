"""Regression tests covering real-world orchestration feedback fixes:
1. Office/Kanban synchronization & autonomy profiles persisted per project
2. Director & Phase 0 Infra activity tracking (MCP + REST + DB)
3. `agy` / `codex` / `claude` worktree headless permission flags by autonomy profile
4. Native subagent passive tracking (`register_external_run` / `update_external_run` / `complete_external_run`)
5. External runs never falsely marked failed by `reconcile_orphan_runs` on server restart
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from kadvora_pm import mcp_server
from kadvora_pm.api import create_app
from kadvora_pm.db import HubDB
from kadvora_pm.drivers import RunSpec, get_driver
from kadvora_pm.runner import reconcile_orphan_runs


def test_driver_autonomy_profiles_for_agy_codex_and_claude() -> None:
    def _spec(provider: str, **kw) -> RunSpec:
        defaults = dict(
            provider=provider,
            model="gemini-4-neon-high" if provider == "agy" else "gpt-6.3-astra",
            effort="high",
            mode="accept-edits",
            isolation="worktree",
            prompt="Implementa y ejecuta tests",
            cwd="/tmp/wt",
            sandbox=True,
            autonomy_profile="project_autonomous",
        )
        defaults.update(kw)
        return RunSpec(**defaults)

    agy = get_driver("agy")
    # 1. project_autonomous + worktree -> --mode auto --sandbox + scoped permissions allow/deny JSON
    cmd_auto = agy.build_command(_spec("agy", autonomy_profile="project_autonomous", isolation="worktree"))
    assert "--mode" in cmd_auto and cmd_auto[cmd_auto.index("--mode") + 1] == "auto"
    assert "--sandbox" in cmd_auto
    assert "--settings" in cmd_auto
    settings_obj = json.loads(cmd_auto[cmd_auto.index("--settings") + 1])
    assert "command(*)" in settings_obj["permissions"]["allow"]
    assert any("git push --force" in rule for rule in settings_obj["permissions"]["deny"])
    assert "mcp(*)" in settings_obj["permissions"]["deny"]

    # 2. readonly ALWAYS stays strictly --mode plan --sandbox with explicit deny (no allow!)
    cmd_ro = agy.build_command(_spec("agy", autonomy_profile="full_auto", isolation="readonly"))
    assert cmd_ro[cmd_ro.index("--mode") + 1] == "plan"
    assert "--sandbox" in cmd_ro
    assert "--dangerously-skip-permissions" not in cmd_ro
    assert "--settings" in cmd_ro
    ro_settings = json.loads(cmd_ro[cmd_ro.index("--settings") + 1])
    assert "allow" not in ro_settings["permissions"]
    assert "command(*)" in ro_settings["permissions"]["deny"]
    assert "mcp(*)" in ro_settings["permissions"]["deny"]

    # 3. supervised + worktree stays --mode accept-edits --sandbox
    cmd_sup = agy.build_command(_spec("agy", autonomy_profile="supervised", isolation="worktree"))
    assert cmd_sup[cmd_sup.index("--mode") + 1] == "accept-edits"
    assert "--sandbox" in cmd_sup
    assert "--dangerously-skip-permissions" not in cmd_sup

    # 4. full_auto + worktree passes --dangerously-skip-permissions + irreversible deny rules
    cmd_full = agy.build_command(_spec("agy", autonomy_profile="full_auto", isolation="worktree"))
    assert cmd_full[cmd_full.index("--mode") + 1] == "auto"
    assert "--dangerously-skip-permissions" in cmd_full
    assert "--settings" in cmd_full

    # 5. Codex & Claude propagate autonomy profiles cleanly
    codex = get_driver("codex")
    c_auto = codex.build_command(_spec("codex", autonomy_profile="project_autonomous", isolation="worktree"))
    assert "--approve-for-me" in c_auto
    assert "--sandbox" not in c_auto and "--full-auto" not in c_auto
    assert "--dangerously-bypass-approvals-and-sandbox" not in c_auto
    c_full = codex.build_command(_spec("codex", autonomy_profile="full_auto", isolation="worktree"))
    assert "--dangerously-bypass-approvals-and-sandbox" in c_full

    claude = get_driver("claude")
    cl_auto = claude.build_command(_spec("claude", model="sonnet", autonomy_profile="project_autonomous", isolation="worktree"))
    assert cl_auto[cl_auto.index("--permission-mode") + 1] == "dontAsk"
    cl_full = claude.build_command(_spec("claude", model="sonnet", autonomy_profile="full_auto", isolation="worktree"))
    assert "--dangerously-skip-permissions" in cl_full


def test_project_autonomy_and_external_activity_rest_and_mcp_lifecycle(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    proj_dir = tmp_path / "AcmeStore"
    proj_dir.mkdir()
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(proj_dir, name="AcmeStore")
    assert proj["autonomy_profile"] == "project_autonomous"

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # 1. Update project autonomy profile via REST API (and reject invalid profile)
    bad = client.put(f"/api/projects/{proj['id']}/autonomy", json={"autonomy_profile": "invalid"})
    assert bad.status_code == 400

    ok_auto = client.put(f"/api/projects/{proj['id']}/autonomy", json={"autonomy_profile": "full_auto"})
    assert ok_auto.status_code == 200
    assert ok_auto.json()["project"]["autonomy_profile"] == "full_auto"

    # 2. Register Phase 0 Director / Infra activity via REST
    reg = client.post(
        "/api/runs/external",
        json={
            "project_path": str(proj_dir),
            "task_title": "Fase 0 · Levantando entorno web en Docker",
            "role_name": "infra",
            "origin": "director",
            "provider": "agy",
            "model": "gemini-4-neon-xhigh",
        },
    )
    assert reg.status_code == 200
    infra_run = reg.json()["run"]
    assert infra_run["status"] == "running"
    assert infra_run["origin"] == "director"
    assert infra_run["isolation"] == "external"

    # 3. Reconciling orphans on server restart MUST NOT kill active Director/subagent external runs!
    assert reconcile_orphan_runs(db) == 0
    assert db.get_run(infra_run["id"])["status"] == "running"

    # 4. Update progress & complete via REST
    upd = client.patch(
        f"/api/runs/{infra_run['id']}/external",
        json={"progress_note": "MariaDB 11.8 y OpenSearch 2.19 levantados"},
    )
    assert upd.status_code == 200

    done = client.post(
        f"/api/runs/{infra_run['id']}/complete",
        json={"status": "done", "summary": "Entorno web operativo en http://localhost:8080"},
    )
    assert done.status_code == 200
    done_run = done.json()["run"]
    assert done_run["status"] == "done"
    assert done_run["kanban_column"] == "done"

    # 5. Native subagent passive tracking + autonomy getter/setter via MCP tools
    sub_reg = mcp_server.register_external_run(
        task_title="Fase 3 · Notifier Engineer",
        role_name="backend",
        project_path=str(proj_dir),
        origin="subagent",
        provider="agy",
        model="gemini-4-carbon-high",
        root_run_id=infra_run["root_run_id"],
    )
    assert sub_reg["status"] == "running"
    assert sub_reg["origin"] == "subagent"

    sub_upd = mcp_server.update_external_run(
        sub_reg["run_id"],
        progress_note="Notifier implementado con tests unitarios",
        input_tokens=15000,
        output_tokens=2000,
    )
    assert sub_upd["run_id"] == sub_reg["run_id"]

    sub_done = mcp_server.complete_external_run(
        sub_reg["run_id"],
        status="done",
        summary="12/12 tests verdes",
    )
    assert sub_done["status"] == "done"
    assert sub_done["kanban_column"] == "done"

    mcp_set = mcp_server.set_project_autonomy("project_autonomous", project_path=str(proj_dir))
    assert mcp_set["autonomy_profile"] == "project_autonomous"
    mcp_get = mcp_server.get_project_autonomy(project_path=str(proj_dir))
    assert mcp_get["autonomy_profile"] == "project_autonomous"

    # Reject invalid profile gracefully via MCP
    mcp_bad = mcp_server.set_project_autonomy("bogus", project_path=str(proj_dir))
    assert "error" in mcp_bad
    assert db.get_run(sub_reg["run_id"])["estimated_equivalent_usd"] > 0


def test_single_director_guard_and_role_auto_inference(tmp_path: Path, monkeypatch) -> None:
    """Ensure only ONE active Director run can exist per project and subtasks auto-route to departments."""
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    db_path = tmp_path / "data" / "hub.db"

    proj_dir = tmp_path / "acme-demo"
    proj_dir.mkdir()

    # 1. First executive run legitimately becomes the project's single active Director
    d1 = mcp_server.register_external_run(
        task_title="AcmeApp: CI/CD green, Cron & UX scalability",
        role_name="director",
        project_path=str(proj_dir),
    )
    assert d1["role_name"] == "director"
    assert d1["origin"] == "director"
    assert "role_reclassified_from" not in d1

    # 2. Parallel subtasks mistakenly passing role_name="director" are reclassified & linked under d1
    sub_fe = mcp_server.register_external_run(
        task_title="Audit AcmeApp Admin UI contrast (WCAG AA/AAA) & filters",
        role_name="director",
        project_path=str(proj_dir),
    )
    assert sub_fe["role_name"] == "frontend"
    assert sub_fe["parent_run_id"] == d1["run_id"]
    assert sub_fe["root_run_id"] == d1["root_run_id"]
    assert sub_fe["role_reclassified_from"] == "director"

    sub_sec = mcp_server.register_external_run(
        task_title="Review detected vulnerabilities & deep-dive real CVE finding",
        role_name="director",
        project_path=str(proj_dir),
    )
    assert sub_sec["role_name"] == "security"
    assert sub_sec["parent_run_id"] == d1["run_id"]

    sub_qa = mcp_server.register_external_run(
        task_title="Playwright E2E QA: Dashboard filters and Executive Report",
        role_name="director",
        project_path=str(proj_dir),
    )
    assert sub_qa["role_name"] == "qa"
    assert sub_qa["parent_run_id"] == d1["run_id"]

    # 3. Updating another active run to role_name="director" cannot create a 2nd active Director
    db = HubDB(db_path)
    upd = db.update_external_run(sub_fe["run_id"], role_name="director")
    assert upd["role_name"] != "director"

    # 4. Closing d1 allows opening a new Director run later, while subagents STILL cannot claim 'director'
    mcp_server.complete_external_run(d1["run_id"], status="done", summary="Bloque cerrado")
    sub_blocked = mcp_server.register_external_run(
        task_title="Configure config.xml and source_model validation in backend",
        role_name="director",
        origin="subagent",
        project_path=str(proj_dir),
    )
    assert sub_blocked["role_name"] == "backend"
    assert sub_blocked["origin"] == "subagent"

    # 5. Empty role_name via DB/REST auto-infers specialist role instead of defaulting to 'director'
    inferred = db.register_external_run(
        project_path=proj_dir,
        task_title="Fix GitHub Actions CI/CD Docker pipeline",
        role_name="",
    )
    assert inferred["role_name"] == "infra"

    # 6. Now a fresh mission Director can be opened cleanly
    d2 = mcp_server.register_external_run(
        task_title="Sprint 2 Orchestration",
        role_name="director",
        project_path=str(proj_dir),
    )
    assert d2["role_name"] == "director"
    assert d2["origin"] == "director"
