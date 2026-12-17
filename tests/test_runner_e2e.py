"""End-to-end runner test with a fake streaming CLI binary verifying delegation, session capture, resume, and kill."""

from __future__ import annotations

import asyncio
import stat
from pathlib import Path

from kadvora_pm.db import HubDB
from kadvora_pm.runner import DelegateRequest, execute_delegation, kill_run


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
    "response": f"Echo({conv_id}): {prompt[:80]} | depth={os.environ.get('PM_DEPTH', '')}",
    "usage": {"input_tokens": 1500, "output_tokens": 400, "cached_tokens": 500},
}), flush=True)
""",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


async def test_execute_delegation_resume_and_kill_end_to_end(tmp_path: Path, monkeypatch) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_fake_agy(fake_bin)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj = tmp_path / "proj"
    proj.mkdir()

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
            project_path=str(proj),
        ),
        db=db,
    )
    assert run1["status"] == "done"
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
