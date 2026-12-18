"""Google Antigravity CLI (`agy`) driver with native stream-json & conversation resume."""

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

SUBAGENT_TOOLS = {"invoke_subagent", "swarm", "run_workflow", "define_subagent"}

# Hard guardrails denied even in autonomous / full_auto headless runs
IRREVERSIBLE_COMMAND_DENY_RULES = [
    "command(git push --force*)",
    "command(git push *--force*)",
    "command(git push -f*)",
    "command(git push * -f*)",
    "command(git push *+*)",
    "command(git push * --delete *)",
    "command(git push --mirror*)",
    "command(git * push *--force*)",
    "command(git * push * -f*)",
    "command(git * push *+*)",
    "command(rm -rf /*)",
    "command(rm -rf *)",
    "command(rm -Rf *)",
    "command(rm -fR *)",
    "command(rm -fr *)",
    "command(rm -r -f *)",
    "command(rm -f -r *)",
    "command(rm --recursive --force *)",
    "command(rm --force --recursive *)",
    "command(rm * -rf *)",
    "command(sudo *)",
    "command(mkfs*)",
    "command(dd if=*)",
]

# Explicit deny rules for headless `readonly` runs so disallowed tools return a clean denial instead of aborting
READONLY_PERMISSION_DENY_RULES = [
    "command(*)",
    "mcp(*)",
]

# Deny interactive MCP tool prompts in default headless worktree/supervised workers
PROJECT_AUTONOMOUS_DENY_RULES = [
    *IRREVERSIBLE_COMMAND_DENY_RULES,
    "mcp(*)",
]


class AgyDriver(BaseDriver):
    provider_id = "agy"
    supports_resume = True
    supports_readonly = True
    supports_streaming = True
    supports_parallel_sessions = True

    def build_command(self, spec: RunSpec) -> list[str]:
        autonomy = (spec.autonomy_profile or "project_autonomous").strip().lower()
        is_readonly = spec.isolation == "readonly" or spec.mode == "plan"

        if is_readonly:
            mode_flag = "plan"
        elif autonomy in {"project_autonomous", "full_auto"} and spec.mode in {"accept-edits", "auto", ""}:
            # Headless `accept-edits` auto-denies terminal tools; `auto` runs tests/linters inside isolated worktrees
            mode_flag = "auto"
        else:
            mode_flag = spec.mode if spec.mode in {"plan", "accept-edits", "auto"} else "accept-edits"

        # Note: in `agy`, `-p` / `--print` consumes the immediately following argument as the prompt!
        # Also, `agy` rejects `--effort` whenever `--model` already encodes a reasoning level suffix
        # (e.g. `gemini-4-neon-high`, `claude-opus-5-5-medium`), is a fixed-effort orchestrator
        # (`gemini-pro-orchestrator*`), or is a legacy short alias (`neon`, `carbon`, `hydrogen`).
        cmd = ["agy", "--output-format", "stream-json"]
        model_lower = (spec.model or "").strip().lower()
        has_effort_suffix = any(
            model_lower.endswith(sfx)
            for sfx in ("-none", "-low", "-medium", "-high", "-xhigh", "-max")
        )
        effort_unsupported_model = (
            has_effort_suffix
            or "orchestrator" in model_lower
            or model_lower in {"neon", "carbon", "hydrogen", "argon", "opus", "sonnet"}
        )
        if spec.model:
            cmd.extend(["--model", spec.model])
        if (
            not effort_unsupported_model
            and spec.effort
            and spec.effort in {"none", "low", "medium", "high", "xhigh", "max"}
        ):
            cmd.extend(["--effort", spec.effort])
        cmd.extend(["--mode", mode_flag])

        if is_readonly:
            if spec.sandbox:
                cmd.append("--sandbox")
            cmd.extend(
                [
                    "--settings",
                    json.dumps(
                        {"permissions": {"deny": READONLY_PERMISSION_DENY_RULES}},
                        separators=(",", ":"),
                    ),
                ]
            )
        elif autonomy == "full_auto":
            cmd.append("--dangerously-skip-permissions")
            cmd.extend(
                [
                    "--settings",
                    json.dumps({"permissions": {"deny": IRREVERSIBLE_COMMAND_DENY_RULES}}, separators=(",", ":")),
                ]
            )
        elif autonomy == "project_autonomous":
            if spec.sandbox:
                cmd.append("--sandbox")
            cmd.extend(
                [
                    "--settings",
                    json.dumps(
                        {
                            "permissions": {
                                "allow": ["command(*)"],
                                "deny": PROJECT_AUTONOMOUS_DENY_RULES,
                            }
                        },
                        separators=(",", ":"),
                    ),
                ]
            )
        else:
            # supervised
            if spec.sandbox:
                cmd.append("--sandbox")
            cmd.extend(
                [
                    "--settings",
                    json.dumps({"permissions": {"deny": ["mcp(*)"]}}, separators=(",", ":")),
                ]
            )

        if spec.resume_session_id:
            cmd.extend(["--conversation", spec.resume_session_id])
        effective_prompt = apply_readonly_headless_guardrail(spec)
        cmd.extend(["--print", effective_prompt])
        return cmd

    def parse_line(self, line: str) -> list[ParsedEvent]:
        stripped = line.strip()
        if not stripped:
            return []
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            return [ParsedEvent(kind="text", title="stdout", text_delta=stripped, payload={"raw": stripped})]

        if not isinstance(obj, dict):
            return []

        events: list[ParsedEvent] = []
        ev_type = str(obj.get("event") or obj.get("type") or "").lower()

        # Real `agy --output-format stream-json` nests event payloads under `obj[ev_type]`
        # (e.g. {"event":"result","result":{...}}, {"event":"step_update","step_update":{...}})
        inner = obj.get(ev_type) if isinstance(obj.get(ev_type), dict) else {}

        session_id = _first_str(obj, "conversation_id", "conversationId", "session_id") or _first_str(
            inner, "conversation_id", "conversationId", "session_id"
        )
        usage = extract_usage_fields(inner) if inner else {}
        if not usage:
            usage = extract_usage_fields(obj)

        if ev_type in {"init", "session", "start"}:
            model_info = _first_str(inner, "model") or _first_str(obj, "model")
            title = f"Sesión Antigravity iniciada ({model_info})" if model_info else "Sesión Antigravity iniciada"
            events.append(
                ParsedEvent(
                    kind="status",
                    title=title,
                    session_id=session_id,
                    payload=inner or obj,
                )
            )
            return events

        if ev_type in {"thought", "thinking", "reasoning"}:
            text = _first_str(inner, "text", "content", "delta") or _first_str(obj, "text", "content", "delta") or ""
            events.append(
                ParsedEvent(
                    kind="thinking",
                    title="Razonando",
                    payload={"text": text[:600]},
                    session_id=session_id,
                )
            )
            return events

        if ev_type in {"tool_call", "tool_use", "step_update"}:
            src = inner or obj
            step_type = str(src.get("step_type") or "").lower()

            if step_type == "user_input":
                return []

            if step_type in {"thought", "thinking", "reasoning"}:
                text = _first_str(src, "text", "text_delta", "content") or ""
                events.append(
                    ParsedEvent(
                        kind="thinking",
                        title="Razonando",
                        payload={"text": text[:600]},
                        session_id=session_id,
                    )
                )
                return events

            tool_name = _first_str(src, "tool", "tool_name", "name") or ""
            tool_args = src.get("args")
            if tool_args is None:
                tool_args = src.get("input")
            if tool_args is None:
                tool_args = {}
            nested_call = src.get("tool_call") or src.get("toolCall")
            if isinstance(nested_call, dict):
                tool_name = _first_str(nested_call, "name", "tool") or tool_name
                nested_args = nested_call.get("args")
                if nested_args is None:
                    nested_args = nested_call.get("input")
                if nested_args is not None:
                    tool_args = nested_args
            if tool_name:
                kind = "subagent_spawn" if tool_name in SUBAGENT_TOOLS else "tool_call"
                title = (
                    f"Lanzó subagente ({tool_name})"
                    if kind == "subagent_spawn"
                    else f"Tool: {tool_name}"
                )
                events.append(
                    ParsedEvent(
                        kind=kind,
                        title=title,
                        session_id=session_id,
                        payload={"tool": tool_name, "args": tool_args},
                    )
                )
                return events

            text_delta = _first_str(src, "text_delta", "delta", "text", "response")
            if step_type == "agent_response" or text_delta:
                events.append(
                    ParsedEvent(
                        kind="text",
                        title="Respuesta",
                        text_delta=text_delta,
                        session_id=session_id,
                        **usage,
                    )
                )
                return events

            step_msg = (
                _first_str(src, "status", "message", "summary", "step", "step_type")
                or "Actualización"
            )
            events.append(
                ParsedEvent(kind="status", title=step_msg[:120], session_id=session_id, payload=src, **usage)
            )
            return events

        if ev_type in {"tool_result", "tool_output"}:
            src = inner or obj
            tool_name = _first_str(src, "tool", "tool_name", "name") or "tool"
            is_err = bool(src.get("is_error") or src.get("error"))
            events.append(
                ParsedEvent(
                    kind="error" if is_err else "tool_result",
                    title=f"Resultado: {tool_name}",
                    is_error=is_err,
                    session_id=session_id,
                    payload={"tool": tool_name, "error": src.get("error")},
                )
            )
            return events

        if ev_type in {"message", "delta", "assistant", "text", "content"}:
            src = inner or obj
            text = _first_str(src, "delta", "text_delta", "text", "content", "response") or ""
            if text:
                events.append(
                    ParsedEvent(
                        kind="text",
                        title="Respuesta",
                        text_delta=text,
                        session_id=session_id,
                        **usage,
                    )
                )
            elif usage:
                events.append(ParsedEvent(kind="metrics", title="Uso actualizado", session_id=session_id, **usage))
            return events

        if ev_type in {"result", "done", "complete", "completed", "final"}:
            src = inner or obj
            resp = _first_str(src, "response", "result", "text", "summary") or ""
            status_val = str(src.get("status") or obj.get("status") or "SUCCESS").upper()
            err_val = src.get("error") or obj.get("error")
            is_err = status_val in {"ERROR", "FAILED", "CANCELLED"} or bool(err_val)
            events.append(
                ParsedEvent(
                    kind="error" if is_err else "done",
                    title="Error en Antigravity" if is_err else "Completado",
                    final_summary=resp,
                    session_id=session_id,
                    is_error=is_err,
                    payload={"status": status_val, "error": err_val},
                    **usage,
                )
            )
            return events

        if ev_type == "error":
            src = inner or obj
            msg = _first_str(src, "error", "message", "detail") or stripped[:200]
            events.append(
                ParsedEvent(
                    kind="error",
                    title=msg[:140],
                    is_error=True,
                    session_id=session_id,
                    payload=src,
                )
            )
            return events

        # Fallback: record metrics or text if present
        src = inner or obj
        text = _first_str(src, "response", "text", "message")
        if text or usage or session_id:
            events.append(
                ParsedEvent(
                    kind="text" if text else "metrics",
                    title=ev_type or "evento",
                    text_delta=text,
                    session_id=session_id,
                    payload=src,
                    **usage,
                )
            )
        return events


def _first_str(obj: dict[str, Any], *keys: str) -> str | None:
    if not isinstance(obj, dict):
        return None
    for k in keys:
        val = obj.get(k)
        if isinstance(val, str) and val.strip():
            return val
    return None
