"""Transparent token usage and cost calculation backed by the 24h live catalog and verified Dec 2026 fallback rates."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .catalog import load_cached_catalog, lookup_catalog_intelligence, normalize_version_key
from .model_identity import resolve_model_identity

# Verified December 2026 reference USD pricing per 1,000,000 tokens: (input, cached_input, output).
# Used when a provider does not report exact USD cost and before/without live catalog overrides.
DEFAULT_MODEL_PRICING_PER_MTOK: dict[str, tuple[float, float, float]] = {
    # Gemini 4 family (verified models.dev / OpenRouter Dec 2026 rates)
    "carbon": (4.00, 0.20, 20.00),
    "gemini-4-carbon": (4.00, 0.20, 20.00),
    "neon": (3.00, 0.15, 15.00),
    "gemini-4-neon": (3.00, 0.15, 15.00),
    "hydrogen": (1.50, 0.075, 7.50),
    "gemini-4-hydrogen": (1.50, 0.075, 7.50),
    "helium": (1.50, 0.075, 7.50),
    "gemini-helium": (1.50, 0.075, 7.50),
    "orchestrator": (2.25, 0.12, 11.25),
    "gemini-2.5-pro": (1.25, 0.31, 10.00),
    "gemini-2.5-flash": (0.30, 0.075, 2.50),
    # OpenAI GPT-6 / Codex family (verified models.dev / OpenRouter Dec 2026 rates: Astra is 80x Luna)
    "gpt-6.3-astra": (8.00, 0.40, 40.00),
    "gpt-6.2-astra": (8.00, 0.40, 40.00),
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-5.6-luna": (0.20, 0.02, 1.20),
    "gpt-5.6-sol-pro": (5.00, 1.25, 25.00),
    # Anthropic Claude 5.5 / 5.6 family
    "opus": (4.00, 0.20, 20.00),
    "claude-opus-5.5": (4.00, 0.20, 20.00),
    "claude-opus-5-5": (4.00, 0.20, 20.00),
    "claude-opus-5.6": (4.00, 0.20, 20.00),
    "claude-opus-5-6": (4.00, 0.20, 20.00),
    "sonnet": (2.00, 0.10, 10.00),
    "claude-sonnet-5.5": (2.00, 0.10, 10.00),
    "claude-sonnet-5-5": (2.00, 0.10, 10.00),
    "claude-sonnet-5.6": (2.00, 0.10, 10.00),
    "claude-sonnet-5-6": (2.00, 0.10, 10.00),
    "haiku": (0.10, 0.01, 0.50),
    "claude-haiku-5.5": (0.10, 0.01, 0.50),
    "claude-haiku-5-5": (0.10, 0.01, 0.50),
    "fable": (8.00, 0.80, 40.00),
    # Popular OpenRouter / OpenCode models
    "deepseek/deepseek-v4.1-flash-1214": (0.15, 0.003, 0.60),
    "deepseek/deepseek-v4-pro": (1.74, 0.145, 3.48),
    "deepseek/deepseek-chat": (0.27, 0.07, 1.10),
    "deepseek/deepseek-r1": (0.55, 0.14, 2.19),
    "qwen/qwen4-max": (1.20, 0.12, 4.80),
    "qwen/qwen3-coder": (0.30, 0.08, 1.20),
    "z-ai/glm-5.3": (0.50, 0.10, 2.00),
    "z-ai/glm-4.5": (0.40, 0.10, 1.60),
    "moonshotai/kimi-k3.1-pro": (1.50, 0.15, 3.50),
    # Lutheos & OpenUncensored commercial contractual rates (kept strictly separate from OpenRouter)
    "deepseek-v4.1-flash-abliterated": (0.10, 0.013, 0.40),
    "deepseek-v4.1-flash": (0.15, 0.006, 0.60),
    "qwen4-35b-abliterated": (0.045, 0.007, 0.15),
    "glm-5.3-flash-abliterated": (0.10, 0.024, 0.45),
    "glm-5.3-flash": (0.08, 0.034, 0.42),
    "glm-5.3-abliterated": (0.90, 0.14, 1.80),
    "kimi-k3.1-pro-abliterated": (1.75, 0.175, 3.50),
    "deepseek-v4.1-flash-1214-uncensored": (0.33, 0.08, 1.32),
    "deepseek-v4.1-flash-1214-uncensored-thinking": (0.33, 0.08, 1.32),
    "deepseek-v4.1-flash-1017-uncensored": (0.33, 0.08, 1.32),
    "deepseek-v4.1-flash-uncensored": (0.33, 0.08, 1.32),
    "abliterated-large-flash": (1.00, 0.25, 2.00),
    "abliterated-large-v2": (3.00, 0.75, 5.00),
    "glm-5.3-uncensored": (0.39, 0.10, 1.32),
    "kimi-k3.1-pro-uncensored": (2.25, 0.56, 4.50),
    "qwen4-35b-a3b-uncensored": (0.12, 0.03, 0.60),
    "gemma-4-uncensored": (0.16, 0.04, 0.50),
}


@dataclass(frozen=True)
class CostBreakdown:
    cost_usd: float
    estimated_equivalent_usd: float
    cost_source: str  # "reported" | "estimated_api" | "estimated_subscription" | "unknown"
    billing_type: str  # "subscription" | "api"
    applied_rates: dict[str, Any] | None = None

    def snapshot_json(self) -> str:
        if not self.applied_rates:
            return ""
        return json.dumps(self.applied_rates, ensure_ascii=False, separators=(",", ":"))


LUTHEOS_CONTRACT_MODELS: frozenset[str] = frozenset(
    {
        "deepseek-v4.1-flash-abliterated",
        "deepseek-v4.1-flash",
        "qwen4-35b-abliterated",
        "glm-5.3-flash-abliterated",
        "glm-5.3-flash",
        "glm-5.3-abliterated",
        "kimi-k3.1-pro-abliterated",
    }
)

OPENUNCENSORED_CONTRACT_MODELS: frozenset[str] = frozenset(
    {
        "deepseek-v4.1-flash-1214-uncensored",
        "deepseek-v4.1-flash-1214-uncensored-thinking",
        "deepseek-v4.1-flash-1017-uncensored",
        "deepseek-v4.1-flash-uncensored",
        "abliterated-large-flash",
        "abliterated-large-v2",
        "glm-5.3-uncensored",
        "kimi-k3.1-pro-uncensored",
        "qwen4-35b-a3b-uncensored",
        "gemma-4-uncensored",
    }
)

ISOLATED_CONTRACT_MODELS: frozenset[str] = LUTHEOS_CONTRACT_MODELS | OPENUNCENSORED_CONTRACT_MODELS


def _lookup_fallback_rate(
    model: str,
    *,
    provider_id: str = "",
    custom_pricing: dict[str, Any] | None = None,
) -> tuple[tuple[float, float, float] | None, str]:
    if not model:
        return None, ""
    pid = (provider_id or "").strip().lower()
    norm = model.strip().lower()
    if custom_pricing:
        scoped_key = f"{pid}:{norm}" if pid else ""
        for candidate_key in (scoped_key, norm):
            if not candidate_key:
                continue
            for k, v in custom_pricing.items():
                if k.strip().lower() == candidate_key and isinstance(v, dict):
                    in_r = float(v.get("input", 0.0))
                    return (
                        (
                            in_r,
                            float(v.get("cached_input", in_r * 0.25)),
                            float(v.get("output", 0.0)),
                        ),
                        "custom_roster",
                    )

    # Strict commercial-route isolation for third-party contractual endpoints (no cross-marketplace fallback)
    is_lutheos = pid == "lutheos" or (pid == "opencode" and norm.startswith("lutheos/"))
    is_openuncensored = pid == "openuncensored" or (pid == "opencode" and norm.startswith("openuncensored/"))
    clean_contract_id = norm.split("/", 1)[1] if (pid == "opencode" and "/" in norm) else norm
    dateless_contract_id = re.sub(r"-\d{4}(?=-(?:uncensored|abliterated)(?:-|$))", "", clean_contract_id)

    if is_lutheos or (not pid and "-abliterated" in clean_contract_id):
        for cid in (clean_contract_id, dateless_contract_id):
            if cid in LUTHEOS_CONTRACT_MODELS:
                return DEFAULT_MODEL_PRICING_PER_MTOK[cid], "builtin_fallback"
        return None, ""

    if is_openuncensored or (not pid and "-uncensored" in clean_contract_id):
        for cid in (clean_contract_id, dateless_contract_id):
            if cid in OPENUNCENSORED_CONTRACT_MODELS:
                return DEFAULT_MODEL_PRICING_PER_MTOK[cid], "builtin_fallback"
        return None, ""

    # First-party & OpenRouter routes: match exact normalized ID or resolved canonical identity (never arbitrary substrings like "opus" in "octopus")
    stripped_mod = norm.removesuffix(":batch").removesuffix(":free").removesuffix(":tee")
    if stripped_mod in DEFAULT_MODEL_PRICING_PER_MTOK and stripped_mod not in ISOLATED_CONTRACT_MODELS:
        return DEFAULT_MODEL_PRICING_PER_MTOK[stripped_mod], "builtin_fallback"

    ident = resolve_model_identity(pid, model)
    if ident.identity_confidence != "unresolved" and not ident.has_modified_weights:
        norm_can = normalize_version_key(ident.canonical_id)
        tail_can = norm_can.split("/", 1)[1] if "/" in norm_can else norm_can
        for cand in (norm_can, tail_can):
            if cand in DEFAULT_MODEL_PRICING_PER_MTOK and cand not in ISOLATED_CONTRACT_MODELS:
                return DEFAULT_MODEL_PRICING_PER_MTOK[cand], "builtin_fallback"

    return None, ""


def resolve_effective_rates(
    model: str,
    *,
    provider_id: str = "",
    custom_pricing: dict[str, Any] | None = None,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return `{input, cache_read, output, source}` following strict commercial-route precedence."""
    if not model:
        return None
    # 1. Explicit user custom_pricing_per_mtok always wins
    if custom_pricing:
        custom_rate, csrc = _lookup_fallback_rate(model, provider_id=provider_id, custom_pricing=custom_pricing)
        if custom_rate is not None and csrc == "custom_roster":
            return {
                "input": custom_rate[0],
                "cache_read": custom_rate[1],
                "output": custom_rate[2],
                "source": "custom_roster",
            }

    # 2. Live 24h catalog (OpenRouter exact route or models.dev canonical vendor route)
    cat = catalog if catalog is not None else load_cached_catalog()
    info = lookup_catalog_intelligence(provider_id, model, catalog=cat)
    live_p = info.get("pricing")
    if isinstance(live_p, dict) and live_p.get("input") is not None and live_p.get("output") is not None:
        in_r = float(live_p["input"])
        out_r = float(live_p["output"])
        # Preserve conservative fallback cache rate only from same family baseline if live source omitted cache_read
        cache_r = live_p.get("cache_read")
        if cache_r is None:
            fb_rate, _ = _lookup_fallback_rate(model, provider_id=provider_id)
            cache_r = fb_rate[1] if fb_rate is not None else round(in_r * 0.25, 6)
        return {
            "input": in_r,
            "cache_read": float(cache_r),
            "output": out_r,
            "source": str(info.get("pricing_source") or "catalog"),
        }

    # 3. Verified December 2026 builtin fallback table
    fb_rate, fb_src = _lookup_fallback_rate(model, provider_id=provider_id)
    if fb_rate is not None:
        return {
            "input": fb_rate[0],
            "cache_read": fb_rate[1],
            "output": fb_rate[2],
            "source": fb_src,
        }
    return None


def compute_cost(
    *,
    model: str,
    billing_type: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    reported_cost_usd: float | None = None,
    custom_pricing: dict[str, Any] | None = None,
    provider_id: str = "",
    catalog: dict[str, Any] | None = None,
) -> CostBreakdown:
    """Compute reported/estimated API costs and transparent subscription-equivalent usage cost."""
    in_tok = max(0, int(input_tokens or 0))
    out_tok = max(0, int(output_tokens or 0))
    raw_cache = max(0, int(cached_tokens or 0))
    if raw_cache > in_tok:
        billable_in = in_tok
        cache_tok = raw_cache
    else:
        cache_tok = raw_cache
        billable_in = max(0, in_tok - cache_tok)

    eff_rates = resolve_effective_rates(
        model,
        provider_id=provider_id,
        custom_pricing=custom_pricing,
        catalog=catalog,
    )
    est_usd = 0.0
    if eff_rates is not None and (billable_in > 0 or cache_tok > 0 or out_tok > 0):
        in_rate = float(eff_rates["input"])
        cache_rate = float(eff_rates["cache_read"])
        out_rate = float(eff_rates["output"])
        est_usd = round(
            (billable_in * in_rate + cache_tok * cache_rate + out_tok * out_rate) / 1_000_000.0,
            6,
        )

    if billing_type == "api":
        if reported_cost_usd is not None and reported_cost_usd >= 0:
            real_usd = round(float(reported_cost_usd), 6)
            return CostBreakdown(
                cost_usd=real_usd,
                estimated_equivalent_usd=real_usd,
                cost_source="reported",
                billing_type="api",
                applied_rates=eff_rates,
            )
        if est_usd > 0:
            return CostBreakdown(
                cost_usd=est_usd,
                estimated_equivalent_usd=est_usd,
                cost_source="estimated_api",
                billing_type="api",
                applied_rates=eff_rates,
            )
        return CostBreakdown(
            cost_usd=0.0,
            estimated_equivalent_usd=0.0,
            cost_source="unknown",
            billing_type="api",
            applied_rates=eff_rates,
        )

    eq_usd = (
        round(float(reported_cost_usd), 6)
        if reported_cost_usd is not None and reported_cost_usd > 0
        else est_usd
    )
    source = (
        "reported"
        if reported_cost_usd is not None and reported_cost_usd > 0
        else ("estimated_subscription" if eq_usd > 0 else "unknown")
    )
    return CostBreakdown(
        cost_usd=0.0,
        estimated_equivalent_usd=eq_usd,
        cost_source=source,
        billing_type="subscription",
        applied_rates=eff_rates,
    )
