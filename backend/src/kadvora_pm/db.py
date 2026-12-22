"""SQLite persistence (WAL mode) for projects, runs, events, comms, lessons, and usage analytics."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .config import get_db_path
from .security import resolve_project_root


class MergeValidationError(ValueError):
    """Structured merge-gate validation error carrying a localizable code + params alongside Spanish fallback text."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL UNIQUE,
    icon TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '',
    autonomy_profile TEXT NOT NULL DEFAULT 'project_autonomous',
    auto_retry_on_recoverable_failure INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    root_run_id TEXT NOT NULL,
    parent_run_id TEXT,
    depth INTEGER NOT NULL DEFAULT 0,
    call_chain TEXT NOT NULL DEFAULT '',
    caller_label TEXT NOT NULL DEFAULT 'User',
    role_name TEXT NOT NULL DEFAULT 'worker',
    provider TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    effort TEXT NOT NULL DEFAULT 'medium',
    mode TEXT NOT NULL DEFAULT 'accept-edits',
    isolation TEXT NOT NULL DEFAULT 'readonly',
    billing_type TEXT NOT NULL DEFAULT 'subscription',
    provider_session_id TEXT,
    task_title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    command_preview TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    base_branch TEXT,
    base_commit TEXT,
    worktree_path TEXT,
    working_subdir TEXT,
    branch_name TEXT,
    pid INTEGER,
    pid_starttime TEXT,
    exit_code INTEGER,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cached_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    estimated_equivalent_usd REAL NOT NULL DEFAULT 0.0,
    cost_source TEXT NOT NULL DEFAULT 'unknown',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    execution_started_at TEXT,
    finished_at TEXT,
    summary TEXT NOT NULL DEFAULT '',
    git_diff_stat TEXT NOT NULL DEFAULT '',
    git_diff TEXT NOT NULL DEFAULT '',
    git_diff_manifest TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    kanban_column TEXT,
    archived_from_office INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT '',
    max_budget_usd REAL,
    origin TEXT NOT NULL DEFAULT 'delegated',
    autonomy_profile TEXT NOT NULL DEFAULT 'project_autonomous',
    supersedes_run_id TEXT,
    superseded_by_run_id TEXT,
    resolution_status TEXT,
    resolution_note TEXT NOT NULL DEFAULT '',
    auto_postmortem_done INTEGER NOT NULL DEFAULT 0,
    auto_triage_json TEXT NOT NULL DEFAULT '',
    retry_count INTEGER NOT NULL DEFAULT 0,
    resumed_from_run_id TEXT,
    merged_at TEXT,
    last_activity_at TEXT NOT NULL DEFAULT '',
    owner_pid INTEGER,
    owner_starttime TEXT,
    pricing_snapshot_json TEXT NOT NULL DEFAULT '',
    effective_effort TEXT NOT NULL DEFAULT '',
    task_tier TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_runs_project ON runs(project_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_root ON runs(root_run_id, started_at ASC);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);
CREATE INDEX IF NOT EXISTS idx_runs_provider ON runs(provider);

CREATE TABLE IF NOT EXISTS run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(run_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_events_run ON run_events(run_id, seq ASC);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    root_run_id TEXT NOT NULL,
    project_id TEXT,
    from_run_id TEXT,
    from_label TEXT NOT NULL,
    to_target TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'note',
    body TEXT NOT NULL,
    read_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_root ON messages(root_run_id, created_at ASC);

CREATE TABLE IF NOT EXISTS board_entries (
    root_run_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_by_run_id TEXT,
    updated_by_label TEXT NOT NULL DEFAULT 'Director',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (root_run_id, key)
);

CREATE TABLE IF NOT EXISTS lessons (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    run_id TEXT REFERENCES runs(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    root_cause TEXT NOT NULL,
    rule_snippet TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'project',
    applied_to_agents_md INTEGER NOT NULL DEFAULT 0,
    applied_global INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lessons_project ON lessons(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS kanban_columns (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    subtitle TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT 'indigo',
    position INTEGER NOT NULL DEFAULT 35,
    is_system INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT 'System',
    created_at TEXT NOT NULL,
    UNIQUE(project_id, slug)
);

CREATE INDEX IF NOT EXISTS idx_kanban_project ON kanban_columns(project_id, position ASC);

CREATE TABLE IF NOT EXISTS mission_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'general',
    default_budget_usd REAL,
    steps_json TEXT NOT NULL DEFAULT '[]',
    kanban_columns_json TEXT NOT NULL DEFAULT '[]',
    board_agreements_json TEXT NOT NULL DEFAULT '[]',
    is_builtin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hub_meta (
    key TEXT PRIMARY KEY,
    int_val INTEGER NOT NULL DEFAULT 0,
    text_val TEXT NOT NULL DEFAULT ''
);
INSERT OR IGNORE INTO hub_meta (key, int_val, text_val) VALUES ('revision', 1, '');
INSERT OR IGNORE INTO hub_meta (key, int_val, text_val) VALUES ('db_epoch', 0, lower(hex(randomblob(8))));
"""

BUILTIN_MISSION_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "tpl_fullstack_feature",
        "name": "Full-Stack Feature Pipeline",
        "description": "Architect pins the shared contract on the board → Backend and Frontend build in parallel in isolated worktrees → QA validates tests → Security audits before merge.",
        "category": "feature",
        "default_budget_usd": 3.0,
        "kanban_columns": [
            {"title": "QA Review", "subtitle": "Tests & verification", "color": "cyan"},
            {"title": "Security", "subtitle": "Pre-merge audit", "color": "rose"},
        ],
        "board_agreements": [
            {
                "key": "pipeline_policy",
                "value": "Always work in isolated agents/* branches. Publish contracts before implementing and verify tests before closing.",
            }
        ],
        "steps": [
            {
                "role_name": "architect",
                "provider": "agy",
                "model": "",
                "isolation": "readonly",
                "parallel_group": 1,
                "task_title": "Design & contract: {{goal}}",
                "prompt_template": "Analyze the project to implement: {{goal}}. Design the architecture, identify the exact files to change, and publish the data/API contract on the shared mission board.",
            },
            {
                "role_name": "backend",
                "provider": "agy",
                "model": "",
                "isolation": "worktree",
                "parallel_group": 2,
                "task_title": "Backend: {{goal}}",
                "prompt_template": "Implement the backend/API layer for: {{goal}} following the shared board agreements. Add unit tests and verify lint/pytest.",
            },
            {
                "role_name": "frontend",
                "provider": "agy",
                "model": "",
                "isolation": "worktree",
                "parallel_group": 2,
                "task_title": "Frontend: {{goal}}",
                "prompt_template": "Implement the frontend UI for: {{goal}} following the published contract. Run typecheck and build with zero errors.",
            },
            {
                "role_name": "qa",
                "provider": "agy",
                "model": "",
                "isolation": "readonly",
                "parallel_group": 3,
                "task_title": "QA & regression: {{goal}}",
                "prompt_template": "Review the scope of {{goal}}, uncover edge cases, verify the test suite, and write the quality verdict for merge.",
            },
            {
                "role_name": "security",
                "provider": "agy",
                "model": "",
                "isolation": "readonly",
                "parallel_group": 3,
                "task_title": "Security audit: {{goal}}",
                "prompt_template": "Audit security risks in read-only mode (OWASP, authentication, input validation, and secrets) for: {{goal}}.",
            },
        ],
    },
    {
        "id": "tpl_security_qa_audit",
        "name": "Cross-Audit (Security + QA)",
        "description": "Two read-only specialists in parallel: Security audits vulnerabilities and secrets while QA reviews test coverage, performance, and technical debt.",
        "category": "audit",
        "default_budget_usd": 1.5,
        "kanban_columns": [
            {"title": "Findings", "subtitle": "Prioritize fixes", "color": "amber"},
        ],
        "board_agreements": [],
        "steps": [
            {
                "role_name": "security",
                "provider": "agy",
                "model": "",
                "isolation": "readonly",
                "parallel_group": 1,
                "task_title": "Security audit: {{goal}}",
                "prompt_template": "Perform a read-only security audit focused on: {{goal}}. Prioritize findings (Critical/High/Medium) with exact file and line references.",
            },
            {
                "role_name": "qa",
                "provider": "opencode",
                "model": "",
                "isolation": "readonly",
                "parallel_group": 1,
                "task_title": "QA & performance audit: {{goal}}",
                "prompt_template": "Review test coverage, race conditions, performance, and technical debt in read-only mode around: {{goal}}.",
            },
        ],
    },
    {
        "id": "tpl_bugfix_regression",
        "name": "Quick Bugfix + Regression Test",
        "description": "A developer diagnoses and fixes the issue in an isolated worktree, followed by QA verifying that the bug cannot regress.",
        "category": "bugfix",
        "default_budget_usd": 1.0,
        "kanban_columns": [],
        "board_agreements": [],
        "steps": [
            {
                "role_name": "backend",
                "provider": "agy",
                "model": "",
                "isolation": "worktree",
                "parallel_group": 1,
                "task_title": "Fix bug: {{goal}}",
                "prompt_template": "Diagnose the root cause of: {{goal}}. Apply a minimal, safe fix with a regression test in your worktree.",
            },
            {
                "role_name": "qa",
                "provider": "agy",
                "model": "",
                "isolation": "readonly",
                "parallel_group": 2,
                "task_title": "Verify fix: {{goal}}",
                "prompt_template": "Verify that the fix for '{{goal}}' covers edge cases and introduces no regressions.",
            },
        ],
    },
]

DEFAULT_KANBAN_COLUMNS: list[dict[str, Any]] = [
    {
        "slug": "queued",
        "title": "Queued / Plan",
        "subtitle": "Waiting for turn",
        "color": "slate",
        "position": 10,
        "is_system": 1,
    },
    {
        "slug": "running",
        "title": "Working",
        "subtitle": "Running now",
        "color": "sky",
        "position": 20,
        "is_system": 1,
    },
    {
        "slug": "attention",
        "title": "Attention / Review",
        "subtitle": "Needs Post-Mortem",
        "color": "rose",
        "position": 30,
        "is_system": 1,
    },
    {
        "slug": "done",
        "title": "Done",
        "subtitle": "Ready to review / Merge",
        "color": "emerald",
        "position": 40,
        "is_system": 1,
    },
]

ALLOWED_KANBAN_COLORS = {"slate", "sky", "indigo", "violet", "amber", "orange", "rose", "emerald", "cyan"}
ALLOWED_PROJECT_COLORS = ALLOWED_KANBAN_COLORS
ALLOWED_PROJECT_ICONS = {
    "folder-kanban",
    "globe",
    "shopping-cart",
    "bar-chart-3",
    "cpu",
    "terminal",
    "database",
    "shield",
    "rocket",
    "smartphone",
    "bot",
    "boxes",
    "sparkles",
    "wrench",
    "cloud",
    "credit-card",
    "gamepad-2",
    "building-2",
}
ALLOWED_AUTONOMY_PROFILES = {"supervised", "project_autonomous", "full_auto"}
ALLOWED_RUN_ORIGINS = {"delegated", "director", "subagent"}
ALLOWED_RESOLUTION_STATUSES = {"superseded", "retried", "dismissed"}
FINAL_RESOLUTION_STATUSES = {"superseded", "dismissed"}
ACTIVE_RUN_STATUSES = ("queued", "starting", "running")
ACTIVE_RUN_STATUSES_SET = frozenset(ACTIVE_RUN_STATUSES)
EXECUTIVE_ROLE_NAMES = {"director", "orchestrator", "pm", "lead", "manager"}


class AdmissionConflictError(ValueError):
    """Raised when atomic `BEGIN IMMEDIATE` run admission detects a guardrail/duplicate/resume conflict."""


def normalize_task_title_for_matching(title: str) -> str:
    """Normalize a task title for conservative duplicate/retry matching."""
    clean = (title or "").strip().lower()
    # Strip common retry/continuation prefixes repeatedly
    while True:
        updated = re.sub(
            r"^(reintento|retry|continuaci[oó]n|follow-?up|re-?lanzamiento|relaunch)\s*[:\-–—]\s*",
            "",
            clean,
            flags=re.IGNORECASE,
        ).strip()
        if updated == clean:
            break
        clean = updated
    clean = re.sub(r"\s+", " ", clean)
    return clean


def infer_specialist_role(task_title: str, prompt: str = "") -> str:
    """Infer a concrete department role (never 'director') from task title/prompt text."""
    for candidate in (task_title or "", prompt or ""):
        text = candidate.strip().lower()
        if not text:
            continue
        if re.search(
            r"\b(owasp|vulnerab\w*|pentest|soc|hardening|secretos|xss|ssrf|csrf|sqli|cve-\d+|cwe-\d+|security|seguridad|ed25519|authz|rbac)\b",
            text,
        ):
            return "security"
        if re.search(
            r"\b(playwright|e2e|qa|pytest|vitest|phpunit|phpstan|cypress|unit\s+tests?|integration\s+tests?|smoke\s+tests?|coverage|regression|lint|typecheck|pre-release)\b",
            text,
        ):
            return "qa"
        if re.search(
            r"\b(frontend|ui|ux|wcag|contrast|css|tailwind|react|vite|dashboard|adminhtml|component\w*|layout|visual|tooltip|modal|drawer|responsive|filters?|live\s+search)\b",
            text,
        ):
            return "frontend"
        if re.search(
            r"\b(docker|compose|infra\w*|devops|ci/cd|github\s+actions|workflow|bootstrap|setup|mariadb|postgres\w*|opensearch|valkey|redis|nginx|deploy\w*|systemd|traefik|kubernetes|k8s)\b",
            text,
        ):
            return "infra"
        if re.search(
            r"\b(backend|api|endpoint|graphql|rest|schema|migration|database|sqlite|sql|cron\w*|config\.xml|source_model|php|python|fastapi|service|notifier|webhook|queue|parser|feed)\b",
            text,
        ):
            return "backend"
    return "worker"


def _slugify_column(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text.strip()).encode("ascii", "ignore").decode("ascii")
    raw = re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_")
    return raw[:36] or short_id("col_")


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def short_id(prefix: str = "") -> str:
    token = uuid.uuid4().hex[:10]
    return f"{prefix}{token}" if prefix else token


_RUN_LIGHT_SELECT = """
    r.id, r.project_id, r.root_run_id, r.parent_run_id, r.depth, r.call_chain,
    r.caller_label, r.role_name, r.provider, r.model, r.effort, r.mode,
    r.isolation, r.billing_type, r.provider_session_id, r.task_title,
    SUBSTR(r.prompt, 1, 300) AS prompt,
    r.command_preview, r.status, r.base_branch, r.base_commit,
    r.worktree_path, r.branch_name, r.pid, r.pid_starttime, r.exit_code,
    r.input_tokens, r.output_tokens, r.cached_tokens,
    r.cost_usd, r.estimated_equivalent_usd, r.cost_source,
    r.duration_ms, r.started_at, r.execution_started_at, r.finished_at,
    SUBSTR(r.summary, 1, 600) AS summary,
    r.git_diff_stat, '' AS git_diff, r.error_message,
    r.kanban_column, r.archived_from_office, r.updated_at, r.max_budget_usd,
    r.origin, r.autonomy_profile, r.supersedes_run_id, r.superseded_by_run_id,
    r.resolution_status, r.resolution_note, r.auto_postmortem_done,
    r.auto_triage_json, r.retry_count, r.resumed_from_run_id,
    r.merged_at, r.last_activity_at, r.owner_pid, r.owner_starttime,
    p.name AS project_name, p.root_path AS project_root_path
"""


class HubDB:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._mutation_seq = 0
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a hardened SQLite connection.

        WAL mode is enabled once in `init_schema()` (avoiding per-connection write-lock churn).
        `busy_timeout=15000` + `synchronous=NORMAL` support concurrent multi-worker telemetry writes
        safely across process crashes (durability trade-off applies only to abrupt OS power loss).
        """
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _bump_revision(self, conn: sqlite3.Connection) -> None:
        """Atomically advance the persistent cross-process monotonic Hub revision inside `conn`."""
        conn.execute(
            """
            INSERT INTO hub_meta (key, int_val, text_val) VALUES ('revision', 1, '')
            ON CONFLICT(key) DO UPDATE SET int_val = int_val + 1
            """
        )
        self._mutation_seq += 1

    def get_hub_revision(self) -> int:
        """Return the current cross-process monotonic Hub revision."""
        with self.connect() as conn:
            return self._read_revision(conn)

    def get_db_id(self) -> str:
        """Return a stable 16-hex fingerprint of this SQLite database file path (prevents cross-DB dispatch leaks)."""
        return hashlib.sha256(str(self.db_path.resolve()).encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _read_revision(conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT int_val FROM hub_meta WHERE key = 'revision'").fetchone()
        return int(row["int_val"]) if row else 1

    @staticmethod
    def _read_db_epoch(conn: sqlite3.Connection) -> str:
        row = conn.execute("SELECT text_val FROM hub_meta WHERE key = 'db_epoch'").fetchone()
        return str(row["text_val"]) if row and row["text_val"] else ""

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA_SQL)
            conn.execute(
                "INSERT OR IGNORE INTO hub_meta (key, int_val, text_val) VALUES ('revision', 1, '')"
            )
            conn.execute(
                "INSERT OR IGNORE INTO hub_meta (key, int_val, text_val) VALUES ('db_epoch', 0, lower(hex(randomblob(8))))"
            )
            # Idempotent lightweight migrations for existing hub.db databases
            proj_cols = {row["name"] for row in conn.execute("PRAGMA table_info(projects)").fetchall()}
            if "icon" not in proj_cols:
                conn.execute("ALTER TABLE projects ADD COLUMN icon TEXT NOT NULL DEFAULT ''")
            if "color" not in proj_cols:
                conn.execute("ALTER TABLE projects ADD COLUMN color TEXT NOT NULL DEFAULT ''")
            if "autonomy_profile" not in proj_cols:
                conn.execute(
                    "ALTER TABLE projects ADD COLUMN autonomy_profile TEXT NOT NULL DEFAULT 'project_autonomous'"
                )
            if "auto_retry_on_recoverable_failure" not in proj_cols:
                conn.execute(
                    "ALTER TABLE projects ADD COLUMN auto_retry_on_recoverable_failure INTEGER NOT NULL DEFAULT 0"
                )
            run_cols = {row["name"] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
            if "working_subdir" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN working_subdir TEXT")
            if "kanban_column" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN kanban_column TEXT")
            if "archived_from_office" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN archived_from_office INTEGER NOT NULL DEFAULT 0")
            if "pid_starttime" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN pid_starttime TEXT")
            if "updated_at" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''")
                conn.execute("UPDATE runs SET updated_at = COALESCE(finished_at, started_at) WHERE updated_at = ''")
            if "max_budget_usd" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN max_budget_usd REAL")
            if "origin" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN origin TEXT NOT NULL DEFAULT 'delegated'")
            if "autonomy_profile" not in run_cols:
                conn.execute(
                    "ALTER TABLE runs ADD COLUMN autonomy_profile TEXT NOT NULL DEFAULT 'project_autonomous'"
                )
            if "supersedes_run_id" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN supersedes_run_id TEXT")
            if "superseded_by_run_id" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN superseded_by_run_id TEXT")
            if "resolution_status" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN resolution_status TEXT")
            if "resolution_note" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN resolution_note TEXT NOT NULL DEFAULT ''")
            if "auto_postmortem_done" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN auto_postmortem_done INTEGER NOT NULL DEFAULT 0")
            if "auto_triage_json" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN auto_triage_json TEXT NOT NULL DEFAULT ''")
            if "retry_count" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0")
            if "resumed_from_run_id" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN resumed_from_run_id TEXT")
            if "merged_at" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN merged_at TEXT")
            if "last_activity_at" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN last_activity_at TEXT NOT NULL DEFAULT ''")
                conn.execute("UPDATE runs SET last_activity_at = COALESCE(updated_at, started_at) WHERE last_activity_at = ''")
            if "owner_pid" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN owner_pid INTEGER")
            if "owner_starttime" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN owner_starttime TEXT")
            if "execution_started_at" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN execution_started_at TEXT")
            if "git_diff_manifest" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN git_diff_manifest TEXT NOT NULL DEFAULT ''")
            if "pricing_snapshot_json" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN pricing_snapshot_json TEXT NOT NULL DEFAULT ''")
            if "effective_effort" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN effective_effort TEXT NOT NULL DEFAULT ''")
            if "task_tier" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN task_tier TEXT NOT NULL DEFAULT ''")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_updated ON runs(updated_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_supersedes ON runs(supersedes_run_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_resolution ON runs(resolution_status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_worktree ON runs(worktree_path)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_session ON runs(provider_session_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_billing_started ON runs(billing_type, started_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_resumed_from ON runs(resumed_from_run_id)")
            # Migrate legacy failed/killed runs that were previously parked in `done` before `resolve_failed_run` existed
            conn.execute(
                """
                UPDATE runs
                SET resolution_status = 'superseded',
                    resolution_note = CASE
                        WHEN resolution_note = '' THEN 'Migrated from legacy done column (previously closed failure).'
                        ELSE resolution_note
                    END,
                    kanban_column = NULL,
                    updated_at = ?
                WHERE status IN ('failed', 'killed')
                  AND kanban_column = 'done'
                  AND resolution_status IS NULL
                """,
                (utc_now(),),
            )
            msg_cols = {row["name"] for row in conn.execute("PRAGMA table_info(messages)").fetchall()}
            if "project_id" not in msg_cols:
                conn.execute("ALTER TABLE messages ADD COLUMN project_id TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_project ON messages(project_id, created_at DESC)")
            lesson_cols = {row["name"] for row in conn.execute("PRAGMA table_info(lessons)").fetchall()}
            if "scope" not in lesson_cols:
                conn.execute("ALTER TABLE lessons ADD COLUMN scope TEXT NOT NULL DEFAULT 'project'")
            if "applied_global" not in lesson_cols:
                conn.execute("ALTER TABLE lessons ADD COLUMN applied_global INTEGER NOT NULL DEFAULT 0")
            # Seed system Kanban columns & built-in team pipeline templates once at startup
            now = utc_now()
            for p in conn.execute("SELECT id FROM projects").fetchall():
                self._seed_default_kanban_columns(conn, p["id"], now)
            for tpl in BUILTIN_MISSION_TEMPLATES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO mission_templates
                    (id, name, description, category, default_budget_usd, steps_json, kanban_columns_json, board_agreements_json, is_builtin, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        tpl["id"],
                        tpl["name"],
                        tpl["description"],
                        tpl["category"],
                        tpl["default_budget_usd"],
                        json.dumps(tpl["steps"], ensure_ascii=False),
                        json.dumps(tpl["kanban_columns"], ensure_ascii=False),
                        json.dumps(tpl["board_agreements"], ensure_ascii=False),
                        now,
                    ),
                )
            self._init_lessons_fts(conn)
            proj_count_row = conn.execute("SELECT COUNT(*) FROM projects").fetchone()
            proj_count = int(proj_count_row[0]) if proj_count_row else 0
            has_worktree_marker = conn.execute(
                "SELECT 1 FROM projects WHERE root_path LIKE '%/.pm-worktrees/%' LIMIT 1"
            ).fetchone()
        if proj_count >= 2 or has_worktree_marker:
            self.reconcile_worktree_projects()

    def _init_lessons_fts(self, conn: sqlite3.Connection) -> None:
        """Initialize idempotent SQLite FTS5 index & sync triggers on `lessons` (with safe fallback)."""
        self._fts5_available = False
        try:
            conn.executescript(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS lessons_fts USING fts5(
                    lesson_id UNINDEXED,
                    title,
                    root_cause,
                    rule_snippet,
                    tokenize='unicode61 remove_diacritics 2'
                );

                CREATE TRIGGER IF NOT EXISTS trg_lessons_ai AFTER INSERT ON lessons BEGIN
                    INSERT INTO lessons_fts(lesson_id, title, root_cause, rule_snippet)
                    VALUES (new.id, new.title, new.root_cause, new.rule_snippet);
                END;

                CREATE TRIGGER IF NOT EXISTS trg_lessons_ad AFTER DELETE ON lessons BEGIN
                    DELETE FROM lessons_fts WHERE lesson_id = old.id;
                END;

                CREATE TRIGGER IF NOT EXISTS trg_lessons_au AFTER UPDATE ON lessons BEGIN
                    DELETE FROM lessons_fts WHERE lesson_id = old.id;
                    INSERT INTO lessons_fts(lesson_id, title, root_cause, rule_snippet)
                    VALUES (new.id, new.title, new.root_cause, new.rule_snippet);
                END;
                """
            )
            conn.execute(
                """
                INSERT INTO lessons_fts(lesson_id, title, root_cause, rule_snippet)
                SELECT l.id, l.title, l.root_cause, l.rule_snippet
                FROM lessons l
                WHERE NOT EXISTS (
                    SELECT 1 FROM lessons_fts f WHERE f.lesson_id = l.id
                )
                """
            )
            self._fts5_available = True
        except sqlite3.OperationalError:
            self._fts5_available = False

    # --- Projects ---

    @staticmethod
    def _hydrate_project(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        d = dict(row)
        d["icon"] = str(d.get("icon") or "")
        d["color"] = str(d.get("color") or "")
        d["auto_retry_on_recoverable_failure"] = bool(d.get("auto_retry_on_recoverable_failure", 0))
        return d

    @staticmethod
    def _hydrate_run(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        d = dict(row)
        d["archived_from_office"] = bool(d.get("archived_from_office", 0))
        d["auto_postmortem_done"] = bool(d.get("auto_postmortem_done", 0))
        d["retry_count"] = int(d.get("retry_count") or 0)
        d["resolution_note"] = str(d.get("resolution_note") or "")
        raw_triage = d.pop("auto_triage_json", "") or ""
        if isinstance(raw_triage, str) and raw_triage.strip():
            try:
                parsed = json.loads(raw_triage)
                d["auto_triage"] = parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                d["auto_triage"] = None
        else:
            d.setdefault("auto_triage", None)
        d.setdefault("execution_started_at", None)
        queued_ms = 0
        started_raw = d.get("started_at")
        exec_started_raw = d.get("execution_started_at")
        if isinstance(started_raw, str) and started_raw and isinstance(exec_started_raw, str) and exec_started_raw:
            try:
                dt_start = datetime.fromisoformat(started_raw)
                dt_exec = datetime.fromisoformat(exec_started_raw)
                queued_ms = max(0, int((dt_exec - dt_start).total_seconds() * 1000))
            except ValueError:
                queued_ms = 0
        d["queued_duration_ms"] = queued_ms
        return d

    def find_project_by_path(self, root_path: str | Path) -> dict[str, Any] | None:
        """Read-only lookup of a registered project by path (never inserts or mutates `projects`)."""
        resolved = str(resolve_project_root(Path(root_path)))
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE root_path = ?",
                (resolved,),
            ).fetchone()
        return self._hydrate_project(row) if row else None

    def upsert_project(self, root_path: str | Path, name: str | None = None) -> dict[str, Any]:
        resolved = str(resolve_project_root(Path(root_path)))
        proj_name = name or Path(resolved).name or resolved
        now = utc_now()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM projects WHERE root_path = ?",
                (resolved,),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE projects SET last_seen_at = ?, name = COALESCE(?, name) WHERE id = ?",
                    (now, name, row["id"]),
                )
                self._bump_revision(conn)
                updated = conn.execute(
                    "SELECT * FROM projects WHERE id = ?",
                    (row["id"],),
                ).fetchone()
                return self._hydrate_project(updated)
            pid = short_id("prj_")
            conn.execute(
                """
                INSERT INTO projects
                (id, name, root_path, autonomy_profile, auto_retry_on_recoverable_failure, created_at, last_seen_at)
                VALUES (?, ?, ?, 'project_autonomous', 0, ?, ?)
                """,
                (pid, proj_name, resolved, now, now),
            )
            self._seed_default_kanban_columns(conn, pid, now)
            self._bump_revision(conn)
            return {
                "id": pid,
                "name": proj_name,
                "root_path": resolved,
                "icon": "",
                "color": "",
                "autonomy_profile": "project_autonomous",
                "auto_retry_on_recoverable_failure": False,
                "created_at": now,
                "last_seen_at": now,
            }

    def merge_project_into(self, source_project_id: str, target_project_id: str) -> dict[str, Any]:
        """Atomically reassign all runs, messages, lessons, and custom Kanban columns from `source` into `target` and delete `source`."""
        if source_project_id == target_project_id:
            raise ValueError("Source and target project IDs must differ.")
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            src = conn.execute("SELECT * FROM projects WHERE id = ?", (source_project_id,)).fetchone()
            tgt = conn.execute("SELECT * FROM projects WHERE id = ?", (target_project_id,)).fetchone()
            if not src:
                raise KeyError(f"Source project not found: {source_project_id}")
            if not tgt:
                raise KeyError(f"Target project not found: {target_project_id}")

            src_root = Path(src["root_path"])
            tgt_root = Path(tgt["root_path"])
            autonomy_rank = {"supervised": 0, "project_autonomous": 1, "full_auto": 2}
            src_autonomy = str(src["autonomy_profile"] or "project_autonomous").strip().lower()
            tgt_autonomy = str(tgt["autonomy_profile"] or "project_autonomous").strip().lower()
            src_rank = autonomy_rank.get(src_autonomy, 1)
            tgt_rank = autonomy_rank.get(tgt_autonomy, 1)

            # Never allow project consolidation to escalate execution permissions (e.g. supervised -> full_auto)
            conn.execute(
                """
                UPDATE runs
                SET autonomy_profile = ?
                WHERE project_id = ?
                  AND (autonomy_profile IS NULL OR autonomy_profile = '')
                """,
                (src_autonomy, source_project_id),
            )
            if src_rank < tgt_rank:
                conn.execute(
                    "UPDATE projects SET autonomy_profile = ? WHERE id = ?",
                    (src_autonomy, target_project_id),
                )

            if src["root_path"] != tgt["root_path"]:
                delegated_rows = conn.execute(
                    """
                    SELECT id, working_subdir
                    FROM runs
                    WHERE project_id = ?
                      AND isolation != 'worktree'
                      AND origin = 'delegated'
                    """,
                    (source_project_id,),
                ).fetchall()
                for drow in delegated_rows:
                    existing_sub = str(drow["working_subdir"] or "").strip()
                    orig_abs = (
                        Path(existing_sub)
                        if existing_sub and Path(existing_sub).is_absolute()
                        else (src_root / existing_sub if existing_sub else src_root)
                    )
                    rebased = (
                        str(orig_abs.relative_to(tgt_root))
                        if orig_abs.is_relative_to(tgt_root)
                        else str(orig_abs)
                    )
                    if rebased and rebased != ".":
                        conn.execute(
                            "UPDATE runs SET working_subdir = ? WHERE id = ?",
                            (rebased, drow["id"]),
                        )

            triage_rows = conn.execute(
                "SELECT id, auto_triage_json FROM runs WHERE project_id = ? AND auto_triage_json != ''",
                (source_project_id,),
            ).fetchall()
            for r in triage_rows:
                try:
                    parsed = json.loads(r["auto_triage_json"])
                except (ValueError, TypeError):
                    continue
                if isinstance(parsed, dict):
                    changed = False
                    if parsed.get("project_id") == source_project_id:
                        parsed["project_id"] = target_project_id
                        changed = True
                    if parsed.get("project_name") == src["name"]:
                        parsed["project_name"] = tgt["name"]
                        changed = True
                    if changed:
                        conn.execute(
                            "UPDATE runs SET auto_triage_json = ? WHERE id = ?",
                            (json.dumps(parsed, ensure_ascii=False), r["id"]),
                        )

            moved_runs = conn.execute(
                "UPDATE runs SET project_id = ? WHERE project_id = ?",
                (target_project_id, source_project_id),
            ).rowcount
            moved_messages = conn.execute(
                "UPDATE messages SET project_id = ? WHERE project_id = ?",
                (target_project_id, source_project_id),
            ).rowcount
            moved_lessons = conn.execute(
                "UPDATE lessons SET project_id = ? WHERE project_id = ?",
                (target_project_id, source_project_id),
            ).rowcount
            conn.execute(
                "UPDATE OR IGNORE kanban_columns SET project_id = ? WHERE project_id = ? AND is_system = 0",
                (target_project_id, source_project_id),
            )
            latest_seen = max(str(tgt["last_seen_at"] or ""), str(src["last_seen_at"] or "")) or utc_now()
            conn.execute(
                "UPDATE projects SET last_seen_at = ? WHERE id = ?",
                (latest_seen, target_project_id),
            )
            conn.execute("DELETE FROM projects WHERE id = ?", (source_project_id,))
            self._bump_revision(conn)
            return {
                "source_project_id": source_project_id,
                "target_project_id": target_project_id,
                "moved_runs": moved_runs,
                "moved_messages": moved_messages,
                "moved_lessons": moved_lessons,
            }

    @staticmethod
    def _is_linked_git_worktree_dir(path: Path) -> bool:
        """Return True iff `path` sits inside a linked Git worktree (where `.git` is a regular file, not a `.git/` directory)."""
        cur = path.resolve()
        for candidate in (cur, *cur.parents):
            dot_git = candidate / ".git"
            if dot_git.is_file() and not dot_git.is_symlink():
                return True
            if dot_git.is_dir():
                return False
        return False

    def reconcile_worktree_projects(self) -> list[dict[str, Any]]:
        """Consolidate any legacy projects created from `.pm-worktrees/*` or linked Git worktrees into their primary project."""
        with self.connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY created_at ASC").fetchall()]
            known_worktrees = [
                (str(r["worktree_path"]), str(r["project_id"]))
                for r in conn.execute(
                    "SELECT DISTINCT worktree_path, project_id FROM runs WHERE worktree_path IS NOT NULL AND worktree_path != ''"
                ).fetchall()
            ]
        by_root: dict[str, dict[str, Any]] = {str(r["root_path"]): r for r in rows}
        by_id: dict[str, dict[str, Any]] = {str(r["id"]): r for r in rows}
        merged_results: list[dict[str, Any]] = []

        for row in rows:
            raw_root = str(row["root_path"])
            p_obj = Path(raw_root)
            target: dict[str, Any] | None = None
            if p_obj.is_dir():
                if not self._is_linked_git_worktree_dir(p_obj):
                    # Primary Git repositories (`.git/` dir) and standalone directories are never linked worktrees
                    continue
                resolved = str(resolve_project_root(p_obj))
                if resolved != str(p_obj.resolve()):
                    target = by_root.get(resolved)
                    if target is None and Path(resolved).is_dir():
                        target = self.upsert_project(resolved)
                        by_root[target["root_path"]] = target
                        by_id[target["id"]] = target
                else:
                    continue
            elif not p_obj.exists() and re.search(r"/\.pm-worktrees/run_[A-Za-z0-9_-]+(?:/|$)", raw_root):
                # Deleted worktree directory: require exact root match against historical `runs.worktree_path`
                # so an independent nested repository inside a deleted worktree is never merged into the parent project.
                owner_pid = next(
                    (
                        pid
                        for wt_path, pid in known_worktrees
                        if pid != row["id"] and raw_root == wt_path
                    ),
                    None,
                )
                if owner_pid:
                    target = by_id.get(owner_pid)

            if target is None or target["id"] == row["id"]:
                continue

            try:
                res = self.merge_project_into(row["id"], target["id"])
            except KeyError:
                # Another concurrent CLI/MCP/daemon process already reconciled this ghost project
                by_root.pop(raw_root, None)
                continue
            by_root.pop(raw_root, None)
            merged_results.append(res)
        return merged_results

    def update_project_autonomy(
        self,
        project_id: str,
        autonomy_profile: str,
        *,
        auto_retry_on_recoverable_failure: bool | None = None,
    ) -> dict[str, Any]:
        return self.update_project_policy(
            project_id,
            autonomy_profile=autonomy_profile,
            auto_retry_on_recoverable_failure=auto_retry_on_recoverable_failure,
        )

    def update_project_policy(
        self,
        project_id: str,
        *,
        autonomy_profile: str | None = None,
        auto_retry_on_recoverable_failure: bool | None = None,
    ) -> dict[str, Any]:
        return self.update_project(
            project_id,
            autonomy_profile=autonomy_profile,
            auto_retry_on_recoverable_failure=auto_retry_on_recoverable_failure,
        )

    def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        icon: str | None = None,
        color: str | None = None,
        autonomy_profile: str | None = None,
        auto_retry_on_recoverable_failure: bool | None = None,
    ) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        if name is not None:
            clean_name = name.strip()
            if not clean_name or len(clean_name) > 80:
                raise ValueError("Project name must be between 1 and 80 characters.")
            updates["name"] = clean_name
        if icon is not None:
            clean_icon = icon.strip().lower()
            if clean_icon and clean_icon not in ALLOWED_PROJECT_ICONS:
                raise ValueError(
                    f"Invalid project icon '{icon}'. Use one from the allowed catalog or an empty string for automatic."
                )
            updates["icon"] = clean_icon
        if color is not None:
            clean_color = color.strip().lower()
            if clean_color and clean_color not in ALLOWED_PROJECT_COLORS:
                raise ValueError(
                    f"Invalid project color '{color}'. Use: {', '.join(sorted(ALLOWED_PROJECT_COLORS))} or empty."
                )
            updates["color"] = clean_color
        if autonomy_profile is not None:
            clean = (autonomy_profile or "").strip().lower()
            if clean not in ALLOWED_AUTONOMY_PROFILES:
                raise ValueError(
                    f"Invalid autonomy profile '{autonomy_profile}'. Use: {', '.join(sorted(ALLOWED_AUTONOMY_PROFILES))}."
                )
            updates["autonomy_profile"] = clean
        if auto_retry_on_recoverable_failure is not None:
            updates["auto_retry_on_recoverable_failure"] = 1 if auto_retry_on_recoverable_failure else 0

        with self.connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not row:
                raise KeyError(f"Project not found: {project_id}")
            if updates:
                updates["last_seen_at"] = utc_now()
                assignments = ", ".join(f"{k} = ?" for k in updates)
                conn.execute(
                    f"UPDATE projects SET {assignments} WHERE id = ?",
                    (*updates.values(), project_id),
                )
                self._bump_revision(conn)
            updated = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return self._hydrate_project(updated)

    @staticmethod
    def _seed_default_kanban_columns(conn: sqlite3.Connection, project_id: str, now: str) -> None:
        for col in DEFAULT_KANBAN_COLUMNS:
            conn.execute(
                """
                INSERT OR IGNORE INTO kanban_columns
                (id, project_id, slug, title, subtitle, color, position, is_system, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'System', ?)
                """,
                (
                    short_id("kcol_"),
                    project_id,
                    col["slug"],
                    col["title"],
                    col["subtitle"],
                    col["color"],
                    col["position"],
                    col["is_system"],
                    now,
                ),
            )

    def list_projects(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT p.*,
                       COUNT(r.id) AS total_runs,
                       SUM(CASE WHEN r.status IN ('running', 'starting') THEN 1 ELSE 0 END) AS active_runs,
                       COALESCE(SUM(r.cost_usd), 0.0) AS total_api_cost_usd,
                       COALESCE(SUM(r.estimated_equivalent_usd), 0.0) AS total_equiv_usd
                FROM projects p
                LEFT JOIN runs r ON r.project_id = p.id
                GROUP BY p.id
                ORDER BY p.last_seen_at DESC
                """
            ).fetchall()
            return [self._hydrate_project(r) for r in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return self._hydrate_project(row) if row else None

    # --- Runs ---

    @staticmethod
    def _insert_run_in_conn(
        conn: sqlite3.Connection, fields: dict[str, Any], supersedes_run_id: str | None,
        *, external: bool = False,
    ) -> None:
        """Validate and claim a replacement in the same write transaction as its insertion."""
        run_id = fields["id"]
        project_id = fields["project_id"]
        now = fields["updated_at"]
        target_sup_row = None
        if supersedes_run_id:
            target_sup_row = conn.execute(
                "SELECT * FROM runs WHERE id = ?",
                (supersedes_run_id,),
            ).fetchone()
            if not target_sup_row:
                raise ValueError(f"Run '{supersedes_run_id}' does not exist to supersede.")
            if target_sup_row["project_id"] != project_id:
                raise ValueError(
                    f"Run '{supersedes_run_id}' belongs to another project and cannot be superseded here."
                )
            if (
                external
                and target_sup_row["origin"] == "delegated"
                and target_sup_row["status"] in ACTIVE_RUN_STATUSES_SET
            ):
                raise AdmissionConflictError(
                    "Cannot replace an active delegated run with external activity. "
                    f"Stop it with `pm kill {supersedes_run_id}` or use `pm delegate --supersedes {supersedes_run_id}`."
                )
            if target_sup_row["status"] == "done":
                raise AdmissionConflictError(
                    f"Run '{supersedes_run_id}' already finished in 'done'; no need to supersede it."
                )
            if target_sup_row["resolution_status"] in FINAL_RESOLUTION_STATUSES:
                sub_id = target_sup_row["superseded_by_run_id"]
                hint = f" (substitute: {sub_id})" if sub_id else ""
                raise AdmissionConflictError(
                    f"Run '{supersedes_run_id}' was already closed as '{target_sup_row['resolution_status']}'{hint}."
                )
            existing_sub = target_sup_row["superseded_by_run_id"]
            if existing_sub and existing_sub != run_id:
                es_row = conn.execute("SELECT status FROM runs WHERE id = ?", (existing_sub,)).fetchone()
                if es_row and es_row["status"] in (ACTIVE_RUN_STATUSES_SET | {"done"}):
                    raise AdmissionConflictError(
                        f"Substitute '{existing_sub}' ({es_row['status']}) already exists for '{supersedes_run_id}'."
                    )
            concurrent_sub = conn.execute(
                """
                SELECT id, status FROM runs
                WHERE supersedes_run_id = ?
                  AND id != ?
                  AND status IN ('queued', 'starting', 'running', 'done')
                LIMIT 1
                """,
                (supersedes_run_id, run_id),
            ).fetchone()
            if concurrent_sub:
                raise AdmissionConflictError(
                    f"Substitute '{concurrent_sub['id']}' ({concurrent_sub['status']}) already exists for '{supersedes_run_id}'."
                )

        cols = ", ".join(fields.keys())
        placeholders = ", ".join("?" for _ in fields)
        conn.execute(f"INSERT INTO runs ({cols}) VALUES ({placeholders})", tuple(fields.values()))

        if target_sup_row is not None:
            target_status = str(target_sup_row["status"] or "")
            note = f"Retry in progress: {run_id}"
            if target_status in ACTIVE_RUN_STATUSES_SET:
                kill_reason = f"Automatically stopped because it was superseded by {run_id}"
                cur = conn.execute(
                    """
                    UPDATE runs
                    SET status = 'killed',
                        finished_at = COALESCE(finished_at, ?),
                        error_message = ?,
                        resolution_status = 'retried',
                        superseded_by_run_id = ?,
                        resolution_note = ?,
                        updated_at = ?,
                        last_activity_at = ?
                    WHERE id = ?
                      AND status IN ('queued', 'starting', 'running')
                      AND (superseded_by_run_id IS NULL OR superseded_by_run_id = ?)
                    """,
                    (now, kill_reason, run_id, note, now, now, supersedes_run_id, run_id),
                )
                if cur.rowcount == 0:
                    raise AdmissionConflictError(
                        f"Could not claim active run '{supersedes_run_id}' for superseding (status changed concurrently)."
                    )
            elif target_status in {"failed", "killed"}:
                conn.execute(
                    """
                    UPDATE runs
                    SET resolution_status = 'retried',
                        superseded_by_run_id = ?,
                        resolution_note = ?,
                        updated_at = ?
                    WHERE id = ?
                      AND status IN ('failed', 'killed')
                      AND (resolution_status IS NULL OR resolution_status = 'retried')
                    """,
                    (run_id, note, now, supersedes_run_id),
                )

    def create_run(self, data: dict[str, Any]) -> dict[str, Any]:
        run_id = data.get("id") or short_id("run_")
        root_run_id = data.get("root_run_id") or run_id
        now = data.get("started_at") or utc_now()
        fields = {
            "id": run_id,
            "project_id": data["project_id"],
            "root_run_id": root_run_id,
            "parent_run_id": data.get("parent_run_id"),
            "depth": int(data.get("depth", 0)),
            "call_chain": str(data.get("call_chain", "")),
            "caller_label": str(data.get("caller_label", "User")),
            "role_name": str(data.get("role_name", "worker")),
            "provider": str(data["provider"]),
            "model": str(data.get("model", "")),
            "effort": str(data.get("effort", "medium")),
            "mode": str(data.get("mode", "accept-edits")),
            "isolation": str(data.get("isolation", "readonly")),
            "billing_type": str(data.get("billing_type", "subscription")),
            "provider_session_id": data.get("provider_session_id"),
            "task_title": str(data["task_title"]),
            "prompt": str(data["prompt"]),
            "command_preview": str(data.get("command_preview", "")),
            "status": str(data.get("status", "queued")),
            "base_branch": data.get("base_branch"),
            "base_commit": data.get("base_commit"),
            "worktree_path": data.get("worktree_path"),
            "working_subdir": data.get("working_subdir"),
            "branch_name": data.get("branch_name"),
            "pid": data.get("pid"),
            "pid_starttime": data.get("pid_starttime"),
            "exit_code": data.get("exit_code"),
            "input_tokens": int(data.get("input_tokens", 0)),
            "output_tokens": int(data.get("output_tokens", 0)),
            "cached_tokens": int(data.get("cached_tokens", 0)),
            "cost_usd": float(data.get("cost_usd", 0.0)),
            "estimated_equivalent_usd": float(data.get("estimated_equivalent_usd", 0.0)),
            "cost_source": str(data.get("cost_source", "unknown")),
            "duration_ms": int(data.get("duration_ms", 0)),
            "started_at": now,
            "execution_started_at": data.get("execution_started_at"),
            "finished_at": data.get("finished_at"),
            "summary": str(data.get("summary", "")),
            "git_diff_stat": str(data.get("git_diff_stat", "")),
            "git_diff": str(data.get("git_diff", "")),
            "error_message": str(data.get("error_message", "")),
            "kanban_column": data.get("kanban_column"),
            "archived_from_office": int(bool(data.get("archived_from_office", False))),
            "updated_at": now,
            "max_budget_usd": (
                float(data["max_budget_usd"])
                if data.get("max_budget_usd") is not None
                else None
            ),
            "origin": (
                str(data.get("origin") or "delegated")
                if str(data.get("origin") or "delegated") in ALLOWED_RUN_ORIGINS
                else "delegated"
            ),
            "autonomy_profile": (
                str(data.get("autonomy_profile") or "project_autonomous")
                if str(data.get("autonomy_profile") or "project_autonomous") in ALLOWED_AUTONOMY_PROFILES
                else "project_autonomous"
            ),
            "supersedes_run_id": data.get("supersedes_run_id"),
            "superseded_by_run_id": data.get("superseded_by_run_id"),
            "resolution_status": (
                str(data["resolution_status"])
                if data.get("resolution_status") in ALLOWED_RESOLUTION_STATUSES
                else None
            ),
            "resolution_note": str(data.get("resolution_note", "")),
            "auto_postmortem_done": int(bool(data.get("auto_postmortem_done", False))),
            "auto_triage_json": str(data.get("auto_triage_json", "")),
            "retry_count": max(0, int(data.get("retry_count", 0))),
            "resumed_from_run_id": data.get("resumed_from_run_id"),
            "merged_at": data.get("merged_at"),
            "last_activity_at": str(data.get("last_activity_at") or now),
            "owner_pid": data.get("owner_pid"),
            "owner_starttime": data.get("owner_starttime"),
            "pricing_snapshot_json": str(data.get("pricing_snapshot_json", "")),
            "effective_effort": str(data.get("effective_effort", "")),
            "task_tier": str(data.get("task_tier", "")),
        }
        with self.connect() as conn:
            external = fields["isolation"] == "external"
            target = fields["supersedes_run_id"] if external else None
            if target:
                conn.execute("BEGIN IMMEDIATE")
            self._insert_run_in_conn(conn, fields, target, external=external)
            self._bump_revision(conn)
            return self._hydrate_run(fields)

    def update_run(self, run_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        if not updates:
            return self.get_run(run_id)
        allowed = {
            "provider_session_id",
            "command_preview",
            "status",
            "base_branch",
            "base_commit",
            "worktree_path",
            "branch_name",
            "pid",
            "pid_starttime",
            "exit_code",
            "input_tokens",
            "output_tokens",
            "cached_tokens",
            "cost_usd",
            "estimated_equivalent_usd",
            "cost_source",
            "duration_ms",
            "execution_started_at",
            "finished_at",
            "summary",
            "git_diff_stat",
            "git_diff",
            "git_diff_manifest",
            "error_message",
            "model",
            "kanban_column",
            "archived_from_office",
            "max_budget_usd",
            "task_title",
            "role_name",
            "origin",
            "autonomy_profile",
            "supersedes_run_id",
            "superseded_by_run_id",
            "resolution_status",
            "resolution_note",
            "auto_postmortem_done",
            "auto_triage_json",
            "retry_count",
            "resumed_from_run_id",
            "merged_at",
            "last_activity_at",
            "owner_pid",
            "owner_starttime",
            "pricing_snapshot_json",
            "effective_effort",
            "task_tier",
        }
        clean = {k: v for k, v in updates.items() if k in allowed}
        if not clean:
            return self.get_run(run_id)
        clean["updated_at"] = utc_now()
        assignments = ", ".join(f"{k} = ?" for k in clean)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE runs SET {assignments} WHERE id = ?",
                (*clean.values(), run_id),
            )
            self._bump_revision(conn)
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            return self._hydrate_run(row) if row else None

    def finalize_run(self, run_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """Atomically persist final run telemetry without ever overwriting terminal `killed`/resolved states."""
        allowed = {
            "provider_session_id",
            "status",
            "exit_code",
            "input_tokens",
            "output_tokens",
            "cached_tokens",
            "cost_usd",
            "estimated_equivalent_usd",
            "cost_source",
            "duration_ms",
            "execution_started_at",
            "finished_at",
            "summary",
            "git_diff_stat",
            "git_diff",
            "git_diff_manifest",
            "error_message",
            "pricing_snapshot_json",
            "effective_effort",
            "task_tier",
        }
        clean = {k: v for k, v in updates.items() if k in allowed}
        if not clean:
            return self.get_run(run_id)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute(
                """
                SELECT status, error_message, finished_at, resolution_status, superseded_by_run_id
                FROM runs WHERE id = ?
                """,
                (run_id,),
            ).fetchone()
            if not current:
                return None

            curr_status = str(current["status"] or "")
            curr_res = current["resolution_status"]
            curr_sub = current["superseded_by_run_id"]
            sub_is_active_or_done = False
            if curr_sub:
                srow = conn.execute("SELECT status FROM runs WHERE id = ?", (curr_sub,)).fetchone()
                if srow and srow["status"] in {"running", "starting", "queued", "done"}:
                    sub_is_active_or_done = True

            # Never let a late-finishing worker flip a killed, already-resolved, or superseded run back to `done`!
            locked_terminal = (
                curr_status == "killed"
                or curr_res in FINAL_RESOLUTION_STATUSES
                or (curr_status == "failed" and sub_is_active_or_done)
                or (curr_status == "done" and clean.get("status") != "done")
            )
            if locked_terminal:
                clean["status"] = curr_status
                if current["error_message"]:
                    clean["error_message"] = current["error_message"]
                if current["finished_at"]:
                    clean["finished_at"] = current["finished_at"]

            now_iso = utc_now()
            clean["updated_at"] = now_iso
            clean["last_activity_at"] = now_iso
            assignments = ", ".join(f"{k} = ?" for k in clean)
            conn.execute(
                f"UPDATE runs SET {assignments} WHERE id = ?",
                (*clean.values(), run_id),
            )
            self._bump_revision(conn)
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                return None
            return self._hydrate_run(row)

    def claim_run_kill(self, run_id: str, reason: str) -> tuple[dict[str, Any] | None, bool]:
        """Atomically transition a `running`/`starting`/`queued` run to `killed` BEFORE terminating its process.

        Returns `(run_record, transitioned)`:
        - If already `killed`, returns `(run, False)` idempotently.
        - If already `done` or `failed`, raises `ValueError` so a late kill never overwrites a completed run.
        """
        now_iso = utc_now()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                return None, False
            curr_status = str(row["status"] or "")
            if curr_status == "killed":
                return self._hydrate_run(row), False
            if curr_status not in ACTIVE_RUN_STATUSES_SET:
                raise ValueError(
                    f"Cannot stop run {run_id}: already in terminal status '{curr_status}'."
                )
            conn.execute(
                """
                UPDATE runs
                SET status = 'killed',
                    finished_at = COALESCE(finished_at, ?),
                    error_message = ?,
                    updated_at = ?,
                    last_activity_at = ?
                WHERE id = ? AND status IN ('queued', 'starting', 'running')
                """,
                (now_iso, reason, now_iso, now_iso, run_id),
            )
            self._bump_revision(conn)
            updated = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            return (self._hydrate_run(updated) if updated else None), True

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT r.*, p.name AS project_name, p.root_path AS project_root_path
                FROM runs r
                JOIN projects p ON p.id = r.project_id
                WHERE r.id = ?
                """,
                (run_id,),
            ).fetchone()
            if not row:
                return None
            return self._hydrate_run(row)

    def _query_runs(
        self,
        conn: sqlite3.Connection,
        *,
        project_id: str | None = None,
        status: str | None = None,
        provider: str | None = None,
        root_run_id: str | None = None,
        limit: int = 100,
        light: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if project_id:
            clauses.append("r.project_id = ?")
            params.append(project_id)
        if status:
            clauses.append("r.status = ?")
            params.append(status)
        if provider:
            clauses.append("r.provider = ?")
            params.append(provider)
        if root_run_id:
            clauses.append("r.root_run_id = ?")
            params.append(root_run_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        select_cols = _RUN_LIGHT_SELECT if light else "r.*, p.name AS project_name, p.root_path AS project_root_path"
        rows = conn.execute(
            f"""
            SELECT {select_cols}
            FROM runs r
            JOIN projects p ON p.id = r.project_id
            {where}
            ORDER BY r.started_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [self._hydrate_run(r) for r in rows]

    def list_runs(
        self,
        *,
        project_id: str | None = None,
        status: str | None = None,
        provider: str | None = None,
        root_run_id: str | None = None,
        limit: int = 100,
        light: bool = False,
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return self._query_runs(
                conn,
                project_id=project_id,
                status=status,
                provider=provider,
                root_run_id=root_run_id,
                limit=limit,
                light=light,
            )

    def list_runs_light(
        self,
        *,
        project_id: str | None = None,
        status: str | None = None,
        provider: str | None = None,
        root_run_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Return runs without heavy `git_diff` blobs or long `prompt`/`summary` payloads (for SSE/lists)."""
        return self.list_runs(
            project_id=project_id,
            status=status,
            provider=provider,
            root_run_id=root_run_id,
            limit=limit,
            light=True,
        )

    def _dashboard_runs(
        self, conn: sqlite3.Connection, *, limit: int, history_project: str | None, offset: int
    ) -> list[dict[str, Any]]:
        """Page the timeline, never the live global queue or unresolved work.

        Keep related worktree turns together so the UI can identify the actual
        tip and suppress merged branches even across a history page boundary.
        """
        rows = conn.execute(
            f"""
            WITH history AS (
                SELECT id, worktree_path FROM runs
                WHERE (? IS NULL OR project_id = ?)
                ORDER BY started_at DESC, id DESC LIMIT ? OFFSET ?
            ), pending_paths AS (
                SELECT worktree_path FROM runs
                WHERE status = 'done' AND resolution_status IS NULL
                  AND worktree_path IS NOT NULL AND worktree_path != ''
                  AND branch_name IS NOT NULL AND branch_name != ''
                  AND git_diff_stat != '' AND merged_at IS NULL
                EXCEPT SELECT worktree_path FROM runs WHERE merged_at IS NOT NULL
            ), visible AS (
                SELECT id FROM history
                UNION SELECT id FROM runs WHERE status IN ('queued', 'starting', 'running')
                UNION SELECT id FROM runs WHERE status IN ('failed', 'killed')
                    AND resolution_status IS NULL
                UNION SELECT id FROM runs WHERE worktree_path IN (SELECT worktree_path FROM pending_paths)
                UNION SELECT id FROM runs WHERE worktree_path IN (
                    SELECT worktree_path FROM history WHERE worktree_path != ''
                )
            )
            SELECT {_RUN_LIGHT_SELECT} FROM runs r JOIN projects p ON p.id = r.project_id
            WHERE r.id IN (SELECT id FROM visible)
            ORDER BY r.started_at DESC, r.id DESC
            """,
            (history_project, history_project, limit, offset),
        ).fetchall()
        return [self._hydrate_run(r) for r in rows]

    def list_runs_with_revision(
        self,
        *,
        project_id: str | None = None,
        status: str | None = None,
        provider: str | None = None,
        root_run_id: str | None = None,
        limit: int = 100,
        light: bool = False,
        dashboard: bool = False,
        history_project: str | None = None,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int, str]:
        """Return `(runs, hub_revision, db_epoch)` from a single MVCC WAL snapshot (`BEGIN DEFERRED`)."""
        with self.connect() as conn:
            conn.execute("BEGIN DEFERRED")
            rev = self._read_revision(conn)
            epoch = self._read_db_epoch(conn)
            if dashboard:
                runs = self._dashboard_runs(
                    conn, limit=limit, history_project=history_project, offset=offset
                )
                return runs, rev, epoch
            runs = self._query_runs(
                conn,
                project_id=project_id,
                status=status,
                provider=provider,
                root_run_id=root_run_id,
                limit=limit,
                light=light,
            )
            return runs, rev, epoch

    def count_runs_in_tree(self, root_run_id: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM runs WHERE root_run_id = ?",
                (root_run_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def count_retry_chain_depth(self, run_id: str) -> int:
        """Count how many ancestor retries precede `run_id` via `supersedes_run_id` (cycle-safe)."""
        depth = 0
        seen: set[str] = {run_id}
        curr_id: str | None = run_id
        with self.connect() as conn:
            while curr_id:
                row = conn.execute(
                    "SELECT supersedes_run_id FROM runs WHERE id = ?",
                    (curr_id,),
                ).fetchone()
                if not row or not row["supersedes_run_id"]:
                    break
                prev_id = str(row["supersedes_run_id"])
                if prev_id in seen:
                    break
                seen.add(prev_id)
                depth += 1
                curr_id = prev_id
        return depth

    def mark_run_retried(self, failed_run_id: str, retry_run_id: str) -> dict[str, Any] | None:
        """Atomically claim a failed/killed run as currently retried by `retry_run_id` (prevents concurrent double-retry)."""
        return self.claim_run_supersede(failed_run_id, retry_run_id)

    def claim_run_supersede(
        self,
        target_run_id: str,
        retry_run_id: str,
        *,
        strict: bool = False,
    ) -> dict[str, Any] | None:
        """Atomically mark `target_run_id` as `retried` by `retry_run_id` inside `BEGIN IMMEDIATE`.

        Refuses (returns None or raises ValueError when `strict=True`) if `target_run_id`:
        - is not in `failed`/`killed`,
        - is already `superseded`/`dismissed`, or
        - already has an active (`running`/`queued`) or completed (`done`) substitute.
        """
        now_iso = utc_now()
        note = f"Retry in progress: {retry_run_id}"
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (target_run_id,)).fetchone()
            if not row:
                if strict:
                    raise KeyError(f"Run not found: {target_run_id}")
                return None
            if row["status"] not in {"failed", "killed"}:
                if strict:
                    raise ValueError(
                        f"Run {target_run_id} has status '{row['status']}' and cannot be claimed for retry."
                    )
                return self._hydrate_run(row)
            if row["resolution_status"] in FINAL_RESOLUTION_STATUSES:
                if strict:
                    raise ValueError(
                        f"Run {target_run_id} was already closed as '{row['resolution_status']}' "
                        f"(substitute: {row['superseded_by_run_id'] or 'none'})."
                    )
                return self._hydrate_run(row)
            cur = conn.execute(
                """
                UPDATE runs
                SET resolution_status = 'retried',
                    superseded_by_run_id = ?,
                    resolution_note = ?,
                    updated_at = ?
                WHERE id = ?
                  AND status IN ('failed', 'killed')
                  AND (
                      resolution_status IS NULL
                      OR (
                          resolution_status = 'retried'
                          AND (
                              superseded_by_run_id IS NULL
                              OR superseded_by_run_id = ?
                              OR superseded_by_run_id NOT IN (
                                  SELECT id FROM runs WHERE status IN ('queued', 'starting', 'running', 'done')
                              )
                          )
                      )
                  )
                """,
                (retry_run_id, note, now_iso, target_run_id, retry_run_id),
            )
            if cur.rowcount == 0:
                if strict:
                    existing_sub = row["superseded_by_run_id"]
                    raise ValueError(
                        f"An active or completed substitute ({existing_sub}) already exists for {target_run_id}."
                    )
                return self._hydrate_run(row)
            self._bump_revision(conn)
            updated = conn.execute("SELECT * FROM runs WHERE id = ?", (target_run_id,)).fetchone()
        self.append_event(
            target_run_id,
            "status",
            f"Retry launched ({retry_run_id})",
            {"retry_run_id": retry_run_id, "resolution_status": "retried"},
        )
        return self.get_run(target_run_id) or (self._hydrate_run(updated) if updated else None)

    def find_active_duplicate_runs(
        self,
        project_id: str,
        role_name: str,
        task_title: str,
        *,
        exclude_run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Find active `running`/`queued` delegated runs matching the exact normalized task in the same project & role."""
        norm = normalize_task_title_for_matching(task_title)
        role_low = (role_name or "").strip().lower()
        if len(norm) < 6 or not role_low:
            return []
        clauses = [
            "r.project_id = ?",
            "r.status IN ('queued', 'starting', 'running')",
            "LOWER(TRIM(r.role_name)) = ?",
            "r.origin = 'delegated'",
        ]
        params: list[Any] = [project_id, role_low]
        if exclude_run_id:
            clauses.append("r.id != ?")
            params.append(exclude_run_id)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT r.*, p.name AS project_name, p.root_path AS project_root_path
                FROM runs r
                JOIN projects p ON p.id = r.project_id
                WHERE {' AND '.join(clauses)}
                ORDER BY r.started_at DESC
                """,
                params,
            ).fetchall()
        matches: list[dict[str, Any]] = []
        for row in rows:
            hydrated = self._hydrate_run(row)
            if normalize_task_title_for_matching(hydrated.get("task_title", "")) == norm:
                matches.append(hydrated)
        return matches

    def find_active_runs_by_worktree(
        self,
        worktree_path: str,
        *,
        exclude_run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Find any currently active (`running`/`queued`) runs using the given worktree path."""
        clean_path = (worktree_path or "").strip()
        if not clean_path:
            return []
        params: list[Any] = [clean_path]
        extra = ""
        if exclude_run_id:
            extra = " AND id != ?"
            params.append(exclude_run_id)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM runs
                WHERE worktree_path = ?
                  AND status IN ('queued', 'starting', 'running')
                  {extra}
                """,
                params,
            ).fetchall()
        return [self._hydrate_run(r) for r in rows]

    def find_active_inplace_runs(
        self,
        project_id: str,
        *,
        exclude_run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Find currently active runs editing the project root directly (`isolation = 'inplace'`)."""
        params: list[Any] = [project_id]
        extra = ""
        if exclude_run_id:
            extra = " AND id != ?"
            params.append(exclude_run_id)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM runs
                WHERE project_id = ?
                  AND status IN ('queued', 'starting', 'running')
                  AND isolation = 'inplace'
                  {extra}
                """,
                params,
            ).fetchall()
        return [self._hydrate_run(r) for r in rows]

    def _find_merged_run_in_lineage_in_conn(
        self, conn: sqlite3.Connection, run_id: str
    ) -> dict[str, Any] | None:
        visited: set[str] = set()
        queue: list[str] = [run_id]
        while queue:
            cid = queue.pop(0)
            if cid in visited:
                continue
            visited.add(cid)
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (cid,)).fetchone()
            if not row:
                continue
            if row["merged_at"]:
                return self._hydrate_run(row)
            if row["supersedes_run_id"] and row["supersedes_run_id"] not in visited:
                queue.append(str(row["supersedes_run_id"]))
            if row["superseded_by_run_id"] and row["superseded_by_run_id"] not in visited:
                queue.append(str(row["superseded_by_run_id"]))
            if row["resumed_from_run_id"] and row["resumed_from_run_id"] not in visited:
                queue.append(str(row["resumed_from_run_id"]))
            for child in conn.execute(
                "SELECT id FROM runs WHERE supersedes_run_id = ? OR resumed_from_run_id = ?",
                (cid, cid),
            ).fetchall():
                if child["id"] not in visited:
                    queue.append(str(child["id"]))
        return None

    def find_merged_run_in_lineage(self, run_id: str) -> dict[str, Any] | None:
        """Return the first already-merged run anywhere in `run_id`'s superseding/resume chain (cycle-safe)."""
        with self.connect() as conn:
            return self._find_merged_run_in_lineage_in_conn(conn, run_id)

    def clear_worktree_path(
        self,
        worktree_path: str | None,
        *,
        fallback_run_id: str | None = None,
    ) -> int:
        """Clear `worktree_path = NULL` across ALL sibling turns sharing a discarded worktree."""
        clean_path = (worktree_path or "").strip()
        now_iso = utc_now()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if clean_path:
                cur = conn.execute(
                    "UPDATE runs SET worktree_path = NULL, updated_at = ? WHERE worktree_path = ?",
                    (now_iso, clean_path),
                )
                affected = cur.rowcount
            elif fallback_run_id:
                cur = conn.execute(
                    "UPDATE runs SET worktree_path = NULL, updated_at = ? WHERE id = ?",
                    (now_iso, fallback_run_id),
                )
                affected = cur.rowcount
            else:
                return 0
            if affected > 0:
                self._bump_revision(conn)
            return affected

    def admit_delegated_run(
        self,
        data: dict[str, Any],
        *,
        max_runs_per_tree: int,
        exclude_run_id: str | None = None,
        resume_run_id: str | None = None,
        resume_session_id: str | None = None,
        supersedes_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Atomically validate all concurrent guardrails & insert the new run inside `BEGIN IMMEDIATE`.

        Guarantees zero TOCTOU across threads and processes for:
        - `max_runs_per_tree`
        - active duplicate `(project_id, role_name, normalized task_title)`
        - concurrent `inplace` edits on the same project
        - double-resume by `provider_session_id`, `resumed_from_run_id`, or `worktree_path`
        - post-merge or discarded worktree resume rejection
        - successor insertion BEFORE claiming/killing a superseded run
        """
        run_id = data.get("id") or short_id("run_")
        root_run_id = data.get("root_run_id") or run_id
        now = data.get("started_at") or utc_now()
        project_id = str(data["project_id"])
        role_low = str(data.get("role_name") or "worker").strip().lower()
        norm_title = normalize_task_title_for_matching(str(data.get("task_title") or ""))
        isolation = str(data.get("isolation") or "readonly")

        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")

            # 1. Tree size cap
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM runs WHERE root_run_id = ?",
                (root_run_id,),
            ).fetchone()
            tree_cnt = int(cnt_row["cnt"]) if cnt_row else 0
            if tree_cnt >= max_runs_per_tree:
                raise AdmissionConflictError(
                    f"Anti-loop limit: mission {root_run_id} already reached max_runs_per_tree={max_runs_per_tree}."
                )

            # A sibling may have spent money or lowered the cap since the preflight check.
            budget = self._tree_budget_in_conn(conn, root_run_id)
            caps = (budget["max_budget_usd"], data.get("max_budget_usd"))
            cap = min((float(c) for c in caps if c is not None and float(c) > 0), default=None)
            if cap is not None and budget["spent_usd"] >= cap:
                raise AdmissionConflictError(
                    f"Maximum mission budget reached (${budget['spent_usd']:.4f} / ${cap:.4f})."
                )

            # 2. Anti-duplicate active task check
            if len(norm_title) >= 6 and role_low:
                dup_params: list[Any] = [project_id, role_low]
                dup_extra = ""
                if exclude_run_id:
                    dup_extra = " AND id != ?"
                    dup_params.append(exclude_run_id)
                for drow in conn.execute(
                    f"""
                    SELECT id, task_title FROM runs
                    WHERE project_id = ?
                      AND status IN ('queued', 'starting', 'running')
                      AND LOWER(TRIM(role_name)) = ?
                      AND origin = 'delegated'
                      {dup_extra}
                    ORDER BY started_at DESC
                    """,
                    dup_params,
                ).fetchall():
                    if normalize_task_title_for_matching(str(drow["task_title"] or "")) == norm_title:
                        raise AdmissionConflictError(
                            f"An active run ({drow['id']}) is already executing this same task "
                            f"({data.get('role_name', 'worker')} · '{drow['task_title']}'). If it is stuck, relaunch with "
                            f"`--supersedes {drow['id']}` to stop and replace it automatically without duplicating work."
                        )

            # 3. Concurrent `inplace` protection
            if isolation == "inplace":
                inp_params: list[Any] = [project_id]
                inp_extra = ""
                if exclude_run_id:
                    inp_extra = " AND id != ?"
                    inp_params.append(exclude_run_id)
                inp_row = conn.execute(
                    f"""
                    SELECT id FROM runs
                    WHERE project_id = ?
                      AND status IN ('queued', 'starting', 'running')
                      AND isolation = 'inplace'
                      {inp_extra}
                    LIMIT 1
                    """,
                    inp_params,
                ).fetchone()
                if inp_row:
                    raise AdmissionConflictError(
                        f"An active agent ({inp_row['id']}) is already editing this project in `inplace` mode. "
                        f"Use `--isolation worktree` or supersede it with `--supersedes {inp_row['id']}`."
                    )

            # 4. Multi-turn resume safety (covers readonly, inplace, and worktree atomically)
            if resume_run_id:
                prev = conn.execute("SELECT * FROM runs WHERE id = ?", (resume_run_id,)).fetchone()
                if not prev:
                    raise ValueError(f"Run '{resume_run_id}' does not exist for resuming.")
                if prev["status"] in ACTIVE_RUN_STATUSES_SET:
                    raise AdmissionConflictError(
                        f"Run '{resume_run_id}' is still active ({prev['status']}). "
                        "Stop it first or supersede it with `--supersedes` instead of resuming in parallel."
                    )
                if prev["resolution_status"] in FINAL_RESOLUTION_STATUSES:
                    sub_id = prev["superseded_by_run_id"]
                    hint = f" Continue from substitute run '{sub_id}'." if sub_id else ""
                    raise AdmissionConflictError(
                        f"Cannot resume run '{resume_run_id}' because it was already closed as "
                        f"'{prev['resolution_status']}'. Resuming it would duplicate work.{hint}"
                    )
                if prev["superseded_by_run_id"]:
                    sub_row = conn.execute(
                        "SELECT status FROM runs WHERE id = ?",
                        (prev["superseded_by_run_id"],),
                    ).fetchone()
                    if sub_row and sub_row["status"] in (ACTIVE_RUN_STATUSES_SET | {"done"}):
                        raise AdmissionConflictError(
                            f"Cannot resume '{resume_run_id}': substitute "
                            f"'{prev['superseded_by_run_id']}' already exists with status '{sub_row['status']}'."
                        )
                # Prevent double-resume AND illegal multi-turn thread forking (only tip turn can be resumed!)
                existing_child = conn.execute(
                    """
                    SELECT id, status, superseded_by_run_id FROM runs
                    WHERE resumed_from_run_id = ?
                      AND (
                          status IN ('queued', 'starting', 'running', 'done')
                          OR (
                              status IN ('failed', 'killed')
                              AND COALESCE(resolution_status, '') != 'dismissed'
                          )
                      )
                    ORDER BY started_at DESC
                    LIMIT 1
                    """,
                    (resume_run_id,),
                ).fetchone()
                if existing_child:
                    if existing_child["status"] in ACTIVE_RUN_STATUSES_SET:
                        raise AdmissionConflictError(
                            f"Cannot resume '{resume_run_id}': an active follow-up already exists ({existing_child['id']})."
                        )
                    tip_hint = existing_child["superseded_by_run_id"] or existing_child["id"]
                    raise AdmissionConflictError(
                        f"Cannot resume '{resume_run_id}': this turn was already continued in '{existing_child['id']}' "
                        f"(status '{existing_child['status']}'). Resume from the latest turn in the thread ('{tip_hint}')."
                    )
                if resume_session_id:
                    active_sess = conn.execute(
                        """
                        SELECT id FROM runs
                        WHERE provider_session_id = ?
                          AND status IN ('queued', 'starting', 'running')
                        LIMIT 1
                        """,
                        (resume_session_id,),
                    ).fetchone()
                    if active_sess:
                        raise AdmissionConflictError(
                            f"Cannot resume '{resume_run_id}': session '{resume_session_id}' is already "
                            f"in use by active run {active_sess['id']}."
                        )
                if prev["isolation"] == "worktree":
                    merged_peer = self._find_merged_run_in_lineage_in_conn(conn, resume_run_id)
                    if merged_peer:
                        raise AdmissionConflictError(
                            f"Cannot resume worktree for '{resume_run_id}': this thread's work was already "
                            f"merged in {merged_peer['id']}. Start a new task from the updated base branch."
                        )
                    prev_wt = str(prev["worktree_path"] or "").strip()
                    if not prev_wt or not Path(prev_wt).exists():
                        raise AdmissionConflictError(
                            f"Cannot resume '{resume_run_id}': its original worktree was discarded or no longer exists on disk. "
                            "Start a new task from the base branch."
                        )
                    wt_active = conn.execute(
                        """
                        SELECT id FROM runs
                        WHERE worktree_path = ?
                          AND status IN ('queued', 'starting', 'running')
                          AND id != ?
                        LIMIT 1
                        """,
                        (prev_wt, resume_run_id),
                    ).fetchone()
                    if wt_active:
                        raise AdmissionConflictError(
                            f"Cannot resume '{resume_run_id}': another active run ({wt_active['id']}) "
                            "is writing in the same worktree."
                        )

            fields = {
                "id": run_id,
                "project_id": project_id,
                "root_run_id": root_run_id,
                "parent_run_id": data.get("parent_run_id"),
                "depth": int(data.get("depth", 0)),
                "call_chain": str(data.get("call_chain", "")),
                "caller_label": str(data.get("caller_label", "User")),
                "role_name": str(data.get("role_name", "worker")),
                "provider": str(data["provider"]),
                "model": str(data.get("model", "")),
                "effort": str(data.get("effort", "medium")),
                "mode": str(data.get("mode", "accept-edits")),
                "isolation": isolation,
                "billing_type": str(data.get("billing_type", "subscription")),
                "provider_session_id": data.get("provider_session_id"),
                "task_title": str(data["task_title"]),
                "prompt": str(data["prompt"]),
                "command_preview": str(data.get("command_preview", "")),
                "status": str(data.get("status", "queued")),
                "base_branch": data.get("base_branch"),
                "base_commit": data.get("base_commit"),
                "worktree_path": data.get("worktree_path"),
                "working_subdir": data.get("working_subdir"),
                "branch_name": data.get("branch_name"),
                "pid": data.get("pid"),
                "pid_starttime": data.get("pid_starttime"),
                "exit_code": data.get("exit_code"),
                "input_tokens": int(data.get("input_tokens", 0)),
                "output_tokens": int(data.get("output_tokens", 0)),
                "cached_tokens": int(data.get("cached_tokens", 0)),
                "cost_usd": float(data.get("cost_usd", 0.0)),
                "estimated_equivalent_usd": float(data.get("estimated_equivalent_usd", 0.0)),
                "cost_source": str(data.get("cost_source", "unknown")),
                "duration_ms": int(data.get("duration_ms", 0)),
                "started_at": now,
                "execution_started_at": data.get("execution_started_at"),
                "finished_at": data.get("finished_at"),
                "summary": str(data.get("summary", "")),
                "git_diff_stat": str(data.get("git_diff_stat", "")),
                "git_diff": str(data.get("git_diff", "")),
                "error_message": str(data.get("error_message", "")),
                "kanban_column": data.get("kanban_column"),
                "archived_from_office": int(bool(data.get("archived_from_office", False))),
                "updated_at": now,
                "max_budget_usd": cap,
                "origin": (
                    str(data.get("origin") or "delegated")
                    if str(data.get("origin") or "delegated") in ALLOWED_RUN_ORIGINS
                    else "delegated"
                ),
                "autonomy_profile": (
                    str(data.get("autonomy_profile") or "project_autonomous")
                    if str(data.get("autonomy_profile") or "project_autonomous") in ALLOWED_AUTONOMY_PROFILES
                    else "project_autonomous"
                ),
                "supersedes_run_id": supersedes_run_id,
                "superseded_by_run_id": None,
                "resolution_status": None,
                "resolution_note": str(data.get("resolution_note", "")),
                "auto_postmortem_done": int(bool(data.get("auto_postmortem_done", False))),
                "auto_triage_json": str(data.get("auto_triage_json", "")),
                "retry_count": max(0, int(data.get("retry_count", 0))),
                "resumed_from_run_id": resume_run_id,
                "merged_at": data.get("merged_at"),
                "last_activity_at": str(data.get("last_activity_at") or now),
                "owner_pid": data.get("owner_pid"),
                "owner_starttime": data.get("owner_starttime"),
                "pricing_snapshot_json": str(data.get("pricing_snapshot_json", "")),
                "effective_effort": str(data.get("effective_effort", "")),
                "task_tier": str(data.get("task_tier", "")),
            }
            self._insert_run_in_conn(conn, fields, supersedes_run_id)
            self._bump_revision(conn)
            return self._hydrate_run(fields)

    def try_acquire_run_slot(
        self,
        run_id: str,
        *,
        max_global: int,
        max_per_provider: int,
        owner_pid: int,
        owner_starttime: str | None,
    ) -> tuple[bool, str]:
        """Atomically acquire a global + per-provider concurrency slot (`queued -> starting`) in SQLite.

        Performs a lock-free read-only pre-check first so queued waiters never cause SQLite write-lock contention.
        """
        eff_global = max(1, max_global)
        eff_provider = max(1, max_per_provider)

        def _check_availability(conn: sqlite3.Connection) -> tuple[bool, str]:
            row = conn.execute(
                "SELECT id, status, provider FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if not row:
                return False, "missing"
            curr_status = str(row["status"] or "")
            if curr_status != "queued":
                return False, f"status:{curr_status}"

            provider = str(row["provider"] or "")
            active_global_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM runs WHERE status IN ('starting', 'running') AND origin = 'delegated'"
            ).fetchone()
            active_global = int(active_global_row["cnt"]) if active_global_row else 0
            if active_global >= eff_global:
                return False, "global_full"

            active_prov_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM runs
                WHERE status IN ('starting', 'running')
                  AND origin = 'delegated'
                  AND provider = ?
                """,
                (provider,),
            ).fetchone()
            active_prov = int(active_prov_row["cnt"]) if active_prov_row else 0
            if active_prov >= eff_provider:
                return False, "provider_full"

            # Enforce FIFO fairness among queued runs with live owners for the same provider
            oldest_same_prov = conn.execute(
                """
                SELECT id FROM runs
                WHERE status = 'queued'
                  AND origin = 'delegated'
                  AND provider = ?
                  AND owner_pid IS NOT NULL
                ORDER BY started_at ASC, rowid ASC
                LIMIT 1
                """,
                (provider,),
            ).fetchone()
            if oldest_same_prov and oldest_same_prov["id"] != run_id:
                return False, "behind_in_fifo"
            return True, "ok"

        with self.connect() as conn:
            # 1. Fast read-only pre-check (zero write lock held when slots are busy)
            can_try, pre_reason = _check_availability(conn)
            if not can_try:
                return False, pre_reason

            # 2. Re-verify atomically inside BEGIN IMMEDIATE before claiming the slot
            conn.execute("BEGIN IMMEDIATE")
            can_claim, claim_reason = _check_availability(conn)
            if not can_claim:
                return False, claim_reason

            now_iso = utc_now()
            cur = conn.execute(
                """
                UPDATE runs
                SET status = 'starting',
                    owner_pid = ?,
                    owner_starttime = ?,
                    updated_at = ?,
                    last_activity_at = ?
                WHERE id = ? AND status = 'queued'
                """,
                (owner_pid, owner_starttime, now_iso, now_iso, run_id),
            )
            if cur.rowcount == 0:
                return False, "race"
            self._bump_revision(conn)
            return True, "acquired"

    def transition_starting_to_running(
        self,
        run_id: str,
        *,
        updates: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Atomically move `starting -> running` (returns None if killed/cancelled during provisioning)."""
        allowed = {
            "worktree_path",
            "branch_name",
            "base_branch",
            "base_commit",
            "command_preview",
        }
        clean = {k: v for k, v in (updates or {}).items() if k in allowed}
        now_iso = utc_now()
        clean["status"] = "running"
        clean["execution_started_at"] = now_iso
        clean["updated_at"] = now_iso
        clean["last_activity_at"] = now_iso
        assignments = ", ".join(f"{k} = ?" for k in clean)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                f"UPDATE runs SET {assignments} WHERE id = ? AND status = 'starting'",
                (*clean.values(), run_id),
            )
            if cur.rowcount == 0:
                return None
            self._bump_revision(conn)
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            return self._hydrate_run(row) if row else None

    def iter_active_delegated_runs(self, batch_size: int = 200) -> Iterator[dict[str, Any]]:
        """Paginated keyset iteration over ALL active delegated runs (`queued`/`starting`/`running`), no 200-row cap."""
        last_rowid = 0
        while True:
            with self.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT r.rowid AS _rowid, r.*, p.name AS project_name, p.root_path AS project_root_path
                    FROM runs r
                    JOIN projects p ON p.id = r.project_id
                    WHERE r.rowid > ?
                      AND r.status IN ('queued', 'starting', 'running')
                      AND r.origin = 'delegated'
                    ORDER BY r.rowid ASC
                    LIMIT ?
                    """,
                    (last_rowid, batch_size),
                ).fetchall()
            if not rows:
                break
            for row in rows:
                last_rowid = int(row["_rowid"])
                d = dict(row)
                d.pop("_rowid", None)
                yield self._hydrate_run(d)

    def validate_run_mergeable(self, run_id: str) -> dict[str, Any]:
        """Authoritative safety gate before merging a worktree branch (used by REST API and CLI)."""
        run = self.get_run(run_id)
        if not run:
            raise KeyError(f"Run not found: {run_id}")
        if run.get("status") in ACTIVE_RUN_STATUSES_SET:
            raise MergeValidationError(
                "run_not_done",
                "Cannot merge while the agent is still working. Stop it first or wait until it finishes.",
                status=str(run.get("status") or ""),
            )
        if run.get("status") != "done":
            raise MergeValidationError(
                "run_not_done",
                f"Only completed runs in 'done' status can be merged (current status: '{run.get('status')}').",
                status=str(run.get("status") or ""),
            )
        if run.get("resolution_status") in {"superseded", "dismissed", "retried"}:
            sub = run.get("superseded_by_run_id")
            hint = f" Use substitute run {sub}." if sub else ""
            raise MergeValidationError(
                "closed_resolution",
                f"This run is marked as '{run.get('resolution_status')}' and cannot be merged to avoid overwriting newer work.{hint}",
                resolution=str(run.get("resolution_status") or ""),
                sub=str(sub or ""),
            )
        if not run.get("branch_name") or not run.get("base_branch"):
            raise MergeValidationError(
                "no_active_worktree",
                "This run has no worktree branch to merge.",
            )
        if run.get("base_branch") == "HEAD":
            raise MergeValidationError(
                "no_target_branch",
                "Task was created from a detached HEAD (no explicit target branch). "
                "Create or check out a concrete branch before merging.",
            )
        merged_peer = self.find_merged_run_in_lineage(run_id)
        if merged_peer:
            raise MergeValidationError(
                "already_merged_lineage",
                f"This thread's work was already merged in {merged_peer['id']} ({merged_peer['merged_at']}).",
                runId=str(merged_peer["id"]),
            )
        wt_raw = str(run.get("worktree_path") or "").strip()
        if not wt_raw or not Path(wt_raw).is_dir():
            raise MergeValidationError(
                "no_active_worktree",
                "This task's worktree no longer exists. Restore the worktree before reviewing and merging.",
            )
        if run.get("worktree_path"):
            active_wt = self.find_active_runs_by_worktree(run["worktree_path"], exclude_run_id=run_id)
            if active_wt:
                raise MergeValidationError(
                    "active_sibling",
                    f"Another active run ({active_wt[0]['id']}) is writing in this same worktree.",
                    runId=str(active_wt[0]["id"]),
                )
        # Prevent merging an earlier turn when a newer turn already ran on the same resume thread / shared worktree
        wt_clean = str(run.get("worktree_path") or "").strip()
        with self.connect() as conn:
            cur_rowid_row = conn.execute("SELECT rowid FROM runs WHERE id = ?", (run_id,)).fetchone()
            cur_rowid = int(cur_rowid_row["rowid"]) if cur_rowid_row else 0
            newer_turn = conn.execute(
                """
                SELECT id, status, resolution_status FROM runs
                WHERE id != ?
                  AND (
                      resumed_from_run_id = ?
                      OR (
                          ? != ''
                          AND worktree_path = ?
                          AND (started_at > ? OR (started_at = ? AND rowid > ?))
                      )
                  )
                ORDER BY started_at DESC, rowid DESC
                LIMIT 1
                """,
                (run_id, run_id, wt_clean, wt_clean, run["started_at"], run["started_at"], cur_rowid),
            ).fetchone()
        if newer_turn:
            if newer_turn["status"] == "done":
                raise MergeValidationError(
                    "newer_turn_done",
                    f"This turn was continued in {newer_turn['id']}; merge from the latest completed turn in the thread.",
                    runId=str(newer_turn["id"]),
                )
            raise MergeValidationError(
                "newer_turn_dirty",
                f"The shared worktree was later used by turn {newer_turn['id']} "
                f"(status '{newer_turn['status']}'). Resume it to leave the worktree clean or discard it.",
                runId=str(newer_turn["id"]),
                status=str(newer_turn["status"]),
            )
        active_inplace = self.find_active_inplace_runs(run["project_id"], exclude_run_id=run_id)
        if active_inplace:
            raise MergeValidationError(
                "active_inplace_run",
                f"An active agent in inplace mode ({active_inplace[0]['id']}) is running on this project; wait or stop it before merging.",
                runId=str(active_inplace[0]["id"]),
            )
        return run

    def validate_run_discardable(self, run_id: str) -> dict[str, Any]:
        """Authoritative safety gate before discarding a worktree (used by REST API and CLI)."""
        run = self.get_run(run_id)
        if not run:
            raise KeyError(f"Run not found: {run_id}")
        if run.get("status") in ACTIVE_RUN_STATUSES_SET:
            raise ValueError(
                "Cannot discard the worktree while the agent is still working. Stop it first."
            )
        if run.get("worktree_path"):
            active_wt = self.find_active_runs_by_worktree(run["worktree_path"], exclude_run_id=run_id)
            if active_wt:
                raise ValueError(
                    f"Cannot discard this worktree because active run {active_wt[0]['id']} is using it."
                )
        # Prevent discarding an earlier turn when a newer non-closed turn exists on the same thread / shared worktree
        # (matches frontend `getThreadDiscardTip` so API and CLI enforce the exact same safety invariant).
        wt_clean = str(run.get("worktree_path") or "").strip()
        with self.connect() as conn:
            cur_rowid_row = conn.execute("SELECT rowid FROM runs WHERE id = ?", (run_id,)).fetchone()
            cur_rowid = int(cur_rowid_row["rowid"]) if cur_rowid_row else 0
            newer_turn = conn.execute(
                """
                SELECT id, status FROM runs
                WHERE id != ?
                  AND (
                      resumed_from_run_id = ?
                      OR (
                          ? != ''
                          AND worktree_path = ?
                          AND (started_at > ? OR (started_at = ? AND rowid > ?))
                      )
                  )
                  AND NOT (
                      status IN ('failed', 'killed')
                      AND COALESCE(resolution_status, '') IN ('superseded', 'dismissed')
                  )
                ORDER BY started_at DESC, rowid DESC
                LIMIT 1
                """,
                (run_id, run_id, wt_clean, wt_clean, run["started_at"], run["started_at"], cur_rowid),
            ).fetchone()
        if newer_turn:
            raise ValueError(
                f"The shared worktree contains later work from turn {newer_turn['id']} "
                f"(status '{newer_turn['status']}'); discard from the latest turn in the thread."
            )
        return run

    def resolve_failed_run(
        self,
        run_id: str,
        *,
        resolution: str = "superseded",
        superseded_by_run_id: str | None = None,
        note: str = "",
        actor_label: str = "Director",
    ) -> dict[str, Any]:
        """Resolve a failed/killed run as `superseded` or `dismissed` so it exits `attention` cleanly."""
        clean_res = (resolution or "").strip().lower()
        if clean_res not in FINAL_RESOLUTION_STATUSES:
            raise ValueError(
                f"Invalid resolution status '{resolution}'. Use: {', '.join(sorted(FINAL_RESOLUTION_STATUSES))}."
            )
        target = self.get_run(run_id)
        if not target:
            raise KeyError(f"Run not found: {run_id}")
        if target["status"] not in {"failed", "killed"}:
            raise ValueError(
                f"Only failed or killed runs can be resolved (run {run_id} has status '{target['status']}')."
            )

        clean_sub_id = (superseded_by_run_id or "").strip() or None
        if clean_sub_id:
            if clean_sub_id == run_id:
                raise ValueError("A run cannot supersede itself.")
            sub_run = self.get_run(clean_sub_id)
            if not sub_run:
                raise KeyError(f"Substitute run not found: {clean_sub_id}")
        elif clean_res == "superseded" and target.get("superseded_by_run_id"):
            clean_sub_id = str(target["superseded_by_run_id"])

        clean_note = note.strip()[:500]
        if not clean_note:
            if clean_res == "superseded" and clean_sub_id:
                clean_note = f"Superseded by {clean_sub_id} ({actor_label})."
            elif clean_res == "superseded":
                clean_note = f"Marked as superseded ({actor_label})."
            else:
                clean_note = f"Manually dismissed ({actor_label})."

        self.update_run(
            run_id,
            {
                "resolution_status": clean_res,
                "superseded_by_run_id": clean_sub_id if clean_res == "superseded" else target.get("superseded_by_run_id"),
                "resolution_note": clean_note,
                "kanban_column": None,
            },
        )
        self.append_event(
            run_id,
            "status",
            f"Failure resolved ({clean_res}): {clean_note[:120]}",
            {
                "resolution_status": clean_res,
                "superseded_by_run_id": clean_sub_id,
                "note": clean_note,
                "actor": actor_label,
            },
        )
        return self.get_run(run_id) or target

    def auto_resolve_superseded_runs(
        self,
        completed_run_id: str,
        *,
        allow_matching_title_heuristic: bool = True,
    ) -> list[dict[str, Any]]:
        """Auto-resolve superseded failed/killed runs when `completed_run_id` reaches `done`."""
        completed = self.get_run(completed_run_id)
        if not completed or completed["status"] != "done":
            return []

        resolved: list[dict[str, Any]] = []
        resolved_ids: set[str] = set()

        def _mark_superseded(old_run: dict[str, Any], reason: str, *, allow_override_retried_by_other: bool = True) -> None:
            oid = old_run["id"]
            if oid == completed_run_id or oid in resolved_ids:
                return
            if old_run["status"] not in {"failed", "killed"}:
                return
            if old_run.get("resolution_status") in FINAL_RESOLUTION_STATUSES:
                return
            now_iso = utc_now()
            with self.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if not allow_override_retried_by_other:
                    # Do not steal a run currently being retried by another active run
                    existing_sub = old_run.get("superseded_by_run_id")
                    if existing_sub and existing_sub != completed_run_id:
                        srow = conn.execute("SELECT status FROM runs WHERE id = ?", (existing_sub,)).fetchone()
                        if srow and srow["status"] in ACTIVE_RUN_STATUSES_SET:
                            return
                cur = conn.execute(
                    """
                    UPDATE runs
                    SET resolution_status = 'superseded',
                        superseded_by_run_id = ?,
                        resolution_note = ?,
                        kanban_column = NULL,
                        updated_at = ?
                    WHERE id = ?
                      AND status IN ('failed', 'killed')
                      AND (resolution_status IS NULL OR resolution_status = 'retried')
                    """,
                    (completed_run_id, reason[:500], now_iso, oid),
                )
                if cur.rowcount == 0:
                    return
                self._bump_revision(conn)
            self.append_event(
                oid,
                "status",
                f"Auto-resolved (superseded by {completed_run_id})",
                {
                    "resolution_status": "superseded",
                    "superseded_by_run_id": completed_run_id,
                    "reason": reason,
                },
            )
            hydrated = self.get_run(oid)
            if hydrated:
                resolved.append(hydrated)
            resolved_ids.add(oid)

        # 1. Explicit superseding chain (cycle-safe)
        seen: set[str] = {completed_run_id}
        curr_sup = completed.get("supersedes_run_id")
        while curr_sup and curr_sup not in seen:
            seen.add(curr_sup)
            prev = self.get_run(curr_sup)
            if not prev:
                break
            _mark_superseded(
                prev,
                f"Automatically superseded by {completed_run_id} ({completed['task_title'][:80]}).",
            )
            curr_sup = prev.get("supersedes_run_id")

        # 2. Conservative matching-title heuristic within same project + role
        if allow_matching_title_heuristic:
            norm_title = normalize_task_title_for_matching(completed.get("task_title", ""))
            role_low = (completed.get("role_name") or "").strip().lower()
            if len(norm_title) >= 6 and role_low:
                cutoff_iso = ""
                try:
                    comp_dt = datetime.fromisoformat(completed["started_at"])
                    cutoff_iso = (comp_dt - timedelta(hours=12)).isoformat()
                except Exception:
                    cutoff_iso = ""
                with self.connect() as conn:
                    rows = conn.execute(
                        """
                        SELECT r.*, p.name AS project_name, p.root_path AS project_root_path
                        FROM runs r
                        JOIN projects p ON p.id = r.project_id
                        WHERE r.project_id = ?
                          AND r.id != ?
                          AND LOWER(TRIM(r.role_name)) = ?
                          AND r.status IN ('failed', 'killed')
                          AND (r.resolution_status IS NULL OR r.resolution_status = 'retried')
                          AND r.started_at <= ?
                          AND (r.root_run_id = ? OR r.started_at >= ?)
                        ORDER BY r.started_at DESC
                        LIMIT 25
                        """,
                        (
                            completed["project_id"],
                            completed_run_id,
                            role_low,
                            completed["started_at"],
                            completed["root_run_id"],
                            cutoff_iso,
                        ),
                    ).fetchall()
                for row in rows:
                    cand = self._hydrate_run(row)
                    if normalize_task_title_for_matching(cand.get("task_title", "")) == norm_title:
                        _mark_superseded(
                            cand,
                            f"Auto-resolved by exact match with {completed_run_id} (done).",
                            allow_override_retried_by_other=False,
                        )

        return resolved

    # --- Events ---

    def append_event(
        self,
        run_id: str,
        kind: str,
        title: str = "",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ts = utc_now()
        payload_json = json.dumps(payload or {}, ensure_ascii=False)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM run_events WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            seq = int(row["max_seq"]) + 1 if row else 1
            cur = conn.execute(
                "INSERT INTO run_events (run_id, seq, ts, kind, title, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, seq, ts, kind, title, payload_json),
            )
            conn.execute(
                "UPDATE runs SET last_activity_at = ? WHERE id = ?",
                (ts, run_id),
            )
            self._bump_revision(conn)
            return {
                "id": cur.lastrowid,
                "run_id": run_id,
                "seq": seq,
                "ts": ts,
                "kind": kind,
                "title": title,
                "payload": payload or {},
            }

    def list_events(self, run_id: str, limit: int = 400) -> list[dict[str, Any]]:
        """Return the latest `limit` events for `run_id` in chronological ascending `seq` order."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM run_events WHERE run_id = ? ORDER BY seq DESC LIMIT ?",
                (run_id, limit),
            ).fetchall()
            return [self._hydrate_event(r) for r in reversed(rows)]

    def list_events_since(self, last_event_id: int, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM run_events WHERE id > ? ORDER BY id ASC LIMIT ?",
                (last_event_id, limit),
            ).fetchall()
            return [self._hydrate_event(r) for r in rows]

    def latest_event_id(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM run_events").fetchone()
            return int(row["max_id"]) if row else 0

    @staticmethod
    def _hydrate_event(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
        except json.JSONDecodeError:
            d["payload"] = {}
        return d

    # --- Inter-agent Messages & Shared Contract Board ---

    def create_message(
        self,
        *,
        root_run_id: str,
        from_label: str,
        to_target: str,
        body: str,
        from_run_id: str | None = None,
        project_id: str | None = None,
        kind: str = "note",
    ) -> dict[str, Any]:
        msg_id = short_id("msg_")
        now = utc_now()
        with self.connect() as conn:
            resolved_proj_id = project_id
            if not resolved_proj_id:
                lookup_id = from_run_id or root_run_id
                if lookup_id:
                    prow = conn.execute(
                        "SELECT project_id FROM runs WHERE id = ? OR root_run_id = ? LIMIT 1",
                        (lookup_id, root_run_id),
                    ).fetchone()
                    if prow:
                        resolved_proj_id = str(prow["project_id"])
            conn.execute(
                """
                INSERT INTO messages (id, root_run_id, project_id, from_run_id, from_label, to_target, kind, body, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (msg_id, root_run_id, resolved_proj_id, from_run_id, from_label, to_target, kind, body, now),
            )
            self._bump_revision(conn)
            return {
                "id": msg_id,
                "root_run_id": root_run_id,
                "project_id": resolved_proj_id,
                "from_run_id": from_run_id,
                "from_label": from_label,
                "to_target": to_target,
                "kind": kind,
                "body": body,
                "read_at": None,
                "created_at": now,
            }

    def list_messages(
        self,
        *,
        root_run_id: str | None = None,
        project_id: str | None = None,
        to_target: str | None = None,
        unread_only: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if root_run_id:
            clauses.append("root_run_id = ?")
            params.append(root_run_id)
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if to_target:
            clauses.append("(to_target = ? OR to_target = 'all')")
            params.append(to_target)
        if unread_only:
            clauses.append("read_at IS NULL")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM messages {where} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def mark_messages_read(self, message_ids: list[str]) -> None:
        if not message_ids:
            return
        now = utc_now()
        placeholders = ", ".join("?" for _ in message_ids)
        with self.connect() as conn:
            cur = conn.execute(
                f"UPDATE messages SET read_at = ? WHERE id IN ({placeholders}) AND read_at IS NULL",
                (now, *message_ids),
            )
            if cur.rowcount > 0:
                self._bump_revision(conn)

    def set_board_entry(
        self,
        *,
        root_run_id: str,
        key: str,
        value: str,
        updated_by_label: str = "Director",
        updated_by_run_id: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO board_entries (root_run_id, key, value, updated_by_run_id, updated_by_label, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(root_run_id, key) DO UPDATE SET
                    value = excluded.value,
                    updated_by_run_id = excluded.updated_by_run_id,
                    updated_by_label = excluded.updated_by_label,
                    updated_at = excluded.updated_at
                """,
                (root_run_id, key, value, updated_by_run_id, updated_by_label, now),
            )
            self._bump_revision(conn)
            return {
                "root_run_id": root_run_id,
                "key": key,
                "value": value,
                "updated_by_run_id": updated_by_run_id,
                "updated_by_label": updated_by_label,
                "updated_at": now,
            }

    def list_board_entries(self, root_run_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if root_run_id:
                rows = conn.execute(
                    "SELECT * FROM board_entries WHERE root_run_id = ? ORDER BY key ASC LIMIT ?",
                    (root_run_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM board_entries ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def latest_comms_watermark(self) -> tuple[str, str]:
        """Return `(latest_message_key, latest_board_key)` so SSE never saturates on message count."""
        with self.connect() as conn:
            mrow = conn.execute(
                "SELECT id, created_at FROM messages ORDER BY created_at DESC, id DESC LIMIT 1"
            ).fetchone()
            brow = conn.execute(
                "SELECT root_run_id || ':' || key || ':' || updated_at AS wm FROM board_entries ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            m_wm = f"{mrow['created_at']}:{mrow['id']}" if mrow else ""
            b_wm = str(brow["wm"]) if brow else ""
            return (m_wm, b_wm)

    def latest_kanban_watermark(self) -> str:
        """Return an O(1) indexed signature for kanban columns + run updates (no full-table row scan)."""
        with self.connect() as conn:
            c_agg = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(MAX(created_at), '') AS last_ts, COALESCE(SUM(position), 0) AS pos_sum FROM kanban_columns"
            ).fetchone()
            r_agg = conn.execute(
                """
                SELECT COUNT(*) AS cnt,
                       COALESCE(MAX(updated_at), '') AS last_ts,
                       COALESCE(SUM(archived_from_office), 0) AS arch_sum,
                       COALESCE(SUM(CASE WHEN resolution_status IS NOT NULL THEN 1 ELSE 0 END), 0) AS res_sum
                FROM runs
                """
            ).fetchone()
            p_agg = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(MAX(last_seen_at), '') AS last_ts FROM projects"
            ).fetchone()
            c_sig = f"{c_agg['cnt']}:{c_agg['last_ts']}:{c_agg['pos_sum']}" if c_agg else "0::0"
            r_sig = (
                f"{r_agg['cnt']}:{r_agg['last_ts']}:{r_agg['arch_sum']}:{r_agg['res_sum']}"
                if r_agg
                else "0::0:0"
            )
            p_sig = f"{p_agg['cnt']}:{p_agg['last_ts']}" if p_agg else "0:"
            rev = self._read_revision(conn)
            return f"{rev}|{c_sig}|{r_sig}|{p_sig}"

    def _build_sse_payload_in_conn(
        self,
        conn: sqlite3.Connection,
        *,
        runs_limit: int = 100,
        history_project: str | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        runs = self._dashboard_runs(conn, limit=runs_limit, history_project=history_project, offset=offset)
        proj_rows = conn.execute(
            """
            SELECT p.*,
                   COUNT(r.id) AS total_runs,
                   SUM(CASE WHEN r.status IN ('running', 'starting') THEN 1 ELSE 0 END) AS active_runs,
                   COALESCE(SUM(r.cost_usd), 0.0) AS total_api_cost_usd,
                   COALESCE(SUM(r.estimated_equivalent_usd), 0.0) AS total_equiv_usd
            FROM projects p
            LEFT JOIN runs r ON r.project_id = p.id
            GROUP BY p.id
            ORDER BY p.last_seen_at DESC
            """
        ).fetchall()
        msg_rows = conn.execute(
            "SELECT * FROM messages ORDER BY created_at DESC LIMIT 80"
        ).fetchall()
        board_rows = conn.execute(
            "SELECT * FROM board_entries ORDER BY updated_at DESC LIMIT 120"
        ).fetchall()
        kcol_rows = conn.execute(
            "SELECT * FROM kanban_columns ORDER BY position ASC, created_at ASC"
        ).fetchall()
        return {
            "runs": runs,
            "projects": [self._hydrate_project(r) for r in proj_rows],
            "messages": [dict(r) for r in reversed(msg_rows)],
            "board": [dict(r) for r in board_rows],
            "kanban_columns": [self._hydrate_kanban_col(r) for r in kcol_rows],
        }

    def get_sse_snapshot(
        self,
        *,
        runs_limit: int = 100,
        history_project: str | None = None,
        offset: int = 0,
    ) -> tuple[int, int, dict[str, Any]]:
        """Read initial SSE snapshot + `(last_event_id, revision)` inside a single MVCC WAL snapshot."""
        with self.connect() as conn:
            conn.execute("BEGIN DEFERRED")
            rev = self._read_revision(conn)
            epoch = self._read_db_epoch(conn)
            ev_row = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM run_events").fetchone()
            last_id = int(ev_row["max_id"]) if ev_row else 0
            payload = self._build_sse_payload_in_conn(
                conn, runs_limit=runs_limit, history_project=history_project, offset=offset
            )
            payload["last_event_id"] = last_id
            payload["revision"] = rev
            payload["db_epoch"] = epoch
            return last_id, rev, payload

    def poll_sse_delta(
        self,
        last_event_id: int,
        last_revision: int,
        *,
        runs_limit: int = 100,
        history_project: str | None = None,
        offset: int = 0,
    ) -> tuple[int, int, dict[str, Any] | None]:
        """O(1) revision/event check in one MVCC snapshot; builds lightweight SSE payload only when changed."""
        with self.connect() as conn:
            conn.execute("BEGIN DEFERRED")
            rev = self._read_revision(conn)
            epoch = self._read_db_epoch(conn)
            ev_row = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM run_events").fetchone()
            max_ev_id = int(ev_row["max_id"]) if ev_row else 0
            reset_detected = rev < last_revision or max_ev_id < last_event_id
            if not reset_detected and rev == last_revision and max_ev_id <= last_event_id:
                return last_event_id, last_revision, None
            effective_since = 0 if reset_detected else last_event_id
            event_rows = conn.execute(
                "SELECT * FROM run_events WHERE id > ? ORDER BY id ASC LIMIT 100",
                (effective_since,),
            ).fetchall()
            new_events = [self._hydrate_event(r) for r in event_rows]
            next_id = int(new_events[-1]["id"]) if new_events else (0 if reset_detected else last_event_id)
            payload = self._build_sse_payload_in_conn(
                conn, runs_limit=runs_limit, history_project=history_project, offset=offset
            )
            payload["events"] = new_events
            payload["last_event_id"] = next_id
            payload["revision"] = rev
            payload["db_epoch"] = epoch
            return next_id, rev, payload

    # --- Dynamic Kanban Columns & Office Archiving ---

    def ensure_default_kanban_columns(self, project_id: str) -> None:
        now = utc_now()
        with self.connect() as conn:
            self._seed_default_kanban_columns(conn, project_id, now)

    def list_kanban_columns(self, project_id: str | None = None) -> list[dict[str, Any]]:
        """Read-only listing of Kanban columns (seeding happens only on upsert_project/init_schema)."""
        with self.connect() as conn:
            if project_id:
                rows = conn.execute(
                    """
                    SELECT * FROM kanban_columns
                    WHERE project_id = ?
                    ORDER BY position ASC, created_at ASC
                    """,
                    (project_id,),
                ).fetchall()
                return [self._hydrate_kanban_col(r) for r in rows]

            rows = conn.execute(
                """
                SELECT * FROM kanban_columns
                ORDER BY position ASC, created_at ASC
                """
            ).fetchall()
            return [self._hydrate_kanban_col(r) for r in rows]

    @staticmethod
    def _hydrate_kanban_col(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["is_system"] = bool(d.get("is_system", 0))
        return d

    def create_kanban_column(
        self,
        *,
        project_id: str,
        title: str,
        subtitle: str = "",
        color: str = "indigo",
        slug: str | None = None,
        position: int | None = None,
        created_by: str = "User",
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Column title cannot be empty.")
        col_slug = _slugify_column(slug or clean_title)
        col_color = color if color in ALLOWED_KANBAN_COLORS else "indigo"
        now = utc_now()

        with self.connect() as conn:
            self._seed_default_kanban_columns(conn, project_id, now)
            existing = conn.execute(
                "SELECT * FROM kanban_columns WHERE project_id = ? AND slug = ?",
                (project_id, col_slug),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE kanban_columns
                    SET title = ?, subtitle = ?, color = ?
                    WHERE id = ?
                    """,
                    (clean_title, subtitle.strip(), col_color, existing["id"]),
                )
                self._bump_revision(conn)
                updated = conn.execute(
                    "SELECT * FROM kanban_columns WHERE id = ?",
                    (existing["id"],),
                ).fetchone()
                return self._hydrate_kanban_col(updated)

            if position is None:
                max_custom = conn.execute(
                    """
                    SELECT MAX(position) AS m FROM kanban_columns
                    WHERE project_id = ? AND slug != 'done'
                    """,
                    (project_id,),
                ).fetchone()
                base_pos = int(max_custom["m"]) if max_custom and max_custom["m"] is not None else 30
                pos = min(39, base_pos + 2) if base_pos < 39 else base_pos + 1
                conn.execute(
                    "UPDATE kanban_columns SET position = ? WHERE project_id = ? AND slug = 'done' AND position <= ?",
                    (pos + 10, project_id, pos),
                )
            else:
                pos = int(position)

            cid = short_id("kcol_")
            conn.execute(
                """
                INSERT INTO kanban_columns
                (id, project_id, slug, title, subtitle, color, position, is_system, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (cid, project_id, col_slug, clean_title, subtitle.strip(), col_color, pos, created_by, now),
            )
            self._bump_revision(conn)
            row = conn.execute("SELECT * FROM kanban_columns WHERE id = ?", (cid,)).fetchone()
            return self._hydrate_kanban_col(row)

    def delete_kanban_column(self, column_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM kanban_columns WHERE id = ?", (column_id,)).fetchone()
            if not row:
                raise KeyError(f"Column not found: {column_id}")
            if row["is_system"]:
                raise ValueError("System base columns cannot be deleted.")
            conn.execute(
                "UPDATE runs SET kanban_column = NULL, updated_at = ? WHERE project_id = ? AND kanban_column = ?",
                (utc_now(), row["project_id"], row["slug"]),
            )
            conn.execute("DELETE FROM kanban_columns WHERE id = ?", (column_id,))
            self._bump_revision(conn)
            return self._hydrate_kanban_col(row)

    def move_run_kanban_column(self, run_id: str, column_slug: str | None) -> dict[str, Any] | None:
        clean_slug = (column_slug or "").strip() or None
        if clean_slug == "auto":
            clean_slug = None
        existing = self.get_run(run_id)
        if not existing:
            return None
        if clean_slug == "done" and existing.get("status") in {"failed", "killed"}:
            raise ValueError(
                "Cannot move a failed or killed run to 'done'. "
                "Use `resolve_failed_run` / `pm resolve` or `--supersedes` to mark it as 'superseded' or 'dismissed'."
            )
        return self.update_run(run_id, {"kanban_column": clean_slug})

    def set_run_archived(self, run_id: str, archived: bool = True) -> dict[str, Any] | None:
        return self.update_run(run_id, {"archived_from_office": 1 if archived else 0})

    # --- External / Native Subagent & Director Activity Tracking ---

    def get_active_director_run(
        self,
        project_id: str,
        *,
        exclude_run_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Return the active executive/Director run for a project, if one is currently running/queued."""
        placeholders = ",".join("?" for _ in EXECUTIVE_ROLE_NAMES)
        params: list[Any] = [project_id, *sorted(EXECUTIVE_ROLE_NAMES)]
        extra_clause = ""
        if exclude_run_id:
            extra_clause = " AND id != ?"
            params.append(exclude_run_id)
        with self.connect() as conn:
            row = conn.execute(
                f"""
                SELECT * FROM runs
                WHERE project_id = ?
                  AND archived_from_office = 0
                  AND status IN ('queued', 'starting', 'running')
                  AND COALESCE(kanban_column, '') != 'done'
                  AND LOWER(TRIM(role_name)) IN ({placeholders})
                  {extra_clause}
                ORDER BY started_at ASC
                LIMIT 1
                """,
                params,
            ).fetchone()
        return dict(row) if row else None

    def register_external_run(
        self,
        *,
        project_path: str | Path,
        task_title: str,
        role_name: str = "",
        origin: str = "",
        provider: str = "agy",
        model: str = "",
        effort: str = "",
        billing_type: str = "",
        prompt: str = "",
        caller_label: str = "Director",
        root_run_id: str | None = None,
        parent_run_id: str | None = None,
        kanban_column: str | None = None,
        branch_name: str | None = None,
        supersedes_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Register direct Director work (e.g. Phase 0 Infra/Docker/Setup) or a native subagent into Kanban & Office.

        Enforces single active Director per project:
        - Empty role_name is inferred into a concrete specialist role (never silently 'director').
        - Subagents (`origin='subagent'`) can never assume an executive 'director' role.
        - If an active Director run already exists in the project, any additional run requesting
          an executive role is automatically reclassified to its inferred specialist department
          and linked under the active Director so the 2D Office never spawns duplicate Directors.
        """
        proj = self.upsert_project(project_path)
        raw_role = (role_name or "").strip()
        role_low = raw_role.lower()
        clean_origin = origin if origin in ALLOWED_RUN_ORIGINS else ("director" if role_low in EXECUTIVE_ROLE_NAMES else "subagent")

        reclassified_from: str | None = None
        reclassified_reason: str | None = None
        effective_parent_id = parent_run_id

        if not raw_role:
            raw_role = infer_specialist_role(task_title, prompt)
            role_low = raw_role.lower()
        elif clean_origin == "subagent" and role_low in EXECUTIVE_ROLE_NAMES:
            reclassified_from = raw_role
            raw_role = infer_specialist_role(task_title, prompt)
            role_low = raw_role.lower()
            reclassified_reason = (
                f"A native subagent cannot use executive role '{reclassified_from}'; "
                f"automatically reclassified as '{raw_role}'."
            )
        elif role_low in EXECUTIVE_ROLE_NAMES:
            active_director = self.get_active_director_run(proj["id"])
            if active_director:
                reclassified_from = raw_role
                raw_role = infer_specialist_role(task_title, prompt)
                role_low = raw_role.lower()
                if not effective_parent_id:
                    effective_parent_id = active_director["id"]
                reclassified_reason = (
                    f"An active Director ({active_director['id']}) already exists; "
                    f"subtask automatically reclassified as '{raw_role}' under that Director."
                )

        depth = 0
        effective_root = root_run_id
        if effective_parent_id:
            parent = self.get_run(effective_parent_id)
            if parent:
                effective_root = parent["root_run_id"]
                depth = int(parent.get("depth", 0)) + 1
        elif clean_origin == "subagent" and effective_root:
            depth = 1

        clean_supersedes = (supersedes_run_id or "").strip() or None
        preview_tag = "Direct Director Activity" if clean_origin == "director" else "Supervised Native Subagent"
        clean_provider = provider.strip().lower() or "agy"
        clean_model = model.strip()
        from .config import load_roster
        from .model_identity import resolve_model_identity

        roster_providers = (load_roster().get("providers") or {})
        prov_cfg = roster_providers.get(clean_provider) if isinstance(roster_providers, dict) else None
        cfg_billing = str(prov_cfg.get("billing") or "").strip().lower() if isinstance(prov_cfg, dict) else ""
        resolved_billing = (
            billing_type.strip().lower()
            if billing_type.strip().lower() in {"subscription", "api"}
            else (
                cfg_billing
                if cfg_billing in {"subscription", "api"}
                else ("api" if clean_provider in {"opencode", "openrouter", "lutheos", "openuncensored"} else "subscription")
            )
        )
        clean_effort = effort.strip().lower()
        base_ident = resolve_model_identity(clean_provider, clean_model, effective_effort=clean_effort or None) if clean_model else None
        effective_eff = clean_effort or (base_ident.fixed_effort if base_ident and base_ident.fixed_effort else "")
        inferred_tier = base_ident.task_tier if base_ident else ""
        run = self.create_run(
            {
                "project_id": proj["id"],
                "root_run_id": effective_root,
                "parent_run_id": effective_parent_id,
                "depth": depth,
                "caller_label": caller_label,
                "role_name": raw_role,
                "provider": clean_provider,
                "model": clean_model,
                "effort": clean_effort,
                "effective_effort": effective_eff,
                "task_tier": inferred_tier,
                "mode": "external",
                "isolation": "external",
                "billing_type": resolved_billing,
                "task_title": task_title.strip()[:200],
                "prompt": prompt.strip() or task_title.strip(),
                "command_preview": f"[{preview_tag}] {raw_role} · {task_title.strip()[:120]}",
                "status": "running",
                "execution_started_at": utc_now(),
                "branch_name": branch_name,
                "kanban_column": kanban_column,
                "origin": clean_origin,
                "autonomy_profile": proj.get("autonomy_profile", "project_autonomous"),
                "supersedes_run_id": clean_supersedes,
            }
        )
        if clean_supersedes:
            self.append_event(
                clean_supersedes, "status", f"Retry launched ({run['id']})",
                {"retry_run_id": run["id"], "resolution_status": "retried"},
            )
        event_payload: dict[str, Any] = {"origin": clean_origin, "role_name": raw_role}
        if reclassified_from:
            event_payload["reclassified_from"] = reclassified_from
            event_payload["reclassified_reason"] = reclassified_reason
        self.append_event(
            run["id"],
            "status",
            f"Started ({preview_tag} · {raw_role}): {task_title.strip()[:110]}",
            event_payload,
        )
        created = self.get_run(run["id"]) or run
        if reclassified_from:
            created["role_reclassified_from"] = reclassified_from
            created["role_reclassified_reason"] = reclassified_reason
        return created

    def update_external_run(
        self,
        run_id: str,
        *,
        progress_note: str = "",
        task_title: str | None = None,
        role_name: str | None = None,
        kanban_column: str | None = None,
        summary: str | None = None,
        git_diff_stat: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cached_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Update progress, title, column, or metrics of a tracked Director/subagent activity."""
        existing = self.get_run(run_id)
        if not existing:
            raise KeyError(f"Run not found: {run_id}")

        updates: dict[str, Any] = {}
        if task_title is not None and task_title.strip():
            updates["task_title"] = task_title.strip()[:200]
        if role_name is not None and role_name.strip():
            candidate_role = role_name.strip()
            if candidate_role.lower() in EXECUTIVE_ROLE_NAMES:
                other_director = self.get_active_director_run(existing["project_id"], exclude_run_id=run_id)
                if existing.get("origin") == "subagent" or other_director is not None:
                    candidate_role = infer_specialist_role(
                        updates.get("task_title") or existing.get("task_title", ""),
                        existing.get("prompt", ""),
                    )
            updates["role_name"] = candidate_role
        if kanban_column is not None:
            clean_col = kanban_column.strip()
            updates["kanban_column"] = None if clean_col in ("", "auto") else clean_col
        if summary is not None:
            updates["summary"] = summary[:12_000]
        if git_diff_stat is not None:
            updates["git_diff_stat"] = git_diff_stat[:8_000]
        if input_tokens is not None:
            updates["input_tokens"] = max(0, int(input_tokens))
        if output_tokens is not None:
            updates["output_tokens"] = max(0, int(output_tokens))
        if cached_tokens is not None:
            updates["cached_tokens"] = max(0, int(cached_tokens))

        if updates:
            self.update_run(run_id, updates)
        if progress_note.strip():
            self.append_event(run_id, "status", progress_note.strip()[:160], {"progress": progress_note.strip()})
        return self.get_run(run_id) or existing

    def complete_external_run(
        self,
        run_id: str,
        *,
        status: str = "done",
        summary: str = "",
        error_message: str = "",
        git_diff_stat: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cached_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Mark a tracked Director/subagent activity as done/failed/killed so Office & Kanban update live."""
        existing = self.get_run(run_id)
        if not existing:
            raise KeyError(f"Run not found: {run_id}")
        if existing.get("origin") not in {"director", "subagent"} and existing.get("isolation") != "external":
            raise ValueError(
                f"Run {run_id} is a delegated worker (origin={existing.get('origin')}) and cannot be closed with complete_external_run."
            )
        if existing.get("status") not in ACTIVE_RUN_STATUSES_SET:
            raise ValueError(
                f"External run {run_id} is already in terminal status '{existing.get('status')}'."
            )

        final_status = status if status in {"done", "failed", "killed"} else "done"
        finished_iso = utc_now()
        duration_ms = int(existing.get("duration_ms") or 0)
        try:
            started_dt = datetime.fromisoformat(existing["started_at"])
            finished_dt = datetime.fromisoformat(finished_iso)
            duration_ms = max(0, int((finished_dt - started_dt).total_seconds() * 1000))
        except Exception:
            pass

        in_tok = int(input_tokens) if input_tokens is not None else int(existing.get("input_tokens") or 0)
        out_tok = int(output_tokens) if output_tokens is not None else int(existing.get("output_tokens") or 0)
        cache_tok = int(cached_tokens) if cached_tokens is not None else int(existing.get("cached_tokens") or 0)

        from .config import load_custom_pricing
        from .pricing import compute_cost

        cost = compute_cost(
            model=str(existing.get("model") or ""),
            provider_id=str(existing.get("provider") or ""),
            billing_type=str(existing.get("billing_type") or "subscription"),
            input_tokens=in_tok,
            output_tokens=out_tok,
            cached_tokens=cache_tok,
            custom_pricing=load_custom_pricing(),
        )

        payload: dict[str, Any] = {
            "status": final_status,
            "finished_at": finished_iso,
            "duration_ms": duration_ms,
            "exit_code": 0 if final_status == "done" else 1,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cached_tokens": cache_tok,
            "cost_usd": cost.cost_usd,
            "estimated_equivalent_usd": cost.estimated_equivalent_usd,
            "cost_source": cost.cost_source,
            "pricing_snapshot_json": cost.snapshot_json(),
            "summary": (summary or existing.get("summary") or "")[:12_000],
            "error_message": (error_message or "")[:2000] if final_status != "done" else "",
        }
        if git_diff_stat is not None:
            payload["git_diff_stat"] = git_diff_stat[:8_000]

        updated = self.finalize_run(run_id, payload)
        effective_final = updated["status"] if updated else final_status
        if effective_final == "done":
            # Ensure card returns cleanly to Completed even if it was parked in a custom column
            self.update_run(run_id, {"kanban_column": "done"})
            self.auto_resolve_superseded_runs(run_id, allow_matching_title_heuristic=True)
        self.append_event(
            run_id,
            "done" if final_status == "done" else "error",
            f"Actividad finalizada: {final_status} ({duration_ms / 1000:.1f}s)",
            {"status": final_status, "summary_preview": (summary or "")[:240]},
        )
        return self.get_run(run_id) or updated or existing

    # --- Lessons ---

    def create_lesson(
        self,
        *,
        project_id: str,
        title: str,
        root_cause: str,
        rule_snippet: str,
        run_id: str | None = None,
        scope: str = "project",
    ) -> dict[str, Any]:
        lid = short_id("les_")
        now = utc_now()
        clean_scope = "global" if scope == "global" else "project"
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO lessons
                (id, project_id, run_id, title, root_cause, rule_snippet, scope, applied_to_agents_md, applied_global, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?)
                """,
                (lid, project_id, run_id, title, root_cause, rule_snippet, clean_scope, now),
            )
            self._bump_revision(conn)
            return {
                "id": lid,
                "project_id": project_id,
                "run_id": run_id,
                "title": title,
                "root_cause": root_cause,
                "rule_snippet": rule_snippet,
                "scope": clean_scope,
                "applied_to_agents_md": False,
                "applied_global": False,
                "created_at": now,
            }

    def list_lessons(
        self,
        project_id: str | None = None,
        *,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        if project_id:
            if include_global:
                where = "WHERE (l.project_id = ? OR l.scope = 'global')"
            else:
                where = "WHERE l.project_id = ?"
            params: tuple[Any, ...] = (project_id,)
        else:
            where = ""
            params = ()
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT l.*, p.name AS project_name, p.root_path AS project_root_path
                FROM lessons l
                JOIN projects p ON p.id = l.project_id
                {where}
                ORDER BY l.created_at DESC
                """,
                params,
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["applied_to_agents_md"] = bool(d.get("applied_to_agents_md", 0))
                d["applied_global"] = bool(d.get("applied_global", 0))
                d["scope"] = d.get("scope") or "project"
                out.append(d)
            return out

    def get_lesson(self, lesson_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT l.*, p.name AS project_name, p.root_path AS project_root_path
                FROM lessons l
                JOIN projects p ON p.id = l.project_id
                WHERE l.id = ?
                """,
                (lesson_id,),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["applied_to_agents_md"] = bool(d.get("applied_to_agents_md", 0))
            d["applied_global"] = bool(d.get("applied_global", 0))
            d["scope"] = d.get("scope") or "project"
            return d

    def mark_lesson_applied(self, lesson_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE lessons SET applied_to_agents_md = 1 WHERE id = ?",
                (lesson_id,),
            )
            self._bump_revision(conn)

    def mark_lesson_applied_global(self, lesson_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE lessons SET scope = 'global', applied_global = 1 WHERE id = ?",
                (lesson_id,),
            )
            self._bump_revision(conn)

    def search_lessons(
        self,
        query: str = "",
        *,
        project_id: str | None = None,
        include_global: bool = True,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Search global + current-project lessons via FTS5 (strictly isolating private lessons of other projects)."""
        safe_limit = max(1, min(int(limit or 5), 25))
        if project_id:
            if include_global:
                scope_sql = "(l.project_id = ? OR l.scope = 'global')"
            else:
                scope_sql = "(l.project_id = ?)"
            scope_params: tuple[Any, ...] = (project_id,)
        else:
            # Without an explicit project, ONLY return global lessons so private project lessons never leak.
            scope_sql = "(l.scope = 'global')"
            scope_params = ()

        tokens = re.findall(r"[0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ_]{2,}", (query or "").strip())
        if not tokens:
            with self.connect() as conn:
                order_sql = (
                    "CASE WHEN l.project_id = ? THEN 0 ELSE 1 END, l.created_at DESC"
                    if project_id
                    else "l.created_at DESC"
                )
                order_params: tuple[Any, ...] = (project_id,) if project_id else ()
                rows = conn.execute(
                    f"""
                    SELECT l.*, p.name AS project_name, p.root_path AS project_root_path
                    FROM lessons l
                    JOIN projects p ON p.id = l.project_id
                    WHERE {scope_sql}
                    ORDER BY {order_sql}
                    LIMIT ?
                    """,
                    (*scope_params, *order_params, safe_limit),
                ).fetchall()
                return [self._format_lesson_row(r, caller_project_id=project_id) for r in rows]

        with self.connect() as conn:
            if getattr(self, "_fts5_available", False):
                fts_expr = " OR ".join(f'"{t}"*' for t in tokens[:12])
                order_sql = (
                    "CASE WHEN l.project_id = ? THEN 0 ELSE 1 END, bm25(lessons_fts, 0.0, 3.0, 1.5, 2.5) ASC, l.created_at DESC"
                    if project_id
                    else "bm25(lessons_fts, 0.0, 3.0, 1.5, 2.5) ASC, l.created_at DESC"
                )
                order_params = (project_id,) if project_id else ()
                try:
                    rows = conn.execute(
                        f"""
                        SELECT l.*, p.name AS project_name, p.root_path AS project_root_path
                        FROM lessons_fts
                        JOIN lessons l ON l.id = lessons_fts.lesson_id
                        JOIN projects p ON p.id = l.project_id
                        WHERE lessons_fts MATCH ? AND {scope_sql}
                        ORDER BY {order_sql}
                        LIMIT ?
                        """,
                        (fts_expr, *scope_params, *order_params, safe_limit),
                    ).fetchall()
                    return [self._format_lesson_row(r, caller_project_id=project_id) for r in rows]
                except sqlite3.OperationalError:
                    pass

            # Safe parameterized LIKE fallback if FTS5 is unavailable
            like_clauses = " OR ".join(
                "(l.title LIKE ? OR l.root_cause LIKE ? OR l.rule_snippet LIKE ?)" for _ in tokens[:8]
            )
            like_params: list[Any] = []
            for tok in tokens[:8]:
                pat = f"%{tok}%"
                like_params.extend([pat, pat, pat])
            order_sql = (
                "CASE WHEN l.project_id = ? THEN 0 ELSE 1 END, l.created_at DESC"
                if project_id
                else "l.created_at DESC"
            )
            order_params = (project_id,) if project_id else ()
            rows = conn.execute(
                f"""
                SELECT l.*, p.name AS project_name, p.root_path AS project_root_path
                FROM lessons l
                JOIN projects p ON p.id = l.project_id
                WHERE ({like_clauses}) AND {scope_sql}
                ORDER BY {order_sql}
                LIMIT ?
                """,
                (*like_params, *scope_params, *order_params, safe_limit),
            ).fetchall()
            return [self._format_lesson_row(r, caller_project_id=project_id) for r in rows]

    @staticmethod
    def _format_lesson_row(row: sqlite3.Row, *, caller_project_id: str | None = None) -> dict[str, Any]:
        d = dict(row)
        d["applied_to_agents_md"] = bool(d.get("applied_to_agents_md", 0))
        d["applied_global"] = bool(d.get("applied_global", 0))
        d["scope"] = d.get("scope") or "project"
        if d["scope"] == "global" and d.get("project_id") != caller_project_id:
            d["project_id"] = "global"
            d["run_id"] = None
            d["project_name"] = "Global"
            d["project_root_path"] = ""
        return d

    def get_paid_api_spend_today_usd(self, *, since_iso: str | None = None) -> float:
        """Return total paid-API (`billing_type = 'api'`) USD spend active or completed since UTC start of today."""
        cutoff = since_iso or datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(CASE WHEN cost_usd > 0 THEN cost_usd ELSE 0.0 END), 0.0) AS spent
                FROM runs
                WHERE billing_type = 'api'
                  AND COALESCE(finished_at, execution_started_at, NULLIF(updated_at, ''), started_at) >= ?
                """,
                (cutoff,),
            ).fetchone()
            return round(float((row["spent"] if row else 0.0) or 0.0), 6)

    # --- Mission tree & Usage/Cost analytics ---

    def get_tree_budget_status(
        self,
        root_run_id: str,
        *,
        exclude_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Exclude only the current run's spend when merging live metrics, never its cap."""
        with self.connect() as conn:
            return self._tree_budget_in_conn(conn, root_run_id, exclude_run_id)

    @staticmethod
    def _tree_budget_in_conn(
        conn: sqlite3.Connection, root_run_id: str, exclude_run_id: str | None = None,
    ) -> dict[str, Any]:
        row = conn.execute(
            """
            SELECT
                MIN(max_budget_usd) FILTER (WHERE max_budget_usd > 0) AS cap,
                COALESCE(SUM(cost_usd) FILTER (WHERE billing_type = 'api' AND id IS NOT ?), 0.0) AS api_spend,
                COALESCE(SUM(estimated_equivalent_usd) FILTER (WHERE id IS NOT ?), 0.0) AS equiv_spend,
                COALESCE(SUM(CASE WHEN billing_type = 'api' THEN cost_usd ELSE estimated_equivalent_usd END)
                         FILTER (WHERE id IS NOT ?), 0.0) AS tracked_spend
            FROM runs WHERE root_run_id = ?
            """,
            (exclude_run_id, exclude_run_id, exclude_run_id, root_run_id),
        ).fetchone()
        cap = float(row["cap"]) if row and row["cap"] is not None else None
        api_spend = round(float(row["api_spend"] or 0.0), 6) if row else 0.0
        equiv_spend = round(float(row["equiv_spend"] or 0.0), 6) if row else 0.0
        spent = round(float(row["tracked_spend"] or 0.0), 6) if row else 0.0
        if cap is None or cap <= 0:
            return {
                "root_run_id": root_run_id,
                "max_budget_usd": None,
                "spent_usd": spent,
                "api_spend_usd": api_spend,
                "equiv_spend_usd": equiv_spend,
                "pct": 0.0,
                "status": "unlimited",
            }
        pct = round((spent / cap) * 100.0, 1)
        status = "exceeded" if spent >= cap else ("warning" if pct >= 80.0 else "ok")
        return {
            "root_run_id": root_run_id,
            "max_budget_usd": cap,
            "spent_usd": spent,
            "api_spend_usd": api_spend,
            "equiv_spend_usd": equiv_spend,
            "pct": pct,
            "status": status,
        }

    def get_mission_tree(self, root_run_id: str, *, light: bool = False) -> dict[str, Any]:
        runs = self.list_runs(root_run_id=root_run_id, limit=200, light=light)
        runs_asc = list(reversed(runs))
        messages = self.list_messages(root_run_id=root_run_id, limit=200)
        board = self.list_board_entries(root_run_id=root_run_id)
        budget = self.get_tree_budget_status(root_run_id)
        return {
            "root_run_id": root_run_id,
            "runs": runs_asc,
            "messages": messages,
            "board": board,
            "budget": budget,
            "totals": {
                "run_count": len(runs_asc),
                "input_tokens": sum(r["input_tokens"] for r in runs_asc),
                "output_tokens": sum(r["output_tokens"] for r in runs_asc),
                "cached_tokens": sum(r["cached_tokens"] for r in runs_asc),
                "api_cost_usd": round(sum(r["cost_usd"] for r in runs_asc), 6),
                "estimated_equivalent_usd": round(
                    sum(r["estimated_equivalent_usd"] for r in runs_asc), 6
                ),
            },
        }

    # --- Reusable Team Pipeline Templates ---

    @staticmethod
    def _hydrate_template(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["is_builtin"] = bool(d.get("is_builtin", 0))
        for src, dst in (
            ("steps_json", "steps"),
            ("kanban_columns_json", "kanban_columns"),
            ("board_agreements_json", "board_agreements"),
        ):
            try:
                d[dst] = json.loads(d.pop(src, "[]") or "[]")
            except json.JSONDecodeError:
                d[dst] = []
        return d

    def list_templates(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mission_templates ORDER BY is_builtin DESC, created_at DESC"
            ).fetchall()
            return [self._hydrate_template(r) for r in rows]

    def get_template(self, template_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM mission_templates WHERE id = ?",
                (template_id,),
            ).fetchone()
            return self._hydrate_template(row) if row else None

    def create_template(
        self,
        *,
        name: str,
        description: str = "",
        category: str = "custom",
        default_budget_usd: float | None = None,
        steps: list[dict[str, Any]],
        kanban_columns: list[dict[str, Any]] | None = None,
        board_agreements: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Template name cannot be empty.")
        if not steps:
            raise ValueError("Template must include at least one step/agent.")
        tid = short_id("tpl_")
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO mission_templates
                (id, name, description, category, default_budget_usd, steps_json, kanban_columns_json, board_agreements_json, is_builtin, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    tid,
                    clean_name,
                    description.strip(),
                    (category or "custom").strip()[:40],
                    float(default_budget_usd) if default_budget_usd is not None else None,
                    json.dumps(steps, ensure_ascii=False),
                    json.dumps(kanban_columns or [], ensure_ascii=False),
                    json.dumps(board_agreements or [], ensure_ascii=False),
                    now,
                ),
            )
            self._bump_revision(conn)
            row = conn.execute("SELECT * FROM mission_templates WHERE id = ?", (tid,)).fetchone()
            return self._hydrate_template(row)

    def delete_template(self, template_id: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM mission_templates WHERE id = ?", (template_id,)).fetchone()
            if not row:
                raise KeyError(f"Template not found: {template_id}")
            if row["is_builtin"]:
                raise ValueError("Built-in system templates cannot be deleted.")
            conn.execute("DELETE FROM mission_templates WHERE id = ?", (template_id,))
            self._bump_revision(conn)
            return self._hydrate_template(row)

    def get_usage_summary(
        self,
        *,
        project_id: str | None = None,
        days: int = 30,
        search: str = "",
        provider: str | None = None,
        offset: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        since = (datetime.now(UTC) - timedelta(days=max(1, days))).isoformat()
        clauses = ["r.started_at >= ?"]
        params: list[Any] = [since]
        if project_id:
            clauses.append("r.project_id = ?")
            params.append(project_id)
        where = "WHERE " + " AND ".join(clauses)

        with self.connect() as conn:
            conn.execute("BEGIN DEFERRED")
            totals_row = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_runs,
                    COALESCE(SUM(r.input_tokens), 0) AS total_input_tokens,
                    COALESCE(SUM(r.output_tokens), 0) AS total_output_tokens,
                    COALESCE(SUM(r.cached_tokens), 0) AS total_cached_tokens,
                    COALESCE(SUM(CASE WHEN r.billing_type = 'api' THEN r.cost_usd ELSE 0.0 END), 0.0) AS api_spend_usd,
                    COALESCE(SUM(r.cost_usd) FILTER (WHERE r.billing_type = 'api' AND r.cost_source = 'reported'), 0.0) AS api_reported_usd,
                    COALESCE(SUM(r.cost_usd) FILTER (WHERE r.billing_type = 'api' AND r.cost_source = 'estimated_api'), 0.0) AS api_estimated_usd,
                    COUNT(*) FILTER (WHERE r.billing_type = 'api' AND r.cost_source NOT IN ('reported', 'estimated_api')) AS api_unknown_runs,
                    COALESCE(SUM(CASE WHEN r.billing_type = 'subscription' THEN r.estimated_equivalent_usd ELSE 0.0 END), 0.0) AS subscription_equiv_usd,
                    COALESCE(SUM(r.estimated_equivalent_usd), 0.0) AS total_equivalent_usd,
                    COALESCE(SUM(r.duration_ms), 0) AS total_duration_ms
                FROM runs r
                {where}
                """,
                params,
            ).fetchone()

            by_provider = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT
                        r.provider,
                        r.billing_type,
                        COUNT(*) AS run_count,
                        COALESCE(SUM(r.input_tokens), 0) AS input_tokens,
                        COALESCE(SUM(r.output_tokens), 0) AS output_tokens,
                        COALESCE(SUM(r.cached_tokens), 0) AS cached_tokens,
                        COALESCE(SUM(r.cost_usd), 0.0) AS api_spend_usd,
                        COALESCE(SUM(r.estimated_equivalent_usd), 0.0) AS estimated_equivalent_usd,
                        COALESCE(SUM(r.duration_ms), 0) AS duration_ms
                    FROM runs r
                    {where}
                    GROUP BY r.provider, r.billing_type
                    ORDER BY estimated_equivalent_usd DESC, run_count DESC
                    """,
                    params,
                ).fetchall()
            ]

            by_model = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT
                        r.provider,
                        r.model,
                        r.billing_type,
                        COUNT(*) AS run_count,
                        COALESCE(SUM(r.input_tokens), 0) AS input_tokens,
                        COALESCE(SUM(r.output_tokens), 0) AS output_tokens,
                        COALESCE(SUM(r.cached_tokens), 0) AS cached_tokens,
                        COALESCE(SUM(r.cost_usd), 0.0) AS api_spend_usd,
                        COALESCE(SUM(r.estimated_equivalent_usd), 0.0) AS estimated_equivalent_usd
                    FROM runs r
                    {where}
                    GROUP BY r.provider, r.model, r.billing_type
                    ORDER BY estimated_equivalent_usd DESC, run_count DESC
                    """,
                    params,
                ).fetchall()
            ]

            by_project = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT
                        p.id AS project_id,
                        p.name AS project_name,
                        COUNT(r.id) AS run_count,
                        COALESCE(SUM(r.input_tokens), 0) AS input_tokens,
                        COALESCE(SUM(r.output_tokens), 0) AS output_tokens,
                        COALESCE(SUM(r.cost_usd), 0.0) AS api_spend_usd,
                        COALESCE(SUM(r.estimated_equivalent_usd), 0.0) AS estimated_equivalent_usd
                    FROM runs r
                    JOIN projects p ON p.id = r.project_id
                    {where}
                    GROUP BY p.id
                    ORDER BY estimated_equivalent_usd DESC, run_count DESC
                    """,
                    params,
                ).fetchall()
            ]

            # Search only the history. The period totals and breakdowns stay intact.
            if provider:
                clauses.append("r.provider = ?")
                params.append(provider)
            if search.strip():
                conn.create_function("casefold", 1, lambda s: (s or "").casefold())
                fields = ("r.id", "r.task_title", "r.provider", "r.model", "p.name")
                clauses.append("(" + " OR ".join(f"instr(casefold({field}), ?)" for field in fields) + ")")
                params.extend([search.strip().casefold()] * len(fields))
            history_where = " AND ".join(clauses)
            history_count = conn.execute(
                f"SELECT COUNT(*) FROM runs r JOIN projects p ON p.id=r.project_id WHERE {history_where}",
                params,
            ).fetchone()[0]
            per_prompt = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT
                        r.id, r.task_title, r.provider, r.model, r.effort, r.billing_type,
                        r.status, r.input_tokens, r.output_tokens, r.cached_tokens,
                        r.cost_usd, r.estimated_equivalent_usd, r.cost_source,
                        r.duration_ms, r.started_at, p.name AS project_name
                    FROM runs r
                    JOIN projects p ON p.id = r.project_id
                    WHERE {history_where}
                    ORDER BY r.started_at DESC, r.id DESC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, limit, offset],
                ).fetchall()
            ]

        return {
            "window_days": days,
            "totals": dict(totals_row) if totals_row else {},
            "by_provider": by_provider,
            "by_model": by_model,
            "by_project": by_project,
            "per_prompt": per_prompt,
            "history_count": history_count,
        }

    def get_local_model_stats(
        self,
        *,
        days: int = 60,
        project_id: str | None = None,
    ) -> dict[tuple[str, str], dict[str, Any]]:
        """Return empirical reliability & median equivalent cost per `(provider, model)` from local delegated runs."""
        import statistics

        since = (datetime.now(UTC) - timedelta(days=max(1, days))).isoformat()
        clauses = [
            "started_at >= ?",
            "origin = 'delegated'",
            "status IN ('done', 'failed', 'killed')",
            "model != ''",
        ]
        params: list[Any] = [since]
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        where = "WHERE " + " AND ".join(clauses)

        with self.connect() as conn:
            explicit_superseded = {
                str(r["supersedes_run_id"])
                for r in conn.execute(
                    "SELECT supersedes_run_id FROM runs WHERE supersedes_run_id IS NOT NULL AND supersedes_run_id != ''"
                ).fetchall()
            }
            rows = conn.execute(
                f"""
                SELECT id, provider, model, status, input_tokens, output_tokens, cost_usd,
                       estimated_equivalent_usd, duration_ms, supersedes_run_id
                FROM runs
                {where}
                """,
                params,
            ).fetchall()

        grouped: dict[tuple[str, str], list[sqlite3.Row]] = {}
        for row in rows:
            key = (str(row["provider"]).lower(), str(row["model"]))
            grouped.setdefault(key, []).append(row)

        stats: dict[tuple[str, str], dict[str, Any]] = {}
        for key, items in grouped.items():
            n = len(items)
            original_items = [r for r in items if not str(r["supersedes_run_id"] or "").strip()]
            orig_n = len(original_items)
            first_pass_ok = sum(
                1
                for r in original_items
                if r["status"] == "done" and str(r["id"]) not in explicit_superseded
            )
            costs = [
                float(r["cost_usd"] if float(r["cost_usd"] or 0.0) > 0 else (r["estimated_equivalent_usd"] or 0.0))
                for r in items
                if (int(r["input_tokens"] or 0) > 0 or int(r["output_tokens"] or 0) > 0 or float(r["cost_usd"] or 0.0) > 0)
            ]
            durations = [int(r["duration_ms"] or 0) for r in items if int(r["duration_ms"] or 0) > 0]
            stats[key] = {
                "sample_size": n,
                "confident": orig_n >= 10,
                "first_pass_success_rate": round(first_pass_ok / orig_n, 4) if orig_n >= 3 else None,
                "median_equivalent_usd": round(float(statistics.median(costs)), 4) if costs else None,
                "median_duration_ms": int(statistics.median(durations)) if durations else None,
            }
        return stats

    def get_usage_comparison(
        self,
        *,
        days: int = 7,
        project_id: str | None = None,
        normalize_prices: bool = True,
    ) -> dict[str, Any]:
        """Compare Current `[now-days, now]` vs Previous `[now-2*days, now-days]` across the 5 quality & cost scorecard metrics."""
        import statistics

        from .config import load_custom_pricing
        from .model_identity import resolve_model_identity
        from .pricing import compute_cost

        custom_pricing = load_custom_pricing()
        safe_days = max(1, min(90, int(days)))
        now_dt = datetime.now(UTC)
        mid_dt = now_dt - timedelta(days=safe_days)
        start_dt = now_dt - timedelta(days=safe_days * 2)
        start_iso = start_dt.isoformat()
        mid_iso = mid_dt.isoformat()
        now_iso = now_dt.isoformat()

        clauses = ["started_at >= ?", "status IN ('done', 'failed', 'killed')"]
        params: list[Any] = [start_iso]
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        where = "WHERE " + " AND ".join(clauses)

        with self.connect() as conn:
            explicit_superseded = {
                str(r["supersedes_run_id"])
                for r in conn.execute(
                    "SELECT supersedes_run_id FROM runs WHERE supersedes_run_id IS NOT NULL AND supersedes_run_id != ''"
                ).fetchall()
            }
            all_rows = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT id, provider, model, effort, effective_effort, task_tier, origin,
                           billing_type, status, input_tokens, output_tokens, cached_tokens,
                           cost_usd, estimated_equivalent_usd, cost_source, duration_ms,
                           started_at, supersedes_run_id
                    FROM runs
                    {where}
                    ORDER BY started_at ASC
                    """,
                    params,
                ).fetchall()
            ]

        prev_rows = [r for r in all_rows if r["started_at"] < mid_iso]
        curr_rows = [r for r in all_rows if r["started_at"] >= mid_iso]

        def _percentile_90(vals: list[float]) -> float | None:
            if not vals:
                return None
            ordered = sorted(vals)
            idx = min(len(ordered) - 1, max(0, int(round(0.90 * (len(ordered) - 1)))))
            return round(ordered[idx], 1)

        def _summarize_period(period_rows: list[dict[str, Any]], label_start: str, label_end: str) -> dict[str, Any]:
            total_closed = len(period_rows)
            delegated = [r for r in period_rows if (r.get("origin") or "delegated") == "delegated"]
            external_count = total_closed - len(delegated)
            measured_delegated_runs = sum(
                1 for r in delegated if (int(r.get("input_tokens") or 0) + int(r.get("output_tokens") or 0)) > 0
            )
            coverage_pct = (
                round((measured_delegated_runs / len(delegated)) * 100.0, 1)
                if delegated
                else 100.0
            )

            total_attempts = len(delegated)
            original_runs = [
                r for r in delegated if not str(r.get("supersedes_run_id") or "").strip()
            ]
            started_tasks = len(original_runs)
            resolved_runs = [
                r for r in delegated if r["status"] == "done" and str(r["id"]) not in explicit_superseded
            ]
            resolved_tasks = len(resolved_runs)
            first_pass_tasks = sum(
                1
                for r in original_runs
                if r["status"] == "done" and str(r["id"]) not in explicit_superseded
            )
            rework_runs = sum(
                1 for r in delegated if bool(str(r.get("supersedes_run_id") or "").strip())
            )

            total_in = 0
            total_cached = 0
            total_out = 0
            api_spend = 0.0
            total_equiv = 0.0
            priced_attempts = 0
            priced_resolved_ids: set[str] = set()
            tier_buckets: dict[str, dict[str, Any]] = {
                "architecture_deep": {"tier": "architecture_deep", "run_count": 0, "equivalent_usd": 0.0},
                "coding_standard": {"tier": "coding_standard", "run_count": 0, "equivalent_usd": 0.0},
                "mechanical_light": {"tier": "mechanical_light", "run_count": 0, "equivalent_usd": 0.0},
            }
            model_agg: dict[tuple[str, str], dict[str, Any]] = {}

            for r in delegated:
                pid = str(r.get("provider") or "").lower()
                mid = str(r.get("model") or "")
                in_t = int(r.get("input_tokens") or 0)
                out_t = int(r.get("output_tokens") or 0)
                c_t = int(r.get("cached_tokens") or 0)
                b_type = str(r.get("billing_type") or "subscription")
                eff_eff = str(r.get("effective_effort") or "").strip().lower() or None

                # Actual recorded API spend is NEVER rewritten by price normalization
                api_val = float(r.get("cost_usd") or 0.0) if b_type == "api" else 0.0
                has_known_price = False

                if normalize_prices:
                    if mid and (in_t > 0 or out_t > 0):
                        cb = compute_cost(
                            model=mid,
                            provider_id=pid,
                            billing_type=b_type,
                            input_tokens=in_t,
                            output_tokens=out_t,
                            cached_tokens=c_t,
                            reported_cost_usd=None,
                            custom_pricing=custom_pricing,
                        )
                        eq_val = cb.estimated_equivalent_usd
                        has_known_price = cb.cost_source != "unknown"
                    else:
                        eq_val = 0.0
                        has_known_price = False
                else:
                    eq_val = float(r.get("estimated_equivalent_usd") or 0.0)
                    has_known_price = str(r.get("cost_source") or "unknown") != "unknown" and (
                        (in_t + out_t) > 0 or eq_val > 0 or api_val > 0
                    )

                if has_known_price:
                    priced_attempts += 1
                    if r["status"] == "done" and str(r["id"]) not in explicit_superseded:
                        priced_resolved_ids.add(str(r["id"]))

                total_in += in_t
                total_cached += min(c_t, in_t) if in_t > 0 else 0
                total_out += out_t
                api_spend += api_val
                total_equiv += eq_val

                tier = str(r.get("task_tier") or "").strip()
                if tier not in tier_buckets:
                    tier = resolve_model_identity(pid, mid, effective_effort=eff_eff).task_tier
                tier_buckets[tier]["run_count"] += 1
                tier_buckets[tier]["equivalent_usd"] += eq_val

                mkey = (pid, mid or "(default)")
                mrec = model_agg.setdefault(
                    mkey,
                    {
                        "provider": pid,
                        "model": mid or "(default)",
                        "tier": tier,
                        "run_count": 0,
                        "orig_count": 0,
                        "first_pass_ok": 0,
                        "equivalent_usd": 0.0,
                    },
                )
                mrec["run_count"] += 1
                is_orig = not str(r.get("supersedes_run_id") or "").strip()
                if is_orig:
                    mrec["orig_count"] += 1
                    if r["status"] == "done" and str(r["id"]) not in explicit_superseded:
                        mrec["first_pass_ok"] += 1
                mrec["equivalent_usd"] += eq_val

            resolved_durations_s = [
                round(int(r.get("duration_ms") or 0) / 1000.0, 1)
                for r in resolved_runs
                if int(r.get("duration_ms") or 0) > 0
            ]
            priced_resolved_count = len(priced_resolved_ids)
            cost_per_resolved = (
                round(total_equiv / priced_resolved_count, 4) if priced_resolved_count > 0 else None
            )
            first_pass_pct = (
                round((first_pass_tasks / started_tasks) * 100.0, 1) if started_tasks > 0 else None
            )
            rework_pct = (
                round((rework_runs / total_attempts) * 100.0, 1) if total_attempts > 0 else None
            )
            cache_pct = round((total_cached / total_in) * 100.0, 1) if total_in > 0 else 0.0

            by_tier_list = []
            for t_id in ("architecture_deep", "coding_standard", "mechanical_light"):
                tb = tier_buckets[t_id]
                by_tier_list.append(
                    {
                        "tier": t_id,
                        "run_count": tb["run_count"],
                        "share_pct": round((tb["run_count"] / total_attempts) * 100.0, 1) if total_attempts > 0 else 0.0,
                        "equivalent_usd": round(tb["equivalent_usd"], 4),
                    }
                )

            by_model_list = sorted(
                [
                    {
                        "provider": m["provider"],
                        "model": m["model"],
                        "tier": m["tier"],
                        "run_count": m["run_count"],
                        "equivalent_usd": round(m["equivalent_usd"], 4),
                        "first_pass_rate_pct": (
                            round((m["first_pass_ok"] / m["orig_count"]) * 100.0, 1)
                            if m["orig_count"] > 0
                            else 0.0
                        ),
                    }
                    for m in model_agg.values()
                ],
                key=lambda item: (item["equivalent_usd"], item["run_count"]),
                reverse=True,
            )

            unpriced_attempts = max(0, total_attempts - priced_attempts)
            economic_coverage_pct = (
                round((priced_attempts / total_attempts) * 100.0, 1)
                if total_attempts > 0
                else 100.0
            )

            return {
                "start_at": label_start,
                "end_at": label_end,
                "started_tasks": started_tasks,
                "resolved_tasks": resolved_tasks,
                "priced_resolved_tasks": priced_resolved_count,
                "unpriced_attempts": unpriced_attempts,
                "economic_coverage_pct": economic_coverage_pct,
                "external_director_runs": external_count,
                "measured_token_runs": measured_delegated_runs,
                "telemetry_coverage_pct": coverage_pct,
                "cost_per_resolved_task_usd": cost_per_resolved,
                "total_equivalent_usd": round(total_equiv, 4),
                "api_spend_usd": round(api_spend, 4),
                "first_pass_rate_pct": first_pass_pct,
                "rework_rate_pct": rework_pct,
                "median_duration_s": round(float(statistics.median(resolved_durations_s)), 1) if resolved_durations_s else None,
                "p90_duration_s": _percentile_90(resolved_durations_s),
                "cache_hit_pct": cache_pct,
                "light_tier_share_pct": by_tier_list[2]["share_pct"],
                "by_tier": by_tier_list,
                "by_model": by_model_list,
            }

        curr = _summarize_period(curr_rows, mid_iso, now_iso)
        prev = _summarize_period(prev_rows, start_iso, mid_iso)

        def _pct_delta(curr_v: float | None, prev_v: float | None) -> float | None:
            if curr_v is None or prev_v is None or prev_v <= 0:
                return None
            return round(((curr_v - prev_v) / prev_v) * 100.0, 1)

        def _pp_delta(curr_v: float | None, prev_v: float | None) -> float | None:
            if curr_v is None or prev_v is None:
                return None
            return round(curr_v - prev_v, 1)

        deltas = {
            "cost_per_resolved_pct": _pct_delta(curr["cost_per_resolved_task_usd"], prev["cost_per_resolved_task_usd"]),
            "first_pass_pp": _pp_delta(curr["first_pass_rate_pct"], prev["first_pass_rate_pct"]),
            "rework_pp": _pp_delta(curr["rework_rate_pct"], prev["rework_rate_pct"]),
            "median_duration_pct": _pct_delta(curr["median_duration_s"], prev["median_duration_s"]),
            "p90_duration_pct": _pct_delta(curr["p90_duration_s"], prev["p90_duration_s"]),
            "api_spend_delta_usd": round(curr["api_spend_usd"] - prev["api_spend_usd"], 4),
        }

        min_required = 5
        verdict: str = "inconclusive"
        reason_code: str = "insufficient_sample"
        has_sample = (
            curr["resolved_tasks"] >= min_required
            and prev["resolved_tasks"] >= min_required
            and curr["priced_resolved_tasks"] >= min_required
            and prev["priced_resolved_tasks"] >= min_required
            and curr["telemetry_coverage_pct"] >= 60.0
            and prev["telemetry_coverage_pct"] >= 60.0
        )
        has_complete_economic_coverage = (
            curr["unpriced_attempts"] == 0 and prev["unpriced_attempts"] == 0
        )
        if has_sample:
            fp_dd = deltas["first_pass_pp"] or 0.0
            rw_dd = deltas["rework_pp"] or 0.0
            cost_dd = deltas["cost_per_resolved_pct"]
            p90_dd = deltas["p90_duration_pct"]
            med_dd = deltas["median_duration_pct"]

            if (
                fp_dd < -5.0
                or rw_dd > 5.0
                or (p90_dd is not None and p90_dd > 25.0)
                or (has_complete_economic_coverage and cost_dd is not None and cost_dd > 20.0)
            ):
                verdict = "regressed"
                reason_code = "quality_or_cost_regression"
            elif not has_complete_economic_coverage:
                verdict = "inconclusive"
                reason_code = "incomplete_price_coverage"
            elif (
                cost_dd is not None
                and cost_dd <= -15.0
                and fp_dd >= -2.0
                and rw_dd <= 2.0
                and (p90_dd is None or p90_dd <= 10.0)
            ):
                verdict = "improved"
                reason_code = "efficiency_gain_verified"
            elif (
                med_dd is not None
                and med_dd <= -15.0
                and cost_dd is not None
                and cost_dd <= 5.0
                and fp_dd >= -2.0
                and rw_dd <= 2.0
                and (p90_dd is None or p90_dd <= 10.0)
            ):
                verdict = "improved"
                reason_code = "speed_gain_verified"
            else:
                verdict = "inconclusive"
                reason_code = "steady_within_band"

        return {
            "window_days": safe_days,
            "normalize_prices": normalize_prices,
            "min_required_resolved": min_required,
            "verdict": verdict,
            "reason_code": reason_code,
            "current": curr,
            "previous": prev,
            "deltas": deltas,
        }
