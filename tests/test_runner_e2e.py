"""End-to-end runner test with a fake streaming CLI binary verifying delegation, session capture, resume, and kill."""

from __future__ import annotations

import asyncio
import stat
import subprocess
from pathlib import Path

import pytest

from kadvora_pm.db import HubDB
from kadvora_pm.runner import DelegateRequest, execute_delegation, kill_run
from kadvora_pm.security import validate_project_path


def _write_fake_agy(bin_dir: Path) -> None:
    script = bin_dir / "agy"
    script.write_text(
        """#!/usr/bin/env python3
import json, os, sys, time

args = sys.argv[1:]
prompt = args[-1] if args else ""
conv_id = "conv_fake_001"
if "--conversation" in args:
    conv_id = args[args.index("--conversation") + 1]

if "SLEEP_FOREVER" in prompt:
    print(json.dumps({"event": "init", "conversation_id": conv_id}), flush=True)
    time.sleep(30)
    sys.exit(0)

print(json.dumps({"event": "init", "conversation_id": conv_id}), flush=True)
print(json.dumps({"event": "tool_call", "name": "invoke_subagent", "args": {"Role": "Tester"}}), flush=True)
print(json.dumps({
    "event": "result",
    "conversation_id": conv_id,
    "status": "SUCCESS",
    "response": f"Echo({conv_id}): {prompt[:80]} | depth={os.environ.get('PM_DEPTH', '')} | cwd={os.getcwd()}",
    "usage": {"input_tokens": 1500, "output_tokens": 400, "cached_tokens": 500},
}), flush=True)
""",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


def test_project_identity_uses_nearest_repository_only(tmp_path: Path) -> None:
    db = HubDB(tmp_path / "hub.db")
    repo = tmp_path / "portfolio"
    reviews = repo / ".playwright-mcp"
    nested = repo / "nested"
    for path in (repo, nested):
        subprocess.run(["git", "init", "-q", str(path)], check=True)
    for path in (reviews / "ux-review", reviews / "portfolio-review", nested / "src"):
        path.mkdir(parents=True)

    project = db.upsert_project(reviews / "ux-review")
    assert project["root_path"] == str(repo)
    assert project["name"] == "portfolio"
    assert db.upsert_project(repo, name="Portfolio web")["id"] == project["id"]
    external = db.register_external_run(project_path=reviews / "portfolio-review", task_title="QA")
    assert external["project_id"] == project["id"]
    assert db.upsert_project(reviews)["name"] == "Portfolio web"
    assert db.upsert_project(nested / "src")["root_path"] == str(nested)
    assert db.upsert_project(tmp_path)["root_path"] == str(tmp_path)
    assert len(db.list_projects()) == 3


def test_subdirectory_permission_does_not_authorize_parent_repository(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subdir = repo / "allowed"
    subdir.mkdir()
    with pytest.raises(PermissionError):
        validate_project_path(str(subdir), roster={"security": {"allowed_project_roots": [str(subdir)]}})
    assert validate_project_path(str(subdir), roster={"security": {"allowed_project_roots": [str(repo)]}}) == subdir


async def test_execute_delegation_resume_and_kill_end_to_end(tmp_path: Path, monkeypatch) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_fake_agy(fake_bin)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj = tmp_path / "proj"
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    review = proj / ".playwright-mcp" / "ux-review"
    review.mkdir(parents=True)

    # 1. Execute delegation and verify session_id, tokens, equivalent cost, and subagent event
    run1 = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="neon",
            effort="high",
            isolation="readonly",
            role_name="frontend",
            task_title="Auditar UI",
            prompt="Revisa los componentes",
            project_path=str(review),
        ),
        db=db,
    )
    assert run1["status"] == "done"
    assert db.get_project(run1["project_id"])["root_path"] == str(proj)
    assert f"cwd={review}" in run1["summary"]
    assert run1["provider_session_id"] == "conv_fake_001"
    assert run1["input_tokens"] == 1500
    assert run1["output_tokens"] == 400
    assert run1["estimated_equivalent_usd"] > 0
    events1 = db.list_events(run1["id"])
    assert any(e["kind"] == "subagent_spawn" for e in events1)

    # 2. Resume the exact previous conversation_id
    run2 = await execute_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Seguimiento UI",
            prompt="Aplica la mejora 2",
            project_path=str(proj),
            resume_run_id=run1["id"],
        ),
        db=db,
    )
    assert run2["status"] == "done"
    assert run2["project_id"] == run1["project_id"]
    assert f"cwd={review}" in run2["summary"]
    assert "conv_fake_001" in run2["summary"]
    assert run2["root_run_id"] == run1["root_run_id"]

    # 3. Start a long-running task and kill it mid-flight
    task = asyncio.create_task(
        execute_delegation(
            DelegateRequest(
                provider="agy",
                model="hydrogen",
                isolation="readonly",
                task_title="Tarea larga",
                prompt="SLEEP_FOREVER",
                project_path=str(proj),
            ),
            db=db,
        )
    )
    # Wait briefly until running record appears with PID
    running_id = None
    for _ in range(40):
        await asyncio.sleep(0.05)
        running = db.list_runs(status="running")
        if running and running[0].get("pid"):
            running_id = running[0]["id"]
            break
    assert running_id is not None

    killed = kill_run(running_id, reason="Prueba de kill en vivo", db=db)
    assert killed["status"] == "killed"
    finished = await task
    assert finished["status"] == "killed"
