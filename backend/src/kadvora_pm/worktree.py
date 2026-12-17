"""Safe Git branch & worktree isolation for parallel multi-agent editing.

Branching convention (avoids Git ref path collisions like feature/x vs feature/x/worker):
- Main branch (`main` / `master`) is never mutated directly by workers.
- Every isolated worker branches from the active project branch (`base_branch`, e.g. `feature/auth`)
  into `agents/<base-branch-slug>/<role-slug>-<short-id>` inside `<repo>/.pm-worktrees/<run-id>`.
- Merging back into `base_branch` or discarding the worktree requires an explicit action.
"""

from __future__ import annotations

import fcntl
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_REPO_MERGE_LOCKS_GUARD = threading.Lock()
_REPO_MERGE_LOCKS: dict[str, threading.Lock] = {}


@contextmanager
def _repo_merge_lock(repo_root: Path) -> Iterator[None]:
    """Serialize Git merges per repository across both API threads and external CLI processes."""
    key = str(repo_root.resolve())
    with _REPO_MERGE_LOCKS_GUARD:
        tlock = _REPO_MERGE_LOCKS.get(key)
        if tlock is None:
            tlock = threading.Lock()
            _REPO_MERGE_LOCKS[key] = tlock

    git_dir_proc = _git(["rev-parse", "--git-common-dir"], cwd=repo_root)
    git_dir_raw = git_dir_proc.stdout.strip() if git_dir_proc.returncode == 0 else ".git"
    git_dir = Path(git_dir_raw)
    if not git_dir.is_absolute():
        git_dir = (repo_root / git_dir).resolve()
    lock_path = git_dir / "kadvora-merge.lock"

    with tlock:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

SENSITIVE_BASENAME_EXACT = {".env", "hub.token", "hub.db", "id_rsa", "id_ed25519"}
SENSITIVE_SAFE_ENV_NAMES = {".env.example", ".env.sample", ".env.template", ".env.dist"}
SENSITIVE_EXTENSIONS = (".pem", ".key", ".p12", ".pfx")


def _find_sensitive_worktree_files(worktree_path: Path) -> list[str]:
    """Detect untracked or modified secret files before staging inside an agent worktree."""
    st = _git(["status", "--porcelain", "-uall"], cwd=worktree_path)
    flagged: list[str] = []
    for raw in st.stdout.splitlines():
        if len(raw) < 4:
            continue
        rel_path = raw[3:].strip()
        if " -> " in rel_path:
            rel_path = rel_path.split(" -> ", 1)[1].strip()
        rel_path = rel_path.strip('"')
        name = Path(rel_path).name.lower()
        if name in SENSITIVE_SAFE_ENV_NAMES:
            continue
        if (
            name in SENSITIVE_BASENAME_EXACT
            or name.startswith(".env.")
            or name.startswith("id_rsa")
            or name.startswith("id_ed25519")
            or name.endswith(SENSITIVE_EXTENSIONS)
        ):
            flagged.append(rel_path)
    return flagged


class WorktreeError(RuntimeError):
    """Raised when Git worktree preparation or merge cannot proceed safely."""


@dataclass
class WorktreeInfo:
    repo_root: Path
    worktree_path: Path
    base_branch: str
    base_commit: str
    branch_name: str


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def _slugify(value: str, max_len: int = 32) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return (cleaned or "task")[:max_len].strip("-") or "task"


def find_repo_root(path: Path) -> Path | None:
    proc = _git(["rev-parse", "--show-toplevel"], cwd=path)
    if proc.returncode != 0:
        return None
    out = proc.stdout.strip()
    return Path(out) if out else None


def get_current_branch(repo_root: Path) -> str:
    proc = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    if proc.returncode != 0:
        return "HEAD"
    return proc.stdout.strip() or "HEAD"


def get_head_commit(repo_root: Path) -> str | None:
    proc = _git(["rev-parse", "HEAD"], cwd=repo_root)
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def build_agent_branch_name(base_branch: str, role_name: str, run_id: str) -> str:
    """Create a collision-free Git branch name under `agents/<base-slug>/<role>-<id>`.

    Using a flat `<base-slug>` avoids Git's ref hierarchy restriction where `feature/auth`
    and `feature/auth/frontend` cannot coexist in `.git/refs/heads/`.
    """
    base_slug = _slugify(base_branch if base_branch != "HEAD" else "detached", max_len=36)
    role_slug = _slugify(role_name, max_len=20)
    short = re.sub(r"[^a-zA-Z0-9]", "", run_id)[-6:] or "000001"
    return f"agents/{base_slug}/{role_slug}-{short}"


def _ensure_local_exclude(repo_root: Path) -> None:
    """Ignore `.pm-worktrees/` via `.git/info/exclude` without dirtying tracked `.gitignore`."""
    git_dir_proc = _git(["rev-parse", "--git-common-dir"], cwd=repo_root)
    if git_dir_proc.returncode != 0:
        return
    common_dir = Path(git_dir_proc.stdout.strip())
    if not common_dir.is_absolute():
        common_dir = (repo_root / common_dir).resolve()
    exclude_file = common_dir / "info" / "exclude"
    exclude_file.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude_file.read_text(encoding="utf-8") if exclude_file.exists() else ""
    if ".pm-worktrees/" not in existing.splitlines():
        prefix = "\n" if existing and not existing.endswith("\n") else ""
        exclude_file.write_text(f"{existing}{prefix}.pm-worktrees/\n", encoding="utf-8")


def create_worktree(
    project_path: Path,
    run_id: str,
    role_name: str = "worker",
) -> WorktreeInfo:
    repo_root = find_repo_root(project_path)
    if repo_root is None:
        raise WorktreeError(f"{project_path} no es un repositorio Git; usa isolation='readonly' o 'inplace'.")

    base_commit = get_head_commit(repo_root)
    if not base_commit:
        raise WorktreeError(
            f"El repositorio {repo_root} aún no tiene commits (HEAD vacío); haz un commit inicial antes de usar worktrees."
        )

    base_branch = get_current_branch(repo_root)
    branch_name = build_agent_branch_name(base_branch, role_name, run_id)
    worktrees_dir = repo_root / ".pm-worktrees"
    worktrees_dir.mkdir(parents=True, exist_ok=True)
    _ensure_local_exclude(repo_root)

    worktree_path = worktrees_dir / run_id
    proc = _git(
        ["worktree", "add", "-b", branch_name, str(worktree_path), base_commit],
        cwd=repo_root,
    )
    if proc.returncode != 0:
        raise WorktreeError(f"No se pudo crear worktree {branch_name}: {proc.stderr.strip()}")

    return WorktreeInfo(
        repo_root=repo_root,
        worktree_path=worktree_path,
        base_branch=base_branch,
        base_commit=base_commit,
        branch_name=branch_name,
    )


def capture_worktree_diff(
    worktree_path: Path,
    base_commit: str | None = None,
    max_diff_chars: int = 80_000,
) -> tuple[str, str]:
    """Return `(diff_stat, full_diff)` including uncommitted and untracked changes."""
    if not worktree_path.exists():
        return ("", "")

    status_proc = _git(["status", "--short"], cwd=worktree_path)
    status_lines = status_proc.stdout.strip()

    diff_args = ["diff", "--stat"]
    full_args = ["diff"]
    if base_commit:
        diff_args = ["diff", "--stat", base_commit]
        full_args = ["diff", base_commit]

    stat_proc = _git(diff_args, cwd=worktree_path)
    full_proc = _git(full_args, cwd=worktree_path)

    stat_parts = []
    if stat_proc.stdout.strip():
        stat_parts.append(stat_proc.stdout.strip())
    if status_lines:
        untracked = [ln for ln in status_lines.splitlines() if ln.startswith("?? ")]
        if untracked:
            stat_parts.append("Untracked:\n" + "\n".join(untracked))

    diff_text = full_proc.stdout
    if len(diff_text) > max_diff_chars:
        diff_text = diff_text[:max_diff_chars] + "\n... [diff truncado por longitud]"

    return ("\n".join(stat_parts).strip(), diff_text)


def merge_agent_branch(
    repo_root: Path,
    branch_name: str,
    target_branch: str,
    *,
    worktree_path: Path | None = None,
    squash: bool = False,
) -> dict[str, str]:
    """Merge an agent's branch cleanly into `target_branch` with per-repo lock, rollback, and secret protection."""
    with _repo_merge_lock(repo_root):
        return _merge_agent_branch_locked(
            repo_root,
            branch_name,
            target_branch,
            worktree_path=worktree_path,
            squash=squash,
        )


def _merge_agent_branch_locked(
    repo_root: Path,
    branch_name: str,
    target_branch: str,
    *,
    worktree_path: Path | None = None,
    squash: bool = False,
) -> dict[str, str]:
    if worktree_path and worktree_path.exists():
        wt_status = _git(["status", "--porcelain"], cwd=worktree_path)
        if wt_status.stdout.strip():
            sensitive = _find_sensitive_worktree_files(worktree_path)
            if sensitive:
                raise WorktreeError(
                    f"Merge bloqueado por seguridad: archivos sensibles detectados en el worktree ({', '.join(sensitive[:5])}). "
                    "Elimínalos o añádelos a .gitignore antes de mergear."
                )
            _git(["add", "-A"], cwd=worktree_path)
            cproc = _git(
                ["commit", "-m", f"chore(agent): snapshot changes from {branch_name}"],
                cwd=worktree_path,
            )
            if cproc.returncode != 0 and "nothing to commit" not in (cproc.stdout + cproc.stderr):
                cproc = _git(
                    [
                        "-c",
                        "commit.gpgsign=false",
                        "commit",
                        "-m",
                        f"chore(agent): snapshot changes from {branch_name}",
                    ],
                    cwd=worktree_path,
                )
            if cproc.returncode != 0 and "nothing to commit" not in (cproc.stdout + cproc.stderr):
                raise WorktreeError(f"No se pudo commitear en el worktree: {cproc.stderr.strip()}")

    main_status = _git(["status", "--porcelain"], cwd=repo_root)
    if main_status.stdout.strip():
        raise WorktreeError(
            "El repositorio principal tiene cambios sin commitear. Haz commit o stash antes de mergear."
        )

    pre_merge_backup_ref = ""
    if target_branch and target_branch != "HEAD":
        t_rev = _git(["rev-parse", "--verify", f"refs/heads/{target_branch}"], cwd=repo_root)
        if t_rev.returncode == 0 and t_rev.stdout.strip():
            safe_target = _slugify(target_branch, max_len=36)
            candidate_ref = f"refs/kadvora-backups/pre-merge-{safe_target}-{int(time.time())}"
            if _git(["update-ref", candidate_ref, t_rev.stdout.strip()], cwd=repo_root).returncode == 0:
                pre_merge_backup_ref = candidate_ref

    original_branch = get_current_branch(repo_root)
    switched_branch = False
    if original_branch != target_branch and target_branch != "HEAD":
        sw = _git(["checkout", target_branch], cwd=repo_root)
        if sw.returncode != 0:
            raise WorktreeError(f"No se pudo cambiar a {target_branch}: {sw.stderr.strip()}")
        switched_branch = True

    try:
        merge_cmd = (
            ["merge", "--squash", branch_name]
            if squash
            else ["merge", "--no-ff", branch_name, "-m", f"merge(agent): {branch_name} into {target_branch}"]
        )
        mproc = _git(merge_cmd, cwd=repo_root)
        if mproc.returncode != 0 and (
            "signing" in (mproc.stderr or "").lower() or "gpg" in (mproc.stderr or "").lower()
        ):
            mproc = _git(["-c", "commit.gpgsign=false", *merge_cmd], cwd=repo_root)
        if mproc.returncode != 0:
            if squash:
                # `git merge --squash` creates no MERGE_HEAD, so `merge --abort` fails; reset --merge restores cleanly
                _git(["reset", "--merge"], cwd=repo_root)
            else:
                _git(["merge", "--abort"], cwd=repo_root)
            raise WorktreeError(
                f"Conflicto al mergear {branch_name} en {target_branch} (merge abortado sin daños): "
                f"{mproc.stdout.strip()} {mproc.stderr.strip()}"
            )

        if squash:
            sproc = _git(
                ["commit", "-m", f"feat(agent): squash {branch_name} into {target_branch}"],
                cwd=repo_root,
            )
            if sproc.returncode != 0 and "nothing to commit" not in (sproc.stdout + sproc.stderr):
                sproc = _git(
                    [
                        "-c",
                        "commit.gpgsign=false",
                        "commit",
                        "-m",
                        f"feat(agent): squash {branch_name} into {target_branch}",
                    ],
                    cwd=repo_root,
                )
            if sproc.returncode != 0 and "nothing to commit" not in (sproc.stdout + sproc.stderr):
                _git(["reset", "--merge"], cwd=repo_root)
                raise WorktreeError(
                    f"Falló el commit de squash para {branch_name} (revertido limpiamente): {sproc.stderr.strip()}"
                )
    finally:
        if switched_branch and original_branch and original_branch != "HEAD":
            _git(["checkout", original_branch], cwd=repo_root)

    return {
        "status": "merged",
        "source_branch": branch_name,
        "target_branch": target_branch,
        "pre_merge_backup_ref": pre_merge_backup_ref,
    }


def discard_worktree(
    repo_root: Path,
    worktree_path: Path | None,
    branch_name: str | None,
) -> dict[str, str]:
    """Remove an isolated worktree directory and delete its temporary agent branch after creating a backup ref."""
    backup_ref = ""
    if branch_name and branch_name.startswith("agents/"):
        rev = _git(["rev-parse", "--verify", f"refs/heads/{branch_name}"], cwd=repo_root)
        if rev.returncode == 0 and rev.stdout.strip():
            safe_slug = _slugify(branch_name, max_len=48)
            candidate_ref = f"refs/kadvora-backups/{safe_slug}-{int(time.time())}"
            upd = _git(["update-ref", candidate_ref, rev.stdout.strip()], cwd=repo_root)
            if upd.returncode == 0:
                backup_ref = candidate_ref

    if worktree_path and worktree_path.exists():
        proc = _git(["worktree", "remove", "--force", str(worktree_path)], cwd=repo_root)
        if proc.returncode != 0:
            shutil.rmtree(worktree_path, ignore_errors=True)
            _git(["worktree", "prune"], cwd=repo_root)

    if branch_name and branch_name.startswith("agents/"):
        _git(["branch", "-D", branch_name], cwd=repo_root)

    return {
        "status": "discarded",
        "worktree_path": str(worktree_path) if worktree_path else "",
        "branch_name": branch_name or "",
        "backup_ref": backup_ref,
    }


def _parse_unified_diff_files(diff_text: str) -> list[dict[str, object]]:
    """Split a unified git diff into structured per-file entries with +/- line counts."""
    files: list[dict[str, object]] = []
    if not diff_text.strip():
        return files

    blocks = re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE)
    for block in blocks:
        blk = block.strip("\n")
        if not blk.startswith("diff --git "):
            continue
        header_line = blk.splitlines()[0]
        m = re.match(r"^diff --git a/(.+?) b/(.+)$", header_line)
        file_path = m.group(2) if m else header_line[11:].strip()

        status = "modified"
        if "\nnew file mode " in blk:
            status = "added"
        elif "\ndeleted file mode " in blk:
            status = "deleted"
        elif "\nrename from " in blk:
            status = "renamed"

        additions = 0
        deletions = 0
        for ln in blk.splitlines():
            if ln.startswith("+++") or ln.startswith("---"):
                continue
            if ln.startswith("+"):
                additions += 1
            elif ln.startswith("-"):
                deletions += 1

        base_name = Path(file_path).name.lower()
        sensitive = (
            base_name not in SENSITIVE_SAFE_ENV_NAMES
            and (
                base_name in SENSITIVE_BASENAME_EXACT
                or base_name.startswith(".env.")
                or base_name.startswith("id_rsa")
                or base_name.startswith("id_ed25519")
                or base_name.endswith(SENSITIVE_EXTENSIONS)
            )
        )
        files.append(
            {
                "path": file_path,
                "status": status,
                "additions": additions,
                "deletions": deletions,
                "sensitive": sensitive,
                "patch": blk[:18_000],
            }
        )
    return files


def preview_worktree_diff(
    repo_root: Path,
    *,
    worktree_path: Path | None = None,
    branch_name: str | None = None,
    target_branch: str | None = None,
    base_commit: str | None = None,
    stored_diff: str = "",
    stored_diff_stat: str = "",
) -> dict[str, object]:
    """Build a structured pre-merge review gate summary (files, +/- counts, sensitive alerts, repo hygiene)."""
    diff_stat = stored_diff_stat
    diff_full = stored_diff
    sensitive_files: list[str] = []
    untracked_files: list[str] = []

    if worktree_path and worktree_path.exists():
        diff_stat, diff_full = capture_worktree_diff(worktree_path, base_commit=base_commit)
        sensitive_files = _find_sensitive_worktree_files(worktree_path)
        st = _git(["status", "--porcelain", "-uall"], cwd=worktree_path)
        for raw in st.stdout.splitlines():
            if raw.startswith("?? "):
                untracked_files.append(raw[3:].strip().strip('"'))

    parsed_files = _parse_unified_diff_files(diff_full)
    seen_paths = {str(f["path"]) for f in parsed_files}
    for u_path in untracked_files:
        if u_path in seen_paths:
            continue
        is_sens = u_path in sensitive_files
        patch_preview = ""
        if worktree_path and not is_sens:
            cand = (worktree_path / u_path).resolve()
            if cand.is_file() and cand.is_relative_to(worktree_path.resolve()):
                try:
                    raw_txt = cand.read_text(encoding="utf-8", errors="replace")[:6000]
                    patch_preview = "\n".join(f"+{ln}" for ln in raw_txt.splitlines()[:120])
                except OSError:
                    patch_preview = ""
        parsed_files.append(
            {
                "path": u_path,
                "status": "added",
                "additions": len(patch_preview.splitlines()) if patch_preview else 0,
                "deletions": 0,
                "sensitive": is_sens,
                "patch": patch_preview or "(archivo nuevo sin rastrear)",
            }
        )

    for f in parsed_files:
        if f.get("sensitive") and str(f["path"]) not in sensitive_files:
            sensitive_files.append(str(f["path"]))

    repo_clean = True
    current_branch = ""
    warnings: list[str] = []
    if repo_root.exists():
        current_branch = get_current_branch(repo_root)
        main_st = _git(["status", "--porcelain"], cwd=repo_root)
        if main_st.stdout.strip():
            repo_clean = False
            warnings.append(
                "El repositorio principal tiene cambios sin commitear. Haz commit o stash antes de mergear."
            )

    if sensitive_files:
        warnings.append(
            f"Archivos sensibles detectados ({', '.join(sensitive_files[:5])}): el merge seguro está bloqueado hasta retirarlos."
        )

    can_merge = bool(branch_name and target_branch and repo_clean and not sensitive_files)
    return {
        "branch_name": branch_name or "",
        "target_branch": target_branch or "",
        "current_branch": current_branch,
        "repo_clean": repo_clean,
        "can_merge": can_merge,
        "sensitive_files": sensitive_files,
        "warnings": warnings,
        "diff_stat": diff_stat,
        "total_files": len(parsed_files),
        "total_additions": sum(int(f["additions"]) for f in parsed_files),
        "total_deletions": sum(int(f["deletions"]) for f in parsed_files),
        "files": parsed_files,
    }
