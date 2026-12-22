"""Deterministic multi-provider quota-pool router, role & cross-family specialist recommendations, warm-cache affinity policy, and double paid-API spend protection."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

from .catalog import (
    is_catalog_stale,
    load_cached_catalog,
    lookup_catalog_intelligence,
    sanitize_public_catalog_sources,
)
from .config import ProviderStatus, detect_providers, load_custom_pricing, load_roster
from .db import HubDB
from .model_identity import (
    CODEX_ALLOWED_EFFORTS,
    classify_task_tier,
    read_codex_local_model_capabilities,
)
from .pricing import resolve_effective_rates
from .quotas import get_all_quotas

# Factory-default retired models excluded from automatic recommendations and blocked unless overridden via guardrails.retired_models
DEFAULT_RETIRED_MODELS: frozenset[str] = frozenset(
    {
        "gpt-6.2-sol",
        "openai/gpt-6.2-sol",
        "gpt-6.2-sol:batch",
        "openai/gpt-6.2-sol:batch",
    }
)
RETIRED_MODELS = DEFAULT_RETIRED_MODELS

FACTORY_DEFAULT_MODELS: dict[str, str] = {
    "agy": "gemini-4-neon-high",
    "codex": "gpt-6.3-astra",
    "claude": "sonnet",
}

# Local Codex JSONL rate-limit telemetry older than 6 hours is treated as "unknown" rather than stale truth
CODEX_QUOTA_STALE_SECONDS = 6 * 3600
LOW_QUOTA_THRESHOLD_PCT = 15.0

AFFINITY_POLICY: dict[str, Any] = {
    "same_chat_first": True,
    "warm_cache_note": (
        "Warm prompt cache (up to 20x cheaper input reads, e.g. $0.40/M vs $8.00/M on gpt-6.3-astra) applies ONLY "
        "to the active interactive Director session or `pm resume` of an existing session — a fresh external "
        "`pm delegate` CLI process starts cold. Compare total expected cost (input + output + rework risk)."
    ),
    "stay_in_director_when": [
        "Single-module or coupled file edits where the active Director performs comparably (near-tie / preserves real warm session cache and avoids cold-start latency).",
        "Read-only codebase exploration, bug triage, or test inspection (use native in-chat subagents on the same subscription).",
    ],
    "cross_provider_when": [
        "Parallel multi-module or multi-product execution in isolated Git worktrees (distributes load across separate subscriptions simultaneously).",
        "Active Director's quota pool is low (<=15%) or exhausted (0%).",
        "Bounded mechanical batch work (`mechanical_light`, e.g. i18n translations, mechanical renames, structured docs) where a lightweight executor like `gpt-6-luna` ($0.10/$0.50) or `haiku` ($0.10/$0.50) saves 20x-80x reference cost under a verified contract.",
        "Independent code or security review (--isolation readonly), requiring a different model family to avoid same-model blind spots.",
    ],
}


def _expand_retired_entry(raw_id: str) -> set[str]:
    low = raw_id.strip().lower()
    if not low:
        return set()
    base = low.removesuffix(":batch")
    out = {low, base, f"{base}:batch"}
    if "/" not in base:
        out.add(f"openai/{base}")
        out.add(f"openai/{base}:batch")
    return out


def get_retired_models(roster: dict[str, Any] | None = None) -> frozenset[str]:
    """Return expanded lowercase set of retired model IDs; honors explicit `guardrails.retired_models: []`."""
    guardrails = (roster or {}).get("guardrails")
    if isinstance(guardrails, dict) and "retired_models" in guardrails:
        configured = guardrails.get("retired_models")
        if isinstance(configured, list):
            expanded: set[str] = set()
            for item in configured:
                if isinstance(item, str) and item.strip():
                    expanded.update(_expand_retired_entry(item))
            return frozenset(expanded)
    return DEFAULT_RETIRED_MODELS


def is_retired_model(model: str | None, *, roster: dict[str, Any] | None = None) -> bool:
    if not model:
        return False
    return model.strip().lower() in get_retired_models(roster)


def classify_agy_pool_key(model: str | None) -> str:
    """Map an Antigravity (`agy`) model ID to its underlying subscription quota pool (`gemini` vs `third_party`)."""
    low = (model or "").strip().lower()
    if not low:
        return "gemini"
    if (
        low.startswith(("claude", "gpt", "o1", "o3", "o4", "anthropic/", "openai/"))
        or low in {"opus", "sonnet", "haiku", "fable"}
    ):
        return "third_party"
    return "gemini"


def classify_model_family(provider_id: str | None, model: str | None) -> str:
    """Classify `(provider_id, model)` into `gemini`, `openai`, `anthropic`, `open_weights`, or `unknown`.

    Prioritizes the actual model identity over the hosting provider so aggregators/multi-model CLIs
    (`agy`, `openrouter`, `opencode`, custom APIs) never misclassify cross-family reviews.
    """
    pid = (provider_id or "").strip().lower()
    low = (model or "").strip().lower().removesuffix(":batch")
    vendor = low.split("/", 1)[0] if "/" in low else ""
    tail = low.split("/", 1)[1] if "/" in low else low
    # Handle nested aggregator prefixes such as openrouter/anthropic/claude-...
    if "/" in tail:
        sub_vendor, sub_tail = tail.split("/", 1)
        if sub_vendor in {"google", "openai", "anthropic", "deepseek", "qwen", "z-ai", "moonshotai", "meta-llama", "mistralai"}:
            vendor, tail = sub_vendor, sub_tail

    if low:
        if vendor == "google" or tail.startswith(("gemini", "gemma")):
            return "gemini"
        if vendor == "openai" or tail.startswith(("gpt-", "gpt4", "gpt5", "gpt6", "o1", "o3", "o4", "codex")):
            return "openai"
        if vendor == "anthropic" or tail.startswith("claude") or tail in {"opus", "sonnet", "haiku"}:
            return "anthropic"
        if vendor in {"deepseek", "qwen", "z-ai", "moonshotai", "meta-llama", "mistralai"} or tail.startswith(
            ("deepseek", "qwen", "glm", "kimi", "llama", "mistral", "abliterated", "yi-")
        ):
            return "open_weights"
        if pid == "codex":
            return "openai"
        if pid == "claude":
            return "anthropic"
        return "unknown"

    if pid == "agy":
        return "gemini"
    if pid == "codex":
        return "openai"
    if pid == "claude":
        return "anthropic"
    return "unknown"


def _evaluate_group_buckets(buckets: list[dict[str, Any]]) -> tuple[str, float | None, str | None]:
    """Return `(status, min_remaining_pct, earliest_exhausted_or_min_reset_time)` across all windows in a pool."""
    pcts: list[tuple[float, str | None]] = []
    for b in buckets:
        if not isinstance(b, dict):
            continue
        rem = b.get("remaining_pct")
        if isinstance(rem, (int, float)):
            pcts.append((float(rem), b.get("reset_time")))
    if not pcts:
        return "unknown", None, None
    min_pct, reset_at = min(pcts, key=lambda item: item[0])
    if min_pct <= 0.0:
        return "exhausted", 0.0, reset_at
    if min_pct <= LOW_QUOTA_THRESHOLD_PCT:
        return "low", round(min_pct, 1), reset_at
    return "available", round(min_pct, 1), reset_at


def extract_provider_pools(quotas_snapshot: dict[str, Any] | None) -> dict[str, dict[str, dict[str, Any]]]:
    """Normalize `get_all_quotas()` into `{provider_id: {pool_key: {status, min_remaining_pct, reset_time, label}}}`."""
    pools_by_provider: dict[str, dict[str, dict[str, Any]]] = {}
    if not isinstance(quotas_snapshot, dict):
        return pools_by_provider

    now_utc = datetime.now(UTC)
    for card in quotas_snapshot.get("providers") or []:
        if not isinstance(card, dict):
            continue
        pid = str(card.get("provider") or "").strip().lower()
        status = str(card.get("status") or "")
        if pid == "agy":
            agy_pools: dict[str, dict[str, Any]] = {}
            if status == "live":
                for grp in card.get("groups") or []:
                    if not isinstance(grp, dict):
                        continue
                    gname = str(grp.get("name") or "")
                    glow = gname.lower()
                    pkey = (
                        "third_party"
                        if ("claude" in glow or "gpt" in glow or "third" in glow)
                        else "gemini"
                    )
                    pstatus, min_pct, reset_at = _evaluate_group_buckets(grp.get("buckets") or [])
                    agy_pools[pkey] = {
                        "pool": pkey,
                        "label": gname or pkey,
                        "status": pstatus,
                        "min_remaining_pct": min_pct,
                        "reset_time": reset_at,
                    }
            if "gemini" not in agy_pools:
                agy_pools["gemini"] = {
                    "pool": "gemini",
                    "label": "Gemini Models",
                    "status": "unknown",
                    "min_remaining_pct": None,
                    "reset_time": None,
                }
            if "third_party" not in agy_pools:
                agy_pools["third_party"] = {
                    "pool": "third_party",
                    "label": "Claude and GPT models",
                    "status": "unknown",
                    "min_remaining_pct": None,
                    "reset_time": None,
                }
            pools_by_provider["agy"] = agy_pools

        elif pid == "codex":
            codex_pool: dict[str, Any] = {
                "pool": "subscription",
                "label": "Codex Subscription",
                "status": "unknown",
                "min_remaining_pct": None,
                "reset_time": None,
            }
            if status == "live":
                is_stale = False
                updated_raw = card.get("updated_at")
                if isinstance(updated_raw, str) and updated_raw.strip():
                    try:
                        dt = datetime.fromisoformat(updated_raw.replace("Z", "+00:00"))
                        if (now_utc - dt).total_seconds() > CODEX_QUOTA_STALE_SECONDS:
                            is_stale = True
                    except ValueError:
                        pass
                if not is_stale:
                    groups = card.get("groups") or []
                    buckets = groups[0].get("buckets") if (groups and isinstance(groups[0], dict)) else []
                    pstatus, min_pct, reset_at = _evaluate_group_buckets(buckets or [])
                    codex_pool.update(
                        {
                            "status": pstatus,
                            "min_remaining_pct": min_pct,
                            "reset_time": reset_at,
                        }
                    )
            pools_by_provider["codex"] = {"subscription": codex_pool}

        elif pid == "claude":
            claude_pool: dict[str, Any] = {
                "pool": "subscription",
                "label": "Claude Subscription",
                "status": "unknown",
                "min_remaining_pct": None,
                "reset_time": None,
            }
            if status == "live":
                groups = card.get("groups") or []
                buckets = groups[0].get("buckets") if (groups and isinstance(groups[0], dict)) else []
                pstatus, min_pct, reset_at = _evaluate_group_buckets(buckets or [])
                claude_pool.update(
                    {
                        "status": pstatus,
                        "min_remaining_pct": min_pct,
                        "reset_time": reset_at,
                    }
                )
            pools_by_provider["claude"] = {"subscription": claude_pool}

        elif isinstance(card.get("balance"), dict):
            bal = card["balance"]
            acct_rem = bal.get("account_remaining_usd")
            lim_rem = bal.get("limit_remaining_usd")
            exhausted = (
                (isinstance(acct_rem, (int, float)) and float(acct_rem) <= 0.0)
                or (isinstance(lim_rem, (int, float)) and float(lim_rem) <= 0.0)
            )
            pools_by_provider[pid] = {
                "api_credits": {
                    "pool": "api_credits",
                    "label": f"{card.get('display_name') or pid} Credits",
                    "status": "exhausted" if exhausted else ("available" if status == "live" else "unknown"),
                    "remaining_usd": acct_rem if acct_rem is not None else lim_rem,
                }
            }

    return pools_by_provider


def get_paid_api_protection_state(
    *,
    roster: dict[str, Any] | None = None,
    db: HubDB | None = None,
) -> dict[str, Any]:
    """Compute the double paid-API protection status (default OFF toggle + daily USD hard cap)."""
    cfg = roster if roster is not None else load_roster()
    guardrails = cfg.get("guardrails") or {}
    enabled = bool(guardrails.get("allow_paid_api_delegation", False))
    raw_cap = guardrails.get("max_daily_paid_api_usd", 2.0)
    try:
        max_daily_usd = round(max(0.0, float(raw_cap)), 4)
    except (TypeError, ValueError):
        max_daily_usd = 2.0

    hub_db = db or HubDB()
    spent_today = hub_db.get_paid_api_spend_today_usd()
    remaining_today = round(max(0.0, max_daily_usd - spent_today), 4)
    cap_reached = max_daily_usd <= 0.0 or spent_today >= max_daily_usd

    return {
        "allow_paid_api_delegation": enabled,
        "max_daily_paid_api_usd": max_daily_usd,
        "spent_today_usd": round(spent_today, 4),
        "remaining_today_usd": remaining_today,
        "daily_cap_reached": cap_reached,
        "effective_allowed": enabled and not cap_reached,
    }


def _candidate_pool_status(provider_id: str, model: str, prov_pools: dict[str, dict[str, Any]]) -> str:
    pid = provider_id.lower()
    if pid == "agy":
        pkey = classify_agy_pool_key(model)
        return str(prov_pools.get(pkey, {}).get("status") or "unknown")
    if pid in {"codex", "claude"}:
        return str(prov_pools.get("subscription", {}).get("status") or "unknown")
    if "api_credits" in prov_pools:
        return str(prov_pools.get("api_credits", {}).get("status") or "unknown")
    return "unknown"


def _pick_first_preferred(
    eligible_models: list[str],
    preferences: tuple[str, ...],
    fallback_default: str = "",
    *,
    roster: dict[str, Any] | None = None,
) -> str:
    lower_map = {m.lower(): m for m in eligible_models}
    for pref in preferences:
        if pref.lower() in lower_map:
            return lower_map[pref.lower()]
    for pref in preferences:
        for m in eligible_models:
            if pref.lower() in m.lower():
                return m
    if fallback_default and fallback_default in eligible_models and not is_retired_model(fallback_default, roster=roster):
        return fallback_default
    return eligible_models[0] if eligible_models else ""


def _select_provider_model(
    *,
    provider_id: str,
    default_model: str,
    eligible_models: list[str],
    prov_pools: dict[str, dict[str, Any]],
    preferences: tuple[str, ...],
    honor_default_first: bool = True,
    roster: dict[str, Any] | None = None,
) -> str:
    """Select the best eligible model for a provider, preferring non-low pools and honoring user's `default_model`."""
    if not eligible_models:
        return ""
    healthy_models = [
        m for m in eligible_models if _candidate_pool_status(provider_id, m, prov_pools) != "low"
    ]
    pool = healthy_models or eligible_models
    clean_default = (default_model or "").strip()
    if honor_default_first and clean_default and clean_default in pool:
        return clean_default
    chosen = _pick_first_preferred(pool, preferences, clean_default, roster=roster)
    return chosen or pool[0]


def _pick_by_order(
    candidates_by_id: dict[str, dict[str, Any]],
    preferred_ids: tuple[str, ...],
) -> dict[str, str] | None:
    """Pick the top candidate preferring non-low quota pools first, then role preference order."""
    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pid in preferred_ids:
        if pid in candidates_by_id:
            ordered.append(candidates_by_id[pid])
            seen.add(pid)
    for pid, cand in candidates_by_id.items():
        if pid not in seen:
            ordered.append(cand)
    if not ordered:
        return None
    non_low = [c for c in ordered if c.get("quota_status") != "low"]
    winner = (non_low or ordered)[0]
    return {"provider": winner["provider"], "model": winner["model"]}


def _pick_cross_family_reviewer(
    *,
    source_family: str,
    source_provider: str,
    review_candidates: list[dict[str, Any]],
    preferred_providers: tuple[str, ...],
) -> dict[str, str] | None:
    """Select an independent reviewer, preferring a distinct known model family and non-low quota pool."""
    if not review_candidates:
        return None
    order_rank = {pid: idx for idx, pid in enumerate(preferred_providers)}

    def _sort_key(cand: dict[str, Any]) -> tuple[int, int, int, int, int]:
        fam = str(cand.get("family") or "unknown")
        is_known_cross = (
            source_family != "unknown"
            and fam != "unknown"
            and fam != source_family
        )
        is_diff_provider = cand["provider"] != source_provider
        is_low = cand.get("quota_status") == "low"
        is_alt = bool(cand.get("is_alt_model", False))
        # Prefer CLI reviewers before HTTP-only APIs unless CLI is same-family
        kind_rank = 0 if cand.get("kind") == "cli" else 1
        pref_rank = order_rank.get(cand["provider"], 50 + kind_rank)
        return (
            0 if is_known_cross else (1 if is_diff_provider else 2),
            1 if is_low else 0,
            1 if is_alt else 0,
            kind_rank,
            pref_rank,
        )

    ranked = sorted(review_candidates, key=_sort_key)
    best = ranked[0]
    return {"provider": best["provider"], "model": best["model"]}


def build_routing_snapshot(
    *,
    roster: dict[str, Any] | None = None,
    providers: list[ProviderStatus] | None = None,
    quotas_snapshot: dict[str, Any] | None = None,
    db: HubDB | None = None,
) -> dict[str, Any]:
    """Build deterministic quota-aware routing view across all CLI & API providers."""
    cfg = roster if roster is not None else load_roster()
    retired_set = get_retired_models(cfg)
    prov_list = providers if providers is not None else detect_providers(roster=cfg)
    if quotas_snapshot is None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            quotas_snapshot = {"providers": []}
        else:
            quotas_snapshot = get_all_quotas()

    pools_map = extract_provider_pools(quotas_snapshot)
    hub_db = db or HubDB()
    paid_state = get_paid_api_protection_state(roster=cfg, db=hub_db)
    cat = load_cached_catalog()
    local_stats = hub_db.get_local_model_stats(days=60)
    codex_caps = read_codex_local_model_capabilities()
    eff_custom_pricing = load_custom_pricing(cfg)

    enriched_providers: list[dict[str, Any]] = []
    coding_ui_by_id: dict[str, dict[str, Any]] = {}
    coding_deep_by_id: dict[str, dict[str, Any]] = {}
    coding_fast_by_id: dict[str, dict[str, Any]] = {}
    review_candidates: list[dict[str, Any]] = []
    cross_review_pool: list[dict[str, Any]] = []
    api_review_candidates: list[dict[str, Any]] = []
    model_intelligence: list[dict[str, Any]] = []
    tier_candidates: dict[str, list[dict[str, Any]]] = {
        "architecture_deep": [],
        "coding_standard": [],
        "mechanical_light": [],
    }

    for p in prov_list:
        pdict = p.to_dict()
        pid = p.id.lower()
        prov_pools = pools_map.get(pid, {})
        raw_models = [
            m.strip()
            for m in (p.models or [])
            if isinstance(m, str) and m.strip() and m.strip().lower() not in retired_set
        ]
        clean_default = (p.default_model or "").strip()
        if clean_default and clean_default.lower() not in retired_set and clean_default not in raw_models:
            raw_models.insert(0, clean_default)

        eligible_models: list[str] = []
        blocked_models: list[dict[str, str]] = []
        provider_dispatch_eligible = bool(p.available)
        provider_block_reason = "" if p.available else (p.note or "Provider unavailable")

        if provider_dispatch_eligible and p.billing == "api":
            if not paid_state["allow_paid_api_delegation"]:
                provider_dispatch_eligible = False
                provider_block_reason = (
                    "Paid APIs disabled by default (double protection). Enable in Settings -> Guardrails "
                    "or only invoke with explicit user authorization."
                )
            elif paid_state["daily_cap_reached"]:
                provider_dispatch_eligible = False
                provider_block_reason = (
                    f"Daily paid API spend cap reached (${paid_state['spent_today_usd']:.2f} / "
                    f"${paid_state['max_daily_paid_api_usd']:.2f} USD)."
                )
            elif prov_pools.get("api_credits", {}).get("status") == "exhausted":
                provider_dispatch_eligible = False
                provider_block_reason = f"{p.display_name} credit balance is exhausted ($0.00)."

        if provider_dispatch_eligible:
            if pid == "agy":
                for m in raw_models:
                    pkey = classify_agy_pool_key(m)
                    pinfo = prov_pools.get(pkey, {})
                    if pinfo.get("status") == "exhausted":
                        blocked_models.append(
                            {
                                "model": m,
                                "pool": pkey,
                                "reason": f"Pool '{pinfo.get('label', pkey)}' is exhausted (0% remaining).",
                            }
                        )
                    else:
                        eligible_models.append(m)
                if (
                    not eligible_models
                    and prov_pools.get("gemini", {}).get("status") != "exhausted"
                    and "gemini-4-neon-high" not in retired_set
                ):
                    eligible_models.append("gemini-4-neon-high")
            else:
                sub_pool = prov_pools.get("subscription", {})
                if sub_pool.get("status") == "exhausted":
                    provider_dispatch_eligible = False
                    provider_block_reason = f"{p.display_name} subscription quota is exhausted (0% remaining)."
                else:
                    eligible_models = list(raw_models)
                    if not eligible_models and pid == "codex" and "gpt-6.3-astra" not in retired_set:
                        eligible_models = ["gpt-6.3-astra"]
                    elif not eligible_models and pid == "claude" and "sonnet" not in retired_set:
                        eligible_models = ["sonnet"]

        if not eligible_models and provider_dispatch_eligible:
            provider_dispatch_eligible = False
            if raw_models:
                provider_block_reason = "All quota pools for configured models are currently exhausted (0%)."
            else:
                provider_block_reason = (
                    f"No active models configured for {p.display_name} (set default_model or discover models in Providers)."
                )

        pdict["models"] = raw_models
        pdict["eligible_models"] = eligible_models
        pdict["blocked_models"] = blocked_models
        pdict["quota_pools"] = prov_pools
        pdict["dispatch_eligible"] = provider_dispatch_eligible
        pdict["dispatch_reason"] = provider_block_reason or "Ready"
        enriched_providers.append(pdict)

        if not (provider_dispatch_eligible and eligible_models):
            continue

        if pid == "agy":
            custom_default = bool(clean_default and clean_default != FACTORY_DEFAULT_MODELS["agy"])
            ui_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("gemini-4-neon-high", "gemini-4-neon-xhigh", "neon", "claude-sonnet-5-5-high"),
                honor_default_first=True,
                roster=cfg,
            )
            deep_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("gemini-4-carbon-high", "gemini-4-neon-xhigh", "gemini-4-neon-high", "carbon"),
                honor_default_first=custom_default,
                roster=cfg,
            )
            fast_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("gemini-4-hydrogen-high", "gemini-helium-high", "gemini-4-neon-medium", "gemini-4-neon-low"),
                honor_default_first=custom_default,
                roster=cfg,
            )
        elif pid == "claude":
            custom_default = bool(clean_default and clean_default != FACTORY_DEFAULT_MODELS["claude"])
            ui_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("sonnet", "claude-sonnet-5.5", "opus", "claude-opus-5.5", "haiku"),
                honor_default_first=True,
                roster=cfg,
            )
            deep_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("opus", "claude-opus-5.5", "sonnet", "claude-sonnet-5.5"),
                honor_default_first=custom_default,
                roster=cfg,
            )
            fast_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("haiku", "claude-haiku-5.5", "sonnet"),
                honor_default_first=custom_default,
                roster=cfg,
            )
        elif pid == "codex":
            custom_default = bool(clean_default and clean_default != FACTORY_DEFAULT_MODELS["codex"])
            ui_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("gpt-6.3-astra", "gpt-6-luna"),
                honor_default_first=True,
                roster=cfg,
            )
            deep_m = ui_m
            fast_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("gpt-6-luna", "gpt-5.6-luna", "gpt-6.3-astra"),
                honor_default_first=custom_default,
                roster=cfg,
            )
        else:
            ui_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=(),
                honor_default_first=True,
                roster=cfg,
            )
            deep_m = ui_m
            fast_m = _select_provider_model(
                provider_id=pid,
                default_model=clean_default,
                eligible_models=eligible_models,
                prov_pools=prov_pools,
                preferences=("flash", "mini", "haiku", "luna"),
                honor_default_first=False,
                roster=cfg,
            ) or ui_m

        if not ui_m:
            continue

        ui_entry = {
            "provider": pid,
            "model": ui_m,
            "kind": p.kind,
            "billing": p.billing,
            "family": classify_model_family(pid, ui_m),
            "quota_status": _candidate_pool_status(pid, ui_m, prov_pools),
        }
        deep_entry = {
            "provider": pid,
            "model": deep_m,
            "kind": p.kind,
            "billing": p.billing,
            "family": classify_model_family(pid, deep_m),
            "quota_status": _candidate_pool_status(pid, deep_m, prov_pools),
        }
        fast_entry = {
            "provider": pid,
            "model": fast_m,
            "kind": p.kind,
            "billing": p.billing,
            "family": classify_model_family(pid, fast_m),
            "quota_status": _candidate_pool_status(pid, fast_m, prov_pools),
        }

        # Only CLI drivers can edit files in isolated Git worktrees (`kind == "cli"`)
        if p.kind == "cli":
            coding_ui_by_id[pid] = ui_entry
            coding_deep_by_id[pid] = deep_entry
            coding_fast_by_id[pid] = fast_entry

        # Both CLI drivers and unlocked HTTP API drivers can run `--isolation readonly` reviews/analysis
        review_candidates.append(deep_entry)
        cross_review_pool.append(deep_entry)
        seen_families = {deep_entry["family"]}
        for alt_m in eligible_models:
            alt_fam = classify_model_family(pid, alt_m)
            if alt_fam != "unknown" and alt_fam not in seen_families:
                seen_families.add(alt_fam)
                cross_review_pool.append(
                    {
                        "provider": pid,
                        "model": alt_m,
                        "kind": p.kind,
                        "billing": p.billing,
                        "family": alt_fam,
                        "quota_status": _candidate_pool_status(pid, alt_m, prov_pools),
                        "is_alt_model": True,
                    }
                )
        if p.billing == "api":
            api_review_candidates.append(deep_entry)

        # Build full intelligence cards for all eligible models first so no tier candidate (e.g. Haiku) is ever dropped,
        # then select up to 5 representative cards per provider (guaranteeing coverage of every available tier).
        provider_cards: list[dict[str, Any]] = []
        ordered_unique: list[str] = []
        for cand_m in (deep_m, ui_m, fast_m, *eligible_models):
            if cand_m and cand_m not in ordered_unique:
                ordered_unique.append(cand_m)

        for rep_m in ordered_unique:
            cat_info = lookup_catalog_intelligence(pid, rep_m, catalog=cat)
            ident = cat_info["identity"]
            rates = resolve_effective_rates(
                rep_m, provider_id=pid, custom_pricing=eff_custom_pricing, catalog=cat
            )
            lstat = local_stats.get((pid, rep_m)) or {
                "sample_size": 0,
                "confident": False,
                "first_pass_success_rate": None,
                "median_equivalent_usd": None,
            }
            if pid == "codex":
                supp_eff = (codex_caps.get(rep_m.lower()) or {}).get("supported_efforts") or list(CODEX_ALLOWED_EFFORTS)
            elif pid == "agy":
                supp_eff = [ident.fixed_effort] if ident.fixed_effort else ["low", "medium", "high", "xhigh"]
            else:
                supp_eff = []

            q_st = _candidate_pool_status(pid, rep_m, prov_pools)
            card = {
                "provider": pid,
                "model": rep_m,
                "canonical_id": ident.canonical_id,
                "kind": p.kind,
                "billing": p.billing,
                "family": ident.family,
                "tier": ident.task_tier,
                "identity_confidence": ident.identity_confidence,
                "quota_status": q_st,
                "supported_efforts": supp_eff,
                "context_window": cat_info["context_window"],
                "pricing_per_1m": rates,
                "aa": cat_info["aa"],
                "local": lstat,
            }
            provider_cards.append(card)

            if p.kind == "cli":
                tier_candidates[ident.task_tier].append(card)
                if pid == "codex" and ident.task_tier == "architecture_deep" and "low" in supp_eff:
                    low_tier = classify_task_tier(
                        ident.canonical_id, rep_m, fixed_effort=ident.fixed_effort, effective_effort="low"
                    )
                    tier_candidates[low_tier].append(
                        {**card, "effort_hint": "low", "tier": low_tier}
                    )

        selected_cards: list[dict[str, Any]] = []
        covered_tiers: set[str] = set()
        for t_target in ("architecture_deep", "coding_standard", "mechanical_light"):
            match = next((c for c in provider_cards if c["tier"] == t_target), None)
            if match and match not in selected_cards:
                selected_cards.append(match)
                covered_tiers.add(t_target)
        for c in provider_cards:
            if len(selected_cards) >= 5:
                break
            if c not in selected_cards:
                selected_cards.append(c)
        model_intelligence.extend(selected_cards)

    agy_source_family = (
        coding_ui_by_id["agy"]["family"]
        if "agy" in coding_ui_by_id
        else "gemini"
    )
    codex_source_family = (
        coding_ui_by_id["codex"]["family"]
        if "codex" in coding_ui_by_id
        else "openai"
    )
    claude_source_family = (
        coding_ui_by_id["claude"]["family"]
        if "claude" in coding_ui_by_id
        else "anthropic"
    )

    api_order = ("openrouter", "lutheos", "openuncensored", "opencode")
    api_by_id = {c["provider"]: c for c in api_review_candidates}
    api_second_opinion = _pick_by_order(api_by_id, api_order)

    def _rank_tier_pool(tier_key: str, pool_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        def _tkey(item: dict[str, Any]) -> tuple[int, float, int]:
            is_low = 1 if item.get("quota_status") == "low" else 0
            raw_in = (item.get("pricing_per_1m") or {}).get("input")
            p_in = float(raw_in) if raw_in is not None else 99.0
            is_paid = 1 if item.get("billing") == "api" else 0
            if tier_key == "mechanical_light":
                return (is_low, p_in, is_paid)
            if tier_key == "architecture_deep":
                pref = {"codex": 0, "agy": 1, "claude": 2}.get(item["provider"], 5)
                return (is_low, float(pref), is_paid)
            pref = {"agy": 0, "codex": 1, "claude": 2}.get(item["provider"], 5)
            return (is_low, float(pref), is_paid)

        dedup: list[dict[str, Any]] = []
        seen_pm: set[tuple[str, str, str]] = set()
        for it in sorted(pool_items, key=_tkey):
            eh = str(it.get("effort_hint") or "")
            k = (it["provider"], it["model"], eh)
            if k in seen_pm:
                continue
            seen_pm.add(k)
            entry: dict[str, Any] = {
                "provider": it["provider"],
                "model": it["model"],
                "family": it["family"],
                "quota_status": it["quota_status"],
                "pricing_per_1m": it["pricing_per_1m"],
            }
            if eh:
                entry["effort"] = eh
            elif tier_key == "architecture_deep" and "high" in (it.get("supported_efforts") or []):
                entry["effort"] = "high"
            elif tier_key == "mechanical_light" and "low" in (it.get("supported_efforts") or []) and it["provider"] == "codex":
                entry["effort"] = "low"
            if it.get("aa") and it["aa"].get("coding_index") is not None:
                entry["aa_coding_index"] = it["aa"]["coding_index"]
            dedup.append(entry)
            if len(dedup) >= 3:
                break
        return dedup

    recommended_by_tier = {
        "architecture_deep": _rank_tier_pool("architecture_deep", tier_candidates["architecture_deep"]),
        "coding_standard": _rank_tier_pool("coding_standard", tier_candidates["coding_standard"]),
        "mechanical_light": _rank_tier_pool("mechanical_light", tier_candidates["mechanical_light"]),
    }

    recommendations: dict[str, Any] = {
        "frontend": _pick_by_order(coding_ui_by_id, ("agy", "claude", "codex", "opencode")),
        "backend": _pick_by_order(coding_deep_by_id, ("codex", "claude", "agy", "opencode")),
        "architecture_deep": recommended_by_tier["architecture_deep"][0] if recommended_by_tier["architecture_deep"] else None,
        "coding_standard": recommended_by_tier["coding_standard"][0] if recommended_by_tier["coding_standard"] else None,
        "mechanical_light": recommended_by_tier["mechanical_light"][0] if recommended_by_tier["mechanical_light"] else None,
        "review_for_agy_code": _pick_cross_family_reviewer(
            source_family=agy_source_family,
            source_provider="agy",
            review_candidates=cross_review_pool,
            preferred_providers=("codex", "claude", "opencode", "openrouter", "lutheos", "openuncensored", "agy"),
        ),
        "review_for_codex_code": _pick_cross_family_reviewer(
            source_family=codex_source_family,
            source_provider="codex",
            review_candidates=cross_review_pool,
            preferred_providers=("agy", "claude", "opencode", "openrouter", "lutheos", "openuncensored", "codex"),
        ),
        "review_for_claude_code": _pick_cross_family_reviewer(
            source_family=claude_source_family,
            source_provider="claude",
            review_candidates=cross_review_pool,
            preferred_providers=("codex", "agy", "opencode", "openrouter", "lutheos", "openuncensored", "claude"),
        ),
        "api_second_opinion": api_second_opinion,
        "eligible_coding_clis": [
            {
                "provider": c["provider"],
                "model": c["model"],
                "family": c["family"],
                "quota_status": c["quota_status"],
            }
            for c in coding_ui_by_id.values()
        ],
        "eligible_review_providers": [
            {
                "provider": c["provider"],
                "model": c["model"],
                "kind": c["kind"],
                "billing": c["billing"],
                "family": c["family"],
                "quota_status": c["quota_status"],
            }
            for c in review_candidates
        ],
        "fast_exploration": {
            "mechanism": "native_subagent_in_current_chat",
            "fallback_delegated": (
                {
                    "provider": recommended_by_tier["mechanical_light"][0]["provider"],
                    "model": recommended_by_tier["mechanical_light"][0]["model"],
                }
                if recommended_by_tier["mechanical_light"]
                else _pick_by_order(coding_fast_by_id, ("codex", "agy", "claude", "opencode"))
            ),
        },
    }

    catalog_status = {
        "updated_at": cat.get("updated_at"),
        "stale": is_catalog_stale(cat),
        "sources": sanitize_public_catalog_sources(cat.get("sources")),
    }

    return {
        "providers": enriched_providers,
        "paid_api_protection": paid_state,
        "recommended_by_role": recommendations,
        "recommended_by_tier": recommended_by_tier,
        "model_intelligence": model_intelligence,
        "catalog_status": catalog_status,
        "affinity_policy": AFFINITY_POLICY,
        "retired_models": sorted(retired_set),
    }


def validate_dispatch_eligibility(
    *,
    provider_id: str,
    model: str | None,
    billing_type: str,
    allow_paid_api_override: bool = False,
    roster: dict[str, Any] | None = None,
    db: HubDB | None = None,
    quotas_snapshot: dict[str, Any] | None = None,
) -> None:
    """Raise ValueError / RuntimeError with actionable guidance if model is retired, paid API is gated/capped, or quota pool is 0%."""
    pid = (provider_id or "").strip().lower()
    cfg = roster if roster is not None else load_roster()
    if is_retired_model(model, roster=cfg):
        raise ValueError(
            f"Model '{model}' is retired due to high token overhead (configured in guardrails.retired_models). "
            "Use an active model such as 'gpt-6.3-astra' instead."
        )

    if billing_type == "api":
        paid = get_paid_api_protection_state(roster=cfg, db=db)
        if not paid["allow_paid_api_delegation"] and not allow_paid_api_override:
            raise RuntimeError(
                f"Paid API provider '{pid}' is disabled by default (double spend protection). "
                "Use your active subscriptions ('agy', 'codex', or 'claude'), enable paid APIs in Settings -> Guardrails, "
                "or pass explicit user authorization (`--allow-paid-api` / `allow_paid_api=True`)."
            )
        if paid["daily_cap_reached"]:
            raise RuntimeError(
                f"Daily paid API spend cap reached (${paid['spent_today_usd']:.2f} / "
                f"${paid['max_daily_paid_api_usd']:.2f} USD). Switch to subscription providers "
                "or raise the daily cap in Settings -> Guardrails."
            )

    # Subscription & API credit 0% check (uses live snapshot outside pytest, or explicit snapshot in tests)
    snap = quotas_snapshot
    if snap is None and not os.environ.get("PYTEST_CURRENT_TEST"):
        snap = get_all_quotas()
    if snap is not None:
        pools_map = extract_provider_pools(snap)
        prov_pools = pools_map.get(pid, {})
        if pid == "agy":
            pkey = classify_agy_pool_key(model)
            pinfo = prov_pools.get(pkey, {})
            if pinfo.get("status") == "exhausted":
                alt = "gemini-4-neon-high / gemini-4-carbon-high (or codex/gpt-6.3-astra)"
                raise RuntimeError(
                    f"Quota pool '{pinfo.get('label', pkey)}' in 'agy' is exhausted (0% remaining) for model "
                    f"'{model or 'default'}'. Use an eligible pool instead: {alt}."
                )
        elif pid in {"codex", "claude"}:
            sub = prov_pools.get("subscription", {})
            if sub.get("status") == "exhausted":
                alt = "agy (gemini-4-neon-high / gemini-4-carbon-high)" if pid == "codex" else "codex (gpt-6.3-astra)"
                raise RuntimeError(
                    f"Subscription quota for '{pid}' is exhausted (0% remaining). Switch to {alt}."
                )
        elif prov_pools.get("api_credits", {}).get("status") == "exhausted":
            raise RuntimeError(f"Credit balance for '{pid}' is exhausted ($0.00). Switch to an active subscription CLI.")
