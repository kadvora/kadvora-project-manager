"""OpenAI Codex CLI (`codex exec --json`) driver with session resume."""

from __future__ import annotations

import json
from typing import Any

from ..model_identity import read_codex_local_model_capabilities
from .base import (
    BaseDriver,
    ParsedEvent,
    RunSpec,
    apply_readonly_headless_guardrail,
    extract_usage_fields,
)

# Immutable constant map prevents arbitrary TOML injection into `codex exec -c ...`
CODEX_EFFORT_OVERRIDES: dict[str, str] = {
    "low": 'model_reasoning_effort="low"',
    "medium": 'model_reasoning_effort="medium"',
    "high": 'model_reasoning_effort="high"',
    "xhigh": 'model_reasoning_effort="xhigh"',
}


class CodexDriver(BaseDriver):
    provider_id = "codex"
    supports_resume = True
    supports_readonly = True
    supports_streaming = True
    supports_parallel_sessions = True

    def build_command(self, spec: RunSpec) -> list[str]:
        autonomy = (spec.autonomy_profile or "project_autonomous").strip().lower()
        is_readonly = spec.isolation == "readonly" or spec.mode == "plan"
        # Permission and subagent-disable flags belong to exec and must precede the resume subcommand.
        # Note: in Codex CLI, `features.multi_agent_v2` in ~/.codex/config.toml takes precedence over
        # `--no-subagents`, so delegated terminal workers disable both flags explicitly.
        cmd = ["codex", "exec"]
        if is_readonly:
            cmd.extend(["--sandbox", "read-only"])
        elif autonomy == "project_autonomous":
            # Automatic review implies workspace-write and conflicts with --sandbox.
            cmd.append("--approve-for-me")
        elif autonomy == "full_auto":
            cmd.append("--dangerously-bypass-approvals-and-sandbox")
        else:
            cmd.extend(["--sandbox", "workspace-write"])

        # Codex CLI rejects `--no-subagents` on `exec resume` ("--no-subagents require a fresh local exec prompt"),
        # while `--disable multi_agent --disable multi_agent_v2` disables subagents cleanly on both fresh and resumed turns.
        if not spec.resume_session_id:
            cmd.append("--no-subagents")
        cmd.extend(["--disable", "multi_agent", "--disable", "multi_agent_v2"])

        eff = (spec.effort or "").strip().lower()
        if spec.explicit_effort and eff and eff != "inherit":
            if eff not in CODEX_EFFORT_OVERRIDES:
                allowed_list = ", ".join(CODEX_EFFORT_OVERRIDES)
                raise ValueError(f"Unsupported Codex reasoning effort '{spec.effort}'. Allowed: {allowed_list}, inherit.")
            local_caps = read_codex_local_model_capabilities()
            model_key = (spec.model or "").strip().lower()
            if model_key and model_key in local_caps:
                supported = local_caps[model_key].get("supported_efforts") or []
                if supported and eff not in supported:
                    raise ValueError(
                        f"Codex model '{spec.model}' does not support effort '{eff}' (supported: {', '.join(supported)})."
                    )
            cmd.extend(["-c", CODEX_EFFORT_OVERRIDES[eff]])

        if spec.resume_session_id:
            cmd.extend(["resume", spec.resume_session_id])
        cmd.append("--json")
        if spec.model:
            cmd.extend(["--model", spec.model])
        cmd.extend(["--", apply_readonly_headless_guardrail(spec)])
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
                    title="Codex session started",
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
                        title="Thinking (Codex)",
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
                            title="Codex message",
                            text_delta=text,
                            final_summary=text if ev_type == "item.completed" else None,
                            session_id=session_id,
                        )
                    ]

        if ev_type in {"turn.completed", "completed"}:
            return [
                ParsedEvent(
                    kind="done",
                    title="Codex turn completed",
                    session_id=session_id,
                    payload=obj,
                    **usage,
                )
            ]

        if ev_type in {"error", "turn.failed"}:
            msg = _first_str(obj, "message", "error") or "Codex error"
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
