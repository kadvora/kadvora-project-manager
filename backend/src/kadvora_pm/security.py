"""Security primitives for Kadvora Project Manager: local auth token, SSRF validation, path checks, and env isolation."""

from __future__ import annotations

import ipaddress
import os
import re
import secrets
import socket
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .config import get_config_dir, get_data_dir, get_repo_root, parse_dotenv_file
from .worktree import find_primary_repo_root

# Env var names that must NEVER be referenced as a provider api_key_env or leaked to child CLIs
FORBIDDEN_ENV_EXACT: frozenset[str] = frozenset(
    {
        "ARTIFICIAL_ANALYSIS_API_KEY",
        "ARTIFICIAL_ANALYSIS_TIER",
        "OPENROUTER_MANAGEMENT_KEY",
        "KADVORA_PM_TOKEN",
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "GITLAB_TOKEN",
        "NPM_TOKEN",
        "PYPI_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_ACCESS_KEY_ID",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "SSH_AUTH_SOCK",
        "DATABASE_URL",
    }
)

FORBIDDEN_ENV_PREFIXES: tuple[str, ...] = (
    "AWS_",
    "GCP_",
    "AZURE_",
    "GITHUB_",
    "GH_",
    "SSH_",
    "DOCKER_",
    "KUBE",
    "KADVORA_PM_TOKEN",
)

ALLOWED_API_KEY_ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,60}_(?:API_KEY|KEY|TOKEN)$")

SENSITIVE_PATH_PREFIXES: tuple[str, ...] = (
    "/etc",
    "/proc",
    "/sys",
    "/dev",
    "/root",
    "/var",
    "/boot",
)


def get_token_file() -> Path:
    return get_data_dir(create=False) / "hub.token"


def read_hub_only_secret(env_name: str) -> str:
    """Read a Hub-internal secret (such as ARTIFICIAL_ANALYSIS_API_KEY) directly from .env or daemon env without polluting os.environ."""
    cleaned = (env_name or "").strip()
    if not cleaned:
        return ""
    direct = os.environ.get(cleaned, "").strip()
    if direct:
        return direct
    for env_path in (get_config_dir(create=False) / ".env", get_repo_root() / ".env"):
        parsed = parse_dotenv_file(env_path)
        val = (parsed.get(cleaned) or "").strip()
        if val:
            return val
    return ""


def get_or_create_auth_token(*, override: str | None = None) -> str:
    """Return the local API auth token, persisting a random 256-bit secret with chmod 600 if absent."""
    if override and override.strip():
        return override.strip()
    env_tok = os.environ.get("KADVORA_PM_TOKEN", "").strip() or read_hub_only_secret("KADVORA_PM_TOKEN")
    if env_tok:
        return env_tok

    token_file = get_token_file()
    if token_file.exists():
        try:
            existing = token_file.read_text(encoding="utf-8").strip()
            if len(existing) >= 24:
                return existing
        except OSError:
            pass

    token = secrets.token_urlsafe(32)
    try:
        token_file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(token_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(token + "\n")
        os.chmod(token_file, 0o600)
    except OSError:
        # Read-only fallback in constrained test/sandbox environments
        pass
    return token


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return bool(
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_provider_url(url: str, *, resolve_dns: bool = False) -> str:
    """Validate an external provider base_url against SSRF (HTTPS only, public hosts only)."""
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned:
        raise ValueError("base_url cannot be empty for an API provider.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise ValueError(
            f"Insecure base_url ('{cleaned}'): only public HTTPS endpoints are allowed."
        )
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError(f"base_url has no valid host: '{cleaned}'.")
    if parsed.username or parsed.password:
        raise ValueError("base_url must not include embedded credentials.")
    if host in {"localhost", "localhost.localdomain", "metadata.google.internal"} or host.endswith(
        (".local", ".internal", ".localhost")
    ):
        raise ValueError(f"Internal host not allowed in base_url: '{host}'.")

    # Reject literal private/loopback/link-local/metadata IPs
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if _is_forbidden_ip(host):
            raise ValueError(f"Private/internal IP address blocked in base_url: '{host}'.")

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError(f"Could not resolve host '{host}': {exc}") from exc
        for info in infos:
            ip_str = info[4][0]
            if _is_forbidden_ip(ip_str):
                raise ValueError(
                    f"Host '{host}' resolves to a blocked internal/private IP ({ip_str})."
                )

    return cleaned


def validate_api_key_env(env_name: str) -> str:
    """Validate an api_key_env reference to prevent arbitrary environment secret exfiltration."""
    cleaned = (env_name or "").strip()
    if not cleaned:
        raise ValueError("api_key_env cannot be empty.")
    if cleaned in FORBIDDEN_ENV_EXACT or any(cleaned.startswith(p) for p in FORBIDDEN_ENV_PREFIXES):
        raise ValueError(
            f"Environment variable '{cleaned}' is blocked for security: cannot be used as api_key_env."
        )
    if "MANAGEMENT" in cleaned:
        raise ValueError(
            f"Management variable '{cleaned}' is blocked as api_key_env."
        )
    if not ALLOWED_API_KEY_ENV_RE.match(cleaned):
        raise ValueError(
            f"Invalid api_key_env variable name ('{cleaned}'): use UPPERCASE ending in _API_KEY (e.g. MY_PROVIDER_API_KEY)."
        )
    return cleaned


def validate_roster_payload(roster: dict[str, Any]) -> dict[str, Any]:
    """Strictly validate a PUT /api/roster payload before writing to roster.yaml."""
    if not isinstance(roster, dict):
        raise ValueError("Roster payload must be a JSON object.")

    allowed_top_keys = {"guardrails", "providers", "custom_pricing_per_mtok", "security"}
    unknown_top = set(roster.keys()) - allowed_top_keys
    if unknown_top:
        raise ValueError(f"Disallowed top-level roster keys: {', '.join(sorted(unknown_top))}")

    guardrails = roster.get("guardrails")
    if guardrails is not None:
        if not isinstance(guardrails, dict):
            raise ValueError("guardrails must be an object.")
        for int_key, lo, hi in (
            ("max_depth", 1, 6),
            ("max_runs_per_tree", 1, 50),
            ("max_concurrent_runs", 1, 16),
            ("max_concurrent_per_provider", 1, 16),
            ("default_timeout_seconds", 30, 7200),
            ("default_stall_timeout_seconds", 0, 3600),
        ):
            if int_key in guardrails:
                val = guardrails[int_key]
                if not isinstance(val, int) or isinstance(val, bool) or not (lo <= val <= hi):
                    raise ValueError(f"guardrails.{int_key} must be an integer between {lo} and {hi}.")
        for bool_key in (
            "auto_resolve_matching_failures",
            "allow_worker_subdelegation",
            "allow_paid_api_delegation",
        ):
            if bool_key in guardrails and not isinstance(guardrails[bool_key], bool):
                raise ValueError(f"guardrails.{bool_key} must be a boolean.")
        if "max_daily_paid_api_usd" in guardrails:
            cap_val = guardrails["max_daily_paid_api_usd"]
            if (
                not isinstance(cap_val, (int, float))
                or isinstance(cap_val, bool)
                or not (0.0 <= float(cap_val) <= 1000.0)
            ):
                raise ValueError("guardrails.max_daily_paid_api_usd must be a number between 0 and 1000.")
        if "retired_models" in guardrails:
            retired_val = guardrails["retired_models"]
            if not isinstance(retired_val, list):
                raise ValueError("guardrails.retired_models must be a list of model IDs.")
            if len(retired_val) > 100:
                raise ValueError("guardrails.retired_models cannot exceed 100 entries.")
            cleaned_retired: list[str] = []
            for item in retired_val:
                if not isinstance(item, str):
                    raise ValueError("guardrails.retired_models entries must be strings.")
                trimmed = item.strip()
                if not trimmed or len(trimmed) > 120:
                    raise ValueError(
                        "guardrails.retired_models entries must be non-empty strings up to 120 characters."
                    )
                cleaned_retired.append(trimmed)
            guardrails["retired_models"] = cleaned_retired

    providers = roster.get("providers")
    if providers is not None:
        if not isinstance(providers, dict):
            raise ValueError("providers must be a provider dictionary.")
        for pid, pcfg in providers.items():
            if not isinstance(pid, str) or not re.match(r"^[a-z0-9][a-z0-9_-]{0,40}$", pid):
                raise ValueError(f"Invalid provider ID: '{pid}'.")
            if not isinstance(pcfg, dict):
                raise ValueError(f"Invalid configuration for provider '{pid}'.")

            enabled = pcfg.get("enabled", "auto")
            if enabled not in ("auto", True, False):
                raise ValueError(f"providers.{pid}.enabled must be 'auto', true, or false.")

            if "billing" in pcfg and pcfg["billing"] not in ("subscription", "api"):
                raise ValueError(f"providers.{pid}.billing must be 'subscription' or 'api'.")

            base_url = pcfg.get("base_url")
            if base_url is not None and str(base_url).strip():
                validate_provider_url(str(base_url), resolve_dns=False)

            api_key_env = pcfg.get("api_key_env")
            if api_key_env is not None and str(api_key_env).strip():
                validate_api_key_env(str(api_key_env))

            fallbacks = pcfg.get("api_key_env_fallbacks")
            if fallbacks is not None:
                if not isinstance(fallbacks, list):
                    raise ValueError(f"providers.{pid}.api_key_env_fallbacks must be a list.")
                for fb in fallbacks:
                    if str(fb).strip():
                        validate_api_key_env(str(fb))

            extra_headers = pcfg.get("extra_headers")
            if extra_headers is not None:
                if not isinstance(extra_headers, dict):
                    raise ValueError(f"providers.{pid}.extra_headers must be an object.")
                for hk, hv in extra_headers.items():
                    if str(hk).strip().lower() in {"authorization", "host", "cookie"}:
                        raise ValueError(
                            f"Header '{hk}' is not allowed in providers.{pid}.extra_headers."
                        )
                    if not isinstance(hv, str) or len(hv) > 512:
                        raise ValueError(f"Invalid value for header '{hk}'.")

    pricing = roster.get("custom_pricing_per_mtok")
    if pricing is not None and not isinstance(pricing, dict):
        raise ValueError("custom_pricing_per_mtok must be a dictionary.")

    return roster


def get_allowed_project_roots(
    *,
    db: Any | None = None,
    roster: dict[str, Any] | None = None,
) -> list[Path]:
    """Compute allowed root directories for HTTP-triggered project delegations."""
    roots: list[Path] = []
    home = Path.home().resolve()
    projects_dir = home / "projects"
    if projects_dir.exists():
        roots.append(projects_dir)
    roots.append(get_repo_root().resolve())

    if roster:
        sec_cfg = roster.get("security")
        if isinstance(sec_cfg, dict):
            for raw_root in sec_cfg.get("allowed_project_roots") or []:
                if isinstance(raw_root, str) and raw_root.strip():
                    roots.append(Path(raw_root).expanduser().resolve())

    if db is not None:
        try:
            for proj in db.list_projects():
                rp = proj.get("root_path")
                if rp:
                    roots.append(Path(rp).expanduser().resolve())
        except Exception:
            pass

    # Deduplicate preserving order
    unique: list[Path] = []
    seen: set[str] = set()
    for r in roots:
        key = str(r)
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def resolve_project_root(path: Path) -> Path:
    """Use the primary Git repository for project identity (collapsing linked worktrees), keeping standalone paths intact."""
    directory = path.expanduser().resolve()
    if directory.is_dir():
        try:
            root = find_primary_repo_root(directory)
        except FileNotFoundError:  # Git unavailable
            return directory
        if root is not None:
            return root.resolve()
    return directory


def validate_project_path(
    project_path: str,
    *,
    db: Any | None = None,
    roster: dict[str, Any] | None = None,
) -> Path:
    """Resolve and validate that an HTTP-submitted project_path is a safe, authorized directory."""
    resolved = Path(project_path).expanduser().resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError(f"Invalid project path: {project_path}")

    resolved_str = str(resolved)
    home = Path.home().resolve()
    sensitive_home = (
        home / ".ssh",
        home / ".gnupg",
        home / ".aws",
        home / ".config" / "gcloud",
        home / ".config" / "kadvora-pm",
        home / ".local" / "share" / "kadvora-pm",
    )
    if resolved == Path("/") or any(
        resolved_str == p or resolved_str.startswith(p + "/") for p in SENSITIVE_PATH_PREFIXES
    ):
        raise PermissionError(f"System path blocked for security: {resolved}")
    if any(resolved == s or resolved.is_relative_to(s) for s in sensitive_home):
        raise PermissionError(f"Sensitive directory blocked for security: {resolved}")

    allowed_roots = get_allowed_project_roots(db=db, roster=roster)
    if not any(resolved == root or resolved.is_relative_to(root) for root in allowed_roots):
        raise PermissionError(
            f"Path outside authorized project roots ({resolved}). "
            "Use a directory inside ~/projects or register it in roster.yaml (security.allowed_project_roots)."
        )
    # Registered projects themselves become allowed roots on subsequent requests.
    project_root = resolve_project_root(resolved)
    if not any(project_root == root or project_root.is_relative_to(root) for root in allowed_roots):
        raise PermissionError(f"Git repository outside authorized project roots ({project_root}).")
    return resolved


def _collect_secret_env_keys(roster: dict[str, Any]) -> set[str]:
    """Collect all API/secret env var names from local .env files and roster providers."""
    keys: set[str] = set(FORBIDDEN_ENV_EXACT)
    for env_path in (get_config_dir(create=False) / ".env", get_repo_root() / ".env"):
        keys.update(parse_dotenv_file(env_path).keys())
    providers = roster.get("providers") or {}
    if isinstance(providers, dict):
        for pcfg in providers.values():
            if not isinstance(pcfg, dict):
                continue
            env_name = str(pcfg.get("api_key_env") or "").strip()
            if env_name:
                keys.add(env_name)
            for fb in pcfg.get("api_key_env_fallbacks") or []:
                fb_str = str(fb).strip()
                if fb_str:
                    keys.add(fb_str)
    return keys


def build_isolated_child_env(
    *,
    provider_id: str,
    model: str,
    roster: dict[str, Any],
    base_env: dict[str, str],
    pm_vars: dict[str, str],
) -> dict[str, str]:
    """Build subprocess env stripping unrelated provider API keys & management secrets."""
    secret_keys = _collect_secret_env_keys(roster)
    child_env = {k: v for k, v in base_env.items() if k not in secret_keys}

    # Determine which specific API key env vars (if any) belong to this exact provider run
    allowed_keys: set[str] = set()
    providers = roster.get("providers") or {}
    pcfg = providers.get(provider_id) if isinstance(providers, dict) else None
    if isinstance(pcfg, dict):
        primary = str(pcfg.get("api_key_env") or "").strip()
        if primary and primary not in FORBIDDEN_ENV_EXACT:
            allowed_keys.add(primary)
        for fb in pcfg.get("api_key_env_fallbacks") or []:
            fb_str = str(fb).strip()
            if fb_str and fb_str not in FORBIDDEN_ENV_EXACT:
                allowed_keys.add(fb_str)

    # For OpenCode CLI, allow only the provider key matching the selected model prefix (e.g. lutheos/...)
    if provider_id == "opencode" and "/" in (model or ""):
        prefix = model.split("/", 1)[0].strip().lower()
        prefix_cfg = providers.get(prefix) if isinstance(providers, dict) else None
        if isinstance(prefix_cfg, dict):
            pk = str(prefix_cfg.get("api_key_env") or "").strip()
            if pk and pk not in FORBIDDEN_ENV_EXACT:
                allowed_keys.add(pk)

    for key in allowed_keys:
        val = base_env.get(key) or os.environ.get(key)
        if val:
            child_env[key] = val

    # Never propagate forged PM_MAX_* override vars to child processes
    child_env.pop("PM_MAX_DEPTH", None)
    child_env.pop("PM_MAX_RUNS_PER_TREE", None)

    # Inject common user-local runtime toolchains (fnm Node/npm + ~/.local/bin) when present on disk
    # so isolated worktree workers never waste turns probing non-interactive shell PATHs.
    home = Path.home()
    extra_bins = [
        home / ".local" / "share" / "fnm" / "aliases" / "default" / "bin",
        home / ".local" / "bin",
    ]
    current_path = child_env.get("PATH", "")
    path_parts = [p for p in current_path.split(os.pathsep) if p]
    append_bins: list[str] = []
    for candidate in extra_bins:
        cand_str = str(candidate)
        if candidate.is_dir() and cand_str not in path_parts and cand_str not in append_bins:
            append_bins.append(cand_str)
    if append_bins:
        child_env["PATH"] = os.pathsep.join([*path_parts, *append_bins])

    child_env.update(pm_vars)
    return child_env
