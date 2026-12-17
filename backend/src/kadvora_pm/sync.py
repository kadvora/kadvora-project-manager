"""Idempotent global instruction & skill synchronization across agy, codex, claude, and opencode."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .config import CLI_BINARIES, get_repo_root

MARKER_START = "<!-- KADVORA-PM:START -->"
MARKER_END = "<!-- KADVORA-PM:END -->"

BASE_MANAGED_LINES = """## Orquestación Multi-CLI (`pm` — Kadvora Project Manager)

Tienes instalado el despachador local `pm` (dashboard en `http://127.0.0.1:4310`).
- Al arrancar un proyecto nuevo o una feature mediana/grande, consulta `pm roster --json` para ver qué proveedores y modelos están activos hoy (no asumas suscripciones fijas) y sigue la skill `kadvora-orchestrator`.
- **No delegues** cambios pequeños (1–3 archivos); **sí delega** con `pm delegate` módulos paralelos (`--isolation worktree`), tareas mecánicas a modelos rápidos/económicos o revisiones cruzadas con otro proveedor (`--isolation readonly`).
- Si un especialista ya trabajó un módulo, continúa su sesión con `pm resume <run_id> "<seguimiento>"` para reutilizar contexto y caché.
- **Visibilidad en vivo (Director / Infra / Subagentes nativos):** si ejecutas fases directas de infraestructura/setup (Docker, builds, migraciones) o lanzas subagentes nativos (`invoke_subagent`), regístralos en el panel con las herramientas MCP `register_external_run` / `update_external_run` / `complete_external_run` (o `pm activity start|update|done`) para que aparezcan en el Kanban y en la Oficina 2D.
- Comparte acuerdos técnicos con `pm board set`, coordina bloqueos con `pm msg send`, ajusta autonomía del proyecto con `pm project autonomy` y gestiona columnas del tablero Kanban con `pm kanban add` / `pm kanban move`.
- **Cero fallos huérfanos en «Error / Revisar»:** al reintentar un worker fallido pasa siempre `--supersedes <failed_run_id>` (o `supersedes_run_id` en `delegate_task`) para auto-resolverlo al completar, y si ya fue cubierto o descartado ciérralo con `resolve_failed_run` / `pm resolve` (nunca muevas un fallo a `done`)."""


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
        prefix = existing if existing else "# Lecciones globales (Kadvora Agent Hub)\n\n"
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
                extra = "\n\n### Lecciones globales activas (todas las oficinas)\n" + "\n".join(lines)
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
        return ("unchanged" if status == "unchanged" else "dry_run"), f"Se aplicaría: {status}"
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
            return "dry_run", f"Actualizaría symlink -> {source_dir}"
        link_path.unlink()
        link_path.symlink_to(source_dir, target_is_directory=True)
        return "updated", f"-> {source_dir}"

    if link_path.exists():
        return "skipped", "Ya existe un directorio/archivo real (no sobrescrito por seguridad)"

    if dry_run:
        return "dry_run", f"Crearía symlink -> {source_dir}"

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
        raise FileNotFoundError(f"No se encontró la skill fuente en {skill_source}")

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
                    detail="CLI no instalado (usa --all para prepararlo de antemano)",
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
                    SyncAction("agy", "mcp_server", f"{pm_bin} mcp", "dry_run", "Registraría MCP kadvora-pm")
                )
            else:
                try:
                    chk = subprocess.run(
                        [agy_bin, "mcp", "list"],
                        capture_output=True,
                        text=True,
                        timeout=6,
                        check=False,
                    )
                    if chk.returncode == 0 and "kadvora-pm" in chk.stdout:
                        actions.append(
                            SyncAction("agy", "mcp_server", f"{pm_bin} mcp", "unchanged", "kadvora-pm ya registrado")
                        )
                    else:
                        add = subprocess.run(
                            [agy_bin, "mcp", "add", "kadvora-pm", pm_bin, "mcp"],
                            capture_output=True,
                            text=True,
                            timeout=8,
                            check=False,
                        )
                        if add.returncode == 0:
                            actions.append(
                                SyncAction("agy", "mcp_server", f"{pm_bin} mcp", "created", "MCP kadvora-pm registrado en agy")
                            )
                        else:
                            actions.append(
                                SyncAction(
                                    "agy",
                                    "mcp_server",
                                    f"{pm_bin} mcp",
                                    "skipped",
                                    (add.stderr or add.stdout or "No se pudo registrar MCP").strip()[:120],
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
                                "kadvora-pm ya registrado en opencode.json",
                            )
                        )
                    elif dry_run:
                        actions.append(
                            SyncAction(
                                "opencode",
                                "mcp_server",
                                str(oc_cfg_path),
                                "dry_run",
                                "Registraría MCP kadvora-pm en opencode.json",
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
                                "MCP kadvora-pm registrado en opencode.json",
                            )
                        )
        except (OSError, json.JSONDecodeError) as exc:
            actions.append(
                SyncAction("opencode", "mcp_server", str(oc_cfg_path), "skipped", str(exc)[:120])
            )

    return actions
