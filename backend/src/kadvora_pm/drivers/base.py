"""Base driver interface and shared NDJSON/usage parsing helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class RunSpec:
    provider: str
    model: str
    effort: str
    mode: str  # "plan" | "accept-edits" | "auto"
    isolation: str  # "readonly" | "worktree" | "inplace"
    prompt: str
    cwd: str
    resume_session_id: str | None = None
    sandbox: bool = True
    autonomy_profile: str = "project_autonomous"  # "supervised" | "project_autonomous" | "full_auto"
    extra_env: dict[str, str] = field(default_factory=dict)
    timeout_seconds: int = 900
    max_tokens: int = 8192
    explicit_effort: bool = False


@dataclass
class ParsedEvent:
    kind: str  # "status"|"thinking"|"tool_call"|"tool_result"|"subagent_spawn"|"text"|"metrics"|"error"|"done"
    title: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    session_id: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    cost_usd: float | None = None
    text_delta: str | None = None
    final_summary: str | None = None
    is_error: bool = False


def extract_usage_fields(obj: Any) -> dict[str, Any]:
    """Tolerantly extract token counts and reported cost from nested JSON payloads.

    Normalizes `input_tokens` to ALWAYS represent total input tokens (uncached + cached)
    so `0 <= cached_tokens <= input_tokens` holds uniformly across providers:
    - Exclusive cache-read keys (`cache_read_tokens`, `cache_read_input_tokens`,
      `cache_read`, `cache.read` used by `agy`, Claude Code, and OpenCode) report
      cached reads separately from `input_tokens`, so we add them (plus any
      `cache_creation_input_tokens` / `cache.write`) into total `input_tokens`.
    - Inclusive keys (`cached_tokens`, `cached_input_tokens`, `cachedContentTokenCount`,
      `prompt_tokens_details.cached_tokens` used by OpenAI/Codex/OpenRouter/Gemini API)
      are already a subset of `input_tokens` / `prompt_tokens`.
    """
    out: dict[str, Any] = {}
    if not isinstance(obj, dict):
        return out

    usage_candidates = [
        obj.get("usage"),
        obj.get("usageMetadata"),
        obj.get("token_usage"),
        obj.get("tokens"),
        obj.get("metrics"),
        obj,
    ]
    exclusive_cache_read = False
    cache_creation_tokens = 0
    for cand in usage_candidates:
        if not isinstance(cand, dict):
            continue
        for k in ("input_tokens", "prompt_tokens", "inputTokenCount", "input"):
            if isinstance(cand.get(k), (int, float)) and "input_tokens" not in out:
                out["input_tokens"] = int(cand[k])
        for k in ("output_tokens", "completion_tokens", "candidatesTokenCount", "outputTokenCount", "output"):
            if isinstance(cand.get(k), (int, float)) and "output_tokens" not in out:
                out["output_tokens"] = int(cand[k])
        # Exclusive cache-read keys (input_tokens excludes cached reads)
        for k in ("cache_read_tokens", "cache_read_input_tokens", "cache_read"):
            if isinstance(cand.get(k), (int, float)) and "cached_tokens" not in out:
                out["cached_tokens"] = int(cand[k])
                exclusive_cache_read = True
        # Inclusive cache-read keys (input_tokens / prompt_tokens already includes cached reads)
        for k in ("cached_tokens", "cached_input_tokens", "cachedContentTokenCount"):
            if isinstance(cand.get(k), (int, float)) and "cached_tokens" not in out:
                out["cached_tokens"] = int(cand[k])
        # Nested prompt_tokens_details.cached_tokens (OpenAI / OpenRouter inclusive format)
        ptd = cand.get("prompt_tokens_details")
        if isinstance(ptd, dict) and isinstance(ptd.get("cached_tokens"), (int, float)):
            if "cached_tokens" not in out:
                out["cached_tokens"] = int(ptd["cached_tokens"])
        # Nested cache object (OpenCode exclusive format: tokens.input excludes tokens.cache.read/write)
        cache_obj = cand.get("cache")
        if isinstance(cache_obj, dict):
            if isinstance(cache_obj.get("read"), (int, float)) and "cached_tokens" not in out:
                out["cached_tokens"] = int(cache_obj["read"])
                exclusive_cache_read = True
            if isinstance(cache_obj.get("write"), (int, float)) and cache_creation_tokens == 0:
                cache_creation_tokens = max(0, int(cache_obj["write"]))
        if isinstance(cand.get("cache_creation_input_tokens"), (int, float)) and cache_creation_tokens == 0:
            cache_creation_tokens = max(0, int(cand["cache_creation_input_tokens"]))

    if "input_tokens" in out:
        extra_in = 0
        if exclusive_cache_read and out.get("cached_tokens", 0) > 0:
            extra_in += int(out["cached_tokens"])
        if cache_creation_tokens > 0:
            extra_in += cache_creation_tokens
        if extra_in > 0:
            out["input_tokens"] = int(out["input_tokens"]) + extra_in

    for ck in ("total_cost_usd", "cost_usd", "cost"):
        val = obj.get(ck)
        if isinstance(val, (int, float)):
            out["cost_usd"] = float(val)
            break
    if "cost_usd" not in out and isinstance(obj.get("usage"), dict):
        u_cost = obj["usage"].get("cost")
        if isinstance(u_cost, (int, float)):
            out["cost_usd"] = float(u_cost)

    return out


READONLY_HEADLESS_GUARDRAIL_MARKER = "[Kadvora Hub Environment · HEADLESS READ-ONLY]"
READONLY_HEADLESS_GUARDRAIL = (
    f"{READONLY_HEADLESS_GUARDRAIL_MARKER}\n"
    "Strict restriction: this run executes in single-turn non-interactive (headless) `readonly` mode. "
    "You are FORBIDDEN from running terminal/shell commands (`run_command`, Bash, external subprocesses), "
    "invoking external MCP tools (`call_mcp_tool`, browser/Playwright), "
    "modifying files, or spawning background subagents/workflows (`invoke_subagent`, `run_workflow`, `swarm`); "
    "any attempt to invoke the terminal or MCP will be auto-denied and abort the session, and background subagents "
    "end the turn without your report. "
    "Use read/search file tools only and deliver your complete report directly in this response.\n"
    "---\n"
)

CODEX_READONLY_HEADLESS_GUARDRAIL = (
    f"{READONLY_HEADLESS_GUARDRAIL_MARKER}\n"
    "Strict restriction: this run executes in single-turn non-interactive (headless) `readonly` mode inside "
    "Codex `--sandbox read-only`. You MAY run local read-only file inspection commands (`rg`, `cat`, `sed`, "
    "`head`, `tail`, `find`, `git status`, `git diff`, `git log`) to inspect the repository. "
    "You are FORBIDDEN from modifying any files, running network/mutating commands, invoking external MCP tools "
    "(`call_mcp_tool`, `pm delegate`, browser/Playwright), or spawning subagents; deliver your complete report "
    "directly in this response.\n"
    "---\n"
)

HEADLESS_WORKER_GUARDRAIL_MARKER = "[Kadvora Hub Environment · HEADLESS WORKER]"
HEADLESS_WORKER_GUARDRAIL = (
    f"{HEADLESS_WORKER_GUARDRAIL_MARKER}\n"
    "Operational restriction: you are running as a delegated single-turn non-interactive (headless) worker. "
    "DO NOT invoke external MCP tools (`call_mcp_tool`, `pm delegate`, browser/Playwright) or spawn background subagents "
    "(`invoke_subagent`, `run_workflow`, `swarm`): delegated workers are terminal nodes under the Director, and "
    "interactive MCP permissions abort headless sessions. "
    "Validate your changes via terminal tests/typecheck/build, leave browser visual QA to the Director, and deliver your final summary in this response.\n"
    "---\n"
)


def apply_readonly_headless_guardrail(spec: RunSpec) -> str:
    """Prepend a concise, idempotent provider-aware headless guardrail when running in readonly/plan mode."""
    is_readonly = spec.isolation == "readonly" or spec.mode == "plan"
    if not is_readonly:
        return spec.prompt
    if READONLY_HEADLESS_GUARDRAIL_MARKER in spec.prompt:
        return spec.prompt
    guardrail = (
        CODEX_READONLY_HEADLESS_GUARDRAIL
        if (spec.provider or "").strip().lower() == "codex"
        else READONLY_HEADLESS_GUARDRAIL
    )
    return f"{guardrail}{spec.prompt}"


def apply_headless_worker_guardrail(prompt: str, *, is_readonly: bool, is_api_driver: bool) -> str:
    """Prepend a concise, idempotent no-MCP guardrail for non-readonly headless CLI workers."""
    if is_readonly or is_api_driver:
        return prompt
    if HEADLESS_WORKER_GUARDRAIL_MARKER in prompt or READONLY_HEADLESS_GUARDRAIL_MARKER in prompt:
        return prompt
    return f"{HEADLESS_WORKER_GUARDRAIL}{prompt}"


class BaseDriver(ABC):
    provider_id: str = ""
    is_api_driver: bool = False
    supports_resume: bool = False
    supports_readonly: bool = False
    supports_streaming: bool = False
    supports_parallel_sessions: bool = False

    def capabilities(self) -> dict[str, bool]:
        """Return declarative driver capabilities for orchestration & compatibility checks."""
        return {
            "supports_resume": bool(self.supports_resume),
            "supports_readonly": bool(self.supports_readonly),
            "supports_streaming": bool(self.supports_streaming),
            "supports_parallel_sessions": bool(self.supports_parallel_sessions),
        }

    @abstractmethod
    def build_command(self, spec: RunSpec) -> list[str]:
        """Return argv for CLI execution (empty list for pure HTTP API drivers)."""

    @abstractmethod
    def parse_line(self, line: str) -> list[ParsedEvent]:
        """Parse a single stdout line into zero or more normalized ParsedEvents."""

    async def stream_api(self, spec: RunSpec) -> AsyncIterator[ParsedEvent]:
        """Override in pure HTTP API drivers (e.g. OpenRouter)."""
        raise NotImplementedError(f"Driver {self.provider_id} is CLI-based")
        yield  # pragma: no cover
