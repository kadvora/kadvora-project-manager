"""OpenCode CLI (`opencode run --format json`) driver with session resume."""

from __future__ import annotations

import json
from typing import Any

from .base import (
    BaseDriver,
    ParsedEvent,
    RunSpec,
    apply_readonly_headless_guardrail,
    extract_usage_fields,
)


class OpenCodeDriver(BaseDriver):
    provider_id = "opencode"
    supports_resume = True
    supports_readonly = True
    supports_streaming = True
    supports_parallel_sessions = True

    def build_command(self, spec: RunSpec) -> list[str]:
        cmd = ["opencode", "run", "--format", "json"]
        if spec.model:
            cmd.extend(["--model", spec.model])
        if spec.isolation == "readonly" or spec.mode == "plan":
            cmd.extend(["--agent", "plan"])
        if spec.resume_session_id:
            cmd.extend(["--session", spec.resume_session_id])
        cmd.append(apply_readonly_headless_guardrail(spec))
        return cmd

    def parse_line(self, line: str) -> list[ParsedEvent]:
        stripped = line.strip()
        if not stripped:
            return []
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            return [ParsedEvent(kind="text", title="stdout", text_delta=stripped)]

        if not isinstance(obj, dict):
            return []

        ev_type = str(obj.get("type") or "").lower()
        session_id = _first_str(obj, "sessionID", "session_id")
        part = obj.get("part") if isinstance(obj.get("part"), dict) else {}
        usage = extract_usage_fields(part or obj)

        if ev_type == "step_start":
            return [ParsedEvent(kind="status", title="Paso iniciado (OpenCode)", session_id=session_id, payload=obj)]

        if ev_type == "tool_use":
            tname = str(part.get("tool") or obj.get("tool") or "tool")
            return [
                ParsedEvent(
                    kind="tool_call",
                    title=f"Tool: {tname}",
                    session_id=session_id,
                    payload=part or obj,
                )
            ]

        if ev_type == "text":
            txt = str(part.get("text") or obj.get("text") or "")
            if txt:
                return [
                    ParsedEvent(
                        kind="text",
                        title="Respuesta OpenCode",
                        text_delta=txt,
                        session_id=session_id,
                    )
                ]

        if ev_type == "step_finish":
            return [
                ParsedEvent(
                    kind="metrics",
                    title="Paso finalizado (OpenCode)",
                    session_id=session_id,
                    payload=part,
                    **usage,
                )
            ]

        if ev_type == "error":
            msg = str(obj.get("error") or obj.get("message") or "Error en OpenCode")
            return [ParsedEvent(kind="error", title=msg[:140], is_error=True, session_id=session_id, payload=obj)]

        return []


def _first_str(obj: dict[str, Any], *keys: str) -> str | None:
    for k in keys:
        val = obj.get(k)
        if isinstance(val, str) and val.strip():
            return val
    return None
