"""Idempotent global instruction & skill synchronization across agy, codex, claude, and opencode."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .config import CLI_BINARIES, build_sanitized_helper_env, get_repo_root

MARKER_START = "<!-- KADVORA-PM:START -->"
MARKER_END = "<!-- KADVORA-PM:END -->"

BASE_MANAGED_LINES = """## Multi-CLI Orchestration (`pm` — Kadvora Project Manager)

You have the local `pm` dispatcher installed (dashboard at `http://127.0.0.1:4310`).
- **Quota-aware 3-tier routing & live catalog (`list_available_providers` / `pm roster --json`):** always inspect `recommended_by_tier` (`architecture_deep`, `coding_standard`, `mechanical_light`), `model_intelligence` (live $/1M input/cache/output rates + Artificial Analysis indexes), `eligible_models`, and `retired_models` first. Never pick models from exhausted (`0%`) quota pools or `retired_models`; pay-per-token APIs are disabled by default (double protection: OFF toggle + daily USD cap) unless unlocked or explicitly authorized by the user.
- **Architect -> Executor tier choice & warm-cache affinity (strict Hub-and-Spoke):** you are a Frontier Director — inspect task scope first and choose the right tier freely (each provider's `default_model` is the preference inside `coding_standard`, NOT a ban on lighter models). Stay in your active Director session (or `pm resume`) for coupled/near-tie edits to preserve real warm prompt cache. Delegate bounded, closed-contract mechanical work (e.g. batched i18n translations preserving keys/ICU, mechanical renames, structured docs) to `mechanical_light` (`gpt-6-luna` `--effort low`, `haiku`, `hydrogen/helium`, or authorized `deepseek-flash`), standard bounded coding to `coding_standard` (incl. Codex `--effort low|medium`), and complex/uncertain logic or security to `architecture_deep`. Delegated workers are terminal nodes (`max_depth = 1`) and never delegate to other workers.
- **Search past lessons (`search_lessons` / `pm lessons search`):** before starting a medium/large feature or retrying a failure, query `search_lessons` to avoid repeating known project or global bugs, and record new post-mortem fixes with `save_lesson`.
- When a specialist already worked on a module, continue their session with `pm resume <run_id> "<follow-up>"` to reuse context and prompt caching.
- **Live visibility (Director / Infra / Native subagents):** when running direct infrastructure/setup phases or launching native subagents (`invoke_subagent`), register them via `register_external_run` / `update_external_run` / `complete_external_run` (or `pm activity start|update|done`) so they appear on the Kanban board and 2D Office.
- **Zero orphan failures in «Attention / Review»:** when retrying a failed worker always pass `--supersedes <failed_run_id>` (or `supersedes_run_id` in `delegate_task`), and close covered/obsolete failures with `resolve_failed_run` / `pm resolve`."""


def get_global_lessons_path(home_dir: Path | None = None) -> Path:
    home = (home_dir or Path.home()).expanduser().resolve()
    return home / ".config" / "kadvora-pm" / "global-lessons.md"


def append_global_lesson(rule_snippet: str, home_dir: Path | None = None) -> Path:
    """Append a reusable rule snippet to global-lessons.md without duplicates."""
    path = get_global_lessons_path(home_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    snippet = rule_snippet.strip()
    if snippet and snippet not in existing:
        sep = "\n" if existing.endswith("\n") or not existing else "\n"
        prefix = existing if existing else "# Global Lessons (Kadvora Project Manager)\n\n"
        path.write_text(f"{prefix.rstrip()}{sep}{snippet}\n", encoding="utf-8")
    return path


def build_managed_block(home_dir: Path | None = None) -> str:
    lessons_path = get_global_lessons_path(home_dir)
    extra = ""
    if lessons_path.exists():
        try:
            lines = [
                ln.strip()
                for ln in lessons_path.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            if lines:
                extra = "\n\n### Active Global Lessons (All Offices)\n" + "\n".join(lines)
        except OSError:
            extra = ""
    return f"{MARKER_START}\n{BASE_MANAGED_LINES}{extra}\n{MARKER_END}"


MANAGED_BLOCK = f"{MARKER_START}\n{BASE_MANAGED_LINES}\n{MARKER_END}"


@dataclass
class SyncAction:
    target: str
    kind: str  # "instructions" | "skill_symlink"
    path: str
    status: str  # "updated" | "unchanged" | "created" | "skipped" | "dry_run"
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _upsert_marked_block(existing: str, block: str) -> tuple[str, str]:
    """Insert or replace ONLY the marked block, preserving all user content outside it."""
    if MARKER_START in existing and MARKER_END in existing:
        start_idx = existing.index(MARKER_START)
        end_idx = existing.index(MARKER_END) + len(MARKER_END)
        new_content = existing[:start_idx] + block + existing[end_idx:]
        if new_content == existing:
            return existing, "unchanged"
        return new_content, "updated"

    sep = "\n\n" if existing.strip() else ""
    new_content = f"{existing.rstrip()}{sep}{block}\n"
    return new_content, "created" if not existing.strip() else "updated"


def _sync_instruction_file(path: Path, dry_run: bool, block: str) -> tuple[str, str]:
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    updated, status = _upsert_marked_block(existing, block)
    if dry_run:
        return ("unchanged" if status == "unchanged" else "dry_run"), f"Would apply: {status}"
    if status != "unchanged":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(updated, encoding="utf-8")
    return status, ""


def _sync_skill_symlink(source_dir: Path, link_path: Path, dry_run: bool) -> tuple[str, str]:
    if link_path.is_symlink():
        try:
            if link_path.resolve() == source_dir.resolve():
                return "unchanged", ""
        except OSError:
            pass
        if dry_run:
            return "dry_run", f"Would update symlink -> {source_dir}"
        link_path.unlink()
        link_path.symlink_to(source_dir, target_is_directory=True)
        return "updated", f"-> {source_dir}"

    if link_path.exists():
        return "skipped", "Real directory/file already exists (not overwritten for safety)"

    if dry_run:
        return "dry_run", f"Would create symlink -> {source_dir}"

    link_path.parent.mkdir(parents=True, exist_ok=True)
    link_path.symlink_to(source_dir, target_is_directory=True)
    return "created", f"-> {source_dir}"


def sync_all_clis(
    *,
    home_dir: Path | None = None,
    sync_all: bool = False,
    dry_run: bool = False,
    installed_override: set[str] | None = None,
) -> list[SyncAction]:
    """Sync global instruction snippet & portable Kadvora skills across CLIs."""
    home = (home_dir or Path.home()).expanduser().resolve()
    skill_source = get_repo_root() / "skills" / "kadvora-orchestrator"
    if not skill_source.exists():
        raise FileNotFoundError(f"Source skill not found at {skill_source}")

    skills_to_sync: list[tuple[str, Path]] = [("kadvora-orchestrator", skill_source)]
    extra_dirs_raw = os.environ.get("KADVORA_PM_EXTRA_SKILLS_DIRS", "").strip()
    if extra_dirs_raw:
        seen_names = {"kadvora-orchestrator"}
        for raw_entry in extra_dirs_raw.split(os.pathsep):
            entry = raw_entry.strip()
            if not entry:
                continue
            candidate = Path(entry).expanduser()
            if (candidate / "SKILL.md").is_file() and candidate.name not in seen_names:
                skills_to_sync.append((candidate.name, candidate))
                seen_names.add(candidate.name)

    if installed_override is not None:
        installed = set(installed_override)
    else:
        installed = {pid for pid, binary in CLI_BINARIES.items() if shutil.which(binary) is not None}

    targets: list[tuple[str, Path, Path, bool]] = [
        # (id, instruction_file, skills_root_dir, always_sync_if_exists)
        (
            "agy",
            home / ".gemini" / "config" / "GEMINI.md",
            home / ".gemini" / "config" / "skills",
            (home / ".gemini" / "config").exists(),
        ),
        (
            "codex",
            home / ".agents" / "AGENTS.md",
            home / ".agents" / "skills",
            True,  # ~/.agents/ is also the universal standard read by Codex & OpenCode
        ),
        (
            "claude",
            home / ".claude" / "CLAUDE.md",
            home / ".claude" / "skills",
            (home / ".claude").exists(),
        ),
        (
            "opencode",
            home / ".config" / "opencode" / "AGENTS.md",
            home / ".config" / "opencode" / "skills",
            (home / ".config" / "opencode").exists(),
        ),
    ]

    managed_block = build_managed_block(home)
    actions: list[SyncAction] = []
    for tid, instr_path, skills_root, dir_present in targets:
        should_sync = sync_all or (tid in installed) or dir_present
        if not should_sync:
            actions.append(
                SyncAction(
                    target=tid,
                    kind="instructions",
                    path=str(instr_path),
                    status="skipped",
                    detail="CLI not installed (use --all to prepare it in advance)",
                )
            )
            continue

        istatus, idetail = _sync_instruction_file(instr_path, dry_run=dry_run, block=managed_block)
        actions.append(
            SyncAction(
                target=tid,
                kind="instructions",
                path=str(instr_path),
                status=istatus,
                detail=idetail,
            )
        )

        for skill_name, src_dir in skills_to_sync:
            skill_link = skills_root / skill_name
            sstatus, sdetail = _sync_skill_symlink(src_dir, skill_link, dry_run=dry_run)
            actions.append(
                SyncAction(
                    target=tid,
                    kind="skill_symlink",
                    path=str(skill_link),
                    status=sstatus,
                    detail=sdetail,
                )
            )

    # Also ensure `pm` wrapper symlink in ~/.local/bin if running on real home and not dry_run
    if home_dir is None and not dry_run:
        local_bin = home / ".local" / "bin"
        venv_pm = get_repo_root() / ".venv" / "bin" / "pm"
        pm_link = local_bin / "pm"
        if venv_pm.exists() and local_bin.exists():
            try:
                if pm_link.is_symlink() and pm_link.resolve() == venv_pm.resolve():
                    actions.append(
                        SyncAction("cli_bin", "skill_symlink", str(pm_link), "unchanged", "")
                    )
                elif not pm_link.exists() or pm_link.is_symlink():
                    if pm_link.is_symlink():
                        pm_link.unlink()
                    os.symlink(venv_pm, pm_link)
                    actions.append(
                        SyncAction("cli_bin", "skill_symlink", str(pm_link), "created", f"-> {venv_pm}")
                    )
            except OSError as exc:
                actions.append(
                    SyncAction("cli_bin", "skill_symlink", str(pm_link), "skipped", str(exc))
                )

    # Register `kadvora-pm` MCP server in `agy` when syncing real home
    if home_dir is None and "agy" in installed:
        agy_bin = shutil.which("agy")
        pm_bin = str(home / ".local" / "bin" / "pm")
        if not Path(pm_bin).exists():
            pm_bin = str(get_repo_root() / ".venv" / "bin" / "pm")
        if agy_bin:
            if dry_run:
                actions.append(
                    SyncAction("agy", "mcp_server", f"{pm_bin} mcp", "dry_run", "Would register kadvora-pm MCP")
                )
            else:
                try:
                    helper_env = build_sanitized_helper_env()
                    chk = subprocess.run(
                        [agy_bin, "mcp", "list"],
                        capture_output=True,
                        text=True,
                        timeout=6,
                        check=False,
                        env=helper_env,
                    )
                    if chk.returncode == 0 and "kadvora-pm" in chk.stdout:
                        actions.append(
                            SyncAction("agy", "mcp_server", f"{pm_bin} mcp", "unchanged", "kadvora-pm already registered")
                        )
                    else:
                        add = subprocess.run(
                            [agy_bin, "mcp", "add", "kadvora-pm", pm_bin, "mcp"],
                            capture_output=True,
                            text=True,
                            timeout=8,
                            check=False,
                            env=helper_env,
                        )
                        if add.returncode == 0:
                            actions.append(
                                SyncAction("agy", "mcp_server", f"{pm_bin} mcp", "created", "kadvora-pm MCP registered in agy")
                            )
                        else:
                            actions.append(
                                SyncAction(
                                    "agy",
                                    "mcp_server",
                                    f"{pm_bin} mcp",
                                    "skipped",
                                    (add.stderr or add.stdout or "Could not register MCP").strip()[:120],
                                )
                            )
                except (subprocess.SubprocessError, OSError) as exc:
                    actions.append(
                        SyncAction("agy", "mcp_server", f"{pm_bin} mcp", "skipped", str(exc)[:120])
                    )

    # Register `kadvora-pm` MCP server in OpenCode (`~/.config/opencode/opencode.json`) safely
    oc_cfg_path = home / ".config" / "opencode" / "opencode.json"
    if oc_cfg_path.is_file():
        pm_bin = str(home / ".local" / "bin" / "pm")
        if not Path(pm_bin).exists():
            pm_bin = str(get_repo_root() / ".venv" / "bin" / "pm")
        try:
            oc_data = json.loads(oc_cfg_path.read_text(encoding="utf-8"))
            if isinstance(oc_data, dict):
                mcp_map = oc_data.setdefault("mcp", {})
                if isinstance(mcp_map, dict):
                    desired_entry = {
                        "type": "local",
                        "command": [pm_bin, "mcp"],
                        "enabled": True,
                    }
                    if mcp_map.get("kadvora-pm") == desired_entry:
                        actions.append(
                            SyncAction(
                                "opencode",
                                "mcp_server",
                                str(oc_cfg_path),
                                "unchanged",
                                "kadvora-pm already registered in opencode.json",
                            )
                        )
                    elif dry_run:
                        actions.append(
                            SyncAction(
                                "opencode",
                                "mcp_server",
                                str(oc_cfg_path),
                                "dry_run",
                                "Would register kadvora-pm MCP in opencode.json",
                            )
                        )
                    else:
                        mcp_map["kadvora-pm"] = desired_entry
                        oc_cfg_path.write_text(
                            json.dumps(oc_data, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8",
                        )
                        actions.append(
                            SyncAction(
                                "opencode",
                                "mcp_server",
                                str(oc_cfg_path),
                                "created",
                                "kadvora-pm MCP registered in opencode.json",
                            )
                        )
        except (OSError, json.JSONDecodeError) as exc:
            actions.append(
                SyncAction("opencode", "mcp_server", str(oc_cfg_path), "skipped", str(exc)[:120])
            )

    return actions
