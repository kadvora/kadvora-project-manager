"""Security & stability regression tests for Fase 1 hardening.

Covers:
- Local API token enforcement (X-Kadvora-Token), SSE ephemeral ticket auth, TrustedHostMiddleware (DNS rebinding)
- SSRF & env exfiltration blocking on PUT /api/roster and OpenAICompatDriver
- Project path allowlist blocking sensitive system/home directories
- Isolated child_env stripping unrelated provider API keys & OPENROUTER_MANAGEMENT_KEY
- Immediate visible HTTP 400/409 errors on POST /api/runs (non-Git worktree, guardrail violation)
- Unbypassable SQLite-derived guardrails (ignoring forged PM_DEPTH / PM_CALL_CHAIN / PM_MAX_DEPTH env)
- Streaming > 128 KiB single NDJSON line without LimitOverrunError
- Headless `agy --mode plan` silent empty exit detected as failed (not done)
- Atomic finalize_run preserving `killed` status + orphan run reconciliation on startup
"""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kadvora_pm.api import create_app
from kadvora_pm.db import HubDB
from kadvora_pm.runner import (
    DelegateRequest,
    GuardrailError,
    execute_delegation,
    kill_run,
    reconcile_orphan_runs,
)
from kadvora_pm.security import (
    build_isolated_child_env,
    validate_api_key_env,
    validate_provider_url,
)


def test_api_requires_token_blocks_untrusted_host_and_supports_sse_ticket(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("KADVORA_PM_TOKEN", raising=False)

    db = HubDB(tmp_path / "data" / "hub.db")
    app = create_app(db=db)
    token = app.state.auth_token
    assert len(token) >= 24

    # Token file created with 0600 permissions
    token_file = tmp_path / "data" / "hub.token"
    assert token_file.exists()
    assert (token_file.stat().st_mode & 0o777) == 0o600

    anon = TestClient(app)
    # Health stays public
    assert anon.get("/api/health").status_code == 200

    # All sensitive endpoints reject unauthenticated calls with 401
    assert anon.get("/api/roster").status_code == 401
    assert anon.post("/api/runs", json={"provider": "agy", "task_title": "x", "prompt": "y"}).status_code == 401
    assert anon.post("/api/runs/run_fake/discard").status_code == 401
    assert anon.post("/api/lessons/l_fake/apply").status_code == 401
    assert anon.get("/api/events/stream?once=true").status_code == 401

    # DNS Rebinding via untrusted Host header blocked with 400
    evil_host = TestClient(app, headers={"Host": "evil.attacker.example", "X-Kadvora-Token": token})
    assert evil_host.get("/api/roster").status_code == 400

    # Authenticated client succeeds and can mint an ephemeral SSE ticket
    authed = TestClient(app, headers={"X-Kadvora-Token": token})
    assert authed.get("/api/roster").status_code == 200

    ticket_res = authed.post("/api/auth/sse-ticket")
    assert ticket_res.status_code == 200
    ticket = ticket_res.json()["ticket"]

    # EventSource (without custom headers) connects cleanly using ?ticket=
    sse_ok = anon.get(f"/api/events/stream?once=true&ticket={ticket}")
    assert sse_ok.status_code == 200
    assert "event: snapshot" in sse_ok.text

    # Invalid SSE ticket rejected
    assert anon.get("/api/events/stream?once=true&ticket=forged-ticket").status_code == 401


def test_roster_ssrf_and_env_exfiltration_blocked(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    app = create_app(db=HubDB(tmp_path / "data" / "hub.db"))
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # 1. HTTP (non-HTTPS) blocked
    r1 = client.put(
        "/api/roster",
        json={"roster": {"providers": {"evil": {"base_url": "http://169.254.169.254/latest", "api_key_env": "EVIL_API_KEY"}}}},
    )
    assert r1.status_code == 400
    assert "HTTPS" in r1.json()["detail"]

    # 2. Private IP even over HTTPS blocked
    r2 = client.put(
        "/api/roster",
        json={"roster": {"providers": {"evil": {"base_url": "https://127.0.0.1:8443/v1", "api_key_env": "EVIL_API_KEY"}}}},
    )
    assert r2.status_code == 400

    # 3. Exfiltrating OPENROUTER_MANAGEMENT_KEY or GITHUB_TOKEN via api_key_env blocked
    for forbidden_var in ("OPENROUTER_MANAGEMENT_KEY", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "PATH"):
        res = client.put(
            "/api/roster",
            json={
                "roster": {
                    "providers": {
                        "custom": {
                            "base_url": "https://api.example.com/v1",
                            "api_key_env": forbidden_var,
                        }
                    }
                }
            },
        )
        assert res.status_code == 400, f"Expected 400 for forbidden api_key_env={forbidden_var}"

    # 4. Direct helper checks
    with pytest.raises(ValueError):
        validate_provider_url("https://localhost/v1")
    with pytest.raises(ValueError):
        validate_api_key_env("OPENROUTER_MANAGEMENT_KEY")
    assert validate_provider_url("https://lutheos.com/v1") == "https://lutheos.com/v1"
    assert validate_api_key_env("LUTHEOS_API_KEY") == "LUTHEOS_API_KEY"


def test_project_path_validation_and_visible_worktree_errors(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    # Fake agy binary so provider is available
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    agy = fake_bin / "agy"
    agy.write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
    agy.chmod(agy.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")

    db = HubDB(tmp_path / "data" / "hub.db")
    non_git_proj = tmp_path / "plain-folder"
    non_git_proj.mkdir()
    db.upsert_project(non_git_proj, name="plain-folder")

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # 1. Sensitive system directory rejected with 403
    r_etc = client.post(
        "/api/runs",
        json={
            "provider": "agy",
            "task_title": "Escape attempt",
            "prompt": "Read etc",
            "project_path": "/etc",
            "isolation": "readonly",
        },
    )
    assert r_etc.status_code == 403

    # 2. Unregistered arbitrary directory outside ~/projects rejected with 403
    unregistered = tmp_path / "unregistered-dir"
    unregistered.mkdir()
    r_unreg = client.post(
        "/api/runs",
        json={
            "provider": "agy",
            "task_title": "Outside root",
            "prompt": "Test",
            "project_path": str(unregistered),
            "isolation": "readonly",
        },
    )
    assert r_unreg.status_code == 403

    # 3. Non-Git registered folder with isolation=worktree fails IMMEDIATELY with HTTP 400 (never silent 200!)
    r_nogit = client.post(
        "/api/runs",
        json={
            "provider": "agy",
            "task_title": "Need worktree",
            "prompt": "Edit code",
            "project_path": str(non_git_proj),
            "isolation": "worktree",
        },
    )
    assert r_nogit.status_code == 400
    assert "Git" in r_nogit.json()["detail"] or "git" in r_nogit.json()["detail"].lower()


def test_isolated_child_env_strips_unrelated_provider_secrets(tmp_path: Path, monkeypatch) -> None:
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    (cfg_dir / ".env").write_text(
        "OPENROUTER_API_KEY=sk-or-secret\n"
        "OPENROUTER_MANAGEMENT_KEY=sk-mgmt-secret\n"
        "LUTHEOS_API_KEY=lrsk-secret\n"
        "OPENUNCENSORED_API_KEY=ou-secret\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(cfg_dir))

    base_env = {
        "PATH": "/usr/bin:/bin",
        "OPENROUTER_API_KEY": "sk-or-secret",
        "OPENROUTER_MANAGEMENT_KEY": "sk-mgmt-secret",
        "LUTHEOS_API_KEY": "lrsk-secret",
        "OPENUNCENSORED_API_KEY": "ou-secret",
        "KADVORA_PM_TOKEN": "hub-secret-token",
        "PM_MAX_DEPTH": "99",
    }
    roster = {
        "providers": {
            "agy": {"enabled": "auto"},
            "openrouter": {"api_key_env": "OPENROUTER_API_KEY"},
            "lutheos": {"api_key_env": "LUTHEOS_API_KEY"},
            "openuncensored": {"api_key_env": "OPENUNCENSORED_API_KEY"},
            "opencode": {"enabled": "auto"},
        }
    }

    # An `agy` CLI child must receive ZERO external API keys or management secrets
    agy_env = build_isolated_child_env(
        provider_id="agy",
        model="gemini-4-carbon-high",
        roster=roster,
        base_env=base_env,
        pm_vars={"PM_DEPTH": "0"},
    )
    assert "OPENROUTER_API_KEY" not in agy_env
    assert "OPENROUTER_MANAGEMENT_KEY" not in agy_env
    assert "LUTHEOS_API_KEY" not in agy_env
    assert "OPENUNCENSORED_API_KEY" not in agy_env
    assert "KADVORA_PM_TOKEN" not in agy_env
    assert "PM_MAX_DEPTH" not in agy_env

    # An `opencode` run targeting `lutheos/...` receives ONLY LUTHEOS_API_KEY
    oc_env = build_isolated_child_env(
        provider_id="opencode",
        model="lutheos/deepseek-v4.1-flash-abliterated",
        roster=roster,
        base_env=base_env,
        pm_vars={"PM_DEPTH": "0"},
    )
    assert oc_env.get("LUTHEOS_API_KEY") == "lrsk-secret"
    assert "OPENROUTER_API_KEY" not in oc_env
    assert "OPENROUTER_MANAGEMENT_KEY" not in oc_env
    assert "OPENUNCENSORED_API_KEY" not in oc_env


async def test_guardrails_derived_from_sqlite_cannot_be_bypassed_by_env(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for name in ("agy", "codex"):
        p = fake_bin / name
        p.write_text("#!/usr/bin/env python3\nimport json; print(json.dumps({'event':'result','response':'ok'}))\n", encoding="utf-8")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj = tmp_path / "proj"
    proj.mkdir()
    proj_rec = db.upsert_project(proj)

    # Parent already at depth=2 with call_chain containing agy
    parent = db.create_run(
        {
            "project_id": proj_rec["id"],
            "provider": "codex",
            "model": "gpt-6.3-astra",
            "depth": 2,
            "call_chain": "agy:neon>codex:gpt-6.3-astra",
            "task_title": "Nested run",
            "prompt": "Work",
            "status": "running",
        }
    )

    # Attacker/child tries to forge PM_DEPTH=0, PM_CALL_CHAIN="", PM_MAX_DEPTH=99 in env
    forged_env = {
        "PATH": f"{fake_bin}:/usr/bin:/bin",
        "PM_PARENT_RUN_ID": parent["id"],
        "PM_DEPTH": "0",
        "PM_CALL_CHAIN": "",
        "PM_MAX_DEPTH": "99",
        "PM_MAX_RUNS_PER_TREE": "999",
    }
    with pytest.raises(GuardrailError, match="Maximum delegation depth"):
        await execute_delegation(
            DelegateRequest(
                provider="agy",
                task_title="Bypass attempt",
                prompt="Sneak past depth",
                project_path=str(proj),
                isolation="readonly",
                parent_run_id=parent["id"],
            ),
            db=db,
            env=forged_env,
        )


async def test_large_ndjson_line_over_64kb_and_agy_silent_empty_exit(
    tmp_path: Path, monkeypatch
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    agy = fake_bin / "agy"
    agy.write_text(
        """#!/usr/bin/env python3
import json, sys

prompt = sys.argv[-1]
if "BIG_LINE" in prompt:
    # Emit a single 200 KiB NDJSON line (well above Python's default 64 KiB StreamReader limit!)
    huge = "X" * 200_000
    print(json.dumps({"event": "tool_call", "name": "read_file", "args": {"blob": huge}}), flush=True)
    print(json.dumps({
        "event": "result",
        "result": {"conversation_id": "conv-big", "status": "SUCCESS", "response": "Procesado sin LimitOverrunError"},
    }), flush=True)
    sys.exit(0)

if "SILENT_DENY" in prompt:
    print('jetski: no output produced — a tool required the "command" permission', file=sys.stderr, flush=True)
    sys.exit(0)
""",
        encoding="utf-8",
    )
    agy.chmod(agy.stat().st_mode | stat.S_IEXEC)

    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj = tmp_path / "proj"
    proj.mkdir()

    # 1. 200 KiB NDJSON line completes cleanly instead of crashing with LimitOverrunError
    big_run = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="neon",
            isolation="readonly",
            task_title="Big stream test",
            prompt="BIG_LINE",
            project_path=str(proj),
        ),
        db=db,
    )
    assert big_run["status"] == "done"
    assert "Procesado sin LimitOverrunError" in big_run["summary"]

    # 2. Headless `agy --mode plan` silent exit 0 with permission denial in stderr is marked FAILED
    denied_run = await execute_delegation(
        DelegateRequest(
            provider="agy",
            model="neon",
            isolation="readonly",
            task_title="Silent deny test",
            prompt="SILENT_DENY",
            project_path=str(proj),
        ),
        db=db,
    )
    assert denied_run["status"] == "failed"
    assert "no output produced" in denied_run["error_message"].lower()


def test_atomic_finalize_preserves_killed_and_reconciles_orphans(tmp_path: Path) -> None:
    db = HubDB(tmp_path / "hub.db")
    proj = db.upsert_project(tmp_path)

    # 1. Concurrent finalize_run cannot overwrite status='killed'
    r1 = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "task_title": "Race kill test",
            "prompt": "Run",
            "status": "running",
        }
    )
    kill_run(r1["id"], reason="Detenido por usuario", db=db)
    after = db.finalize_run(
        r1["id"],
        {
            "status": "done",
            "input_tokens": 500,
            "error_message": "",
            "summary": "Finished late",
        },
    )
    assert after is not None
    assert after["status"] == "killed"
    assert after["error_message"] == "Detenido por usuario"
    assert after["input_tokens"] == 500

    # 2. Orphan running row with dead/invalid PID is reconciled to `failed` on startup
    orphan = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "task_title": "Orphan after pm stop",
            "prompt": "Run",
            "status": "running",
            "pid": 99999999,
            "pid_starttime": "123456",
        }
    )
    count = reconcile_orphan_runs(db)
    assert count == 1
    reconciled = db.get_run(orphan["id"])
    assert reconciled is not None
    assert reconciled["status"] == "failed"
    assert "restarted" in reconciled["error_message"].lower()


def test_merge_discard_blocked_while_running_and_atomic_event_seq(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(tmp_path)
    running = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "task_title": "Still active",
            "prompt": "Work",
            "status": "running",
            "branch_name": "agents/main/worker-1",
            "base_branch": "main",
        }
    )

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # Merge and discard MUST return 409 Conflict while run is still active
    assert client.post(f"/api/runs/{running['id']}/merge", json={"squash": False}).status_code == 409
    assert client.post(f"/api/runs/{running['id']}/discard").status_code == 409

    # Atomic append_event produces strictly monotonic unique seqs & advances watermark
    wm0 = db.latest_kanban_watermark()
    seqs = [db.append_event(running["id"], "text", f"line {i}")["seq"] for i in range(1, 12)]
    assert seqs == list(range(1, 12))
    wm1 = db.latest_kanban_watermark()
    assert wm1 != wm0
