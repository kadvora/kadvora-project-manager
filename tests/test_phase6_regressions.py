"""Release regressions with a real subprocess, a disposable Git repo and no remote calls."""

import asyncio

import httpx
import pytest
from test_phase3_product import _init_git_repo

from kadvora_pm import api, runner
from kadvora_pm.db import HubDB
from kadvora_pm.runner import DelegateRequest, prepare_delegation, run_prepared_delegation


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(runner, "_RESERVED_LOCAL_RUNS", set())
    repo = tmp_path / "project"
    _init_git_repo(repo)
    fake = tmp_path / "agy"
    fake.write_text(
        """#!/usr/bin/env python3
import time,os,json,sys
from pathlib import Path
d = Path(__file__).parent
txt = sys.argv[-1]
with (d / 'calls').open("a") as out:
    print(txt.split()[-1], os.getcwd(), 'resume' if '--conversation' in sys.argv else 'start', file=out)
if txt.endswith("LATE"):
    (d / "launched").touch()
    for _ in range(500):
        if (d / "continue").exists():
            break
        time.sleep(.01)
    (d / "after").touch()
if txt.endswith(("429", "503")) and "--conversation" in sys.argv:
    print("HTTP " + txt[-3:], file=sys.stderr, flush=True)
    sys.exit(1)
if txt.endswith("EDIT"):
    Path("change.txt").write_text("fictitious")
usage = {"input_tokens": 20000, "output_tokens": 2000} if txt.endswith("COST") else {}
print(json.dumps({"event":"init", "conversation_id":"conv-1"}), flush=True)
print(json.dumps({"event":"result", "result":{"conversation_id":"conv-1",
    "status":"SUCCESS", "response":"Mock success", "usage":usage}}), flush=True)
"""
    )
    fake.chmod(0o700)
    db = HubDB()
    db.upsert_project(repo)

    def prepare(title, **kw):
        req = DelegateRequest(
            provider="agy",
            task_title=title,
            project_path=str(repo),
            prompt=title,
            model="carbon",
            **kw,
        )
        return prepare_delegation(req, db=db)

    return db, repo, prepare


@pytest.fixture
async def client(hub):
    app = api.create_app(db=hub[0])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://127.0.0.1",
        headers={"X-Kadvora-Token": app.state.auth_token},
    ) as session:
        yield session


async def test_external_replacement_cannot_leave_live_process_marked_killed(hub, tmp_path, client):
    db, repo, prepare = hub
    original = prepare("LATE")
    task = asyncio.create_task(run_prepared_delegation(original, db=db))
    try:
        async with asyncio.timeout(5):
            while not (tmp_path / "launched").exists():
                await asyncio.sleep(0.01)
        response = await client.post(
            "/api/runs/external",
            json=dict(
                project_path=str(repo),
                task_title="external",
                role_name="qa",
                supersedes_run_id=original.run_id,
            ),
        )
        status = db.get_run(original.run_id)["status"]
    finally:
        (tmp_path / "continue").touch()
        result = await task
    assert (tmp_path / "after").exists()
    assert (response.status_code, status, result["status"]) == (400, "running", "done")
    assert "pm kill" in response.json()["detail"]
    assert len(db.list_runs()) == 1


@pytest.mark.parametrize("status", ["queued", "starting", "done"])
def test_external_replacement_refuses_ineligible_delegates(hub, status):
    db, repo, prepare = hub
    original = prepare("source")
    db.update_run(original.run_id, {"status": status})
    with pytest.raises(ValueError):
        db.register_external_run(
            project_path=repo,
            task_title="replacement",
            role_name="qa",
            supersedes_run_id=original.run_id,
        )
    assert db.get_run(original.run_id)["status"] == status
    assert len(db.list_runs()) == 1


def test_external_replacement_one_claim_only(hub):
    db, repo, prepare = hub
    original = prepare("source")
    db.update_run(original.run_id, {"status": "failed"})

    def replace(target):
        return db.register_external_run(
            project_path=repo, task_title="replacement", role_name="qa", supersedes_run_id=target
        )

    first = replace(original.run_id)
    with pytest.raises(ValueError):
        replace(original.run_id)
    assert len(db.list_runs()) == 2
    assert db.get_run(original.run_id)["superseded_by_run_id"] == first["id"]
    second = replace(first["id"])
    assert db.get_run(first["id"])["superseded_by_run_id"] == second["id"]
    db.complete_external_run(second["id"])
    assert db.get_run(original.run_id)["resolution_status"] == "superseded"


async def test_exhausted_queue_never_launches_or_provisions(hub, tmp_path):
    db, repo, prepare = hub
    first = prepare("first COST", max_budget_usd=0.05)
    second = prepare("second QUEUED", isolation="worktree", root_run_id=first.run_id)
    first.max_concurrent_runs = second.max_concurrent_runs = 1
    results = await asyncio.gather(*(run_prepared_delegation(p, db=db) for p in (first, second)))
    assert "QUEUED" not in (tmp_path / "calls").read_text()
    assert not results[1]["worktree_path"]
    assert [r["status"] for r in results] == ["killed", "killed"]
    assert "budget" in results[1]["error_message"].lower()


async def test_higher_child_budget_cannot_override_mission(hub):
    db, _, prepare = hub
    root = prepare("parent", max_budget_usd=0.05)
    await run_prepared_delegation(root, db=db)
    child = prepare("child COST", root_run_id=root.run_id, max_budget_usd=5)
    result = await run_prepared_delegation(child, db=db)
    assert (result["status"], result["max_budget_usd"]) == ("killed", 0.05)


@pytest.mark.parametrize("error", ["429", "503"])
async def test_resumed_failure_keeps_session_and_recoverable_worktree(hub, tmp_path, client, error):
    db, repo, prepare = hub
    first = await run_prepared_delegation(prepare("EDIT", isolation="worktree"), db=db)
    assert first["status"] == "done"
    db.update_project_autonomy(
        first["project_id"], "project_autonomous", auto_retry_on_recoverable_failure=True
    )
    response = await client.post(f"/api/runs/{first['id']}/resume", json={"prompt": error})
    response.raise_for_status()
    await asyncio.gather(*list(api._BACKGROUND_TASKS))
    assert len(db.list_runs()) == 2
    failed = next(r for r in db.list_runs() if r["status"] == "failed")
    assert not failed["resolution_status"]
    assert failed["provider_session_id"] == first["provider_session_id"]
    recovered = await run_prepared_delegation(prepare("recover", resume_run_id=failed["id"]), db=db)
    assert recovered["status"] == "done"
    assert recovered["worktree_path"] == first["worktree_path"]
    assert recovered["model"] == first["model"]
    assert (tmp_path / "calls").read_text().splitlines()[-1].endswith(" resume")
    assert "change.txt" in recovered["git_diff_stat"]
    assert db.get_run(failed["id"])["resolution_status"] == "superseded"
    report = runner.generate_postmortem(failed["id"], db=db)
    assert report["suggested_retry_command"].startswith(f"pm resume {failed['id']} ")
    db.validate_run_mergeable(recovered["id"])
    runner.merge_run_with_lock(recovered["id"], cleanup=False, db=db)
    assert (repo / "change.txt").read_text() == "fictitious"


async def test_lowering_budget_below_prior_spend_rejects_admission(hub):
    db, _, prepare = hub
    root = await run_prepared_delegation(prepare("COST"), db=db)
    with pytest.raises(runner.GuardrailError, match="budget"):
        prepare("too low", root_run_id=root["id"], max_budget_usd=0.01)
    assert len(db.list_runs()) == 1


async def test_budget_added_during_run_applies_to_uncapped_sibling(hub, tmp_path):
    db, _, prepare = hub
    first = prepare("LATE")
    task = asyncio.create_task(run_prepared_delegation(first, db=db))
    try:
        async with asyncio.timeout(5):
            while not (tmp_path / "launched").exists():
                await asyncio.sleep(0.01)
        other = prepare("sibling COST", root_run_id=first.run_id, max_budget_usd=0.05)
        assert (await run_prepared_delegation(other, db=db))["status"] == "killed"
        result = await asyncio.wait_for(task, timeout=5)
        assert result["status"] == "killed"
    finally:
        (tmp_path / "continue").touch()
        await task


async def test_api_already_queued_never_calls_provider_after_cutoff(hub, monkeypatch):
    db, repo, prepare = hub
    first = prepare("first COST", max_budget_usd=0.05)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture")
    queued = prepare_delegation(
        DelegateRequest(
            provider="openrouter",
            project_path=str(repo),
            task_title="api queued",
            root_run_id=first.run_id,
            prompt="queued",
            allow_paid_api=True,
        ),
        db=db,
    )
    called = False

    async def stream(*args):
        nonlocal called
        called = True
        pytest.fail("unwanted API launch")
        yield

    monkeypatch.setattr(type(queued.driver), "stream_api", stream)
    await run_prepared_delegation(first, db=db)
    assert (await run_prepared_delegation(queued, db=db))["status"] == "killed"
    assert not called
    assert any(e["payload"].get("budget_cutoff") for e in db.list_events(queued.run_id))


def test_usage_separates_reported_estimated_and_unknown_even_with_history_filter(hub):
    db, repo, _ = hub
    pid = db.upsert_project(repo)["id"]
    for billing, source, amount in [
        ("api", "reported", 0.021),
        ("api", "reported", 0),
        ("api", "estimated_api", 0.022),
        ("api", "unknown", 0),
        ("subscription", "estimated_subscription", 0.50),
    ]:
        db.create_run(
            dict(
                project_id=pid,
                provider="fixture",
                task_title=source,
                prompt="sample",
                billing_type=billing,
                cost_source=source,
                cost_usd=amount if billing == "api" else 0,
                estimated_equivalent_usd=amount,
                status="done",
            )
        )
    totals = db.get_usage_summary(project_id=pid, search="unknown", limit=1)["totals"]
    assert totals["api_spend_usd"] == pytest.approx(0.043)
    assert totals["api_reported_usd"] == pytest.approx(0.021)
    assert totals["api_estimated_usd"] == pytest.approx(0.022)
    assert totals["api_unknown_runs"] == 1
    assert totals["subscription_equiv_usd"] == 0.50


def test_direct_api_adds_only_applicable_mission_context(hub, monkeypatch):
    db, repo, _ = hub
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture")

    def request(title, **kw):
        return prepare_delegation(
            DelegateRequest(
                project_path=str(repo),
                provider="openrouter",
                role_name="qa",
                task_title=title,
                prompt="HELLO",
                allow_paid_api=True,
                **kw,
            ),
            db=db,
        )

    first = request("empty context")
    assert first.spec.prompt == "HELLO"
    db.set_board_entry(root_run_id=first.run_id, key="agreement", value="BLUE")
    for role, message in [("qa", "PURPLE"), ("docs", "OTHER")]:
        db.create_message(root_run_id=first.run_id, from_label="team", to_target=role, body=message)
    db.create_kanban_column(
        project_id=first.run_record["project_id"],
        title="ORANGE",
        subtitle="custom",
        created_by="qa",
    )
    text = request("with context", root_run_id=first.run_id).spec.prompt
    assert all(value in text for value in ("HELLO", "BLUE", "PURPLE", "ORANGE"))
    assert "OTHER" not in text


def test_external_replacement_rolls_back_on_insert_failure(hub):
    import sqlite3

    db, repo, _ = hub
    original = db.register_external_run(project_path=repo, task_title="existing", role_name="qa")
    with db.connect() as conn:
        conn.execute("""CREATE TRIGGER reject_insert BEFORE INSERT ON runs
                        BEGIN SELECT RAISE(ABORT, 'fixture failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="fixture failure"):
        db.register_external_run(
            project_path=repo,
            task_title="failure",
            role_name="qa",
            supersedes_run_id=original["id"],
        )
    row = db.get_run(original["id"])
    assert row["status"] == "running"
    assert row["superseded_by_run_id"] is None
    assert len(db.list_runs()) == 1


def test_concurrent_external_replacements_have_one_winner(hub):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    db, repo, prepare = hub
    original = prepare("stopped")
    db.claim_run_kill(original.run_id, "stopped before launch")
    barrier = Barrier(2, timeout=5)

    def compete(title):
        barrier.wait()
        try:
            return db.register_external_run(
                project_path=repo,
                task_title=title,
                role_name="qa",
                supersedes_run_id=original.run_id,
            )["id"]
        except ValueError as exc:
            assert "already exists" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = list(filter(None, pool.map(compete, ["first", "second"])))
    assert winners == [db.get_run(original.run_id)["superseded_by_run_id"]]
    assert len(db.list_runs()) == 2


async def test_warning_at_eighty_percent_does_not_stop_work(hub):
    db, _, prepare = hub
    run = await run_prepared_delegation(prepare("COST", max_budget_usd=0.1125), db=db)
    assert run["status"] == "done"
    assert db.get_tree_budget_status(run["id"])["status"] == "warning"
    alerts = [e for e in db.list_events(run["id"]) if "Budget alert" in e["title"]]
    assert len(alerts) == 1
    assert alerts[0]["payload"]["pct"] == 80
