"""Regression checks for the dashboard's multi-project and team workflows."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from test_phase3_product import _init_git_repo

from kadvora_pm import api, runner
from kadvora_pm.db import HubDB
from kadvora_pm.runner import DelegateRequest, prepare_delegation


@pytest.fixture
async def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(runner, "_RESERVED_LOCAL_RUNS", set())
    tools = tmp_path / "bin"
    tools.mkdir()
    agy = tools / "agy"
    agy.write_text("#!/bin/sh\nexit 88\n")
    agy.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    db = HubDB(tmp_path / "data" / "hub.db")
    project = db.upsert_project(repo)
    app = api.create_app(db=db)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://127.0.0.1",
        headers={"X-Kadvora-Token": app.state.auth_token},
    ) as client:
        yield SimpleNamespace(db=db, repo=repo, project=project, client=client)


def make_team(hub, size, **overrides):
    return hub.db.create_template(
        name="Test",
        steps=[
            dict(
                {
                    "role_name": f"member{i}",
                    "provider": "agy",
                    "isolation": "readonly",
                    "task_title": f"Step {i}",
                    "prompt_template": "Test {{goal}}",
                    "parallel_group": 1,
                },
                **overrides,
            )
            for i in range(size)
        ],
    )["id"]


async def launch(hub, template, **params):
    response = await hub.client.post(
        f"/api/templates/{template}/launch",
        json={"project_path": str(hub.repo), "goal": "demo", **params},
    )
    if api._BACKGROUND_TASKS:
        await asyncio.gather(*list(api._BACKGROUND_TASKS))
    return response


async def test_rejected_team_never_blocks_next_job(hub, monkeypatch):
    assert (await launch(hub, make_team(hub, 9))).status_code == 409
    assert hub.db.list_runs() == []

    def prepare(req, **kwargs):
        if req.role_name == "member1":
            raise ValueError("Invalid second step")
        return prepare_delegation(req, **kwargs)

    monkeypatch.setattr(api, "prepare_delegation", prepare)
    assert (await launch(hub, make_team(hub, 2))).status_code == 400
    assert not hub.db.list_runs(status="queued")
    job = prepare_delegation(
        DelegateRequest(
            project_path=str(hub.repo),
            provider="agy",
            isolation="readonly",
            task_title="New",
            prompt="New",
        ),
        db=hub.db,
    )
    try:
        assert hub.db.try_acquire_run_slot(
            job.run_id, max_global=3, max_per_provider=2, owner_pid=1, owner_starttime=None
        )[0]
    finally:
        api.abandon_prepared_run(job, reason="test cleanup", db=hub.db)


async def test_providers_must_be_available_and_capable(hub):
    with patch.object(api, "run_prepared_delegation") as run:
        missing = make_team(hub, 1, provider="missing", model="incompatible")
        assert (await launch(hub, missing)).status_code == 400
        assert not hub.db.list_runs()
        run.assert_not_called()
        api_provider = SimpleNamespace(id="cloud", available=True, kind="api")
        with patch.object(api, "detect_providers", return_value=[api_provider]):
            write = make_team(hub, 1, provider="cloud", isolation="worktree")
            denied = await launch(hub, write)
            assert denied.status_code == 400
            assert "readonly" in denied.json()["detail"]
        run.return_value = {"status": "done"}
        ok = await launch(hub, missing, provider_override="agy")
        assert ok.status_code == 200
        assert run.await_args.args[0].provider_id == "agy"
        assert run.await_args.args[0].request.model is None


@pytest.mark.parametrize("outcome", ["failed", "killed", "exception", "done"])
async def test_qa_requires_a_successful_implementation(hub, outcome):
    calls = []

    async def simulate(prep, db):
        calls.append(prep)
        if outcome == "exception":
            raise ValueError("execution failed")
        result = {
            "status": outcome,
            "branch_name": "agents/sample",
            "worktree_path": "/tmp/sample",
            "git_diff_stat": "sample.py | 1 +",
            "id": prep.run_id,
        }
        return db.update_run(prep.run_id, result)

    with patch.object(api, "run_prepared_delegation", simulate):
        res = await launch(hub, "tpl_bugfix_regression")
    assert res.status_code == 200
    if outcome == "done":
        assert len(calls) == 2
        assert calls[1].request.role_name == "qa"
        assert "/tmp/sample" in calls[1].request.prompt
        assert calls[0].run_id in calls[1].request.prompt
    else:
        assert len(calls) == 1
        assert any(
            m["kind"] == "blocker"
            for m in hub.db.list_messages(root_run_id=res.json()["root_run_id"])
        )


async def test_dashboard_keeps_actionable_work_and_scopes_history(hub):
    db = hub.db
    other = db.upsert_project(hub.repo.parent / "other")

    def add(project, title, status="done", **fields):
        return db.create_run(
            dict(
                project_id=project["id"],
                provider="agy",
                task_title=title,
                prompt="demo",
                status=status,
                billing_type="api",
                cost_usd=1,
                **fields,
            )
        )

    active = add(hub.project, "active", "running")
    queued = add(hub.project, "queued", "queued")
    failed = add(hub.project, "failed", "failed")
    pending = add(
        hub.project,
        "pending",
        worktree_path="wt",
        branch_name="agents/branch",
        git_diff_stat="change",
    )
    old = add(hub.project, "Old", worktree_path="merged", branch_name="old", git_diff_stat="old")
    add(
        hub.project, "Merged tip", worktree_path="merged", branch_name="old", merged_at="2026-01-01"
    )
    for i in range(101):
        add(other, f"New {i}")
    required = {r["id"] for r in (active, queued, failed, pending)}
    snapshot = db.get_sse_snapshot()[2]
    assert required <= {r["id"] for r in snapshot["runs"]}
    assert old["id"] not in {r["id"] for r in snapshot["runs"]}
    page = {"dashboard": True, "history_project": other["id"], "offset": 100}
    results = (await hub.client.get("/api/runs", params=page)).json()
    assert [r["task_title"] for r in results if r["project_id"] == other["id"]] == ["New 0"]
    assert required <= {r["id"] for r in results}
    assert len({r["id"] for r in results}) == len(results)
    assert len((await hub.client.get("/api/runs")).json()) == 100
    last, rev, _ = db.get_sse_snapshot()
    db.update_run(failed["id"], {"resolution_status": "dismissed"})
    delta = db.poll_sse_delta(last, rev, history_project=other["id"], offset=100)[2]
    assert failed["id"] not in {r["id"] for r in delta["runs"]}
    assert "New 0" in {r["task_title"] for r in delta["runs"]}
    snapshot = db.get_sse_snapshot()[2]
    refreshed = (await hub.client.get("/api/runs?light=true&dashboard=true")).json()
    assert {r["id"] for r in refreshed} == {r["id"] for r in snapshot["runs"]}


async def test_usage_search_applies_before_pagination(hub):
    for i in range(103):
        hub.db.create_run(
            dict(
                project_id=hub.project["id"],
                provider="agy",
                task_title=f"Task {i}",
                prompt="demo",
                status="done",
                billing_type="api",
                cost_usd=1,
            )
        )
    first = (await hub.client.get("/api/usage")).json()
    last = (await hub.client.get("/api/usage?offset=100")).json()
    assert first["totals"]["api_spend_usd"] == 103
    assert len(first["per_prompt"]) == 100
    assert len(last["per_prompt"]) == 3
    assert len({r["id"] for r in first["per_prompt"] + last["per_prompt"]}) == 103
    match = (
        await hub.client.get("/api/usage", params={"search": "task 0", "provider": "agy"})
    ).json()
    assert match["history_count"] == 1
    assert match["per_prompt"][0]["task_title"] == "Task 0"
    assert match["totals"] == first["totals"]


async def test_failure_writing_agreements_releases_first_group(hub, monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("Board unavailable")

    monkeypatch.setattr(hub.db, "set_board_entry", fail)
    response = await launch(hub, "tpl_fullstack_feature")
    assert response.status_code == 400
    assert response.json()["detail"] == "Board unavailable"
    assert not runner._RESERVED_LOCAL_RUNS
    assert not hub.db.list_runs(status="queued")


async def test_partial_later_wave_does_not_run_or_block(hub, monkeypatch):
    roles = []

    def prepare(req, **kwargs):
        if req.role_name == "frontend":
            raise ValueError("Second wave stopped")
        return prepare_delegation(req, **kwargs)

    async def succeed(prep, db):
        roles.append(prep.request.role_name)
        runner._RESERVED_LOCAL_RUNS.discard(prep.run_id)
        return db.update_run(prep.run_id, {"status": "done"})

    monkeypatch.setattr(api, "prepare_delegation", prepare)
    monkeypatch.setattr(api, "run_prepared_delegation", succeed)
    response = await launch(hub, "tpl_fullstack_feature")
    assert response.status_code == 200
    assert roles == ["architect"]
    assert not runner._RESERVED_LOCAL_RUNS
    assert not hub.db.list_runs(status="queued")
    messages = hub.db.list_messages(root_run_id=response.json()["root_run_id"])
    assert any("Second wave stopped" in m["body"] for m in messages if m["kind"] == "blocker")


async def test_team_budget_inherits_or_accepts_explicit_amount(hub):
    async def simulate(prep, db):
        return db.update_run(prep.run_id, {"status": "done"})

    with patch.object(api, "run_prepared_delegation", simulate):
        for amount, expected in [(None, 1), (3, 3), (0.001, 0.001)]:
            response = await launch(hub, "tpl_bugfix_regression", max_budget_usd=amount)
            assert response.status_code == 200
            runs = hub.db.list_runs(root_run_id=response.json()["root_run_id"])
            assert len(runs) == 2
            assert all(r["max_budget_usd"] == expected for r in runs)
        for invalid in [0, -1, 10001]:
            assert (
                await launch(hub, "tpl_bugfix_regression", max_budget_usd=invalid)
            ).status_code == 422
