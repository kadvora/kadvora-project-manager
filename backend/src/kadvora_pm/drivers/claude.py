"""Anthropic Claude Code CLI (`claude -p --output-format stream-json`) driver."""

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

CLAUDE_SUBAGENT_TOOLS = {"Task", "Agent", "dispatch_agent"}


class ClaudeDriver(BaseDriver):
    provider_id = "claude"
    supports_resume = True
    supports_readonly = True
    supports_streaming = True
    supports_parallel_sessions = True

    def build_command(self, spec: RunSpec) -> list[str]:
        autonomy = (spec.autonomy_profile or "project_autonomous").strip().lower()
        is_readonly = spec.isolation == "readonly" or spec.mode == "plan"
        if is_readonly:
            perm = "plan"
        elif autonomy == "project_autonomous":
            perm = "dontAsk"
        else:
            perm = "acceptEdits"

        cmd = [
            "claude",
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
        ]
        if not is_readonly and autonomy == "full_auto":
            cmd.append("--dangerously-skip-permissions")
        else:
            cmd.extend(["--permission-mode", perm])
        if spec.model:
            cmd.extend(["--model", spec.model])
        if spec.resume_session_id:
            cmd.extend(["--resume", spec.resume_session_id])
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
        session_id = _first_str(obj, "session_id", "sessionId")
        usage = extract_usage_fields(obj)
        events: list[ParsedEvent] = []

        if ev_type == "system":
            events.append(
                ParsedEvent(
                    kind="status",
                    title=f"Claude Code ({obj.get('subtype', 'init')})",
                    session_id=session_id,
                    payload=obj,
                )
            )
            return events

        if ev_type == "assistant":
            msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
            msg_usage = extract_usage_fields(msg)
            combined_usage = {**usage, **msg_usage}
            content = msg.get("content")
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    btype = str(block.get("type") or "")
                    if btype == "thinking":
                        events.append(
                            ParsedEvent(
                                kind="thinking",
                                title="Thinking (Claude)",
                                session_id=session_id,
                                payload={"text": str(block.get("thinking") or "")[:600]},
                            )
                        )
                    elif btype == "tool_use":
                        tname = str(block.get("name") or "tool")
                        kind = "subagent_spawn" if tname in CLAUDE_SUBAGENT_TOOLS else "tool_call"
                        events.append(
                            ParsedEvent(
                                kind=kind,
                                title=f"Spawned subagent ({tname})" if kind == "subagent_spawn" else f"Tool: {tname}",
                                session_id=session_id,
                                payload={"tool": tname, "input": block.get("input", {})},
                            )
                        )
                    elif btype == "text":
                        txt = str(block.get("text") or "")
                        if txt:
                            events.append(
                                ParsedEvent(
                                    kind="text",
                                    title="Claude response",
                                    text_delta=txt,
                                    session_id=session_id,
                                    **combined_usage,
                                )
                            )
            elif combined_usage:
                events.append(ParsedEvent(kind="metrics", title="Claude usage", session_id=session_id, **combined_usage))
            return events

        if ev_type == "result":
            is_err = bool(obj.get("is_error"))
            result_txt = str(obj.get("result") or "")
            events.append(
                ParsedEvent(
                    kind="error" if is_err else "done",
                    title="Claude Code error" if is_err else "Completed (Claude Code)",
                    final_summary=result_txt,
                    is_error=is_err,
                    session_id=session_id,
                    payload={"subtype": obj.get("subtype"), "num_turns": obj.get("num_turns")},
                    **usage,
                )
            )
            return events

        return events


def _first_str(obj: dict[str, Any], *keys: str) -> str | None:
    for k in keys:
        val = obj.get(k)
        if isinstance(val, str) and val.strip():
            return val
    return None
