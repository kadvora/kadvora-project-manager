"""End-to-end API, SSE snapshot, post-mortem, usage analytics, and lesson application tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from kadvora_pm.api import create_app
from kadvora_pm.db import HubDB


def test_api_full_lifecycle_usage_postmortem_lessons_and_sse(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    project_dir = tmp_path / "demo-project"
    project_dir.mkdir()
    (project_dir / "AGENTS.md").write_text("# Demo Project\n", encoding="utf-8")

    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(project_dir, name="demo-project")

    r1 = db.create_run(
        {
            "project_id": proj["id"],
            "provider": "agy",
            "model": "neon",
            "effort": "high",
            "billing_type": "subscription",
            "role_name": "frontend",
            "task_title": "Crear componente de tabla",
            "prompt": "Implementa tabla",
            "status": "failed",
            "input_tokens": 12_000,
            "output_tokens": 3_000,
            "cached_tokens": 4_000,
            "cost_usd": 0.0,
            "estimated_equivalent_usd": 0.0405,
            "cost_source": "estimated_subscription",
            "duration_ms": 14_500,
            "error_message": "TypeError: cannot read property map of undefined",
        }
    )
    db.append_event(r1["id"], "error", "TypeError: cannot read property map of undefined")

    db.create_run(
        {
            "project_id": proj["id"],
            "root_run_id": r1["id"],
            "parent_run_id": r1["id"],
            "depth": 1,
            "provider": "openrouter",
            "model": "deepseek/deepseek-chat",
            "billing_type": "api",
            "role_name": "qa",
            "task_title": "Generar fixtures",
            "prompt": "Crea fixtures JSON",
            "status": "done",
            "input_tokens": 8_000,
            "output_tokens": 2_000,
            "cost_usd": 0.00436,
            "estimated_equivalent_usd": 0.00436,
            "cost_source": "reported",
            "duration_ms": 3_200,
        }
    )

    fake_static = tmp_path / "static"
    fake_static.mkdir()
    (fake_static / "index.html").write_text(
        "<!doctype html><html><head><title>Kadvora Project Manager</title></head><body><div id='root'></div></body></html>",
        encoding="utf-8",
    )
    (fake_static / "favicon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"></svg>',
        encoding="utf-8",
    )
    monkeypatch.setattr("kadvora_pm.api.STATIC_DIR", fake_static)

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # 1. Health & Roster
    assert client.get("/api/health").json()["status"] == "ok"
    roster = client.get("/api/roster").json()
    assert len(roster["providers"]) >= 5

    # 2. Usage breakdown separates API spend vs subscription equivalent
    usage = client.get("/api/usage").json()
    assert usage["totals"]["total_runs"] == 2
    assert usage["totals"]["api_spend_usd"] > 0.004
    assert usage["totals"]["subscription_equiv_usd"] > 0.04
    assert len(usage["per_prompt"]) == 2

    # 3. Post-mortem + save lesson + apply to AGENTS.md
    pm = client.post(f"/api/runs/{r1['id']}/postmortem", json={"save_as_lesson": True}).json()
    assert "TypeError" in pm["root_cause"]
    lesson_id = pm["saved_lesson"]["id"]

    apply_res = client.post(f"/api/lessons/{lesson_id}/apply")
    assert apply_res.status_code == 200
    agents_text = (project_dir / "AGENTS.md").read_text(encoding="utf-8")
    assert "Lecciones aprendidas" in agents_text
    assert "TypeError" in agents_text

    # 4. Mission tree + messages + board
    client.post(
        f"/api/missions/{r1['id']}/board",
        json={"key": "schema", "value": "users(id, email)"},
    )
    client.post(
        f"/api/missions/{r1['id']}/messages",
        json={"from_label": "frontend", "to_target": "qa", "body": "Listo para probar"},
    )
    mission = client.get(f"/api/missions/{r1['id']}").json()
    assert mission["totals"]["run_count"] == 2
    assert len(mission["board"]) == 1
    assert len(mission["messages"]) == 1

    # 5. Board listing + SSE snapshot frame includes board & runs cleanly
    board_list = client.get(f"/api/board?root_run_id={r1['id']}").json()
    assert len(board_list) == 1 and board_list[0]["key"] == "schema"

    sse = client.get("/api/events/stream?once=true")
    assert sse.status_code == 200
    assert "event: snapshot" in sse.text
    assert r1["id"] in sse.text
    assert '"board"' in sse.text

    # 6. SPA index (with injected local token meta), custom SVG favicon & compiled assets served cleanly
    spa = client.get("/")
    assert spa.status_code == 200
    assert "Kadvora Project Manager" in spa.text
    assert f'name="kadvora-token" content="{app.state.auth_token}"' in spa.text
    fav = client.get("/favicon.svg")
    assert fav.status_code == 200
    assert "<svg" in fav.text

    # 7. Graceful api-only fallback when frontend bundle has not been compiled yet
    monkeypatch.setattr("kadvora_pm.api.STATIC_DIR", tmp_path / "missing_static")
    api_only = client.get("/")
    assert api_only.status_code == 200
    assert api_only.json()["status"] == "api-only"


def test_dynamic_kanban_columns_office_archive_and_global_lessons(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "fake_home"))
    (tmp_path / "fake_home" / ".agents").mkdir(parents=True)

    proj_a_dir = tmp_path / "shop"
    proj_b_dir = tmp_path / "mailer"
    proj_a_dir.mkdir()
    proj_b_dir.mkdir()

    db = HubDB(tmp_path / "data" / "hub.db")
    proj_a = db.upsert_project(proj_a_dir, name="shop")
    proj_b = db.upsert_project(proj_b_dir, name="mailer")

    run = db.create_run(
        {
            "project_id": proj_a["id"],
            "provider": "agy",
            "model": "neon",
            "role_name": "frontend",
            "task_title": "Checkout UI",
            "prompt": "Build checkout",
            "status": "done",
        }
    )

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    # Base 4 columns auto-seeded
    cols = client.get(f"/api/kanban/columns?project_id={proj_a['id']}").json()
    assert [c["slug"] for c in cols] == ["queued", "running", "attention", "done"]

    # Create a custom column (as Director or User)
    created = client.post(
        "/api/kanban/columns",
        json={
            "project_id": proj_a["id"],
            "title": "Revisión / QA",
            "subtitle": "Auditoría cruzada",
            "color": "violet",
            "created_by": "Director",
        },
    ).json()
    assert created["slug"] == "revision_qa"
    assert created["is_system"] is False

    # Move run into custom column
    move_res = client.post(
        f"/api/runs/{run['id']}/kanban",
        json={"column_slug": created["slug"]},
    ).json()
    assert move_res["run"]["kanban_column"] == created["slug"]

    # System column cannot be deleted
    sys_col = next(c for c in cols if c["slug"] == "done")
    assert client.delete(f"/api/kanban/columns/{sys_col['id']}").status_code == 400

    # Deleting custom column resets run back to automatic status column
    assert client.delete(f"/api/kanban/columns/{created['id']}").status_code == 200
    assert db.get_run(run["id"])["kanban_column"] is None

    # Archive & restore from Office 2D
    arch = client.post(f"/api/runs/{run['id']}/archive", json={"archived": True}).json()
    assert arch["status"] == "archived"
    assert db.get_run(run["id"])["archived_from_office"] is True
    rest = client.post(f"/api/runs/{run['id']}/archive", json={"archived": False}).json()
    assert rest["status"] == "restored"
    assert db.get_run(run["id"])["archived_from_office"] is False

    # Global lesson shared across offices & synced into ~/.agents/AGENTS.md
    lesson = client.post(
        "/api/lessons",
        json={
            "project_id": proj_a["id"],
            "title": "No usar window.confirm",
            "root_cause": "Bloquea el flujo del usuario",
            "rule_snippet": "- Nunca usar window.confirm() en paneles web.",
        },
    ).json()
    # Before promoting to global, project B doesn't see project A's lesson
    assert len(client.get(f"/api/lessons?project_id={proj_b['id']}").json()) == 0

    g_res = client.post(f"/api/lessons/{lesson['id']}/apply", json={"scope": "global"})
    assert g_res.status_code == 200
    assert g_res.json()["scope"] == "global"

    # Now project B also receives the global lesson, and synced AGENTS.md contains it
    b_lessons = client.get(f"/api/lessons?project_id={proj_b['id']}").json()
    assert len(b_lessons) == 1 and b_lessons[0]["scope"] == "global"
    synced_agents = (tmp_path / "fake_home" / ".agents" / "AGENTS.md").read_text(encoding="utf-8")
    assert "Nunca usar window.confirm()" in synced_agents

    # SSE includes kanban_columns
    sse = client.get("/api/events/stream?once=true")
    assert '"kanban_columns"' in sse.text

    # Project discovery returns registered projects cleanly
    disc = client.get("/api/projects/discover")
    assert disc.status_code == 200
    disc_paths = {item["root_path"] for item in disc.json()}
    assert str(Path(proj_a["root_path"]).resolve()) in disc_paths


def test_server_ctl_helpers(tmp_path: Path, monkeypatch) -> None:
    from kadvora_pm import server_ctl

    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    env_file = tmp_path / ".env"
    env_file.write_text('# comment\nFOO="bar"\nOPENROUTER_API_KEY=sk-test-123\n', encoding="utf-8")
    parsed = server_ctl._load_dotenv_file(env_file)
    assert parsed == {"FOO": "bar", "OPENROUTER_API_KEY": "sk-test-123"}

    st = server_ctl.server_status(port=59991)
    assert st["running"] is False
    assert st["healthy"] is False
    stop_res = server_ctl.stop_server(port=59991)
    assert stop_res["stopped"] is False
