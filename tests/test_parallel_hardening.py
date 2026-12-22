"""Regression tests for Block A parallel runtime hardening (P0-P3)."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import stat
from pathlib import Path

import httpx
import pytest

from kadvora_pm import mcp_server
from kadvora_pm.config import DEFAULT_ROSTER
from kadvora_pm.db import HubDB
from kadvora_pm.drivers import (
    HEADLESS_WORKER_GUARDRAIL_MARKER,
    READONLY_HEADLESS_GUARDRAIL_MARKER,
    RunSpec,
    get_driver,
)
from kadvora_pm.runner import (
    DelegateRequest,
    dispatch_async_via_daemon,
    execute_delegation,
    prepare_delegation,
    resume_async_via_daemon,
)
from kadvora_pm.security import build_isolated_child_env


def _make_fake_cli(bin_dir: Path, name: str, script_body: str) -> Path:
    exe = bin_dir / name
    exe.write_text("#!/usr/bin/env python3\n" + script_body, encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def test_p0_agy_settings_deny_rules_and_headless_worker_guardrail(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    agy = get_driver("agy")

    # 1. readonly passes --settings denying both command(*) and mcp(*) with NO allow rules
    ro_cmd = agy.build_command(
        RunSpec(
            provider="agy",
            model="claude-opus-5-5-medium",
            effort="medium",
            mode="plan",
            isolation="readonly",
            prompt="Audit code",
            cwd=str(tmp_path),
            autonomy_profile="project_autonomous",
        )
    )
    assert "--settings" in ro_cmd
    ro_settings = json.loads(ro_cmd[ro_cmd.index("--settings") + 1])
    assert "allow" not in ro_settings["permissions"]
    assert set(ro_settings["permissions"]["deny"]) == {"command(*)", "mcp(*)"}
    assert READONLY_HEADLESS_GUARDRAIL_MARKER in ro_cmd[-1]
    assert "call_mcp_tool" in ro_cmd[-1]

    # 2. project_autonomous worktree allows command(*) and denies mcp(*) + irreversible commands
    wt_cmd = agy.build_command(
        RunSpec(
            provider="agy",
            model="claude-sonnet-5-5-high",
            effort="high",
            mode="auto",
            isolation="worktree",
            prompt="Implement UI",
            cwd=str(tmp_path),
            autonomy_profile="project_autonomous",
        )
    )
    wt_settings = json.loads(wt_cmd[wt_cmd.index("--settings") + 1])
    assert "command(*)" in wt_settings["permissions"]["allow"]
    assert "mcp(*)" in wt_settings["permissions"]["deny"]
    assert any("git push --force" in r for r in wt_settings["permissions"]["deny"])

    # 3. supervised worktree denies mcp(*) cleanly without allow rules
    sup_cmd = agy.build_command(
        RunSpec(
            provider="agy",
            model="claude-sonnet-5-5-high",
            effort="high",
            mode="accept-edits",
            isolation="worktree",
            prompt="Implement UI",
            cwd=str(tmp_path),
            autonomy_profile="supervised",
        )
    )
    sup_settings = json.loads(sup_cmd[sup_cmd.index("--settings") + 1])
    assert "allow" not in sup_settings["permissions"]
    assert "mcp(*)" in sup_settings["permissions"]["deny"]

    # 4. prepare_delegation injects the headless worker guardrail for non-readonly CLI workers (idempotently)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _make_fake_cli(fake_bin, "agy", "import sys; sys.exit(0)\n")
    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")

    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    db = HubDB(tmp_path / "data" / "hub.db")

    prep = prepare_delegation(
        DelegateRequest(
            provider="agy",
            model="claude-sonnet-5-5-high",
            isolation="inplace",
            role_name="frontend",
            task_title="Update dropdown styles",
            prompt="Replace native select",
            project_path=str(proj_dir),
        ),
        db=db,
    )
    assert HEADLESS_WORKER_GUARDRAIL_MARKER in prep.spec.prompt
    assert prep.spec.prompt.count(HEADLESS_WORKER_GUARDRAIL_MARKER) == 1
    assert READONLY_HEADLESS_GUARDRAIL_MARKER not in prep.spec.prompt


def test_p0_agy_silent_unanswered_tool_abort_and_mcp_permission_triage(
    tmp_path: Path, monkeypatch
) -> None:
    """Reproduce live T3 (readonly silent abort), T5/T1 (worktree MCP abort with diff), and normal done run."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _make_fake_cli(
        fake_bin,
        "agy",
        """
import json, sys
from pathlib import Path

prompt = sys.argv[-1]
if "CASE_T3_SILENT_ABORT" in prompt:
    # Mimic T3: 130 chars intro text, then run_command tool_call, then silent exit 0 with empty response!
    print(json.dumps({"event": "step_update", "step_update": {
        "conversation_id": "conv-t3", "step_type": "agent_response",
        "text_delta": "Voy a explorar la estructura de proyectos y configuración del dashboard para proponer la mejora.\\n"
    }}), flush=True)
    print(json.dumps({"event": "tool_call", "name": "run_command", "args": {"CommandLine": "ls"}}), flush=True)
    print(json.dumps({"event": "result", "result": {"conversation_id": "conv-t3", "status": "SUCCESS", "response": ""}}), flush=True)
    sys.exit(0)

if "CASE_T5_MCP_WITH_DIFF" in prompt:
    # Mimic T5: edit file in worktree, then invoke Playwright MCP -> jetski prints required "mcp" permission
    Path("edited.txt").write_text("styled select ready\\n", encoding="utf-8")
    print(json.dumps({"event": "tool_call", "name": "call_mcp_tool", "args": {"ToolName": "browser_navigate"}}), flush=True)
    print('jetski: no output produced — a tool required the "mcp" permission', file=sys.stderr, flush=True)
    sys.exit(0)

if "CASE_NORMAL_SHORT_OK" in prompt:
    # Normal run: tool_call -> tool_result -> short text answer (MUST stay done, no false positive!)
    print(json.dumps({"event": "tool_call", "name": "read_file", "args": {"Path": "README.md"}}), flush=True)
    print(json.dumps({"event": "tool_result", "name": "read_file"}), flush=True)
    print(json.dumps({"event": "step_update", "step_update": {
        "conversation_id": "conv-ok", "step_type": "agent_response", "text_delta": "Todo correcto."
    }}), flush=True)
    print(json.dumps({"event": "result", "result": {"conversation_id": "conv-ok", "status": "SUCCESS", "response": "Todo correcto."}}), flush=True)
    sys.exit(0)
""",
    )

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    # Init minimal git repo for worktree case
    import subprocess

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=repo_dir, check=True, capture_output=True)
    (repo_dir / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)

    db = HubDB(tmp_path / "data" / "hub.db")

    # 1. T3: silent abort after unanswered run_command in readonly MUST fail with clear auto-triage
    t3 = asyncio.run(
        execute_delegation(
            DelegateRequest(
                provider="agy",
                model="claude-opus-5-5-medium",
                isolation="readonly",
                role_name="architect",
                task_title="T3 silent abort check",
                prompt="CASE_T3_SILENT_ABORT",
                project_path=str(repo_dir),
            ),
            db=db,
        )
    )
    assert t3["status"] == "failed"
    assert "silently aborted after invoking 'run_command'" in t3["error_message"]
    assert t3["auto_triage"] is not None
    assert t3["auto_triage"]["failure_category"] == "headless_permission_denied"
    assert t3["auto_triage"]["recoverable"] is True

    # 2. T5: worktree with diff that aborts on MCP permission -> failed with headless_mcp_permission_denied
    #    and MUST NOT tell the user to switch to `project_autonomous` (it is already project_autonomous!)
    t5 = asyncio.run(
        execute_delegation(
            DelegateRequest(
                provider="agy",
                model="claude-sonnet-5-5-high",
                isolation="worktree",
                role_name="frontend",
                task_title="T5 MCP abort with diff",
                prompt="CASE_T5_MCP_WITH_DIFF",
                project_path=str(repo_dir),
                autonomy_profile="project_autonomous",
            ),
            db=db,
        )
    )
    assert t5["status"] == "failed"
    assert t5["git_diff_stat"]
    assert "interactive MCP permission" in t5["error_message"]
    assert "project_autonomous" not in t5["error_message"]
    assert t5["auto_triage"] is not None
    assert t5["auto_triage"]["failure_category"] == "headless_mcp_permission_denied"
    assert t5["auto_triage"]["recoverable"] is False  # preserves worktree diff instead of blindly redoing
    assert "project_autonomous" not in t5["auto_triage"]["recommendation"]
    assert "worktree" in t5["auto_triage"]["recommendation"].lower()

    # 3. Normal short response after answered tool_call MUST stay `done`
    ok_run = asyncio.run(
        execute_delegation(
            DelegateRequest(
                provider="agy",
                model="claude-sonnet-5-5-high",
                isolation="readonly",
                role_name="qa",
                task_title="Normal short answer",
                prompt="CASE_NORMAL_SHORT_OK",
                project_path=str(repo_dir),
            ),
            db=db,
        )
    )
    assert ok_run["status"] == "done"
    assert ok_run["summary"] == "Todo correcto."


def test_p1_mcp_lightweight_polling_and_verbose_escape_hatch(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    proj_dir = tmp_path / "mcp_light_proj"
    proj_dir.mkdir()
    db = HubDB()
    proj = db.upsert_project(proj_dir)

    big_prompt = "P" * 2000
    big_summary = "S" * 3000
    big_diff = "+" + ("D" * 15000)
    run = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "gemini-4-carbon-high",
            "role_name": "architect",
            "task_title": "Heavy payload run",
            "prompt": big_prompt,
            "summary": big_summary,
            "git_diff_stat": " 1 file changed, 10 insertions(+)",
            "git_diff": big_diff,
            "status": "done",
        }
    )
    db.append_event(
        run["id"],
        "status",
        "Sesión iniciada",
        {"model": "gemini-4-carbon-high", "tools": [{"name": f"tool_{i}"} for i in range(60)]},
    )

    # 1. Default get_run_status(verbose=False) strips git_diff, trims long prompt, replaces tools array with tools_count
    compact_status = mcp_server.get_run_status(run["id"])
    assert "git_diff" not in compact_status["run"]
    assert compact_status["run"]["has_git_diff"] is True
    assert compact_status["run"]["prompt_truncated"] is True
    assert len(compact_status["run"]["prompt"]) < 400
    assert compact_status["run"]["summary"] == big_summary  # Director still gets full summary on get_run_status
    init_payload = compact_status["recent_events"][0]["payload"]
    assert "tools" not in init_payload
    assert init_payload["tools_count"] == 60

    # 2. verbose=True returns raw payloads untouched
    verbose_status = mcp_server.get_run_status(run["id"], verbose=True)
    assert verbose_status["run"]["git_diff"] == big_diff
    assert verbose_status["run"]["prompt"] == big_prompt
    assert len(verbose_status["recent_events"][0]["payload"]["tools"]) == 60

    # 3. Default list_project_runs(light=True) omits git_diff & trims prompt/summary previews
    light_list = mcp_server.list_project_runs(project_path=str(proj_dir), limit=10)
    assert len(light_list) == 1
    item = light_list[0]
    assert "git_diff" not in item
    assert "prompt" not in item
    assert len(item["prompt_preview"]) <= 201
    assert len(item["summary_preview"]) <= 401
    assert item["git_diff_stat"] == " 1 file changed, 10 insertions(+)"

    # 4. light=False preserves full DB records
    full_list = mcp_server.list_project_runs(project_path=str(proj_dir), limit=10, light=False)
    assert full_list[0]["git_diff"] == big_diff
    assert full_list[0]["prompt"] == big_prompt


def test_p1_async_dispatch_auto_starts_local_daemon_when_down(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    proj_dir = tmp_path / "autostart_proj"
    proj_dir.mkdir()
    db = HubDB()  # uses KADVORA_PM_DATA_DIR -> matches get_db_path()

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict) -> None:
            self.status_code = status_code
            self._payload = payload
            self.headers = {"content-type": "application/json"}
            self.text = json.dumps(payload)

        @property
        def is_success(self) -> bool:
            return 200 <= self.status_code < 300

        def raise_for_status(self) -> None:
            if not self.is_success:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self) -> dict:
            return self._payload

    health_calls = {"n": 0}
    boot_calls: list[tuple[str, int]] = []

    def _fake_get(url: str, timeout: float = 2.0):
        health_calls["n"] += 1
        if health_calls["n"] == 1:
            raise httpx.ConnectError("connection refused")
        return _FakeResp(200, {"status": "ok", "db_id": db.get_db_id()})

    def _fake_ensure(*, host: str = "127.0.0.1", port: int = 4310):
        boot_calls.append((host, port))
        return {"running": True, "healthy": True, "started_now": True, "url": f"http://{host}:{port}"}

    def _fake_post(url: str, *, json: dict, headers: dict, timeout: float):
        return _FakeResp(200, {"status": "started", "run_id": "run_booted_1", "root_run_id": "run_booted_1"})

    monkeypatch.setattr("kadvora_pm.runner.httpx.get", _fake_get)
    monkeypatch.setattr("kadvora_pm.runner.httpx.post", _fake_post)
    monkeypatch.setattr("kadvora_pm.runner.ensure_server_running", _fake_ensure)

    req = DelegateRequest(
        provider="agy",
        task_title="Boot daemon test",
        prompt="work",
        project_path=str(proj_dir),
        isolation="readonly",
        role_name="qa",
    )
    res = dispatch_async_via_daemon(req, db=db, hub_url="http://127.0.0.1:4310")
    assert res["async"] is True
    assert res["run_id"] == "run_booted_1"
    assert boot_calls == [("127.0.0.1", 4310)]
    assert health_calls["n"] == 2

    # Also verify resume_async_via_daemon triggers auto-start on ConnectError
    health_calls["n"] = 0
    boot_calls.clear()
    res_resume = resume_async_via_daemon("run_booted_1", "next step", db=db, hub_url="http://127.0.0.1:4310")
    assert res_resume["async"] is True
    assert boot_calls == [("127.0.0.1", 4310)]

    # If DB path does NOT match default get_db_path(), never auto-start the global daemon!
    other_db = HubDB(tmp_path / "isolated" / "other.db")
    boot_calls.clear()
    monkeypatch.setattr(
        "kadvora_pm.runner.httpx.get",
        lambda url, timeout=2.0: (_ for _ in ()).throw(httpx.ConnectError("down")),
    )
    with pytest.raises(RuntimeError, match="No active Hub daemon"):
        dispatch_async_via_daemon(req, db=other_db, hub_url="http://127.0.0.1:4310")
    assert boot_calls == []


def test_p2_opencode_summary_strips_pre_tool_narration_and_separates_turns(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _make_fake_cli(
        fake_bin,
        "opencode",
        """
import json, sys

prompt = sys.argv[-1]
if "NARRATION_AND_REPORT" in prompt:
    print(json.dumps({"type": "step_start", "sessionID": "oc-1"}), flush=True)
    print(json.dumps({"type": "text", "sessionID": "oc-1", "part": {"text": "Una última comprobación:"}}), flush=True)
    print(json.dumps({"type": "tool_use", "sessionID": "oc-1", "part": {"tool": "read"}}), flush=True)
    print(json.dumps({"type": "step_finish", "sessionID": "oc-1", "part": {"tokens": {"input": 100, "output": 20}}}), flush=True)
    print(json.dumps({"type": "step_start", "sessionID": "oc-1"}), flush=True)
    report = "# Auditoría Final\\n\\n" + ("Conclusión verificada con detalles técnicos concretos. " * 6)
    print(json.dumps({"type": "text", "sessionID": "oc-1", "part": {"text": report}}), flush=True)
    print(json.dumps({"type": "step_finish", "sessionID": "oc-1", "part": {"tokens": {"input": 200, "output": 80}}}), flush=True)
    sys.exit(0)

if "TWO_SHORT_BLOCKS" in prompt:
    print(json.dumps({"type": "text", "sessionID": "oc-2", "part": {"text": "Hallazgo 1."}}), flush=True)
    print(json.dumps({"type": "tool_use", "sessionID": "oc-2", "part": {"tool": "read"}}), flush=True)
    print(json.dumps({"type": "text", "sessionID": "oc-2", "part": {"text": "Hallazgo 2."}}), flush=True)
    sys.exit(0)
""",
    )

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    proj_dir = tmp_path / "oc_proj"
    proj_dir.mkdir()
    db = HubDB(tmp_path / "data" / "hub.db")

    r1 = asyncio.run(
        execute_delegation(
            DelegateRequest(
                provider="opencode",
                model="lutheos/glm-5.3-flash",
                isolation="readonly",
                role_name="qa",
                task_title="OpenCode narration cleanup",
                prompt="NARRATION_AND_REPORT",
                project_path=str(proj_dir),
                allow_paid_api=True,
            ),
            db=db,
        )
    )
    assert r1["status"] == "done"
    assert r1["summary"].startswith("# Auditoría Final")
    assert "Una última comprobación:" not in r1["summary"]

    r2 = asyncio.run(
        execute_delegation(
            DelegateRequest(
                provider="opencode",
                model="lutheos/glm-5.3-flash",
                isolation="readonly",
                role_name="qa",
                task_title="OpenCode short multi-turn separation",
                prompt="TWO_SHORT_BLOCKS",
                project_path=str(proj_dir),
                allow_paid_api=True,
            ),
            db=db,
        )
    )
    assert r2["status"] == "done"
    assert r2["summary"] == "Hallazgo 1.\n\nHallazgo 2."


def test_p2_execution_started_at_migration_and_queued_duration_ms(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    # Create a pre-migration database without `execution_started_at`
    db_init = HubDB(db_path)
    proj = db_init.upsert_project(tmp_path)
    with sqlite3.connect(db_path) as conn:
        # Simulate an older row with explicit timestamps after migration
        cols = {r[1] for r in conn.execute("PRAGMA table_info(runs)").fetchall()}
        assert "execution_started_at" in cols

    queued = db_init.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "claude-sonnet-5-5-high",
            "task_title": "Queued timing test",
            "prompt": "work",
            "status": "queued",
            "started_at": "2026-12-18T10:00:00+00:00",
        }
    )
    assert queued["execution_started_at"] is None
    assert queued["queued_duration_ms"] == 0

    acquired, reason = db_init.try_acquire_run_slot(
        queued["id"],
        max_global=3,
        max_per_provider=2,
        owner_pid=os.getpid(),
        owner_starttime=None,
    )
    assert acquired is True and reason == "acquired"
    running = db_init.transition_starting_to_running(queued["id"])
    assert running is not None
    assert running["execution_started_at"] is not None

    # Set deterministic execution_started_at 162s after started_at and verify hydration in full + light queries
    db_init.update_run(queued["id"], {"execution_started_at": "2026-12-18T10:02:42+00:00"})
    hydrated = db_init.get_run(queued["id"])
    assert hydrated is not None
    assert hydrated["queued_duration_ms"] == 162_000

    light_rows = db_init.list_runs_light(project_id=proj["id"])
    assert light_rows[0]["execution_started_at"] == "2026-12-18T10:02:42+00:00"
    assert light_rows[0]["queued_duration_ms"] == 162_000


def test_p3_child_env_appends_fnm_and_local_bin_without_shadowing_caller_path(
    tmp_path: Path, monkeypatch
) -> None:
    fake_home = tmp_path / "home"
    fnm_bin = fake_home / ".local" / "share" / "fnm" / "aliases" / "default" / "bin"
    local_bin = fake_home / ".local" / "bin"
    fnm_bin.mkdir(parents=True)
    local_bin.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    caller_bin = tmp_path / "caller_bin"
    caller_bin.mkdir()

    env = build_isolated_child_env(
        provider_id="agy",
        model="claude-sonnet-5-5-high",
        roster=DEFAULT_ROSTER,
        base_env={"PATH": f"{caller_bin}:/usr/bin:/bin"},
        pm_vars={"PM_ROLE_NAME": "frontend"},
    )
    parts = env["PATH"].split(os.pathsep)
    assert parts[0] == str(caller_bin)  # caller PATH priority preserved!
    assert str(fnm_bin) in parts
    assert str(local_bin) in parts
    assert parts.index(str(caller_bin)) < parts.index(str(fnm_bin))
    assert parts.index(str(caller_bin)) < parts.index(str(local_bin))
