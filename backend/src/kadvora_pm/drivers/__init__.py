"""Driver registry for all supported CLI and OpenAI-compatible API providers."""

from __future__ import annotations

from typing import Any

from ..config import CLI_BINARIES, load_roster
from .agy import AgyDriver
from .base import (
    HEADLESS_WORKER_GUARDRAIL_MARKER,
    READONLY_HEADLESS_GUARDRAIL_MARKER,
    BaseDriver,
    ParsedEvent,
    RunSpec,
    apply_headless_worker_guardrail,
    apply_readonly_headless_guardrail,
)
from .claude import ClaudeDriver
from .codex import CodexDriver
from .openai_compat import OpenAICompatDriver
from .opencode import OpenCodeDriver
from .openrouter import OPENROUTER_BASE_URL, OpenRouterDriver

DRIVERS: dict[str, BaseDriver] = {
    "agy": AgyDriver(),
    "codex": CodexDriver(),
    "claude": ClaudeDriver(),
    "opencode": OpenCodeDriver(),
    "openrouter": OpenRouterDriver(),
    "lutheos": OpenAICompatDriver(
        provider_id="lutheos",
        display_name="Lutheos",
        base_url="https://lutheos.com/v1",
        api_key_env="LUTHEOS_API_KEY",
        default_model="deepseek-v4.1-flash-abliterated",
    ),
    "openuncensored": OpenAICompatDriver(
        provider_id="openuncensored",
        display_name="OpenUncensored",
        base_url="https://api.openuncensored.com/v1",
        api_key_env="OPENUNCENSORED_API_KEY",
        default_model="deepseek-v4.1-flash-1214-uncensored",
    ),
}


def _build_api_driver_from_cfg(provider_id: str, pcfg: dict[str, Any]) -> OpenAICompatDriver:
    base_url = str(pcfg.get("base_url") or "").strip()
    api_key_env = str(pcfg.get("api_key_env") or f"{provider_id.upper()}_API_KEY").strip()
    fallbacks = [str(x).strip() for x in (pcfg.get("api_key_env_fallbacks") or []) if str(x).strip()]
    display_name = str(pcfg.get("display_name") or provider_id).strip()
    default_model = str(pcfg.get("default_model") or "").strip()

    if provider_id == "openrouter":
        or_default = default_model if "default_model" in pcfg else (default_model or "deepseek/deepseek-v4.1-flash-1214")
        return OpenRouterDriver(
            base_url=base_url or OPENROUTER_BASE_URL,
            api_key_env=api_key_env or "OPENROUTER_API_KEY",
            default_model=or_default,
        )

    return OpenAICompatDriver(
        provider_id=provider_id,
        display_name=display_name,
        base_url=base_url,
        api_key_env=api_key_env,
        api_key_env_fallbacks=fallbacks,
        default_model=default_model,
    )


def get_driver(provider: str, roster: dict[str, Any] | None = None) -> BaseDriver:
    """Resolve a built-in CLI/API driver or instantiate a configured OpenAI-compatible API driver."""
    key = provider.strip().lower()
    if key in CLI_BINARIES:
        return DRIVERS[key]

    cfg = roster
    if cfg is None and key not in DRIVERS:
        try:
            cfg = load_roster()
        except Exception:
            cfg = None

    if isinstance(cfg, dict):
        pcfg = (cfg.get("providers") or {}).get(key)
        if isinstance(pcfg, dict) and (pcfg.get("base_url") or pcfg.get("api_key_env")):
            return _build_api_driver_from_cfg(key, pcfg)

    if key in DRIVERS:
        return DRIVERS[key]

    known = set(DRIVERS.keys())
    if isinstance(cfg, dict):
        known.update((cfg.get("providers") or {}).keys())
    supported = ", ".join(sorted(known))
    raise ValueError(f"Unknown provider '{provider}'. Supported: {supported}")


__all__ = [
    "BaseDriver",
    "DRIVERS",
    "HEADLESS_WORKER_GUARDRAIL_MARKER",
    "OpenAICompatDriver",
    "OpenRouterDriver",
    "ParsedEvent",
    "READONLY_HEADLESS_GUARDRAIL_MARKER",
    "RunSpec",
    "apply_headless_worker_guardrail",
    "apply_readonly_headless_guardrail",
    "get_driver",
]
