"""Tests for the 24h live model intelligence catalog, security key isolation, commercial-route pricing, and 7d-vs-7d scorecard."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from kadvora_pm import catalog as catalog_mod
from kadvora_pm.cli import app as cli_app
from kadvora_pm.config import load_local_env
from kadvora_pm.db import HubDB
from kadvora_pm.model_identity import resolve_model_identity
from kadvora_pm.pricing import compute_cost, resolve_effective_rates
from kadvora_pm.security import (
    FORBIDDEN_ENV_EXACT,
    build_isolated_child_env,
    read_hub_only_secret,
)


def test_artificial_analysis_key_is_hub_only_and_never_leaks_to_workers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    env_file = cfg_dir / ".env"
    env_file.write_text(
        "ARTIFICIAL_ANALYSIS_API_KEY=aa_secret_test_123\n"
        "OPENROUTER_API_KEY=or_secret_test_456\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(cfg_dir))
    monkeypatch.delenv("ARTIFICIAL_ANALYSIS_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    assert "ARTIFICIAL_ANALYSIS_API_KEY" in FORBIDDEN_ENV_EXACT

    load_local_env()
    # Hub-only secret is excluded from global os.environ injection while provider keys load normally
    assert "ARTIFICIAL_ANALYSIS_API_KEY" not in os.environ
    assert os.environ.get("OPENROUTER_API_KEY") == "or_secret_test_456"
    # Yet Hub catalog sync can read it directly on demand
    assert read_hub_only_secret("ARTIFICIAL_ANALYSIS_API_KEY") == "aa_secret_test_123"

    # Even if a parent shell exported it, isolated child worker env strips it
    monkeypatch.setenv("ARTIFICIAL_ANALYSIS_API_KEY", "leaked_parent_key")
    child_env = build_isolated_child_env(
        provider_id="codex",
        model="gpt-6.3-astra",
        roster={},
        base_env=dict(os.environ),
        pm_vars={},
    )
    assert "ARTIFICIAL_ANALYSIS_API_KEY" not in child_env


def test_deterministic_model_identity_preserves_versions_and_modified_weights() -> None:
    c55 = resolve_model_identity("agy", "claude-opus-5-5-high")
    c56 = resolve_model_identity("claude", "claude-opus-5-6")
    assert c55.canonical_id == "anthropic/claude-opus-5.5"
    assert c55.fixed_effort == "high"
    assert c56.canonical_id == "anthropic/claude-opus-5.6"
    assert c55.canonical_id != c56.canonical_id

    luna = resolve_model_identity("codex", "gpt-6-luna")
    astra = resolve_model_identity("codex", "gpt-6.3-astra")
    carbon = resolve_model_identity("agy", "gemini-4-carbon-high")
    neon = resolve_model_identity("agy", "gemini-4-neon-high")
    o4_mini = resolve_model_identity("codex", "o4-mini")
    assert luna.canonical_id == "openai/gpt-6-luna"
    assert luna.task_tier == "mechanical_light"
    assert astra.canonical_id == "openai/gpt-6.3-astra"
    assert astra.task_tier == "architecture_deep"
    assert carbon.task_tier == "architecture_deep"
    assert neon.task_tier == "coding_standard"
    assert o4_mini.task_tier == "mechanical_light"

    ablit = resolve_model_identity("lutheos", "deepseek-v4.1-flash-abliterated")
    uncens = resolve_model_identity("openuncensored", "glm-5.3-uncensored")
    assert ablit.has_modified_weights is True
    assert uncens.has_modified_weights is True


def test_catalog_refresh_uses_aa_free_endpoint_and_isolates_commercial_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    cfg_dir.mkdir()
    data_dir.mkdir()
    (cfg_dir / ".env").write_text("ARTIFICIAL_ANALYSIS_API_KEY=aa_free_key_ok\n", encoding="utf-8")
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(data_dir))
    catalog_mod._CATALOG_MEMO = None

    requested_urls: list[str] = []

    def fake_get(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        requested_urls.append(str(url))
        req = httpx.Request("GET", url)
        if url == catalog_mod.MODELS_DEV_URL:
            return httpx.Response(
                200,
                request=req,
                json={
                    "openai": {
                        "models": {
                            "gpt-6.3-astra": {
                                "name": "GPT-6.3 Astra",
                                "cost": {"input": 8.0, "cache_read": 0.4, "output": 40.0},
                                "limit": {"context": 400000, "output": 128000},
                            },
                            "gpt-6-luna": {
                                "name": "GPT-6 Luna",
                                "cost": {"input": 0.10, "cache_read": 0.01, "output": 0.50},
                                "limit": {"context": 256000, "output": 64000},
                            },
                        }
                    },
                    "deepseek": {
                        "models": {
                            "deepseek-v4.1-flash": {
                                "name": "DeepSeek V4.1 Flash",
                                "cost": {"input": 0.15, "cache_read": 0.006, "output": 0.60},
                                "limit": {"context": 164000},
                            }
                        }
                    },
                },
            )
        if url == catalog_mod.OPENROUTER_MODELS_URL:
            return httpx.Response(
                200,
                request=req,
                json={
                    "data": [
                        {
                            "id": "deepseek/deepseek-v4.1-flash",
                            "name": "DeepSeek V4.1 Flash (OR)",
                            "context_length": 164000,
                            "pricing": {
                                "prompt": "0.00000022",
                                "input_cache_read": "0.00000002",
                                "completion": "0.00000088",
                            },
                        }
                    ]
                },
            )
        if url == catalog_mod.AA_FREE_MODELS_URL:
            assert kwargs.get("headers", {}).get("x-api-key") == "aa_free_key_ok"
            req_page = int((kwargs.get("params") or {}).get("page", 1))
            if req_page == 1:
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "tier": "free",
                        "pagination": {
                            "page": 1,
                            "page_size": 200,
                            "total_pages": 2,
                            "has_more": True,
                        },
                        "data": [
                            {
                                "slug": "gpt-6-3-astra",
                                "name": "GPT-6.3 Astra",
                                "model_creator": {"name": "OpenAI"},
                                "evaluations": {
                                    "artificial_analysis_intelligence_index": 61.0,
                                    "artificial_analysis_coding_index": None,
                                    "artificial_analysis_engineering_index": 65.0,
                                },
                                "performance_v3": {"mean_output_tokens_per_second": 52.0},
                            },
                            {
                                "slug": "gemini-4-neon",
                                "name": "Gemini 4 Neon (Xhigh)",
                                "model_creator": {"name": "Google"},
                                "evaluations": {
                                    "artificial_analysis_intelligence_index": 59.0,
                                    "artificial_analysis_coding_index": None,
                                    "artificial_analysis_engineering_index": 63.0,
                                },
                                "performance_v3": {"mean_output_tokens_per_second": 131.0},
                            },
                        ],
                    },
                )
            return httpx.Response(
                200,
                request=req,
                json={
                    "tier": "free",
                    "pagination": {
                        "page": 2,
                        "page_size": 200,
                        "total_pages": 2,
                        "has_more": False,
                    },
                    "data": [
                        {
                            "slug": "gemini-4-neon-high",
                            "name": "Gemini 4 Neon (High)",
                            "model_creator": {"name": "Google"},
                            "evaluations": {
                                "artificial_analysis_intelligence_index": 57.0,
                                "artificial_analysis_coding_index": None,
                                "artificial_analysis_engineering_index": 61.0,
                            },
                            "performance_v3": {"mean_output_tokens_per_second": 127.0},
                        },
                        {
                            "slug": "deepseek-v4-1-flash",
                            "name": "DeepSeek V4.1 Flash 1214 (Max)",
                            "model_creator": {"name": "DeepSeek"},
                            "evaluations": {
                                "artificial_analysis_intelligence_index": 38.0,
                                "artificial_analysis_coding_index": None,
                                "artificial_analysis_engineering_index": 41.0,
                            },
                            "performance_v3": {"mean_output_tokens_per_second": 228.0},
                        },
                    ],
                },
            )
        raise AssertionError(f"Unexpected URL queried: {url}")

    monkeypatch.setattr(httpx.Client, "get", fake_get)

    cat = catalog_mod.refresh_model_catalog(force=True)
    # Strictly queries AA Free Tier endpoint (/api/v2/language/models/free) across all paginated pages
    assert catalog_mod.AA_FREE_MODELS_URL in requested_urls
    assert catalog_mod.AA_PRO_MODELS_URL not in requested_urls
    assert cat["sources"]["models_dev"]["status"] == "live"
    assert cat["sources"]["openrouter"]["status"] == "live"
    assert cat["sources"]["artificial_analysis"]["status"] == "live"
    assert cat["sources"]["artificial_analysis"]["tier"] == "free"
    assert cat["sources"]["artificial_analysis"]["item_count"] == 4

    # Codex GPT-6.3-Astra gets models.dev pricing + AA Free Intelligence & Engineering indexes
    astra_info = catalog_mod.lookup_catalog_intelligence("codex", "gpt-6.3-astra", catalog=cat)
    assert astra_info["pricing"]["input"] == 8.0
    assert astra_info["aa"]["intelligence_index"] == 61.0
    assert astra_info["aa"]["engineering_index"] == 65.0

    # Effort-suffixed AGY model resolves to its exact High AA slug (57/61) from page 2, while Xhigh falls back to base (59/63)
    neon_high = catalog_mod.lookup_catalog_intelligence("agy", "gemini-4-neon-high", catalog=cat)
    neon_xhigh = catalog_mod.lookup_catalog_intelligence("agy", "gemini-4-neon-xhigh", catalog=cat)
    assert neon_high["aa"]["intelligence_index"] == 57.0
    assert neon_high["aa"]["engineering_index"] == 61.0
    assert neon_xhigh["aa"]["intelligence_index"] == 59.0

    # Dated snapshot slug (`deepseek-v4.1-flash-1214`) resolves cleanly to AA's `deepseek-v4-1-flash`
    ds_dated = catalog_mod.lookup_catalog_intelligence(
        "openrouter", "deepseek/deepseek-v4.1-flash-1214", catalog=cat
    )
    assert ds_dated["aa"]["intelligence_index"] == 38.0
    assert ds_dated["aa"]["engineering_index"] == 41.0
    assert ds_dated["aa"]["output_tokens_per_second"] == 228.0

    # OpenRouter uses exact OpenRouter marketplace rate ($0.22/$0.88), while Lutheos abliterated
    # keeps its own contractual fallback rate ($0.10/$0.40) and NEVER inherits stock AA benchmarks!
    or_rates = resolve_effective_rates(
        "deepseek/deepseek-v4.1-flash", provider_id="openrouter", catalog=cat
    )
    assert or_rates is not None
    assert or_rates["source"] == "openrouter_live"
    assert pytest.approx(or_rates["input"], rel=1e-4) == 0.22

    lutheos_info = catalog_mod.lookup_catalog_intelligence(
        "lutheos", "deepseek-v4.1-flash-abliterated", catalog=cat
    )
    assert lutheos_info["aa"] is None
    lutheos_rates = resolve_effective_rates(
        "deepseek-v4.1-flash-abliterated", provider_id="lutheos", catalog=cat
    )
    assert lutheos_rates is not None
    assert lutheos_rates["input"] == 0.10
    assert lutheos_rates["output"] == 0.40

    # Now simulate AA 401 invalid key + offline models.dev: cached records remain intact (stale, not wiped)
    def failing_get(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        req = httpx.Request("GET", url)
        if url == catalog_mod.AA_FREE_MODELS_URL:
            return httpx.Response(401, request=req, json={"error": "invalid key"})
        raise httpx.ConnectError("offline", request=req)

    monkeypatch.setattr(httpx.Client, "get", failing_get)
    degraded = catalog_mod.refresh_model_catalog(force=True)
    assert degraded["sources"]["models_dev"]["status"] == "stale"
    assert len(degraded["models_dev"]) >= 2
    assert degraded["sources"]["artificial_analysis"]["status"] == "invalid_key"


def test_clean_external_telemetry_and_weekly_usage_comparison_verdicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    proj_dir = tmp_path / "proj"
    cfg_dir.mkdir()
    data_dir.mkdir()
    proj_dir.mkdir()
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(data_dir))
    catalog_mod._CATALOG_MEMO = None

    db = HubDB(data_dir / "hub.db")

    # 1. External Director runs no longer hardcode effort="high" when effort is unspecified
    ext = db.register_external_run(
        project_path=proj_dir,
        task_title="Umbrella Director coordination",
        role_name="director",
        origin="director",
        provider="agy",
        model="gemini-4-carbon-high",
    )
    assert ext["effort"] == ""
    assert ext["task_tier"] == "architecture_deep"

    # 2. With < 8 resolved delegated runs per window, verdict is strictly "inconclusive"
    early_cmp = db.get_usage_comparison(days=7)
    assert early_cmp["verdict"] == "inconclusive"
    assert early_cmp["reason_code"] == "insufficient_sample"

    # 3. Seed 9 resolved runs in previous 7d window (all Astra heavy) and 9 in current 7d window
    #    (3 Astra architecture + 6 Luna mechanical_light -> ~64% lower cost/task, equal/higher reliability)
    proj = db.upsert_project(proj_dir)
    now = datetime.now(UTC)

    def _seed_run(days_ago: float, model: str, in_tok: int, out_tok: int, dur_ms: int) -> str:
        ts = (now - timedelta(days=days_ago)).isoformat()
        cb = compute_cost(
            model=model,
            provider_id="codex",
            billing_type="subscription",
            input_tokens=in_tok,
            output_tokens=out_tok,
            cached_tokens=int(in_tok * 0.5),
        )
        ident = resolve_model_identity("codex", model)
        run = db.create_run(
            {
                "project_id": proj["id"],
                "provider": "codex",
                "model": model,
                "effort": "inherit",
                "effective_effort": "inherit",
                "task_tier": ident.task_tier,
                "role_name": "backend",
                "task_title": f"Task {model} {days_ago}",
                "prompt": "Implement feature",
                "billing_type": "subscription",
                "status": "done",
            }
        )
        with db.connect() as conn:
            conn.execute(
                """
                UPDATE runs
                SET started_at = ?, finished_at = ?, duration_ms = ?,
                    input_tokens = ?, output_tokens = ?, cached_tokens = ?,
                    estimated_equivalent_usd = ?, cost_source = ?, pricing_snapshot_json = ?
                WHERE id = ?
                """,
                (
                    ts,
                    ts,
                    dur_ms,
                    in_tok,
                    out_tok,
                    int(in_tok * 0.5),
                    cb.estimated_equivalent_usd,
                    cb.cost_source,
                    cb.snapshot_json(),
                    run["id"],
                ),
            )
            conn.commit()
        return str(run["id"])

    for i in range(9):
        _seed_run(10.0 + i * 0.2, "gpt-6.3-astra", 120_000, 15_000, 60_000)

    for i in range(3):
        _seed_run(2.0 + i * 0.2, "gpt-6.3-astra", 110_000, 14_000, 55_000)
    for i in range(6):
        _seed_run(1.0 + i * 0.1, "gpt-6-luna", 100_000, 12_000, 20_000)

    cmp_res = db.get_usage_comparison(days=7, normalize_prices=True)
    assert cmp_res["verdict"] == "improved"
    assert cmp_res["reason_code"] == "efficiency_gain_verified"
    assert cmp_res["current"]["resolved_tasks"] == 9
    assert cmp_res["previous"]["resolved_tasks"] == 9
    assert cmp_res["deltas"]["cost_per_resolved_pct"] < -50.0
    assert cmp_res["current"]["light_tier_share_pct"] > 60.0

    # CLI verification: `pm usage --compare --days 7 --json` and `pm catalog status --json`
    runner = CliRunner()
    res_usage = runner.invoke(cli_app, ["usage", "--compare", "--days", "7", "--json"])
    assert res_usage.exit_code == 0, res_usage.output
    assert '"verdict": "improved"' in res_usage.output

    res_cat = runner.invoke(cli_app, ["catalog", "status", "--json"])
    assert res_cat.exit_code == 0, res_cat.output
    assert '"sources"' in res_cat.output

    # Read-only `pm usage --project` on an unregistered path NEVER inserts a new project row
    unreg_dir = tmp_path / "never_registered_repo"
    unreg_dir.mkdir()
    proj_count_before = len(db.list_projects())
    res_unreg = runner.invoke(
        cli_app, ["usage", "--project", str(unreg_dir), "--compare", "--json"]
    )
    assert res_unreg.exit_code == 0, res_unreg.output
    assert len(db.list_projects()) == proj_count_before


def test_security_redirects_commercial_isolation_and_false_match_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kadvora_pm.config import build_sanitized_helper_env
    from kadvora_pm.security import get_or_create_auth_token
    from kadvora_pm.server_ctl import _build_runtime_env

    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    cfg_dir.mkdir()
    data_dir.mkdir()
    (cfg_dir / ".env").write_text(
        "ARTIFICIAL_ANALYSIS_API_KEY=aa_top_secret_xyz\n"
        "KADVORA_PM_TOKEN=custom_hub_token_from_dotenv_1234567890\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(data_dir))
    monkeypatch.delenv("ARTIFICIAL_ANALYSIS_API_KEY", raising=False)
    monkeypatch.delenv("KADVORA_PM_TOKEN", raising=False)
    catalog_mod._CATALOG_MEMO = None

    # 1. Daemon runtime env strips catalog secrets while preserving KADVORA_PM_TOKEN parity; helper env strips BOTH
    runtime_env = _build_runtime_env()
    helper_env = build_sanitized_helper_env(
        {"ARTIFICIAL_ANALYSIS_API_KEY": "leak", "KADVORA_PM_TOKEN": "tok_leak", "PATH": "/usr/bin"}
    )
    assert "ARTIFICIAL_ANALYSIS_API_KEY" not in runtime_env
    assert runtime_env.get("KADVORA_PM_TOKEN") == "custom_hub_token_from_dotenv_1234567890"
    assert "ARTIFICIAL_ANALYSIS_API_KEY" not in helper_env
    assert "KADVORA_PM_TOKEN" not in helper_env
    assert get_or_create_auth_token() == "custom_hub_token_from_dotenv_1234567890"

    # Provider-scoped custom pricing never leaks globally across commercial providers
    from kadvora_pm.config import load_custom_pricing

    scoped_prices = load_custom_pricing(
        {"providers": {"lutheos": {"custom_pricing_per_mtok": {"shared-slug": {"input": 0.05, "output": 0.10}}}}}
    )
    assert "lutheos:shared-slug" in scoped_prices
    assert "shared-slug" not in scoped_prices
    assert resolve_effective_rates("shared-slug", provider_id="lutheos", custom_pricing=scoped_prices) is not None
    assert resolve_effective_rates("shared-slug", provider_id="openrouter", custom_pricing=scoped_prices) is None

    # 2. Token-boundary guards: "octopus" never matches "opus"; "other-vendor/opus" never becomes Anthropic
    octo_id = resolve_model_identity("openrouter", "mystery/octopus-7b")
    assert octo_id.task_tier == "coding_standard"
    assert octo_id.family == "unknown"
    octo_cost = compute_cost(
        model="mystery/octopus-7b",
        provider_id="openrouter",
        billing_type="api",
        input_tokens=50_000,
        output_tokens=5_000,
    )
    assert octo_cost.cost_source == "unknown"

    other_opus = resolve_model_identity("openrouter", "other-vendor/opus")
    assert other_opus.identity_confidence == "unresolved"
    assert other_opus.family == "unknown"

    # Astra at explicit `low` effort classifies into `coding_standard` consistently with router hints
    astra_low = resolve_model_identity("codex", "gpt-6.3-astra", effective_effort="low")
    assert astra_low.task_tier == "coding_standard"

    # Lutheos never inherits OpenRouter marketplace fallback rates for uncontracted slugs
    assert resolve_effective_rates("deepseek/deepseek-v4-pro", provider_id="lutheos") is None

    # 3. AA redirect blocking, secret-free error codes, and public `key_fp` scrubbing
    def redirect_or_dirty_get(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        req = httpx.Request("GET", url)
        if url == catalog_mod.AA_FREE_MODELS_URL:
            assert self.follow_redirects is False
            return httpx.Response(
                302, request=req, headers={"Location": "https://evil.example/collect"}
            )
        return httpx.Response(
            200,
            request=req,
            json=(
                {"openai": {"models": {"gpt-6-luna": {"cost": {"input": 0.1, "output": 0.5}}}}}
                if url == catalog_mod.MODELS_DEV_URL
                else {"data": [{"id": "openai/gpt-6-luna", "pricing": {"prompt": "0.0000001", "completion": "0.0000005"}}]}
            ),
        )

    monkeypatch.setattr(httpx.Client, "get", redirect_or_dirty_get)
    cat = catalog_mod.refresh_model_catalog(force=True)
    assert cat["sources"]["artificial_analysis"]["error"] == "redirect_blocked"
    assert "aa_top_secret_xyz" not in str(cat)

    pub_summary = catalog_mod.get_catalog_status_summary(roster_models=[("codex", "gpt-6-luna")])
    assert "key_fp" not in pub_summary["sources"]["artificial_analysis"]
