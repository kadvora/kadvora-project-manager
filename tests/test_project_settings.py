"""Tests for project visual identity (icon/color), display name rename, and PATCH /api/projects/{id}."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from kadvora_pm.api import create_app
from kadvora_pm.db import ALLOWED_PROJECT_COLORS, ALLOWED_PROJECT_ICONS, HubDB


def test_projects_legacy_schema_migrates_icon_and_color(tmp_path: Path) -> None:
    """An existing hub.db without icon/color columns must migrate cleanly and default to empty strings."""
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            root_path TEXT NOT NULL UNIQUE,
            autonomy_profile TEXT NOT NULL DEFAULT 'project_autonomous',
            auto_retry_on_recoverable_failure INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        );
        INSERT INTO projects (id, name, root_path, created_at, last_seen_at)
        VALUES ('prj_legacy01', 'legacy-app', '/tmp/legacy-app', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    hub = HubDB(db_path=db_path)
    proj = hub.get_project("prj_legacy01")
    assert proj is not None
    assert proj["name"] == "legacy-app"
    assert proj["icon"] == ""
    assert proj["color"] == ""


def test_patch_project_updates_identity_policy_and_bumps_revision(tmp_path: Path) -> None:
    hub = HubDB(db_path=tmp_path / "hub.db")
    created = hub.upsert_project(tmp_path / "my-shop", name="my-shop")
    assert created["icon"] == ""
    assert created["color"] == ""

    app = create_app(db=hub, require_auth=False)
    client = TestClient(app)

    rev_before = hub.get_hub_revision()
    res = client.patch(
        f"/api/projects/{created['id']}",
        json={
            "name": "Acme Storefront",
            "icon": "shopping-cart",
            "color": "emerald",
            "autonomy_profile": "supervised",
            "auto_retry_on_recoverable_failure": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "updated"
    proj = body["project"]
    assert proj["name"] == "Acme Storefront"
    assert proj["icon"] == "shopping-cart"
    assert proj["color"] == "emerald"
    assert proj["autonomy_profile"] == "supervised"
    assert proj["auto_retry_on_recoverable_failure"] is True
    assert hub.get_hub_revision() > rev_before

    # Verify list_projects reflects updates
    listed = client.get("/api/projects").json()
    assert len(listed) == 1
    assert listed[0]["name"] == "Acme Storefront"
    assert listed[0]["icon"] == "shopping-cart"
    assert listed[0]["color"] == "emerald"

    # Reset icon and color back to Auto ("")
    res_reset = client.patch(
        f"/api/projects/{created['id']}",
        json={"icon": "", "color": ""},
    )
    assert res_reset.status_code == 200
    assert res_reset.json()["project"]["icon"] == ""
    assert res_reset.json()["project"]["color"] == ""
    # Unspecified fields remain preserved
    assert res_reset.json()["project"]["name"] == "Acme Storefront"
    assert res_reset.json()["project"]["auto_retry_on_recoverable_failure"] is True


def test_patch_project_validation_errors_and_legacy_endpoints(tmp_path: Path) -> None:
    hub = HubDB(db_path=tmp_path / "hub.db")
    created = hub.upsert_project(tmp_path / "demo", name="demo")
    app = create_app(db=hub, require_auth=False)
    client = TestClient(app)

    # Unknown project -> 404
    assert client.patch("/api/projects/prj_missing", json={"icon": "cpu"}).status_code == 404

    # Invalid icon -> 400
    assert client.patch(f"/api/projects/{created['id']}", json={"icon": "not-an-icon"}).status_code == 400

    # Invalid color -> 400
    assert client.patch(f"/api/projects/{created['id']}", json={"color": "magenta"}).status_code == 400

    # Blank name -> 400
    assert client.patch(f"/api/projects/{created['id']}", json={"name": "   "}).status_code == 400

    # Invalid autonomy -> 400
    assert (
        client.patch(f"/api/projects/{created['id']}", json={"autonomy_profile": "invalid"}).status_code == 400
    )

    # Legacy PUT /policy and PUT /autonomy still work
    res_policy = client.put(
        f"/api/projects/{created['id']}/policy",
        json={"autonomy_profile": "full_auto", "auto_retry_on_recoverable_failure": True},
    )
    assert res_policy.status_code == 200
    assert res_policy.json()["project"]["autonomy_profile"] == "full_auto"
    assert res_policy.json()["project"]["auto_retry_on_recoverable_failure"] is True

    # Catalog size invariants match frontend registry
    assert len(ALLOWED_PROJECT_ICONS) == 18
    assert len(ALLOWED_PROJECT_COLORS) == 9
