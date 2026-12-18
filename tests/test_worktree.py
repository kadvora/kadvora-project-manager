"""Integration tests for Git worktree isolation, sub-branching from feature/*, diff capture, merge, and discard."""

from __future__ import annotations

import subprocess
from pathlib import Path

from kadvora_pm.worktree import (
    build_agent_branch_name,
    capture_worktree_diff,
    create_worktree,
    discard_worktree,
    get_current_branch,
    merge_agent_branch,
)


def _init_temp_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "sample-repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@kadvora.local"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Kadvora Test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=repo, check=True)
    (repo / "README.md").write_text("# Sample\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)
    return repo


def test_branch_name_avoids_git_ref_collision_with_feature_slash() -> None:
    b = build_agent_branch_name("feature/auth-v2", "frontend", "run_1234567890")
    assert b == "agents/feature-auth-v2/frontend-567890"
    assert not b.startswith("feature/auth-v2/")


def test_parallel_worktrees_from_feature_branch_diff_merge_and_discard(tmp_path: Path) -> None:
    repo = _init_temp_repo(tmp_path)
    # Switch to a realistic feature branch with slash
    subprocess.run(["git", "checkout", "-b", "feature/payments"], cwd=repo, check=True, capture_output=True)
    assert get_current_branch(repo) == "feature/payments"

    # Spawn two parallel workers off feature/payments
    wt_fe = create_worktree(repo, run_id="run_fe111111", role_name="frontend")
    wt_be = create_worktree(repo, run_id="run_be222222", role_name="backend")

    assert wt_fe.base_branch == "feature/payments"
    assert wt_fe.branch_name.startswith("agents/feature-payments/frontend-")
    assert wt_be.branch_name.startswith("agents/feature-payments/backend-")
    assert wt_fe.worktree_path.exists()
    assert wt_be.worktree_path.exists()

    # Workers edit different files in parallel
    (wt_fe.worktree_path / "ui.tsx").write_text("export const Pay = () => null;\n", encoding="utf-8")
    (wt_be.worktree_path / "api.py").write_text("def pay(): return True\n", encoding="utf-8")

    # Capture diff stat (untracked files reported!)
    stat_fe, _ = capture_worktree_diff(wt_fe.worktree_path, base_commit=wt_fe.base_commit)
    assert "ui.tsx" in stat_fe

    # Merge frontend branch into feature/payments cleanly
    merge_res = merge_agent_branch(
        repo,
        branch_name=wt_fe.branch_name,
        target_branch="feature/payments",
        worktree_path=wt_fe.worktree_path,
    )
    assert merge_res["status"] == "merged"
    assert (repo / "ui.tsx").exists()

    # Main branch must remain untouched!
    subprocess.run(["git", "checkout", "main"], cwd=repo, check=True, capture_output=True)
    assert not (repo / "ui.tsx").exists()

    # Discard both worktrees cleanly (creating recoverable backup refs)
    d1 = discard_worktree(repo, wt_fe.worktree_path, wt_fe.branch_name)
    d2 = discard_worktree(repo, wt_be.worktree_path, wt_be.branch_name)
    assert not wt_fe.worktree_path.exists()
    assert not wt_be.worktree_path.exists()
    assert d1["backup_ref"].startswith("refs/kadvora-backups/")
    assert d2["backup_ref"].startswith("refs/kadvora-backups/")


def test_merge_blocks_sensitive_files_squash_conflict_rolls_back_and_restores_branch(tmp_path: Path) -> None:
    import pytest

    from kadvora_pm.worktree import WorktreeError

    repo = _init_temp_repo(tmp_path)
    subprocess.run(["git", "checkout", "-b", "feature/safe"], cwd=repo, check=True, capture_output=True)

    # 1. Sensitive untracked file (.env) inside worktree MUST block merge
    wt_sec = create_worktree(repo, run_id="run_sec111", role_name="backend")
    (wt_sec.worktree_path / ".env").write_text("SECRET_KEY=top-secret\n", encoding="utf-8")
    with pytest.raises(WorktreeError, match="sensitive files"):
        merge_agent_branch(
            repo,
            branch_name=wt_sec.branch_name,
            target_branch="feature/safe",
            worktree_path=wt_sec.worktree_path,
        )
    discard_worktree(repo, wt_sec.worktree_path, wt_sec.branch_name)

    # 2. Squash merge conflict rolls back cleanly (`git reset --merge`) AND restores user's original branch
    wt_conf = create_worktree(repo, run_id="run_conf222", role_name="backend")
    (wt_conf.worktree_path / "README.md").write_text("# Agent Version\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=wt_conf.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "agent change"], cwd=wt_conf.worktree_path, check=True, capture_output=True)

    # Create conflicting change on feature/safe, then switch user to main
    (repo / "README.md").write_text("# Human Version\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "human change"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "checkout", "main"], cwd=repo, check=True, capture_output=True)

    with pytest.raises(WorktreeError, match="Merge conflict"):
        merge_agent_branch(
            repo,
            branch_name=wt_conf.branch_name,
            target_branch="feature/safe",
            worktree_path=wt_conf.worktree_path,
            squash=True,
        )

    # Repo must remain 100% clean and back on user's original `main` branch!
    assert get_current_branch(repo) == "main"
    st = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True)
    assert st.stdout.strip() == ""

    # Backup ref on discard preserves agent commit
    tip = subprocess.run(
        ["git", "rev-parse", wt_conf.branch_name], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    disc = discard_worktree(repo, wt_conf.worktree_path, wt_conf.branch_name)
    assert disc["backup_ref"]
    rescued = subprocess.run(
        ["git", "rev-parse", disc["backup_ref"]], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    assert rescued == tip
