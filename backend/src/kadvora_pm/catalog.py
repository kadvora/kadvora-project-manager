"""24-hour non-blocking model intelligence & pricing catalog (models.dev + OpenRouter + Artificial Analysis API v2 Free)."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import math
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from .config import get_data_dir, load_custom_pricing
from .model_identity import ResolvedModelIdentity, resolve_model_identity
from .security import read_hub_only_secret

CATALOG_TTL_SECONDS = 24 * 3600
MODELS_DEV_URL = "https://models.dev/api.json"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
AA_FREE_MODELS_URL = "https://artificialanalysis.ai/api/v2/language/models/free"
AA_PRO_MODELS_URL = "https://artificialanalysis.ai/api/v2/language/models"

PRIMARY_MODELS_DEV_VENDORS: tuple[str, ...] = (
    "openai",
    "google",
    "anthropic",
    "deepseek",
    "qwen",
    "z-ai",
    "moonshotai",
    "meta-llama",
    "mistralai",
)

CREATOR_TO_VENDOR: dict[str, str] = {
    "openai": "openai",
    "google": "google",
    "google deepmind": "google",
    "anthropic": "anthropic",
    "deepseek": "deepseek",
    "alibaba": "qwen",
    "qwen": "qwen",
    "z.ai": "z-ai",
    "zhipu ai": "z-ai",
    "zhipu": "z-ai",
    "moonshot ai": "moonshotai",
    "moonshot": "moonshotai",
    "meta": "meta-llama",
    "mistral": "mistralai",
    "mistral ai": "mistralai",
}

_MINOR_VER_HYPHEN_RE = re.compile(r"([a-z])-(\d+)-(\d+)(?=-|$)")
_ALNUM_MINOR_HYPHEN_RE = re.compile(r"([a-z]\d)-(\d+)(?=-|$)")
_V_MINOR_HYPHEN_RE = re.compile(r"(^|[/-])v(\d+)-(\d+)(?=-|$)")
_DATE_SNAPSHOT_RE = re.compile(r"-\d{4}(?=-(?:none|minimal|low|medium|high|xhigh|max)$|$)")
_CATALOG_MEMO: tuple[str, int, dict[str, Any]] | None = None
_REFRESH_LOCK = threading.Lock()


def normalize_version_key(identifier: str) -> str:
    """Normalize minor version separators (`claude-opus-5-5` -> `5.5`, `deepseek-v4-1` -> `v4.1`, `kimi-k3-1` -> `k3.1`)."""
    low = (identifier or "").strip().lower()
    step1 = _V_MINOR_HYPHEN_RE.sub(r"\1v\2.\3", low)
    step2 = _ALNUM_MINOR_HYPHEN_RE.sub(r"\1.\2", step1)
    return _MINOR_VER_HYPHEN_RE.sub(r"\1-\2.\3", step2)


def get_catalog_path() -> Path:
    return get_data_dir(create=True) / "model_catalog.json"


def _get_catalog_lock_path() -> Path:
    return get_data_dir(create=True) / "model_catalog.lock"


def _empty_catalog() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "updated_at": None,
        "sources": {
            "models_dev": {"status": "never_synced", "updated_at": None, "item_count": 0, "error": ""},
            "openrouter": {"status": "never_synced", "updated_at": None, "item_count": 0, "error": ""},
            "artificial_analysis": {
                "status": "unconfigured",
                "updated_at": None,
                "item_count": 0,
                "tier": "free",
                "error": "",
            },
        },
        "models_dev": {},
        "openrouter": {},
        "artificial_analysis": {},
    }


def _sanitize_catalog_shape(raw: Any) -> dict[str, Any]:
    """Validate and coerce each catalog section independently so a malformed local file never crashes routing."""
    base = _empty_catalog()
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        return base
    if isinstance(raw.get("updated_at"), str):
        base["updated_at"] = raw["updated_at"]
    raw_sources = raw.get("sources")
    if isinstance(raw_sources, dict):
        for skey in ("models_dev", "openrouter", "artificial_analysis"):
            sval = raw_sources.get(skey)
            if isinstance(sval, dict):
                base["sources"][skey] = {**base["sources"][skey], **sval}
    for map_key in ("models_dev", "openrouter", "artificial_analysis"):
        mval = raw.get(map_key)
        if isinstance(mval, dict):
            base[map_key] = {
                str(k): v for k, v in mval.items() if isinstance(k, str) and isinstance(v, dict)
            }
    return base


def load_cached_catalog() -> dict[str, Any]:
    """Read local `model_catalog.json` synchronously with path+mtime_ns caching (zero HTTP calls)."""
    global _CATALOG_MEMO
    path = get_catalog_path()
    try:
        st = path.stat()
    except OSError:
        return _empty_catalog()

    path_key = str(path)
    if _CATALOG_MEMO is not None and _CATALOG_MEMO[0] == path_key and _CATALOG_MEMO[1] == st.st_mtime_ns:
        return _CATALOG_MEMO[2]

    try:
        raw_data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _empty_catalog()

    data = _sanitize_catalog_shape(raw_data)
    _CATALOG_MEMO = (path_key, st.st_mtime_ns, data)
    return data


def is_catalog_stale(catalog: dict[str, Any] | None = None, *, ttl_seconds: int = CATALOG_TTL_SECONDS) -> bool:
    cat = catalog if catalog is not None else load_cached_catalog()
    raw_ts = cat.get("updated_at")
    if not isinstance(raw_ts, str) or not raw_ts.strip():
        return True
    try:
        dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - dt).total_seconds()
        return age >= ttl_seconds
    except (ValueError, TypeError):
        return True


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        if not math.isfinite(f) or f < 0 or f > 100_000:
            return None
        return round(f, 6)
    except (TypeError, ValueError):
        return None


def _safe_per_token_to_mtok(val: Any) -> float | None:
    """Convert per-token USD strings (e.g. OpenRouter '0.00000022') to $/1M BEFORE rounding."""
    if val is None or isinstance(val, bool):
        return None
    try:
        per_tok = float(val)
        if not math.isfinite(per_tok) or per_tok < 0:
            return None
        per_mtok = per_tok * 1_000_000.0
        if per_mtok > 100_000:
            return None
        return round(per_mtok, 6)
    except (TypeError, ValueError):
        return None


def _parse_models_dev_payload(payload: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(payload, dict):
        raise ValueError("Invalid models.dev JSON root")
    out: dict[str, dict[str, Any]] = {}

    # Process primary first-party vendors so canonical IDs carry authoritative creator pricing
    vendor_order = [v for v in PRIMARY_MODELS_DEV_VENDORS if v in payload] + [
        k for k in payload if k not in PRIMARY_MODELS_DEV_VENDORS
    ]
    for vendor_key in vendor_order:
        pdata = payload.get(vendor_key)
        if not isinstance(pdata, dict):
            continue
        models = pdata.get("models")
        if not isinstance(models, dict):
            continue
        is_primary = vendor_key in PRIMARY_MODELS_DEV_VENDORS
        for mid, mdata in models.items():
            if not isinstance(mdata, dict):
                continue
            cost = mdata.get("cost") if isinstance(mdata.get("cost"), dict) else {}
            in_rate = _safe_float(cost.get("input"))
            out_rate = _safe_float(cost.get("output"))
            cache_read = _safe_float(cost.get("cache_read"))
            cache_write = _safe_float(cost.get("cache_write"))
            limit_obj = mdata.get("limit") if isinstance(mdata.get("limit"), dict) else {}
            ctx = limit_obj.get("context") if isinstance(limit_obj.get("context"), int) else None

            long_ctx: dict[str, Any] | None = None
            over_200k = cost.get("context_over_200k")
            tiers = cost.get("tiers")
            if isinstance(tiers, list) and tiers and isinstance(tiers[0], dict):
                t0 = tiers[0]
                tier_meta = t0.get("tier") if isinstance(t0.get("tier"), dict) else {}
                long_ctx = {
                    "threshold_tokens": tier_meta.get("size") or 200_000,
                    "input": _safe_float(t0.get("input")),
                    "output": _safe_float(t0.get("output")),
                    "cache_read": _safe_float(t0.get("cache_read")),
                }
            elif isinstance(over_200k, dict):
                long_ctx = {
                    "threshold_tokens": 200_000,
                    "input": _safe_float(over_200k.get("input")),
                    "output": _safe_float(over_200k.get("output")),
                    "cache_read": _safe_float(over_200k.get("cache_read")),
                }

            efforts: list[str] = []
            for ropt in mdata.get("reasoning_options") or []:
                if isinstance(ropt, dict) and ropt.get("type") == "effort":
                    for v in ropt.get("values") or []:
                        if isinstance(v, str) and v.strip():
                            efforts.append(v.strip().lower())

            raw_canonical = str(mdata.get("canonical_model_id") or f"{vendor_key}/{mid}").strip().lower()
            norm_key = normalize_version_key(raw_canonical)
            vendor_mid_key = normalize_version_key(f"{vendor_key}/{mid}")

            record = {
                "canonical_id": norm_key,
                "name": str(mdata.get("name") or mid),
                "vendor": vendor_key,
                "input": in_rate,
                "cache_read": cache_read,
                "cache_write": cache_write,
                "output": out_rate,
                "long_context": long_ctx,
                "context_window": ctx,
                "reasoning": bool(mdata.get("reasoning", False)),
                "supported_efforts": efforts,
                "release_date": mdata.get("release_date"),
            }
            if in_rate is not None and out_rate is not None:
                norm_vendor = norm_key.split("/", 1)[0] if "/" in norm_key else vendor_key
                # Prevent secondary marketplace vendors in models.dev from claiming primary creator canonical IDs
                if is_primary and norm_vendor == vendor_key:
                    out[norm_key] = record
                    out[vendor_mid_key] = record
                elif not is_primary and norm_vendor not in PRIMARY_MODELS_DEV_VENDORS and norm_key not in out:
                    out[norm_key] = record
    if not out:
        raise ValueError("models.dev payload yielded 0 valid pricing records")
    return out


def _parse_openrouter_payload(payload: Any) -> dict[str, dict[str, Any]]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise ValueError("Invalid OpenRouter /models JSON structure")
    out: dict[str, dict[str, Any]] = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip().lower()
        if not mid:
            continue
        pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
        in_per_m = _safe_per_token_to_mtok(pricing.get("prompt"))
        out_per_m = _safe_per_token_to_mtok(pricing.get("completion"))
        cache_per_m = _safe_per_token_to_mtok(pricing.get("input_cache_read"))
        if in_per_m is None or out_per_m is None:
            continue
        ctx = item.get("context_length") if isinstance(item.get("context_length"), int) else None
        rec = {
            "id": mid,
            "name": str(item.get("name") or mid),
            "input": in_per_m,
            "cache_read": cache_per_m,
            "output": out_per_m,
            "context_window": ctx,
        }
        out[mid] = rec
        norm_mid = normalize_version_key(mid)
        if norm_mid not in out:
            out[norm_mid] = rec
    if not out:
        raise ValueError("OpenRouter payload yielded 0 valid pricing records")
    return out


def _extract_aa_metric(evals: dict[str, Any], *keys: str) -> float | None:
    for k in keys:
        val = _safe_float(evals.get(k))
        if val is not None:
            return round(val, 2)
    return None


def _fetch_artificial_analysis_records(
    client: httpx.Client,
    api_key: str,
    *,
    prefer_pro: bool = False,
) -> tuple[dict[str, dict[str, Any]], str, int]:
    """Fetch paginated Artificial Analysis v2 records (defaults to Free Tier `/api/v2/language/models/free`)."""
    headers = {"x-api-key": api_key, "Accept": "application/json"}
    endpoint = AA_PRO_MODELS_URL if prefer_pro else AA_FREE_MODELS_URL
    tier_used = "pro" if prefer_pro else "free"

    records: dict[str, dict[str, Any]] = {}
    unique_slugs: set[str] = set()
    page = 1
    max_pages = 25
    completed_pagination = False
    while page <= max_pages:
        resp = client.get(endpoint, headers=headers, params={"page": page, "page_size": 200})
        if resp.status_code == 403 and endpoint == AA_PRO_MODELS_URL:
            endpoint = AA_FREE_MODELS_URL
            tier_used = "free"
            resp = client.get(endpoint, headers=headers, params={"page": page, "page_size": 200})
        if resp.status_code in {301, 302, 303, 307, 308}:
            # Never follow redirects that could forward x-api-key across origins
            raise ValueError("redirect_blocked")
        if resp.status_code == 401:
            raise PermissionError("invalid_key")
        if resp.status_code == 403:
            raise PermissionError("forbidden_tier")
        resp.raise_for_status()

        body = resp.json()
        items = body.get("data") if isinstance(body, dict) else (body if isinstance(body, list) else [])
        if not isinstance(items, list):
            raise ValueError("Unexpected Artificial Analysis JSON data envelope")
        if isinstance(body, dict) and isinstance(body.get("tier"), str):
            tier_used = body["tier"].strip().lower() or tier_used

        for item in items:
            if not isinstance(item, dict):
                continue
            slug = str(item.get("slug") or item.get("id") or "").strip().lower()
            if not slug:
                continue
            creator_obj = item.get("model_creator") if isinstance(item.get("model_creator"), dict) else {}
            creator_name = str(creator_obj.get("name") or creator_obj.get("slug") or "").strip().lower()
            vendor = CREATOR_TO_VENDOR.get(creator_name, creator_name.replace(" ", "-"))
            evals = item.get("evaluations") if isinstance(item.get("evaluations"), dict) else {}
            perf = (
                item.get("performance_v3")
                if isinstance(item.get("performance_v3"), dict)
                else (item.get("performance") if isinstance(item.get("performance"), dict) else {})
            )
            pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}

            coding_idx = _extract_aa_metric(
                evals,
                "artificial_analysis_coding_index",
                "coding_index",
                "livecodebench",
            )
            engineering_idx = _extract_aa_metric(
                evals,
                "artificial_analysis_engineering_index",
                "engineering_index",
            )
            intel_idx = _extract_aa_metric(
                evals,
                "artificial_analysis_intelligence_index",
                "intelligence_index",
            )
            agentic_idx = _extract_aa_metric(
                evals,
                "artificial_analysis_agentic_index",
                "agentic_index",
                "agentic_coding_index",
            )
            tps = _extract_aa_metric(
                perf,
                "mean_output_tokens_per_second",
                "median_output_tokens_per_second",
                "output_tokens_per_second",
            )
            rec = {
                "aa_slug": slug,
                "name": str(item.get("name") or slug),
                "creator": creator_name,
                "coding_index": coding_idx,
                "engineering_index": engineering_idx,
                "intelligence_index": intel_idx,
                "agentic_index": agentic_idx,
                "output_tokens_per_second": tps,
                "price_1m_input": _safe_float(pricing.get("price_1m_input_tokens")),
                "price_1m_output": _safe_float(pricing.get("price_1m_output_tokens")),
            }
            unique_slugs.add(slug)
            norm_slug = normalize_version_key(slug)
            records[norm_slug] = rec
            if vendor:
                records[normalize_version_key(f"{vendor}/{slug}")] = rec

        pag = (
            body.get("pagination")
            if isinstance(body, dict) and isinstance(body.get("pagination"), dict)
            else (body if isinstance(body, dict) else {})
        )
        has_more = bool(pag.get("has_more"))
        total_pages = int(pag.get("total_pages") or 1)
        if not has_more and page >= total_pages:
            completed_pagination = True
            break
        page += 1

    if not completed_pagination:
        raise ValueError("incomplete_pagination")
    if not records:
        raise ValueError("empty_catalog")

    return records, tier_used, len(unique_slugs)


def _classify_safe_sync_error(exc: Exception) -> str:
    """Return a fixed, secret-free diagnostic code so raw header/key values never reach disk or APIs."""
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"http_{exc.response.status_code}"
    if isinstance(exc, ValueError):
        code = str(exc).strip().lower()
        if code in {"redirect_blocked", "incomplete_pagination", "empty_catalog"}:
            return code
        return "invalid_payload"
    return "network_error"


def refresh_model_catalog(*, force: bool = False, timeout_seconds: float = 8.0) -> dict[str, Any]:
    """Refresh `model_catalog.json` from models.dev, OpenRouter, and Artificial Analysis v2 (Free by default).

    Non-blocking single-flight across threads and processes (`LOCK_NB`); degrades independently per source so
    temporary network errors or an unconfigured AA key never wipe cached data or stall delegation workers.
    """
    global _CATALOG_MEMO
    if not _REFRESH_LOCK.acquire(blocking=False):
        return load_cached_catalog()
    try:
        lock_path = _get_catalog_lock_path()
        with open(lock_path, "a+", encoding="utf-8") as lock_fh:
            try:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return load_cached_catalog()
            try:
                current = load_cached_catalog()
                aa_key = read_hub_only_secret("ARTIFICIAL_ANALYSIS_API_KEY")
                key_fp = hashlib.sha256(aa_key.encode("utf-8")).hexdigest()[:10] if aa_key else ""
                prev_aa_meta = (current.get("sources") or {}).get("artificial_analysis") or {}
                aa_key_just_added = bool(aa_key and prev_aa_meta.get("status") == "unconfigured")

                if not force and not is_catalog_stale(current) and not aa_key_just_added:
                    return current

                now_iso = datetime.now(UTC).isoformat()
                next_cat: dict[str, Any] = {
                    "schema_version": 1,
                    "updated_at": current.get("updated_at"),
                    "sources": dict(current.get("sources") or {}),
                    "models_dev": dict(current.get("models_dev") or {}),
                    "openrouter": dict(current.get("openrouter") or {}),
                    "artificial_analysis": dict(current.get("artificial_analysis") or {}),
                }

                any_updated = False
                with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as public_client:
                    # 1. models.dev (public, zero-key)
                    try:
                        r_md = public_client.get(MODELS_DEV_URL, headers={"Accept": "application/json"})
                        r_md.raise_for_status()
                        parsed_md = _parse_models_dev_payload(r_md.json())
                        next_cat["models_dev"] = parsed_md
                        next_cat["sources"]["models_dev"] = {
                            "status": "live",
                            "updated_at": now_iso,
                            "item_count": len(parsed_md),
                            "error": "",
                        }
                        any_updated = True
                    except Exception as exc:
                        prev_md = next_cat["sources"].get("models_dev") or {}
                        next_cat["sources"]["models_dev"] = {
                            "status": "stale" if next_cat["models_dev"] else "error",
                            "updated_at": prev_md.get("updated_at"),
                            "item_count": len(next_cat["models_dev"]),
                            "error": _classify_safe_sync_error(exc),
                        }

                    # 2. OpenRouter /api/v1/models (public, zero-key)
                    try:
                        r_or = public_client.get(OPENROUTER_MODELS_URL, headers={"Accept": "application/json"})
                        r_or.raise_for_status()
                        parsed_or = _parse_openrouter_payload(r_or.json())
                        next_cat["openrouter"] = parsed_or
                        next_cat["sources"]["openrouter"] = {
                            "status": "live",
                            "updated_at": now_iso,
                            "item_count": len(parsed_or),
                            "error": "",
                        }
                        any_updated = True
                    except Exception as exc:
                        prev_or = next_cat["sources"].get("openrouter") or {}
                        next_cat["sources"]["openrouter"] = {
                            "status": "stale" if next_cat["openrouter"] else "error",
                            "updated_at": prev_or.get("updated_at"),
                            "item_count": len(next_cat["openrouter"]),
                            "error": _classify_safe_sync_error(exc),
                        }

                # 3. Artificial Analysis API v2 (Free Tier by default; isolated Hub-only key, redirects disabled)
                if not aa_key:
                    next_cat["sources"]["artificial_analysis"] = {
                        "status": "unconfigured",
                        "updated_at": prev_aa_meta.get("updated_at"),
                        "item_count": len(next_cat["artificial_analysis"]),
                        "tier": "free",
                        "error": "",
                    }
                elif (
                    not force
                    and prev_aa_meta.get("status") == "invalid_key"
                    and prev_aa_meta.get("key_fp") == key_fp
                ):
                    pass
                else:
                    prefer_pro = read_hub_only_secret("ARTIFICIAL_ANALYSIS_TIER").lower() == "pro"
                    try:
                        with httpx.Client(timeout=timeout_seconds, follow_redirects=False) as aa_client:
                            aa_records, tier_used, aa_unique_count = _fetch_artificial_analysis_records(
                                aa_client, aa_key, prefer_pro=prefer_pro
                            )
                        next_cat["artificial_analysis"] = aa_records
                        next_cat["sources"]["artificial_analysis"] = {
                            "status": "live",
                            "updated_at": now_iso,
                            "item_count": aa_unique_count,
                            "tier": tier_used,
                            "key_fp": key_fp,
                            "error": "",
                        }
                        any_updated = True
                    except PermissionError as pexc:
                        next_cat["sources"]["artificial_analysis"] = {
                            "status": str(pexc),
                            "updated_at": prev_aa_meta.get("updated_at"),
                            "item_count": len(next_cat["artificial_analysis"]),
                            "tier": "free",
                            "key_fp": key_fp,
                            "error": "Verify ARTIFICIAL_ANALYSIS_API_KEY in ~/.config/kadvora-pm/.env",
                        }
                    except Exception as exc:
                        next_cat["sources"]["artificial_analysis"] = {
                            "status": "stale" if next_cat["artificial_analysis"] else "error",
                            "updated_at": prev_aa_meta.get("updated_at"),
                            "item_count": len(next_cat["artificial_analysis"]),
                            "tier": prev_aa_meta.get("tier", "free"),
                            "key_fp": key_fp,
                            "error": _classify_safe_sync_error(exc),
                        }

                if any_updated or not next_cat.get("updated_at"):
                    next_cat["updated_at"] = now_iso

                cat_path = get_catalog_path()
                tmp_path = cat_path.with_suffix(".json.tmp")
                tmp_path.write_text(json.dumps(next_cat, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp_path, cat_path)
                _CATALOG_MEMO = None
                return load_cached_catalog()
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
    finally:
        _REFRESH_LOCK.release()


def lookup_catalog_intelligence(
    provider_id: str,
    model_id: str,
    *,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve deterministic catalog pricing, context window, and Artificial Analysis benchmarks for `(provider_id, model_id)`."""
    ident: ResolvedModelIdentity = resolve_model_identity(provider_id, model_id)
    cat = catalog if catalog is not None else load_cached_catalog()
    md_map: dict[str, Any] = cat.get("models_dev") or {}
    or_map: dict[str, Any] = cat.get("openrouter") or {}
    aa_map: dict[str, Any] = cat.get("artificial_analysis") or {}

    pid = ident.provider_id
    norm_can = normalize_version_key(ident.canonical_id)
    norm_exec = normalize_version_key(ident.execution_id)

    # Commercial-route-aware pricing lookup (never apply OpenRouter rates to Lutheos/OpenUncensored)
    pricing_entry: dict[str, Any] | None = None
    pricing_source = ""
    is_openrouter_route = pid == "openrouter" or (
        pid == "opencode" and norm_exec.startswith("openrouter/")
    )
    is_isolated_third_party_api = pid in {"lutheos", "openuncensored"} or (
        pid == "opencode" and norm_exec.startswith(("lutheos/", "openuncensored/"))
    )

    if is_openrouter_route:
        or_key = norm_exec.removeprefix("openrouter/") if pid == "opencode" else norm_exec
        cand = or_map.get(or_key) or or_map.get(norm_can)
        if isinstance(cand, dict) and cand.get("input") is not None and cand.get("output") is not None:
            pricing_entry = {
                "input": cand["input"],
                "cache_read": cand.get("cache_read"),
                "output": cand["output"],
            }
            pricing_source = "openrouter_live"

    if pricing_entry is None and not is_isolated_third_party_api and not ident.has_modified_weights:
        md_cand = md_map.get(norm_can)
        if isinstance(md_cand, dict) and md_cand.get("input") is not None and md_cand.get("output") is not None:
            pricing_entry = {
                "input": md_cand["input"],
                "cache_read": md_cand.get("cache_read"),
                "output": md_cand["output"],
                "long_context": md_cand.get("long_context"),
            }
            pricing_source = "models.dev"

    # Context window
    md_meta = md_map.get(norm_can) if isinstance(md_map.get(norm_can), dict) else {}
    or_meta = or_map.get(norm_can) if isinstance(or_map.get(norm_can), dict) else {}
    context_window = md_meta.get("context_window") or or_meta.get("context_window")

    # Artificial Analysis benchmarks (strictly blocked from inheriting stock scores onto abliterated/uncensored variants)
    aa_entry: dict[str, Any] | None = None
    if ident.has_modified_weights:
        exact_aa = aa_map.get(norm_exec) or aa_map.get(norm_can)
        if isinstance(exact_aa, dict) and any(
            mod in str(exact_aa.get("aa_slug") or "") for mod in ("abliterated", "uncensored")
        ):
            aa_entry = exact_aa
    else:
        can_vendor = norm_can.split("/", 1)[0] if "/" in norm_can else ""
        tail_slug = norm_can.split("/", 1)[1] if "/" in norm_can else norm_can
        exec_clean = norm_exec.removesuffix(":batch").removesuffix(":free").removesuffix(":tee")
        if pid == "opencode" and "/" in exec_clean:
            first_seg, rest = exec_clean.split("/", 1)
            if first_seg in {"lutheos", "openuncensored", "openrouter", "opencode"}:
                exec_clean = rest
        exec_tail = exec_clean.split("/", 1)[1] if "/" in exec_clean else exec_clean

        # Check effort-preserved execution slug first (e.g. `gemini-4-neon-high`), then canonical base, then dateless snapshot
        candidate_keys: list[str] = []
        for raw_cand in (
            f"{can_vendor}/{exec_tail}" if can_vendor and exec_tail else "",
            exec_clean,
            exec_tail,
            f"{can_vendor}/{tail_slug}-{ident.fixed_effort}" if can_vendor and ident.fixed_effort else "",
            f"{tail_slug}-{ident.fixed_effort}" if ident.fixed_effort else "",
            norm_can,
            tail_slug,
        ):
            if raw_cand and raw_cand not in candidate_keys:
                candidate_keys.append(raw_cand)
            dateless = _DATE_SNAPSHOT_RE.sub("", raw_cand) if raw_cand else ""
            if dateless and dateless not in candidate_keys:
                candidate_keys.append(dateless)

        for ckey in candidate_keys:
            cand = aa_map.get(ckey)
            if isinstance(cand, dict):
                aa_entry = cand
                break

    return {
        "identity": ident,
        "pricing": pricing_entry,
        "pricing_source": pricing_source,
        "context_window": context_window,
        "aa": (
            {
                "slug": aa_entry.get("aa_slug"),
                "coding_index": aa_entry.get("coding_index"),
                "engineering_index": aa_entry.get("engineering_index"),
                "intelligence_index": aa_entry.get("intelligence_index"),
                "agentic_index": aa_entry.get("agentic_index"),
                "output_tokens_per_second": aa_entry.get("output_tokens_per_second"),
            }
            if isinstance(aa_entry, dict)
            else None
        ),
    }


def sanitize_public_catalog_sources(raw_sources: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Strip internal fields (`key_fp`) before exposing catalog source status over API/CLI/MCP."""
    out: dict[str, dict[str, Any]] = {}
    for k, v in (raw_sources or {}).items():
        if isinstance(v, dict):
            out[str(k)] = {sk: sv for sk, sv in v.items() if sk != "key_fp"}
    return out


def get_catalog_status_summary(
    *,
    roster_models: list[tuple[str, str]] | None = None,
    custom_pricing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build UI/CLI status summary of the 24h catalog and active roster model intelligence."""
    cat = load_cached_catalog()
    sources = sanitize_public_catalog_sources(cat.get("sources"))
    eff_custom = custom_pricing if custom_pricing is not None else load_custom_pricing()
    entries: list[dict[str, Any]] = []
    if roster_models:
        from .pricing import resolve_effective_rates

        seen: set[tuple[str, str]] = set()
        for pid, mid in roster_models:
            if not mid or (pid, mid) in seen:
                continue
            seen.add((pid, mid))
            info = lookup_catalog_intelligence(pid, mid, catalog=cat)
            ident: ResolvedModelIdentity = info["identity"]
            rates = resolve_effective_rates(mid, provider_id=pid, custom_pricing=eff_custom, catalog=cat)
            entries.append(
                {
                    "provider": pid,
                    "model": mid,
                    "canonical_id": ident.canonical_id,
                    "family": ident.family,
                    "tier": ident.task_tier,
                    "identity_confidence": ident.identity_confidence,
                    "has_modified_weights": ident.has_modified_weights,
                    "context_window": info["context_window"],
                    "pricing_per_1m": rates,
                    "aa": info["aa"],
                }
            )
    return {
        "updated_at": cat.get("updated_at"),
        "stale": is_catalog_stale(cat),
        "ttl_hours": CATALOG_TTL_SECONDS // 3600,
        "sources": sources,
        "models": entries,
    }
