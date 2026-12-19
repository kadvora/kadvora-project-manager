"""Public product identity and compatibility with existing user files."""

import re
import tomllib
from pathlib import Path
from urllib.parse import urljoin

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from kadvora_pm.api import create_app
from kadvora_pm.cli import app
from kadvora_pm.db import HubDB
from kadvora_pm.drivers.openrouter import OpenRouterDriver
from kadvora_pm.sync import append_global_lesson

PRODUCT = "Kadvora Project Manager"


def test_public_identity(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert PRODUCT in result.stdout
    manifest = Path(__file__).parents[1] / "pyproject.toml"
    assert PRODUCT in tomllib.loads(manifest.read_text())["project"]["description"]
    assert OpenRouterDriver().extra_headers["X-Title"] == PRODUCT
    lessons = append_global_lesson("- Use the demo.", home_dir=tmp_path)
    assert lessons.read_text().startswith(f"# Global Lessons ({PRODUCT})")


@pytest.mark.parametrize(
    "heading", ["", "## Lessons Learned (Kadvora Hub)", "## Lecciones aprendidas (Kadvora Hub)"]
)
def test_project_lesson_keeps_existing_heading(tmp_path: Path, heading: str) -> None:
    db = HubDB(tmp_path / "hub.db")
    project = db.upsert_project(tmp_path)
    agents = tmp_path / "AGENTS.md"
    agents.write_text(f"# Project\n\n{heading}\n")
    api = create_app(db=db)
    client = TestClient(api, headers={"X-Kadvora-Token": api.state.auth_token})
    expected = heading or f"## Lessons Learned ({PRODUCT})"
    for title in ("First", "Second"):
        lesson = db.create_lesson(
            project_id=project["id"], title=title, root_cause="Test", rule_snippet=f"- {title}"
        )
        assert client.post(f"/api/lessons/{lesson['id']}/apply").status_code == 200
    lines = [line for line in agents.read_text().splitlines() if line]
    assert lines == ["# Project", expected, "- First", "- Second"]


def test_dashboard_fonts_are_local_and_served_by_pm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frontend = Path(__file__).parents[1] / "frontend"
    monkeypatch.setattr("kadvora_pm.api.STATIC_DIR", frontend / "public")
    client = TestClient(create_app(db=HubDB(tmp_path / "hub.db")))
    html = (frontend / "index.html").read_text()
    assert "fonts.googleapis.com" not in html and "fonts.gstatic.com" not in html
    stylesheet = re.search(r'href="([^"]+/fonts.css)"', html)
    assert stylesheet
    path = urljoin("/", stylesheet[1])
    css = client.get(path)
    assert css.headers["content-type"].startswith("text/css")
    sources = re.findall(r"url\(([^)]+)\)", css.text)
    assert len(sources) == 3
    for source in sources:
        font = client.get(urljoin(path, source))
        assert font.content.startswith(b"wOF2")
        assert "no-cache" in font.headers["cache-control"]
