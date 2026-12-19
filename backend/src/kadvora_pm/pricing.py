"""Transparent token usage and cost estimation (reported and estimated API costs vs subscription equivalent)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Reference USD pricing per 1,000,000 tokens: (input, cached_input, output).
# Used ONLY as transparent fallback when a CLI/API does not report exact USD cost.
DEFAULT_MODEL_PRICING_PER_MTOK: dict[str, tuple[float, float, float]] = {
    # Gemini 4 family (reference API-equivalent rates)
    "carbon": (3.00, 0.75, 15.00),
    "gemini-4-carbon": (3.00, 0.75, 15.00),
    "neon": (1.50, 0.375, 9.00),
    "gemini-4-neon": (1.50, 0.375, 9.00),
    "hydrogen": (0.25, 0.06, 1.50),
    "gemini-4-hydrogen": (0.25, 0.06, 1.50),
    "orchestrator": (1.00, 0.25, 6.00),
    "gemini-2.5-pro": (1.25, 0.31, 10.00),
    "gemini-2.5-flash": (0.30, 0.075, 2.50),
    # OpenAI GPT-6 / Codex family
    "gpt-6.3-astra": (2.50, 0.625, 12.00),
    "gpt-6.2-sol": (1.50, 0.375, 8.00),
    "gpt-6-luna": (0.40, 0.10, 2.00),
    "gpt-5.6-sol-pro": (5.00, 1.25, 25.00),
    # Anthropic Claude 5.5 family
    "opus": (4.00, 0.40, 20.00),
    "claude-opus-5.5": (4.00, 0.40, 20.00),
    "sonnet": (2.00, 0.20, 10.00),
    "claude-sonnet-5.5": (2.00, 0.20, 10.00),
    "haiku": (0.10, 0.01, 0.50),
    "claude-haiku-5.5": (0.10, 0.01, 0.50),
    "fable": (8.00, 0.80, 40.00),
    # Popular OpenRouter / OpenCode models
    "deepseek/deepseek-v4.1-flash-1214": (0.08, 0.011, 0.32),
    "deepseek/deepseek-chat": (0.27, 0.07, 1.10),
    "deepseek/deepseek-r1": (0.55, 0.14, 2.19),
    "qwen/qwen3-coder": (0.30, 0.08, 1.20),
    "z-ai/glm-4.5": (0.40, 0.10, 1.60),
    # Lutheos & OpenUncensored reference rates (per 1M tokens)
    "deepseek-v4.1-flash-abliterated": (0.10, 0.013, 0.40),
    "deepseek-v4.1-flash": (0.08, 0.011, 0.32),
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


def _lookup_rate(
    model: str,
    custom_pricing: dict[str, Any] | None = None,
) -> tuple[float, float, float] | None:
    if not model:
        return None
    norm = model.strip().lower()
    if custom_pricing:
        for k, v in custom_pricing.items():
            if k.strip().lower() == norm and isinstance(v, dict):
                return (
                    float(v.get("input", 0.0)),
                    float(v.get("cached_input", v.get("input", 0.0) * 0.25)),
                    float(v.get("output", 0.0)),
                )
    if norm in DEFAULT_MODEL_PRICING_PER_MTOK:
        return DEFAULT_MODEL_PRICING_PER_MTOK[norm]
    # Longest-key-first substring match (never reverse `norm in key`), respecting uncensored/abliterated variants
    sorted_items = sorted(DEFAULT_MODEL_PRICING_PER_MTOK.items(), key=lambda kv: len(kv[0]), reverse=True)
    if "uncensored" in norm:
        for key, rate in sorted_items:
            if "uncensored" in key and key in norm:
                return rate
        # Variant like "deepseek-v4.1-flash-0501-uncensored": match closest uncensored family key
        base_prefix = norm.split("-uncensored", 1)[0]
        for key, rate in sorted_items:
            if "uncensored" in key and key.split("-uncensored", 1)[0] in base_prefix:
                return rate
    for key, rate in sorted_items:
        if key in norm:
            return rate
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
) -> CostBreakdown:
    """Compute reported and estimated API costs and/or transparent subscription-equivalent usage cost."""
    in_tok = max(0, int(input_tokens or 0))
    out_tok = max(0, int(output_tokens or 0))
    raw_cache = max(0, int(cached_tokens or 0))
    if raw_cache > in_tok:
        # Legacy / unnormalized payloads where input_tokens only held uncached tokens
        billable_in = in_tok
        cache_tok = raw_cache
    else:
        cache_tok = raw_cache
        billable_in = max(0, in_tok - cache_tok)

    rate = _lookup_rate(model, custom_pricing=custom_pricing)
    est_usd = 0.0
    if rate is not None and (billable_in > 0 or cache_tok > 0 or out_tok > 0):
        in_rate, cache_rate, out_rate = rate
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
            )
        if est_usd > 0:
            return CostBreakdown(
                cost_usd=est_usd,
                estimated_equivalent_usd=est_usd,
                cost_source="estimated_api",
                billing_type="api",
            )
        return CostBreakdown(
            cost_usd=0.0,
            estimated_equivalent_usd=0.0,
            cost_source="unknown",
            billing_type="api",
        )

    # Subscription billing: direct marginal spend is $0, while equivalent value tracks real consumption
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
    )
