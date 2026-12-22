"""Generic OpenAI-compatible HTTP streaming driver for separate API providers (OpenRouter, Lutheos, OpenUncensored, custom)."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator, Mapping

import httpx

from ..security import validate_api_key_env, validate_provider_url
from .base import BaseDriver, ParsedEvent, RunSpec, extract_usage_fields


class OpenAICompatDriver(BaseDriver):
    is_api_driver = True
    supports_resume = False
    supports_readonly = True
    supports_streaming = True
    supports_parallel_sessions = True

    def __init__(
        self,
        *,
        provider_id: str,
        display_name: str,
        base_url: str,
        api_key_env: str,
        api_key_env_fallbacks: list[str] | None = None,
        default_model: str = "",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.display_name = display_name
        self.base_url = base_url.rstrip("/")
        self.api_key_env = api_key_env
        self.api_key_env_fallbacks = list(api_key_env_fallbacks or [])
        self.default_model = default_model
        self.extra_headers = dict(extra_headers or {})

    @property
    def completions_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def resolve_api_key(self, env: Mapping[str, str] | None = None) -> tuple[str, str]:
        """Return (api_key_value, matched_env_name) checking primary env var and fallbacks."""
        source = env if env is not None else os.environ
        candidates = [self.api_key_env, *self.api_key_env_fallbacks]
        for env_name in candidates:
            if not env_name:
                continue
            try:
                validate_api_key_env(env_name)
            except ValueError:
                continue
            val = str(source.get(env_name, "") or "").strip()
            if val:
                return val, env_name
            # Also check os.environ if spec.extra_env didn't carry it
            if env is not None:
                fallback_val = os.environ.get(env_name, "").strip()
                if fallback_val:
                    return fallback_val, env_name
        return "", self.api_key_env

    def build_command(self, spec: RunSpec) -> list[str]:
        return []

    def parse_line(self, line: str) -> list[ParsedEvent]:
        return []

    async def stream_api(self, spec: RunSpec) -> AsyncIterator[ParsedEvent]:
        api_key, _ = self.resolve_api_key(spec.extra_env or None)
        if not api_key:
            env_hint = (
                f"{self.api_key_env} (or {', '.join(self.api_key_env_fallbacks)})"
                if self.api_key_env_fallbacks
                else self.api_key_env
            )
            yield ParsedEvent(
                kind="error",
                title=f"{self.api_key_env} not configured ({self.display_name})",
                is_error=True,
                payload={
                    "provider": self.provider_id,
                    "error": f"Set {env_hint} in ~/.config/kadvora-pm/.env and run `pm restart`.",
                },
            )
            return

        if not self.base_url:
            yield ParsedEvent(
                kind="error",
                title=f"Base URL not configured for {self.display_name}",
                is_error=True,
                payload={"provider": self.provider_id, "error": "Configure base_url in roster.yaml."},
            )
            return

        try:
            validate_provider_url(self.base_url, resolve_dns=True)
        except ValueError as exc:
            yield ParsedEvent(
                kind="error",
                title=f"URL blocked for security ({self.display_name})",
                is_error=True,
                payload={"provider": self.provider_id, "error": str(exc)},
            )
            return

        model = (spec.model or self.default_model).strip()
        if not model:
            yield ParsedEvent(
                kind="error",
                title=f"Model not specified for {self.display_name}",
                is_error=True,
                payload={"provider": self.provider_id, "error": "Select a model or set default_model."},
            )
            return
        from ..config import load_roster
        from ..routing import is_retired_model

        if is_retired_model(model, roster=load_roster()):
            yield ParsedEvent(
                kind="error",
                title=f"Retired model blocked ({model})",
                is_error=True,
                payload={"provider": self.provider_id, "error": f"Model '{model}' is retired."},
            )
            return

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            **self.extra_headers,
        }
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": spec.prompt}],
            "max_tokens": max(4096, spec.max_tokens),
            "stream": True,
            "stream_options": {"include_usage": True},
        }

        yield ParsedEvent(
            kind="status",
            title=f"Connecting to {self.display_name} ({model})",
            payload={"provider": self.provider_id, "base_url": self.base_url, "model": model},
        )

        chunks: list[str] = []
        last_usage: dict[str, int | float] = {}
        try:
            async with httpx.AsyncClient(timeout=spec.timeout_seconds, follow_redirects=False) as client:
                async with client.stream("POST", self.completions_url, headers=headers, json=payload) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", errors="replace")[:500]
                        yield ParsedEvent(
                            kind="error",
                            title=f"{self.display_name} HTTP {resp.status_code}",
                            is_error=True,
                            payload={"status_code": resp.status_code, "body": body},
                        )
                        return

                    content_type = (resp.headers.get("content-type") or "").lower()
                    if "application/json" in content_type and "event-stream" not in content_type:
                        raw_body = (await resp.aread()).decode("utf-8", errors="replace")
                        try:
                            obj = json.loads(raw_body)
                        except json.JSONDecodeError:
                            obj = {}
                        usage = extract_usage_fields(obj)
                        if usage:
                            last_usage.update(usage)
                        choices = obj.get("choices") or []
                        if choices and isinstance(choices[0], dict):
                            msg = choices[0].get("message") or {}
                            content = msg.get("content")
                            if isinstance(content, str) and content:
                                chunks.append(content)
                                yield ParsedEvent(kind="text", title="delta", text_delta=content)
                    else:
                        async for raw_line in resp.aiter_lines():
                            line = raw_line.strip()
                            if not line or not line.startswith("data:"):
                                continue
                            data_str = line[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                obj = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue

                            usage = extract_usage_fields(obj)
                            if usage:
                                last_usage.update(usage)

                            choices = obj.get("choices") or []
                            if choices and isinstance(choices[0], dict):
                                delta = choices[0].get("delta") or {}
                                reasoning = delta.get("reasoning") or delta.get("reasoning_content")
                                if isinstance(reasoning, str) and reasoning:
                                    yield ParsedEvent(
                                        kind="thinking",
                                        title="Thinking",
                                        payload={"text": reasoning[:400]},
                                    )
                                content = delta.get("content")
                                if isinstance(content, str) and content:
                                    chunks.append(content)
                                    yield ParsedEvent(kind="text", title="delta", text_delta=content)

            full_text = "".join(chunks)
            yield ParsedEvent(
                kind="done",
                title=f"Completed ({self.display_name})",
                final_summary=full_text,
                input_tokens=int(last_usage["input_tokens"]) if "input_tokens" in last_usage else None,
                output_tokens=int(last_usage["output_tokens"]) if "output_tokens" in last_usage else None,
                cached_tokens=int(last_usage["cached_tokens"]) if "cached_tokens" in last_usage else None,
                cost_usd=float(last_usage["cost_usd"]) if "cost_usd" in last_usage else None,
            )
        except Exception as exc:
            yield ParsedEvent(
                kind="error",
                title=f"{self.display_name} error: {exc}",
                is_error=True,
                payload={"provider": self.provider_id, "error": str(exc)},
            )
