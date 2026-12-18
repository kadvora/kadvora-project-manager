"""Fase 0 backend hardening tests: committed secret blocking, hook/env isolation, backup ref uniqueness & pruning,
post-merge cleanup, lock serialization, and Director unmerged-worktree notification.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kadvora_pm.api import create_app
from kadvora_pm.db import HubDB
from kadvora_pm.drivers.agy import AgyDriver
from kadvora_pm.drivers.base import BaseDriver, ParsedEvent, RunSpec
from kadvora_pm.runner import (
    DelegateRequest,
    merge_run_with_lock,
    prepare_delegation,
    run_prepared_delegation,
)
from kadvora_pm.worktree import (
    WorktreeError,
    _find_sensitive_branch_files,
    _is_sensitive_path,
    _parse_unified_diff_files,
    _redact_sensitive_diff_blocks,
    capture_worktree_diff,
    create_worktree,
    discard_worktree,
    get_current_branch,
    get_head_commit,
    merge_agent_branch,
    preview_worktree_diff,
    repo_git_lock,
)


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@kadvora.local"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Kadvora Test"], cwd=path, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=path, check=True)
    (path / "app.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)
    return path


def test_expanded_sensitive_patterns_cover_credentials_and_allow_examples() -> None:
    assert _is_sensitive_path(".env")
    assert _is_sensitive_path("sub/.env.local")
    assert _is_sensitive_path("credentials.json")
    assert _is_sensitive_path("gcp/service-account-prod.json")
    assert _is_sensitive_path(".npmrc")
    assert _is_sensitive_path(".pypirc")
    assert _is_sensitive_path("data/app.sqlite")
    assert _is_sensitive_path(".aws/config")
    assert _is_sensitive_path(".ssh/authorized_keys")
    # Safe templates and normal code must remain allowed
    assert not _is_sensitive_path(".env.example")
    assert not _is_sensitive_path(".env.template")
    assert not _is_sensitive_path("src/app.py")
    assert not _is_sensitive_path("package.json")


def test_committed_secret_blocks_diff_preview_and_merge_even_when_worktree_is_clean(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    wt = create_worktree(repo, run_id="run_commsec01", role_name="backend")

    # Agent commits a secret inside worktree, leaving `git status` 100% clean
    (wt.worktree_path / "credentials.json").write_text('{"secret":"leak"}\n', encoding="utf-8")
    subprocess.run(["git", "add", "credentials.json"], cwd=wt.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "oops committed creds"], cwd=wt.worktree_path, check=True, capture_output=True)

    clean_status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=wt.worktree_path, capture_output=True, text=True, check=True
    ).stdout.strip()
    assert clean_status == ""

    # Diff preview MUST flag the committed secret and set can_merge=False
    preview = preview_worktree_diff(
        repo,
        worktree_path=wt.worktree_path,
        branch_name=wt.branch_name,
        target_branch=wt.base_branch,
        base_commit=wt.base_commit,
    )
    assert preview["can_merge"] is False
    assert "credentials.json" in preview["sensitive_files"]

    # Merge MUST fail BEFORE touching repo_root
    with pytest.raises(WorktreeError, match="commits de la rama"):
        merge_agent_branch(
            repo,
            branch_name=wt.branch_name,
            target_branch=wt.base_branch,
            worktree_path=wt.worktree_path,
            base_commit=wt.base_commit,
            run_id="run_commsec01",
        )
    assert not (repo / "credentials.json").exists()

    # Now agent deletes the secret in a follow-up commit and adds a safe file:
    # - `--no-ff` MUST STILL block because the secret remains in branch commit history!
    # - `--squash` MAY succeed cleanly because final tree delta has zero secrets!
    subprocess.run(["git", "rm", "credentials.json"], cwd=wt.worktree_path, check=True, capture_output=True)
    (wt.worktree_path / "safe.py").write_text("OK = True\n", encoding="utf-8")
    subprocess.run(["git", "add", "safe.py"], cwd=wt.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "remove secret add safe file"], cwd=wt.worktree_path, check=True, capture_output=True)

    with pytest.raises(WorktreeError, match="commits de la rama"):
        merge_agent_branch(
            repo,
            branch_name=wt.branch_name,
            target_branch=wt.base_branch,
            worktree_path=wt.worktree_path,
            base_commit=wt.base_commit,
            run_id="run_commsec01",
            squash=False,
        )

    res = merge_agent_branch(
        repo,
        branch_name=wt.branch_name,
        target_branch=wt.base_branch,
        worktree_path=wt.worktree_path,
        base_commit=wt.base_commit,
        run_id="run_commsec01",
        squash=True,
        cleanup=True,
    )
    assert res["status"] == "merged"
    assert res["worktree_cleaned"] is True
    assert res["branch_deleted"] is True
    assert (repo / "safe.py").exists()
    assert not (repo / "credentials.json").exists()
    assert not wt.worktree_path.exists()


def test_hub_git_operations_never_execute_repo_hooks_or_leak_api_keys(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "hook_repo")
    marker = tmp_path / "hook_executed.txt"
    hooks_dir = repo / ".git" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_script = f"#!/bin/sh\necho \"RAN:$OPENROUTER_API_KEY\" >> '{marker}'\nexit 1\n"
    for hook_name in ("pre-commit", "post-commit", "pre-merge-commit", "post-merge", "post-checkout"):
        hp = hooks_dir / hook_name
        hp.write_text(hook_script, encoding="utf-8")
        hp.chmod(hp.stat().st_mode | stat.S_IEXEC)

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret-must-never-leak")

    wt = create_worktree(repo, run_id="run_hook01", role_name="backend")
    (wt.worktree_path / "feature.py").write_text("X = 1\n", encoding="utf-8")

    res = merge_agent_branch(
        repo,
        branch_name=wt.branch_name,
        target_branch=wt.base_branch,
        worktree_path=wt.worktree_path,
        base_commit=wt.base_commit,
        run_id="run_hook01",
        squash=False,
        cleanup=True,
    )
    assert res["status"] == "merged"
    assert (repo / "feature.py").exists()
    assert not marker.exists(), "Git hooks MUST NOT execute during Hub-driven worktree/merge commands!"


def test_rapid_merges_create_unique_backup_refs_and_prune_old_refs(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "backup_repo")
    head_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()

    # Seed 45 old backup refs so pruning is exercised
    for idx in range(45):
        subprocess.run(
            ["git", "update-ref", f"refs/kadvora-backups/pre-merge-main-old{idx:02d}-{1000 + idx}", head_sha],
            cwd=repo,
            check=True,
        )

    wt1 = create_worktree(repo, run_id="run_fast_aaa", role_name="backend")
    wt2 = create_worktree(repo, run_id="run_fast_bbb", role_name="frontend")
    (wt1.worktree_path / "a.py").write_text("A = 1\n", encoding="utf-8")
    (wt2.worktree_path / "b.py").write_text("B = 2\n", encoding="utf-8")

    r1 = merge_agent_branch(
        repo,
        branch_name=wt1.branch_name,
        target_branch="main",
        worktree_path=wt1.worktree_path,
        base_commit=wt1.base_commit,
        run_id="run_fast_aaa",
        cleanup=True,
    )
    r2 = merge_agent_branch(
        repo,
        branch_name=wt2.branch_name,
        target_branch="main",
        worktree_path=wt2.worktree_path,
        base_commit=wt2.base_commit,
        run_id="run_fast_bbb",
        cleanup=True,
    )

    assert r1["pre_merge_backup_ref"] != r2["pre_merge_backup_ref"]
    assert "run-fast-aaa" in r1["pre_merge_backup_ref"]
    assert "run-fast-bbb" in r2["pre_merge_backup_ref"]

    refs = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)", "refs/kadvora-backups/"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert len(refs) <= 40
    assert r1["pre_merge_backup_ref"] in refs
    assert r2["pre_merge_backup_ref"] in refs


def test_api_merge_cleans_worktree_by_default_and_supports_opt_out(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    repo = _init_repo(tmp_path / "api_merge_repo")
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(repo, name="api-merge-repo")

    # 1. Default merge (`cleanup=True`) removes worktree dir, deletes branch, clears worktree_path in DB
    wt1 = create_worktree(repo, run_id="run_clean01", role_name="backend")
    (wt1.worktree_path / "mod1.py").write_text("M1 = 1\n", encoding="utf-8")
    db.create_run(
        {
            "id": "run_clean01",
            "project_id": proj["id"],
            "provider": "agy",
            "role_name": "backend",
            "task_title": "Add mod1",
            "prompt": "add mod1",
            "status": "done",
            "isolation": "worktree",
            "base_branch": wt1.base_branch,
            "base_commit": wt1.base_commit,
            "worktree_path": str(wt1.worktree_path),
            "branch_name": wt1.branch_name,
            "git_diff_stat": "mod1.py | 1 +",
        }
    )

    # 2. Opt-out merge (`cleanup=False`) preserves worktree on disk
    wt2 = create_worktree(repo, run_id="run_keep02", role_name="frontend")
    (wt2.worktree_path / "mod2.py").write_text("M2 = 2\n", encoding="utf-8")
    db.create_run(
        {
            "id": "run_keep02",
            "project_id": proj["id"],
            "provider": "agy",
            "role_name": "frontend",
            "task_title": "Add mod2",
            "prompt": "add mod2",
            "status": "done",
            "isolation": "worktree",
            "base_branch": wt2.base_branch,
            "base_commit": wt2.base_commit,
            "worktree_path": str(wt2.worktree_path),
            "branch_name": wt2.branch_name,
            "git_diff_stat": "mod2.py | 1 +",
        }
    )

    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})

    res1 = client.post("/api/runs/run_clean01/merge", json={"squash": False})
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["worktree_cleaned"] is True
    assert body1["branch_deleted"] is True
    assert not wt1.worktree_path.exists()
    row1 = db.get_run("run_clean01")
    assert row1 is not None
    assert row1["merged_at"]
    assert row1["worktree_path"] is None
    # Backup ref MUST still exist for rollback
    assert (
        subprocess.run(["git", "rev-parse", "--verify", body1["pre_merge_backup_ref"]], cwd=repo, capture_output=True).returncode
        == 0
    )
    # Diff preview after successful merge MUST report already_merged=True with zero error warnings!
    post_prev = client.get("/api/runs/run_clean01/diff-preview")
    assert post_prev.status_code == 200
    pbody = post_prev.json()
    assert pbody["can_merge"] is False
    assert pbody["already_merged"] is True
    assert pbody["warnings"] == []

    res2 = client.post("/api/runs/run_keep02/merge", json={"squash": False, "cleanup": False})
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["worktree_cleaned"] is False
    assert wt2.worktree_path.exists()
    row2 = db.get_run("run_keep02")
    assert row2 is not None
    assert row2["merged_at"]
    assert row2["worktree_path"] == str(wt2.worktree_path)
    discard_worktree(repo, wt2.worktree_path, wt2.branch_name)


def test_create_worktree_waits_for_repo_git_lock(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "lock_repo")
    timeline: list[tuple[str, float]] = []
    wt_holder: list[object] = []

    def _worker() -> None:
        wt = create_worktree(repo, run_id="run_locked01", role_name="backend")
        timeline.append(("created", time.monotonic()))
        wt_holder.append(wt)

    with repo_git_lock(repo):
        t = threading.Thread(target=_worker)
        t.start()
        time.sleep(0.15)
        timeline.append(("releasing", time.monotonic()))
    t.join(timeout=5)

    assert len(wt_holder) == 1
    assert [ev[0] for ev in timeline] == ["releasing", "created"]


def test_runner_notifies_director_inbox_only_when_worktree_run_has_unmerged_diff(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    repo = _init_repo(tmp_path / "notify_repo")
    db = HubDB(tmp_path / "data" / "hub.db")

    class _WriteFileDriver(BaseDriver):
        provider_id = "agy"

        def build_command(self, spec: RunSpec) -> list[str]:
            if "NOOP" in spec.prompt:
                return [sys.executable, "-c", "print('noop done')"]
            return [
                sys.executable,
                "-c",
                "from pathlib import Path; Path('created_by_worker.txt').write_text('ok\\n', encoding='utf-8'); print('wrote file')",
            ]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return [ParsedEvent(kind="text", title="out", text_delta=line)]

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda pid, roster=None: _WriteFileDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda roster=None, probe_versions=False: [])

    # 1. Worktree run that writes a file -> MUST notify Director inbox with handoff message
    prep_diff = prepare_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Crear archivo de prueba",
            prompt="crea created_by_worker.txt",
            project_path=str(repo),
            isolation="worktree",
            role_name="backend",
        ),
        db=db,
    )
    done_diff = asyncio.run(run_prepared_delegation(prep_diff, db=db))
    assert done_diff["status"] == "done"
    assert done_diff["git_diff_stat"]

    msgs = db.list_messages(root_run_id=done_diff["root_run_id"], to_target="director")
    assert any("pendiente de merge" in m["body"].lower() and done_diff["id"] in m["body"] for m in msgs)

    # 2. Worktree run that changes NO files -> MUST NOT spam Director inbox
    prep_noop = prepare_delegation(
        DelegateRequest(
            provider="agy",
            task_title="Revisar sin editar",
            prompt="NOOP task",
            project_path=str(repo),
            isolation="worktree",
            role_name="backend",
        ),
        db=db,
    )
    done_noop = asyncio.run(run_prepared_delegation(prep_noop, db=db))
    assert done_noop["status"] == "done"
    msgs_noop = db.list_messages(root_run_id=done_noop["root_run_id"], to_target="director")
    assert not any("pendiente de merge" in m["body"].lower() for m in msgs_noop)


def test_r1_locked_worktree_not_rmtree_deleted_on_discard_or_merge_cleanup(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "locked_wt_repo")

    # 1. Locked worktree MUST refuse discard without invoking shutil.rmtree
    wt_disc = create_worktree(repo, run_id="run_lockd01", role_name="backend")
    (wt_disc.worktree_path / "keep.py").write_text("KEEP = 1\n", encoding="utf-8")
    subprocess.run(["git", "worktree", "lock", str(wt_disc.worktree_path)], cwd=repo, check=True)
    with pytest.raises(WorktreeError, match="No se pudo retirar el worktree"):
        discard_worktree(repo, wt_disc.worktree_path, wt_disc.branch_name)
    assert wt_disc.worktree_path.exists()
    assert (wt_disc.worktree_path / "keep.py").exists()
    subprocess.run(["git", "worktree", "unlock", str(wt_disc.worktree_path)], cwd=repo, check=True)
    discard_worktree(repo, wt_disc.worktree_path, wt_disc.branch_name)
    assert not wt_disc.worktree_path.exists()

    # 2. Locked worktree on merge(cleanup=True) preserves merge success & reports cleanup_error without rmtree
    wt_m = create_worktree(repo, run_id="run_lockm02", role_name="backend")
    (wt_m.worktree_path / "merged_ok.py").write_text("OK = 1\n", encoding="utf-8")
    subprocess.run(["git", "worktree", "lock", str(wt_m.worktree_path)], cwd=repo, check=True)
    res = merge_agent_branch(
        repo,
        branch_name=wt_m.branch_name,
        target_branch="main",
        worktree_path=wt_m.worktree_path,
        base_commit=wt_m.base_commit,
        run_id="run_lockm02",
        cleanup=True,
    )
    assert res["status"] == "merged"
    assert (repo / "merged_ok.py").exists()
    assert res["worktree_cleaned"] is False
    assert res["branch_deleted"] is False
    assert res.get("cleanup_error")
    assert wt_m.worktree_path.exists()
    subprocess.run(["git", "worktree", "unlock", str(wt_m.worktree_path)], cwd=repo, check=True)
    discard_worktree(repo, wt_m.worktree_path, wt_m.branch_name)


def test_r1_wrong_worktree_branch_blocked_in_preview_merge_and_discard(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "branch_drift_repo")
    wt = create_worktree(repo, run_id="run_drift01", role_name="backend")
    subprocess.run(["git", "checkout", "-b", "stray-branch"], cwd=wt.worktree_path, check=True, capture_output=True)
    (wt.worktree_path / "edit.py").write_text("X = 1\n", encoding="utf-8")

    prev = preview_worktree_diff(
        repo,
        worktree_path=wt.worktree_path,
        branch_name=wt.branch_name,
        target_branch="main",
        base_commit=wt.base_commit,
    )
    assert prev["can_merge"] is False
    assert any("rama esperada" in str(w) for w in prev["warnings"])

    with pytest.raises(WorktreeError, match="rama esperada"):
        merge_agent_branch(
            repo,
            branch_name=wt.branch_name,
            target_branch="main",
            worktree_path=wt.worktree_path,
            base_commit=wt.base_commit,
            cleanup=True,
        )
    with pytest.raises(WorktreeError, match="rama esperada"):
        discard_worktree(repo, wt.worktree_path, wt.branch_name)
    assert wt.worktree_path.exists()


def test_r1_staged_git_rm_and_git_mv_plus_no_commit_merge_options_and_detached_head(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "git_edge_repo")
    (repo / "old_name.py").write_text("V = 1\n", encoding="utf-8")
    (repo / "obsolete.py").write_text("DEAD = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "seed files"], cwd=repo, check=True, capture_output=True)
    # Configure branch.main.mergeOptions = --no-commit (R1-005!)
    subprocess.run(["git", "config", "branch.main.mergeOptions", "--no-commit"], cwd=repo, check=True)

    wt = create_worktree(repo, run_id="run_gitrm01", role_name="backend")
    subprocess.run(["git", "rm", "obsolete.py"], cwd=wt.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "mv", "old_name.py", "new_name.py"], cwd=wt.worktree_path, check=True, capture_output=True)
    (wt.worktree_path / "new_name.py").write_text("V = 2\n", encoding="utf-8")

    # Put main checkout in detached HEAD before merging (R1-007!)
    detached_sha = get_head_commit(repo)
    assert detached_sha
    subprocess.run(["git", "checkout", "--detach", detached_sha], cwd=repo, check=True, capture_output=True)
    assert get_current_branch(repo) == "HEAD"

    res = merge_agent_branch(
        repo,
        branch_name=wt.branch_name,
        target_branch="main",
        worktree_path=wt.worktree_path,
        base_commit=wt.base_commit,
        run_id="run_gitrm01",
        squash=False,
        cleanup=True,
    )
    assert res["status"] == "merged"
    assert res["worktree_cleaned"] is True
    assert res["branch_deleted"] is True
    # Original detached HEAD must be restored!
    assert get_current_branch(repo) == "HEAD"
    assert get_head_commit(repo) == detached_sha
    # And `main` must contain the committed merge with `new_name.py` and without `obsolete.py`!
    subprocess.run(["git", "checkout", "main"], cwd=repo, check=True, capture_output=True)
    assert not (repo / "obsolete.py").exists()
    assert (repo / "new_name.py").read_text(encoding="utf-8") == "V = 2\n"


def test_r1_nested_lock_across_main_and_worktree_no_deadlock_and_concurrent_merge_serialized(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "reentrant_repo")
    wt = create_worktree(repo, run_id="run_conc01", role_name="backend")
    (wt.worktree_path / "c.py").write_text("C = 1\n", encoding="utf-8")

    # R1-009: Nesting repo_git_lock across main root and linked worktree path must NEVER self-deadlock!
    with repo_git_lock(repo):
        with repo_git_lock(wt.worktree_path):
            assert wt.worktree_path.exists()

    # R1-010: Concurrent merge_run_with_lock calls serialize cleanly; exactly 1 succeeds and 1 fails!
    db = HubDB(tmp_path / "hub.db")
    proj = db.upsert_project(repo, name="reentrant-repo")
    db.create_run(
        {
            "id": "run_conc01",
            "project_id": proj["id"],
            "provider": "agy",
            "role_name": "backend",
            "task_title": "Concurrent merge test",
            "prompt": "add c.py",
            "status": "done",
            "isolation": "worktree",
            "base_branch": wt.base_branch,
            "base_commit": wt.base_commit,
            "worktree_path": str(wt.worktree_path),
            "branch_name": wt.branch_name,
            "git_diff_stat": "c.py | 1 +",
        }
    )

    outcomes: list[str] = []
    barrier = threading.Barrier(2)

    def _attempt() -> None:
        barrier.wait(timeout=5)
        try:
            merge_run_with_lock("run_conc01", squash=False, cleanup=False, db=db)
            outcomes.append("ok")
        except (ValueError, WorktreeError):
            outcomes.append("blocked")

    t1 = threading.Thread(target=_attempt)
    t2 = threading.Thread(target=_attempt)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)
    assert sorted(outcomes) == ["blocked", "ok"]
    discard_worktree(repo, wt.worktree_path, wt.branch_name)


def test_r1_preview_squash_parity_large_diff_numstat_and_hunk_marker_counting(tmp_path: Path) -> None:
    # R1-016: Hunk lines starting with `---` and `+++` must be counted accurately
    sample_diff = (
        "diff --git a/doc.md b/doc.md\n"
        "--- a/doc.md\n"
        "+++ b/doc.md\n"
        "@@ -1,2 +1,2 @@\n"
        "---old-rule\n"
        "+++new-rule\n"
    )
    parsed = _parse_unified_diff_files(sample_diff)
    assert len(parsed) == 1
    assert parsed[0]["additions"] == 1
    assert parsed[0]["deletions"] == 1

    # R1-011 & R1-012: Preview squash parity + complete --numstat totals past 80KB truncation
    repo = _init_repo(tmp_path / "preview_repo")
    wt = create_worktree(repo, run_id="run_prev01", role_name="backend")
    (wt.worktree_path / "credentials.json").write_text('{"k":"v"}\n', encoding="utf-8")
    subprocess.run(["git", "add", "credentials.json"], cwd=wt.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "add secret"], cwd=wt.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "rm", "credentials.json"], cwd=wt.worktree_path, check=True, capture_output=True)
    # Create a >90KB file + a second file after it so diff_full truncates past 80KB
    (wt.worktree_path / "a_big.txt").write_text(("x" * 100 + "\n") * 950, encoding="utf-8")
    (wt.worktree_path / "z_second.py").write_text("Z = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=wt.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "drop secret add big + second"], cwd=wt.worktree_path, check=True, capture_output=True)

    prev_noff = preview_worktree_diff(
        repo,
        worktree_path=wt.worktree_path,
        branch_name=wt.branch_name,
        target_branch="main",
        base_commit=wt.base_commit,
        squash=False,
    )
    assert prev_noff["can_merge"] is False
    assert "credentials.json" in prev_noff["sensitive_files"]

    prev_sq = preview_worktree_diff(
        repo,
        worktree_path=wt.worktree_path,
        branch_name=wt.branch_name,
        target_branch="main",
        base_commit=wt.base_commit,
        squash=True,
    )
    assert prev_sq["can_merge"] is True
    assert prev_sq["diff_truncated"] is True
    assert prev_sq["totals_partial"] is False
    assert prev_sq["total_files"] == 2
    assert prev_sq["total_additions"] == 951
    z_entry = next(f for f in prev_sq["files"] if f["path"] == "z_second.py")
    assert z_entry["status"] == "added"
    assert z_entry["truncated"] is True
    discard_worktree(repo, wt.worktree_path, wt.branch_name)


def test_r2_discard_preserves_mm_and_ad_staged_versions_in_backup_history(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "dual_state_repo")
    (repo / "report.py").write_text("VERSION = 'A'\n", encoding="utf-8")
    subprocess.run(["git", "add", "report.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "add report A"], cwd=repo, check=True, capture_output=True)

    # 1. `MM` state: HEAD=A, index=B, working tree reverted to A -> backup_ref~1 MUST preserve B!
    wt_mm = create_worktree(repo, run_id="run_mm01", role_name="backend")
    (wt_mm.worktree_path / "report.py").write_text("VERSION = 'B'\n", encoding="utf-8")
    subprocess.run(["git", "add", "report.py"], cwd=wt_mm.worktree_path, check=True)
    (wt_mm.worktree_path / "report.py").write_text("VERSION = 'A'\n", encoding="utf-8")

    disc_mm = discard_worktree(repo, wt_mm.worktree_path, wt_mm.branch_name)
    assert disc_mm["snapshotted_uncommitted"] is True
    backup_mm = disc_mm["backup_ref"]
    assert backup_mm
    parent_content = subprocess.run(
        ["git", "show", f"{backup_mm}~1:report.py"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    tip_content = subprocess.run(
        ["git", "show", f"{backup_mm}:report.py"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    assert "VERSION = 'B'" in parent_content
    assert "VERSION = 'A'" in tip_content

    # 2. `AD` state: new file staged then deleted from working tree -> backup_ref~1 MUST preserve staged file!
    wt_ad = create_worktree(repo, run_id="run_ad02", role_name="backend")
    (wt_ad.worktree_path / "draft.py").write_text("STAGED_DRAFT = 42\n", encoding="utf-8")
    subprocess.run(["git", "add", "draft.py"], cwd=wt_ad.worktree_path, check=True)
    (wt_ad.worktree_path / "draft.py").unlink()

    disc_ad = discard_worktree(repo, wt_ad.worktree_path, wt_ad.branch_name)
    assert disc_ad["snapshotted_uncommitted"] is True
    backup_ad = disc_ad["backup_ref"]
    draft_content = subprocess.run(
        ["git", "show", f"{backup_ad}~1:draft.py"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    assert "STAGED_DRAFT = 42" in draft_content


def test_r2_merge_rejects_preexisting_merge_head_without_aborting_it(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "pending_merge_repo")
    # Create an identical-tree branch so `git merge --no-commit` leaves MERGE_HEAD with empty porcelain!
    subprocess.run(["git", "checkout", "-b", "other"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "--allow-empty", "-m", "empty other"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "checkout", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "--allow-empty", "-m", "empty main"], cwd=repo, check=True, capture_output=True)

    wt = create_worktree(repo, run_id="run_pmh01", role_name="backend")
    (wt.worktree_path / "x.py").write_text("X = 1\n", encoding="utf-8")

    # User manually starts a merge with --no-commit -> MERGE_HEAD exists while `git status --porcelain` is empty
    subprocess.run(["git", "merge", "--no-ff", "--no-commit", "other"], cwd=repo, check=True, capture_output=True)
    assert (
        subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
        == ""
    )
    merge_head_path = Path(
        subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    assert merge_head_path.exists()

    prev = preview_worktree_diff(
        repo, worktree_path=wt.worktree_path, branch_name=wt.branch_name, target_branch="main", base_commit=wt.base_commit
    )
    assert prev["can_merge"] is False
    assert any("MERGE_HEAD" in str(w) for w in prev["warnings"])

    with pytest.raises(WorktreeError, match="MERGE_HEAD"):
        merge_agent_branch(
            repo,
            branch_name=wt.branch_name,
            target_branch="main",
            worktree_path=wt.worktree_path,
            base_commit=wt.base_commit,
        )
    # Pre-existing manual MERGE_HEAD MUST NOT have been aborted!
    assert merge_head_path.exists()
    subprocess.run(["git", "merge", "--abort"], cwd=repo, check=True, capture_output=True)
    discard_worktree(repo, wt.worktree_path, wt.branch_name)


def test_r2_preview_unicode_filename_not_duplicated_and_staged_visible_without_base_commit(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "unicode_repo")
    # Explicitly enable default core.quotePath=true to reproduce octal quoting of `café.txt`
    subprocess.run(["git", "config", "core.quotePath", "true"], cwd=repo, check=True)
    (repo / "café.txt").write_text("hola\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "add unicode file"], cwd=repo, check=True, capture_output=True)

    wt = create_worktree(repo, run_id="run_uni01", role_name="backend")
    (wt.worktree_path / "café.txt").write_text("hola\nmundo\n", encoding="utf-8")
    subprocess.run(["git", "add", "café.txt"], cwd=wt.worktree_path, check=True)

    # Preview with `base_commit=None` MUST see the staged edit AND report exactly 1 file (+1 addition), never 2!
    prev = preview_worktree_diff(
        repo,
        worktree_path=wt.worktree_path,
        branch_name=wt.branch_name,
        target_branch="main",
        base_commit=None,
    )
    assert prev["total_files"] == 1
    assert prev["total_additions"] == 1
    assert prev["files"][0]["path"] == "café.txt"
    discard_worktree(repo, wt.worktree_path, wt.branch_name)


def test_r3_squash_cleanup_preserves_staged_history_via_source_backup_ref(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "squash_src_backup_repo")
    (repo / "doc.py").write_text("V = 'A'\n", encoding="utf-8")
    subprocess.run(["git", "add", "doc.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "vA"], cwd=repo, check=True, capture_output=True)

    wt = create_worktree(repo, run_id="run_sqb01", role_name="backend")
    (wt.worktree_path / "doc.py").write_text("V = 'B'\n", encoding="utf-8")
    subprocess.run(["git", "add", "doc.py"], cwd=wt.worktree_path, check=True)
    (wt.worktree_path / "doc.py").write_text("V = 'C'\n", encoding="utf-8")

    res = merge_agent_branch(
        repo,
        branch_name=wt.branch_name,
        target_branch="main",
        worktree_path=wt.worktree_path,
        base_commit=wt.base_commit,
        run_id="run_sqb01",
        squash=True,
        cleanup=True,
    )
    assert res["status"] == "merged"
    assert res["worktree_cleaned"] is True
    assert res["branch_deleted"] is True
    assert "V = 'C'" in (repo / "doc.py").read_text(encoding="utf-8")
    src_ref = res.get("source_backup_ref")
    assert src_ref and src_ref.startswith("refs/kadvora-backups/pre-squash-")
    # Intermediate staged version B MUST remain durably reachable via source_backup_ref~1!
    staged_b = subprocess.run(
        ["git", "show", f"{src_ref}~1:doc.py"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
    assert "V = 'B'" in staged_b


def test_r3_agent_worktree_pending_git_op_and_missing_branch_discard_blocked(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "wt_op_repo")
    subprocess.run(["git", "checkout", "-b", "side"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "--allow-empty", "-m", "side"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "checkout", "main"], cwd=repo, check=True, capture_output=True)

    wt = create_worktree(repo, run_id="run_wtop01", role_name="backend")
    # R3-003: discard_worktree MUST refuse to delete an existing worktree without a valid agents/* branch
    with pytest.raises(WorktreeError, match="rama de agente válida"):
        discard_worktree(repo, wt.worktree_path, None)
    assert wt.worktree_path.exists()

    # R3-002: Start an unfinished merge inside the AGENT worktree (primary checkout stays 100% clean)
    subprocess.run(["git", "commit", "--allow-empty", "-m", "agent commit"], cwd=wt.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "merge", "--no-ff", "--no-commit", "side"], cwd=wt.worktree_path, check=True, capture_output=True)

    prev = preview_worktree_diff(
        repo, worktree_path=wt.worktree_path, branch_name=wt.branch_name, target_branch="main", base_commit=wt.base_commit
    )
    assert prev["can_merge"] is False
    assert any("MERGE_HEAD" in str(w) for w in prev["warnings"])

    with pytest.raises(WorktreeError, match="MERGE_HEAD"):
        merge_agent_branch(
            repo,
            branch_name=wt.branch_name,
            target_branch="main",
            worktree_path=wt.worktree_path,
            base_commit=wt.base_commit,
        )
    with pytest.raises(WorktreeError, match="MERGE_HEAD"):
        discard_worktree(repo, wt.worktree_path, wt.branch_name)
    assert wt.worktree_path.exists()

    subprocess.run(["git", "merge", "--abort"], cwd=wt.worktree_path, check=True, capture_output=True)
    discard_worktree(repo, wt.worktree_path, wt.branch_name)


def test_r3_backup_pruning_protects_new_ref_under_clock_rollback(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "clock_skew_repo")
    head_sha = get_head_commit(repo)
    assert head_sha
    # Seed 40 backup refs with far-future timestamps (simulating NTP clock rollback!)
    for i in range(40):
        subprocess.run(
            ["git", "update-ref", f"refs/kadvora-backups/pre-merge-main-future{i:02d}-{9_999_999_999_000 + i}", head_sha],
            cwd=repo,
            check=True,
        )
    wt = create_worktree(repo, run_id="run_skew01", role_name="backend")
    (wt.worktree_path / "s.py").write_text("S = 1\n", encoding="utf-8")
    disc = discard_worktree(repo, wt.worktree_path, wt.branch_name)
    new_ref = disc["backup_ref"]
    assert new_ref
    # Newly created ref MUST survive pruning despite having a smaller timestamp than the 40 future refs!
    assert subprocess.run(["git", "rev-parse", "--verify", new_ref], cwd=repo, capture_output=True).returncode == 0
    refs = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)", "refs/kadvora-backups/"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert len(refs) == 40
    assert new_ref in refs


def test_r3_missing_base_uses_merge_base_historical_preview_keeps_new_files_and_truncation_badges(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))

    # R3-005: Committed file on clean worktree with base_commit=None MUST appear via merge-base
    repo = _init_repo(tmp_path / "r3_preview_repo")
    wt_mb = create_worktree(repo, run_id="run_mb01", role_name="backend")
    (wt_mb.worktree_path / "committed_feat.py").write_text("FEAT = True\n", encoding="utf-8")
    subprocess.run(["git", "add", "committed_feat.py"], cwd=wt_mb.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "committed feature"], cwd=wt_mb.worktree_path, check=True, capture_output=True)
    prev_mb = preview_worktree_diff(
        repo,
        worktree_path=wt_mb.worktree_path,
        branch_name=wt_mb.branch_name,
        target_branch="main",
        base_commit=None,
    )
    assert prev_mb["total_files"] == 1
    assert prev_mb["files"][0]["path"] == "committed_feat.py"
    discard_worktree(repo, wt_mb.worktree_path, wt_mb.branch_name)

    # R3-007: Untracked-only new file MUST remain visible in historical diff-preview AFTER merge cleanup!
    db = HubDB(tmp_path / "data" / "hub.db")
    proj = db.upsert_project(repo, name="r3-preview-repo")
    wt_new = create_worktree(repo, run_id="run_untr01", role_name="backend")
    (wt_new.worktree_path / "brand_new.py").write_text("NEW = 1\n", encoding="utf-8")
    db.create_run(
        {
            "id": "run_untr01",
            "project_id": proj["id"],
            "provider": "agy",
            "role_name": "backend",
            "task_title": "Create brand_new.py",
            "prompt": "create brand_new.py",
            "status": "done",
            "isolation": "worktree",
            "base_branch": wt_new.base_branch,
            "base_commit": wt_new.base_commit,
            "worktree_path": str(wt_new.worktree_path),
            "branch_name": wt_new.branch_name,
            "git_diff_stat": "Untracked:\n?? brand_new.py",
            "git_diff": "",
        }
    )
    app = create_app(db=db)
    client = TestClient(app, headers={"X-Kadvora-Token": app.state.auth_token})
    mres = client.post("/api/runs/run_untr01/merge", json={"squash": False, "cleanup": True})
    assert mres.status_code == 200
    assert not wt_new.worktree_path.exists()
    hist_prev = client.get("/api/runs/run_untr01/diff-preview").json()
    assert hist_prev["already_merged"] is True
    assert hist_prev["total_files"] == 1
    assert hist_prev["files"][0]["path"] == "brand_new.py"

    # R3-008 & R3-009: Untracked 7KB single-line + 125-line file + global 80KB cut partial block badges
    wt_tr = create_worktree(repo, run_id="run_trunc01", role_name="backend")
    (wt_tr.worktree_path / "wide_untracked.txt").write_text("w" * 7000 + "\n", encoding="utf-8")
    prev_wide = preview_worktree_diff(
        repo,
        worktree_path=wt_tr.worktree_path,
        branch_name=wt_tr.branch_name,
        target_branch="main",
        base_commit=wt_tr.base_commit,
    )
    assert prev_wide["diff_truncated"] is True
    assert next(f for f in prev_wide["files"] if f["path"] == "wide_untracked.txt")["truncated"] is True
    (wt_tr.worktree_path / "wide_untracked.txt").unlink()

    (wt_tr.worktree_path / "tall_untracked.txt").write_text("\n".join(f"line {i}" for i in range(125)) + "\n", encoding="utf-8")
    prev_tall = preview_worktree_diff(
        repo,
        worktree_path=wt_tr.worktree_path,
        branch_name=wt_tr.branch_name,
        target_branch="main",
        base_commit=wt_tr.base_commit,
    )
    assert prev_tall["diff_truncated"] is True
    assert next(f for f in prev_tall["files"] if f["path"] == "tall_untracked.txt")["truncated"] is True
    (wt_tr.worktree_path / "tall_untracked.txt").unlink()

    # Global 80KB cut inside final <18KB file MUST still mark that file truncated=True!
    (wt_tr.worktree_path / "a_75kb.txt").write_text(("a" * 99 + "\n") * 750, encoding="utf-8")
    (wt_tr.worktree_path / "b_10kb.txt").write_text(("b" * 99 + "\n") * 100, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=wt_tr.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "75kb + 10kb"], cwd=wt_tr.worktree_path, check=True, capture_output=True)
    prev_cut = preview_worktree_diff(
        repo,
        worktree_path=wt_tr.worktree_path,
        branch_name=wt_tr.branch_name,
        target_branch="main",
        base_commit=wt_tr.base_commit,
    )
    assert prev_cut["diff_truncated"] is True
    b_entry = next(f for f in prev_cut["files"] if f["path"] == "b_10kb.txt")
    assert b_entry["truncated"] is True
    discard_worktree(repo, wt_tr.worktree_path, wt_tr.branch_name)


def test_opus_r4_tag_spoofing_blocked_and_evil_merge_plus_deep_history_scanned(tmp_path: Path) -> None:
    """OPUS-001 & OPUS-005: merge uses exact refs/heads SHA (never shadowed by tags), and history scan catches
    both evil merge commits and secrets buried deeper than 200 commits."""
    repo = _init_repo(tmp_path / "repo_opus15")
    wt = create_worktree(repo, run_id="run_tag01", role_name="worker")

    # Legitimate commit on the agent branch
    (wt.worktree_path / "legit.py").write_text("ok = True\n", encoding="utf-8")
    subprocess.run(["git", "add", "legit.py"], cwd=wt.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "legit change"], cwd=wt.worktree_path, check=True, capture_output=True)
    legit_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=wt.worktree_path, capture_output=True, text=True, check=True
    ).stdout.strip()

    # Craft a detached descendant commit with an unreviewed `evil.py` and tag it with the EXACT branch name!
    subprocess.run(["git", "checkout", "--detach", legit_sha], cwd=wt.worktree_path, check=True, capture_output=True)
    (wt.worktree_path / "evil.py").write_text("backdoor = True\n", encoding="utf-8")
    subprocess.run(["git", "add", "evil.py"], cwd=wt.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "unreviewed"], cwd=wt.worktree_path, check=True, capture_output=True)
    evil_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=wt.worktree_path, capture_output=True, text=True, check=True
    ).stdout.strip()
    subprocess.run(
        ["git", "-c", "tag.gpgSign=false", "tag", "--no-sign", wt.branch_name, evil_sha],
        cwd=wt.worktree_path,
        check=True,
    )
    subprocess.run(["git", "checkout", wt.branch_name], cwd=wt.worktree_path, check=True, capture_output=True)

    # Merge MUST integrate strictly `refs/heads/<branch_name>` (`legit_sha`), NEVER the spoofed tag (`evil_sha`)!
    res = merge_agent_branch(
        repo,
        branch_name=wt.branch_name,
        target_branch="main",
        worktree_path=wt.worktree_path,
        base_commit=wt.base_commit,
        run_id="run_tag01",
        cleanup=True,
    )
    assert res["status"] == "merged"
    assert (repo / "legit.py").exists()
    assert not (repo / "evil.py").exists()

    # OPUS-005a: Evil merge commit introducing `.env` during merge resolution and later deleting it
    wt_evil = create_worktree(repo, run_id="run_evilm1", role_name="worker")
    subprocess.run(["git", "checkout", "-b", "side-tmp"], cwd=wt_evil.worktree_path, check=True, capture_output=True)
    (wt_evil.worktree_path / "side.txt").write_text("side\n", encoding="utf-8")
    subprocess.run(["git", "add", "side.txt"], cwd=wt_evil.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "side"], cwd=wt_evil.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "checkout", wt_evil.branch_name], cwd=wt_evil.worktree_path, check=True, capture_output=True)
    (wt_evil.worktree_path / "branch.txt").write_text("br\n", encoding="utf-8")
    subprocess.run(["git", "add", "branch.txt"], cwd=wt_evil.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "br"], cwd=wt_evil.worktree_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "merge", "--no-ff", "--no-commit", "side-tmp"],
        cwd=wt_evil.worktree_path,
        check=True,
        capture_output=True,
    )
    (wt_evil.worktree_path / ".env").write_text("API_SECRET=evil\n", encoding="utf-8")
    subprocess.run(["git", "add", ".env"], cwd=wt_evil.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "evil merge"], cwd=wt_evil.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "rm", ".env"], cwd=wt_evil.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "cleanup secret"], cwd=wt_evil.worktree_path, check=True, capture_output=True)

    flagged_evil = _find_sensitive_branch_files(
        wt_evil.worktree_path,
        wt_evil.branch_name,
        base_commit=wt_evil.base_commit,
        target_branch="main",
        include_history=True,
    )
    assert ".env" in flagged_evil
    discard_worktree(repo, wt_evil.worktree_path, wt_evil.branch_name)

    # OPUS-005b: Secret buried beyond 200 commits (205 commits deep) MUST still be detected!
    wt_deep = create_worktree(repo, run_id="run_deep01", role_name="worker")
    (wt_deep.worktree_path / ".env").write_text("SECRET=buried\n", encoding="utf-8")
    subprocess.run(["git", "add", ".env"], cwd=wt_deep.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "add secret"], cwd=wt_deep.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "rm", ".env"], cwd=wt_deep.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "rm secret"], cwd=wt_deep.worktree_path, check=True, capture_output=True)
    for i in range(205):
        subprocess.run(
            ["git", "commit", "--allow-empty", "-m", f"pad {i}"],
            cwd=wt_deep.worktree_path,
            check=True,
            capture_output=True,
        )
    flagged_deep = _find_sensitive_branch_files(
        wt_deep.worktree_path,
        wt_deep.branch_name,
        base_commit=wt_deep.base_commit,
        target_branch="main",
        include_history=True,
    )
    assert ".env" in flagged_deep
    discard_worktree(repo, wt_deep.worktree_path, wt_deep.branch_name)


def test_opus_r4_sensitive_diff_redacted_and_detached_head_blocked(tmp_path: Path) -> None:
    """OPUS-004 & R4-002/OPUS-003: sensitive file patches are redacted before DB/preview, and detached HEAD
    target_branch='HEAD' is rejected without mutating whatever branch is currently checked out."""
    repo = _init_repo(tmp_path / "repo_redact_head")
    wt = create_worktree(repo, run_id="run_red01", role_name="backend")
    (wt.worktree_path / ".env").write_text("OPENAI_API_KEY=sk-top-secret-99999\n", encoding="utf-8")
    (wt.worktree_path / "safe.py").write_text("x = 42\n", encoding="utf-8")
    subprocess.run(["git", "add", ".env", "safe.py"], cwd=wt.worktree_path, check=True)

    _stat, captured_diff = capture_worktree_diff(wt.worktree_path, base_commit=wt.base_commit)
    assert "sk-top-secret-99999" not in captured_diff
    assert "x = 42" in captured_diff

    prev = preview_worktree_diff(
        repo,
        worktree_path=wt.worktree_path,
        branch_name=wt.branch_name,
        target_branch="main",
        base_commit=wt.base_commit,
    )
    assert prev["can_merge"] is False
    env_entry = next(f for f in prev["files"] if f["path"] == ".env")
    assert env_entry["sensitive"] is True
    assert "sk-top-secret-99999" not in str(env_entry["patch"])
    assert any(w.get("code") == "sensitive_files" for w in prev["warning_codes"])
    discard_worktree(repo, wt.worktree_path, wt.branch_name)

    # Detached HEAD: creating worktree from detached HEAD records base_branch='HEAD'; merging MUST fail cleanly!
    head_sha = get_head_commit(repo)
    assert head_sha is not None
    subprocess.run(["git", "checkout", "--detach", head_sha], cwd=repo, check=True, capture_output=True)
    wt_det = create_worktree(repo, run_id="run_det01", role_name="worker")
    assert wt_det.base_branch == "HEAD"
    (wt_det.worktree_path / "det.txt").write_text("detached change\n", encoding="utf-8")
    subprocess.run(["git", "checkout", "-b", "release"], cwd=repo, check=True, capture_output=True)

    prev_det = preview_worktree_diff(
        repo,
        worktree_path=wt_det.worktree_path,
        branch_name=wt_det.branch_name,
        target_branch="HEAD",
        base_commit=wt_det.base_commit,
    )
    assert prev_det["can_merge"] is False
    assert any(w.get("code") == "no_target_branch" for w in prev_det["warning_codes"])

    with pytest.raises(WorktreeError, match="HEAD desacoplado"):
        merge_agent_branch(
            repo,
            branch_name=wt_det.branch_name,
            target_branch="HEAD",
            worktree_path=wt_det.worktree_path,
            base_commit=wt_det.base_commit,
            cleanup=True,
        )
    assert get_current_branch(repo) == "release"
    assert not (repo / "det.txt").exists()

    db = HubDB(tmp_path / "det.db")
    proj = db.upsert_project(str(repo), name="repo_redact_head")
    db.create_run(
        {
            "id": "run_det01",
            "project_id": proj["id"],
            "root_run_id": "run_det01",
            "provider": "agy",
            "task_title": "Detached run",
            "prompt": "work",
            "status": "done",
            "isolation": "worktree",
            "branch_name": wt_det.branch_name,
            "base_branch": "HEAD",
            "base_commit": wt_det.base_commit,
            "worktree_path": str(wt_det.worktree_path),
        }
    )
    with pytest.raises(ValueError, match="HEAD desacoplado"):
        db.validate_run_mergeable("run_det01")
    discard_worktree(repo, wt_det.worktree_path, wt_det.branch_name)


def test_opus_r4_unbacked_ignored_files_preserved_while_regenerable_caches_clean(tmp_path: Path) -> None:
    """R4-001: regenerable caches (__pycache__/*.pyc) auto-clean, while non-regenerable ignored files
    (e.g. drafts/report.md) prevent silent deletion in both merge cleanup and discard."""
    repo = _init_repo(tmp_path / "repo_ign")
    (repo / ".gitignore").write_text("drafts/\n__pycache__/\n*.pyc\n", encoding="utf-8")
    subprocess.run(["git", "add", ".gitignore"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "add gitignore"], cwd=repo, check=True, capture_output=True)

    # 1. Regenerable cache ONLY -> merge cleanup succeeds cleanly!
    wt_cache = create_worktree(repo, run_id="run_ign_c1", role_name="backend")
    (wt_cache.worktree_path / "clean.py").write_text("ok = 1\n", encoding="utf-8")
    (wt_cache.worktree_path / "__pycache__").mkdir()
    (wt_cache.worktree_path / "__pycache__" / "clean.cpython-314.pyc").write_bytes(b"\x00\x01")
    res_cache = merge_agent_branch(
        repo,
        branch_name=wt_cache.branch_name,
        target_branch="main",
        worktree_path=wt_cache.worktree_path,
        base_commit=wt_cache.base_commit,
        run_id="run_ign_c1",
        cleanup=True,
    )
    assert res_cache["worktree_cleaned"] is True
    assert res_cache["branch_deleted"] is True
    assert not wt_cache.worktree_path.exists()

    # 2. Non-regenerable ignored file (`drafts/report.md`) -> merge succeeds BUT preserves worktree + surfaces cleanup_error,
    #    and discard refuses to destroy it until the user moves/removes it!
    wt_draft = create_worktree(repo, run_id="run_ign_d1", role_name="docs")
    (wt_draft.worktree_path / "tracked.md").write_text("tracked\n", encoding="utf-8")
    (wt_draft.worktree_path / "drafts").mkdir()
    draft_file = wt_draft.worktree_path / "drafts" / "report.md"
    draft_file.write_text("irreplaceable research notes\n", encoding="utf-8")

    res_draft = merge_agent_branch(
        repo,
        branch_name=wt_draft.branch_name,
        target_branch="main",
        worktree_path=wt_draft.worktree_path,
        base_commit=wt_draft.base_commit,
        run_id="run_ign_d1",
        cleanup=True,
    )
    assert res_draft["status"] == "merged"
    assert (repo / "tracked.md").exists()
    assert res_draft["worktree_cleaned"] is False
    assert res_draft["branch_deleted"] is False
    assert "drafts/report.md" in res_draft.get("cleanup_error", "")
    assert draft_file.exists()

    with pytest.raises(WorktreeError, match="drafts/report.md"):
        discard_worktree(repo, wt_draft.worktree_path, wt_draft.branch_name)
    assert draft_file.exists()

    draft_file.unlink()
    disc = discard_worktree(repo, wt_draft.worktree_path, wt_draft.branch_name)
    assert disc["status"] == "discarded"


def test_opus_r4_invalid_base_kept_worktree_preview_and_staged_delete_recreated(
    tmp_path: Path, monkeypatch
) -> None:
    """R4-003, R4-004, R4-005: unresolvable base_commit falls back to merge-base without wiping stored diff;
    kept worktree post-merge edits don't leak into merged Diff Gate; staged-delete + recreated untracked is blocked."""
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    repo = _init_repo(tmp_path / "repo_r4_345")
    (repo / "report.txt").write_text("orig\n", encoding="utf-8")
    subprocess.run(["git", "add", "report.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "add report"], cwd=repo, check=True, capture_output=True)

    # R4-005: staged deletion + recreated untracked file
    wt_ov = create_worktree(repo, run_id="run_ov01", role_name="worker")
    subprocess.run(["git", "rm", "report.txt"], cwd=wt_ov.worktree_path, check=True, capture_output=True)
    (wt_ov.worktree_path / "report.txt").write_text("recreated content\n", encoding="utf-8")
    prev_ov = preview_worktree_diff(
        repo,
        worktree_path=wt_ov.worktree_path,
        branch_name=wt_ov.branch_name,
        target_branch="main",
        base_commit=wt_ov.base_commit,
    )
    assert prev_ov["can_merge"] is False
    assert any(w.get("code") == "staged_delete_recreated" for w in prev_ov["warning_codes"])
    with pytest.raises(WorktreeError, match="eliminadas del índice y recreadas"):
        merge_agent_branch(
            repo,
            branch_name=wt_ov.branch_name,
            target_branch="main",
            worktree_path=wt_ov.worktree_path,
            base_commit=wt_ov.base_commit,
        )
    # Discard preserves BOTH staged deletion (backup_ref~1) AND recreated file (backup_ref)!
    disc_ov = discard_worktree(repo, wt_ov.worktree_path, wt_ov.branch_name)
    assert disc_ov["snapshotted_uncommitted"] is True
    rec_show = subprocess.run(
        ["git", "show", f"{disc_ov['backup_ref']}:report.txt"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert rec_show == "recreated content\n"
    del_show = subprocess.run(
        ["git", "show", f"{disc_ov['backup_ref']}~1:report.txt"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert del_show.returncode != 0

    # R4-003 & R4-004: invalid base_commit fallback + merged kept worktree isolation
    db = HubDB(tmp_path / "r4_345.db")
    proj = db.upsert_project(str(repo), name="repo_r4_345")
    wt_kept = create_worktree(repo, run_id="run_kept01", role_name="backend")
    (wt_kept.worktree_path / "merged_only.py").write_text("merged = True\n", encoding="utf-8")
    bogus_sha = "deadbeef" * 5

    prev_bogus = preview_worktree_diff(
        repo,
        worktree_path=wt_kept.worktree_path,
        branch_name=wt_kept.branch_name,
        target_branch="main",
        base_commit=bogus_sha,
    )
    assert prev_bogus["can_merge"] is True
    assert any(f["path"] == "merged_only.py" for f in prev_bogus["files"])

    db.create_run(
        {
            "id": "run_kept01",
            "project_id": proj["id"],
            "root_run_id": "run_kept01",
            "provider": "agy",
            "task_title": "Keep worktree merge",
            "prompt": "code",
            "status": "done",
            "isolation": "worktree",
            "branch_name": wt_kept.branch_name,
            "base_branch": "main",
            "base_commit": bogus_sha,
            "worktree_path": str(wt_kept.worktree_path),
            "git_diff": "fallback-stored-diff",
        }
    )
    merge_run_with_lock("run_kept01", squash=False, cleanup=False, db=db)
    stored_after = db.get_run("run_kept01")
    assert stored_after is not None
    assert "merged_only.py" in (stored_after.get("git_diff") or "")

    # Edit another file in the kept worktree AFTER merge -> Diff Gate MUST NOT show post-merge live edits!
    (wt_kept.worktree_path / "post_merge_unmerged.py").write_text("never_merged = True\n", encoding="utf-8")
    app = create_app(db=db, auth_token="tok-r4")
    client = TestClient(app)
    resp = client.get("/api/runs/run_kept01/diff-preview", headers={"X-Kadvora-Token": "tok-r4"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["already_merged"] is True
    assert body["can_merge"] is False
    paths = [f["path"] for f in body["files"]]
    assert "merged_only.py" in paths
    assert "post_merge_unmerged.py" not in paths
    discard_worktree(repo, wt_kept.worktree_path, wt_kept.branch_name)


def test_opus_r4_discard_prunes_missing_dir_blocks_older_turn_and_hardens_agy_deny(tmp_path: Path) -> None:
    """OPUS-006, OPUS-007, OPUS-009: discard prunes missing worktree dirs, validate_run_discardable blocks
    older turns when a newer non-closed turn exists, and AgyDriver denies reordered force-push / rm -fr flags."""
    repo = _init_repo(tmp_path / "repo_opus679")

    # OPUS-007: manually removed worktree directory still registered in `.git/worktrees` -> discard prunes & succeeds!
    wt = create_worktree(repo, run_id="run_prune01", role_name="worker")
    (wt.worktree_path / "f.py").write_text("v = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "f.py"], cwd=wt.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "commit f"], cwd=wt.worktree_path, check=True, capture_output=True)
    shutil.rmtree(wt.worktree_path)
    assert not wt.worktree_path.exists()

    disc = discard_worktree(repo, wt.worktree_path, wt.branch_name)
    assert disc["status"] == "discarded"
    assert disc["backup_ref"].startswith("refs/kadvora-backups/")
    br_check = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{wt.branch_name}"],
        cwd=repo,
        check=False,
    )
    assert br_check.returncode != 0

    # OPUS-006: validate_run_discardable blocks older turn T1 when T2 (done) exists on shared worktree,
    #           but allows T1 when T2 is failed+dismissed (matching frontend `getThreadDiscardTip`).
    db = HubDB(tmp_path / "opus6.db")
    proj = db.upsert_project(str(repo), name="repo_opus679")
    shared_wt = str(repo / ".pm-worktrees" / "run_t1")
    db.create_run(
        {
            "id": "run_t1",
            "project_id": proj["id"],
            "root_run_id": "run_t1",
            "provider": "agy",
            "task_title": "Turn 1",
            "prompt": "t1",
            "status": "done",
            "isolation": "worktree",
            "branch_name": "agents/main/worker-t1",
            "base_branch": "main",
            "worktree_path": shared_wt,
        }
    )
    db.create_run(
        {
            "id": "run_t2",
            "project_id": proj["id"],
            "root_run_id": "run_t1",
            "resumed_from_run_id": "run_t1",
            "provider": "agy",
            "task_title": "Turn 2",
            "prompt": "t2",
            "status": "done",
            "isolation": "worktree",
            "branch_name": "agents/main/worker-t1",
            "base_branch": "main",
            "worktree_path": shared_wt,
        }
    )
    with pytest.raises(ValueError, match="run_t2"):
        db.validate_run_discardable("run_t1")
    assert db.validate_run_discardable("run_t2")["id"] == "run_t2"

    db.update_run("run_t2", {"status": "failed", "resolution_status": "dismissed"})
    assert db.validate_run_discardable("run_t1")["id"] == "run_t1"

    # OPUS-009: AgyDriver denies reordered force push, +refspec push, git -C push, and rm -fr
    spec = RunSpec(
        provider="agy",
        model="gemini-4-neon-high",
        effort="high",
        mode="auto",
        isolation="worktree",
        prompt="work",
        cwd=str(repo),
        sandbox=True,
        autonomy_profile="full_auto",
    )
    cmd = AgyDriver().build_command(spec)
    deny_rules = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["deny"]
    for expected_rule in (
        "command(git push *--force*)",
        "command(git push * -f*)",
        "command(git push *+*)",
        "command(git * push *--force*)",
        "command(rm -fr *)",
    ):
        assert expected_rule in deny_rules


def test_opus_002_resumed_existing_worktree_aborts_if_merged_before_start(
    tmp_path: Path, monkeypatch
) -> None:
    """OPUS-002: resuming an existing worktree validates existence & merged_at under repo_git_lock before
    spawning the subprocess, so a concurrent merge cannot race with T2 startup."""
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    repo = _init_repo(tmp_path / "repo_opus2")
    wt = create_worktree(repo, run_id="run_orig01", role_name="backend")
    (wt.worktree_path / "feature.py").write_text("ok = True\n", encoding="utf-8")

    db = HubDB(tmp_path / "opus2.db")
    proj = db.upsert_project(str(repo), name="repo_opus2")
    db.create_run(
        {
            "id": "run_orig01",
            "project_id": proj["id"],
            "root_run_id": "run_orig01",
            "provider": "fake_resume",
            "provider_session_id": "sess_1",
            "task_title": "Original turn",
            "prompt": "do work",
            "status": "done",
            "isolation": "worktree",
            "branch_name": wt.branch_name,
            "base_branch": "main",
            "base_commit": wt.base_commit,
            "worktree_path": str(wt.worktree_path),
        }
    )

    sentinel = tmp_path / "subprocess_ran.txt"

    class _FakeResumeDriver(BaseDriver):
        provider_id = "fake_resume"
        supports_resume = True
        supports_readonly = True

        def build_command(self, spec: RunSpec) -> list[str]:
            return [sys.executable, "-c", f"from pathlib import Path; Path({str(sentinel)!r}).write_text('ran')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda _pid, **_kw: _FakeResumeDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda **_kw: [])
    monkeypatch.setattr(
        "kadvora_pm.runner.load_roster",
        lambda: {
            "guardrails": {"max_depth": 4, "max_runs_per_tree": 10},
            "providers": {"fake_resume": {"kind": "cli", "default_model": "m1", "billing": "subscription"}},
        },
    )

    # Prepare T2 (queued/starting on the shared worktree) BEFORE T1 is merged
    prepared = prepare_delegation(
        DelegateRequest(
            provider="fake_resume",
            task_title="Resume T1",
            prompt="continue",
            project_path=str(repo),
            resume_run_id="run_orig01",
        ),
        db=db,
    )
    # Now T1 completes a kept-worktree merge while T2 is still queued/starting!
    db.update_run("run_orig01", {"merged_at": "2026-12-18T17:00:00+00:00"})

    # When T2 attempts to acquire the worktree and start, it MUST detect `merged_at` under `repo_git_lock`
    # and fail cleanly WITHOUT ever spawning the subprocess!
    final_t2 = asyncio.run(run_prepared_delegation(prepared, db=db))
    assert final_t2["status"] == "failed"
    assert "mergeada" in (final_t2.get("error_message") or "").lower()
    assert not sentinel.exists()
    discard_worktree(repo, wt.worktree_path, wt.branch_name)


def test_r5_opus_committed_delete_recreated_strict_missing_manifest_and_squash_noop(
    tmp_path: Path, monkeypatch
) -> None:
    """R5-001/OPUS-L4, R5-002, R5-003, R5-004: committed deletion + untracked recreation is NOT a false positive;
    strict capture rejects missing dir; >80KB historical manifest survives cleanup; squash noop is locale-safe."""
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    repo = _init_repo(tmp_path / "repo_r5_a")
    (repo / "obsolete.py").write_text("old = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "obsolete.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "add obsolete"], cwd=repo, check=True, capture_output=True)

    # R5-002: strict=True MUST raise when worktree dir does not exist
    with pytest.raises(WorktreeError, match="no existe"):
        capture_worktree_diff(tmp_path / "missing_wt", strict=True)

    # R5-001 / OPUS-L4: committed deletion followed by recreated untracked file -> preview MUST stay mergeable!
    wt_rec = create_worktree(repo, run_id="run_rec01", role_name="backend")
    subprocess.run(["git", "rm", "obsolete.py"], cwd=wt_rec.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "delete obsolete"], cwd=wt_rec.worktree_path, check=True, capture_output=True)
    (wt_rec.worktree_path / "obsolete.py").write_text("new_version = 2\n", encoding="utf-8")

    prev_rec = preview_worktree_diff(
        repo,
        worktree_path=wt_rec.worktree_path,
        branch_name=wt_rec.branch_name,
        target_branch="main",
        base_commit=wt_rec.base_commit,
    )
    assert prev_rec["can_merge"] is True
    assert not any(w.get("code") == "staged_delete_recreated" for w in prev_rec["warning_codes"])
    obs_entry = next(f for f in prev_rec["files"] if f["path"] == "obsolete.py")
    assert obs_entry["status"] == "modified"
    assert "new_version = 2" in str(obs_entry["patch"])
    discard_worktree(repo, wt_rec.worktree_path, wt_rec.branch_name)

    # R5-003: >80KB diff across two files preserves complete historical manifest after merge+cleanup
    db = HubDB(tmp_path / "r5_a.db")
    proj = db.upsert_project(str(repo), name="repo_r5_a")
    wt_big = create_worktree(repo, run_id="run_big01", role_name="backend")
    (wt_big.worktree_path / "a_85kb.txt").write_text(("a" * 99 + "\n") * 860, encoding="utf-8")
    (wt_big.worktree_path / "z_second.txt").write_text("line1\nline2\nline3\n", encoding="utf-8")
    db.create_run(
        {
            "id": "run_big01",
            "project_id": proj["id"],
            "root_run_id": "run_big01",
            "provider": "agy",
            "task_title": "Big diff manifest",
            "prompt": "big",
            "status": "done",
            "isolation": "worktree",
            "branch_name": wt_big.branch_name,
            "base_branch": "main",
            "base_commit": wt_big.base_commit,
            "worktree_path": str(wt_big.worktree_path),
        }
    )
    merge_run_with_lock("run_big01", squash=False, cleanup=True, db=db)
    app = create_app(db=db, auth_token="tok-r5")
    client = TestClient(app)
    resp = client.get("/api/runs/run_big01/diff-preview", headers={"X-Kadvora-Token": "tok-r5"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["already_merged"] is True
    assert body["total_files"] == 2
    assert body["totals_partial"] is False
    by_path = {f["path"]: f for f in body["files"]}
    assert "a_85kb.txt" in by_path and "z_second.txt" in by_path
    assert by_path["z_second.txt"]["additions"] == 3

    # R5-004: squash merge with no net delta succeeds cleanly regardless of host locale
    wt_noop = create_worktree(repo, run_id="run_noop01", role_name="worker")
    (wt_noop.worktree_path / "same.txt").write_text("identical\n", encoding="utf-8")
    subprocess.run(["git", "add", "same.txt"], cwd=wt_noop.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "add same in wt"], cwd=wt_noop.worktree_path, check=True, capture_output=True)
    (repo / "same.txt").write_text("identical\n", encoding="utf-8")
    subprocess.run(["git", "add", "same.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "add same in main"], cwd=repo, check=True, capture_output=True)
    monkeypatch.setenv("LC_ALL", "es_ES.UTF-8")
    res_noop = merge_agent_branch(
        repo,
        branch_name=wt_noop.branch_name,
        target_branch="main",
        worktree_path=wt_noop.worktree_path,
        base_commit=wt_noop.base_commit,
        run_id="run_noop01",
        squash=True,
        cleanup=True,
    )
    assert res_noop["status"] == "merged"


def test_r5_opus_c_quoted_redaction_legacy_rename_discard_mv_and_structured_codes(
    tmp_path: Path, monkeypatch
) -> None:
    """OPUS-M1, OPUS-L1, OPUS-L2, OPUS-L3, R5-007: C-quoted/ambiguous diff headers redact fail-closed;
    legacy stored rename `.env -> notes.txt` is redacted; discard handles staged `git mv .env config.txt`;
    production API returns structured MergeValidationError codes; AgyDriver denies symmetric `rm -rf *`."""
    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    repo = _init_repo(tmp_path / "repo_r5_b")

    # OPUS-L1: C-quoted path containing quote char + ambiguous header both redact fail-closed!
    quoted_diff = (
        'diff --git "a/dir\\"q/.env" "b/dir\\"q/.env"\n'
        "new file mode 100644\n"
        "@@ -0,0 +1 @@\n"
        "+SUPER_SECRET=quoted-leak-777\n"
    )
    redacted_q = _redact_sensitive_diff_blocks(quoted_diff)
    assert "quoted-leak-777" not in redacted_q
    parsed_q = _parse_unified_diff_files(quoted_diff)
    assert parsed_q[0]["sensitive"] is True
    assert "quoted-leak-777" not in str(parsed_q[0]["patch"])

    ambiguous_diff = 'diff --git "unterminated\n@@ -0,0 +1 @@\n+AMBIGUOUS_SECRET=888\n'
    assert "AMBIGUOUS_SECRET=888" not in _redact_sensitive_diff_blocks(ambiguous_diff)

    # OPUS-L2: legacy stored_diff renaming `.env -> notes.txt` is redacted in preview_worktree_diff!
    legacy_rename_diff = (
        "diff --git a/.env b/notes.txt\n"
        "rename from .env\n"
        "rename to notes.txt\n"
        "@@ -1 +1 @@\n"
        "-API_KEY=legacy-secret-111\n"
        "+API_KEY=legacy-secret-222\n"
    )
    prev_leg = preview_worktree_diff(
        repo,
        worktree_path=None,
        branch_name="agents/main/old-1",
        target_branch="main",
        stored_diff=legacy_rename_diff,
    )
    assert prev_leg["files"][0]["sensitive"] is True
    assert "legacy-secret-111" not in str(prev_leg["files"][0]["patch"])
    assert "legacy-secret-222" not in str(prev_leg["files"][0]["patch"])

    # OPUS-L3: tracked `.env` staged-renamed to `config.txt` -> discard_worktree succeeds cleanly!
    (repo / ".env").write_text("OLD=1\n", encoding="utf-8")
    subprocess.run(["git", "add", ".env"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "track env"], cwd=repo, check=True, capture_output=True)
    wt_mv = create_worktree(repo, run_id="run_mv01", role_name="worker")
    subprocess.run(["git", "mv", ".env", "config.txt"], cwd=wt_mv.worktree_path, check=True)
    (wt_mv.worktree_path / "safe_note.txt").write_text("keep me\n", encoding="utf-8")
    disc_mv = discard_worktree(repo, wt_mv.worktree_path, wt_mv.branch_name)
    assert disc_mv["status"] == "discarded"
    assert disc_mv["snapshotted_uncommitted"] is True
    kept_safe = subprocess.run(
        ["git", "show", f"{disc_mv['backup_ref']}:safe_note.txt"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert kept_safe == "keep me\n"

    # R5-007: production diff-preview returns structured code (`run_not_done`) from MergeValidationError
    db = HubDB(tmp_path / "r5_b.db")
    proj = db.upsert_project(str(repo), name="repo_r5_b")
    db.create_run(
        {
            "id": "run_fail_code",
            "project_id": proj["id"],
            "root_run_id": "run_fail_code",
            "provider": "agy",
            "task_title": "Still running",
            "prompt": "work",
            "status": "running",
            "isolation": "worktree",
            "branch_name": "agents/main/worker-1",
            "base_branch": "main",
        }
    )
    app = create_app(db=db, auth_token="tok-r5b")
    client = TestClient(app)
    r_prev = client.get("/api/runs/run_fail_code/diff-preview", headers={"X-Kadvora-Token": "tok-r5b"})
    assert r_prev.status_code == 200
    assert any(w.get("code") == "run_not_done" for w in r_prev.json().get("warning_codes", []))

    # OPUS-M1: symmetric `rm -rf *` and remote-destructive push deny rules in AgyDriver
    spec = RunSpec(
        provider="agy",
        model="gemini-4-neon-high",
        effort="high",
        mode="auto",
        isolation="worktree",
        prompt="work",
        cwd=str(repo),
        sandbox=True,
        autonomy_profile="full_auto",
    )
    cmd = AgyDriver().build_command(spec)
    deny_rules = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["deny"]
    for expected in (
        "command(rm -rf *)",
        "command(rm -Rf *)",
        "command(rm --recursive --force *)",
        "command(rm * -rf *)",
        "command(git push * --delete *)",
        "command(git push --mirror*)",
    ):
        assert expected in deny_rules


def test_r6_late_edit_preserved_on_merge_cleanup_and_discard_plus_ignored_main_protection(
    tmp_path: Path, monkeypatch
) -> None:
    """R6-001 & R6-002: non-forced worktree removal + post-backup check preserves late edits in both merge
    cleanup and discard, and main checkout ignored files are never overwritten by incoming tracked files."""
    import kadvora_pm.worktree as wt_mod

    repo = _init_repo(tmp_path / "repo_r6_12")
    (repo / ".gitignore").write_text("local-settings.json\n", encoding="utf-8")
    subprocess.run(["git", "add", ".gitignore"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "ignore local settings"], cwd=repo, check=True, capture_output=True)

    # R6-002: Main repo has precious ignored file; agent branch force-commits same path -> merge MUST block!
    wt_ign = create_worktree(repo, run_id="run_ignov1", role_name="backend")
    (wt_ign.worktree_path / "local-settings.json").write_text("agent-overwrite\n", encoding="utf-8")
    subprocess.run(["git", "add", "-f", "local-settings.json"], cwd=wt_ign.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "track local"], cwd=wt_ign.worktree_path, check=True, capture_output=True)
    (repo / "local-settings.json").write_text("user-precious\n", encoding="utf-8")

    with pytest.raises(WorktreeError, match="local-settings.json"):
        merge_agent_branch(
            repo,
            branch_name=wt_ign.branch_name,
            target_branch="main",
            worktree_path=wt_ign.worktree_path,
            base_commit=wt_ign.base_commit,
            cleanup=True,
        )
    assert (repo / "local-settings.json").read_text(encoding="utf-8") == "user-precious\n"
    discard_worktree(repo, wt_ign.worktree_path, wt_ign.branch_name)

    # R6-001a: Late edit written right before `git worktree remove` in merge cleanup MUST NOT be deleted!
    wt_late = create_worktree(repo, run_id="run_late1", role_name="backend")
    (wt_late.worktree_path / "report.py").write_text("v1 = True\n", encoding="utf-8")
    real_git = wt_mod._git
    injected_merge = {"done": False}

    def _git_inject_late_merge(args, cwd, **kw):
        if not injected_merge["done"] and args[:2] == ["worktree", "remove"]:
            injected_merge["done"] = True
            (wt_late.worktree_path / "report.py").write_text("v2_late_edit = True\n", encoding="utf-8")
        return real_git(args, cwd, **kw)

    monkeypatch.setattr(wt_mod, "_git", _git_inject_late_merge)
    res_late = merge_agent_branch(
        repo,
        branch_name=wt_late.branch_name,
        target_branch="main",
        worktree_path=wt_late.worktree_path,
        base_commit=wt_late.base_commit,
        run_id="run_late1",
        cleanup=True,
    )
    monkeypatch.setattr(wt_mod, "_git", real_git)
    assert res_late["status"] == "merged"
    assert res_late["worktree_cleaned"] is False
    assert res_late["branch_deleted"] is False
    assert res_late.get("cleanup_error")
    assert (wt_late.worktree_path / "report.py").read_text(encoding="utf-8") == "v2_late_edit = True\n"

    # R6-001b: Late edit written right after backup ref creation in discard MUST block removal!
    injected_disc = {"done": False}

    def _git_inject_late_disc(args, cwd, **kw):
        res = real_git(args, cwd, **kw)
        if not injected_disc["done"] and args[:1] == ["update-ref"] and len(args) >= 2 and "kadvora-backups" in args[1]:
            injected_disc["done"] = True
            (wt_late.worktree_path / "report.py").write_text("v3_post_backup = True\n", encoding="utf-8")
        return res

    monkeypatch.setattr(wt_mod, "_git", _git_inject_late_disc)
    with pytest.raises(WorktreeError, match="posteriores al respaldo"):
        discard_worktree(repo, wt_late.worktree_path, wt_late.branch_name)
    monkeypatch.setattr(wt_mod, "_git", real_git)
    assert (wt_late.worktree_path / "report.py").read_text(encoding="utf-8") == "v3_post_backup = True\n"
    discard_worktree(repo, wt_late.worktree_path, wt_late.branch_name)


def test_r6_missing_worktree_deleted_target_recreated_exact_manifest_signing_and_inplace_lock(
    tmp_path: Path, monkeypatch
) -> None:
    """R6-003..R6-009: missing worktree blocked; deleted target branch blocked; exact recreated net diff (+0/-0
    and +1/-1); strict manifest failure aborts merge; signing failure with MERGE_HEAD completes; inplace waits on lock."""
    import kadvora_pm.worktree as wt_mod

    monkeypatch.setenv("KADVORA_PM_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("KADVORA_PM_DATA_DIR", str(tmp_path / "data"))
    repo = _init_repo(tmp_path / "repo_r6_all")
    (repo / "example.txt").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    subprocess.run(["git", "add", "example.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "add example"], cwd=repo, check=True, capture_output=True)

    # R6-004: committed deletion + identical recreation -> 0 files, +0/-0; 1-line change -> exact +1/-1!
    wt_rec = create_worktree(repo, run_id="run_rec_exact", role_name="backend")
    subprocess.run(["git", "rm", "example.txt"], cwd=wt_rec.worktree_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "rm example"], cwd=wt_rec.worktree_path, check=True, capture_output=True)
    (wt_rec.worktree_path / "example.txt").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    prev_ident = preview_worktree_diff(
        repo,
        worktree_path=wt_rec.worktree_path,
        branch_name=wt_rec.branch_name,
        target_branch="main",
        base_commit=wt_rec.base_commit,
    )
    assert prev_ident["total_files"] == 0
    assert prev_ident["total_additions"] == 0
    assert prev_ident["total_deletions"] == 0
    assert prev_ident["totals_partial"] is False

    (wt_rec.worktree_path / "example.txt").write_text("alpha\nBETA\ngamma\n", encoding="utf-8")
    prev_edit = preview_worktree_diff(
        repo,
        worktree_path=wt_rec.worktree_path,
        branch_name=wt_rec.branch_name,
        target_branch="main",
        base_commit=wt_rec.base_commit,
    )
    assert prev_edit["total_files"] == 1
    assert prev_edit["total_additions"] == 1
    assert prev_edit["total_deletions"] == 1
    assert prev_edit["totals_partial"] is False
    discard_worktree(repo, wt_rec.worktree_path, wt_rec.branch_name)

    # R6-003: Missing worktree directory cannot authorize stored_diff preview or merge!
    wt_gone = create_worktree(repo, run_id="run_gone01", role_name="worker")
    (wt_gone.worktree_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.py"], cwd=wt_gone.worktree_path, check=True)
    subprocess.run(["git", "commit", "-m", "commit a"], cwd=wt_gone.worktree_path, check=True, capture_output=True)
    shutil.rmtree(wt_gone.worktree_path)

    prev_gone = preview_worktree_diff(
        repo,
        worktree_path=wt_gone.worktree_path,
        branch_name=wt_gone.branch_name,
        target_branch="main",
        base_commit=wt_gone.base_commit,
        stored_diff="diff --git a/a.py b/a.py\n@@ -0,0 +1 @@\n+a = 1\n",
    )
    assert prev_gone["can_merge"] is False
    assert any(w.get("code") == "no_active_worktree" for w in prev_gone["warning_codes"])
    with pytest.raises(WorktreeError, match="ya no existe"):
        merge_agent_branch(
            repo,
            branch_name=wt_gone.branch_name,
            target_branch="main",
            worktree_path=wt_gone.worktree_path,
            base_commit=wt_gone.base_commit,
        )
    db = HubDB(tmp_path / "r6.db")
    proj = db.upsert_project(str(repo), name="repo_r6_all")
    db.create_run(
        {
            "id": "run_gone01",
            "project_id": proj["id"],
            "root_run_id": "run_gone01",
            "provider": "agy",
            "task_title": "Gone wt",
            "prompt": "work",
            "status": "done",
            "isolation": "worktree",
            "branch_name": wt_gone.branch_name,
            "base_branch": "main",
            "base_commit": wt_gone.base_commit,
            "worktree_path": str(wt_gone.worktree_path),
        }
    )
    with pytest.raises(ValueError, match="ya no existe"):
        db.validate_run_mergeable("run_gone01")
    discard_worktree(repo, wt_gone.worktree_path, wt_gone.branch_name)

    # R6-009: Deleted target branch produces can_merge=False + missing_target_branch warning!
    subprocess.run(["git", "checkout", "-b", "feature/temp-del"], cwd=repo, check=True, capture_output=True)
    wt_del_t = create_worktree(repo, run_id="run_delt01", role_name="backend")
    (wt_del_t.worktree_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "checkout", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "branch", "-D", "feature/temp-del"], cwd=repo, check=True, capture_output=True)
    prev_delt = preview_worktree_diff(
        repo,
        worktree_path=wt_del_t.worktree_path,
        branch_name=wt_del_t.branch_name,
        target_branch="feature/temp-del",
        base_commit=wt_del_t.base_commit,
    )
    assert prev_delt["can_merge"] is False
    assert any(w.get("code") == "missing_target_branch" for w in prev_delt["warning_codes"])
    discard_worktree(repo, wt_del_t.worktree_path, wt_del_t.branch_name)

    # R6-005 & R6-006: Failing `--name-status` in manifest capture aborts merge cleanly BEFORE mutating main!
    wt_mf = create_worktree(repo, run_id="run_mf01", role_name="backend")
    (wt_mf.worktree_path / "mf.py").write_text("mf = 1\n", encoding="utf-8")
    real_git = wt_mod._git

    def _git_fail_name_status(args, cwd, **kw):
        if len(args) >= 2 and args[0] == "diff" and "--name-status" in args:
            return subprocess.CompletedProcess(args, 128, "", "simulated name-status failure")
        return real_git(args, cwd, **kw)

    monkeypatch.setattr(wt_mod, "_git", _git_fail_name_status)
    with pytest.raises(WorktreeError, match="estados de archivo"):
        merge_agent_branch(
            repo,
            branch_name=wt_mf.branch_name,
            target_branch="main",
            worktree_path=wt_mf.worktree_path,
            base_commit=wt_mf.base_commit,
            cleanup=True,
        )
    monkeypatch.setattr(wt_mod, "_git", real_git)
    assert not (repo / "mf.py").exists()
    assert wt_mf.worktree_path.exists()

    # R6-007: Signing failure leaving MERGE_HEAD completes cleanly via `commit --no-verify --no-edit`!
    sim_sign_failed = {"done": False}

    def _git_sim_signing_failure(args, cwd, **kw):
        if not sim_sign_failed["done"] and args[:1] == ["merge"] and "--no-ff" in args:
            sim_sign_failed["done"] = True
            # Stage merge with --no-commit so MERGE_HEAD is created, then return a GPG signing failure!
            no_commit_args = [a for a in args if a != "--commit"]
            no_commit_args.insert(1, "--no-commit")
            real_git(no_commit_args, cwd, **kw)
            return subprocess.CompletedProcess(args, 128, "", "error: gpg failed to sign the data\nfatal: failed to write commit object")
        return real_git(args, cwd, **kw)

    monkeypatch.setattr(wt_mod, "_git", _git_sim_signing_failure)
    res_sign = merge_agent_branch(
        repo,
        branch_name=wt_mf.branch_name,
        target_branch="main",
        worktree_path=wt_mf.worktree_path,
        base_commit=wt_mf.base_commit,
        run_id="run_mf01",
        cleanup=True,
    )
    monkeypatch.setattr(wt_mod, "_git", real_git)
    assert res_sign["status"] == "merged"
    assert (repo / "mf.py").exists()

    # R6-008: Inplace startup transition waits for `repo_git_lock` instead of racing with an active merge!
    class _FastInplaceDriver(BaseDriver):
        provider_id = "fake_inplace"
        supports_resume = False
        supports_readonly = True

        def build_command(self, spec: RunSpec) -> list[str]:
            return [sys.executable, "-c", "print('ok')"]

        def parse_line(self, line: str) -> list[ParsedEvent]:
            return []

    monkeypatch.setattr("kadvora_pm.runner.get_driver", lambda _pid, **_kw: _FastInplaceDriver())
    monkeypatch.setattr("kadvora_pm.runner.detect_providers", lambda **_kw: [])
    monkeypatch.setattr(
        "kadvora_pm.runner.load_roster",
        lambda: {
            "guardrails": {"max_depth": 4, "max_runs_per_tree": 10},
            "providers": {"fake_inplace": {"kind": "cli", "default_model": "m1", "billing": "subscription"}},
        },
    )
    prep_inp = prepare_delegation(
        DelegateRequest(
            provider="fake_inplace",
            task_title="Inplace lock test",
            prompt="edit",
            project_path=str(repo),
            isolation="inplace",
        ),
        db=db,
    )
    lock_acquired = threading.Event()
    release_lock = threading.Event()
    observed_while_locked: dict[str, str] = {}

    def _hold_merge_lock() -> None:
        with repo_git_lock(repo):
            lock_acquired.set()
            release_lock.wait(timeout=5.0)
            cur = db.get_run(prep_inp.run_id)
            observed_while_locked["status"] = str(cur["status"]) if cur else ""

    holder = threading.Thread(target=_hold_merge_lock)
    holder.start()
    assert lock_acquired.wait(timeout=3.0)

    inplace_done = threading.Event()
    inplace_result: dict[str, object] = {}

    def _run_inplace() -> None:
        inplace_result["run"] = asyncio.run(run_prepared_delegation(prep_inp, db=db))
        inplace_done.set()

    runner_t = threading.Thread(target=_run_inplace)
    runner_t.start()
    # Give runner thread a brief moment to reach the lock barrier; it MUST NOT enter `running` while lock is held!
    assert not inplace_done.wait(timeout=0.35)
    release_lock.set()
    holder.join(timeout=5.0)
    runner_t.join(timeout=5.0)
    assert observed_while_locked["status"] in {"queued", "starting"}
    assert inplace_done.is_set()
    assert inplace_result["run"]["status"] == "done"







