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
import subprocess
import tempfile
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
_DIFF_TRUNCATION_MARKER = "... [diff truncated for length]"
_REDACTED_SENSITIVE_PATCH = "(sensitive content hidden for security)"

REGENERABLE_IGNORED_DIR_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".pyright",
    ".hypothesis",
    ".tox",
    ".nox",
    ".venv",
    "venv",
    "node_modules",
    ".next",
    ".nuxt",
    ".turbo",
    ".vite",
    ".parcel-cache",
    ".cache",
    ".svelte-kit",
    ".angular",
    "dist",
    "dist-demo",
    "build",
    "coverage",
    "htmlcov",
    "target",
    ".gradle",
    ".pm-worktrees",
}
REGENERABLE_IGNORED_BASENAMES = {
    ".DS_Store",
    "Thumbs.db",
    ".coverage",
    ".eslintcache",
    ".stylelintcache",
}
REGENERABLE_IGNORED_SUFFIXES = (".pyc", ".pyo", ".pyd", ".tsbuildinfo", ".swp", ".swo")
_HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{40,64}$")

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


_GIT_CONTEXT_ENV_KEYS = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_CEILING_DIRECTORIES",
        "GIT_PREFIX",
    }
)


def _sanitized_git_env() -> dict[str, str]:
    """Build a child environment for Hub-driven Git commands without provider keys, Hub tokens, or inherited GIT_* overrides."""
    clean: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if (
            upper in _GIT_CONTEXT_ENV_KEYS
            or upper.startswith(_GIT_STRIP_ENV_PREFIXES)
            or upper.endswith(_GIT_STRIP_ENV_SUFFIXES)
        ):
            continue
        clean[key] = value
    clean["GIT_TERMINAL_PROMPT"] = "0"
    clean["LC_ALL"] = "C"
    clean["LANG"] = "C"
    return clean


@contextmanager
def repo_git_lock(repo_root: Path) -> Iterator[None]:
    """Serialize Git mutations per repository across threads and external CLI processes (re-entrant per thread).

    Uses the canonical resolved `--git-common-dir` for both thread-lock and file-lock identity so nested
    acquisitions across a main checkout and any linked worktree never self-deadlock.
    """
    git_dir_proc = _git(["rev-parse", "--git-common-dir"], cwd=repo_root, read_only=True)
    if git_dir_proc.returncode != 0 or not git_dir_proc.stdout.strip():
        raise WorktreeError(
            f"Could not resolve Git directory for {repo_root}: {git_dir_proc.stderr.strip()}"
        )
    git_dir = Path(git_dir_proc.stdout.strip())
    if not git_dir.is_absolute():
        git_dir = repo_root / git_dir
    git_dir = git_dir.resolve()
    key = str(git_dir)
    lock_path = git_dir / "kadvora-merge.lock"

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


def _is_regenerable_ignored_path(rel_path: str) -> bool:
    """Return True only for known regenerable build/test/tool cache artifacts safe to auto-clean."""
    p = Path(rel_path)
    if p.name in REGENERABLE_IGNORED_BASENAMES or p.name.endswith(REGENERABLE_IGNORED_SUFFIXES):
        return True
    for part in p.parts[:-1]:
        if part in REGENERABLE_IGNORED_DIR_NAMES or part.endswith(".egg-info"):
            return True
    return False


def _find_unbacked_ignored_files(worktree_path: Path) -> list[str]:
    """Return gitignored files in `worktree_path` that are NOT known regenerable caches."""
    proc = _git(
        ["-c", "core.quotePath=false", "ls-files", "--others", "--ignored", "--exclude-standard", "-z"],
        cwd=worktree_path,
        read_only=True,
    )
    if proc.returncode != 0:
        raise WorktreeError(f"Could not check ignored files in worktree: {proc.stderr.strip()}")
    return [p for p in proc.stdout.split("\0") if p and not _is_regenerable_ignored_path(p)]


def _resolve_valid_commit(cwd: Path, ref: str | None) -> str | None:
    """Verify that `ref` resolves to a valid Git commit SHA, returning the full SHA or None."""
    if not ref or not ref.strip():
        return None
    proc = _git(["rev-parse", "--verify", "--quiet", f"{ref.strip()}^{{commit}}"], cwd=cwd, read_only=True)
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def _resolve_local_branch_or_commit(cwd: Path, ref: str | None) -> str | None:
    """Resolve `ref` preferring `refs/heads/<ref>` over ambiguous tags/refs (prevents tag spoofing)."""
    if not ref or not ref.strip():
        return None
    clean = ref.strip()
    if clean.startswith("refs/") or _HEX_SHA_RE.match(clean):
        return _resolve_valid_commit(cwd, clean)
    return _resolve_valid_commit(cwd, f"refs/heads/{clean}")


def _unquote_git_c_path(raw: str) -> str:
    """Decode a C-quoted Git path token (`"a/foo\\"bar\\t.env"` -> `a/foo"bar\t.env`)."""
    if not (len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"'):
        return raw
    inner = raw[1:-1]
    out = bytearray()
    i = 0
    n = len(inner)
    esc_map = {
        "a": b"\a",
        "b": b"\b",
        "f": b"\f",
        "n": b"\n",
        "r": b"\r",
        "t": b"\t",
        "v": b"\v",
        "\\": b"\\",
        '"': b'"',
    }
    while i < n:
        ch = inner[i]
        if ch == "\\" and i + 1 < n:
            nxt = inner[i + 1]
            if nxt in esc_map:
                out.extend(esc_map[nxt])
                i += 2
                continue
            if nxt in "01234567" and i + 3 < n and all(c in "01234567" for c in inner[i + 1 : i + 4]):
                out.append(int(inner[i + 1 : i + 4], 8) & 0xFF)
                i += 4
                continue
            out.extend(nxt.encode("utf-8"))
            i += 2
            continue
        out.extend(ch.encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace")


def _parse_diff_git_header_paths(header_line: str) -> tuple[str, str] | None:
    """Parse `(a_path, b_path)` from a `diff --git` header (supports C-quoted paths; returns None if ambiguous)."""
    if not header_line.startswith("diff --git "):
        return None
    rest = header_line[11:]
    tokens: list[str] = []
    i = 0
    n = len(rest)
    while i < n and len(tokens) < 2:
        while i < n and rest[i] == " ":
            i += 1
        if i >= n:
            break
        if rest[i] == '"':
            j = i + 1
            while j < n:
                if rest[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if rest[j] == '"':
                    j += 1
                    break
                j += 1
            else:
                return None
            tokens.append(_unquote_git_c_path(rest[i:j]))
            i = j
        else:
            # Unquoted path: if this is the first token, split at the ` b/` or ` "b/` delimiter
            if len(tokens) == 0:
                m_unq = re.match(r"^a/(.+?) (b/.+|\"b/.+\")$", rest[i:])
                if not m_unq:
                    return None
                a_raw = m_unq.group(1)
                b_tok = m_unq.group(2)
                b_raw = _unquote_git_c_path(b_tok)
                if b_raw.startswith("b/"):
                    return (a_raw, b_raw[2:])
                return None
            tokens.append(rest[i:])
            i = n
    if len(tokens) == 2 and tokens[0].startswith("a/") and tokens[1].startswith("b/"):
        return (tokens[0][2:], tokens[1][2:])
    return None


def _redact_sensitive_diff_blocks(diff_text: str) -> str:
    """Redact file content hunks of sensitive (or ambiguously parsed) paths before storing or serving unified diffs."""
    if not diff_text.strip():
        return diff_text
    parts = re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE)
    out: list[str] = []
    for part in parts:
        if not part.startswith("diff --git "):
            out.append(part)
            continue
        lines = part.splitlines()
        header_line = lines[0]
        parsed_hdr = _parse_diff_git_header_paths(header_line)
        # Fail-closed: if the diff header cannot be parsed unambiguously, redact the block!
        is_sensitive = parsed_hdr is None or _is_sensitive_path(parsed_hdr[0]) or _is_sensitive_path(parsed_hdr[1])
        if is_sensitive:
            a_path, b_path = parsed_hdr if parsed_hdr is not None else ("unknown", "unknown")
            safe_meta = [header_line]
            for ln in lines[1:]:
                if ln.startswith(
                    (
                        "new file mode ",
                        "deleted file mode ",
                        "old mode ",
                        "new mode ",
                        "rename from ",
                        "rename to ",
                        "copy from ",
                        "copy to ",
                    )
                ):
                    safe_meta.append(ln)
                elif ln.startswith(("index ", "--- ", "+++ ", "@@ ")):
                    break
            safe_meta.append(f"--- a/{a_path}")
            safe_meta.append(f"+++ b/{b_path}")
            safe_meta.append(_REDACTED_SENSITIVE_PATCH)
            out.append("\n".join(safe_meta) + "\n")
        else:
            out.append(part)
    return "".join(out)


def _find_sensitive_worktree_files(worktree_path: Path) -> list[str]:
    """Detect untracked, modified, staged, or renamed secret files inside an agent worktree."""
    st = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path, read_only=True)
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
    pre_staged = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path, read_only=True)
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

    Qualifies branch names strictly under `refs/heads/` (preventing tag spoofing) and, when
    `include_history` is True (e.g., `--no-ff` merges), scans the ENTIRE commit graph including
    merge commits (`git log -m`) without commit count caps so secrets committed and later deleted
    cannot enter `target_branch` history.
    """
    branch_sha = _resolve_local_branch_or_commit(git_cwd, branch_ref)
    if not branch_sha:
        return []

    base_refs: list[str] = []
    valid_base = _resolve_valid_commit(git_cwd, base_commit)
    if valid_base:
        base_refs.append(valid_base)
    if target_branch and target_branch != "HEAD":
        target_sha = _resolve_local_branch_or_commit(git_cwd, target_branch)
        if target_sha:
            mb = _git(["merge-base", target_sha, branch_sha], cwd=git_cwd, read_only=True)
            if mb.returncode == 0 and mb.stdout.strip():
                mb_sha = mb.stdout.strip()
                if mb_sha not in base_refs:
                    base_refs.append(mb_sha)

    flagged: list[str] = []
    seen: set[str] = set()
    for base_ref in base_refs:
        diff_proc = _git(
            ["-c", "core.quotePath=false", "diff", "--name-only", "-z", "--diff-filter=ACMR", f"{base_ref}..{branch_sha}"],
            cwd=git_cwd,
            read_only=True,
        )
        if diff_proc.returncode == 0:
            for path in diff_proc.stdout.split("\0"):
                if path and _is_sensitive_path(path) and path not in seen:
                    flagged.append(path)
                    seen.add(path)

        if include_history:
            hist_proc = _git(
                [
                    "-c",
                    "core.quotePath=false",
                    "log",
                    "--format=",
                    "--name-only",
                    "-z",
                    "--diff-filter=ACMR",
                    "-m",
                    f"{base_ref}..{branch_sha}",
                ],
                cwd=git_cwd,
                read_only=True,
            )
            if hist_proc.returncode == 0:
                for path in hist_proc.stdout.split("\0"):
                    if path and _is_sensitive_path(path) and path not in seen:
                        flagged.append(path)
                        seen.add(path)
    return flagged


def _prune_backup_refs(
    repo_root: Path,
    keep: int = _BACKUP_REF_KEEP_LIMIT,
    *,
    protected_refs: set[str] | None = None,
) -> int:
    """Keep the newest `keep` refs under `refs/kadvora-backups/` and never delete any `protected_refs`."""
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
    protected = protected_refs or set()
    excess = max(0, len(refs) - keep)
    pruned = 0
    for stale_ref in reversed(refs):
        if pruned >= excess:
            break
        if stale_ref in protected:
            continue
        if _git(["update-ref", "-d", stale_ref], cwd=repo_root, disable_hooks=True).returncode == 0:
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
    read_only: bool = False,
) -> subprocess.CompletedProcess[str]:
    cmd = ["git"]
    if read_only:
        cmd.append("--no-optional-locks")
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
    proc = _git(["rev-parse", "--show-toplevel"], cwd=path, read_only=True)
    if proc.returncode != 0:
        return None
    out = proc.stdout.strip()
    return Path(out) if out else None


def find_primary_repo_root(path: Path) -> Path | None:
    """Resolve the canonical primary checkout for `path`, collapsing linked Git worktrees to their main repo.

    Standalone nested Git repositories (`repo/nested` with their own `.git/`) and Git submodules keep their
    own repository identity (`git_dir == common_dir`), whereas linked worktrees (`git worktree add`, including
    `<repo>/.pm-worktrees/*` or sibling worktrees) share `--git-common-dir` and resolve to the main worktree.
    """
    proc = _git(
        ["rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir"],
        cwd=path,
        read_only=True,
    )
    if proc.returncode != 0:
        return find_repo_root(path)
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if len(lines) < 3:
        return Path(lines[0]).resolve() if lines else None
    toplevel = Path(lines[0]).resolve()
    git_dir = Path(lines[1]).resolve()
    common_dir = Path(lines[2]).resolve()
    if git_dir == common_dir:
        return toplevel

    wt_proc = _git(["worktree", "list", "--porcelain"], cwd=path, read_only=True)
    if wt_proc.returncode == 0 and wt_proc.stdout.strip():
        first_block = wt_proc.stdout.split("\n\n", 1)[0].splitlines()
        main_wt: Path | None = None
        is_bare = False
        for ln in first_block:
            if ln == "bare":
                is_bare = True
            elif ln.startswith("worktree "):
                raw_wt = ln[len("worktree ") :].strip()
                if raw_wt:
                    main_wt = Path(raw_wt).resolve()
        if is_bare:
            return toplevel
        if main_wt is not None:
            return main_wt

    if common_dir.name == ".git" and common_dir.parent.is_dir():
        return common_dir.parent.resolve()
    return toplevel


def _resolve_target_checkout(
    repo_root: Path,
    target_branch: str | None,
    *,
    exclude_worktree: Path | None = None,
) -> Path:
    """Return the active checkout currently holding `target_branch` (if checked out in a linked worktree), else `repo_root`.

    Git forbids checking out a branch in `repo_root` while that branch is already checked out in a linked worktree,
    so branch health checks and merges targeting `target_branch` must operate on the worktree owning that branch.
    """
    if not target_branch or target_branch == "HEAD" or not repo_root.exists():
        return repo_root
    wt_proc = _git(["worktree", "list", "--porcelain"], cwd=repo_root, read_only=True)
    if wt_proc.returncode != 0 or not wt_proc.stdout.strip():
        return repo_root
    expected_ref = f"refs/heads/{target_branch}"
    excluded_resolved = exclude_worktree.resolve() if exclude_worktree is not None else None
    for block in wt_proc.stdout.strip().split("\n\n"):
        wt_dir: Path | None = None
        branch_ref = ""
        is_bare = False
        for ln in block.splitlines():
            if ln == "bare":
                is_bare = True
            elif ln.startswith("worktree "):
                raw_wt = ln[len("worktree ") :].strip()
                if raw_wt:
                    wt_dir = Path(raw_wt).resolve()
            elif ln.startswith("branch "):
                branch_ref = ln[len("branch ") :].strip()
        if is_bare or wt_dir is None or branch_ref != expected_ref:
            continue
        if excluded_resolved is not None and wt_dir == excluded_resolved:
            continue
        if wt_dir.is_dir():
            return wt_dir
    return repo_root


def get_current_branch(repo_root: Path) -> str:
    proc = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root, read_only=True)
    if proc.returncode != 0:
        return "HEAD"
    return proc.stdout.strip() or "HEAD"


def get_head_commit(repo_root: Path) -> str | None:
    proc = _git(["rev-parse", "HEAD"], cwd=repo_root, read_only=True)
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
    git_dir_proc = _git(["rev-parse", "--git-common-dir"], cwd=repo_root, read_only=True)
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
        raise WorktreeError(f"{project_path} is not a Git repository; use isolation='readonly' or 'inplace'.")

    with _repo_merge_lock(repo_root):
        base_commit = get_head_commit(repo_root)
        if not base_commit:
            raise WorktreeError(
                f"Repository {repo_root} has no commits yet (empty HEAD); create an initial commit before using worktrees."
            )

        base_branch = get_current_branch(repo_root)
        if (
            expected_base_branch
            and expected_base_branch != "HEAD"
            and base_branch
            and base_branch != expected_base_branch
        ):
            raise WorktreeError(
                f"Active branch changed from '{expected_base_branch}' to '{base_branch}' while the task "
                "was queued. Relaunch the task on the current branch to avoid mixing changes."
            )

        branch_name = build_agent_branch_name(base_branch, role_name, run_id)
        primary_root = find_primary_repo_root(project_path) or repo_root
        worktrees_dir = primary_root / ".pm-worktrees"
        worktrees_dir.mkdir(parents=True, exist_ok=True)
        _ensure_local_exclude(primary_root)

        worktree_path = worktrees_dir / run_id
        proc = _git(
            ["worktree", "add", "-b", branch_name, str(worktree_path), base_commit],
            cwd=repo_root,
            disable_hooks=True,
        )
        if proc.returncode != 0:
            raise WorktreeError(f"Could not create worktree {branch_name}: {proc.stderr.strip()}")

        return WorktreeInfo(
            repo_root=primary_root,
            worktree_path=worktree_path,
            base_branch=base_branch,
            base_commit=base_commit,
            branch_name=branch_name,
        )


def _find_ignored_overwrite_conflicts(repo_root: Path, from_ref: str, to_ref: str) -> list[str]:
    """Detect ignored files in `repo_root` that would be overwritten by tracked paths in `from_ref..to_ref`."""
    diff_proc = _git(
        ["-c", "core.quotePath=false", "diff", "--name-only", "-z", "--diff-filter=ACMR", from_ref, to_ref],
        cwd=repo_root,
        read_only=True,
    )
    if diff_proc.returncode != 0:
        raise WorktreeError(f"Could not inspect incoming paths to protect ignored files: {diff_proc.stderr.strip()}")
    candidates: list[str] = []
    seen: set[str] = set()
    for rel in diff_proc.stdout.split("\0"):
        if not rel:
            continue
        p = Path(rel)
        # Check both the exact path and any parent prefix (catches file-vs-directory ignored collisions too)
        for cur in (p, *p.parents):
            s = cur.as_posix()
            if not s or s == "." or s in seen:
                continue
            if (repo_root / s).exists():
                candidates.append(s)
                seen.add(s)
    if not candidates:
        return []
    ls_proc = _git(
        [
            "-c",
            "core.quotePath=false",
            "--literal-pathspecs",
            "ls-files",
            "--others",
            "--ignored",
            "--exclude-standard",
            "-z",
            "--",
            *candidates,
        ],
        cwd=repo_root,
        read_only=True,
    )
    if ls_proc.returncode != 0:
        raise WorktreeError(f"Could not check ignored files in main repository: {ls_proc.stderr.strip()}")
    return [p for p in ls_proc.stdout.split("\0") if p]


def capture_worktree_diff_manifest(
    worktree_path: Path,
    base_commit: str | None = None,
    *,
    target_ref: str | None = None,
) -> list[dict[str, Any]]:
    """Capture complete exact per-file inventory (`path`, `status`, `additions`, `deletions`, `sensitive`)
    independent of the 80KB unified diff truncation limit. Requires both `--numstat` and `--name-status` to succeed."""
    if not worktree_path.exists():
        raise WorktreeError(f"Worktree {worktree_path} does not exist while capturing diff manifest.")
    diff_ref = base_commit or "HEAD"
    ref_args = [diff_ref, target_ref] if target_ref else [diff_ref]
    ns_proc = _git(["diff", "--numstat", "-z", *ref_args], cwd=worktree_path, read_only=True)
    if ns_proc.returncode != 0:
        raise WorktreeError(f"Could not capture diff numstat inventory: {ns_proc.stderr.strip()}")
    nst_proc = _git(["diff", "--name-status", "-z", *ref_args], cwd=worktree_path, read_only=True)
    if nst_proc.returncode != 0:
        raise WorktreeError(f"Could not capture diff file statuses: {nst_proc.stderr.strip()}")
    name_status_map = _parse_name_status_z(nst_proc.stdout)
    manifest: list[dict[str, Any]] = []
    for ns in _parse_numstat_z(ns_proc.stdout):
        ns_path = str(ns["path"])
        if ns_path not in name_status_map:
            raise WorktreeError(f"Missing Git status for path '{ns_path}' in diff manifest.")
        manifest.append(
            {
                "path": ns_path,
                "status": name_status_map[ns_path],
                "additions": int(ns["additions"]),
                "deletions": int(ns["deletions"]),
                "sensitive": _is_sensitive_path(ns_path),
            }
        )
    return manifest


def capture_worktree_diff(
    worktree_path: Path,
    base_commit: str | None = None,
    max_diff_chars: int = 80_000,
    *,
    target_ref: str | None = None,
    strict: bool = False,
) -> tuple[str, str]:
    """Return `(diff_stat, full_diff)` including uncommitted/untracked changes (or immutable `base..target_ref`), with secrets redacted."""
    if not worktree_path.exists():
        if strict:
            raise WorktreeError(f"Worktree {worktree_path} does not exist while capturing diff.")
        return ("", "")

    status_proc = _git(["status", "--short"], cwd=worktree_path, read_only=True) if not target_ref else None
    status_lines = status_proc.stdout.strip() if status_proc is not None else ""

    diff_ref = base_commit or "HEAD"
    ref_args = [diff_ref, target_ref] if target_ref else [diff_ref]
    diff_args = ["-c", "core.quotePath=false", "diff", "--stat", *ref_args]
    full_args = ["-c", "core.quotePath=false", "diff", *ref_args]

    stat_proc = _git(diff_args, cwd=worktree_path, read_only=True)
    full_proc = _git(full_args, cwd=worktree_path, read_only=True)

    if strict:
        procs = (stat_proc, full_proc) if status_proc is None else (status_proc, stat_proc, full_proc)
        for proc in procs:
            if proc.returncode != 0:
                raise WorktreeError(f"Could not capture worktree diff: {proc.stderr.strip()}")

    stat_parts = []
    if stat_proc.stdout.strip():
        stat_parts.append(stat_proc.stdout.strip())
    if status_lines:
        untracked = [ln for ln in status_lines.splitlines() if ln.startswith("?? ")]
        if untracked:
            stat_parts.append("Untracked:\n" + "\n".join(untracked))

    diff_text = _redact_sensitive_diff_blocks(full_proc.stdout)
    if len(diff_text) > max_diff_chars:
        diff_text = diff_text[:max_diff_chars] + f"\n{_DIFF_TRUNCATION_MARKER}"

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


def _require_no_pending_git_operation(repo_root: Path) -> None:
    """Reject merge/checkout if the repository already has an unfinished Git operation (even with empty porcelain)."""
    markers = (
        "MERGE_HEAD",
        "CHERRY_PICK_HEAD",
        "REVERT_HEAD",
        "rebase-merge",
        "rebase-apply",
        "sequencer",
    )
    for marker in markers:
        proc = _git(
            ["rev-parse", "--path-format=absolute", "--git-path", marker],
            cwd=repo_root,
            read_only=True,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            raise WorktreeError(f"Could not check Git status ({marker}): {proc.stderr.strip()}")
        if Path(proc.stdout.strip()).exists():
            raise WorktreeError(
                f"A pending Git operation is in progress in the repository ({marker}). "
                "Finish or abort it manually before merging."
            )


def _has_dual_index_and_worktree_changes(entries: list[tuple[str, str, str | None]]) -> bool:
    """Return True when any file has BOTH staged index changes and separate working-tree/untracked changes."""
    if any(
        len(xy) == 2 and xy not in {"??", "!!"} and xy[0] != " " and xy[1] != " "
        for xy, _path1, _orig_path in entries
    ):
        return True
    staged_deletions = {path1 for xy, path1, _ in entries if xy.startswith("D")}
    untracked = {path1 for xy, path1, _ in entries if xy == "??"}
    return bool(staged_deletions & untracked)


def _require_worktree_branch(worktree_path: Path, branch_name: str) -> None:
    """Ensure a linked worktree is still attached to `branch_name` (never detached or switched)."""
    proc = _git(["symbolic-ref", "--quiet", "HEAD"], cwd=worktree_path, read_only=True)
    expected = f"refs/heads/{branch_name}"
    if proc.returncode != 0 or proc.stdout.strip() != expected:
        actual = proc.stdout.strip() if proc.returncode == 0 else "detached HEAD"
        raise WorktreeError(
            f"Worktree is not on the expected branch '{branch_name}' (current: {actual}). "
            "Restore the agent branch before merging or discarding."
        )


def _collect_worktree_stage_paths(
    entries: list[tuple[str, str, str | None]],
    *,
    skip_sensitive: bool = False,
    extra_sensitive: set[str] | None = None,
) -> list[str]:
    """Return paths that actually have working-tree/untracked modifications (preserving staged deletions/renames)."""
    paths_out: list[str] = []
    seen: set[str] = set()
    extra = extra_sensitive or set()
    for xy, path1, orig_path in entries:
        if skip_sensitive and (
            path1 in extra
            or (orig_path and orig_path in extra)
            or _is_sensitive_path(path1)
            or bool(orig_path and _is_sensitive_path(orig_path))
        ):
            continue
        # Entries with xy[1] == " " (except untracked "??") are already fully staged in the index
        # (e.g., `D  obsolete.py` or `R  new.py\0old.py`); re-adding them would fail with unmatched pathspec.
        if xy != "??" and len(xy) >= 2 and xy[1] == " ":
            continue
        candidates = [path1]
        if len(xy) >= 2 and xy[1] in {"R", "C"} and orig_path:
            candidates.append(orig_path)
        for p in candidates:
            if p and p not in seen:
                paths_out.append(p)
                seen.add(p)
    return paths_out


def _create_unique_backup_ref(
    repo_root: Path,
    ref_prefix: str,
    target_sha: str,
    *,
    protected_refs: set[str] | None = None,
) -> str:
    """Create a brand-new backup ref atomically, prune stale refs while protecting it, and verify it survived."""
    base_ts_ms = time.time_ns() // 1_000_000
    last_err = ""
    for attempt in range(8):
        candidate_ref = f"{ref_prefix}-{base_ts_ms + attempt}"
        upd = _git(["update-ref", candidate_ref, target_sha, ""], cwd=repo_root, disable_hooks=True)
        if upd.returncode == 0:
            keep_protected = set(protected_refs or ())
            keep_protected.add(candidate_ref)
            _prune_backup_refs(repo_root, protected_refs=keep_protected)
            verify = _git(["rev-parse", "--verify", candidate_ref], cwd=repo_root)
            if verify.returncode != 0 or verify.stdout.strip() != target_sha:
                raise WorktreeError(f"Could not verify created Git backup ref ({candidate_ref}).")
            return candidate_ref
        last_err = upd.stderr.strip() or upd.stdout.strip()
        if "already exists" not in last_err.lower() and "cannot lock ref" not in last_err.lower():
            break
    raise WorktreeError(f"Could not create Git backup ref ({ref_prefix}): {last_err}")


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
    if not target_branch or target_branch == "HEAD":
        raise WorktreeError(
            "Task was created from a detached HEAD (no explicit target branch). "
            "Create or check out a concrete branch before merging."
        )
    if worktree_path is not None and not worktree_path.is_dir():
        raise WorktreeError(
            "This task's worktree no longer exists; merge aborted to avoid integrating unreviewed changes."
        )

    if worktree_path and worktree_path.is_dir():
        _require_worktree_branch(worktree_path, branch_name)
        _require_no_pending_git_operation(worktree_path)
        wt_status = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path, read_only=True)
        if wt_status.returncode != 0:
            raise WorktreeError(f"Could not inspect worktree status: {wt_status.stderr.strip()}")
        entries = _parse_porcelain_z(wt_status.stdout)
        sensitive_wt = _find_sensitive_worktree_files(worktree_path)
        if sensitive_wt:
            raise WorktreeError(
                f"Merge blocked for security: sensitive files detected in worktree ({', '.join(sensitive_wt[:5])}). "
                "Remove them or add them to .gitignore before merging."
            )
        if entries:
            staged_deletions = {path1 for xy, path1, _ in entries if xy.startswith("D")}
            untracked_paths = {path1 for xy, path1, _ in entries if xy == "??"}
            recreated_overlap = sorted(staged_deletions & untracked_paths)
            if recreated_overlap:
                raise WorktreeError(
                    f"Paths deleted from index and recreated untracked ({', '.join(recreated_overlap[:5])}). "
                    "Stage or remove them explicitly before reviewing and merging."
                )
            # Two-step snapshot when any file has simultaneous staged AND working-tree changes (`MM`, `AD`, `AM`, `RM`):
            # commit the staged index first so neither version is overwritten or lost before snapshotting the working tree.
            if _has_dual_index_and_worktree_changes(entries):
                pre_staged_check = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path, read_only=True)
                if pre_staged_check.returncode != 0:
                    raise WorktreeError(
                        f"Could not verify worktree index: {pre_staged_check.stderr.strip()}"
                    )
                pre_staged_files = [p for p in pre_staged_check.stdout.split("\0") if p]
                pre_staged_sens = [p for p in pre_staged_files if _is_sensitive_path(p)]
                if pre_staged_sens:
                    raise WorktreeError(
                        f"Merge blocked for security: sensitive files detected in index ({', '.join(pre_staged_sens[:5])})."
                    )
                if pre_staged_files:
                    idx_probe = _git(["diff", "--cached", "--quiet", "--exit-code"], cwd=worktree_path, read_only=True)
                    if idx_probe.returncode not in (0, 1):
                        raise WorktreeError(
                            f"Could not check worktree index: {idx_probe.stderr.strip()}"
                        )
                    if idx_probe.returncode == 1:
                        idx_proc = _git(
                            ["commit", "--no-verify", "-m", f"chore(agent): snapshot staged index from {branch_name}"],
                            cwd=worktree_path,
                            disable_hooks=True,
                        )
                        if idx_proc.returncode != 0:
                            idx_proc = _git(
                                [
                                    "-c",
                                    "commit.gpgsign=false",
                                    "commit",
                                    "--no-verify",
                                    "-m",
                                    f"chore(agent): snapshot staged index from {branch_name}",
                                ],
                                cwd=worktree_path,
                                disable_hooks=True,
                            )
                        if idx_proc.returncode != 0:
                            raise WorktreeError(
                                f"Could not commit worktree index: {idx_proc.stderr.strip()}"
                            )
                    wt_status = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path, read_only=True)
                    if wt_status.returncode != 0:
                        raise WorktreeError(
                            f"Could not re-inspect worktree status: {wt_status.stderr.strip()}"
                        )
                    entries = _parse_porcelain_z(wt_status.stdout)

            stage_paths = _collect_worktree_stage_paths(entries, skip_sensitive=False)
            if stage_paths:
                add_proc = _git(
                    ["--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"],
                    cwd=worktree_path,
                    input_text="\0".join(stage_paths) + "\0",
                    disable_hooks=True,
                )
                if add_proc.returncode != 0:
                    raise WorktreeError(f"Could not stage worktree files: {add_proc.stderr.strip()}")
            staged_check = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path, read_only=True)
            if staged_check.returncode != 0:
                raise WorktreeError(f"Could not verify worktree index: {staged_check.stderr.strip()}")
            staged_files = [p for p in staged_check.stdout.split("\0") if p]
            staged_sensitive = [p for p in staged_files if _is_sensitive_path(p)]
            if staged_sensitive:
                raise WorktreeError(
                    f"Merge blocked for security: sensitive files detected in index ({', '.join(staged_sensitive[:5])})."
                )
            if staged_files:
                snap_probe = _git(["diff", "--cached", "--quiet", "--exit-code"], cwd=worktree_path, read_only=True)
                if snap_probe.returncode not in (0, 1):
                    raise WorktreeError(
                        f"Could not check worktree index: {snap_probe.stderr.strip()}"
                    )
                if snap_probe.returncode == 1:
                    cproc = _git(
                        ["commit", "--no-verify", "-m", f"chore(agent): snapshot changes from {branch_name}"],
                        cwd=worktree_path,
                        disable_hooks=True,
                    )
                    if cproc.returncode != 0:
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
                    if cproc.returncode != 0:
                        raise WorktreeError(f"Could not commit in worktree: {cproc.stderr.strip()}")

    # Resolve source branch SHA strictly from `refs/heads/` (prevents tag/ref ambiguity spoofing)
    source_rev = _git(
        ["rev-parse", "--verify", f"refs/heads/{branch_name}^{{commit}}"],
        cwd=repo_root,
        read_only=True,
    )
    if source_rev.returncode != 0 or not source_rev.stdout.strip():
        raise WorktreeError(f"Could not resolve source branch '{branch_name}': {source_rev.stderr.strip()}")
    source_sha = source_rev.stdout.strip()

    # Scan committed branch changes using exact `source_sha` & `refs/heads/{target_branch}` BEFORE touching repo_root
    scan_cwd = worktree_path if (worktree_path and worktree_path.exists()) else repo_root
    committed_sensitive = _find_sensitive_branch_files(
        scan_cwd,
        source_sha,
        base_commit=base_commit,
        target_branch=f"refs/heads/{target_branch}",
        include_history=not squash,
    )
    if committed_sensitive:
        raise WorktreeError(
            f"Merge blocked for security: sensitive files detected in branch commits "
            f"({', '.join(committed_sensitive[:5])}). Remove them from branch history or discard the worktree."
        )

    target_root = _resolve_target_checkout(repo_root, target_branch, exclude_worktree=worktree_path)
    _require_no_pending_git_operation(target_root)
    main_status = _git(["status", "--porcelain"], cwd=target_root, read_only=True)
    if main_status.returncode != 0:
        raise WorktreeError(f"Could not check main repository status: {main_status.stderr.strip()}")
    if main_status.stdout.strip():
        raise WorktreeError(
            "Main repository has uncommitted changes. Commit or stash them before merging."
        )

    # Capture final committed diff + complete manifest directly from immutable `hist_base..source_sha` BEFORE
    # mutating target_root; capture failures abort the merge cleanly while preserving target_root and worktree intact.
    final_diff_stat = ""
    final_diff = ""
    final_diff_manifest: list[dict[str, Any]] | None = None
    final_diff_captured = False
    if worktree_path and worktree_path.is_dir():
        hist_base = _resolve_valid_commit(worktree_path, base_commit)
        if not hist_base:
            mb = _git(
                ["merge-base", f"refs/heads/{target_branch}", source_sha],
                cwd=worktree_path,
                read_only=True,
            )
            if mb.returncode == 0 and mb.stdout.strip():
                hist_base = mb.stdout.strip()
        if not hist_base:
            raise WorktreeError("Could not resolve historical diff base before merging.")
        final_diff_stat, final_diff = capture_worktree_diff(
            worktree_path, base_commit=hist_base, target_ref=source_sha, strict=True
        )
        final_diff_manifest = capture_worktree_diff_manifest(
            worktree_path, base_commit=hist_base, target_ref=source_sha
        )
        final_diff_captured = True

    pre_merge_backup_ref = ""
    source_backup_ref = ""
    protected_this_merge: set[str] = set()
    t_rev = _git(
        ["rev-parse", "--verify", f"refs/heads/{target_branch}^{{commit}}"],
        cwd=target_root,
        read_only=True,
    )
    if t_rev.returncode != 0 or not t_rev.stdout.strip():
        raise WorktreeError(f"Could not resolve target branch '{target_branch}': {t_rev.stderr.strip()}")
    target_sha = t_rev.stdout.strip()

    # Protect ignored files in `target_root` against overwrites by branch switching OR incoming merge files
    original_branch = get_current_branch(target_root)
    original_commit = get_head_commit(target_root)
    if original_branch != target_branch:
        if not original_commit:
            raise WorktreeError("Could not determine original HEAD commit before switching branches.")
        switch_conflicts = _find_ignored_overwrite_conflicts(target_root, original_commit, target_sha)
        if switch_conflicts:
            raise WorktreeError(
                "Merge blocked to avoid overwriting ignored files while switching branches "
                f"({', '.join(switch_conflicts[:5])}). Move or back them up before merging."
            )
    merge_base_proc = _git(["merge-base", target_sha, source_sha], cwd=target_root, read_only=True)
    incoming_from = merge_base_proc.stdout.strip() if merge_base_proc.returncode == 0 and merge_base_proc.stdout.strip() else target_sha
    ignored_conflicts = _find_ignored_overwrite_conflicts(target_root, incoming_from, source_sha)
    if ignored_conflicts:
        raise WorktreeError(
            "Merge blocked to avoid overwriting ignored files in the main repository "
            f"({', '.join(ignored_conflicts[:5])}). Move or back them up before merging."
        )

    safe_target = _slugify(target_branch, max_len=36)
    unique_slug = _slugify(run_id, max_len=16) if run_id else _slugify(branch_name, max_len=16)
    pre_merge_backup_ref = _create_unique_backup_ref(
        target_root,
        f"refs/kadvora-backups/pre-merge-{safe_target}-{unique_slug}",
        target_sha,
    )
    protected_this_merge.add(pre_merge_backup_ref)

    # Preserve full source commit history (including any intermediate staged-index snapshots) before squash cleanup
    if squash and cleanup and branch_name and branch_name.startswith("agents/"):
        source_backup_ref = _create_unique_backup_ref(
            target_root,
            f"refs/kadvora-backups/pre-squash-{_slugify(branch_name, max_len=48)}",
            source_sha,
            protected_refs=protected_this_merge,
        )
        protected_this_merge.add(source_backup_ref)

    switched_branch = False
    restore_error = ""
    operation_error: Exception | None = None
    if original_branch != target_branch:
        sw = _git(["switch", "--no-overwrite-ignore", target_branch], cwd=target_root, disable_hooks=True)
        if sw.returncode != 0:
            raise WorktreeError(f"Could not switch to {target_branch}: {sw.stderr.strip()}")
        switched_branch = True

    try:
        _require_no_pending_git_operation(target_root)
        # Always merge the verified `source_sha` (never an unqualified branch name that a tag could shadow)
        merge_cmd = (
            ["merge", "--no-overwrite-ignore", "--squash", source_sha]
            if squash
            else [
                "merge",
                "--no-overwrite-ignore",
                "--no-ff",
                "--commit",
                "--no-verify",
                source_sha,
                "-m",
                f"merge(agent): {branch_name} into {target_branch}",
            ]
        )
        mproc = _git(merge_cmd, cwd=target_root, disable_hooks=True)
        if mproc.returncode != 0 and (
            "signing" in (mproc.stderr or "").lower() or "gpg" in (mproc.stderr or "").lower()
        ):
            # If Git already prepared MERGE_HEAD and only failed while signing the merge commit, conclude it
            # with `commit --no-edit` instead of repeating `git merge` over an already-pending merge!
            pending_mh = _git(["rev-parse", "--verify", "--quiet", "MERGE_HEAD"], cwd=target_root, read_only=True)
            if not squash and pending_mh.returncode == 0 and pending_mh.stdout.strip() == source_sha:
                mproc = _git(
                    ["-c", "commit.gpgsign=false", "commit", "--no-verify", "--no-edit"],
                    cwd=target_root,
                    disable_hooks=True,
                )
            elif pending_mh.returncode != 0:
                mproc = _git(["-c", "commit.gpgsign=false", *merge_cmd], cwd=target_root, disable_hooks=True)
        if mproc.returncode != 0:
            if squash:
                # `git merge --squash` creates no MERGE_HEAD, so `merge --abort` fails; reset --merge restores cleanly
                rollback = _git(["reset", "--merge"], cwd=target_root, disable_hooks=True)
                if rollback.returncode != 0:
                    raise WorktreeError(
                        f"Merge conflict integrating {branch_name} into {target_branch} and automatic rollback "
                        f"could not be verified (inspect repository manually): {rollback.stderr.strip()} | "
                        f"Merge: {mproc.stdout.strip()} {mproc.stderr.strip()}"
                    )
            else:
                has_mh = (
                    _git(["rev-parse", "--verify", "--quiet", "MERGE_HEAD"], cwd=target_root, read_only=True).returncode
                    == 0
                )
                if has_mh:
                    rollback = _git(["merge", "--abort"], cwd=target_root, disable_hooks=True)
                    if rollback.returncode != 0:
                        raise WorktreeError(
                            f"Merge conflict integrating {branch_name} into {target_branch} and automatic rollback "
                            f"could not be verified (inspect repository manually): {rollback.stderr.strip()} | "
                            f"Merge: {mproc.stdout.strip()} {mproc.stderr.strip()}"
                        )
                else:
                    post_st = _git(["status", "--porcelain"], cwd=target_root, read_only=True)
                    if post_st.returncode != 0 or post_st.stdout.strip():
                        rollback = _git(["reset", "--merge"], cwd=target_root, disable_hooks=True)
                        if rollback.returncode != 0:
                            raise WorktreeError(
                                f"Merge failed integrating {branch_name} into {target_branch} and automatic rollback "
                                f"could not be verified (inspect repository manually): {rollback.stderr.strip()} | "
                                f"Merge: {mproc.stdout.strip()} {mproc.stderr.strip()}"
                            )
            raise WorktreeError(
                f"Merge conflict integrating {branch_name} into {target_branch} (cleanly aborted): "
                f"{mproc.stdout.strip()} {mproc.stderr.strip()}"
            )

        if squash:
            # Check staged changes via exit code (locale-independent: 0 = no staged diff, 1 = staged diff)
            staged_probe = _git(["diff", "--cached", "--quiet", "--exit-code"], cwd=target_root, read_only=True)
            if staged_probe.returncode not in (0, 1):
                rollback = _git(["reset", "--merge"], cwd=target_root, disable_hooks=True)
                if rollback.returncode != 0:
                    raise WorktreeError(
                        f"Could not check index after squash of {branch_name} and rollback failed: "
                        f"{rollback.stderr.strip()} | {staged_probe.stderr.strip()}"
                    )
                raise WorktreeError(
                    f"Could not check index after squash of {branch_name}: {staged_probe.stderr.strip()}"
                )
            if staged_probe.returncode == 1:
                sproc = _git(
                    ["commit", "--no-verify", "-m", f"feat(agent): squash {branch_name} into {target_branch}"],
                    cwd=target_root,
                    disable_hooks=True,
                )
                if sproc.returncode != 0:
                    sproc = _git(
                        [
                            "-c",
                            "commit.gpgsign=false",
                            "commit",
                            "--no-verify",
                            "-m",
                            f"feat(agent): squash {branch_name} into {target_branch}",
                        ],
                        cwd=target_root,
                        disable_hooks=True,
                    )
                if sproc.returncode != 0:
                    rollback = _git(["reset", "--merge"], cwd=target_root, disable_hooks=True)
                    if rollback.returncode != 0:
                        raise WorktreeError(
                            f"Squash commit failed for {branch_name} and automatic rollback could not be verified "
                            f"(inspect repository manually): {rollback.stderr.strip()} | "
                            f"Commit: {sproc.stderr.strip()}"
                        )
                    raise WorktreeError(
                        f"Squash commit failed for {branch_name} (cleanly rolled back): {sproc.stderr.strip()}"
                    )
        else:
            # Verify Git actually completed the merge commit (guards against branch.<name>.mergeOptions=--no-commit)
            merge_head = _git(["rev-parse", "--verify", "--quiet", "MERGE_HEAD"], cwd=target_root, read_only=True)
            integrated = _git(["merge-base", "--is-ancestor", source_sha, "HEAD"], cwd=target_root, read_only=True)
            if merge_head.returncode == 0 or integrated.returncode != 0:
                if merge_head.returncode == 0:
                    rollback = _git(["merge", "--abort"], cwd=target_root, disable_hooks=True)
                    if rollback.returncode != 0:
                        raise WorktreeError(
                            f"Git left a pending merge ({branch_name} into {target_branch}) and automatic rollback "
                            f"could not be verified (inspect repository manually): "
                            f"{rollback.stderr.strip()}"
                        )
                raise WorktreeError(
                    f"Git did not confirm integration of {branch_name} into {target_branch} "
                    "(check mergeOptions/--no-commit). Worktree preserved for recovery."
                )
    except Exception as exc:
        operation_error = exc
        raise
    finally:
        if switched_branch:
            restore_args = (
                ["switch", "--no-overwrite-ignore", "--detach", original_commit]
                if original_branch == "HEAD" and original_commit
                else ["switch", "--no-overwrite-ignore", original_branch]
            )
            restored = _git(restore_args, cwd=target_root, disable_hooks=True)
            if restored.returncode != 0:
                restore_error = restored.stderr.strip() or f"Could not restore {original_branch}"
                if operation_error is not None:
                    raise WorktreeError(
                        f"{operation_error} | Also failed to restore '{original_branch}': {restore_error}"
                    ) from operation_error

    worktree_cleaned = False
    branch_deleted = False
    cleanup_error = ""
    if cleanup:
        if worktree_path and worktree_path.exists():
            try:
                unbacked_ignored = _find_unbacked_ignored_files(worktree_path)
            except WorktreeError as exc:
                unbacked_ignored = []
                cleanup_error = str(exc)
            if unbacked_ignored:
                cleanup_error = (
                    "Worktree kept because it contains unbacked ignored files "
                    f"({', '.join(unbacked_ignored[:5])}). Review or remove them before cleanup."
                )
            elif not cleanup_error:
                # Non-forced removal preserves any late tracked/untracked edits written after snapshotting!
                rm_proc = _git(
                    ["worktree", "remove", str(worktree_path)],
                    cwd=repo_root,
                    disable_hooks=True,
                )
                worktree_cleaned = rm_proc.returncode == 0 and not worktree_path.exists()
                if not worktree_cleaned:
                    cleanup_error = rm_proc.stderr.strip() or "Could not remove worktree after merge."
        elif worktree_path is not None:
            _git(["worktree", "prune"], cwd=repo_root, disable_hooks=True)
            worktree_cleaned = True

        # Only delete the temporary agent branch once the worktree is gone AND using CAS against `source_sha`
        if branch_name and branch_name.startswith("agents/") and (worktree_cleaned or worktree_path is None):
            br_proc = _git(
                ["update-ref", "-d", f"refs/heads/{branch_name}", source_sha],
                cwd=repo_root,
                disable_hooks=True,
            )
            branch_deleted = br_proc.returncode == 0
            if not branch_deleted:
                br_err = br_proc.stderr.strip() or f"Could not delete branch {branch_name}"
                cleanup_error = f"{cleanup_error}; {br_err}".strip("; ")

    result: dict[str, Any] = {
        "status": "merged",
        "source_branch": branch_name,
        "target_branch": target_branch,
        "pre_merge_backup_ref": pre_merge_backup_ref,
        "worktree_cleaned": worktree_cleaned,
        "branch_deleted": branch_deleted,
    }
    if source_backup_ref:
        result["source_backup_ref"] = source_backup_ref
    if cleanup_error:
        result["cleanup_error"] = cleanup_error
    if restore_error:
        result["restore_error"] = restore_error
    if final_diff_captured:
        result["_final_diff_stat"] = final_diff_stat
        result["_final_diff"] = final_diff
        if final_diff_manifest is not None:
            result["_final_diff_manifest"] = final_diff_manifest
    return result


def discard_worktree(
    repo_root: Path,
    worktree_path: Path | None,
    branch_name: str | None,
) -> dict[str, Any]:
    """Remove an isolated worktree directory and delete its temporary agent branch after creating a backup ref.

    Snapshots ONLY safe (non-sensitive) uncommitted/untracked changes inside the worktree into a temporary
    no-verify/no-gpgsign commit BEFORE writing `refs/kadvora-backups/...` so discarded work remains recoverable
    without ever hashing sensitive secret files into `.git/objects`. Never deletes the worktree or branch if
    snapshotting, backup ref creation, or Git worktree removal fails.
    """
    with _repo_merge_lock(repo_root):
        return _discard_worktree_locked(repo_root, worktree_path, branch_name)


def _discard_worktree_locked(
    repo_root: Path,
    worktree_path: Path | None,
    branch_name: str | None,
) -> dict[str, Any]:
    has_existing_worktree = bool(worktree_path and worktree_path.exists())
    if has_existing_worktree and not (branch_name and branch_name.startswith("agents/")):
        raise WorktreeError(
            "Cannot discard an existing worktree without a valid agent branch (`agents/...`) for backup."
        )

    backup_ref = ""
    backup_sha = ""
    snapshotted_uncommitted = False
    sensitive_seen: set[str] = set()
    if has_existing_worktree and worktree_path is not None and branch_name and branch_name.startswith("agents/"):
        _require_worktree_branch(worktree_path, branch_name)
        _require_no_pending_git_operation(worktree_path)
        unbacked_ignored = _find_unbacked_ignored_files(worktree_path)
        if unbacked_ignored:
            raise WorktreeError(
                "Worktree contains ignored files not included in backup "
                f"({', '.join(unbacked_ignored[:5])}). Review or remove them before discarding."
            )
        wt_status = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path, read_only=True)
        if wt_status.returncode != 0:
            raise WorktreeError(f"Could not inspect worktree before discarding: {wt_status.stderr.strip()}")
        entries = _parse_porcelain_z(wt_status.stdout)
        if entries:
            for _xy, path1, orig_path in entries:
                is_sens = _is_sensitive_path(path1) or bool(orig_path and _is_sensitive_path(orig_path))
                if is_sens:
                    for p in (path1, orig_path):
                        if p:
                            sensitive_seen.add(p)

            # Unstage any sensitive files (including rename sources like `R  config.txt <- .env`) before discard
            pre_staged = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path, read_only=True)
            if pre_staged.returncode != 0:
                raise WorktreeError(f"Could not read index for backup: {pre_staged.stderr.strip()}")
            staged_from_entries = {
                p
                for xy, path1, orig_path in entries
                if len(xy) >= 2 and xy[0] != " " and xy != "??"
                for p in (path1, orig_path)
                if p and (p in sensitive_seen or _is_sensitive_path(p))
            }
            pre_staged_sens = sorted(
                {
                    p
                    for p in pre_staged.stdout.split("\0")
                    if p and (p in sensitive_seen or _is_sensitive_path(p))
                }
                | staged_from_entries
            )
            if pre_staged_sens:
                reset_proc = _git(
                    ["--literal-pathspecs", "reset", "-q", "HEAD", "--", *pre_staged_sens],
                    cwd=worktree_path,
                    disable_hooks=True,
                )
                if reset_proc.returncode != 0:
                    raise WorktreeError(
                        f"Could not unstage sensitive files before backup: {reset_proc.stderr.strip()}"
                    )
                wt_status = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path, read_only=True)
                if wt_status.returncode != 0:
                    raise WorktreeError(
                        f"Could not re-inspect worktree after unstaging sensitive files: {wt_status.stderr.strip()}"
                    )
                entries = _parse_porcelain_z(wt_status.stdout)

            # If any entry has BOTH staged index and working-tree changes (`MM`, `AD`, `AM`, `RM`),
            # snapshot the vetted staged index FIRST so the staged version is preserved in backup history!
            if _has_dual_index_and_worktree_changes(entries):
                idx_staged_non_del = _git(
                    ["diff", "--cached", "--name-only", "--diff-filter=d", "-z"],
                    cwd=worktree_path,
                    read_only=True,
                )
                if idx_staged_non_del.returncode != 0:
                    raise WorktreeError(
                        f"Could not verify backup index: {idx_staged_non_del.stderr.strip()}"
                    )
                idx_non_del_files = [p for p in idx_staged_non_del.stdout.split("\0") if p]
                if any(p in sensitive_seen or _is_sensitive_path(p) for p in idx_non_del_files):
                    raise WorktreeError("Sensitive file detected in backup index; discard aborted.")
                idx_staged = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path, read_only=True)
                if idx_staged.returncode != 0:
                    raise WorktreeError(f"Could not verify backup index: {idx_staged.stderr.strip()}")
                idx_staged_files = [p for p in idx_staged.stdout.split("\0") if p]
                if idx_staged_files:
                    idx_snap = _git(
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
                            f"chore(kadvora): pre-discard staged index snapshot for {branch_name}",
                        ],
                        cwd=worktree_path,
                        disable_hooks=True,
                    )
                    if idx_snap.returncode != 0:
                        raise WorktreeError(
                            f"Could not create staged index snapshot before discarding: {idx_snap.stderr.strip()}"
                        )
                    snapshotted_uncommitted = True
                    wt_status = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path, read_only=True)
                    if wt_status.returncode != 0:
                        raise WorktreeError(
                            f"Could not re-inspect worktree before discarding: {wt_status.stderr.strip()}"
                        )
                    entries = _parse_porcelain_z(wt_status.stdout)

            # Stage ONLY explicitly vetted safe working-tree paths via NUL pathspec (sensitive files NEVER enter `.git/objects`)
            safe_stage_paths = _collect_worktree_stage_paths(
                entries, skip_sensitive=True, extra_sensitive=sensitive_seen
            )
            if safe_stage_paths:
                add_proc = _git(
                    ["--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"],
                    cwd=worktree_path,
                    input_text="\0".join(safe_stage_paths) + "\0",
                    disable_hooks=True,
                )
                if add_proc.returncode != 0:
                    raise WorktreeError(
                        f"Could not stage backup snapshot before discarding: {add_proc.stderr.strip()}"
                    )

            staged_non_del = _git(
                ["diff", "--cached", "--name-only", "--diff-filter=d", "-z"],
                cwd=worktree_path,
                read_only=True,
            )
            if staged_non_del.returncode != 0:
                raise WorktreeError(f"Could not verify backup index: {staged_non_del.stderr.strip()}")
            staged_non_del_files = [p for p in staged_non_del.stdout.split("\0") if p]
            if any(p in sensitive_seen or _is_sensitive_path(p) for p in staged_non_del_files):
                raise WorktreeError("Sensitive file detected in backup index; discard aborted.")
            staged = _git(["diff", "--cached", "--name-only", "-z"], cwd=worktree_path, read_only=True)
            if staged.returncode != 0:
                raise WorktreeError(f"Could not verify backup index: {staged.stderr.strip()}")
            staged_files = [p for p in staged.stdout.split("\0") if p]
            if staged_files:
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
                if snap.returncode != 0:
                    raise WorktreeError(
                        f"Could not create backup snapshot before discarding: {snap.stderr.strip()}"
                    )
                snapshotted_uncommitted = True

    # Prune stale `.git/worktrees/*` admin entries if the directory was already removed externally
    if worktree_path is not None and not worktree_path.exists():
        _git(["worktree", "prune"], cwd=repo_root, disable_hooks=True)

    branch_exists = False
    if branch_name and branch_name.startswith("agents/"):
        exists_proc = _git(
            ["show-ref", "--verify", "--quiet", f"refs/heads/{branch_name}"],
            cwd=repo_root,
            read_only=True,
        )
        branch_exists = exists_proc.returncode == 0
        if branch_exists and not has_existing_worktree:
            # Verify the branch is not still checked out in another surviving worktree before writing a backup ref
            wt_list = _git(["worktree", "list", "--porcelain"], cwd=repo_root, read_only=True)
            if wt_list.returncode == 0:
                checked_out_elsewhere = any(
                    ln.strip() == f"branch refs/heads/{branch_name}" for ln in wt_list.stdout.splitlines()
                )
                if checked_out_elsewhere:
                    raise WorktreeError(
                        f"Branch '{branch_name}' is still checked out in another registered worktree; cannot delete."
                    )
        if branch_exists:
            rev = _git(
                ["rev-parse", "--verify", f"refs/heads/{branch_name}^{{commit}}"],
                cwd=repo_root,
                read_only=True,
            )
            if rev.returncode != 0 or not rev.stdout.strip():
                raise WorktreeError(f"Could not resolve commit for {branch_name} backup: {rev.stderr.strip()}")
            backup_sha = rev.stdout.strip()
            safe_slug = _slugify(branch_name, max_len=48)
            backup_ref = _create_unique_backup_ref(
                repo_root,
                f"refs/kadvora-backups/{safe_slug}",
                backup_sha,
            )

    if worktree_path and worktree_path.exists():
        if not branch_exists or not backup_ref or not backup_sha:
            raise WorktreeError(
                "Could not confirm Git worktree backup ref; deletion aborted to prevent work loss."
            )
        # Re-verify before removing the directory so late edits or commits created after backup are NEVER lost!
        cur_wt_sha = get_head_commit(worktree_path)
        if cur_wt_sha != backup_sha:
            raise WorktreeError(
                "Worktree branch advanced after creating backup; preserved for review."
            )
        rem_proc = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path, read_only=True)
        if rem_proc.returncode != 0:
            raise WorktreeError(
                f"Could not verify final worktree status before removal: {rem_proc.stderr.strip()}"
            )
        rem_entries = _parse_porcelain_z(rem_proc.stdout)
        unexpected_late: list[str] = []
        for _xy, p1, orig in rem_entries:
            is_known_sens = (
                p1 in sensitive_seen
                or _is_sensitive_path(p1)
                or bool(orig and (orig in sensitive_seen or _is_sensitive_path(orig)))
            )
            if not is_known_sens:
                unexpected_late.append(p1)
        if unexpected_late:
            raise WorktreeError(
                "Worktree contains changes made after backup "
                f"({', '.join(unexpected_late[:5])}); preserved for review."
            )
        # Use non-forced removal when clean; only pass `--force` when solely intentionally-excluded sensitive files remain.
        rm_cmd = (
            ["worktree", "remove", "--force", str(worktree_path)]
            if rem_entries
            else ["worktree", "remove", str(worktree_path)]
        )
        proc = _git(rm_cmd, cwd=repo_root, disable_hooks=True)
        if proc.returncode != 0:
            raise WorktreeError(
                f"Could not remove worktree {worktree_path.name} (kept intact): {proc.stderr.strip()}"
            )

    if branch_exists and branch_name and backup_sha:
        br_proc = _git(
            ["update-ref", "-d", f"refs/heads/{branch_name}", backup_sha],
            cwd=repo_root,
            disable_hooks=True,
        )
        if br_proc.returncode != 0:
            raise WorktreeError(
                f"Worktree removed (backup: {backup_ref}), but could not delete branch {branch_name}: "
                f"{br_proc.stderr.strip()}"
            )

    return {
        "status": "discarded",
        "worktree_path": str(worktree_path) if worktree_path else "",
        "branch_name": branch_name or "",
        "backup_ref": backup_ref,
        "snapshotted_uncommitted": bool(snapshotted_uncommitted),
    }


def _parse_numstat_z(raw_stdout: str) -> list[dict[str, Any]]:
    """Parse `git diff --numstat -z` into exact per-file addition/deletion counts (including renames)."""
    tokens = raw_stdout.split("\0")
    entries: list[dict[str, Any]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok:
            i += 1
            continue
        parts = tok.split("\t", 2)
        if len(parts) < 3:
            i += 1
            continue
        add_s, del_s, file_path = parts
        status = "modified"
        if file_path == "":
            # Rename / copy record: next two NUL tokens are old_path and new_path
            if i + 2 < len(tokens):
                file_path = tokens[i + 2]
                status = "renamed"
                i += 2
        if file_path:
            entries.append(
                {
                    "path": file_path,
                    "status": status,
                    "additions": int(add_s) if add_s.isdigit() else 0,
                    "deletions": int(del_s) if del_s.isdigit() else 0,
                }
            )
        i += 1
    return entries


def _parse_name_status_z(raw_stdout: str) -> dict[str, str]:
    """Parse `git diff --name-status -z` into exact per-file status (`added` | `deleted` | `renamed` | `modified`)."""
    tokens = iter(raw_stdout.split("\0"))
    result: dict[str, str] = {}
    for code in tokens:
        if not code:
            continue
        path = next(tokens, "")
        if code[0] in {"R", "C"}:
            path = next(tokens, "")
        if path:
            result[path] = {
                "A": "added",
                "D": "deleted",
                "R": "renamed",
                "C": "added",
            }.get(code[0], "modified")
    return result


def _parse_unified_diff_files(diff_text: str) -> list[dict[str, object]]:
    """Split a unified git diff into structured per-file entries with hunk-accurate +/- line counts."""
    files: list[dict[str, object]] = []
    if not diff_text.strip():
        return files

    blocks = re.split(r"(?=^diff --git )", diff_text, flags=re.MULTILINE)
    for block in blocks:
        blk = block.strip("\n")
        if not blk.startswith("diff --git "):
            continue
        header_line = blk.splitlines()[0]
        parsed_hdr = _parse_diff_git_header_paths(header_line)
        if parsed_hdr is not None:
            a_path, file_path = parsed_hdr
        else:
            a_path = header_line[11:].strip()
            file_path = a_path

        status = "modified"
        if "\nnew file mode " in blk:
            status = "added"
        elif "\ndeleted file mode " in blk:
            status = "deleted"
        elif "\nrename from " in blk:
            status = "renamed"

        additions = 0
        deletions = 0
        in_hunk = False
        for ln in blk.splitlines():
            if ln.startswith("@@ "):
                in_hunk = True
                continue
            if not in_hunk:
                continue
            if ln.startswith("+"):
                additions += 1
            elif ln.startswith("-"):
                deletions += 1

        sensitive = parsed_hdr is None or _is_sensitive_path(a_path) or _is_sensitive_path(file_path)
        cut_by_global_limit = blk.endswith(_DIFF_TRUNCATION_MARKER)
        files.append(
            {
                "path": file_path,
                "status": status,
                "additions": additions,
                "deletions": deletions,
                "sensitive": sensitive,
                "truncated": False if sensitive else (len(blk) > 18_000 or cut_by_global_limit),
                "patch": _REDACTED_SENSITIVE_PATCH if sensitive else blk[:18_000],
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
    stored_diff_manifest: list[dict[str, Any]] | None = None,
    squash: bool = False,
) -> dict[str, object]:
    """Build a structured pre-merge review gate summary (files, exact +/- counts, sensitive alerts, repo hygiene)."""
    diff_stat = stored_diff_stat
    diff_full = _redact_sensitive_diff_blocks(stored_diff)
    sensitive_files: list[str] = []
    status_entries: list[tuple[str, str, str | None]] = []
    untracked_files: list[str] = []
    numstat_entries: list[dict[str, Any]] = []
    numstat_authoritative = False
    name_status_map: dict[str, str] = {}
    warning_codes: list[dict[str, Any]] = []
    warnings: list[str] = []

    def _add_warning(code: str, message: str, params: dict[str, Any] | None = None) -> None:
        if message and message not in warnings:
            warnings.append(message)
            item: dict[str, Any] = {"code": code, "message": message}
            if params:
                item["params"] = params
            warning_codes.append(item)

    worktree_state_warning = ""
    diff_cmd_warning = ""
    diff_ref: str | None = None
    has_live_worktree = bool(worktree_path and worktree_path.is_dir())
    has_explicit_target = bool(target_branch and target_branch != "HEAD")
    if not has_explicit_target:
        _add_warning(
            "no_target_branch",
            "No explicit target branch for this integration (detached HEAD).",
        )
    if not has_live_worktree:
        _add_warning(
            "no_active_worktree",
            "This run no longer has an active physical worktree to review and merge.",
        )

    if has_live_worktree and worktree_path is not None:
        try:
            if branch_name:
                _require_worktree_branch(worktree_path, branch_name)
            _require_no_pending_git_operation(worktree_path)
        except WorktreeError as exc:
            worktree_state_warning = str(exc)

        diff_ref = _resolve_valid_commit(worktree_path, base_commit)
        if not diff_ref and has_explicit_target:
            mb = _git(
                ["merge-base", f"refs/heads/{target_branch}", "HEAD"],
                cwd=worktree_path,
                read_only=True,
            )
            if mb.returncode == 0 and mb.stdout.strip():
                diff_ref = mb.stdout.strip()
        if not diff_ref:
            diff_ref = "HEAD"
            diff_cmd_warning = (
                "Could not determine historical diff base; preview reflects local uncommitted changes only."
            )
            _add_warning("missing_diff_base", diff_cmd_warning)

        diff_stat, diff_full = capture_worktree_diff(worktree_path, base_commit=diff_ref)
        sensitive_files = _find_sensitive_worktree_files(worktree_path)
        st = _git(["status", "--porcelain=v1", "-z", "-uall"], cwd=worktree_path, read_only=True)
        if st.returncode == 0:
            status_entries = _parse_porcelain_z(st.stdout)
            for xy, path1, _orig_path in status_entries:
                if xy == "??" and path1:
                    untracked_files.append(path1)
        ns_proc = _git(["diff", "--numstat", "-z", diff_ref], cwd=worktree_path, read_only=True)
        if ns_proc.returncode == 0:
            numstat_entries = _parse_numstat_z(ns_proc.stdout)
            numstat_authoritative = True
        else:
            diff_cmd_warning = f"Could not compute full diff summary: {ns_proc.stderr.strip()}"
            _add_warning("diff_cmd_error", diff_cmd_warning, {"detail": ns_proc.stderr.strip()})
        nst_proc = _git(["diff", "--name-status", "-z", diff_ref], cwd=worktree_path, read_only=True)
        if nst_proc.returncode == 0:
            name_status_map = _parse_name_status_z(nst_proc.stdout)
    elif stored_diff_manifest:
        # Hydrate authoritative historical file inventory & exact +/- counts persisted before cleanup
        for item in stored_diff_manifest:
            if not isinstance(item, dict) or not item.get("path"):
                continue
            m_path = str(item["path"])
            m_status = str(item.get("status") or "modified")
            numstat_entries.append(
                {
                    "path": m_path,
                    "status": m_status,
                    "additions": int(item.get("additions") or 0),
                    "deletions": int(item.get("deletions") or 0),
                }
            )
            name_status_map[m_path] = m_status
        if numstat_entries:
            numstat_authoritative = True

    diff_truncated = diff_full.endswith(_DIFF_TRUNCATION_MARKER)

    # Always scan committed branch delta using qualified `refs/heads/` (aligned with merge's squash history policy)
    if branch_name:
        scan_cwd = worktree_path if (worktree_path and worktree_path.exists()) else repo_root
        if scan_cwd.exists():
            qualified_target = f"refs/heads/{target_branch}" if has_explicit_target else None
            for path in _find_sensitive_branch_files(
                scan_cwd,
                f"refs/heads/{branch_name}",
                base_commit=base_commit,
                target_branch=qualified_target,
                include_history=not squash,
            ):
                if path not in sensitive_files:
                    sensitive_files.append(path)

    parsed_files = _parse_unified_diff_files(diff_full)
    if numstat_authoritative:
        authoritative_paths = {str(ns["path"]) for ns in numstat_entries}
        parsed_files = [f for f in parsed_files if str(f["path"]) in authoritative_paths]

    parsed_by_path = {str(f["path"]): f for f in parsed_files}

    # Reconcile complete tracked file inventory, exact status, and exact +/- line counts from `--numstat -z`
    # + `--name-status -z` (or persisted historical manifest) so truncated diffs never lose file status or totals.
    for ns in numstat_entries:
        ns_path = str(ns["path"])
        exact_status = name_status_map.get(ns_path, str(ns["status"]))
        existing = parsed_by_path.get(ns_path)
        if existing is not None:
            existing["additions"] = int(ns["additions"])
            existing["deletions"] = int(ns["deletions"])
            existing["status"] = exact_status
        else:
            is_sens = _is_sensitive_path(ns_path)
            entry: dict[str, object] = {
                "path": ns_path,
                "status": exact_status,
                "additions": int(ns["additions"]),
                "deletions": int(ns["deletions"]),
                "sensitive": is_sens,
                "truncated": not is_sens,
                "patch": _REDACTED_SENSITIVE_PATCH if is_sens else "(diff truncated for length)",
            }
            parsed_files.append(entry)
            parsed_by_path[ns_path] = entry

    # Match `_merge_agent_branch_locked` EXACTLY: only flag `staged_delete_recreated` when the deletion is
    # staged in the index (`D` in porcelain status), NOT when a file was deleted in an earlier commit and recreated.
    staged_deletions = {path1 for xy, path1, _ in status_entries if xy.startswith("D")}
    recreated_overlap = sorted(staged_deletions & set(untracked_files))
    recreated_overlap_set = set(recreated_overlap)
    if recreated_overlap:
        diff_cmd_warning = (
            "Files were deleted from index and recreated in the worktree "
            f"({', '.join(recreated_overlap[:5])}). Stage or remove them explicitly before reviewing the merge."
        )
        _add_warning("staged_delete_recreated", diff_cmd_warning, {"files": ", ".join(recreated_overlap[:5])})

    recreated_totals_partial = False
    for u_path in untracked_files:
        if u_path in recreated_overlap_set:
            continue
        is_sens = u_path in sensitive_files or _is_sensitive_path(u_path)
        patch_preview = ""
        line_count = 0
        untracked_truncated = False
        cand: Path | None = None
        if worktree_path:
            resolved_cand = (worktree_path / u_path).resolve()
            if resolved_cand.is_file() and resolved_cand.is_relative_to(worktree_path.resolve()):
                cand = resolved_cand
        if cand is not None and not is_sens:
            try:
                raw_full = cand.read_text(encoding="utf-8", errors="replace")
                line_count = len(raw_full.splitlines())
                untracked_truncated = len(raw_full) > 6000 or line_count > 120
                patch_preview = "\n".join(f"+{ln}" for ln in raw_full[:6000].splitlines()[:120])
            except OSError:
                patch_preview = ""
        existing_hist = parsed_by_path.get(u_path)
        if existing_hist is not None:
            # File was deleted in a prior commit on this branch and recreated untracked: compute EXACT net diff
            # against the base blob so identical recreations yield 0 changed files (+0/-0) and edits show exact +/-!
            reconciled_exact = False
            if worktree_path and diff_ref and cand is not None:
                blob_proc = subprocess.run(
                    ["git", "--no-optional-locks", "cat-file", "blob", f"{diff_ref}:{u_path}"],
                    cwd=str(worktree_path),
                    capture_output=True,
                    check=False,
                    env=_sanitized_git_env(),
                )
                if blob_proc.returncode == 0:
                    try:
                        cur_bytes = cand.read_bytes()
                    except OSError:
                        cur_bytes = None
                    if cur_bytes is not None:
                        if cur_bytes == blob_proc.stdout:
                            parsed_files = [f for f in parsed_files if str(f["path"]) != u_path]
                            parsed_by_path.pop(u_path, None)
                            reconciled_exact = True
                        else:
                            with tempfile.TemporaryDirectory(prefix="kadvora-recreated-") as td:
                                base_tmp = Path(td) / "base"
                                curr_tmp = Path(td) / "curr"
                                base_tmp.write_bytes(blob_proc.stdout)
                                curr_tmp.write_bytes(cur_bytes)
                                ns_rec = _git(
                                    ["diff", "--no-index", "--numstat", "--", str(base_tmp), str(curr_tmp)],
                                    cwd=worktree_path,
                                    read_only=True,
                                )
                                patch_rec = _git(
                                    ["diff", "--no-index", "-U3", "--", str(base_tmp), str(curr_tmp)],
                                    cwd=worktree_path,
                                    read_only=True,
                                )
                            if ns_rec.returncode in (0, 1) and patch_rec.returncode in (0, 1):
                                ns_line = next((ln for ln in ns_rec.stdout.splitlines() if ln.strip()), "")
                                ns_parts = ns_line.split("\t", 2)
                                exact_add = int(ns_parts[0]) if len(ns_parts) >= 2 and ns_parts[0].isdigit() else 0
                                exact_del = int(ns_parts[1]) if len(ns_parts) >= 2 and ns_parts[1].isdigit() else 0
                                existing_hist["status"] = "modified"
                                existing_hist["additions"] = exact_add
                                existing_hist["deletions"] = exact_del
                                existing_hist["sensitive"] = bool(existing_hist.get("sensitive")) or is_sens
                                if existing_hist["sensitive"]:
                                    existing_hist["truncated"] = False
                                    existing_hist["patch"] = _REDACTED_SENSITIVE_PATCH
                                else:
                                    raw_p = patch_rec.stdout
                                    cleaned_lines = []
                                    for ln in raw_p.splitlines():
                                        if ln.startswith("diff --git "):
                                            cleaned_lines.append(f"diff --git a/{u_path} b/{u_path}")
                                        elif ln.startswith("--- "):
                                            cleaned_lines.append(f"--- a/{u_path}")
                                        elif ln.startswith("+++ "):
                                            cleaned_lines.append(f"+++ b/{u_path}")
                                        else:
                                            cleaned_lines.append(ln)
                                    cleaned_patch = "\n".join(cleaned_lines)
                                    existing_hist["truncated"] = len(cleaned_patch) > 18_000
                                    existing_hist["patch"] = cleaned_patch[:18_000]
                                reconciled_exact = True
            if not reconciled_exact:
                recreated_totals_partial = True
                added_lines = line_count or (len(patch_preview.splitlines()) if patch_preview else 0)
                existing_hist["status"] = "modified"
                existing_hist["additions"] = int(existing_hist.get("additions") or 0) + added_lines
                existing_hist["sensitive"] = bool(existing_hist.get("sensitive")) or is_sens
                existing_hist["truncated"] = (
                    False
                    if existing_hist["sensitive"]
                    else (bool(existing_hist.get("truncated")) or untracked_truncated)
                )
                if existing_hist["sensitive"]:
                    existing_hist["patch"] = _REDACTED_SENSITIVE_PATCH
                elif patch_preview:
                    prev_patch = str(existing_hist.get("patch") or "")
                    combined = (
                        f"{prev_patch}\n# Untracked recreated file:\n{patch_preview}"
                        if prev_patch
                        else patch_preview
                    )
                    existing_hist["patch"] = combined[:18_000]
                    if len(combined) > 18_000:
                        existing_hist["truncated"] = True
            continue
        parsed_files.append(
            {
                "path": u_path,
                "status": "added",
                "additions": line_count or (len(patch_preview.splitlines()) if patch_preview else 0),
                "deletions": 0,
                "sensitive": is_sens,
                "truncated": untracked_truncated,
                "patch": _REDACTED_SENSITIVE_PATCH if is_sens else (patch_preview or "(new untracked file)"),
            }
        )

    diff_truncated = diff_truncated or any(bool(f.get("truncated")) for f in parsed_files)

    for f in parsed_files:
        if f.get("sensitive") and str(f["path"]) not in sensitive_files:
            sensitive_files.append(str(f["path"]))

    repo_clean = True
    refs_valid = True
    current_branch = ""
    if worktree_state_warning:
        _add_warning("worktree_state", worktree_state_warning, {"detail": worktree_state_warning})
    target_root = _resolve_target_checkout(repo_root, target_branch, exclude_worktree=worktree_path)
    if target_root.exists():
        current_branch = get_current_branch(target_root)
        if has_live_worktree:
            if branch_name and not _resolve_valid_commit(target_root, f"refs/heads/{branch_name}"):
                refs_valid = False
                _add_warning(
                    "missing_source_branch",
                    f"Source branch '{branch_name}' does not exist.",
                    {"branch": branch_name},
                )
            if has_explicit_target and not _resolve_valid_commit(target_root, f"refs/heads/{target_branch}"):
                refs_valid = False
                _add_warning(
                    "missing_target_branch",
                    f"Target branch '{target_branch}' does not exist.",
                    {"branch": str(target_branch)},
                )
        try:
            _require_no_pending_git_operation(target_root)
        except WorktreeError as exc:
            repo_clean = False
            _add_warning("pending_git_op", str(exc), {"detail": str(exc)})
        main_st = _git(["status", "--porcelain"], cwd=target_root, read_only=True)
        if main_st.returncode != 0:
            repo_clean = False
            _add_warning(
                "repo_status_error",
                f"Could not inspect main repository status: {main_st.stderr.strip()}",
                {"detail": main_st.stderr.strip()},
            )
        elif main_st.stdout.strip():
            repo_clean = False
            _add_warning(
                "repo_dirty",
                "Main repository has uncommitted changes. Commit or stash them before merging.",
            )

    if sensitive_files:
        _add_warning(
            "sensitive_files",
            f"Sensitive files detected ({', '.join(sensitive_files[:5])}): safe merge is blocked until removed.",
            {"files": ", ".join(sensitive_files[:5])},
        )

    can_merge = bool(
        has_live_worktree
        and branch_name
        and has_explicit_target
        and refs_valid
        and repo_clean
        and not sensitive_files
        and not worktree_state_warning
        and not diff_cmd_warning
    )
    return {
        "branch_name": branch_name or "",
        "target_branch": target_branch or "",
        "current_branch": current_branch,
        "repo_clean": repo_clean,
        "can_merge": can_merge,
        "sensitive_files": sensitive_files,
        "warnings": warnings,
        "warning_codes": warning_codes,
        "diff_stat": diff_stat,
        "diff_truncated": diff_truncated,
        "totals_partial": bool(recreated_totals_partial or (diff_truncated and not numstat_authoritative)),
        "total_files": len(parsed_files),
        "total_additions": sum(int(f["additions"]) for f in parsed_files),
        "total_deletions": sum(int(f["deletions"]) for f in parsed_files),
        "files": parsed_files,
    }
