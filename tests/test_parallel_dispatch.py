"""Phase 1 parallel director coordinator, deferred worktree, multi-turn safety, and async dispatch tests."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import zlib
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from kadvora_pm.api import create_app
from kadvora_pm.config import DEFAULT_ROSTER, save_roster
from kadvora_pm.db import HubDB
from kadvora_pm.drivers import get_driver
from kadvora_pm.drivers.base import BaseDriver, ParsedEvent, RunSpec
from kadvora_pm.runner import (
    DelegateRequest,
    GuardrailError,
    dispatch_async_via_daemon,
    execute_delegation,
    kill_run,
    prepare_delegation,
    reconcile_orphan_runs,
    resume_async_via_daemon,
    run_prepared_delegation,
)
from kadvora_pm.security import validate_roster_payload
from kadvora_pm.worktree import create_worktree, discard_worktree


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=repo_dir, check=True, capture_output=True)
    (repo_dir / "README.md").write_text("# Test Repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo_dir, check=True, capture_output=True)


def test_global_and_per_provider_concurrency_slots_fifo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    roster = {
        **DEFAULT_ROSTER,
        "guardrails": {
            **DEFAULT_ROSTER["guardrails"],
            "max_concurrent_runs": 2,
            "max_concurrent_per_provider": 1,
        },
    }
    save_roster(roster)

    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "slots_proj"
    proj_dir.mkdir()

    active_total = 0
    max_total_seen = 0
    active_by_prov: dict[str, int] = {}
    max_by_prov_seen: dict[str, int] = {}
    start_order: list[str] = []

    class _TimedApiDriver(BaseDriver):
        is_api_driver = True

        def __init__(self, pid: str) -> None:
            self.provider_id = pid

        def build_command(self, spec: RunSpec) -> list[str]:
            return []

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

        async def stream_api(self, spec: RunSpec):
            nonlocal active_total, max_total_seen
            active_total += 1
            max_total_seen = max(max_total_seen, active_total)
            active_by_prov[self.provider_id] = active_by_prov.get(self.provider_id, 0) + 1
            max_by_prov_seen[self.provider_id] = max(
                max_by_prov_seen.get(self.provider_id, 0), active_by_prov[self.provider_id]
            )
            start_order.append(f"{self.provider_id}:{spec.prompt.splitlines()[-1]}")
            try:
                await asyncio.sleep(0.18)
                yield ParsedEvent(kind="text", title="done", text_delta="ok", final_summary="ok")
            finally:
                active_total -= 1
                active_by_prov[self.provider_id] -= 1

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _TimedApiDriver(pid))
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    async def _run_three():
        p1 = prepare_delegation(
            DelegateRequest(provider="agy", task_title="Agy task one", prompt="one", project_path=str(proj_dir), isolation="readonly", role_name="backend", allow_paid_api=True),
            db=db,
        )
        await asyncio.sleep(0.01)
        p2 = prepare_delegation(
            DelegateRequest(provider="agy", task_title="Agy task two", prompt="two", project_path=str(proj_dir), isolation="readonly", role_name="frontend", allow_paid_api=True),
            db=db,
        )
        await asyncio.sleep(0.01)
        p3 = prepare_delegation(
            DelegateRequest(provider="openrouter", task_title="OpenRouter task three", prompt="three", project_path=str(proj_dir), isolation="readonly", role_name="qa", allow_paid_api=True),
            db=db,
        )
        return await asyncio.gather(
            run_prepared_delegation(p1, db=db),
            run_prepared_delegation(p2, db=db),
            run_prepared_delegation(p3, db=db),
        )

    results = asyncio.run(_run_three())
    assert all(r["status"] == "done" for r in results)
    assert max_total_seen == 2  # agy #1 + openrouter #3 ran concurrently!
    assert max_by_prov_seen["agy"] == 1  # per-provider cap strictly enforced!
    assert max_by_prov_seen["openrouter"] == 1
    agy_starts = [s for s in start_order if s.startswith("agy:")]
    assert agy_starts == ["agy:one", "agy:two"]  # strict FIFO within provider


def test_auto_retry_no_deadlock_with_max_concurrent_runs_one(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    roster = {
        **DEFAULT_ROSTER,
        "guardrails": {
            **DEFAULT_ROSTER["guardrails"],
            "max_concurrent_runs": 1,
            "max_concurrent_per_provider": 1,
        },
    }
    save_roster(roster)

    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "retry_proj"
    proj_dir.mkdir()
    attempts = {"count": 0}

    class _FlakyOnceDriver(BaseDriver):
        provider_id = "agy"

        def build_command(self, spec: RunSpec) -> list[str]:
            attempts["count"] += 1
            if attempts["count"] == 1:
                # Fail with recoverable rate-limit error on Attempt 1
                return [sys.executable, "-c", "import sys; sys.stderr.write('429 rate limit exceeded\\n'); sys.exit(1)"]
            return [sys.executable, "-c", "print('recovered ok')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return [ParsedEvent(kind="text", title="out", text_delta=line, final_summary=line.strip())]

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _FlakyOnceDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    req = DelegateRequest(
        provider="agy",
        task_title="Recoverable auto retry single slot",
        prompt="run work",
        project_path=str(proj_dir),
        isolation="readonly",
        role_name="qa",
        auto_retry_on_recoverable_failure=True,
    )
    final = asyncio.run(asyncio.wait_for(execute_delegation(req, db=db), timeout=10.0))
    assert final["status"] == "done"
    assert final["retry_count"] == 1
    assert final["supersedes_run_id"] is not None
    orig = db.get_run(final["supersedes_run_id"])
    assert orig is not None
    assert orig["status"] == "failed"
    assert orig["resolution_status"] == "superseded"
    assert orig["superseded_by_run_id"] == final["id"]


def test_kill_while_queued_and_during_starting_leaves_zero_orphan_worktrees(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    repo_dir = tmp_path / "wt_kill_repo"
    _init_git_repo(repo_dir)
    db = HubDB(tmp_path / "data" / "hub.db")

    class _DummyCliDriver(BaseDriver):
        provider_id = "agy"

        def build_command(self, spec: RunSpec) -> list[str]:
            return [sys.executable, "-c", "print('ok')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return [ParsedEvent(kind="text", title="out", text_delta=line)]

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _DummyCliDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    # 1. Kill while still `queued` -> worktree must NEVER be created on disk
    prep_q = prepare_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Killed while queued",
            prompt="do work",
            project_path=str(repo_dir),
            isolation="worktree",
            role_name="backend",
        ),
        db=db,
    )
    assert prep_q.run_record["status"] == "queued"
    assert prep_q.worktree_path is None
    kill_run(prep_q.run_id, reason="User cancelled queued job", db=db)
    res_q = asyncio.run(run_prepared_delegation(prep_q, db=db))
    assert res_q["status"] == "killed"
    assert not (repo_dir / ".pm-worktrees" / prep_q.run_id).exists()

    # 2. Kill racing DURING `git worktree add` in `starting` -> compensatory cleanup deletes worktree & branch!
    orig_create_wt = create_worktree

    def _create_wt_then_kill(proj_path: Path, *, run_id: str, role_name: str):
        wt = orig_create_wt(proj_path, run_id=run_id, role_name=role_name)
        kill_run(run_id, reason="Race kill during git worktree add", db=db)
        return wt

    monkeypatch.setattr("kadvora_pm.runner.create_worktree", _create_wt_then_kill)

    prep_s = prepare_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Killed during starting worktree add",
            prompt="do work",
            project_path=str(repo_dir),
            isolation="worktree",
            role_name="frontend",
        ),
        db=db,
    )
    res_s = asyncio.run(run_prepared_delegation(prep_s, db=db))
    assert res_s["status"] == "killed"
    assert res_s["worktree_path"] is None
    assert not (repo_dir / ".pm-worktrees" / prep_s.run_id).exists()


def test_multiturn_resume_guards_and_discard_snapshot_clears_all_siblings(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    repo_dir = tmp_path / "resume_repo"
    _init_git_repo(repo_dir)
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(repo_dir)

    class _StubCli(BaseDriver):
        provider_id = "agy"
        supports_resume = True

        def build_command(self, spec: RunSpec) -> list[str]:
            return [sys.executable, "-c", "print('ok')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _StubCli())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    # 1. Double-resume in `readonly` blocked by provider_session_id / resumed_from_run_id
    ro_t1 = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "security",
            "isolation": "readonly",
            "task_title": "Security audit T1",
            "prompt": "audit",
            "status": "done",
            "provider_session_id": "sess_shared_ro",
        }
    )
    prep_t2 = prepare_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Continuación: Security audit T1",
            prompt="follow up 1",
            project_path=str(repo_dir),
            isolation="readonly",
            role_name="security",
            resume_run_id=ro_t1["id"],
        ),
        db=db,
    )
    assert prep_t2.run_record["status"] == "queued"

    with pytest.raises(GuardrailError, match="active follow-up|session"):
        prepare_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Continuación 2: Security audit T1",
                prompt="follow up 2",
                project_path=str(repo_dir),
                isolation="readonly",
                role_name="security",
                resume_run_id=ro_t1["id"],
            ),
            db=db,
        )
    kill_run(prep_t2.run_id, reason="cleanup", db=db)

    # 2. Post-merge worktree resume blocked (Blind Spot D2)
    wt_merged = create_worktree(repo_dir, run_id="run_wt_merged", role_name="backend")
    merged_t1 = db.create_run(
        {
            "id": "run_wt_merged",
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "backend",
            "isolation": "worktree",
            "task_title": "Merged worktree T1",
            "prompt": "impl",
            "status": "done",
            "provider_session_id": "sess_wt_m",
            "worktree_path": str(wt_merged.worktree_path),
            "branch_name": wt_merged.branch_name,
            "base_branch": wt_merged.base_branch,
            "base_commit": wt_merged.base_commit,
            "merged_at": "2026-12-17T12:00:00+00:00",
        }
    )
    with pytest.raises(GuardrailError, match="already merged"):
        prepare_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Continuación post-merge",
                prompt="more work",
                project_path=str(repo_dir),
                isolation="worktree",
                role_name="backend",
                resume_run_id=merged_t1["id"],
            ),
            db=db,
        )
    discard_worktree(repo_dir, worktree_path=wt_merged.worktree_path, branch_name=wt_merged.branch_name)

    # 3. Pre-discard backup snapshot preserves uncommitted non-sensitive files, NEVER hashes secrets into `.git/objects`,
    # AND clears ALL sibling turns (D3)
    wt_shared = create_worktree(repo_dir, run_id="run_wt_sib1", role_name="frontend")
    (wt_shared.worktree_path / "wip_feature.ts").write_text("export const draft = 42;\n", encoding="utf-8")
    secret_marker = "NEVER_HASH_THIS_SECRET_BLOB_987654"
    (wt_shared.worktree_path / ".env").write_text(f"SECRET_TOKEN={secret_marker}\n", encoding="utf-8")

    sib1 = db.create_run(
        {
            "id": "run_wt_sib1",
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "frontend",
            "isolation": "worktree",
            "task_title": "Shared WT T1",
            "prompt": "t1",
            "status": "done",
            "provider_session_id": "sess_sib",
            "worktree_path": str(wt_shared.worktree_path),
            "branch_name": wt_shared.branch_name,
            "base_branch": wt_shared.base_branch,
            "base_commit": wt_shared.base_commit,
        }
    )
    sib2 = db.create_run(
        {
            "id": "run_wt_sib2",
            "project_id": proj["id"],
            "root_run_id": sib1["id"],
            "resumed_from_run_id": sib1["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "frontend",
            "isolation": "worktree",
            "task_title": "Shared WT T2",
            "prompt": "t2",
            "status": "done",
            "provider_session_id": "sess_sib",
            "worktree_path": str(wt_shared.worktree_path),
            "branch_name": wt_shared.branch_name,
            "base_branch": wt_shared.base_branch,
            "base_commit": wt_shared.base_commit,
        }
    )

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})
    disc = client.post(f"/api/runs/{sib2['id']}/discard")
    assert disc.status_code == 200
    body = disc.json()
    assert body["backup_ref"].startswith("refs/kadvora-backups/")
    assert body["snapshotted_uncommitted"] is True

    # Backup ref actually contains `wip_feature.ts`, NEVER contains `.env`, AND zero loose git objects contain the secret!
    tree_files = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", body["backup_ref"]],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert "wip_feature.ts" in tree_files
    assert ".env" not in tree_files
    for obj_file in (repo_dir / ".git" / "objects").rglob("*"):
        if obj_file.is_file() and obj_file.parent.name not in {"info", "pack"}:
            raw_obj = zlib.decompress(obj_file.read_bytes())
            assert secret_marker.encode() not in raw_obj

    # BOTH sibling turns had `worktree_path` cleared (D3)
    assert db.get_run(sib1["id"])["worktree_path"] is None
    assert db.get_run(sib2["id"])["worktree_path"] is None

    # Resuming a discarded worktree is blocked cleanly (Opus N5)
    with pytest.raises(GuardrailError, match="discarded|no longer exists"):
        prepare_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Continuación discarded",
                prompt="try resume",
                project_path=str(repo_dir),
                isolation="worktree",
                role_name="frontend",
                resume_run_id=sib2["id"],
            ),
            db=db,
        )


def test_async_dispatch_db_id_isolation_and_parent_forwarding(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "async_proj"
    proj_dir.mkdir()
    proj = db.upsert_project(proj_dir)
    parent = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "director",
            "origin": "director",
            "isolation": "external",
            "task_title": "Director parent",
            "prompt": "orchestrate",
            "status": "running",
        }
    )

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict) -> None:
            self.status_code = status_code
            self._payload = payload
            self.headers = {"content-type": "application/json"}
            self.text = str(payload)

        @property
        def is_success(self) -> bool:
            return 200 <= self.status_code < 300

        def raise_for_status(self) -> None:
            if not self.is_success:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self) -> dict:
            return self._payload

    # 1. Mismatched `db_id` MUST be rejected (prevents pytest leaking to live :4310 hub)
    monkeypatch.setattr(
        "kadvora_pm.runner.httpx.get",
        lambda url, timeout=2.0: _FakeResp(200, {"status": "ok", "db_id": "deadbeef12345678"}),
    )
    req = DelegateRequest(
        provider="agy",
        task_title="Isolated async task",
        prompt="work",
        project_path=str(proj_dir),
        isolation="readonly",
        role_name="qa",
    )
    with pytest.raises(RuntimeError, match="different database"):
        dispatch_async_via_daemon(req, db=db, hub_url="http://127.0.0.1:4310")

    # 2. Matching `db_id` forwards explicit PM_PARENT_RUN_ID over HTTP with X-Kadvora-Token
    captured_post: dict = {}

    monkeypatch.setattr(
        "kadvora_pm.runner.httpx.get",
        lambda url, timeout=2.0: _FakeResp(200, {"status": "ok", "db_id": db.get_db_id()}),
    )

    def _fake_post(url: str, *, json: dict, headers: dict, timeout: float):
        captured_post["url"] = url
        captured_post["json"] = json
        captured_post["headers"] = headers
        return _FakeResp(200, {"status": "started", "run_id": "run_async_1", "root_run_id": parent["id"]})

    monkeypatch.setattr("kadvora_pm.runner.httpx.post", _fake_post)

    res = dispatch_async_via_daemon(
        req,
        db=db,
        hub_url="http://127.0.0.1:4310",
        env={"PM_PARENT_RUN_ID": parent["id"], "PM_ROOT_RUN_ID": parent["id"]},
    )
    assert res["async"] is True
    assert res["run_id"] == "run_async_1"
    assert captured_post["url"] == "http://127.0.0.1:4310/api/delegate"
    assert captured_post["json"]["parent_run_id"] == parent["id"]
    assert captured_post["json"]["root_run_id"] == parent["id"]
    assert captured_post["headers"]["X-Kadvora-Token"]


def test_reconcile_respects_live_owner_pid_and_cleans_dead_queued_and_running(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    from kadvora_pm.runner import _read_proc_starttime

    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "reconcile_proj"
    proj_dir.mkdir()
    proj = db.upsert_project(proj_dir)

    live_pid = os.getpid()
    live_st = _read_proc_starttime(live_pid)

    # API run owned by a STILL-LIVING external process (must NOT be killed by daemon restart!)
    live_api = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "openrouter",
            "model": "openai/gpt-6.3-astra",
            "role_name": "qa",
            "task_title": "Live MCP API run",
            "prompt": "audit",
            "status": "running",
            "pid": None,
            "owner_pid": live_pid,
            "owner_starttime": live_st,
        }
    )
    # Queued run whose owner died (MUST be reconciled!)
    dead_queued = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "frontend",
            "task_title": "Orphan queued run",
            "prompt": "ui",
            "status": "queued",
            "owner_pid": 999_999_991,
            "owner_starttime": "12345",
        }
    )
    # Starting run whose owner died (MUST be reconciled!)
    dead_starting = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "backend",
            "task_title": "Orphan starting run",
            "prompt": "api",
            "status": "starting",
            "owner_pid": 999_999_992,
            "owner_starttime": "12345",
        }
    )

    count = reconcile_orphan_runs(db=db)
    assert count == 2
    assert db.get_run(live_api["id"])["status"] == "running"
    assert db.get_run(dead_queued["id"])["status"] == "failed"
    assert db.get_run(dead_starting["id"])["status"] == "failed"


def test_codex_resume_flags_driver_capabilities_agy_partial_abort_and_roster_validation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    # 1. Permission flags belong to exec, before resume. Keep the prompt after the delimiter.
    codex = get_driver("codex")
    ro_res = codex.build_command(
        RunSpec(
            provider="codex",
            model="gpt-6.3-astra",
            effort="high",
            mode="plan",
            isolation="readonly",
            prompt="-leading-dash-prompt",
            cwd=".",
            resume_session_id="thr_99",
        )
    )
    assert ro_res[:10] == [
        "codex",
        "exec",
        "--sandbox",
        "read-only",
        "--disable",
        "multi_agent",
        "--disable",
        "multi_agent_v2",
        "resume",
        "thr_99",
    ]
    assert "--approve-for-me" not in ro_res
    assert ro_res[-2] == "--"
    assert "-leading-dash-prompt" in ro_res[-1]

    wt_res = codex.build_command(
        RunSpec(
            provider="codex",
            model="gpt-6.3-astra",
            effort="high",
            mode="auto",
            isolation="worktree",
            prompt="edit",
            cwd=".",
            resume_session_id="thr_99",
            autonomy_profile="project_autonomous",
        )
    )
    assert wt_res[:-2] == [
        "codex",
        "exec",
        "--approve-for-me",
        "--disable",
        "multi_agent",
        "--disable",
        "multi_agent_v2",
        "resume",
        "thr_99",
        "--json",
        "--model",
        "gpt-6.3-astra",
    ]
    assert wt_res[-2:] == ["--", "edit"]

    # 2. Declarative driver capabilities (BaseDriver defaults conservative False; real drivers explicit)
    assert BaseDriver.supports_resume is False
    assert get_driver("agy").capabilities()["supports_resume"] is True
    assert get_driver("codex").capabilities()["supports_resume"] is True
    assert get_driver("claude").capabilities()["supports_resume"] is True
    assert get_driver("opencode").capabilities()["supports_resume"] is True
    assert get_driver("openrouter").capabilities()["supports_resume"] is False

    # 3. Security roster validation accepts valid concurrency caps and rejects invalid ones
    ok = validate_roster_payload({"guardrails": {"max_concurrent_runs": 4, "max_concurrent_per_provider": 2}})
    assert ok["guardrails"]["max_concurrent_runs"] == 4
    with pytest.raises(ValueError, match="max_concurrent_runs"):
        validate_roster_payload({"guardrails": {"max_concurrent_runs": 99}})
    with pytest.raises(ValueError, match="max_concurrent_per_provider"):
        validate_roster_payload({"guardrails": {"max_concurrent_per_provider": 0}})

    # 4. Headless `agy` partial-text permission abort is caught even when intro text was emitted!
    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "agy_abort_proj"
    proj_dir.mkdir()

    class _AgyPartialAbortDriver(BaseDriver):
        provider_id = "agy"

        def build_command(self, spec: RunSpec) -> list[str]:
            return [
                sys.executable,
                "-c",
                "import sys; print('Voy a revisar los archivos...'); "
                "sys.stderr.write('Error: tool run_command required the \"command\" permission\\n'); "
                "sys.exit(0)",
            ]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return [ParsedEvent(kind="text", title="intro", text_delta=line)]

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _AgyPartialAbortDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    res = asyncio.run(
        execute_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Agy partial abort test",
                prompt="inspect",
                project_path=str(proj_dir),
                isolation="readonly",
                role_name="qa",
            ),
            db=db,
        )
    )
    assert res["status"] == "failed"
    assert res["auto_triage"]["failure_category"] == "headless_permission_denied"


def test_audit_hardening_dead_fifo_ssrf_forking_atomic_supersede_and_recovery(tmp_path: Path, monkeypatch) -> None:
    """Regression suite covering all 8 triple-audit findings on Phase 1."""
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr("kadvora_pm.runner._WAIT_RECONCILE_INTERVAL_S", 0.05)

    repo_dir = tmp_path / "audit_repo"
    _init_git_repo(repo_dir)
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(repo_dir)

    # 1. Loopback SSRF guard rejects remote hosts / credentials / paths BEFORE sending X-Kadvora-Token
    req_ssrf = DelegateRequest(
        provider="agy",
        task_title="SSRF check",
        prompt="work",
        project_path=str(repo_dir),
        isolation=None,
        role_name="qa",
    )
    for bad_url in (
        "https://evil.example.com",
        "http://127.0.0.1@evil.example.com:4310",
        "http://169.254.169.254",
        "http://127.0.0.1:4310/extra",
    ):
        with pytest.raises(ValueError, match="rejected for security"):
            dispatch_async_via_daemon(req_ssrf, db=db, hub_url=bad_url)

    # 2. `dispatch_async_via_daemon` preserves `isolation=None` & normalizes `httpx.ConnectError` -> RuntimeError;
    #    `resume_async_via_daemon` forwards `PM_PARENT_RUN_ID`/`PM_ROOT_RUN_ID`!
    class _OkHealth:
        status_code = 200
        headers = {"content-type": "application/json"}
        is_success = True
        text = "{}"

        def __init__(self, data: dict) -> None:
            self._data = data

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return self._data

    monkeypatch.setattr(
        "kadvora_pm.runner.httpx.get",
        lambda url, timeout=2.0: _OkHealth({"status": "ok", "db_id": db.get_db_id()}),
    )
    captured_posts: list[dict] = []

    def _capture_post(url: str, *, json: dict, headers: dict, timeout: float):
        captured_posts.append({"url": url, "json": json})
        return _OkHealth({"status": "started", "run_id": "run_async_ok"})

    monkeypatch.setattr("kadvora_pm.runner.httpx.post", _capture_post)
    dispatch_async_via_daemon(req_ssrf, db=db, hub_url="http://127.0.0.1:4310")
    assert captured_posts[-1]["json"]["isolation"] is None
    assert captured_posts[-1]["json"]["sandbox"] is True

    resume_async_via_daemon(
        "run_prev_1",
        "continue",
        db=db,
        hub_url="http://127.0.0.1:4310",
        env={"PM_PARENT_RUN_ID": "run_dir_parent", "PM_ROOT_RUN_ID": "run_dir_root"},
    )
    assert captured_posts[-1]["url"] == "http://127.0.0.1:4310/api/runs/run_prev_1/resume"
    assert captured_posts[-1]["json"]["parent_run_id"] == "run_dir_parent"
    assert captured_posts[-1]["json"]["root_run_id"] == "run_dir_root"

    monkeypatch.setattr(
        "kadvora_pm.runner.httpx.post",
        lambda *a, **kw: (_ for _ in ()).throw(httpx.ConnectError("refused")),
    )
    with pytest.raises(RuntimeError, match="Connection error"):
        dispatch_async_via_daemon(req_ssrf, db=db, hub_url="http://127.0.0.1:4310")

    # 3. Dead-owner FIFO head-of-line deadlock recovery inside `_wait_for_slot`!
    class _FastDriver(BaseDriver):
        provider_id = "agy"
        supports_resume = True

        def build_command(self, spec: RunSpec) -> list[str]:
            return [sys.executable, "-c", "print('live ok')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return [ParsedEvent(kind="text", title="out", text_delta=line, final_summary=line.strip())]

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _FastDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    dead_head = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "backend",
            "task_title": "Dead FIFO Head",
            "prompt": "dead",
            "status": "queued",
            "started_at": "2020-01-01T00:00:00+00:00",
            "owner_pid": 999_999_993,
            "owner_starttime": "55555",
        }
    )
    live_behind = asyncio.run(
        asyncio.wait_for(
            execute_delegation(
                DelegateRequest(
                    provider="agy",
                    task_title="Live behind dead FIFO head",
                    prompt="live work",
                    project_path=str(repo_dir),
                    isolation="readonly",
                    role_name="frontend",
                ),
                db=db,
            ),
            timeout=5.0,
        )
    )
    assert live_behind["status"] == "done"
    assert db.get_run(dead_head["id"])["status"] == "failed"

    # 4. Illegal multi-turn thread forking blocked (`T1 done -> T2 done`, resuming T1 again must fail!)
    t1 = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "qa",
            "isolation": "readonly",
            "task_title": "Linear Thread T1",
            "prompt": "turn 1",
            "status": "done",
            "provider_session_id": "sess_linear_1",
        }
    )
    t2 = db.create_run(
        {
            "project_id": proj["id"],
            "root_run_id": t1["id"],
            "resumed_from_run_id": t1["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "qa",
            "isolation": "readonly",
            "task_title": "Continuación: Linear Thread T1",
            "prompt": "turn 2",
            "status": "done",
            "provider_session_id": "sess_linear_1",
        }
    )
    with pytest.raises(GuardrailError, match=t2["id"]):
        prepare_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Fork attempt on T1",
                prompt="fork",
                project_path=str(repo_dir),
                isolation="readonly",
                role_name="qa",
                resume_run_id=t1["id"],
            ),
            db=db,
        )

    # 5. Atomic active-target supersede prevents double-supersede AND unread inbox preserved on admission rejection
    active_target = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "backend",
            "isolation": "readonly",
            "task_title": "Stuck Active Target",
            "prompt": "stuck",
            "status": "running",
        }
    )
    sub1 = prepare_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Stuck Active Target",
            prompt="replace 1",
            project_path=str(repo_dir),
            isolation="readonly",
            role_name="backend",
            supersedes_run_id=active_target["id"],
        ),
        db=db,
    )
    t_after = db.get_run(active_target["id"])
    assert t_after["status"] == "killed"
    assert t_after["superseded_by_run_id"] == sub1.run_id
    # Second supersede on the same target MUST be rejected!
    unread_msg = db.create_message(
        root_run_id=active_target["root_run_id"],
        from_label="Director",
        to_target="backend",
        body="Important unread note",
    )
    with pytest.raises(GuardrailError, match="Substitute"):
        prepare_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Stuck Active Target",
                prompt="replace 2",
                project_path=str(repo_dir),
                isolation="readonly",
                role_name="backend",
                root_run_id=active_target["root_run_id"],
                supersedes_run_id=active_target["id"],
            ),
            db=db,
        )
    # Message remained unread because admission rolled back!
    still_unread = db.list_messages(root_run_id=active_target["root_run_id"], to_target="backend", unread_only=True)
    assert any(m["id"] == unread_msg["id"] for m in still_unread)
    kill_run(sub1.run_id, reason="cleanup", db=db)

    # 6. `agy` substantive recovered report (>=250 chars, ending with text) is NOT discarded as failed;
    #    whereas JSON `tool_result.error` permission abort with short intro IS caught!
    class _AgyRecoveredDriver(BaseDriver):
        provider_id = "agy"

        def build_command(self, spec: RunSpec) -> list[str]:
            return [sys.executable, "-c", "print('EV1'); print('EV2')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            if "EV1" in line:
                return [
                    ParsedEvent(
                        kind="tool_result",
                        title="Tool denied",
                        is_error=True,
                        payload={"error": 'Tool run_command required the "command" permission'},
                    )
                ]
            return [
                ParsedEvent(
                    kind="text",
                    title="Report",
                    text_delta="Detailed recovery audit report: " + ("findings verified cleanly. " * 14),
                )
            ]

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _AgyRecoveredDriver())
    rec = asyncio.run(
        execute_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Agy recovered after denied command",
                prompt="audit",
                project_path=str(repo_dir),
                isolation="readonly",
                role_name="security",
            ),
            db=db,
        )
    )
    assert rec["status"] == "done"

    # 7. Exception between `create_worktree` and `_stream_running_attempt` cleans up worktree & finalizes `failed`!
    calls = {"build": 0}

    class _ExplodeSecondBuild(BaseDriver):
        provider_id = "agy"

        def build_command(self, spec: RunSpec) -> list[str]:
            calls["build"] += 1
            if calls["build"] >= 2:
                raise RuntimeError("Simulated post-worktree build_command crash")
            return [sys.executable, "-c", "print('ok')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _ExplodeSecondBuild())
    failed_wt = asyncio.run(
        execute_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Crash after worktree add",
                prompt="work",
                project_path=str(repo_dir),
                isolation="worktree",
                role_name="backend",
            ),
            db=db,
        )
    )
    assert failed_wt["status"] == "failed"
    assert "Simulated post-worktree" in failed_wt["error_message"]
    assert failed_wt["worktree_path"] is None
    assert not (repo_dir / ".pm-worktrees" / failed_wt["id"]).exists()

    # 8. Self-orphan grace cleanup reaps abandoned self-owned runs outside active/reserved sets
    leaked_self = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "worker",
            "task_title": "Abandoned self-owned run",
            "prompt": "leak",
            "status": "queued",
            "owner_pid": os.getpid(),
        }
    )
    assert reconcile_orphan_runs(db=db, self_orphan_grace_seconds=0.0) >= 1
    assert db.get_run(leaked_self["id"])["status"] == "failed"


def test_shared_worktree_non_tip_merge_blocked_and_light_mission_endpoint(tmp_path: Path, monkeypatch) -> None:
    """Verify Phase 2 backend hardening: dirty non-tip merge blocked, diff-preview synced, light mission tree."""
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    repo_dir = tmp_path / "merge_tip_repo"
    _init_git_repo(repo_dir)
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(repo_dir)

    wt = create_worktree(repo_dir, run_id="run_tip_t1", role_name="backend")
    (wt.worktree_path / "feature.py").write_text("print('turn 1')\n", encoding="utf-8")

    t1 = db.create_run(
        {
            "id": "run_tip_t1",
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "backend",
            "isolation": "worktree",
            "task_title": "Implement shared feature",
            "prompt": "t1",
            "status": "done",
            "provider_session_id": "sess_tip",
            "worktree_path": str(wt.worktree_path),
            "branch_name": wt.branch_name,
            "base_branch": wt.base_branch,
            "base_commit": wt.base_commit,
            "git_diff": "diff --git a/a.py b/a.py\n" + ("+line\n" * 100),
            "started_at": "2026-12-17T10:00:00+00:00",
        }
    )
    # T2 ran later on the SAME worktree, failed, and was dismissed -> merging T1 MUST STILL BE BLOCKED!
    t2 = db.create_run(
        {
            "id": "run_tip_t2",
            "project_id": proj["id"],
            "root_run_id": t1["id"],
            "resumed_from_run_id": t1["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "backend",
            "isolation": "worktree",
            "task_title": "Continuación: Implement shared feature",
            "prompt": "t2",
            "status": "failed",
            "resolution_status": "dismissed",
            "provider_session_id": "sess_tip",
            "worktree_path": str(wt.worktree_path),
            "branch_name": wt.branch_name,
            "base_branch": wt.base_branch,
            "base_commit": wt.base_commit,
            "started_at": "2026-12-17T10:05:00+00:00",
        }
    )

    with pytest.raises(ValueError, match=t2["id"]):
        db.validate_run_mergeable(t1["id"])

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # diff-preview reflects validate_run_mergeable (`can_merge: False` + actionable warning)
    dp = client.get(f"/api/runs/{t1['id']}/diff-preview")
    assert dp.status_code == 200
    dp_body = dp.json()
    assert dp_body["can_merge"] is False
    assert any(t2["id"] in w for w in dp_body["warnings"])

    # Light mission tree strips heavy `git_diff` blobs
    light_m = client.get(f"/api/missions/{t1['id']}?light=true")
    assert light_m.status_code == 200
    m_runs = light_m.json()["runs"]
    assert len(m_runs) == 2
    assert all(r.get("git_diff", "") == "" for r in m_runs)

    discard_worktree(repo_dir, worktree_path=wt.worktree_path, branch_name=wt.branch_name)
