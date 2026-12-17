"""End-to-end tests for Phase 3 product features:
- Mission budget cap (80% warning + 100% live automatic cutoff + guardrail block)
- Diff Review Gate (/api/runs/{id}/diff-preview + pre_merge_backup_ref)
- Reusable Team Pipeline Templates (built-ins, custom CRUD, multi-wave launch)
"""

from __future__ import annotations

import asyncio
import stat
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from kadvora_pm.api import create_app
from kadvora_pm.db import HubDB
from kadvora_pm.runner import DelegateRequest, GuardrailError, execute_delegation
from kadvora_pm.worktree import create_worktree


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@kadvora.local"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Kadvora Test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=repo, check=True)
    (repo / "app.py").write_text("print('v1')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)


async def test_mission_budget_80pct_warning_and_100pct_automatic_cutoff(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    agy = fake_bin / "agy"
    # Using model="carbon" ($3/MTok in, $15/MTok out):
    # Step 1: 10_000 in + 1_000 out => $0.03 + $0.015 = $0.045 (90% of $0.05 cap -> warning!)
    # Step 2: 20_000 in + 2_000 out => $0.06 + $0.030 = $0.090 (180% of $0.05 cap -> instant cutoff!)
    agy.write_text(
        """#!/usr/bin/env python3
import json, sys, time

print(json.dumps({
    "event": "step_update",
    "step_update": {
        "conversation_id": "conv-budget",
        "step_type": "agent_response",
        "text_delta": "Paso 1 completado\\n",
        "usage": {"input_tokens": 10000, "output_tokens": 1000},
    },
}), flush=True)
time.sleep(0.05)
print(json.dumps({
    "event": "step_update",
    "step_update": {
        "conversation_id": "conv-budget",
        "step_type": "agent_response",
        "text_delta": "Paso 2 excede presupuesto\\n",
        "usage": {"input_tokens": 20000, "output_tokens": 2000},
    },
}), flush=True)
time.sleep(10)
""",
        encoding="utf-8",
    )
    agy.chmod(agy.stat().st_mode | stat.S_IEXEC)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj = tmp_path / "budget-proj"
    proj.mkdir()

    run = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="carbon",
            isolation="readonly",
            task_title="Tarea con tope de presupuesto",
            prompt="Analiza todo",
            project_path=str(proj),
            max_budget_usd=0.05,
        ),
        db=db,
    )

    assert run["status"] == "killed"
    assert "presupuesto" in run["error_message"].lower()

    events = db.list_events(run["id"])
    assert any(e["kind"] == "warning" and "80" not in e["title"] or "presupuesto" in e["title"].lower() for e in events)
    assert any(e["kind"] == "warning" for e in events)
    msgs = db.list_messages(root_run_id=run["root_run_id"])
    assert any(m["from_label"] == "Contabilidad · Presupuesto" for m in msgs)

    budget = db.get_tree_budget_status(run["root_run_id"])
    assert budget["status"] == "exceeded"
    assert budget["max_budget_usd"] == pytest.approx(0.05)

    # Attempting to launch another child in the same exceeded mission tree MUST be blocked
    with pytest.raises(GuardrailError, match="Presupuesto máximo"):
        await execute_delegation(
            DelegateRequest(
                provider="agy",
                model="neon",
                isolation="readonly",
                task_title="Segundo agente bloqueado",
                prompt="Más trabajo",
                project_path=str(proj),
                root_run_id=run["root_run_id"],
            ),
            db=db,
        )


def test_diff_preview_gate_and_pre_merge_backup_ref(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    repo = tmp_path / "review-repo"
    _init_git_repo(repo)
    subprocess.run(["git", "checkout", "-b", "feature/csv"], cwd=repo, check=True, capture_output=True)

    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(repo, name="review-repo")
    wt = create_worktree(repo, run_id="run_diff123", role_name="backend")

    (wt.worktree_path / "app.py").write_text("print('v1')\nprint('csv export')\n", encoding="utf-8")
    (wt.worktree_path / ".env").write_text("API_SECRET=leak\n", encoding="utf-8")

    run = db.create_run(
        {
            "id": "run_diff123",
            "project_id": proj["id"],
            "provider": "agy",
            "role_name": "backend",
            "task_title": "Exportar CSV",
            "prompt": "Añade exportación",
            "status": "done",
            "isolation": "worktree",
            "base_branch": wt.base_branch,
            "base_commit": wt.base_commit,
            "worktree_path": str(wt.worktree_path),
            "branch_name": wt.branch_name,
        }
    )

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # 1. With .env present, diff-preview flags sensitive file and sets can_merge=False
    prev1 = client.get(f"/api/runs/{run['id']}/diff-preview")
    assert prev1.status_code == 200
    body1 = prev1.json()
    assert body1["can_merge"] is False
    assert ".env" in body1["sensitive_files"]
    assert body1["total_files"] >= 2
    assert any(f["path"] == "app.py" and f["additions"] >= 1 for f in body1["files"])

    # 2. Remove .env -> diff-preview passes gate cleanly and squash merge creates pre_merge_backup_ref
    (wt.worktree_path / ".env").unlink()
    prev2 = client.get(f"/api/runs/{run['id']}/diff-preview").json()
    assert prev2["can_merge"] is True
    assert prev2["sensitive_files"] == []

    merge_res = client.post(f"/api/runs/{run['id']}/merge", json={"squash": True})
    assert merge_res.status_code == 200
    mbody = merge_res.json()
    assert mbody["status"] == "merged"
    assert mbody["pre_merge_backup_ref"].startswith("refs/kadvora-backups/pre-merge-")
    assert "csv export" in (repo / "app.py").read_text(encoding="utf-8")


async def test_team_templates_crud_and_staged_pipeline_launch(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    agy = fake_bin / "agy"
    agy.write_text(
        """#!/usr/bin/env python3
import json, sys
prompt = sys.argv[-1]
print(json.dumps({
    "event": "result",
    "result": {"conversation_id": "conv-tpl", "status": "SUCCESS", "response": f"Hecho: {prompt[:60]}"},
}), flush=True)
""",
        encoding="utf-8",
    )
    agy.chmod(agy.stat().st_mode | stat.S_IEXEC)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    repo = tmp_path / "pipeline-proj"
    _init_git_repo(repo)
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(repo, name="pipeline-proj")

    app = create_app(db=db)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://127.0.0.1",
        headers={"X-Kadvora-Token": app.state.auth_token},
    ) as client:
        # 1. Built-in templates seeded automatically and protected from deletion
        builtins = (await client.get("/api/templates")).json()
        assert len(builtins) >= 3
        assert any(t["id"] == "tpl_fullstack_feature" for t in builtins)
        assert (await client.delete("/api/templates/tpl_fullstack_feature")).status_code == 400

        # 2. Create custom 2-wave pipeline template
        created = await client.post(
            "/api/templates",
            json={
                "name": "Plan + QA Express",
                "description": "Dos oleadas ligeras",
                "default_budget_usd": 2.5,
                "kanban_columns": [{"title": "Validado", "subtitle": "Aprobado por QA", "color": "emerald"}],
                "board_agreements": [{"key": "goal_scope", "value": "Objetivo: {{goal}}"}],
                "steps": [
                    {
                        "role_name": "architect",
                        "provider": "agy",
                        "isolation": "readonly",
                        "parallel_group": 1,
                        "task_title": "Planificar {{goal}}",
                        "prompt_template": "Diseña {{goal}}",
                    },
                    {
                        "role_name": "qa",
                        "provider": "agy",
                        "isolation": "readonly",
                        "parallel_group": 2,
                        "task_title": "Auditar {{goal}}",
                        "prompt_template": "Verifica {{goal}}",
                    },
                ],
            },
        )
        assert created.status_code == 200
        tpl_id = created.json()["id"]

        # 3. Launch pipeline -> Wave 1 prepares synchronously, Wave 2 runs right after Wave 1 finishes
        launch = await client.post(
            f"/api/templates/{tpl_id}/launch",
            json={
                "project_path": str(repo),
                "goal": "Exportación PDF",
                "max_budget_usd": 3.0,
            },
        )
        assert launch.status_code == 200
        lbody = launch.json()
        assert lbody["status"] == "launched"
        assert lbody["wave_count"] == 2
        root_id = lbody["root_run_id"]

        # Wait briefly for both fast fake waves to complete on the shared asyncio loop
        for _ in range(40):
            runs = db.list_runs(root_run_id=root_id)
            if len(runs) == 2 and all(r["status"] == "done" for r in runs):
                break
            await asyncio.sleep(0.05)

        runs = db.list_runs(root_run_id=root_id)
        assert len(runs) == 2
        assert {r["role_name"] for r in runs} == {"architect", "qa"}
        assert all(r["status"] == "done" for r in runs)
        assert all(r["max_budget_usd"] == pytest.approx(3.0) for r in runs)

        # Custom Kanban column & board agreement were seeded automatically
        cols = db.list_kanban_columns(proj["id"])
        assert any(c["title"] == "Validado" for c in cols)
        board = db.list_board_entries(root_id)
        assert any(b["key"] == "goal_scope" and "Exportación PDF" in b["value"] for b in board)

        # 4. Custom template can be deleted cleanly
        assert (await client.delete(f"/api/templates/{tpl_id}")).status_code == 200
