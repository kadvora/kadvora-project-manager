"""Phase 0 stability foundation tests: PM_* env isolation, SQLite revision, lightweight SSE, batched live metrics."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from kadvora_pm.api import create_app
from kadvora_pm.db import HubDB
from kadvora_pm.drivers.base import BaseDriver, ParsedEvent, RunSpec
from kadvora_pm.runner import DelegateRequest, execute_delegation
from kadvora_pm.server_ctl import strip_pm_env


def test_strip_pm_env_and_http_daemon_ignores_inherited_pm_vars(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    cleaned = strip_pm_env(
        {
            "PATH": "/usr/bin",
            "OPENROUTER_API_KEY": "sk-test",
            "PM_PARENT_RUN_ID": "run_leaked_parent",
            "PM_ROOT_RUN_ID": "run_leaked_root",
            "PM_CALLER_LABEL": "Leaked Worker",
            "PM_DEPTH": "1",
        }
    )
    assert cleaned == {"PATH": "/usr/bin", "OPENROUTER_API_KEY": "sk-test"}

    # Simulate a contaminated uvicorn process that inherited PM_PARENT_RUN_ID
    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    proj = db.upsert_project(proj_dir)
    leaked_parent = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "worker",
            "task_title": "Leaked parent",
            "prompt": "old",
            "status": "done",
        }
    )
    monkeypatch.setenv("PM_PARENT_RUN_ID", leaked_parent["id"])
    monkeypatch.setenv("PM_ROOT_RUN_ID", leaked_parent["id"])

    # Stub driver so POST /api/runs runs fast and cleanly without external CLI
    class _FastDriver(BaseDriver):
        provider_id = "agy"

        def build_command(self, spec: RunSpec) -> list[str]:
            return [sys.executable, "-c", "print('ok')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return [ParsedEvent(kind="text", title="ok", text_delta=line)]

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _FastDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})
    res = client.post(
        "/api/runs",
        json={
            "provider": "agy",
            "task_title": "Clean UI task",
            "prompt": "Do something",
            "project_path": str(proj_dir),
            "isolation": "readonly",
            "role_name": "frontend",
        },
    )
    assert res.status_code == 200
    body = res.json()
    created = db.get_run(body["run_id"])
    assert created is not None
    assert created["parent_run_id"] is None
    assert created["root_run_id"] == created["id"]
    assert created["depth"] == 0


def test_cross_process_hub_revision_and_lightweight_sse_payload(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db_path = tmp_path / "data" / "hub.db"
    db_daemon = HubDB(db_path)
    db_cli = HubDB(db_path)

    proj_dir = tmp_path / "demo"
    proj_dir.mkdir()
    proj = db_daemon.upsert_project(proj_dir)

    big_diff = "+" + ("x" * 20_000)
    big_prompt = "P" * 1_500
    big_summary = "S" * 3_000

    rev0 = db_daemon.get_hub_revision()
    # Mutate from a separate HubDB instance (simulating another CLI/MCP process)
    run = db_cli.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "backend",
            "task_title": "Heavy diff run",
            "prompt": big_prompt,
            "summary": big_summary,
            "git_diff": big_diff,
            "git_diff_stat": "1 file changed, 500 insertions(+)",
            "status": "done",
        }
    )
    rev1 = db_daemon.get_hub_revision()
    assert rev1 > rev0

    app = create_app(db=db_daemon)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # GET /api/runs includes X-Hub-Revision header and supports light=true
    res_light = client.get("/api/runs?light=true")
    assert res_light.status_code == 200
    assert int(res_light.headers["X-Hub-Revision"]) == rev1
    rows_light = res_light.json()
    assert len(rows_light) == 1
    assert rows_light[0]["git_diff"] == ""
    assert len(rows_light[0]["prompt"]) == 300
    assert len(rows_light[0]["summary"]) == 600
    assert rows_light[0]["git_diff_stat"] == "1 file changed, 500 insertions(+)"

    # Full detail endpoint preserves untruncated fields
    res_detail = client.get(f"/api/runs/{run['id']}")
    assert res_detail.status_code == 200
    full_run = res_detail.json()["run"]
    assert full_run["git_diff"] == big_diff
    assert full_run["prompt"] == big_prompt
    assert full_run["summary"] == big_summary

    # SSE snapshot uses lightweight payload and includes monotonic revision
    sse = client.get("/api/events/stream?once=true")
    assert sse.status_code == 200
    data_line = next(ln for ln in sse.text.splitlines() if ln.startswith("data: "))
    snap = json.loads(data_line.removeprefix("data: "))
    assert snap["revision"] == rev1
    assert snap["runs"][0]["git_diff"] == ""
    assert len(snap["runs"][0]["prompt"]) == 300

    # Idle delta poll returns None; mutation from separate HubDB triggers update with higher revision
    last_id = snap["last_event_id"]
    next_id, next_rev, delta_none = db_daemon.poll_sse_delta(last_id, rev1)
    assert delta_none is None
    assert next_rev == rev1

    db_cli.update_run(run["id"], {"resolution_note": "checked"})
    next_id2, next_rev2, delta = db_daemon.poll_sse_delta(next_id, next_rev)
    assert delta is not None
    assert next_rev2 > rev1
    assert delta["revision"] == next_rev2


def test_batched_live_metrics_flush_persists_live_costs_for_api_and_cli(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr("kadvora_pm.runner.LIVE_METRICS_FLUSH_INTERVAL_S", 0.05)

    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "api_proj"
    proj_dir.mkdir()

    update_calls: list[dict] = []
    orig_update = db.update_run

    def _spy_update(run_id: str, updates: dict):
        update_calls.append(dict(updates))
        return orig_update(run_id, updates)

    monkeypatch.setattr(db, "update_run", _spy_update)

    class _StreamingApiDriver(BaseDriver):
        provider_id = "openrouter"
        is_api_driver = True

        def build_command(self, spec: RunSpec) -> list[str]:
            return []

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

        async def stream_api(self, spec: RunSpec):
            for i in range(1, 7):
                yield ParsedEvent(
                    kind="text",
                    title=f"chunk {i}",
                    text_delta=f"chunk {i}\n",
                    input_tokens=10_000 * i,
                    output_tokens=1_000 * i,
                    cost_usd=0.01 * i,
                )
                if i == 3:
                    await asyncio.sleep(0.08)

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _StreamingApiDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    req = DelegateRequest(
        provider="openrouter",
        model="openai/gpt-6.3-astra",
        task_title="Live API cost flush",
        prompt="Stream tokens",
        project_path=str(proj_dir),
        isolation="readonly",
        role_name="qa",
        allow_paid_api=True,
    )
    result = asyncio.run(execute_delegation(req, db=db))
    assert result["status"] == "done"
    # Batched live flush should have persisted live cost_usd during the stream, NOT 6 times (once per event)
    cost_flushes = [u for u in update_calls if "cost_usd" in u]
    assert 1 <= len(cost_flushes) <= 3
    assert any(u["cost_usd"] > 0 for u in cost_flushes)


def test_concurrent_prepare_delegation_inplace_serialized_and_starting_guards(tmp_path: Path, monkeypatch) -> None:
    import concurrent.futures

    import pytest

    from kadvora_pm.runner import (
        GuardrailError,
        kill_run,
        prepare_delegation,
        reconcile_orphan_runs,
    )

    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "concurrent_proj"
    proj_dir.mkdir()

    class _StubDriver(BaseDriver):
        provider_id = "agy"

        def build_command(self, spec: RunSpec) -> list[str]:
            return [sys.executable, "-c", "print('ok')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _StubDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    def _launch(idx: int) -> str:
        req = DelegateRequest(
            provider="agy",
            task_title=f"Inplace task number {idx}",
            prompt="edit",
            project_path=str(proj_dir),
            isolation="inplace",
            role_name="backend",
        )
        return prepare_delegation(req, db=db).run_id

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_launch, i) for i in range(4)]
        outcomes = []
        for f in futs:
            try:
                outcomes.append(("ok", f.result()))
            except GuardrailError:
                outcomes.append(("blocked", ""))

    ok_runs = [rid for kind, rid in outcomes if kind == "ok"]
    blocked = [kind for kind, _ in outcomes if kind == "blocked"]
    assert len(ok_runs) == 1
    assert len(blocked) == 3

    # Verify `'starting'` state is respected by kill, discard, merge, list_projects, and reconcile
    proj = db.upsert_project(proj_dir)
    starting_run = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "frontend",
            "task_title": "Provisioning worktree",
            "prompt": "work",
            "status": "starting",
            "worktree_path": str(tmp_path / "wt_starting"),
            "branch_name": "agents/main/frontend-start",
            "base_branch": "main",
        }
    )
    assert db.get_run(ok_runs[0])["status"] == "queued"
    projs = db.list_projects()
    assert projs[0]["active_runs"] == 1  # 1 starting (ok_runs[0] waits in queued until slot acquired)

    with pytest.raises(ValueError):
        db.validate_run_discardable(starting_run["id"])
    with pytest.raises(ValueError):
        db.validate_run_mergeable(starting_run["id"])

    killed = kill_run(starting_run["id"], reason="Cancel while starting", db=db)
    assert killed["status"] == "killed"

    # Reconcile cleans up orphaned `starting` runs too
    orphan_starting = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "qa",
            "task_title": "Orphan starting run",
            "prompt": "check",
            "status": "starting",
        }
    )
    # Also kill the earlier running stub so reconcile only targets what we inspect
    kill_run(ok_runs[0], reason="cleanup", db=db)
    reconciled = reconcile_orphan_runs(db=db)
    assert reconciled == 1
    assert db.get_run(orphan_starting["id"])["status"] == "failed"


def test_db_epoch_reset_recovery_and_latest_events_tail(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj_dir = tmp_path / "tail_proj"
    proj_dir.mkdir()
    proj = db.upsert_project(proj_dir)

    run = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "backend",
            "task_title": "Long event stream",
            "prompt": "stream",
            "status": "done",
        }
    )
    for i in range(1, 16):
        db.append_event(run["id"], "text", f"ev-{i}")

    # Latest 5 events returned in chronological ascending seq order
    tail = db.list_events(run["id"], limit=5)
    assert [e["seq"] for e in tail] == [11, 12, 13, 14, 15]

    # DB reset simulation: poll_sse_delta with stale higher last_event_id & last_revision recovers cleanly
    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})
    res = client.get("/api/runs?light=true")
    assert res.headers.get("X-Hub-Epoch")

    next_id, next_rev, delta = db.poll_sse_delta(last_event_id=99999, last_revision=99999)
    assert delta is not None
    assert delta["db_epoch"] == res.headers["X-Hub-Epoch"]
    assert next_id == 15
    assert next_rev == db.get_hub_revision()
    assert len(delta["events"]) == 15

    # Tree budget exclude_run_id avoids double-counting current run's own spend
    r_sib = db.create_run(
        {
            "project_id": proj["id"],
            "root_run_id": run["id"],
            "provider": "openrouter",
            "model": "openai/gpt-6.3-astra",
            "billing_type": "api",
            "role_name": "qa",
            "task_title": "Sibling budget",
            "prompt": "p",
            "status": "running",
            "max_budget_usd": 1.0,
            "cost_usd": 0.40,
            "estimated_equivalent_usd": 0.40,
        }
    )
    db.update_run(run["id"], {"billing_type": "api", "cost_usd": 0.25, "estimated_equivalent_usd": 0.25, "max_budget_usd": 1.0})
    excl = db.get_tree_budget_status(run["id"], exclude_run_id=r_sib["id"])
    assert excl["spent_usd"] == 0.25
    full = db.get_tree_budget_status(run["id"])
    assert full["spent_usd"] == 0.65

