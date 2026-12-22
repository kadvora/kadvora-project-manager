"""Deterministic model identity, variant preservation, task-tier classification, and local Codex capability discovery."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

AGY_EFFORT_SUFFIX_RE = re.compile(r"-(none|low|medium|high|xhigh|max)$")

CODEX_ALLOWED_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh")

VARIANT_MODIFIERS: tuple[str, ...] = (
    "abliterated",
    "uncensored",
    "unshackled",
    "thinking",
    "free",
    "batch",
    "tee",
)

# Explicit, versioned canonical aliases for CLI-specific short names and suffixed slugs.
# Never maps across major/minor model versions (e.g. Claude 5.5 stays 5.5, never mapped to 5.6).
EXPLICIT_CANONICAL_MAP: dict[str, str] = {
    # Antigravity (agy) short aliases & base IDs
    "carbon": "google/gemini-4-carbon",
    "gemini-4-carbon": "google/gemini-4-carbon",
    "neon": "google/gemini-4-neon",
    "gemini-4-neon": "google/gemini-4-neon",
    "hydrogen": "google/gemini-4-hydrogen",
    "gemini-4-hydrogen": "google/gemini-4-hydrogen",
    "helium": "google/gemini-helium",
    "gemini-helium": "google/gemini-helium",
    "gemini-pro-orchestrator": "google/gemini-pro-orchestrator",
    "gemini-pro-orchestrator-neon": "google/gemini-pro-orchestrator-neon",
    "gemini-pro-orchestrator-argon": "google/gemini-pro-orchestrator-argon",
    "claude-opus-5-5": "anthropic/claude-opus-5.5",
    "claude-opus-5.5": "anthropic/claude-opus-5.5",
    "claude-opus-5-6": "anthropic/claude-opus-5.6",
    "claude-opus-5.6": "anthropic/claude-opus-5.6",
    "claude-sonnet-5-5": "anthropic/claude-sonnet-5.5",
    "claude-sonnet-5.5": "anthropic/claude-sonnet-5.5",
    "claude-sonnet-5-6": "anthropic/claude-sonnet-5.6",
    "claude-sonnet-5.6": "anthropic/claude-sonnet-5.6",
    "claude-haiku-5-5": "anthropic/claude-haiku-5.5",
    "claude-haiku-5.5": "anthropic/claude-haiku-5.5",
    # Claude Code CLI short aliases (map to conservative 5.5 family baselines unless versioned)
    "opus": "anthropic/claude-opus-5.5",
    "sonnet": "anthropic/claude-sonnet-5.5",
    "haiku": "anthropic/claude-haiku-5.5",
    # OpenAI Codex slugs
    "gpt-6.3-astra": "openai/gpt-6.3-astra",
    "gpt-6.2-astra": "openai/gpt-6.2-astra",
    "gpt-6.2-sol": "openai/gpt-6.2-sol",
    "gpt-6-luna": "openai/gpt-6-luna",
    "gpt-5.6-luna": "openai/gpt-5.6-luna",
    # Common open-weights slugs
    "deepseek-v4.1-flash-1214": "deepseek/deepseek-v4.1-flash-1214",
    "deepseek-v4.1-flash": "deepseek/deepseek-v4.1-flash",
    "deepseek-v4-pro": "deepseek/deepseek-v4-pro",
}


@dataclass(frozen=True)
class ResolvedModelIdentity:
    provider_id: str
    execution_id: str
    canonical_id: str
    family: str  # "gemini" | "openai" | "anthropic" | "open_weights" | "unknown"
    fixed_effort: str | None
    variant_tags: tuple[str, ...]
    identity_confidence: str  # "exact" | "canonical" | "unresolved"
    task_tier: str  # "architecture_deep" | "coding_standard" | "mechanical_light"

    @property
    def has_modified_weights(self) -> bool:
        """True for abliterated/uncensored fine-tunes that must NOT inherit stock AA benchmark scores."""
        return any(t in {"abliterated", "uncensored", "unshackled"} for t in self.variant_tags)


def _extract_variant_tags(low: str) -> tuple[str, ...]:
    tags: list[str] = []
    for mod in VARIANT_MODIFIERS:
        if (
            f"-{mod}" in low
            or f":{mod}" in low
            or low.startswith(f"{mod}-")
            or f"/{mod}-" in low
        ):
            tags.append(mod)
    return tuple(tags)


def classify_family_from_canonical(provider_id: str, canonical_or_raw: str) -> str:
    pid = (provider_id or "").strip().lower()
    low = (canonical_or_raw or "").strip().lower().removesuffix(":batch")
    vendor = low.split("/", 1)[0] if "/" in low else ""
    tail = low.split("/", 1)[1] if "/" in low else low
    if "/" in tail:
        sub_vendor, sub_tail = tail.split("/", 1)
        if sub_vendor in {
            "google",
            "openai",
            "anthropic",
            "deepseek",
            "qwen",
            "z-ai",
            "moonshotai",
            "meta-llama",
            "mistralai",
        }:
            vendor, tail = sub_vendor, sub_tail

    if low:
        if vendor == "google" or tail.startswith(("gemini", "gemma")):
            return "gemini"
        if vendor == "openai" or tail.startswith(("gpt-", "gpt4", "gpt5", "gpt6", "o1", "o3", "o4", "codex")):
            return "openai"
        if vendor == "anthropic" or tail.startswith("claude") or tail in {"opus", "sonnet", "haiku"}:
            return "anthropic"
        if vendor in {"deepseek", "qwen", "z-ai", "moonshotai", "meta-llama", "mistralai"} or tail.startswith(
            ("deepseek", "qwen", "glm", "kimi", "llama", "mistral", "abliterated", "yi-", "hermes", "ergo")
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


_LIGHT_TIER_TOKEN_RE = re.compile(
    r"(?:^|[-_/.])(luna|haiku|hydrogen|helium|mini|nano)(?:$|[-_/.0-9])"
)
_DEEP_TIER_TOKEN_RE = re.compile(
    r"(?:^|[-_/.])(carbon|opus|astra)(?:$|[-_/.0-9])"
)

# Bare short aliases that are only valid without a conflicting third-party vendor prefix
_SHORT_VENDOR_ALIASES: dict[str, set[str]] = {
    "opus": {"anthropic", "claude", "agy"},
    "sonnet": {"anthropic", "claude", "agy"},
    "haiku": {"anthropic", "claude", "agy"},
    "carbon": {"google", "agy"},
    "neon": {"google", "agy"},
    "hydrogen": {"google", "agy"},
    "helium": {"google", "agy"},
}


def classify_task_tier(
    canonical_id: str,
    execution_id: str,
    fixed_effort: str | None = None,
    effective_effort: str | None = None,
) -> str:
    """Classify a model execution ID into `architecture_deep`, `coding_standard`, or `mechanical_light`."""
    low_exec = (execution_id or "").strip().lower()
    low_can = (canonical_id or "").strip().lower()
    tail = low_can.split("/", 1)[1] if "/" in low_can else low_can
    eff = ((effective_effort or fixed_effort) or "").strip().lower() or None

    # Lightweight / mechanical tier: fast, low-cost executors for bounded mechanical work.
    # Use token boundaries so "mini" never false-matches inside "gemini-*".
    if (
        _LIGHT_TIER_TOKEN_RE.search(tail)
        or ("flash" in tail and "pro" not in tail)
        or tail.startswith(("qwen4-35b", "gemma-4"))
    ):
        return "mechanical_light"

    # Deep / architectural tier: frontier reasoning models at medium/high/xhigh effort.
    # Use token boundaries so "octopus" never false-matches "opus".
    if (
        _DEEP_TIER_TOKEN_RE.search(tail)
        or tail in {"deepseek-v4-pro", "deepseek-r1", "qwen4-max"}
        or (tail == "gemini-4-neon" and eff in {"xhigh", "max"})
    ):
        if eff == "low":
            return "coding_standard"
        return "architecture_deep"

    # Default mid/high coding tier (Neon, Sonnet, Orchestrator, Kimi Pro, GLM 5.3, etc.)
    if low_exec.endswith("-xhigh") or eff in {"xhigh", "max"}:
        return "architecture_deep"
    return "coding_standard"


def resolve_model_identity(
    provider_id: str,
    model_id: str,
    *,
    effective_effort: str | None = None,
) -> ResolvedModelIdentity:
    """Deterministically map `(provider_id, model_id)` to a canonical identity without fuzzy substring guessing."""
    pid = (provider_id or "").strip().lower()
    exec_id = (model_id or "").strip()
    low = exec_id.lower()
    variants = _extract_variant_tags(low)

    if not low:
        fam = classify_family_from_canonical(pid, "")
        return ResolvedModelIdentity(
            provider_id=pid,
            execution_id="",
            canonical_id="",
            family=fam,
            fixed_effort=None,
            variant_tags=(),
            identity_confidence="unresolved",
            task_tier="coding_standard",
        )

    fixed_effort: str | None = None
    stem = low.removesuffix(":batch").removesuffix(":free").removesuffix(":tee")

    # Strip provider routing prefix on OpenCode (e.g. `lutheos/deepseek-v4.1-flash-abliterated` or `openrouter/anthropic/...`)
    if pid == "opencode" and "/" in stem:
        first_seg, rest = stem.split("/", 1)
        if first_seg in {"lutheos", "openuncensored", "openrouter", "opencode"}:
            stem = rest

    # Antigravity embeds fixed effort suffixes on certain model slugs (`gemini-4-neon-high`, `claude-opus-5-5-high`)
    if pid == "agy" or (not pid and stem.startswith(("gemini-", "claude-"))):
        m = AGY_EFFORT_SUFFIX_RE.search(stem)
        if m and not stem.startswith("gemini-pro-orchestrator"):
            fixed_effort = m.group(1)
            stem = stem[: m.start()]

    confidence = "unresolved"
    canonical = ""

    if stem in EXPLICIT_CANONICAL_MAP and (
        stem not in _SHORT_VENDOR_ALIASES or pid in _SHORT_VENDOR_ALIASES[stem] or not pid
    ):
        canonical = EXPLICIT_CANONICAL_MAP[stem]
        confidence = "exact" if stem == low else "canonical"
    elif "/" in stem:
        vendor, model_part = stem.split("/", 1)
        norm_vendor = "z-ai" if vendor == "zhipu" else vendor
        allowed_short = _SHORT_VENDOR_ALIASES.get(model_part)
        if model_part in EXPLICIT_CANONICAL_MAP and (
            allowed_short is None or norm_vendor in allowed_short
        ):
            mapped = EXPLICIT_CANONICAL_MAP[model_part]
            mapped_vendor = mapped.split("/", 1)[0]
            if norm_vendor in {mapped_vendor, "openrouter", "opencode"}:
                canonical = mapped
                confidence = "canonical"
        elif norm_vendor in {
            "openai",
            "google",
            "anthropic",
            "deepseek",
            "qwen",
            "z-ai",
            "moonshotai",
            "meta-llama",
            "mistralai",
        }:
            canonical = f"{norm_vendor}/{model_part}"
            confidence = "exact"
    else:
        # Preserve exact custom/abliterated model identity scoped to its commercial provider
        if any(v in {"abliterated", "uncensored", "unshackled"} for v in variants):
            canonical = f"{pid}/{stem}" if pid else stem
            confidence = "exact"

    if not canonical:
        canonical = f"{pid}/{stem}" if pid and "/" not in stem else stem
        confidence = "unresolved"

    family = (
        "unknown"
        if confidence == "unresolved" and "/" in stem
        else classify_family_from_canonical(pid, canonical)
    )
    tier = classify_task_tier(
        canonical,
        exec_id,
        fixed_effort=fixed_effort,
        effective_effort=effective_effort,
    )

    return ResolvedModelIdentity(
        provider_id=pid,
        execution_id=exec_id,
        canonical_id=canonical,
        family=family,
        fixed_effort=fixed_effort,
        variant_tags=variants,
        identity_confidence=confidence,
        task_tier=tier,
    )


_CODEX_CACHE_MEMO: tuple[float, dict[str, dict[str, Any]]] | None = None


def read_codex_local_model_capabilities(codex_home: Path | None = None) -> dict[str, dict[str, Any]]:
    """Read `supported_reasoning_levels` and context metadata from `~/.codex/models_cache.json` safely."""
    global _CODEX_CACHE_MEMO
    base = codex_home or (Path.home() / ".codex")
    cache_file = base / "models_cache.json"
    try:
        st = cache_file.stat()
    except OSError:
        return {}

    if codex_home is None and _CODEX_CACHE_MEMO is not None and _CODEX_CACHE_MEMO[0] == st.st_mtime:
        return _CODEX_CACHE_MEMO[1]

    parsed_map: dict[str, dict[str, Any]] = {}
    try:
        raw = json.loads(cache_file.read_text(encoding="utf-8"))
        models = raw.get("models") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        for item in models or []:
            if not isinstance(item, dict):
                continue
            slug = str(item.get("slug") or item.get("id") or "").strip().lower()
            if not slug:
                continue
            raw_levels = item.get("supported_reasoning_levels") or []
            levels: list[str] = []
            for lv in raw_levels:
                val = str(lv.get("effort") if isinstance(lv, dict) else lv).strip().lower()
                if val in CODEX_ALLOWED_EFFORTS and val not in levels:
                    levels.append(val)
            parsed_map[slug] = {
                "supported_efforts": levels or list(CODEX_ALLOWED_EFFORTS),
                "default_effort": str(item.get("default_reasoning_level") or "medium").strip().lower(),
                "context_window": item.get("context_window"),
                "max_context_window": item.get("max_context_window"),
            }
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return {}

    if codex_home is None:
        _CODEX_CACHE_MEMO = (st.st_mtime, parsed_map)
    return parsed_map
