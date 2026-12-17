"""Tests verifying MCP server tool registration and read/write tool execution."""

from __future__ import annotations

from pathlib import Path

from kadvora_pm.db import HubDB
from kadvora_pm.mcp_server import (
    create_kanban_column,
    get_board,
    get_usage_summary,
    list_available_providers,
    list_kanban_columns,
    move_task_column,
    read_agent_inbox,
    save_lesson,
    send_agent_message,
    set_board_entry,
)


def test_mcp_tools_roster_comms_lessons_and_usage(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    roster = list_available_providers()
    assert "providers" in roster
    assert "guardrails" in roster

    set_board_entry("run_mcp_root", "api_contract", "POST /v1/orders")
    board = get_board("run_mcp_root")
    assert len(board) == 1 and board[0]["key"] == "api_contract"

    send_agent_message("run_mcp_root", "backend", "Verifica el campo currency", from_label="frontend")
    inbox = read_agent_inbox("run_mcp_root", to_target="backend")
    assert len(inbox) == 1
    assert "currency" in inbox[0]["body"]

    # Dynamic Kanban tools callable by Director agents
    col = create_kanban_column("Seguridad", project_path=str(tmp_path), color="amber", created_by="Director")
    assert col["slug"] == "seguridad"
    cols = list_kanban_columns(project_path=str(tmp_path))
    assert any(c["slug"] == "seguridad" for c in cols)

    db = HubDB()
    proj = db.upsert_project(tmp_path)
    run = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "carbon",
            "task_title": "Auditar auth",
            "prompt": "Revisar JWT",
            "status": "running",
        }
    )
    moved = move_task_column(run["id"], "seguridad")
    assert moved["kanban_column"] == "seguridad"

    lesson = save_lesson(
        project_path=str(tmp_path),
        title="Validar JSON vacío",
        root_cause="Respuesta vacía rompió parser",
        rule_snippet="- Validar payload antes de parsear JSON.",
    )
    assert lesson["id"].startswith("les_")

    usage = get_usage_summary(days=7)
    assert usage["window_days"] == 7
    assert "totals" in usage
