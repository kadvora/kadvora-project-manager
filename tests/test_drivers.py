"""Unit tests for all CLI/API drivers and transparent cost calculation."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from kadvora_pm.drivers import RunSpec, get_driver
from kadvora_pm.pricing import compute_cost


def _spec(provider: str, **overrides) -> RunSpec:
    defaults = dict(
        provider=provider,
        model="neon",
        effort="high",
        mode="accept-edits",
        isolation="worktree",
        prompt="/boost Implement feature X",
        cwd="/tmp",
        resume_session_id=None,
        sandbox=True,
    )
    defaults.update(overrides)
    return RunSpec(**defaults)


def test_agy_command_and_stream_parsing() -> None:
    drv = get_driver("agy")
    # Generic model without effort suffix passes --effort cleanly
    cmd = drv.build_command(_spec("agy", model="gemini-5-pro", resume_session_id="conv-123"))
    assert cmd[:3] == ["agy", "--output-format", "stream-json"]
    assert "--model" in cmd and "gemini-5-pro" in cmd
    assert "--effort" in cmd and "high" in cmd
    assert "--conversation" in cmd and "conv-123" in cmd
    assert cmd[-2:] == ["--print", "/boost Implement feature X"]

    # Legacy short aliases, suffixed catalog IDs, and fixed-effort orchestrators MUST omit --effort
    for no_effort_model in ("neon", "carbon", "gemini-4-hydrogen-low", "gemini-pro-orchestrator"):
        cmd_no_eff = drv.build_command(_spec("agy", model=no_effort_model, effort="medium"))
        assert "--model" in cmd_no_eff and no_effort_model in cmd_no_eff
        assert "--effort" not in cmd_no_eff, f"agy rejects --effort for {no_effort_model}"

    # Subagent spawn detection + nested tool_call args preservation (R1-015)
    ev_sub = drv.parse_line(json.dumps({"event": "tool_call", "name": "invoke_subagent", "args": {"Role": "QA"}}))
    assert len(ev_sub) == 1
    assert ev_sub[0].kind == "subagent_spawn"

    ev_nested = drv.parse_line(
        json.dumps(
            {
                "event": "step_update",
                "step_update": {
                    "tool_call": {
                        "name": "read_file",
                        "args": {"path": "README.md"},
                    }
                },
            }
        )
    )
    assert len(ev_nested) == 1
    assert ev_nested[0].kind == "tool_call"
    assert ev_nested[0].payload == {"tool": "read_file", "args": {"path": "README.md"}}

    # R2-008: Nested empty `{}` args MUST win over outer `src.args` (never treated as falsy!)
    ev_nested_empty = drv.parse_line(
        json.dumps(
            {
                "event": "step_update",
                "step_update": {
                    "args": {"stale": True},
                    "tool_call": {
                        "name": "get_status",
                        "args": {},
                    },
                },
            }
        )
    )
    assert len(ev_nested_empty) == 1
    assert ev_nested_empty[0].payload == {"tool": "get_status", "args": {}}

    # Real nested `agy --output-format stream-json` schema (step_update + result with cache_read_tokens)
    ev_step = drv.parse_line(
        json.dumps(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": "conv-real-1",
                    "step_index": 1,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "text_delta": "OK\n",
                    "usage": {"input_tokens": 14987, "output_tokens": 50, "cache_read_tokens": 900},
                },
            }
        )
    )
    assert len(ev_step) == 1
    assert ev_step[0].kind == "text"
    assert ev_step[0].session_id == "conv-real-1"
    assert ev_step[0].input_tokens == 15887  # 14987 uncached + 900 cache_read_tokens normalized
    assert ev_step[0].cached_tokens == 900

    ev_res = drv.parse_line(
        json.dumps(
            {
                "event": "result",
                "result": {
                    "conversation_id": "conv-abc",
                    "status": "SUCCESS",
                    "response": "Todo hecho",
                    "usage": {"input_tokens": 2000, "output_tokens": 500, "cache_read_tokens": 800},
                },
            }
        )
    )
    assert len(ev_res) == 1
    assert ev_res[0].kind == "done"
    assert ev_res[0].session_id == "conv-abc"
    assert ev_res[0].input_tokens == 2800  # 2000 uncached + 800 cache_read_tokens normalized
    assert ev_res[0].output_tokens == 500
    assert ev_res[0].cached_tokens == 800
    assert ev_res[0].final_summary == "Todo hecho"

    # Tolerant fallback for malformed / non-JSON line
    ev_plain = drv.parse_line("not-json output line")
    assert len(ev_plain) == 1
    assert ev_plain[0].kind == "text"


@pytest.mark.parametrize("session_id", [None, "thr_99"])
@pytest.mark.skipif(shutil.which("codex") is None, reason="Codex CLI is optional")
def test_codex_installed_cli_accepts_autonomous_flags(session_id: str | None) -> None:
    spec = _spec("codex", model="gpt-6.3-astra", resume_session_id=session_id)
    cmd = get_driver("codex").build_command(spec)
    assert cmd[-2:] == ["--", spec.prompt]
    # Parse the generated options without submitting a prompt or opening a session.
    result = subprocess.run(
        [*cmd[:-2], "--help"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("session_id", [None, "thr_99"])
@pytest.mark.parametrize(
    ("profile", "mode", "isolation", "sandbox"),
    [
        ("supervised", "accept-edits", "worktree", "workspace-write"),
        ("full_auto", "accept-edits", "readonly", "read-only"),
        ("project_autonomous", "plan", "worktree", "read-only"),
    ],
)
def test_codex_explicit_sandbox_profiles(session_id, profile, mode, isolation, sandbox) -> None:
    spec = _spec(
        "codex", autonomy_profile=profile, mode=mode, isolation=isolation, resume_session_id=session_id,
    )
    cmd = get_driver("codex").build_command(spec)
    assert cmd[:4] == ["codex", "exec", "--sandbox", sandbox]
    assert "--approve-for-me" not in cmd
    assert "--dangerously-bypass-approvals-and-sandbox" not in cmd


def test_codex_command_resume_and_parsing() -> None:
    drv = get_driver("codex")
    cmd = drv.build_command(_spec("codex", model="gpt-6.3-astra", isolation="readonly"))
    assert cmd[:10] == [
        "codex",
        "exec",
        "--sandbox",
        "read-only",
        "--no-subagents",
        "--disable",
        "multi_agent",
        "--disable",
        "multi_agent_v2",
        "--json",
    ]
    assert "gpt-6.3-astra" in cmd

    res_cmd = drv.build_command(_spec("codex", model="gpt-6.3-astra", resume_session_id="thr_99"))
    assert "--no-subagents" not in res_cmd
    assert res_cmd[:9] == [
        "codex",
        "exec",
        "--approve-for-me",
        "--disable",
        "multi_agent",
        "--disable",
        "multi_agent_v2",
        "resume",
        "thr_99",
    ]

    evs = drv.parse_line(
        json.dumps(
            {
                "type": "turn.completed",
                "thread_id": "thr_99",
                "usage": {"input_tokens": 1200, "output_tokens": 300, "cached_input_tokens": 400},
            }
        )
    )
    assert evs[0].kind == "done"
    assert evs[0].session_id == "thr_99"
    assert evs[0].input_tokens == 1200  # Codex cached_input_tokens is already included in input_tokens
    assert evs[0].cached_tokens == 400


def test_claude_command_and_parsing() -> None:
    drv = get_driver("claude")
    cmd = drv.build_command(_spec("claude", model="sonnet", isolation="readonly", resume_session_id="sess_1"))
    assert "claude" in cmd and "--resume" in cmd and "sess_1" in cmd
    assert "--permission-mode" in cmd and "plan" in cmd

    evs = drv.parse_line(
        json.dumps(
            {
                "type": "result",
                "session_id": "sess_1",
                "result": "Auditoría completada",
                "total_cost_usd": 0.042,
                "usage": {"input_tokens": 5000, "output_tokens": 1000, "cache_read_input_tokens": 2000},
            }
        )
    )
    assert evs[0].kind == "done"
    assert evs[0].cost_usd == pytest.approx(0.042)
    assert evs[0].input_tokens == 7000  # 5000 uncached + 2000 cache_read_input_tokens normalized
    assert evs[0].cached_tokens == 2000


def test_opencode_command_and_parsing() -> None:
    drv = get_driver("opencode")
    cmd = drv.build_command(_spec("opencode", model="openrouter/deepseek/deepseek-chat", resume_session_id="oc_7"))
    assert cmd[:4] == ["opencode", "run", "--format", "json"]
    assert "--session" in cmd and "oc_7" in cmd

    evs = drv.parse_line(
        json.dumps(
            {
                "type": "step_finish",
                "sessionID": "oc_7",
                "part": {"cost": 0.0031, "tokens": {"input": 900, "output": 200, "cache": {"read": 100}}},
            }
        )
    )
    assert evs[0].session_id == "oc_7"
    assert evs[0].cost_usd == pytest.approx(0.0031)
    assert evs[0].input_tokens == 1000  # 900 uncached + 100 cache.read normalized
    assert evs[0].cached_tokens == 100

    # Partial text events accumulate via text_delta instead of overwriting final_summary
    t1 = drv.parse_line(json.dumps({"type": "text", "sessionID": "oc_7", "part": {"text": "Parte 1. "}}))
    t2 = drv.parse_line(json.dumps({"type": "text", "sessionID": "oc_7", "part": {"text": "Parte 2."}}))
    assert t1[0].text_delta == "Parte 1. " and t1[0].final_summary is None
    assert t2[0].text_delta == "Parte 2." and t2[0].final_summary is None


def test_pricing_prefers_specific_uncensored_rate_and_rejects_reverse_substring() -> None:
    # Uncensored variant must match $0.33/MTok (never $0.08/MTok base deepseek-v4.1-flash!)
    unc = compute_cost(
        model="deepseek-v4.1-flash-0501-uncensored",
        billing_type="api",
        input_tokens=1_000_000,
        output_tokens=0,
    )
    assert unc.cost_usd == pytest.approx(0.33)

    # Short unknown strings like "pro" or "v2" must NOT falsely match unrelated catalog models via `norm in key`
    short_unknown = compute_cost(
        model="v2",
        billing_type="api",
        input_tokens=1_000_000,
        output_tokens=0,
    )
    assert short_unknown.cost_source == "unknown"
    assert short_unknown.cost_usd == 0.0


def test_pricing_separates_api_spend_vs_subscription_equivalent(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path))
    sub = compute_cost(
        model="neon",
        billing_type="subscription",
        input_tokens=100_000,
        output_tokens=10_000,
        cached_tokens=50_000,
    )
    assert sub.cost_usd == 0.0
    assert sub.estimated_equivalent_usd > 0.0
    assert sub.cost_source == "estimated_subscription"

    api_reported = compute_cost(
        model="deepseek/deepseek-chat",
        billing_type="api",
        input_tokens=50_000,
        output_tokens=5_000,
        reported_cost_usd=0.019,
    )
    assert api_reported.cost_usd == pytest.approx(0.019)
    assert api_reported.cost_source == "reported"

    api_est = compute_cost(
        model="deepseek/deepseek-chat",
        billing_type="api",
        input_tokens=1_000_000,
        output_tokens=0,
    )
    assert api_est.cost_usd == pytest.approx(0.27)
    assert api_est.cost_source == "estimated_api"

    # Legacy unnormalized payload where cached_tokens > input_tokens must bill uncached + cached accurately
    normalized_carbon = compute_cost(
        model="gemini-4-carbon-high",
        billing_type="subscription",
        input_tokens=301_495,
        output_tokens=1_277,
        cached_tokens=255_324,
    )
    legacy_carbon = compute_cost(
        model="gemini-4-carbon-high",
        billing_type="subscription",
        input_tokens=46_171,
        output_tokens=1_277,
        cached_tokens=255_324,
    )
    assert legacy_carbon.estimated_equivalent_usd == pytest.approx(normalized_carbon.estimated_equivalent_usd)
    assert legacy_carbon.estimated_equivalent_usd == pytest.approx(0.261289, rel=1e-4)


def test_openai_compat_drivers_lutheos_openuncensored_and_custom(monkeypatch) -> None:
    from kadvora_pm.config import detect_providers
    from kadvora_pm.drivers import OpenAICompatDriver

    lutheos = get_driver("lutheos")
    assert isinstance(lutheos, OpenAICompatDriver)
    assert lutheos.completions_url == "https://lutheos.com/v1/chat/completions"
    assert lutheos.api_key_env == "LUTHEOS_API_KEY"

    monkeypatch.setenv("LUTHEOS_API_KEY", "lrsk-test-official")
    key_val, matched_env = lutheos.resolve_api_key()
    assert key_val == "lrsk-test-official"
    assert matched_env == "LUTHEOS_API_KEY"

    openunc = get_driver("openuncensored")
    assert isinstance(openunc, OpenAICompatDriver)
    assert openunc.completions_url == "https://api.openuncensored.com/v1/chat/completions"
    assert openunc.api_key_env == "OPENUNCENSORED_API_KEY"

    # Custom OpenAI-compatible provider declared in roster resolves dynamically
    custom_roster = {
        "providers": {
            "venice": {
                "enabled": "auto",
                "display_name": "Venice API",
                "billing": "api",
                "base_url": "https://api.venice.ai/api/v1",
                "api_key_env": "VENICE_API_KEY",
                "default_model": "venice-uncensored",
                "models": ["venice-uncensored"],
            }
        }
    }
    monkeypatch.setenv("VENICE_API_KEY", "venice-secret-test")
    custom_drv = get_driver("venice", roster=custom_roster)
    assert isinstance(custom_drv, OpenAICompatDriver)
    assert custom_drv.completions_url == "https://api.venice.ai/api/v1/chat/completions"
    assert custom_drv.resolve_api_key() == ("venice-secret-test", "VENICE_API_KEY")

    detected = detect_providers(roster=custom_roster)
    assert len(detected) == 1
    assert detected[0].id == "venice"
    assert detected[0].available is True
    assert detected[0].base_url == "https://api.venice.ai/api/v1"
    assert detected[0].api_key_env == "VENICE_API_KEY"


@pytest.mark.parametrize(
    ("provider", "model", "adjustable"),
    [
        ("agy", "custom", True),
        ("agy", "gemini-4-neon-high", False),
        ("agy", "neon", False),
        ("codex", "custom", False),
        ("claude", "custom", False),
        ("opencode", "custom", False),
    ],
)
def test_effort_flag_matches_dashboard_controls(provider, model, adjustable):
    driver = get_driver(provider)
    low, high = (
        driver.build_command(_spec(provider, model=model, effort=e)) for e in ("low", "xhigh")
    )
    assert (low != high) is adjustable
    if adjustable:
        assert high[high.index("--effort") + 1] == "xhigh"


def test_codex_explicit_effort_emits_safe_toml_override_and_rejects_injection(monkeypatch):
    monkeypatch.setattr(
        "kadvora_pm.drivers.codex.read_codex_local_model_capabilities",
        lambda: {"gpt-6.3-astra": {"supported_efforts": ["low", "medium", "high", "xhigh"]}},
    )
    driver = get_driver("codex")

    # Implicit effort (explicit_effort=False) leaves Codex config untouched ("inherit")
    implicit_cmd = driver.build_command(_spec("codex", model="gpt-6.3-astra", effort="high"))
    assert "-c" not in implicit_cmd

    # Explicit "inherit" also leaves Codex config untouched
    inherit_spec = _spec("codex", model="gpt-6.3-astra", effort="inherit")
    inherit_spec.explicit_effort = True
    assert "-c" not in driver.build_command(inherit_spec)

    # Explicit valid effort emits exact constant `-c model_reasoning_effort="low"` before `--json`
    low_spec = _spec("codex", model="gpt-6.3-astra", effort="low")
    low_spec.explicit_effort = True
    low_cmd = driver.build_command(low_spec)
    c_idx = low_cmd.index("-c")
    assert low_cmd[c_idx + 1] == 'model_reasoning_effort="low"'
    assert c_idx < low_cmd.index("--json")

    # Arbitrary TOML injection string is rejected by constant allowlist
    bad_spec = _spec("codex", model="gpt-6.3-astra", effort='high"\nsandbox_mode="danger-full-access')
    bad_spec.explicit_effort = True
    with pytest.raises(ValueError, match="Unsupported Codex reasoning effort"):
        driver.build_command(bad_spec)


async def test_direct_api_does_not_forward_effort(monkeypatch):
    import httpx

    bodies = []

    def capture(self, *args, **kwargs):
        bodies.append(kwargs["json"])
        raise httpx.ConnectError("fixture")

    monkeypatch.setattr(httpx.AsyncClient, "stream", capture)
    monkeypatch.setattr(
        "kadvora_pm.drivers.openai_compat.validate_provider_url", lambda *a, **kw: None
    )
    driver = get_driver("openrouter")
    for effort in ("low", "xhigh"):
        spec = _spec(
            "openrouter",
            model="fixture",
            effort=effort,
            extra_env={"OPENROUTER_API_KEY": "fixture"},
        )
        async for _ in driver.stream_api(spec):
            pass
    assert len(bodies) == 2
    assert bodies[0] == bodies[1]
    assert not any("effort" in key for key in bodies[0])
