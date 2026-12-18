"""OpenAI Codex CLI (`codex exec --json`) driver with session resume."""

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


class CodexDriver(BaseDriver):
    provider_id = "codex"
    supports_resume = True
    supports_readonly = True
    supports_streaming = True
    supports_parallel_sessions = True

    def build_command(self, spec: RunSpec) -> list[str]:
        autonomy = (spec.autonomy_profile or "project_autonomous").strip().lower()
        is_readonly = spec.isolation == "readonly" or spec.mode == "plan"
        sandbox_mode = "read-only" if is_readonly else "workspace-write"
        effective_prompt = apply_readonly_headless_guardrail(spec)
        if spec.resume_session_id:
            cmd = ["codex", "exec", "resume", spec.resume_session_id, "--json"]
            if not is_readonly and autonomy == "full_auto":
                cmd.append("--dangerously-bypass-approvals-and-sandbox")
            else:
                # `codex exec resume` rejects `--sandbox` after `resume`; global `-c sandbox_mode=...` applies cleanly
                cmd.extend(["-c", f'sandbox_mode="{sandbox_mode}"'])
                if not is_readonly and autonomy == "project_autonomous":
                    cmd.append("--full-auto")
            if spec.model:
                cmd.extend(["--model", spec.model])
            cmd.extend(["--", effective_prompt])
            return cmd

        if not is_readonly and autonomy == "full_auto":
            cmd = ["codex", "exec", "--json", "--dangerously-bypass-approvals-and-sandbox"]
        else:
            cmd = ["codex", "exec", "--json", "--sandbox", sandbox_mode]
            if not is_readonly and autonomy == "project_autonomous":
                cmd.append("--full-auto")
        if spec.model:
            cmd.extend(["--model", spec.model])
        cmd.extend(["--", effective_prompt])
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
        session_id = _first_str(obj, "thread_id", "session_id")
        usage = extract_usage_fields(obj)

        if ev_type in {"thread.started", "session.started"}:
            return [
                ParsedEvent(
                    kind="status",
                    title="Sesión Codex iniciada",
                    session_id=session_id,
                    payload=obj,
                )
            ]

        if ev_type in {"item.started", "item.updated", "item.completed"}:
            item = obj.get("item") if isinstance(obj.get("item"), dict) else {}
            item_type = str(item.get("type") or "").lower()
            if item_type == "reasoning":
                return [
                    ParsedEvent(
                        kind="thinking",
                        title="Razonando (Codex)",
                        payload={"text": str(item.get("text") or "")[:600]},
                        session_id=session_id,
                    )
                ]
            if item_type in {"command_execution", "mcp_tool_call", "file_change"}:
                label = str(item.get("command") or item.get("tool") or item_type)[:120]
                kind = "tool_result" if ev_type == "item.completed" else "tool_call"
                return [
                    ParsedEvent(
                        kind=kind,
                        title=f"{item_type}: {label}",
                        session_id=session_id,
                        payload=item,
                    )
                ]
            if item_type in {"agent_message", "message"}:
                text = str(item.get("text") or "")
                if text:
                    return [
                        ParsedEvent(
                            kind="text",
                            title="Mensaje Codex",
                            text_delta=text,
                            final_summary=text if ev_type == "item.completed" else None,
                            session_id=session_id,
                        )
                    ]

        if ev_type in {"turn.completed", "completed"}:
            return [
                ParsedEvent(
                    kind="done",
                    title="Turno Codex completado",
                    session_id=session_id,
                    payload=obj,
                    **usage,
                )
            ]

        if ev_type in {"error", "turn.failed"}:
            msg = _first_str(obj, "message", "error") or "Error en Codex"
            return [ParsedEvent(kind="error", title=msg[:140], is_error=True, session_id=session_id, payload=obj)]

        if usage or session_id:
            return [ParsedEvent(kind="metrics", title=ev_type or "codex", session_id=session_id, payload=obj, **usage)]
        return []


def _first_str(obj: dict[str, Any], *keys: str) -> str | None:
    for k in keys:
        val = obj.get(k)
        if isinstance(val, str) and val.strip():
            return val
    return None
