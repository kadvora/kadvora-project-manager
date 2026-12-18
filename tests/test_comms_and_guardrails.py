"""Tests for anti-loop guardrails, inter-agent comms (messages + board), and idempotent pm sync."""

from __future__ import annotations

from pathlib import Path

import pytest

from kadvora_pm.db import HubDB
from kadvora_pm.runner import GuardrailError, check_guardrails
from kadvora_pm.sync import MARKER_END, MARKER_START, sync_all_clis


def test_anti_loop_cycle_depth_and_tree_budget(tmp_path: Path) -> None:
    db = HubDB(tmp_path / "hub.db")
    proj = db.upsert_project(tmp_path)
    root = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "codex",
            "model": "gpt-6.3-astra",
            "task_title": "Root mission",
            "prompt": "Build app",
        }
    )

    # 1. Valid child call: codex -> agy (depth 1)
    check_guardrails(
        db=db,
        provider="agy",
        root_run_id=root["id"],
        depth=1,
        call_chain="codex:gpt-6.3-astra",
        max_depth=2,
        max_runs_per_tree=8,
    )

    # 2. Cycle blocked: codex -> agy -> claude -> codex
    with pytest.raises(GuardrailError, match="Cycle blocked"):
        check_guardrails(
            db=db,
            provider="codex",
            root_run_id=root["id"],
            depth=2,
            call_chain="codex:gpt-6.3-astra>agy:neon>claude:sonnet",
            max_depth=3,
            max_runs_per_tree=8,
        )

    # 3. Depth limit blocked
    with pytest.raises(GuardrailError, match="Maximum delegation depth"):
        check_guardrails(
            db=db,
            provider="openrouter",
            root_run_id=root["id"],
            depth=3,
            call_chain="codex:astra>agy:neon>claude:sonnet",
            max_depth=2,
            max_runs_per_tree=8,
        )

    # 4. Tree budget blocked
    with pytest.raises(GuardrailError, match="Mission delegation budget"):
        check_guardrails(
            db=db,
            provider="claude",
            root_run_id=root["id"],
            depth=1,
            call_chain="codex:astra",
            max_depth=2,
            max_runs_per_tree=1,
        )


def test_mission_messages_and_contract_board(tmp_path: Path) -> None:
    db = HubDB(tmp_path / "hub.db")
    db.set_board_entry(root_run_id="run_root1", key="api_contract", value="GET /api/items -> Item[]")
    db.set_board_entry(root_run_id="run_root1", key="api_contract", value="GET /api/v2/items -> Item[]")

    board = db.list_board_entries("run_root1")
    assert len(board) == 1
    assert "/api/v2/items" in board[0]["value"]

    msg = db.create_message(
        root_run_id="run_root1",
        from_label="frontend",
        to_target="backend",
        kind="question",
        body="¿Añadimos cursor pagination?",
    )
    inbox = db.list_messages(root_run_id="run_root1", to_target="backend", unread_only=True)
    assert len(inbox) == 1
    assert inbox[0]["id"] == msg["id"]

    db.mark_messages_read([msg["id"]])
    assert db.list_messages(root_run_id="run_root1", to_target="backend", unread_only=True) == []

    # Verify custom Kanban columns are injected into agent prompt context automatically
    from kadvora_pm.runner import _compose_mission_context

    proj = db.upsert_project(tmp_path / "proj_kanban")
    db.create_kanban_column(
        project_id=proj["id"],
        title="Visto Bueno",
        subtitle="Esperando validación final del usuario",
        created_by="Usuario",
    )
    ctx = _compose_mission_context(db, "run_root1", "backend", "run_child", project_id=proj["id"])
    assert "visto_bueno" in ctx
    assert "Esperando validación final del usuario" in ctx


def test_pm_sync_preserves_existing_rules_and_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "workspace"
    fake_repo = workspace / "project-manager"
    (fake_repo / "skills" / "kadvora-orchestrator").mkdir(parents=True)
    (fake_repo / "skills" / "kadvora-orchestrator" / "SKILL.md").write_text("# Orchestrator\n", encoding="utf-8")
    extra_skill = workspace / "custom-skills" / "acme-style"
    extra_skill.mkdir(parents=True)
    (extra_skill / "SKILL.md").write_text("# Acme Style\n", encoding="utf-8")
    monkeypatch.setattr("kadvora_pm.sync.get_repo_root", lambda: fake_repo)
    monkeypatch.setenv("KADVORA_PM_EXTRA_SKILLS_DIRS", str(extra_skill))

    fake_home = tmp_path / "home"
    gemini_dir = fake_home / ".gemini" / "config"
    gemini_dir.mkdir(parents=True)
    gemini_md = gemini_dir / "GEMINI.md"
    gemini_md.write_text("# Mis reglas globales intocables\n\n- Regla 1\n", encoding="utf-8")

    # First sync (agy + codex installed)
    actions1 = sync_all_clis(home_dir=fake_home, installed_override={"agy"})
    content1 = gemini_md.read_text(encoding="utf-8")
    assert "# Mis reglas globales intocables" in content1
    assert "- Regla 1" in content1
    assert MARKER_START in content1 and MARKER_END in content1
    assert (gemini_dir / "skills" / "kadvora-orchestrator").is_symlink()
    assert (fake_home / ".agents" / "skills" / "kadvora-orchestrator").is_symlink()
    assert (gemini_dir / "skills" / "acme-style").is_symlink()
    assert (fake_home / ".agents" / "skills" / "acme-style").is_symlink()
    assert any(a.target == "agy" and a.status == "updated" for a in actions1)

    # Second sync must be 100% idempotent ("unchanged")
    actions2 = sync_all_clis(home_dir=fake_home, installed_override={"agy"})
    assert gemini_md.read_text(encoding="utf-8") == content1
    assert any(a.target == "agy" and a.kind == "instructions" and a.status == "unchanged" for a in actions2)
    assert any(
        a.target == "agy" and a.kind == "skill_symlink" and a.path.endswith("acme-style") and a.status == "unchanged"
        for a in actions2
    )


def test_pm_sync_without_extra_skills_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_repo = tmp_path / "standalone" / "kadvora-project-manager"
    (fake_repo / "skills" / "kadvora-orchestrator").mkdir(parents=True)
    (fake_repo / "skills" / "kadvora-orchestrator" / "SKILL.md").write_text("# Orchestrator\n", encoding="utf-8")
    monkeypatch.setattr("kadvora_pm.sync.get_repo_root", lambda: fake_repo)
    monkeypatch.delenv("KADVORA_PM_EXTRA_SKILLS_DIRS", raising=False)

    fake_home = tmp_path / "home"
    gemini_dir = fake_home / ".gemini" / "config"
    gemini_dir.mkdir(parents=True)

    sync_all_clis(home_dir=fake_home, installed_override={"agy"})
    assert (gemini_dir / "skills" / "kadvora-orchestrator").is_symlink()
    assert (fake_home / ".agents" / "skills" / "kadvora-orchestrator").is_symlink()
    assert not (gemini_dir / "skills" / "acme-style").exists()
    assert not (fake_home / ".agents" / "skills" / "acme-style").exists()
