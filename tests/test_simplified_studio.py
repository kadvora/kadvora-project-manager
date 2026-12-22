"""Tests for Simplified AI Studio architecture: Codex readonly fix, Hub-and-Spoke worker block, quota-pool routing, double paid-API protection, and FTS5 lesson search."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kadvora_pm.config import ProviderStatus, save_roster
from kadvora_pm.db import HubDB
from kadvora_pm.drivers import BaseDriver, ParsedEvent, RunSpec, get_driver
from kadvora_pm.routing import build_routing_snapshot, validate_dispatch_eligibility
from kadvora_pm.runner import (
    DelegateRequest,
    GuardrailError,
    prepare_delegation,
    run_prepared_delegation,
)


def _mock_provider(
    pid: str,
    *,
    kind: str = "cli",
    billing: str = "subscription",
    default_model: str = "",
    models: list[str] | None = None,
    available: bool = True,
) -> ProviderStatus:
    return ProviderStatus(
        id=pid,
        display_name=pid.upper(),
        kind=kind,
        installed=available,
        available=available,
        enabled_setting="auto",
        binary_path=f"/usr/bin/{pid}" if kind == "cli" else None,
        version="1.0",
        billing=billing,
        subscription_label="Plan",
        monthly_subscription_usd=100.0 if billing == "subscription" else 0.0,
        default_model=default_model,
        default_effort="high",
        models=models or [],
        strengths=[],
    )


def test_codex_readonly_allows_local_inspection_and_disables_subagents() -> None:
    codex_cmd = get_driver("codex").build_command(
        RunSpec(
            provider="codex",
            model="gpt-6.3-astra",
            effort="high",
            mode="plan",
            isolation="readonly",
            prompt="Inspect repository files",
            cwd="/tmp",
        )
    )
    assert "--sandbox" in codex_cmd and "read-only" in codex_cmd
    assert "--no-subagents" in codex_cmd
    assert "multi_agent_v2" in codex_cmd
    prompt_arg = codex_cmd[-1]
    assert "You MAY run local read-only file inspection commands (`rg`, `cat`, `sed`" in prompt_arg
    assert "FORBIDDEN from modifying any files" in prompt_arg

    agy_cmd = get_driver("agy").build_command(
        RunSpec(
            provider="agy",
            model="gemini-4-neon-high",
            effort="high",
            mode="plan",
            isolation="readonly",
            prompt="Inspect repository files",
            cwd="/tmp",
        )
    )
    assert "FORBIDDEN from running terminal/shell commands" in agy_cmd[-1]


def test_hub_and_spoke_allows_director_to_worker_but_blocks_worker_to_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(data_dir))

    # Even if someone configured max_depth=3, a delegated worker (origin='delegated') cannot spawn sub-workers
    save_roster(
        {
            "guardrails": {"max_depth": 3, "max_runs_per_tree": 10},
            "providers": {
                "agy": {"enabled": True, "billing": "subscription", "default_model": "gemini-4-neon-high"},
                "codex": {"enabled": True, "billing": "subscription", "default_model": "gpt-6.3-astra"},
            },
        }
    )

    class _StubCliDriver(BaseDriver):
        def __init__(self, pid: str) -> None:
            self.provider_id = pid

        def build_command(self, spec: RunSpec) -> list[str]:
            return ["echo", "ok"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _StubCliDriver(pid))
    monkeypatch.setattr(
        "kadvora_pm.runner.detect_providers",
        lambda roster=None, probe_versions=False: [
            _mock_provider("agy", default_model="gemini-4-neon-high"),
            _mock_provider("codex", default_model="gpt-6.3-astra"),
        ],
    )

    db = HubDB(data_dir / "hub.db")
    director = db.register_external_run(
        project_path=str(proj_dir),
        task_title="Director umbrella",
        role_name="director",
        origin="director",
        provider="codex",
        model="gpt-6.3-astra",
    )

    # 1. Director -> Worker is allowed
    worker_prep = prepare_delegation(
        DelegateRequest(
            provider="agy",
            model="gemini-4-neon-high",
            task_title="Frontend UI",
            prompt="Build UI",
            project_path=str(proj_dir),
            isolation="readonly",
            role_name="frontend",
            parent_run_id=director["id"],
        ),
        db=db,
    )
    assert worker_prep.run_record["parent_run_id"] == director["id"]

    # 2. Worker -> Worker is blocked (strict Hub-and-Spoke)
    with pytest.raises(GuardrailError, match="Hub-and-Spoke policy"):
        prepare_delegation(
            DelegateRequest(
                provider="codex",
                model="gpt-6.3-astra",
                task_title="Nested QA from worker",
                prompt="Audit me",
                project_path=str(proj_dir),
                isolation="readonly",
                role_name="qa",
                parent_run_id=worker_prep.run_id,
            ),
            db=db,
        )


def test_quota_pool_router_isolates_exhausted_third_party_pool_and_stale_codex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    db = HubDB(tmp_path / "data" / "hub.db")

    roster = {
        "guardrails": {"allow_paid_api_delegation": False, "max_daily_paid_api_usd": 2.0},
        "providers": {},
    }
    providers = [
        _mock_provider(
            "agy",
            default_model="gemini-4-neon-high",
            models=[
                "gemini-4-neon-high",
                "gemini-4-carbon-high",
                "claude-opus-5-5-high",
                "claude-sonnet-5-5-high",
            ],
        ),
        _mock_provider(
            "codex",
            default_model="gpt-6.3-astra",
            models=["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"],
        ),
        _mock_provider(
            "openrouter",
            kind="api",
            billing="api",
            default_model="deepseek/deepseek-v4.1-flash-1214",
            models=["deepseek/deepseek-v4.1-flash-1214"],
        ),
    ]

    stale_ts = (datetime.now(UTC) - timedelta(hours=12)).isoformat()
    quotas_snapshot = {
        "providers": [
            {
                "provider": "agy",
                "status": "live",
                "groups": [
                    {
                        "name": "Gemini Models",
                        "buckets": [
                            {"name": "Weekly Limit Remaining", "remaining_pct": 66.0},
                            {"name": "Five Hour Limit Remaining", "remaining_pct": 92.0},
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "buckets": [
                            {"name": "Weekly Limit Remaining", "remaining_pct": 0.0},
                            {"name": "Five Hour Limit Remaining", "remaining_pct": 100.0},
                        ],
                    },
                ],
            },
            {
                "provider": "codex",
                "status": "live",
                "updated_at": stale_ts,
                "groups": [
                    {
                        "name": "Codex Subscription",
                        "buckets": [{"name": "Weekly limit", "remaining_pct": 0.0}],
                    }
                ],
            },
        ]
    }

    snap = build_routing_snapshot(
        roster=roster,
        providers=providers,
        quotas_snapshot=quotas_snapshot,
        db=db,
    )
    by_id = {p["id"]: p for p in snap["providers"]}

    # 1. AGY keeps Gemini models eligible (66%) while blocking Claude third-party models (0% weekly)
    assert "gemini-4-neon-high" in by_id["agy"]["eligible_models"]
    assert "claude-opus-5-5-high" not in by_id["agy"]["eligible_models"]
    assert any(b["model"] == "claude-opus-5-5-high" for b in by_id["agy"]["blocked_models"])

    # 2. Codex filters out retired `gpt-6.2-sol` and treats 12h-old JSONL telemetry as `unknown` (eligible)
    assert "gpt-6.2-sol" not in by_id["codex"]["eligible_models"]
    assert by_id["codex"]["quota_pools"]["subscription"]["status"] == "unknown"
    assert by_id["codex"]["dispatch_eligible"] is True

    # 3. OpenRouter is marked ineligible when paid APIs are OFF by default
    assert by_id["openrouter"]["dispatch_eligible"] is False

    # 4. Deterministic role recommendations
    assert snap["recommended_by_role"]["frontend"] == {"provider": "agy", "model": "gemini-4-neon-high"}
    assert snap["recommended_by_role"]["backend"] == {"provider": "codex", "model": "gpt-6.3-astra"}
    assert snap["recommended_by_role"]["review_for_agy_code"] == {"provider": "codex", "model": "gpt-6.3-astra"}
    assert snap["recommended_by_role"]["review_for_codex_code"] == {"provider": "agy", "model": "gemini-4-carbon-high"}

    # 5. Dispatch validator blocks exhausted pool & retired model, allows eligible pool
    with pytest.raises(ValueError, match="retired"):
        validate_dispatch_eligibility(
            provider_id="codex",
            model="gpt-6.2-sol",
            billing_type="subscription",
            roster=roster,
            db=db,
            quotas_snapshot=quotas_snapshot,
        )
    with pytest.raises(RuntimeError, match="exhausted"):
        validate_dispatch_eligibility(
            provider_id="agy",
            model="claude-opus-5-5-high",
            billing_type="subscription",
            roster=roster,
            db=db,
            quotas_snapshot=quotas_snapshot,
        )
    validate_dispatch_eligibility(
        provider_id="agy",
        model="gemini-4-neon-high",
        billing_type="subscription",
        roster=roster,
        db=db,
        quotas_snapshot=quotas_snapshot,
    )


def test_double_paid_api_protection_default_off_and_daily_cap_cutoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(data_dir))
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-fixture")

    class _FakePaidApiDriver(BaseDriver):
        provider_id = "openrouter"
        is_api_driver = True

        def build_command(self, spec: RunSpec) -> list[str]:
            return []

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

        async def stream_api(self, spec: RunSpec):
            yield ParsedEvent(
                kind="done",
                title="done",
                final_summary="ok",
                input_tokens=1000,
                output_tokens=500,
                cost_usd=1.25,
            )

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _FakePaidApiDriver())
    monkeypatch.setattr(
        "kadvora_pm.runner.detect_providers",
        lambda roster=None, probe_versions=False: [
            _mock_provider("openrouter", kind="api", billing="api", default_model="deepseek/deepseek-v4.1-flash-1214")
        ],
    )

    db = HubDB(data_dir / "hub.db")

    # Barrier 1: OFF by default -> blocks automatic delegation to paid API
    save_roster(
        {
            "guardrails": {"allow_paid_api_delegation": False, "max_daily_paid_api_usd": 2.0},
            "providers": {"openrouter": {"billing": "api", "default_model": "deepseek/deepseek-v4.1-flash-1214"}},
        }
    )
    with pytest.raises(GuardrailError, match="disabled by default"):
        prepare_delegation(
            DelegateRequest(
                provider="openrouter",
                task_title="Blocked automatic API run",
                prompt="hello",
                project_path=str(proj_dir),
            ),
            db=db,
        )

    # Barrier 2: Enabled with $2.00/day cap -> allows first two queued admissions, executes #1 ($1.25) and #2 ($1.25 -> $2.50),
    # then blocks any new paid API call AND stops an already-queued #3 before calling the provider!
    save_roster(
        {
            "guardrails": {"allow_paid_api_delegation": True, "max_daily_paid_api_usd": 2.0},
            "providers": {"openrouter": {"billing": "api", "default_model": "deepseek/deepseek-v4.1-flash-1214"}},
        }
    )
    p1 = prepare_delegation(
        DelegateRequest(provider="openrouter", task_title="API 1", prompt="1", project_path=str(proj_dir)),
        db=db,
    )
    p2 = prepare_delegation(
        DelegateRequest(provider="openrouter", task_title="API 2", prompt="2", project_path=str(proj_dir)),
        db=db,
    )
    p3_queued = prepare_delegation(
        DelegateRequest(provider="openrouter", task_title="API 3", prompt="3", project_path=str(proj_dir)),
        db=db,
    )

    res1 = asyncio.run(run_prepared_delegation(p1, db=db))
    res2 = asyncio.run(run_prepared_delegation(p2, db=db))
    assert res1["status"] == "done" and res2["status"] == "done"
    assert db.get_paid_api_spend_today_usd() == pytest.approx(2.50)

    # Already-queued #3 is automatically stopped before calling provider once cap ($2.00) is reached
    res3 = asyncio.run(run_prepared_delegation(p3_queued, db=db))
    assert res3["status"] == "killed"
    assert "daily cap" in (res3.get("error_message") or "").lower()

    # Subsequent admission is also blocked immediately
    with pytest.raises(GuardrailError, match="Daily paid API spend cap reached"):
        prepare_delegation(
            DelegateRequest(provider="openrouter", task_title="API 4", prompt="4", project_path=str(proj_dir)),
            db=db,
        )


def test_lessons_fts5_search_and_cross_project_privacy_isolation(tmp_path: Path) -> None:
    db = HubDB(tmp_path / "hub.db")
    prod_a = db.upsert_project(tmp_path / "prod_a", name="Product A")
    prod_b = db.upsert_project(tmp_path / "prod_b", name="Product B")

    # Global lesson with Spanish diacritics
    g_les = db.create_lesson(
        project_id=prod_a["id"],
        title="Autenticación OAuth2 y cookies seguras",
        root_cause="Faltaba SameSite=Lax en flujo de callback",
        rule_snippet="Configura siempre SameSite=Lax y Secure en cookies de sesión.",
        scope="global",
    )
    # Product A private lesson
    a_les = db.create_lesson(
        project_id=prod_a["id"],
        title="Webhook Stripe duplicado en Product A",
        root_cause="Reintento concurrente sin clave idempotente",
        rule_snippet="Verifica stripe_event_id único antes de procesar cobro.",
        scope="project",
    )
    # Product B private lesson (must NEVER leak into Product A searches)
    db.create_lesson(
        project_id=prod_b["id"],
        title="Secreto interno Stripe de Product B",
        root_cause="Configuración exclusiva de Product B",
        rule_snippet="Ruta interna exclusiva de Product B para Stripe.",
        scope="project",
    )

    # 1. Diacritic-insensitive FTS5 search ("autenticacion" matches "Autenticación")
    #    and global lesson scrubs Product A's local filesystem path & project/run IDs when queried from Product B!
    hits_global = db.search_lessons("autenticacion cookies", project_id=prod_b["id"])
    assert [h["id"] for h in hits_global] == [g_les["id"]]
    assert hits_global[0]["project_id"] == "global"
    assert hits_global[0]["run_id"] is None
    assert hits_global[0]["project_name"] == "Global"
    assert hits_global[0]["project_root_path"] == ""

    # 2. Strict cross-project isolation: searching "Stripe" in Product A finds Product A's lesson, NEVER Product B's!
    hits_a = db.search_lessons("Stripe cobro", project_id=prod_a["id"])
    hit_ids_a = {h["id"] for h in hits_a}
    assert a_les["id"] in hit_ids_a
    assert all(h["project_id"] == prod_a["id"] or h["scope"] == "global" for h in hits_a)

    # 3. Punctuation-heavy query never raises FTS5 syntax error
    safe_hits = db.search_lessons("--no-subagents: foo/bar \"stripe\"*", project_id=prod_a["id"])
    assert any(h["id"] == a_les["id"] for h in safe_hits)


def test_configurable_retired_models_validation_empty_override_and_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from kadvora_pm.api import create_app
    from kadvora_pm.routing import get_retired_models, is_retired_model
    from kadvora_pm.security import validate_roster_payload

    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    db = HubDB(tmp_path / "data" / "hub.db")

    # 1. Absent key falls back to factory default (`gpt-6.2-sol` + variants)
    assert "gpt-6.2-sol" in get_retired_models({"guardrails": {}})
    assert is_retired_model("openai/gpt-6.2-sol:batch", roster={"guardrails": {}})
    assert not is_retired_model("gpt-6.2-solar", roster={"guardrails": {}})

    # 2. Explicit empty list `[]` un-retires all models (including factory `gpt-6.2-sol`)
    empty_roster = {"guardrails": {"retired_models": []}}
    assert get_retired_models(empty_roster) == frozenset()
    assert not is_retired_model("gpt-6.2-sol", roster=empty_roster)
    validate_dispatch_eligibility(
        provider_id="codex",
        model="gpt-6.2-sol",
        billing_type="subscription",
        roster=empty_roster,
        db=db,
        quotas_snapshot={"providers": []},
    )

    # 3. Custom retired model replaces default without partial-substring false positives
    custom_roster = {"guardrails": {"retired_models": ["legacy-model-v1"]}}
    assert not is_retired_model("gpt-6.2-sol", roster=custom_roster)
    assert is_retired_model("legacy-model-v1", roster=custom_roster)
    assert is_retired_model("openai/legacy-model-v1:batch", roster=custom_roster)
    assert not is_retired_model("legacy-model-v1-pro", roster=custom_roster)

    # 4. Payload validation rejects invalid shapes (`None`, non-strings, empty/whitespace, >100 items, >120 chars)
    for bad in (
        None,
        "gpt-6.2-sol",
        [123],
        [""],
        ["   "],
        ["x" * 121],
        [f"m-{i}" for i in range(101)],
    ):
        with pytest.raises(ValueError, match="retired_models"):
            validate_roster_payload({"guardrails": {"retired_models": bad}})

    # 5. API roundtrip GET -> partial guardrails update -> PUT -> GET preserves `retired_models` (including `[]`)
    api = create_app(db=db)
    client = TestClient(api, headers={"X-Kadvora-Token": api.state.auth_token})
    r0 = client.get("/api/roster").json()
    assert "gpt-6.2-sol" in r0["retired_models"]

    # Save custom empty `retired_models: []`, then edit another guardrail field preserving `guardrails` spread
    next_roster = dict(r0["roster"])
    next_roster["guardrails"] = {**next_roster.get("guardrails", {}), "retired_models": []}
    assert client.put("/api/roster", json={"roster": next_roster}).status_code == 200
    r1 = client.get("/api/roster").json()
    assert r1["retired_models"] == []

    partial_edit = dict(r1["roster"])
    partial_edit["guardrails"] = {**partial_edit.get("guardrails", {}), "max_daily_paid_api_usd": 5.0}
    assert client.put("/api/roster", json={"roster": partial_edit}).status_code == 200
    r2 = client.get("/api/roster").json()
    assert r2["retired_models"] == []
    assert r2["guardrails"]["max_daily_paid_api_usd"] == 5.0


def test_universal_multi_provider_routing_all_seven_providers_quotas_and_cross_family(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    db = HubDB(tmp_path / "data" / "hub.db")

    all_providers = [
        _mock_provider(
            "agy",
            default_model="gemini-5-custom-ui",
            models=["gemini-5-custom-ui", "gemini-4-neon-high", "gemini-4-carbon-high"],
        ),
        _mock_provider(
            "codex",
            default_model="gpt-6.3-astra",
            models=["gpt-6.3-astra", "gpt-6-luna"],
        ),
        _mock_provider(
            "claude",
            default_model="sonnet",
            models=["opus", "sonnet", "haiku"],
        ),
        # OpenCode with empty models list must NOT produce an empty-model recommendation
        _mock_provider(
            "opencode",
            kind="cli",
            billing="api",
            default_model="",
            models=[],
        ),
        _mock_provider(
            "openrouter",
            kind="api",
            billing="api",
            default_model="anthropic/claude-sonnet-5.5",
            models=["anthropic/claude-sonnet-5.5", "deepseek/deepseek-v4.1-flash-1214"],
        ),
        _mock_provider(
            "lutheos",
            kind="api",
            billing="api",
            default_model="deepseek-v4.1-flash-abliterated",
            models=["deepseek-v4.1-flash-abliterated"],
        ),
        _mock_provider(
            "openuncensored",
            kind="api",
            billing="api",
            default_model="abliterated-large-v2",
            models=["abliterated-large-v2"],
        ),
        _mock_provider(
            "corp-gateway",
            kind="api",
            billing="api",
            default_model="acme-proprietary-v1",
            models=["acme-proprietary-v1"],
        ),
    ]

    # Case A: Codex is at 15.0% ("low"), Claude is at 72.0% ("available"), AGY is at 68.0% ("available"), paid APIs ON
    now_iso = datetime.now(UTC).isoformat()
    quotas_low_codex = {
        "providers": [
            {
                "provider": "agy",
                "status": "live",
                "groups": [{"name": "Gemini Models", "buckets": [{"name": "Weekly", "remaining_pct": 68.0}]}],
            },
            {
                "provider": "codex",
                "status": "live",
                "updated_at": now_iso,
                "groups": [{"name": "Codex Subscription", "buckets": [{"name": "Weekly", "remaining_pct": 15.0}]}],
            },
            {
                "provider": "claude",
                "status": "live",
                "groups": [{"name": "Claude Subscription", "buckets": [{"name": "Weekly", "remaining_pct": 72.0}]}],
            },
            {
                "provider": "openrouter",
                "status": "live",
                "balance": {"account_remaining_usd": 12.50},
            },
        ]
    }
    roster_paid_on = {
        "guardrails": {"allow_paid_api_delegation": True, "max_daily_paid_api_usd": 3.0},
        "providers": {},
    }

    snap = build_routing_snapshot(
        roster=roster_paid_on,
        providers=all_providers,
        quotas_snapshot=quotas_low_codex,
        db=db,
    )
    by_id = {p["id"]: p for p in snap["providers"]}
    rec = snap["recommended_by_role"]

    # 1. Custom `default_model` on AGY (`gemini-5-custom-ui`) is honored first
    assert rec["frontend"] == {"provider": "agy", "model": "gemini-5-custom-ui"}

    # 2. Codex at 15.0% is classified `low`, so `backend` load-balances automatically to healthy `claude` (`opus` deep tier)
    assert by_id["codex"]["quota_pools"]["subscription"]["status"] == "low"
    assert rec["backend"] == {"provider": "claude", "model": "opus"}

    # 3. OpenCode with empty models list is marked non-dispatch-eligible in snapshot (never recommends `model: ""`)
    assert by_id["opencode"]["dispatch_eligible"] is False
    assert all(c["model"] != "" for c in rec["eligible_coding_clis"])

    # 4. Unlocked paid API providers participate in `api_second_opinion` and `eligible_review_providers`, NEVER in `frontend`/`backend`
    assert rec["api_second_opinion"] == {"provider": "openrouter", "model": "anthropic/claude-sonnet-5.5"}
    review_map = {c["provider"]: c for c in rec["eligible_review_providers"]}
    assert review_map["openrouter"]["family"] == "anthropic"
    assert review_map["lutheos"]["family"] == "open_weights"
    assert review_map["corp-gateway"]["family"] == "unknown"

    # 5. `review_for_claude_code` avoids same-family `openrouter` (`anthropic/claude-sonnet-5.5`) and picks cross-family healthy AGY (`gemini`)
    assert rec["review_for_claude_code"] == {"provider": "agy", "model": "gemini-5-custom-ui"}
    assert snap["affinity_policy"]["same_chat_first"] is True

    # 6. Invariant: every recommended coding target is a CLI provider and passes `validate_dispatch_eligibility`
    for role_key in ("frontend", "backend"):
        target = rec[role_key]
        assert target is not None
        p_info = by_id[target["provider"]]
        assert p_info["kind"] == "cli"
        validate_dispatch_eligibility(
            provider_id=target["provider"],
            model=target["model"],
            billing_type=p_info["billing"],
            roster=roster_paid_on,
            db=db,
            quotas_snapshot=quotas_low_codex,
        )

    # Case B: Only a single CLI (`codex`) is installed, while `openrouter` + `lutheos` are unlocked -> cross-family review can use unlocked API
    only_codex_and_apis = [
        p for p in all_providers if p.id in {"codex", "openrouter", "lutheos"}
    ]
    snap_single_cli = build_routing_snapshot(
        roster=roster_paid_on,
        providers=only_codex_and_apis,
        quotas_snapshot={"providers": []},
        db=db,
    )
    assert snap_single_cli["recommended_by_role"]["frontend"] == {"provider": "codex", "model": "gpt-6.3-astra"}
    assert snap_single_cli["recommended_by_role"]["backend"] == {"provider": "codex", "model": "gpt-6.3-astra"}
    assert snap_single_cli["recommended_by_role"]["review_for_codex_code"] == {
        "provider": "openrouter",
        "model": "anthropic/claude-sonnet-5.5",
    }


def test_codex_audit_hardening_null_billing_async_worker_resume_empty_model_and_daemon_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from kadvora_pm.api import create_app
    from kadvora_pm.cli import app as cli_app
    from kadvora_pm.config import detect_providers
    from kadvora_pm.security import validate_roster_payload

    cfg_dir = tmp_path / "cfg"
    data_dir = tmp_path / "data"
    proj_dir = tmp_path / "proj"
    proj_dir.mkdir()
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CUSTOM_API_KEY", "sk-test-123")

    # 1. `billing: null` rejected by payload validator and safely defaults to `"api"` in detect_providers
    with pytest.raises(ValueError, match="billing"):
        validate_roster_payload({"providers": {"custom_ep": {"billing": None}}})
    detected = detect_providers(
        roster={
            "providers": {
                "custom_ep": {
                    "billing": None,
                    "base_url": "https://api.example.com/v1",
                    "api_key_env": "CUSTOM_API_KEY",
                    "default_model": "gpt-6.2-sol",
                }
            }
        }
    )
    assert detected[0].billing == "api"

    # 2. Explicit empty `model=""` falls back to provider `default_model` BEFORE retired-model validation
    save_roster(
        {
            "guardrails": {"allow_paid_api_delegation": True, "max_daily_paid_api_usd": 5.0},
            "providers": {"codex": {"enabled": True, "billing": "subscription", "default_model": "gpt-6.2-sol"}},
        }
    )
    monkeypatch.setattr(
        "kadvora_pm.runner.detect_providers",
        lambda roster=None, probe_versions=False: [
            _mock_provider("codex", default_model="gpt-6.2-sol", models=["gpt-6.2-sol", "gpt-6.3-astra"])
        ],
    )
    db = HubDB(data_dir / "hub.db")
    with pytest.raises(GuardrailError, match="retired"):
        prepare_delegation(
            DelegateRequest(
                provider="codex",
                model="",
                task_title="Empty model bypass attempt",
                prompt="test",
                project_path=str(proj_dir),
                isolation="readonly",
            ),
            db=db,
        )

    # 3. Async daemon `POST /api/runs/{id}/resume` rejects resume initiated by a delegated worker (`parent_run_id` has origin='delegated')
    save_roster(
        {
            "guardrails": {"max_depth": 3, "allow_worker_subdelegation": False},
            "providers": {"codex": {"enabled": True, "billing": "subscription", "default_model": "gpt-6.3-astra"}},
        }
    )
    monkeypatch.setattr(
        "kadvora_pm.runner.detect_providers",
        lambda roster=None, probe_versions=False: [
            _mock_provider("codex", default_model="gpt-6.3-astra", models=["gpt-6.3-astra"])
        ],
    )
    w1 = prepare_delegation(
        DelegateRequest(
            provider="codex",
            model="gpt-6.3-astra",
            task_title="Worker 1",
            prompt="init",
            project_path=str(proj_dir),
            isolation="readonly",
        ),
        db=db,
    )
    db.finalize_run(
        w1.run_id,
        {"status": "done", "finished_at": datetime.now(UTC).isoformat(), "provider_session_id": "sess_w1"},
    )
    w2 = prepare_delegation(
        DelegateRequest(
            provider="codex",
            model="gpt-6.3-astra",
            task_title="Worker 2",
            prompt="other",
            project_path=str(proj_dir),
            isolation="readonly",
        ),
        db=db,
    )
    api = create_app(db=db)
    client = TestClient(api, headers={"X-Kadvora-Token": api.state.auth_token})
    resp_worker = client.post(
        f"/api/runs/{w1.run_id}/resume",
        json={"prompt": "nested resume from w2", "parent_run_id": w2.run_id},
    )
    assert resp_worker.status_code == 409
    assert "Hub-and-Spoke" in resp_worker.json()["detail"]

    # 4. `pm server daemon --help` is registered and available in Typer CLI
    help_res = CliRunner().invoke(cli_app, ["server", "daemon", "--help"])
    assert help_res.exit_code == 0
    assert "foreground" in help_res.stdout.lower()
