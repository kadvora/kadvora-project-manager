"""Global configuration, roster management, and provider auto-discovery."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "kadvora-pm"
DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "kadvora-pm"

DEFAULT_ROSTER: dict[str, Any] = {
    "guardrails": {
        "max_depth": 1,
        "max_runs_per_tree": 8,
        "max_concurrent_runs": 3,
        "max_concurrent_per_provider": 2,
        "default_write_isolation": "worktree",
        "default_read_isolation": "readonly",
        "default_timeout_seconds": 900,
        "default_stall_timeout_seconds": 300,
        "default_autonomy_profile": "project_autonomous",
        "auto_resolve_matching_failures": True,
        "allow_worker_subdelegation": False,
        "allow_paid_api_delegation": False,
        "max_daily_paid_api_usd": 2.0,
        "retired_models": ["gpt-6.2-sol"],
    },
    "providers": {
        "agy": {
            "enabled": "auto",
            "display_name": "Antigravity (agy)",
            "billing": "subscription",
            "subscription_label": "Google AI Ultra",
            "monthly_subscription_usd": 100.0,
            "default_model": "gemini-4-neon-high",
            "default_effort": "high",
            "models": [
                "gemini-4-carbon-high",
                "gemini-4-carbon-medium",
                "gemini-4-carbon-low",
                "gemini-4-neon-xhigh",
                "gemini-4-neon-high",
                "gemini-4-neon-medium",
                "gemini-4-neon-low",
                "gemini-helium-xhigh",
                "gemini-helium-high",
                "gemini-helium-medium",
                "gemini-helium-low",
                "gemini-4-hydrogen-high",
                "gemini-4-hydrogen-medium",
                "gemini-4-hydrogen-low",
                "gemini-pro-orchestrator-neon",
                "gemini-pro-orchestrator",
                "gemini-pro-orchestrator-argon",
                "claude-opus-5-5-high",
                "claude-opus-5-5-medium",
                "claude-sonnet-5-5-high",
                "claude-sonnet-5-5-medium",
            ],
            "strengths": [
                "Architecture & deep analysis (Gemini 4 Carbon)",
                "Daily development & UI (Gemini 4 Neon High/XHigh)",
                "Fast, quota-efficient execution (Gemini 4 Hydrogen / Helium) + Orchestrator",
                "Included partner models (Claude Opus 5.5 / Sonnet 5.5 when third-party pool has quota)",
            ],
        },
        "codex": {
            "enabled": "auto",
            "display_name": "OpenAI Codex",
            "billing": "subscription",
            "subscription_label": "OpenAI Pro",
            "monthly_subscription_usd": 100.0,
            "default_model": "gpt-6.3-astra",
            "default_effort": "high",
            "models": ["gpt-6.3-astra", "gpt-6-luna"],
            "strengths": [
                "Backend, complex reasoning & debugging (gpt-6.3-astra)",
                "Fast, lightweight mechanical execution (gpt-6-luna)",
                "Independent cross-family code & security review",
            ],
        },
        "claude": {
            "enabled": "auto",
            "display_name": "Claude Code",
            "billing": "subscription",
            "subscription_label": "Claude Pro / Max",
            "monthly_subscription_usd": 20.0,
            "default_model": "sonnet",
            "default_effort": "medium",
            "models": ["opus", "sonnet", "haiku"],
            "strengths": [
                "Large-scale refactors & architecture design (opus / sonnet)",
                "Technical documentation & code audits",
            ],
        },
        "opencode": {
            "enabled": "auto",
            "display_name": "OpenCode",
            "billing": "api",
            "subscription_label": "OpenCode / GLM / OpenRouter",
            "monthly_subscription_usd": 0.0,
            "default_model": "",
            "default_effort": "medium",
            "models": [],
            "strengths": [
                "Alternative models (GLM, DeepSeek, Qwen) with full CLI",
            ],
        },
        "openrouter": {
            "enabled": "auto",
            "display_name": "OpenRouter API",
            "billing": "api",
            "subscription_label": "Pay-as-you-go (API)",
            "monthly_subscription_usd": 0.0,
            "base_url": "https://openrouter.ai/api/v1",
            "api_key_env": "OPENROUTER_API_KEY",
            "default_model": "deepseek/deepseek-v4.1-flash-1214",
            "default_effort": "medium",
            "models": [
                "deepseek/deepseek-v4.1-flash-1214",
                "deepseek/deepseek-v4-pro",
                "qwen/qwen4-max",
                "z-ai/glm-5.3",
                "moonshotai/kimi-k3.1-pro",
            ],
            "strengths": [
                "Unified 300+ model catalog with live balance tracking",
                "24/7 automations & high-volume low-cost tasks",
            ],
        },
        "lutheos": {
            "enabled": "auto",
            "display_name": "Lutheos API",
            "billing": "api",
            "subscription_label": "Prepaid per token · Zero retention (API)",
            "monthly_subscription_usd": 0.0,
            "base_url": "https://lutheos.com/v1",
            "api_key_env": "LUTHEOS_API_KEY",
            "default_model": "deepseek-v4.1-flash-abliterated",
            "default_effort": "medium",
            "models": [
                "deepseek-v4.1-flash-abliterated",
                "qwen4-35b-abliterated",
                "glm-5.3-flash-abliterated",
                "deepseek-v4.1-flash",
                "glm-5.3-flash",
                "glm-5.3-abliterated",
                "kimi-k3.1-pro-abliterated",
            ],
            "strengths": [
                "Abliterated models with zero data retention",
                "OpenAI/Anthropic SDK compatible pay-per-token",
            ],
        },
        "openuncensored": {
            "enabled": "auto",
            "display_name": "OpenUncensored API",
            "billing": "api",
            "subscription_label": "Pay-as-you-go · Uncensored (API)",
            "monthly_subscription_usd": 0.0,
            "base_url": "https://api.openuncensored.com/v1",
            "api_key_env": "OPENUNCENSORED_API_KEY",
            "default_model": "deepseek-v4.1-flash-1214-uncensored",
            "default_effort": "medium",
            "models": [
                "deepseek-v4.1-flash-1214-uncensored",
                "deepseek-v4.1-flash-1214-uncensored-thinking",
                "abliterated-large-flash",
                "abliterated-large-v2",
                "glm-5.3-uncensored",
                "kimi-k3.1-pro-uncensored",
                "qwen4-35b-a3b-uncensored",
                "gemma-4-uncensored",
            ],
            "strengths": [
                "Dedicated abliterated/uncensored model catalog (DeepSeek, GLM, Kimi, Qwen)",
                "Automatic model discovery from /v1/models",
            ],
        },
    },
    "custom_pricing_per_mtok": {},
}

CLI_BINARIES: dict[str, str] = {
    "agy": "agy",
    "codex": "codex",
    "claude": "claude",
    "opencode": "opencode",
}


def get_config_dir(*, create: bool = False) -> Path:
    env_val = os.environ.get("KADVORA_PM_CONFIG_DIR")
    path = Path(env_val).expanduser() if env_val else DEFAULT_CONFIG_DIR
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def get_data_dir(*, create: bool = True) -> Path:
    env_val = os.environ.get("KADVORA_PM_DATA_DIR")
    path = Path(env_val).expanduser() if env_val else DEFAULT_DATA_DIR
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def get_roster_path() -> Path:
    return get_config_dir(create=False) / "roster.yaml"


def get_db_path() -> Path:
    return get_data_dir(create=True) / "hub.db"


def get_repo_root() -> Path:
    """Return the project-manager repository root."""
    return Path(__file__).resolve().parents[3]


def parse_dotenv_file(env_path: Path) -> dict[str, str]:
    """Parse KEY=value pairs from a .env file safely without shell evaluation."""
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
            if not match:
                continue
            key, val = match.group(1), match.group(2).strip()
            if len(val) >= 2 and (
                (val.startswith('"') and val.endswith('"'))
                or (val.startswith("'") and val.endswith("'"))
            ):
                val = val[1:-1]
            loaded[key] = val
    except OSError:
        pass
    return loaded


# Hub-internal catalog/management secrets; never exported to daemon os.environ, global os.environ, or child processes
HUB_SECRET_ENV_KEYS: frozenset[str] = frozenset(
    {
        "ARTIFICIAL_ANALYSIS_API_KEY",
        "ARTIFICIAL_ANALYSIS_TIER",
        "OPENROUTER_MANAGEMENT_KEY",
    }
)

# Secrets excluded from global os.environ injection during load_local_env()
HUB_ONLY_ENV_KEYS: frozenset[str] = HUB_SECRET_ENV_KEYS | frozenset({"KADVORA_PM_TOKEN"})

HELPER_STRIPPED_ENV_KEYS: frozenset[str] = HUB_ONLY_ENV_KEYS | frozenset(
    {
        "OPENROUTER_API_KEY",
        "LUTHEOS_API_KEY",
        "OPENUNCENSORED_API_KEY",
    }
)


def build_sanitized_helper_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a sanitized environment for local helper probes (`agy models`, `agy usage`, `--version`, `npm`)."""
    src = base_env if base_env is not None else dict(os.environ)
    return {
        k: v
        for k, v in src.items()
        if not k.startswith("PM_") and k not in HELPER_STRIPPED_ENV_KEYS
    }


def load_local_env() -> None:
    """Load API keys & settings from ~/.config/kadvora-pm/.env and repo .env (without overriding shell env)."""
    candidates = [
        get_config_dir(create=False) / ".env",
        get_repo_root() / ".env",
    ]
    for env_path in candidates:
        for key, val in parse_dotenv_file(env_path).items():
            if key.startswith("PM_") or key in HUB_ONLY_ENV_KEYS:
                continue
            if val and not os.environ.get(key):
                os.environ[key] = val


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


def load_roster() -> dict[str, Any]:
    roster_path = get_roster_path()
    if not roster_path.exists():
        try:
            save_roster(DEFAULT_ROSTER)
        except OSError:
            # Read-only sandbox fallback: return defaults cleanly without crashing
            pass
        return _deep_merge(DEFAULT_ROSTER, {})
    try:
        raw = yaml.safe_load(roster_path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raw = {}
    except (yaml.YAMLError, OSError):
        raw = {}
    return _deep_merge(DEFAULT_ROSTER, raw)


def save_roster(data: dict[str, Any]) -> Path:
    roster_path = get_config_dir(create=True) / "roster.yaml"
    roster_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return roster_path


def load_custom_pricing(roster: dict[str, Any] | None = None) -> dict[str, Any]:
    """Collect custom per-1M token pricing overrides from guardrails and provider blocks in roster.yaml."""
    eff_roster = roster if isinstance(roster, dict) else load_roster()
    merged: dict[str, Any] = {}
    guard = eff_roster.get("guardrails")
    if isinstance(guard, dict) and isinstance(guard.get("custom_pricing_per_mtok"), dict):
        merged.update(guard["custom_pricing_per_mtok"])
    if isinstance(eff_roster.get("custom_pricing_per_mtok"), dict):
        merged.update(eff_roster["custom_pricing_per_mtok"])
    provs = eff_roster.get("providers")
    if isinstance(provs, dict):
        for pid, pcfg in provs.items():
            if isinstance(pcfg, dict) and isinstance(pcfg.get("custom_pricing_per_mtok"), dict):
                clean_pid = str(pid).strip().lower()
                for mkey, mval in pcfg["custom_pricing_per_mtok"].items():
                    # Scoped strictly to `<provider>:<model>` so provider overrides never leak across commercial routes
                    merged[f"{clean_pid}:{str(mkey).strip().lower()}"] = mval
    return merged


def _probe_version(binary_path: str) -> str | None:
    try:
        proc = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
            env=build_sanitized_helper_env(),
        )
        out = (proc.stdout or proc.stderr or "").strip()
        if out:
            return out.splitlines()[0][:80]
    except Exception:
        return None
    return None


@dataclass
class ProviderStatus:
    id: str
    display_name: str
    kind: str  # "cli" | "api"
    installed: bool
    available: bool
    enabled_setting: Any
    binary_path: str | None
    version: str | None
    billing: str  # "subscription" | "api"
    subscription_label: str
    monthly_subscription_usd: float
    default_model: str
    default_effort: str
    models: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    note: str = ""
    base_url: str = ""
    api_key_env: str = ""
    api_key_env_fallbacks: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def detect_providers(
    roster: dict[str, Any] | None = None,
    probe_versions: bool = False,
) -> list[ProviderStatus]:
    cfg = roster if roster is not None else load_roster()
    providers_cfg: dict[str, Any] = cfg.get("providers", {})
    results: list[ProviderStatus] = []

    for pid, pcfg in providers_cfg.items():
        if not isinstance(pcfg, dict):
            continue
        enabled_setting = pcfg.get("enabled", "auto")
        is_cli = pid in CLI_BINARIES
        binary_path: str | None = None
        version: str | None = None
        note = ""
        base_url = str(pcfg.get("base_url") or "").strip()
        api_env = str(pcfg.get("api_key_env") or ("" if is_cli else f"{pid.upper()}_API_KEY")).strip()
        api_env_fallbacks = [
            str(x).strip()
            for x in (pcfg.get("api_key_env_fallbacks") or [])
            if str(x).strip()
        ]

        if is_cli:
            binary_path = shutil.which(CLI_BINARIES[pid])
            installed = binary_path is not None
            if installed and probe_versions and binary_path:
                version = _probe_version(binary_path)
            if not installed:
                note = f"Binary '{CLI_BINARIES[pid]}' not found in PATH"
        else:
            matched_env = ""
            for cand in [api_env, *api_env_fallbacks]:
                if cand and os.environ.get(cand, "").strip():
                    matched_env = cand
                    break
            installed = bool(matched_env)
            if matched_env:
                note = f"Active API key ({matched_env})"
            else:
                note = f"Set {api_env} in ~/.config/kadvora-pm/.env"

        if enabled_setting is False:
            available = False
            note = "Manually disabled in roster.yaml"
        elif enabled_setting is True:
            available = installed
        else:
            # "auto"
            available = installed

        raw_billing = pcfg.get("billing")
        default_billing = "subscription" if (is_cli and pid != "opencode") else "api"
        resolved_billing = str(raw_billing) if raw_billing in ("subscription", "api") else default_billing

        results.append(
            ProviderStatus(
                id=pid,
                display_name=str(pcfg.get("display_name", pid)),
                kind="cli" if is_cli else "api",
                installed=installed,
                available=available,
                enabled_setting=enabled_setting,
                binary_path=binary_path,
                version=version,
                billing=resolved_billing,
                subscription_label=str(pcfg.get("subscription_label", "")),
                monthly_subscription_usd=float(pcfg.get("monthly_subscription_usd", 0.0) or 0.0),
                default_model=str(pcfg.get("default_model", "")),
                default_effort=str(pcfg.get("default_effort", "medium")),
                models=list(pcfg.get("models", []) or []),
                strengths=list(pcfg.get("strengths", []) or []),
                note=note,
                base_url=base_url,
                api_key_env=api_env,
                api_key_env_fallbacks=api_env_fallbacks,
            )
        )

    return results
