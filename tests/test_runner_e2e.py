"""End-to-end runner test with a fake streaming CLI binary verifying delegation, session capture, resume, and kill."""

from __future__ import annotations

import asyncio
import stat
import subprocess
from pathlib import Path

import pytest

from kadvora_pm.db import HubDB
from kadvora_pm.runner import DelegateRequest, execute_delegation, kill_run, merge_run_with_lock
from kadvora_pm.security import validate_project_path
from kadvora_pm.worktree import preview_worktree_diff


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

if "EDIT_README" in prompt:
    with open("README.md", "a", encoding="utf-8") as fh:
        fh.write("Updated from agent\\n")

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


def _init_git_repo_with_commit(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test Runner"], check=True)
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "chore: initial commit"], check=True)


async def test_linked_git_worktree_resolves_to_primary_project_and_merges_cleanly(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_fake_agy(fake_bin)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    repo = tmp_path / "LockSonar"
    _init_git_repo_with_commit(repo)

    feedback_wt = repo / ".pm-worktrees" / "feedback"
    external_wt = tmp_path / "LockSonar-external-wt"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", "-b", "fix/beta-feedback", str(feedback_wt), "main"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", "-b", "feat/ext-wt", str(external_wt), "main"],
        check=True,
    )

    main_proj = db.upsert_project(repo, name="LockSonar")
    assert db.upsert_project(feedback_wt)["id"] == main_proj["id"]
    assert db.upsert_project(feedback_wt / "sub" if (feedback_wt / "sub").exists() else feedback_wt)["name"] == "LockSonar"
    assert db.upsert_project(external_wt)["id"] == main_proj["id"]
    assert len(db.list_projects()) == 1

    # Readonly delegation from both internal `.pm-worktrees/feedback` and external linked worktree preserves cwd + resume
    ro_run = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="neon",
            isolation="readonly",
            role_name="reviewer",
            task_title="Review feedback branch",
            prompt="Check diff",
            project_path=str(feedback_wt),
        ),
        db=db,
    )
    assert ro_run["project_id"] == main_proj["id"]
    assert f"cwd={feedback_wt}" in ro_run["summary"]

    ro_resumed = await execute_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Follow-up feedback",
            prompt="Verify edge case",
            project_path=str(repo),
            resume_run_id=ro_run["id"],
        ),
        db=db,
    )
    assert ro_resumed["project_id"] == main_proj["id"]
    assert f"cwd={feedback_wt}" in ro_resumed["summary"]

    ext_run = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="neon",
            isolation="readonly",
            role_name="reviewer",
            task_title="Review external wt",
            prompt="Check external",
            project_path=str(external_wt),
        ),
        db=db,
    )
    assert ext_run["project_id"] == main_proj["id"]
    assert f"cwd={external_wt}" in ext_run["summary"]

    ext_resumed = await execute_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Resume external wt",
            prompt="Continue external",
            project_path=str(repo),
            resume_run_id=ext_run["id"],
        ),
        db=db,
    )
    assert ext_resumed["project_id"] == main_proj["id"]
    assert f"cwd={external_wt}" in ext_resumed["summary"]

    # Worktree delegation launched from `.pm-worktrees/feedback` (on fix/beta-feedback while main repo stays on main)
    wt_run = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="neon",
            isolation="worktree",
            role_name="backend",
            task_title="Patch notifications",
            prompt="EDIT_README",
            project_path=str(feedback_wt),
        ),
        db=db,
    )
    assert wt_run["status"] == "done"
    assert wt_run["project_id"] == main_proj["id"]
    assert wt_run["base_branch"] == "fix/beta-feedback"
    # Agent worktree must live under primary `<repo>/.pm-worktrees/<run_id>`, never nested under `.pm-worktrees/feedback/.pm-worktrees/`
    assert Path(wt_run["worktree_path"]).parent == repo / ".pm-worktrees"

    preview = preview_worktree_diff(
        repo,
        worktree_path=Path(wt_run["worktree_path"]),
        branch_name=wt_run["branch_name"],
        target_branch=wt_run["base_branch"],
        base_commit=wt_run["base_commit"],
    )
    assert preview["can_merge"] is True

    merge_res = merge_run_with_lock(wt_run["id"], squash=True, cleanup=True, db=db)
    assert merge_res["status"] == "merged"
    assert "Updated from agent" in (feedback_wt / "README.md").read_text(encoding="utf-8")
    assert "Updated from agent" not in (repo / "README.md").read_text(encoding="utf-8")
    assert len(db.list_projects()) == 1


def test_reconcile_legacy_worktree_ghost_projects(tmp_path: Path) -> None:
    db_path = tmp_path / "hub.db"
    db = HubDB(db_path)
    repo = tmp_path / "LockSonar"
    _init_git_repo_with_commit(repo)
    ghost_wt = repo / ".pm-worktrees" / "feedback"
    ghost_wt.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-b", "ghost-feedback", str(ghost_wt)],
        check=True,
        capture_output=True,
    )

    target = db.upsert_project(repo, name="LockSonar")
    # Simulate a legacy database row created before linked-worktree canonicalization existed
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO projects (id, name, root_path, autonomy_profile, auto_retry_on_recoverable_failure, created_at, last_seen_at)
            VALUES ('prj_ghost01', 'feedback', ?, 'project_autonomous', 0, '2026-12-22T05:51:26+00:00', '2026-12-22T05:59:00+00:00')
            """,
            (str(ghost_wt),),
        )
        conn.execute(
            """
            INSERT INTO runs (
                id, project_id, root_run_id, parent_run_id, depth, provider, model, role_name,
                isolation, task_title, prompt, status, started_at, finished_at, updated_at, last_activity_at,
                auto_triage_json
            ) VALUES (
                'run_ghost_child', 'prj_ghost01', 'run_parent_root', 'run_parent_root', 1, 'agy', 'neon', 'reviewer',
                'readonly', 'Ghost child task', 'Check', 'failed', '2026-12-22T05:51:30+00:00',
                '2026-12-22T05:56:30+00:00', '2026-12-22T05:56:30+00:00', '2026-12-22T05:56:30+00:00',
                '{"run_id":"run_ghost_child","project_id":"prj_ghost01","project_name":"feedback"}'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO messages (id, root_run_id, project_id, from_run_id, from_label, to_target, kind, body, created_at)
            VALUES ('msg_ghost_1', 'run_parent_root', 'prj_ghost01', 'run_ghost_child', 'reviewer', 'director', 'blocker', 'Failed', '2026-12-22T05:56:31+00:00')
            """
        )

    # Re-opening HubDB auto-reconciles `.pm-worktrees/*` ghost projects into their canonical parent project
    db_reopened = HubDB(db_path)
    projects = db_reopened.list_projects()
    assert [p["id"] for p in projects] == [target["id"]]

    migrated_run = db_reopened.get_run("run_ghost_child")
    assert migrated_run is not None
    assert migrated_run["project_id"] == target["id"]
    assert migrated_run["working_subdir"] == ".pm-worktrees/feedback"
    assert migrated_run["auto_triage"]["project_id"] == target["id"]
    assert migrated_run["auto_triage"]["project_name"] == "LockSonar"

    msgs = db_reopened.list_messages(project_id=target["id"])
    assert any(m["id"] == "msg_ghost_1" and m["project_id"] == target["id"] for m in msgs)

