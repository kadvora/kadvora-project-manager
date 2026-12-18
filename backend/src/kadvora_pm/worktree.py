"""Safe Git branch & worktree isolation for parallel multi-agent editing.

Branching convention (avoids Git ref path collisions like feature/x vs feature/x/worker):
- Main branch (`main` / `master`) is never mutated directly by workers.
- Every isolated worker branches from the active project branch (`base_branch`, e.g. `feature/auth`)
  into `agents/<base-branch-slug>/<role-slug>-<short-id>` inside `<repo>/.pm-worktrees/<run-id>`.
- Merging back into `base_branch` or discarding the worktree requires an explicit action.
"""

from __future__ import annotations

import fcntl
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_REPO_MERGE_LOCKS_GUARD = threading.Lock()
_REPO_MERGE_LOCKS: dict[str, threading.RLock] = {}
_REPO_LOCK_DEPTH = threading.local()
_BACKUP_REF_KEEP_LIMIT = 40

_GIT_STRIP_ENV_PREFIXES = (
    "KADVORA_PM_",
    "PM_",
    "OPENROUTER_",
    "OPENAI_",
    "ANTHROPIC_",
    "GEMINI_",
    "LUTHEOS_",
    "OPENUNCENSORED_",
)
_GIT_STRIP_ENV_SUFFIXES = (
    "_API_KEY",
    "_SECRET",
    "_TOKEN",
    "_PASSWORD",
    "_CREDENTIAL",
    "_CREDENTIALS",
)


def _sanitized_git_env() -> dict[str, str]:
    """Build a child environment for Hub-driven Git commands without provider API keys or Hub tokens."""
    clean: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if upper.startswith(_GIT_STRIP_ENV_PREFIXES) or upper.endswith(_GIT_STRIP_ENV_SUFFIXES):
            continue
        clean[key] = value
    clean["GIT_TERMINAL_PROMPT"] = "0"
    return clean


@contextmanager
def repo_git_lock(repo_root: Path) -> Iterator[None]:
    """Serialize Git mutations per repository across threads and external CLI processes (re-entrant per thread)."""
    key = str(repo_root.resolve())
    with _REPO_MERGE_LOCKS_GUARD:
        tlock = _REPO_MERGE_LOCKS.get(key)
        if tlock is None:
            tlock = threading.RLock()
            _REPO_MERGE_LOCKS[key] = tlock

    depths: dict[str, int] = getattr(_REPO_LOCK_DEPTH, "depths", None)  # type: ignore[assignment]
    if depths is None:
        depths = {}
        _REPO_LOCK_DEPTH.depths = depths

    with tlock:
        depth = depths.get(key, 0)
        if depth > 0:
            depths[key] = depth + 1
            try:
                yield
            finally:
                depths[key] = depth
            return

        git_dir_proc = _git(["rev-parse", "--git-common-dir"], cwd=repo_root)
        git_dir_raw = git_dir_proc.stdout.strip() if git_dir_proc.returncode == 0 else ".git"
        git_dir = Path(git_dir_raw)
        if not git_dir.is_absolute():
            git_dir = (repo_root / git_dir).resolve()
        lock_path = git_dir / "kadvora-merge.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            depths[key] = 1
            try:
                yield
            finally:
                depths.pop(key, None)
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


_repo_merge_lock = repo_git_lock

SENSITIVE_BASENAME_EXACT = {
    ".env",
    "hub.token",
    "hub.db",
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "id_ecdsa",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".htpasswd",
    "credentials.json",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "master.key",
    "private.key",
    "kubeconfig",
}
SENSITIVE_SAFE_ENV_NAMES = {".env.example", ".env.sample", ".env.template", ".env.dist"}
SENSITIVE_EXTENSIONS = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".sqlite", ".sqlite3", ".db")
SENSITIVE_DIR_SEGMENTS = {".ssh", ".aws", ".gnupg"}


def _is_sensitive_path(rel_path: str) -> bool:
    p = Path(rel_path)
    name = p.name.lower()
    if name in SENSITIVE_SAFE_ENV_NAMES:
        return False
    dir_parts = {part.lower() for part in p.parts[:-1]}
    if dir_parts & SENSITIVE_DIR_SEGMENTS:
        return True
    return (
        name in SENSITIVE_BASENAME_EXACT
        or name.startswith(".env.")
        or name.startswith("id_rsa")
        or name.startswith("id_ed25519")
        or name.startswith("id_ecdsa")
        or (name.startswith("service-account") and name.endswith(".json"))
        or name.endswith(SENSITIVE_EXTENSIONS)
    )


def _parse_porcelain_z(raw_stdout: str) -> list[tuple[str, str, str | None]]:
    """Parse `git status --porcelain=v1 -z -uall` into `(xy, path, orig_path)` tuples safely."""
    tokens = raw_stdout.split("\0")
    entries: list[tuple[str, str, str | None]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if len(tok) < 4:
            i += 1
            continue
        xy = tok[:2]
        path1 = tok[3:]
        orig_path: str | None = None
        if "R" in xy or "C" in xy:
            if i + 1 < len(tokens):
                orig_path = tokens[i + 1]
                i += 1
        entries.append((xy, path1, orig_path))
        i += 1
    return entries


def _find_sensitive_worktree_files(worktree_path: Path) -> list[str]:
    """Detect untracked, modified, staged, or renamed secret files inside an agent worktree."""
    st = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path)
    flagged: list[str] = []
    seen: set[str] = set()
    for _xy, path1, orig_path in _parse_porcelain_z(st.stdout):
        is_sens_dest = _is_sensitive_path(path1)
        is_sens_orig = bool(orig_path and _is_sensitive_path(orig_path))
        if is_sens_dest or is_sens_orig:
            if path1 and path1 not in seen:
                flagged.append(path1)
                seen.add(path1)
            if is_sens_orig and orig_path and orig_path not in seen:
                flagged.append(orig_path)
                seen.add(orig_path)
    pre_staged = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path)
    for path in pre_staged.stdout.split("\0"):
        if path and _is_sensitive_path(path) and path not in seen:
            flagged.append(path)
            seen.add(path)
    return flagged


def _find_sensitive_branch_files(
    git_cwd: Path,
    branch_ref: str,
    *,
    base_commit: str | None = None,
    target_branch: str | None = None,
    include_history: bool = True,
) -> list[str]:
    """Scan committed files added/modified on `branch_ref` since `base_commit` / merge-base.

    Closes the bypass where an agent commits a secret inside the worktree before merge.
    When `include_history` is True (e.g., `--no-ff` merges), also inspects intermediate commits
    so secrets committed and later deleted on the branch still cannot enter `target_branch` history.
    """
    if not branch_ref:
        return []
    verify_branch = _git(["rev-parse", "--verify", f"{branch_ref}^{{commit}}"], cwd=git_cwd)
    if verify_branch.returncode != 0:
        return []

    base_refs: list[str] = []
    if base_commit:
        v_base = _git(["rev-parse", "--verify", f"{base_commit}^{{commit}}"], cwd=git_cwd)
        if v_base.returncode == 0 and v_base.stdout.strip():
            base_refs.append(v_base.stdout.strip())
    if target_branch and target_branch != "HEAD":
        mb = _git(["merge-base", target_branch, branch_ref], cwd=git_cwd)
        if mb.returncode == 0 and mb.stdout.strip():
            mb_sha = mb.stdout.strip()
            if mb_sha not in base_refs:
                base_refs.append(mb_sha)

    flagged: list[str] = []
    seen: set[str] = set()
    for base_ref in base_refs:
        diff_proc = _git(
            ["diff", "--name-only", "-z", "--diff-filter=ACMR", f"{base_ref}..{branch_ref}"],
            cwd=git_cwd,
        )
        if diff_proc.returncode == 0:
            for path in diff_proc.stdout.split("\0"):
                if path and _is_sensitive_path(path) and path not in seen:
                    flagged.append(path)
                    seen.add(path)

        if include_history:
            rev_proc = _git(["rev-list", "--max-count=200", f"{base_ref}..{branch_ref}"], cwd=git_cwd)
            if rev_proc.returncode == 0:
                for commit_sha in [ln.strip() for ln in rev_proc.stdout.splitlines() if ln.strip()]:
                    dt = _git(
                        [
                            "diff-tree",
                            "--no-commit-id",
                            "--name-only",
                            "-r",
                            "-z",
                            "--diff-filter=ACR",
                            commit_sha,
                        ],
                        cwd=git_cwd,
                    )
                    if dt.returncode == 0:
                        for path in dt.stdout.split("\0"):
                            if path and _is_sensitive_path(path) and path not in seen:
                                flagged.append(path)
                                seen.add(path)
    return flagged


def _prune_backup_refs(repo_root: Path, keep: int = _BACKUP_REF_KEEP_LIMIT) -> int:
    """Keep the newest `keep` refs under `refs/kadvora-backups/` and delete older stale refs."""
    if keep <= 0:
        return 0
    proc = _git(["for-each-ref", "--format=%(refname)", "refs/kadvora-backups/"], cwd=repo_root)
    if proc.returncode != 0:
        return 0
    refs = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if len(refs) <= keep:
        return 0

    def _ref_sort_key(ref: str) -> tuple[int, str]:
        m = re.search(r"-(\d+)$", ref)
        return (int(m.group(1)) if m else 0, ref)

    refs.sort(key=_ref_sort_key, reverse=True)
    pruned = 0
    for stale_ref in refs[keep:]:
        if _git(["update-ref", "-d", stale_ref], cwd=repo_root).returncode == 0:
            pruned += 1
    return pruned


class WorktreeError(RuntimeError):
    """Raised when Git worktree preparation or merge cannot proceed safely."""


@dataclass
class WorktreeInfo:
    repo_root: Path
    worktree_path: Path
    base_branch: str
    base_commit: str
    branch_name: str


def _git(
    args: list[str],
    cwd: Path,
    *,
    input_text: str | None = None,
    disable_hooks: bool = False,
) -> subprocess.CompletedProcess[str]:
    cmd = ["git"]
    if disable_hooks:
        cmd.extend(["-c", "core.hooksPath=/dev/null"])
    cmd.extend(args)
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
        env=_sanitized_git_env(),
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
    *,
    expected_base_branch: str | None = None,
) -> WorktreeInfo:
    repo_root = find_repo_root(project_path)
    if repo_root is None:
        raise WorktreeError(f"{project_path} no es un repositorio Git; usa isolation='readonly' o 'inplace'.")

    with _repo_merge_lock(repo_root):
        base_commit = get_head_commit(repo_root)
        if not base_commit:
            raise WorktreeError(
                f"El repositorio {repo_root} aún no tiene commits (HEAD vacío); haz un commit inicial antes de usar worktrees."
            )

        base_branch = get_current_branch(repo_root)
        if (
            expected_base_branch
            and expected_base_branch != "HEAD"
            and base_branch
            and base_branch != expected_base_branch
        ):
            raise WorktreeError(
                f"La rama activa cambió de '{expected_base_branch}' a '{base_branch}' mientras la tarea "
                "esperaba en cola. Relanza la tarea sobre la rama actual para evitar mezclar cambios."
            )

        branch_name = build_agent_branch_name(base_branch, role_name, run_id)
        worktrees_dir = repo_root / ".pm-worktrees"
        worktrees_dir.mkdir(parents=True, exist_ok=True)
        _ensure_local_exclude(repo_root)

        worktree_path = worktrees_dir / run_id
        proc = _git(
            ["worktree", "add", "-b", branch_name, str(worktree_path), base_commit],
            cwd=repo_root,
            disable_hooks=True,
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
    base_commit: str | None = None,
    run_id: str | None = None,
    squash: bool = False,
    cleanup: bool = False,
) -> dict[str, Any]:
    """Merge an agent's branch cleanly into `target_branch` with per-repo lock, rollback, and secret protection."""
    with _repo_merge_lock(repo_root):
        return _merge_agent_branch_locked(
            repo_root,
            branch_name,
            target_branch,
            worktree_path=worktree_path,
            base_commit=base_commit,
            run_id=run_id,
            squash=squash,
            cleanup=cleanup,
        )


def _merge_agent_branch_locked(
    repo_root: Path,
    branch_name: str,
    target_branch: str,
    *,
    worktree_path: Path | None = None,
    base_commit: str | None = None,
    run_id: str | None = None,
    squash: bool = False,
    cleanup: bool = False,
) -> dict[str, Any]:
    if worktree_path and worktree_path.exists():
        wt_status = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path)
        entries = _parse_porcelain_z(wt_status.stdout)
        sensitive_wt = _find_sensitive_worktree_files(worktree_path)
        if sensitive_wt:
            raise WorktreeError(
                f"Merge bloqueado por seguridad: archivos sensibles detectados en el worktree ({', '.join(sensitive_wt[:5])}). "
                "Elimínalos o añádelos a .gitignore antes de mergear."
            )
        if entries:
            safe_paths: list[str] = []
            safe_seen: set[str] = set()
            for _xy, path1, orig_path in entries:
                for p in (path1, orig_path):
                    if p and p not in safe_seen:
                        safe_paths.append(p)
                        safe_seen.add(p)
            if safe_paths:
                add_proc = _git(
                    ["--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"],
                    cwd=worktree_path,
                    input_text="\0".join(safe_paths) + "\0",
                    disable_hooks=True,
                )
                if add_proc.returncode != 0:
                    raise WorktreeError(f"No se pudieron preparar los archivos del worktree: {add_proc.stderr.strip()}")
            staged_check = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path)
            staged_sensitive = [p for p in staged_check.stdout.split("\0") if p and _is_sensitive_path(p)]
            if staged_sensitive:
                raise WorktreeError(
                    f"Merge bloqueado por seguridad: archivos sensibles detectados en el índice ({', '.join(staged_sensitive[:5])})."
                )
            cproc = _git(
                ["commit", "--no-verify", "-m", f"chore(agent): snapshot changes from {branch_name}"],
                cwd=worktree_path,
                disable_hooks=True,
            )
            if cproc.returncode != 0 and "nothing to commit" not in (cproc.stdout + cproc.stderr):
                cproc = _git(
                    [
                        "-c",
                        "commit.gpgsign=false",
                        "commit",
                        "--no-verify",
                        "-m",
                        f"chore(agent): snapshot changes from {branch_name}",
                    ],
                    cwd=worktree_path,
                    disable_hooks=True,
                )
            if cproc.returncode != 0 and "nothing to commit" not in (cproc.stdout + cproc.stderr):
                raise WorktreeError(f"No se pudo commitear en el worktree: {cproc.stderr.strip()}")

    # Scan committed branch changes (`base_commit..branch_name` & `merge-base..branch_name`) BEFORE touching repo_root
    scan_cwd = worktree_path if (worktree_path and worktree_path.exists()) else repo_root
    committed_sensitive = _find_sensitive_branch_files(
        scan_cwd,
        branch_name,
        base_commit=base_commit,
        target_branch=target_branch,
        include_history=not squash,
    )
    if committed_sensitive:
        raise WorktreeError(
            f"Merge bloqueado por seguridad: archivos sensibles detectados en los commits de la rama "
            f"({', '.join(committed_sensitive[:5])}). Elimínalos del historial de la rama o descarta el worktree."
        )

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
            unique_slug = _slugify(run_id, max_len=16) if run_id else _slugify(branch_name, max_len=16)
            ts_ms = time.time_ns() // 1_000_000
            candidate_ref = f"refs/kadvora-backups/pre-merge-{safe_target}-{unique_slug}-{ts_ms}"
            if _git(["update-ref", candidate_ref, t_rev.stdout.strip()], cwd=repo_root).returncode == 0:
                pre_merge_backup_ref = candidate_ref
                _prune_backup_refs(repo_root)

    original_branch = get_current_branch(repo_root)
    switched_branch = False
    if original_branch != target_branch and target_branch != "HEAD":
        sw = _git(["checkout", target_branch], cwd=repo_root, disable_hooks=True)
        if sw.returncode != 0:
            raise WorktreeError(f"No se pudo cambiar a {target_branch}: {sw.stderr.strip()}")
        switched_branch = True

    try:
        merge_cmd = (
            ["merge", "--squash", branch_name]
            if squash
            else [
                "merge",
                "--no-ff",
                "--no-verify",
                branch_name,
                "-m",
                f"merge(agent): {branch_name} into {target_branch}",
            ]
        )
        mproc = _git(merge_cmd, cwd=repo_root, disable_hooks=True)
        if mproc.returncode != 0 and (
            "signing" in (mproc.stderr or "").lower() or "gpg" in (mproc.stderr or "").lower()
        ):
            mproc = _git(["-c", "commit.gpgsign=false", *merge_cmd], cwd=repo_root, disable_hooks=True)
        if mproc.returncode != 0:
            if squash:
                # `git merge --squash` creates no MERGE_HEAD, so `merge --abort` fails; reset --merge restores cleanly
                _git(["reset", "--merge"], cwd=repo_root, disable_hooks=True)
            else:
                _git(["merge", "--abort"], cwd=repo_root, disable_hooks=True)
            raise WorktreeError(
                f"Conflicto al mergear {branch_name} en {target_branch} (merge abortado sin daños): "
                f"{mproc.stdout.strip()} {mproc.stderr.strip()}"
            )

        if squash:
            sproc = _git(
                ["commit", "--no-verify", "-m", f"feat(agent): squash {branch_name} into {target_branch}"],
                cwd=repo_root,
                disable_hooks=True,
            )
            if sproc.returncode != 0 and "nothing to commit" not in (sproc.stdout + sproc.stderr):
                sproc = _git(
                    [
                        "-c",
                        "commit.gpgsign=false",
                        "commit",
                        "--no-verify",
                        "-m",
                        f"feat(agent): squash {branch_name} into {target_branch}",
                    ],
                    cwd=repo_root,
                    disable_hooks=True,
                )
            if sproc.returncode != 0 and "nothing to commit" not in (sproc.stdout + sproc.stderr):
                _git(["reset", "--merge"], cwd=repo_root, disable_hooks=True)
                raise WorktreeError(
                    f"Falló el commit de squash para {branch_name} (revertido limpiamente): {sproc.stderr.strip()}"
                )
    finally:
        if switched_branch and original_branch and original_branch != "HEAD":
            _git(["checkout", original_branch], cwd=repo_root, disable_hooks=True)

    worktree_cleaned = False
    branch_deleted = False
    if cleanup:
        if worktree_path and worktree_path.exists():
            rm_proc = _git(["worktree", "remove", "--force", str(worktree_path)], cwd=repo_root, disable_hooks=True)
            if rm_proc.returncode != 0:
                shutil.rmtree(worktree_path, ignore_errors=True)
                _git(["worktree", "prune"], cwd=repo_root, disable_hooks=True)
            worktree_cleaned = not worktree_path.exists()
        elif worktree_path is not None:
            _git(["worktree", "prune"], cwd=repo_root, disable_hooks=True)
            worktree_cleaned = True

        if branch_name and branch_name.startswith("agents/"):
            br_proc = _git(["branch", "-D", branch_name], cwd=repo_root, disable_hooks=True)
            branch_deleted = br_proc.returncode == 0

    return {
        "status": "merged",
        "source_branch": branch_name,
        "target_branch": target_branch,
        "pre_merge_backup_ref": pre_merge_backup_ref,
        "worktree_cleaned": worktree_cleaned,
        "branch_deleted": branch_deleted,
    }


def discard_worktree(
    repo_root: Path,
    worktree_path: Path | None,
    branch_name: str | None,
) -> dict[str, Any]:
    """Remove an isolated worktree directory and delete its temporary agent branch after creating a backup ref.

    Snapshots ONLY safe (non-sensitive) uncommitted/untracked changes inside the worktree into a temporary
    no-verify/no-gpgsign commit BEFORE writing `refs/kadvora-backups/...` so discarded work remains recoverable
    without ever hashing sensitive secret files into `.git/objects`.
    """
    with _repo_merge_lock(repo_root):
        return _discard_worktree_locked(repo_root, worktree_path, branch_name)


def _discard_worktree_locked(
    repo_root: Path,
    worktree_path: Path | None,
    branch_name: str | None,
) -> dict[str, Any]:
    backup_ref = ""
    snapshotted_uncommitted = False
    if worktree_path and worktree_path.exists() and branch_name and branch_name.startswith("agents/"):
        wt_status = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path)
        entries = _parse_porcelain_z(wt_status.stdout)
        if entries:
            safe_paths: list[str] = []
            safe_seen: set[str] = set()
            sensitive_paths: list[str] = []
            sensitive_seen: set[str] = set()
            for _xy, path1, orig_path in entries:
                is_sens = _is_sensitive_path(path1) or bool(orig_path and _is_sensitive_path(orig_path))
                if is_sens:
                    for p in (path1, orig_path):
                        if p and p not in sensitive_seen:
                            sensitive_paths.append(p)
                            sensitive_seen.add(p)
                else:
                    for p in (path1, orig_path):
                        if p and p not in safe_seen:
                            safe_paths.append(p)
                            safe_seen.add(p)

            skip_snapshot = False
            # Unstage any sensitive files that might ALREADY have been staged before discard
            pre_staged = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path)
            pre_staged_sens = [
                p for p in pre_staged.stdout.split("\0") if p and (p in sensitive_seen or _is_sensitive_path(p))
            ]
            if pre_staged_sens:
                reset_proc = _git(
                    ["--literal-pathspecs", "reset", "-q", "HEAD", "--", *pre_staged_sens],
                    cwd=worktree_path,
                    disable_hooks=True,
                )
                if reset_proc.returncode != 0:
                    skip_snapshot = True

            # Stage ONLY explicitly vetted safe paths via NUL pathspec (sensitive files NEVER enter `.git/objects`)
            if not skip_snapshot and safe_paths:
                add_proc = _git(
                    ["--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"],
                    cwd=worktree_path,
                    input_text="\0".join(safe_paths) + "\0",
                    disable_hooks=True,
                )
                if add_proc.returncode != 0:
                    skip_snapshot = True

            if not skip_snapshot:
                staged = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path)
                staged_files = [p for p in staged.stdout.split("\0") if p]
                has_staged_secret = any(p in sensitive_seen or _is_sensitive_path(p) for p in staged_files)
                if staged_files and not has_staged_secret:
                    snap = _git(
                        [
                            "-c",
                            "commit.gpgsign=false",
                            "-c",
                            "user.name=Kadvora Hub",
                            "-c",
                            "user.email=hub@kadvora.local",
                            "commit",
                            "--no-verify",
                            "-m",
                            f"chore(kadvora): pre-discard backup snapshot for {branch_name}",
                        ],
                        cwd=worktree_path,
                        disable_hooks=True,
                    )
                    if snap.returncode == 0:
                        snapshotted_uncommitted = True

    if branch_name and branch_name.startswith("agents/"):
        rev = _git(["rev-parse", "--verify", f"refs/heads/{branch_name}"], cwd=repo_root)
        if rev.returncode == 0 and rev.stdout.strip():
            safe_slug = _slugify(branch_name, max_len=48)
            ts_ms = time.time_ns() // 1_000_000
            candidate_ref = f"refs/kadvora-backups/{safe_slug}-{ts_ms}"
            upd = _git(["update-ref", candidate_ref, rev.stdout.strip()], cwd=repo_root)
            if upd.returncode == 0:
                backup_ref = candidate_ref
                _prune_backup_refs(repo_root)

    if worktree_path and worktree_path.exists():
        proc = _git(["worktree", "remove", "--force", str(worktree_path)], cwd=repo_root, disable_hooks=True)
        if proc.returncode != 0:
            shutil.rmtree(worktree_path, ignore_errors=True)
            _git(["worktree", "prune"], cwd=repo_root, disable_hooks=True)

    if branch_name and branch_name.startswith("agents/"):
        _git(["branch", "-D", branch_name], cwd=repo_root, disable_hooks=True)

    return {
        "status": "discarded",
        "worktree_path": str(worktree_path) if worktree_path else "",
        "branch_name": branch_name or "",
        "backup_ref": backup_ref,
        "snapshotted_uncommitted": bool(snapshotted_uncommitted),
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

        sensitive = _is_sensitive_path(file_path)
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

    # Always scan committed branch delta as well (even if diff_full was truncated or worktree is clean)
    if branch_name:
        scan_cwd = worktree_path if (worktree_path and worktree_path.exists()) else repo_root
        if scan_cwd.exists():
            for path in _find_sensitive_branch_files(
                scan_cwd,
                branch_name,
                base_commit=base_commit,
                target_branch=target_branch,
                include_history=True,
            ):
                if path not in sensitive_files:
                    sensitive_files.append(path)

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
