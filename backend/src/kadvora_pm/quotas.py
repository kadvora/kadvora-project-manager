"""Real-time remaining quota & balance inspection (agy usage, OpenRouter API, Claude statusLine, Codex sessions) and live model discovery."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from .config import CLI_BINARIES, build_sanitized_helper_env, get_data_dir, load_roster
from .security import validate_api_key_env, validate_provider_url

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\r")

_QUOTA_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_QUOTA_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = 45.0


def invalidate_quota_cache() -> None:
    """Clear the cached quota snapshot (e.g. after editing or adding providers in roster.yaml)."""
    with _QUOTA_CACHE_LOCK:
        _QUOTA_CACHE["ts"] = 0.0
        _QUOTA_CACHE["data"] = None


def _resolve_provider_api_key(pid: str, pcfg: dict[str, Any]) -> tuple[str, str]:
    primary = str(pcfg.get("api_key_env") or f"{pid.upper()}_API_KEY").strip()
    fallbacks = [str(x).strip() for x in (pcfg.get("api_key_env_fallbacks") or []) if str(x).strip()]
    for env_name in [primary, *fallbacks]:
        if not env_name:
            continue
        try:
            validate_api_key_env(env_name)
        except ValueError:
            continue
        if os.environ.get(env_name, "").strip():
            return os.environ[env_name].strip(), env_name
    return "", primary


def parse_agy_usage_payload(raw_json: str) -> dict[str, Any]:
    """Parse exact `agy usage --json` output into normalized quota groups & buckets."""
    data = json.loads(raw_json)
    cmd_data = ((data.get("command") or {}).get("data") or {}) if isinstance(data, dict) else {}
    groups_raw = cmd_data.get("groups") or []
    groups: list[dict[str, Any]] = []

    for g in groups_raw:
        if not isinstance(g, dict):
            continue
        buckets: list[dict[str, Any]] = []
        for b in g.get("buckets") or []:
            if not isinstance(b, dict):
                continue
            frac = b.get("remaining_fraction")
            remaining_pct = round(max(0.0, min(1.0, float(frac))) * 100.0, 1) if isinstance(frac, (int, float)) else None
            buckets.append(
                {
                    "id": str(b.get("id") or ""),
                    "name": str(b.get("name") or b.get("window") or ""),
                    "window": str(b.get("window") or ""),
                    "remaining_pct": remaining_pct,
                    "used_pct": round(100.0 - remaining_pct, 1) if remaining_pct is not None else None,
                    "reset_time": b.get("reset_time"),
                    "description": str(b.get("description") or ""),
                }
            )
        groups.append(
            {
                "name": str(g.get("name") or "Antigravity"),
                "description": str(g.get("description") or ""),
                "buckets": buckets,
            }
        )

    return {
        "provider": "agy",
        "display_name": "Antigravity (Google AI)",
        "source": "agy usage --json",
        "status": "live" if groups else "unavailable",
        "groups": groups,
        "updated_at": datetime.now(UTC).isoformat(),
    }


def parse_agy_models_output(raw_text: str) -> list[dict[str, str]]:
    """Parse `agy models` stdout (stripping terminal spinner/ANSI sequences) into `{id, label}`."""
    cleaned = ANSI_RE.sub("\n", raw_text)
    models: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in cleaned.splitlines():
        s = line.strip()
        if not s or "Fetching available models" in s:
            continue
        parts = re.split(r"\t+|\s{2,}", s, maxsplit=1)
        if len(parts) == 2:
            mid, label = parts[0].strip(), parts[1].strip()
            if re.match(r"^[a-z0-9][a-z0-9._-]{2,}$", mid) and mid not in seen:
                seen.add(mid)
                models.append({"id": mid, "label": label})
    return models


def _discover_openai_compat_models(
    base_url: str,
    api_key: str = "",
) -> list[dict[str, str]]:
    """Query an OpenAI-compatible GET {base_url}/models endpoint safely."""
    try:
        safe_base = validate_provider_url(base_url, resolve_dns=True)
    except ValueError:
        return []
    url = f"{safe_base.rstrip('/')}/models"
    headers: dict[str, str] = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    resp = httpx.get(url, headers=headers, timeout=12.0, follow_redirects=False)
    if resp.status_code != 200:
        return []
    try:
        payload = resp.json()
    except ValueError:
        return []
    items = payload.get("data") if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    if not isinstance(items, list):
        return []
    models_list: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        base_model = str(item.get("base_model") or "").strip()
        name = str(item.get("display_name") or item.get("name") or "").strip()
        if name:
            label = name
        elif base_model and base_model.lower() != "unknown":
            label = f"{mid} ({base_model})"
        else:
            label = mid
        models_list.append({"id": mid, "label": label})
    models_list.sort(key=lambda x: x["id"].lower())
    return models_list


def discover_opencode_models(home_dir: Path | None = None) -> list[dict[str, str]]:
    """Read configured `provider/<model>` IDs from ~/.config/opencode/opencode.json."""
    cfg_path = (home_dir or Path.home()) / ".config" / "opencode" / "opencode.json"
    if not cfg_path.is_file():
        return []
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    providers_obj = raw.get("provider") if isinstance(raw, dict) else None
    if not isinstance(providers_obj, dict):
        return []
    models_list: list[dict[str, str]] = []
    seen: set[str] = set()
    for pkey, pcfg in providers_obj.items():
        if not isinstance(pcfg, dict):
            continue
        models_obj = pcfg.get("models")
        if not isinstance(models_obj, dict):
            continue
        for mid, mcfg in models_obj.items():
            full_id = f"{pkey}/{mid}"
            if full_id in seen:
                continue
            seen.add(full_id)
            label = (
                str(mcfg.get("name") or full_id).strip()
                if isinstance(mcfg, dict)
                else full_id
            )
            models_list.append({"id": full_id, "label": label})
    models_list.sort(key=lambda x: x["id"].lower())
    return models_list


def discover_live_models() -> dict[str, list[dict[str, str]]]:
    """Query installed CLIs and every configured OpenAI-compatible API for its own isolated model list."""
    discovered: dict[str, list[dict[str, str]]] = {}

    if shutil.which("agy"):
        try:
            proc = subprocess.run(
                ["agy", "models"],
                capture_output=True,
                text=True,
                timeout=12,
                check=False,
                env=build_sanitized_helper_env(),
            )
            parsed = parse_agy_models_output(proc.stdout + "\n" + proc.stderr)
            if parsed:
                discovered["agy"] = parsed
        except Exception:
            pass

    oc_models = discover_opencode_models()
    if oc_models:
        discovered["opencode"] = oc_models

    roster = load_roster()
    providers_cfg = roster.get("providers") or {}
    for pid, pcfg in providers_cfg.items():
        if pid in CLI_BINARIES or not isinstance(pcfg, dict):
            continue
        base_url = str(pcfg.get("base_url") or "").strip()
        if not base_url:
            continue
        api_key, _ = _resolve_provider_api_key(pid, pcfg)
        # OpenUncensored exposes /v1/models publicly; other APIs require their own API key
        if not api_key and pid != "openuncensored":
            continue
        try:
            models_list = _discover_openai_compat_models(base_url, api_key=api_key)
            if models_list:
                discovered[pid] = models_list
        except Exception:
            pass

    return discovered


def fetch_agy_quota() -> dict[str, Any]:
    if not shutil.which("agy"):
        return {
            "provider": "agy",
            "display_name": "Antigravity (Google AI)",
            "source": "agy usage --json",
            "status": "not_installed",
            "groups": [],
            "note": "CLI 'agy' not found in PATH.",
        }
    try:
        proc = subprocess.run(
            ["agy", "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
            env=build_sanitized_helper_env(),
        )
        out = proc.stdout.strip()
        if proc.returncode != 0 or not out:
            err = (proc.stderr or out or "no output").strip().splitlines()[-1][:160]
            return {
                "provider": "agy",
                "display_name": "Antigravity (Google AI)",
                "source": "agy usage --json",
                "status": "error",
                "groups": [],
                "note": f"Could not fetch quota: {err}",
            }
        # Find JSON object in stdout (skip any non-JSON preamble)
        json_start = out.find("{")
        payload_str = out[json_start:] if json_start >= 0 else out
        return parse_agy_usage_payload(payload_str)
    except Exception as exc:
        return {
            "provider": "agy",
            "display_name": "Antigravity (Google AI)",
            "source": "agy usage --json",
            "status": "error",
            "groups": [],
            "note": str(exc)[:160],
        }


def fetch_openrouter_quota() -> dict[str, Any]:
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    mgmt_key = os.environ.get("OPENROUTER_MANAGEMENT_KEY", "").strip()
    if not api_key and not mgmt_key:
        return {
            "provider": "openrouter",
            "display_name": "OpenRouter API",
            "source": "OpenRouter REST API",
            "status": "unconfigured",
            "balance": None,
            "note": "Set OPENROUTER_API_KEY (and optionally OPENROUTER_MANAGEMENT_KEY) in .env.",
        }

    balance: dict[str, Any] = {}
    status = "error"
    note = ""

    if api_key:
        try:
            r = httpx.get(
                "https://openrouter.ai/api/v1/key",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=6.0,
            )
            if r.status_code == 200:
                d = r.json().get("data") or {}
                balance.update(
                    {
                        "limit_usd": d.get("limit"),
                        "limit_remaining_usd": d.get("limit_remaining"),
                        "usage_total_usd": d.get("usage"),
                        "usage_daily_usd": d.get("usage_daily"),
                        "usage_weekly_usd": d.get("usage_weekly"),
                        "usage_monthly_usd": d.get("usage_monthly"),
                    }
                )
                status = "live"
            else:
                note = f"OpenRouter /key HTTP {r.status_code}"
        except Exception as exc:
            note = str(exc)[:140]

    credits_key = mgmt_key or api_key
    if credits_key:
        try:
            r2 = httpx.get(
                "https://openrouter.ai/api/v1/credits",
                headers={"Authorization": f"Bearer {credits_key}"},
                timeout=6.0,
            )
            if r2.status_code == 200:
                cd = r2.json().get("data") or {}
                total_c = float(cd.get("total_credits") or 0.0)
                total_u = float(cd.get("total_usage") or 0.0)
                balance["total_credits_usd"] = round(total_c, 4)
                balance["total_account_usage_usd"] = round(total_u, 4)
                balance["account_remaining_usd"] = round(max(0.0, total_c - total_u), 4)
                status = "live"
        except Exception:
            pass

    source_label = (
        "GET /api/v1/key + /credits"
        if "account_remaining_usd" in balance
        else "GET /api/v1/key"
    )
    return {
        "provider": "openrouter",
        "display_name": "OpenRouter API",
        "source": source_label,
        "status": status,
        "balance": balance or None,
        "note": note,
        "updated_at": datetime.now(UTC).isoformat(),
    }


def fetch_claude_quota() -> dict[str, Any]:
    """Read official Claude Code statusLine local snapshot if configured."""
    installed = shutil.which("claude") is not None
    candidates = [
        get_data_dir(create=False) / "claude_quota.json",
        Path.home() / ".claude" / "current_quota.json",
    ]
    for path in candidates:
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                rl = raw.get("rate_limits", raw) if isinstance(raw, dict) else {}
                buckets: list[dict[str, Any]] = []
                for key, label, win in (
                    ("five_hour", "5-hour window", "5h"),
                    ("seven_day", "Weekly limit", "weekly"),
                ):
                    item = rl.get(key)
                    if isinstance(item, dict) and isinstance(item.get("used_percentage"), (int, float)):
                        used = round(float(item["used_percentage"]), 1)
                        rem = round(max(0.0, 100.0 - used), 1)
                        resets = item.get("resets_at")
                        reset_iso = (
                            datetime.fromtimestamp(float(resets), tz=UTC).isoformat()
                            if isinstance(resets, (int, float))
                            else (str(resets) if resets else None)
                        )
                        buckets.append(
                            {
                                "id": f"claude-{win}",
                                "name": label,
                                "window": win,
                                "remaining_pct": rem,
                                "used_pct": used,
                                "reset_time": reset_iso,
                                "description": f"Captured from local statusLine ({path.name})",
                            }
                        )
                if buckets:
                    return {
                        "provider": "claude",
                        "display_name": "Claude Code",
                        "source": f"Claude statusLine ({path.name})",
                        "status": "live",
                        "groups": [{"name": "Claude Subscription", "description": "", "buckets": buckets}],
                        "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat(),
                    }
            except Exception:
                pass

    return {
        "provider": "claude",
        "display_name": "Claude Code",
        "source": "Claude statusLine hook",
        "status": "setup_hint" if installed else "not_installed",
        "groups": [],
        "note": (
            "Enable the official `statusLine` hook in ~/.claude/settings.json to read 5h and 7d quotas automatically."
            if installed
            else "CLI 'claude' is not installed yet."
        ),
    }


def fetch_codex_quota() -> dict[str, Any]:
    """Read local Codex CLI session files (`~/.codex/sessions`) if present for latest rate_limits."""
    installed = shutil.which("codex") is not None
    sessions_dir = Path.home() / ".codex" / "sessions"
    if sessions_dir.exists():
        try:
            jsonl_files = sorted(
                sessions_dir.rglob("*.jsonl"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:5]
            for jf in jsonl_files:
                lines = jf.read_text(encoding="utf-8", errors="ignore").splitlines()
                for line in reversed(lines[-120:]):
                    if "rate_limits" not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    rl = obj.get("rate_limits") or (obj.get("payload") or {}).get("rate_limits")
                    if not isinstance(rl, dict):
                        continue
                    buckets: list[dict[str, Any]] = []
                    for key, label, win in (
                        ("primary", "5-hour window", "5h"),
                        ("secondary", "Weekly limit", "weekly"),
                    ):
                        item = rl.get(key)
                        if isinstance(item, dict) and isinstance(item.get("used_percent"), (int, float)):
                            used = round(float(item["used_percent"]), 1)
                            rem = round(max(0.0, 100.0 - used), 1)
                            resets = item.get("resets_at")
                            reset_iso = (
                                datetime.fromtimestamp(float(resets), tz=UTC).isoformat()
                                if isinstance(resets, (int, float))
                                else (str(resets) if resets else None)
                            )
                            buckets.append(
                                {
                                    "id": f"codex-{win}",
                                    "name": label,
                                    "window": win,
                                    "remaining_pct": rem,
                                    "used_pct": used,
                                    "reset_time": reset_iso,
                                    "description": f"Read from local session ({jf.name})",
                                }
                            )
                    if buckets:
                        return {
                            "provider": "codex",
                            "display_name": "OpenAI Codex",
                            "source": f"~/.codex/sessions ({jf.name})",
                            "status": "live",
                            "groups": [{"name": "Codex Subscription", "description": "", "buckets": buckets}],
                            "updated_at": datetime.fromtimestamp(jf.stat().st_mtime, tz=UTC).isoformat(),
                        }
        except Exception:
            pass

    return {
        "provider": "codex",
        "display_name": "OpenAI Codex",
        "source": "~/.codex/sessions",
        "status": "setup_hint" if installed else "not_installed",
        "groups": [],
        "note": (
            "Updates automatically once Codex records its first local session (or check `/status`)."
            if installed
            else "CLI 'codex' is not installed yet."
        ),
    }


def fetch_generic_api_quota(pid: str, pcfg: dict[str, Any]) -> dict[str, Any]:
    """Return connection/billing status card for Lutheos, OpenUncensored, or any custom API provider."""
    display_name = str(pcfg.get("display_name") or pid)
    base_url = str(pcfg.get("base_url") or "").strip()
    api_key, env_name = _resolve_provider_api_key(pid, pcfg)
    if not api_key:
        return {
            "provider": pid,
            "display_name": display_name,
            "source": base_url or f"API ({env_name})",
            "status": "unconfigured",
            "balance": None,
            "note": f"Set {env_name} in ~/.config/kadvora-pm/.env and run `pm restart`.",
        }

    models_count = len(pcfg.get("models") or [])
    return {
        "provider": pid,
        "display_name": display_name,
        "source": f"{base_url or 'OpenAI-compatible API'} · {env_name}",
        "status": "live",
        "balance": None,
        "note": (
            f"Active key ({env_name}) · {models_count} configured models · "
            "Pay-per-token usage tracked per prompt in the hub."
        ),
        "updated_at": datetime.now(UTC).isoformat(),
    }


def get_all_quotas(*, force_refresh: bool = False) -> dict[str, Any]:
    with _QUOTA_CACHE_LOCK:
        now = time.monotonic()
        if (
            not force_refresh
            and _QUOTA_CACHE["data"] is not None
            and (now - float(_QUOTA_CACHE["ts"])) < _CACHE_TTL_SECONDS
        ):
            return _QUOTA_CACHE["data"]

        roster = load_roster()
        providers_cards: list[dict[str, Any]] = [
            fetch_agy_quota(),
            fetch_codex_quota(),
            fetch_claude_quota(),
            fetch_openrouter_quota(),
        ]
        for pid, pcfg in (roster.get("providers") or {}).items():
            if pid in CLI_BINARIES or pid == "openrouter" or not isinstance(pcfg, dict):
                continue
            providers_cards.append(fetch_generic_api_quota(pid, pcfg))

        result = {
            "fetched_at": datetime.now(UTC).isoformat(),
            "providers": providers_cards,
            "monthly_subscriptions": {
                pid: {
                    "label": pcfg.get("subscription_label", ""),
                    "monthly_usd": float(pcfg.get("monthly_subscription_usd", 0.0) or 0.0),
                    "billing": pcfg.get("billing", "subscription"),
                }
                for pid, pcfg in (roster.get("providers") or {}).items()
                if isinstance(pcfg, dict)
            },
        }
        _QUOTA_CACHE["ts"] = time.monotonic()
        _QUOTA_CACHE["data"] = result
        return result
