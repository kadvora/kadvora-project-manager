"""Unit tests for real quota parsers (`agy usage --json`, `agy models`, Claude statusLine) and `/api/quotas`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kadvora_pm.api import create_app
from kadvora_pm.db import HubDB
from kadvora_pm.quotas import (
    fetch_claude_quota,
    parse_agy_models_output,
    parse_agy_usage_payload,
)

SAMPLE_AGY_USAGE_JSON = json.dumps(
    {
        "status": "SUCCESS",
        "command": {
            "name": "usage",
            "data": {
                "groups": [
                    {
                        "name": "Gemini Models",
                        "description": "Gemini 4 Neon, Carbon, Hydrogen",
                        "buckets": [
                            {
                                "id": "gemini-weekly",
                                "name": "Weekly Limit Remaining",
                                "window": "weekly",
                                "remaining_fraction": 0.7416,
                                "reset_time": "2026-12-20T05:59:27Z",
                            },
                            {
                                "id": "gemini-5h",
                                "name": "Five Hour Limit Remaining",
                                "window": "5h",
                                "remaining_fraction": 0.8638,
                                "reset_time": "2026-12-15T13:02:33Z",
                            },
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "buckets": [
                            {"id": "3p-weekly", "window": "weekly", "remaining_fraction": 1.0},
                            {"id": "3p-5h", "window": "5h", "remaining_fraction": 1.0},
                        ],
                    },
                ]
            },
        },
    }
)

SAMPLE_AGY_MODELS_TEXT = (
    "\r⠋ Fetching available models...\r"
    "gemini-4-neon-high             Gemini 4 Neon (High)\n"
    "gemini-4-carbon-high\tGemini 4 Carbon (High)\n"
    "claude-opus-5-5-high           Claude Opus 5.5 (High)\n"
)


def test_parse_agy_usage_real_schema() -> None:
    parsed = parse_agy_usage_payload(SAMPLE_AGY_USAGE_JSON)
    assert parsed["provider"] == "agy"
    assert parsed["status"] == "live"
    assert len(parsed["groups"]) == 2
    g0 = parsed["groups"][0]
    assert g0["buckets"][0]["remaining_pct"] == pytest.approx(74.2)
    assert g0["buckets"][1]["remaining_pct"] == pytest.approx(86.4)
    assert parsed["groups"][1]["buckets"][0]["remaining_pct"] == pytest.approx(100.0)


def test_parse_agy_models_strips_spinner_and_parses_pairs() -> None:
    models = parse_agy_models_output(SAMPLE_AGY_MODELS_TEXT)
    ids = [m["id"] for m in models]
    assert ids == ["gemini-4-neon-high", "gemini-4-carbon-high", "claude-opus-5-5-high"]
    assert models[1]["label"] == "Gemini 4 Carbon (High)"


def test_claude_statusline_quota_snapshot(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path))
    quota_file = tmp_path / "claude_quota.json"
    quota_file.write_text(
        json.dumps(
            {
                "rate_limits": {
                    "five_hour": {"used_percentage": 34.0, "resets_at": 1765800000},
                    "seven_day": {"used_percentage": 12.5, "resets_at": 1766300000},
                }
            }
        ),
        encoding="utf-8",
    )
    res = fetch_claude_quota()
    assert res["status"] == "live"
    buckets = res["groups"][0]["buckets"]
    assert buckets[0]["remaining_pct"] == pytest.approx(66.0)
    assert buckets[1]["remaining_pct"] == pytest.approx(87.5)


def test_quotas_api_endpoint_responds_cleanly(tmp_path: Path, monkeypatch) -> None:
    from kadvora_pm.quotas import invalidate_quota_cache

    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("LUTHEOS_API_KEY", raising=False)
    monkeypatch.delenv("LUTHEOSFI_API_KEY", raising=False)
    monkeypatch.delenv("OPENUNCENSORED_API_KEY", raising=False)
    invalidate_quota_cache()
    app = create_app(db=HubDB(tmp_path / "data" / "hub.db"))
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})
    res = client.get("/api/quotas?refresh=true")
    assert res.status_code == 200
    body = res.json()
    assert "providers" in body
    assert {p["provider"] for p in body["providers"]} == {
        "agy",
        "codex",
        "claude",
        "openrouter",
        "lutheos",
        "openuncensored",
    }
    by_id = {p["provider"]: p for p in body["providers"]}
    assert by_id["lutheos"]["status"] == "unconfigured"
    assert by_id["openuncensored"]["status"] == "unconfigured"

    # When separate API keys are configured, each provider reports live independently
    monkeypatch.setenv("LUTHEOS_API_KEY", "lrsk-live-test")
    invalidate_quota_cache()
    res2 = client.get("/api/quotas?refresh=true")
    by_id2 = {p["provider"]: p for p in res2.json()["providers"]}
    assert by_id2["lutheos"]["status"] == "live"
    assert by_id2["openuncensored"]["status"] == "unconfigured"


def test_discover_opencode_models_reads_local_opencode_json(tmp_path: Path) -> None:
    from kadvora_pm.quotas import discover_opencode_models

    oc_dir = tmp_path / ".config" / "opencode"
    oc_dir.mkdir(parents=True)
    (oc_dir / "opencode.json").write_text(
        json.dumps(
            {
                "provider": {
                    "lutheos": {
                        "models": {
                            "deepseek-v4.1-flash-abliterated": {"name": "DeepSeek V4.1 Abliterated"}
                        }
                    },
                    "openuncensored": {
                        "models": {
                            "deepseek-v4.1-flash-1214-uncensored": {"name": "DeepSeek 1214 Uncensored"}
                        }
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    found = discover_opencode_models(home_dir=tmp_path)
    ids = [m["id"] for m in found]
    assert ids == [
        "lutheos/deepseek-v4.1-flash-abliterated",
        "openuncensored/deepseek-v4.1-flash-1214-uncensored",
    ]
