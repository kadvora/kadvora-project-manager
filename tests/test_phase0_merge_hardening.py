"""Fase 0 backend hardening tests: committed secret blocking, hook/env isolation, backup ref uniqueness & pruning,
post-merge cleanup, lock serialization, and Director unmerged-worktree notification.
"""

from __future__ import annotations

import asyncio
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
from kadvora_pm.drivers.base import BaseDriver, ParsedEvent, RunSpec
from kadvora_pm.runner import (
    DelegateRequest,
    merge_run_with_lock,
    prepare_delegation,
    run_prepared_delegation,
)
from kadvora_pm.worktree import (
    WorktreeError,
    _is_sensitive_path,
    _parse_unified_diff_files,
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



