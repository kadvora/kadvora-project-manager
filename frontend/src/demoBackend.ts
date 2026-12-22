import { resolveStep } from "./dispatch.ts";
import { normalizeTitleForCollision } from "./directorTriage.ts";
import { buildResumeThread, isActiveRunStatus } from "./officeLayout.ts";
import type {
  AgentMessage,
  BoardEntry,
  DiffPreviewResponse,
  KanbanColumnRecord,
  LessonRecord,
  MissionTemplateRecord,
  MissionTree,
  ModelCatalogResponse,
  PostMortemReport,
  ProjectRecord,
  ProviderStatus,
  QuotasResponse,
  RosterResponse,
  RunEvent,
  RunRecord,
  UsageComparisonResponse,
  UsageSummary,
  UsageHistoryQuery,
} from "./types";

interface DemoSnapshot {
  runs: RunRecord[];
  projects: ProjectRecord[];
  messages: AgentMessage[];
  board: BoardEntry[];
  kanban_columns: KanbanColumnRecord[];
  revision: number;
  db_epoch: string;
}

type DemoListener = (snapshot: DemoSnapshot) => void;

const listeners = new Set<DemoListener>();
let demoRevision = 1;
const demoDynamicRunIds = new Set<string>();
const demoQueueOrder = new Map<string, number>();
const demoTimers = new Map<string, number>();
let demoQueueSeq = 0;
const DEMO_MAX_CONCURRENT_RUNS = 3;
const DEMO_MAX_CONCURRENT_PER_PROVIDER = 2;

function clearDemoRunTimer(runId: string): void {
  const tid = demoTimers.get(runId);
  if (tid !== undefined) {
    window.clearTimeout(tid);
    demoTimers.delete(runId);
  }
}

function isoAgo(minutesAgo: number): string {
  return new Date(Date.now() - minutesAgo * 60_000).toISOString();
}

const DEMO_PROVIDERS: ProviderStatus[] = [
  {
    id: "agy",
    display_name: "Antigravity (agy)",
    kind: "cli",
    installed: true,
    available: true,
    enabled_setting: "auto",
    binary_path: "/usr/local/bin/agy",
    version: "1.4.2",
    billing: "subscription",
    subscription_label: "Google AI Ultra",
    monthly_subscription_usd: 100,
    default_model: "gemini-4-neon-high",
    default_effort: "high",
    models: [
      "gemini-4-neon-xhigh",
      "gemini-4-neon-high",
      "gemini-4-carbon-high",
      "gemini-4-hydrogen-medium",
      "claude-opus-5-5-high",
      "claude-sonnet-5-5-high",
    ],
    strengths: ["Architecture & deep analysis", "Daily coding & UI craft", "Fast low-quota runs"],
    note: "Demo CLI provider (simulated)",
  },
  {
    id: "codex",
    display_name: "OpenAI Codex",
    kind: "cli",
    installed: true,
    available: true,
    enabled_setting: "auto",
    binary_path: "/usr/local/bin/codex",
    version: "0.9.1",
    billing: "subscription",
    subscription_label: "OpenAI Pro",
    monthly_subscription_usd: 100,
    default_model: "gpt-6.3-astra",
    default_effort: "high",
    models: ["gpt-6.3-astra", "gpt-6-luna"],
    strengths: ["Complex backend reasoning", "Independent code review"],
    note: "Demo CLI provider (simulated)",
  },
  {
    id: "claude",
    display_name: "Claude Code",
    kind: "cli",
    installed: true,
    available: true,
    enabled_setting: "auto",
    binary_path: "/usr/local/bin/claude",
    version: "2.1.0",
    billing: "subscription",
    subscription_label: "Claude Pro / Max",
    monthly_subscription_usd: 20,
    default_model: "claude-sonnet-5.5",
    default_effort: "medium",
    models: ["claude-opus-5.5", "claude-sonnet-5.5", "claude-haiku-5.5"],
    strengths: ["Large refactors & design", "Security & OWASP auditing"],
    note: "Demo CLI provider (simulated)",
  },
  {
    id: "opencode",
    display_name: "OpenCode",
    kind: "cli",
    installed: true,
    available: true,
    enabled_setting: "auto",
    binary_path: "/usr/local/bin/opencode",
    version: "0.14.0",
    billing: "api",
    subscription_label: "OpenCode / OpenRouter",
    monthly_subscription_usd: 0,
    default_model: "deepseek/deepseek-v4.1-flash-1214",
    default_effort: "medium",
    models: ["deepseek/deepseek-v4.1-flash-1214", "qwen/qwen3-coder"],
    strengths: ["Fast mechanical tasks", "Test generation & fixtures"],
    note: "Demo CLI provider (simulated)",
  },
  {
    id: "openrouter",
    display_name: "OpenRouter API",
    kind: "api",
    installed: true,
    available: true,
    enabled_setting: "auto",
    binary_path: null,
    version: "API v1",
    billing: "api",
    subscription_label: "Pay-as-you-go API",
    monthly_subscription_usd: 0,
    default_model: "deepseek/deepseek-v4.1-flash-1214",
    default_effort: "medium",
    models: ["deepseek/deepseek-v4.1-flash-1214", "deepseek/deepseek-r1", "qwen/qwen3-coder"],
    strengths: ["Low-cost background automation", "Independent cross-checks"],
    note: "Demo API provider (simulated)",
    base_url: "https://openrouter.ai/api/v1",
    api_key_env: "OPENROUTER_API_KEY",
  },
  {
    id: "lutheos",
    display_name: "Lutheos API",
    kind: "api",
    installed: true,
    available: true,
    enabled_setting: "auto",
    binary_path: null,
    version: "API v1",
    billing: "api",
    subscription_label: "Zero-retention Prepaid API",
    monthly_subscription_usd: 0,
    default_model: "deepseek-v4.1-flash-abliterated",
    default_effort: "medium",
    models: ["deepseek-v4.1-flash-abliterated", "glm-5.3-flash-abliterated", "kimi-k3.1-pro-abliterated"],
    strengths: ["Zero data retention", "Isolated OpenAI-compatible catalog"],
    note: "Demo API provider (simulated)",
    base_url: "https://lutheos.com/v1",
    api_key_env: "LUTHEOS_API_KEY",
  },
];

const state: {
  projects: ProjectRecord[];
  runs: RunRecord[];
  events: Record<string, RunEvent[]>;
  messages: AgentMessage[];
  board: BoardEntry[];
  kanbanColumns: KanbanColumnRecord[];
  lessons: LessonRecord[];
  templates: MissionTemplateRecord[];
} = {
  projects: [
    {
      id: "prj_acme",
      name: "acme-checkout",
      root_path: "/workspace/acme-checkout",
      icon: "shopping-cart",
      color: "emerald",
      autonomy_profile: "project_autonomous",
      auto_retry_on_recoverable_failure: true,
      created_at: isoAgo(1440),
      last_seen_at: isoAgo(1),
      total_runs: 10,
      active_runs: 6,
      total_api_cost_usd: 0.0428,
      total_equiv_usd: 2.34,
    },
    {
      id: "prj_pulse",
      name: "pulse-analytics",
      root_path: "/workspace/pulse-analytics",
      icon: "bar-chart-3",
      color: "violet",
      autonomy_profile: "supervised",
      auto_retry_on_recoverable_failure: false,
      created_at: isoAgo(2880),
      last_seen_at: isoAgo(38),
      total_runs: 3,
      active_runs: 0,
      total_api_cost_usd: 0.0185,
      total_equiv_usd: 0.62,
    },
  ],
  runs: [
    {
      id: "run_demo_dir01",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: null,
      depth: 0,
      call_chain: "agy",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "director",
      provider: "agy",
      model: "gemini-4-neon-xhigh",
      effort: "xhigh",
      mode: "external",
      isolation: "external",
      billing_type: "subscription",
      provider_session_id: "demo-sess-dir01",
      task_title: "Release v2.4 · Idempotent Checkout Webhooks & Security Gate",
      prompt: "Coordinate backend idempotency, UI payment status drawer, infra queues, OWASP audit, and Playwright QA.",
      command_preview: "pm activity start --role director",
      status: "running",
      base_branch: "main",
      base_commit: "a4f912c",
      worktree_path: null,
      branch_name: null,
      pid: null,
      exit_code: null,
      input_tokens: 94200,
      output_tokens: 8420,
      cached_tokens: 71500,
      cost_usd: 0,
      estimated_equivalent_usd: 0.136,
      cost_source: "estimated_subscription",
      duration_ms: 0,
      started_at: isoAgo(11),
      last_activity_at: isoAgo(1),
      finished_at: null,
      summary: "Coordinating 5 active specialist workers across isolated Git worktrees and read-only audits.",
      git_diff_stat: "",
      git_diff: "",
      error_message: "",
      kanban_column: null,
      archived_from_office: false,
      origin: "director",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
    },
    {
      id: "run_demo_be01",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> codex",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "backend",
      provider: "codex",
      model: "gpt-6.3-astra",
      effort: "high",
      mode: "auto",
      isolation: "worktree",
      billing_type: "subscription",
      provider_session_id: "thr_demo_be01",
      task_title: "Implement idempotency-key store & atomic Stripe webhook lock",
      prompt: "Add transactional idempotency table with unique key constraint and retry-safe webhook handler.",
      command_preview: "codex exec --json --sandbox workspace-write --model gpt-6.3-astra",
      status: "running",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: "/workspace/acme-checkout/.pm-worktrees/run_demo_be01",
      branch_name: "agents/feature-checkout-v24/backend-be01",
      pid: 41201,
      exit_code: null,
      input_tokens: 184500,
      output_tokens: 19200,
      cached_tokens: 148200,
      cost_usd: 0,
      estimated_equivalent_usd: 0.414,
      cost_source: "estimated_subscription",
      duration_ms: 0,
      started_at: isoAgo(8),
      last_activity_at: isoAgo(2),
      finished_at: null,
      summary: "Writing webhook lock migration and running pytest concurrency tests inside isolated worktree.",
      git_diff_stat: "3 files changed, 148 insertions(+), 12 deletions(-)",
      git_diff: "",
      error_message: "",
      kanban_column: null,
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
    },
    {
      id: "run_demo_fe01",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> agy",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "frontend",
      provider: "agy",
      model: "gemini-4-neon-high",
      effort: "high",
      mode: "auto",
      isolation: "worktree",
      billing_type: "subscription",
      provider_session_id: "conv_demo_fe01",
      task_title: "Build live payment-recovery drawer & retry timeline UI",
      prompt: "Implement accessible checkout status timeline with optimistic retry banner and zero layout shift.",
      command_preview: "agy --output-format stream-json --model gemini-4-neon-high --mode auto",
      status: "running",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: "/workspace/acme-checkout/.pm-worktrees/run_demo_fe01",
      branch_name: "agents/feature-checkout-v24/frontend-fe01",
      pid: 41219,
      exit_code: null,
      input_tokens: 162400,
      output_tokens: 21400,
      cached_tokens: 132900,
      cost_usd: 0,
      estimated_equivalent_usd: 0.287,
      cost_source: "estimated_subscription",
      duration_ms: 0,
      started_at: isoAgo(7),
      last_activity_at: isoAgo(1),
      finished_at: null,
      summary: "Refining PaymentRecoveryDrawer.tsx and verifying responsive states.",
      git_diff_stat: "4 files changed, 214 insertions(+), 19 deletions(-)",
      git_diff: "",
      error_message: "",
      kanban_column: null,
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
    },
    {
      id: "run_demo_inf01",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> claude",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "infra",
      provider: "claude",
      model: "claude-sonnet-5.5",
      effort: "medium",
      mode: "auto",
      isolation: "worktree",
      billing_type: "subscription",
      provider_session_id: "sess_demo_inf01",
      task_title: "Configure Redis dead-letter queue & healthcheck probes",
      prompt: "Add DLQ worker profile and bounded retry backoff in docker-compose.yml.",
      command_preview: "claude -p --output-format stream-json --model claude-sonnet-5.5",
      status: "running",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: "/workspace/acme-checkout/.pm-worktrees/run_demo_inf01",
      branch_name: "agents/feature-checkout-v24/infra-inf01",
      pid: 41244,
      exit_code: null,
      input_tokens: 118300,
      output_tokens: 11400,
      cached_tokens: 94100,
      cost_usd: 0,
      estimated_equivalent_usd: 0.181,
      cost_source: "estimated_subscription",
      duration_ms: 0,
      started_at: isoAgo(6),
      last_activity_at: isoAgo(3),
      finished_at: null,
      summary: "Tuning Redis stream consumer groups and healthcheck timeouts.",
      git_diff_stat: "2 files changed, 68 insertions(+), 8 deletions(-)",
      git_diff: "",
      error_message: "",
      kanban_column: null,
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
    },
    {
      id: "run_demo_sec01",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> claude",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "security",
      provider: "claude",
      model: "claude-opus-5.5",
      effort: "high",
      mode: "plan",
      isolation: "readonly",
      billing_type: "subscription",
      provider_session_id: "sess_demo_sec01",
      task_title: "OWASP audit: webhook HMAC verification & replay protection",
      prompt: "Strictly read-only audit of webhook signature verification, timing-safe comparison, and IDOR boundaries.",
      command_preview: "claude -p --output-format stream-json --permission-mode plan --model claude-opus-5.5",
      status: "running",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: null,
      branch_name: null,
      pid: 41288,
      exit_code: null,
      input_tokens: 210400,
      output_tokens: 15800,
      cached_tokens: 168900,
      cost_usd: 0,
      estimated_equivalent_usd: 0.549,
      cost_source: "estimated_subscription",
      duration_ms: 0,
      started_at: isoAgo(5),
      last_activity_at: isoAgo(2),
      finished_at: null,
      summary: "Verifying constant-time HMAC signature checks and replay timestamp window.",
      git_diff_stat: "",
      git_diff: "",
      error_message: "",
      kanban_column: null,
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
    },
    {
      id: "run_demo_qa01",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> agy",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "qa",
      provider: "agy",
      model: "gemini-4-neon-high",
      effort: "high",
      mode: "plan",
      isolation: "readonly",
      billing_type: "subscription",
      provider_session_id: "conv_demo_qa01",
      task_title: "Playwright E2E verification & desktop/mobile visual audit",
      prompt: "Validate payment drawer flow across desktop 1440x900 and mobile 390x844 with zero console errors.",
      command_preview: "agy --output-format stream-json --model gemini-4-neon-high --mode plan",
      status: "running",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: null,
      branch_name: null,
      pid: 41305,
      exit_code: null,
      input_tokens: 112600,
      output_tokens: 9100,
      cached_tokens: 89400,
      cost_usd: 0,
      estimated_equivalent_usd: 0.15,
      cost_source: "estimated_subscription",
      duration_ms: 0,
      started_at: isoAgo(4),
      last_activity_at: isoAgo(1),
      finished_at: null,
      summary: "Running checkout E2E assertions and verifying zero horizontal overflow.",
      git_diff_stat: "",
      git_diff: "",
      error_message: "",
      kanban_column: null,
      archived_from_office: false,
      origin: "subagent",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
    },
    {
      id: "run_demo_arch01",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> agy",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "architect",
      provider: "agy",
      model: "gemini-4-carbon-high",
      effort: "high",
      mode: "plan",
      isolation: "readonly",
      billing_type: "subscription",
      provider_session_id: "conv_demo_arch01",
      task_title: "Architecture RFC: idempotency schema & webhook contract",
      prompt: "Design transactional outbox + idempotency key lifecycle and publish shared API contract to board.",
      command_preview: "agy --output-format stream-json --model gemini-4-carbon-high --mode plan",
      status: "done",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: null,
      branch_name: null,
      pid: null,
      exit_code: 0,
      input_tokens: 248000,
      output_tokens: 16200,
      cached_tokens: 204500,
      cost_usd: 0,
      estimated_equivalent_usd: 0.527,
      cost_source: "estimated_subscription",
      duration_ms: 142_800,
      started_at: isoAgo(26),
      finished_at: isoAgo(23),
      summary: "Published database schema and REST contract to the shared Agreements Board.",
      git_diff_stat: "",
      git_diff: "",
      error_message: "",
      kanban_column: "done",
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
    },
    {
      id: "run_demo_qa00",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> opencode",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "qa",
      provider: "opencode",
      model: "deepseek/deepseek-v4.1-flash-1214",
      effort: "medium",
      mode: "auto",
      isolation: "worktree",
      billing_type: "api",
      provider_session_id: "oc_demo_qa00",
      task_title: "Generate webhook replay & race-condition test fixtures",
      prompt: "Add deterministic pytest fixtures covering duplicate Stripe events and stale retries.",
      command_preview: "opencode run --format json --model deepseek/deepseek-v4.1-flash-1214",
      status: "done",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: "/workspace/acme-checkout/.pm-worktrees/run_demo_qa00",
      branch_name: "agents/feature-checkout-v24/qa-qa00",
      pid: null,
      exit_code: 0,
      input_tokens: 132000,
      output_tokens: 14800,
      cached_tokens: 108400,
      cost_usd: 0.0078,
      estimated_equivalent_usd: 0.0078,
      cost_source: "reported",
      duration_ms: 86_400,
      started_at: isoAgo(21),
      finished_at: isoAgo(19),
      summary: "Added 14 concurrency test cases in tests/test_webhook_idempotency.py — all passing.",
      git_diff_stat: "2 files changed, 196 insertions(+), 4 deletions(-)",
      git_diff: "",
      error_message: "",
      kanban_column: "done",
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      supersedes_run_id: "run_demo_fail_sup",
      resolution_status: null,
    },
    {
      id: "run_demo_rev01",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> lutheos",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "reviewer",
      provider: "lutheos",
      model: "deepseek-v4.1-flash-abliterated",
      effort: "medium",
      mode: "plan",
      isolation: "readonly",
      billing_type: "api",
      provider_session_id: null,
      task_title: "Cross-provider copy & UX edge-case review (Lutheos API)",
      prompt: "Audit error banners, retry copy, and keyboard focus traps without modifying files.",
      command_preview: "API https://lutheos.com/v1/chat/completions",
      status: "done",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: null,
      branch_name: null,
      pid: null,
      exit_code: 0,
      input_tokens: 88400,
      output_tokens: 6100,
      cached_tokens: 62100,
      cost_usd: 0.0059,
      estimated_equivalent_usd: 0.0059,
      cost_source: "estimated_api",
      duration_ms: 34_200,
      started_at: isoAgo(16),
      finished_at: isoAgo(15),
      summary: "Delivered 5 concise UX improvements for retry feedback and focus-visible contrast.",
      git_diff_stat: "",
      git_diff: "",
      error_message: "",
      kanban_column: "done",
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
    },
    {
      id: "run_demo_fail_sup",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> agy",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "qa",
      provider: "agy",
      model: "gemini-4-carbon-high",
      effort: "high",
      mode: "plan",
      isolation: "readonly",
      billing_type: "subscription",
      provider_session_id: "conv_demo_fail_sup",
      task_title: "Generate webhook replay & race-condition test fixtures (initial attempt)",
      prompt: "Read-only fixture analysis with 180s timeout.",
      command_preview: "agy --output-format stream-json --model gemini-4-carbon-high --mode plan",
      status: "failed",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: null,
      branch_name: null,
      pid: null,
      exit_code: -15,
      input_tokens: 192400,
      output_tokens: 1850,
      cached_tokens: 158200,
      cost_usd: 0,
      estimated_equivalent_usd: 0.249,
      cost_source: "estimated_subscription",
      duration_ms: 180_400,
      started_at: isoAgo(25),
      finished_at: isoAgo(22),
      summary: "",
      git_diff_stat: "",
      git_diff: "",
      error_message: "Timeout exceeded (180s) while scanning repository fixtures.",
      kanban_column: null,
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      superseded_by_run_id: "run_demo_qa00",
      resolution_status: "superseded",
      resolution_note: "Automatically superseded when substitute run_demo_qa00 completed.",
      auto_postmortem_done: true,
      auto_triage: {
        run_id: "run_demo_fail_sup",
        failure_category: "timeout",
        recoverable: true,
        root_cause: "Worker exceeded the 180s timeout budget scanning test fixtures.",
        recommendation: "Re-run with --timeout 360 or delegate fixture generation to a faster model.",
        suggested_timeout_seconds: 360,
        suggested_retry_command: "pm delegate \"...\" --supersedes run_demo_fail_sup --timeout 360",
      },
    },
    {
      id: "run_demo_open_err",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      project_root_path: "/workspace/acme-checkout",
      root_run_id: "run_demo_dir01",
      parent_run_id: "run_demo_dir01",
      depth: 1,
      call_chain: "agy -> openrouter",
      caller_label: "Director (Gemini 4 Neon)",
      role_name: "docs",
      provider: "openrouter",
      model: "deepseek/deepseek-r1",
      effort: "medium",
      mode: "plan",
      isolation: "readonly",
      billing_type: "api",
      provider_session_id: null,
      task_title: "Draft OpenAPI changelog & webhook migration notes",
      prompt: "Summarize new Idempotency-Key header contract for external partners.",
      command_preview: "API https://openrouter.ai/api/v1/chat/completions",
      status: "failed",
      base_branch: "feature/checkout-v24",
      base_commit: "a4f912c",
      worktree_path: null,
      branch_name: null,
      pid: null,
      exit_code: 1,
      input_tokens: 42100,
      output_tokens: 1400,
      cached_tokens: 28900,
      cost_usd: 0.0291,
      estimated_equivalent_usd: 0.0291,
      cost_source: "estimated_api",
      duration_ms: 48_900,
      started_at: isoAgo(13),
      finished_at: isoAgo(12),
      summary: "",
      git_diff_stat: "",
      git_diff: "",
      error_message: "HTTP 429 rate-limit from upstream provider endpoint.",
      kanban_column: "attention",
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "project_autonomous",
      resolution_status: null,
      auto_postmortem_done: true,
      auto_triage: {
        run_id: "run_demo_open_err",
        failure_category: "rate_limit",
        recoverable: true,
        root_cause: "Upstream OpenRouter endpoint returned HTTP 429 during peak window.",
        recommendation: "Retry with --supersedes run_demo_open_err or switch to deepseek-v4.1-flash-1214.",
        suggested_timeout_seconds: 180,
        suggested_retry_command: "pm delegate \"...\" --provider openrouter --model deepseek/deepseek-v4.1-flash-1214 --supersedes run_demo_open_err",
      },
    },
    {
      id: "run_demo_pulse01",
      project_id: "prj_pulse",
      project_name: "pulse-analytics",
      project_root_path: "/workspace/pulse-analytics",
      root_run_id: "run_demo_pulse01",
      parent_run_id: null,
      depth: 0,
      call_chain: "codex",
      caller_label: "Director (Codex)",
      role_name: "backend",
      provider: "codex",
      model: "gpt-6.3-astra",
      effort: "medium",
      mode: "auto",
      isolation: "worktree",
      billing_type: "subscription",
      provider_session_id: "thr_demo_pulse01",
      task_title: "Add ClickHouse rollup materialized views for 1m metrics",
      prompt: "Implement rolling 1-minute latency percentiles with zero-downtime migration.",
      command_preview: "codex exec --no-subagents --disable multi_agent --disable multi_agent_v2 --json --sandbox workspace-write --model gpt-6.3-astra",
      status: "done",
      base_branch: "main",
      base_commit: "77d1b20",
      worktree_path: "/workspace/pulse-analytics/.pm-worktrees/run_demo_pulse01",
      branch_name: "agents/main/backend-pulse01",
      pid: null,
      exit_code: 0,
      input_tokens: 146000,
      output_tokens: 18400,
      cached_tokens: 112000,
      cost_usd: 0,
      estimated_equivalent_usd: 0.24,
      cost_source: "estimated_subscription",
      duration_ms: 118_500,
      started_at: isoAgo(52),
      finished_at: isoAgo(50),
      summary: "Created rollup views and verified sub-40ms p99 query benchmarks.",
      git_diff_stat: "3 files changed, 112 insertions(+), 6 deletions(-)",
      git_diff: "",
      error_message: "",
      kanban_column: "done",
      archived_from_office: false,
      origin: "delegated",
      autonomy_profile: "supervised",
      resolution_status: null,
    },
  ],
  events: {
    run_demo_be01: [
      { id: 1, run_id: "run_demo_be01", seq: 1, ts: isoAgo(8), kind: "status", title: "Worktree isolated on agents/feature-checkout-v24/backend-be01", payload: {} },
      { id: 2, run_id: "run_demo_be01", seq: 2, ts: isoAgo(7), kind: "tool_call", title: "Tool: edit_file (backend/webhooks/stripe.py)", payload: {} },
      { id: 3, run_id: "run_demo_be01", seq: 3, ts: isoAgo(5), kind: "text", title: "Added atomic INSERT ... ON CONFLICT DO NOTHING idempotency lock.", payload: {} },
      { id: 4, run_id: "run_demo_be01", seq: 4, ts: isoAgo(2), kind: "tool_call", title: "Tool: run_command (pytest tests/test_webhooks.py -q)", payload: {} },
    ],
    run_demo_qa00: [
      { id: 5, run_id: "run_demo_qa00", seq: 1, ts: isoAgo(21), kind: "status", title: "Superseding timed-out run_demo_fail_sup", payload: {} },
      { id: 6, run_id: "run_demo_qa00", seq: 2, ts: isoAgo(20), kind: "tool_call", title: "Tool: write_file (tests/test_webhook_idempotency.py)", payload: {} },
      { id: 7, run_id: "run_demo_qa00", seq: 3, ts: isoAgo(19), kind: "done", title: "14/14 webhook concurrency tests passed", payload: {} },
    ],
  },
  messages: [
    {
      id: "msg_demo_1",
      root_run_id: "run_demo_dir01",
      from_run_id: "run_demo_arch01",
      from_label: "Architect (Carbon)",
      to_target: "all",
      kind: "handoff",
      body: "Idempotency-Key contract is live on the Agreements Board (`api_contract`). Backend & Frontend can proceed in parallel.",
      read_at: isoAgo(22),
      created_at: isoAgo(23),
    },
    {
      id: "msg_demo_2",
      root_run_id: "run_demo_dir01",
      from_run_id: "run_demo_open_err",
      from_label: "Auto-Triage Hub",
      to_target: "director",
      kind: "blocker",
      body: "run_demo_open_err hit HTTP 429 on deepseek-r1. Recommended action: retry with --supersedes run_demo_open_err using deepseek-v4.1-flash-1214.",
      read_at: null,
      created_at: isoAgo(12),
    },
  ],
  board: [
    {
      root_run_id: "run_demo_dir01",
      key: "api_contract",
      value: "POST /v2/webhooks/stripe requires X-Stripe-Signature (HMAC-SHA256, ±300s window) and deduplicates on event.id via UNIQUE constraint.",
      updated_by_run_id: "run_demo_arch01",
      updated_by_label: "Architect (Gemini 4 Carbon)",
      updated_at: isoAgo(23),
    },
    {
      root_run_id: "run_demo_dir01",
      key: "git_strategy",
      value: "All code-writing workers run in isolated .pm-worktrees/ sub-branches branched from feature/checkout-v24. Zero direct writes to main.",
      updated_by_run_id: "run_demo_dir01",
      updated_by_label: "Director (Gemini 4 Neon)",
      updated_at: isoAgo(11),
    },
    {
      root_run_id: "run_demo_dir01",
      key: "db_schema",
      value: "webhook_events(id TEXT PRIMARY KEY, provider TEXT, status TEXT, payload_hash TEXT, processed_at TEXT) with WAL mode enabled.",
      updated_by_run_id: "run_demo_arch01",
      updated_by_label: "Architect (Gemini 4 Carbon)",
      updated_at: isoAgo(23),
    },
  ],
  kanbanColumns: [
    { id: "col_acme_q", project_id: "prj_acme", slug: "queued", title: "Queued", subtitle: "Waiting for turn", color: "slate", position: 10, is_system: true, created_by: "System", created_at: isoAgo(1440) },
    { id: "col_acme_r", project_id: "prj_acme", slug: "running", title: "Running", subtitle: "In progress", color: "sky", position: 20, is_system: true, created_by: "System", created_at: isoAgo(1440) },
    { id: "col_acme_a", project_id: "prj_acme", slug: "attention", title: "Attention / Review", subtitle: "Needs review", color: "rose", position: 30, is_system: true, created_by: "System", created_at: isoAgo(1440) },
    { id: "col_acme_d", project_id: "prj_acme", slug: "done", title: "Done", subtitle: "Ready to review or merge", color: "emerald", position: 40, is_system: true, created_by: "System", created_at: isoAgo(1440) },
    { id: "col_pulse_q", project_id: "prj_pulse", slug: "queued", title: "Queued", subtitle: "Waiting for turn", color: "slate", position: 10, is_system: true, created_by: "System", created_at: isoAgo(2880) },
    { id: "col_pulse_r", project_id: "prj_pulse", slug: "running", title: "Running", subtitle: "In progress", color: "sky", position: 20, is_system: true, created_by: "System", created_at: isoAgo(2880) },
    { id: "col_pulse_a", project_id: "prj_pulse", slug: "attention", title: "Attention / Review", subtitle: "Needs review", color: "rose", position: 30, is_system: true, created_by: "System", created_at: isoAgo(2880) },
    { id: "col_pulse_d", project_id: "prj_pulse", slug: "done", title: "Done", subtitle: "Ready to review or merge", color: "emerald", position: 40, is_system: true, created_by: "System", created_at: isoAgo(2880) },
  ],
  lessons: [
    {
      id: "les_demo_1",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      run_id: "run_demo_fail_sup",
      title: "Use fast models with --supersedes for large fixture sweeps",
      root_cause: "Heavy reasoning model exceeded 180s timeout while scanning fixture folders.",
      rule_snippet: "Delegate mechanical fixture generation to fast models and always pass --supersedes <run_id> when retrying.",
      scope: "project",
      applied_to_agents_md: true,
      created_at: isoAgo(19),
    },
    {
      id: "les_demo_2",
      project_id: "prj_acme",
      project_name: "acme-checkout",
      run_id: null,
      title: "Never invoke shell commands in headless readonly audits",
      root_cause: "Read-only headless sessions auto-deny terminal tools and fail fast.",
      rule_snippet: "In --isolation readonly audits, inspect files directly without invoking shell commands.",
      scope: "global",
      applied_to_agents_md: true,
      applied_global: true,
      created_at: isoAgo(480),
    },
  ],
  templates: [
    {
      id: "tpl_fullstack_feature",
      name: "Full-Stack Feature Pipeline",
      description:
        "Architect pins the shared contract on the board → Backend and Frontend build in parallel in isolated worktrees → QA validates tests → Security audits before merge.",
      category: "feature",
      default_budget_usd: 3.0,
      steps: [
        {
          role_name: "architect",
          provider: "agy",
          model: "gemini-4-carbon-high",
          isolation: "readonly",
          parallel_group: 1,
          task_title: "Design & contract: {{goal}}",
          prompt_template: "Publish schema & API contract for {{goal}} on the shared mission board.",
        },
        {
          role_name: "backend",
          provider: "codex",
          model: "gpt-6.3-astra",
          isolation: "worktree",
          parallel_group: 2,
          task_title: "Backend: {{goal}}",
          prompt_template: "Implement backend API & tests for {{goal}} inside an isolated worktree.",
        },
        {
          role_name: "frontend",
          provider: "agy",
          model: "gemini-4-neon-high",
          isolation: "worktree",
          parallel_group: 2,
          task_title: "Frontend: {{goal}}",
          prompt_template: "Implement UI & state flows for {{goal}} following the shared contract.",
        },
        {
          role_name: "qa",
          provider: "opencode",
          model: "deepseek/deepseek-v4.1-flash-1214",
          isolation: "readonly",
          parallel_group: 3,
          task_title: "QA & regression: {{goal}}",
          prompt_template: "Review edge cases, test coverage, and release readiness for {{goal}}.",
        },
        {
          role_name: "security",
          provider: "claude",
          model: "claude-opus-5.5",
          isolation: "readonly",
          parallel_group: 3,
          task_title: "Security audit: {{goal}}",
          prompt_template: "Run read-only OWASP & secrets audit for {{goal}}.",
        },
      ],
      kanban_columns: [
        { title: "QA Review", subtitle: "Tests & verification", color: "cyan" },
        { title: "Security", subtitle: "Pre-merge audit", color: "rose" },
      ],
      board_agreements: [
        {
          key: "pipeline_policy",
          value: "Always work in isolated agents/* branches. Publish contracts before implementing and verify tests before closing.",
        },
      ],
      is_builtin: true,
      created_at: isoAgo(1440),
    },
    {
      id: "tpl_security_qa_audit",
      name: "Cross-Audit (Security + QA)",
      description:
        "Two read-only specialists in parallel: Security audits vulnerabilities and secrets while QA reviews test coverage, performance, and technical debt.",
      category: "audit",
      default_budget_usd: 1.5,
      steps: [
        {
          role_name: "security",
          provider: "claude",
          model: "claude-opus-5.5",
          isolation: "readonly",
          parallel_group: 1,
          task_title: "Security audit: {{goal}}",
          prompt_template: "Perform a read-only security audit focused on: {{goal}}.",
        },
        {
          role_name: "qa",
          provider: "opencode",
          model: "deepseek/deepseek-v4.1-flash-1214",
          isolation: "readonly",
          parallel_group: 1,
          task_title: "QA & performance audit: {{goal}}",
          prompt_template: "Review test coverage, race conditions, performance, and technical debt for: {{goal}}.",
        },
      ],
      kanban_columns: [{ title: "Findings", subtitle: "Prioritize fixes", color: "amber" }],
      board_agreements: [],
      is_builtin: true,
      created_at: isoAgo(1440),
    },
    {
      id: "tpl_bugfix_regression",
      name: "Quick Bugfix + Regression Test",
      description:
        "A developer diagnoses and fixes the issue in an isolated worktree, followed by QA verifying that the bug cannot regress.",
      category: "bugfix",
      default_budget_usd: 1.0,
      steps: [
        {
          role_name: "backend",
          provider: "codex",
          model: "gpt-6.3-astra",
          isolation: "worktree",
          parallel_group: 1,
          task_title: "Fix bug: {{goal}}",
          prompt_template: "Diagnose and fix {{goal}} with a regression test in your worktree.",
        },
        {
          role_name: "qa",
          provider: "agy",
          model: "gemini-4-neon-high",
          isolation: "readonly",
          parallel_group: 2,
          task_title: "Verify fix: {{goal}}",
          prompt_template: "Verify that the fix for '{{goal}}' covers edge cases with no regressions.",
        },
      ],
      kanban_columns: [],
      board_agreements: [],
      is_builtin: true,
      created_at: isoAgo(1440),
    },
  ],
};

function snapshot(): DemoSnapshot {
  return {
    runs: state.runs.map((r) => ({ ...r })),
    projects: state.projects.map((p) => ({
      ...p,
      total_runs: state.runs.filter((r) => r.project_id === p.id).length,
      active_runs: state.runs.filter(
        (r) => r.project_id === p.id && (r.status === "running" || r.status === "starting"),
      ).length,
    })),
    messages: state.messages.map((m) => ({ ...m })),
    board: state.board.map((b) => ({ ...b })),
    kanban_columns: state.kanbanColumns.map((c) => ({ ...c })),
    revision: demoRevision,
    db_epoch: "demo",
  };
}

function emitUpdate(): void {
  demoRevision += 1;
  const snap = snapshot();
  for (const fn of listeners) fn(snap);
}

export function subscribeDemoUpdates(listener: DemoListener): () => void {
  listeners.add(listener);
  listener(snapshot());
  return () => {
    listeners.delete(listener);
  };
}

function buildUsageSummary(projectId?: string, days = 30, history: UsageHistoryQuery = {}): UsageSummary {
  const since = Date.now() - days * 86_400_000;
  const scoped = state.runs.filter((r) =>
    (!projectId || r.project_id === projectId) && Date.parse(r.started_at) >= since);
  const search = history.search?.trim().toLowerCase();
  const matches = scoped.filter((r) =>
    (!history.provider || history.provider === r.provider) &&
    (!search || [r.id, r.task_title, r.provider, r.model, r.project_name].some(
      (value) => value?.toLowerCase().includes(search))));
  const offset = history.offset ?? 0;
  const totalIn = scoped.reduce((a, r) => a + r.input_tokens, 0);
  const totalOut = scoped.reduce((a, r) => a + r.output_tokens, 0);
  const totalCache = scoped.reduce((a, r) => a + r.cached_tokens, 0);
  const apiSpend = scoped.filter((r) => r.billing_type === "api").reduce((a, r) => a + r.cost_usd, 0);
  const subEquiv = scoped.filter((r) => r.billing_type !== "api").reduce((a, r) => a + r.estimated_equivalent_usd, 0);

  const byProvMap = new Map<string, UsageSummary["by_provider"][number]>();
  const byModelMap = new Map<string, UsageSummary["by_model"][number]>();
  const byProjMap = new Map<string, UsageSummary["by_project"][number]>();

  for (const r of scoped) {
    const p = byProvMap.get(r.provider) || {
      provider: r.provider,
      billing_type: r.billing_type,
      run_count: 0,
      input_tokens: 0,
      output_tokens: 0,
      cached_tokens: 0,
      api_spend_usd: 0,
      estimated_equivalent_usd: 0,
      duration_ms: 0,
    };
    p.run_count += 1;
    p.input_tokens += r.input_tokens;
    p.output_tokens += r.output_tokens;
    p.cached_tokens += r.cached_tokens;
    p.api_spend_usd += r.cost_usd;
    p.estimated_equivalent_usd += r.estimated_equivalent_usd;
    p.duration_ms += r.duration_ms || 90_000;
    byProvMap.set(r.provider, p);

    const mk = `${r.provider}:${r.model}`;
    const m = byModelMap.get(mk) || {
      provider: r.provider,
      model: r.model,
      billing_type: r.billing_type,
      run_count: 0,
      input_tokens: 0,
      output_tokens: 0,
      cached_tokens: 0,
      api_spend_usd: 0,
      estimated_equivalent_usd: 0,
    };
    m.run_count += 1;
    m.input_tokens += r.input_tokens;
    m.output_tokens += r.output_tokens;
    m.cached_tokens += r.cached_tokens;
    m.api_spend_usd += r.cost_usd;
    m.estimated_equivalent_usd += r.estimated_equivalent_usd;
    byModelMap.set(mk, m);

    const pr = byProjMap.get(r.project_id) || {
      project_id: r.project_id,
      project_name: r.project_name || r.project_id,
      run_count: 0,
      input_tokens: 0,
      output_tokens: 0,
      api_spend_usd: 0,
      estimated_equivalent_usd: 0,
    };
    pr.run_count += 1;
    pr.input_tokens += r.input_tokens;
    pr.output_tokens += r.output_tokens;
    pr.api_spend_usd += r.cost_usd;
    pr.estimated_equivalent_usd += r.estimated_equivalent_usd;
    byProjMap.set(r.project_id, pr);
  }

  return {
    window_days: days,
    totals: {
      total_runs: scoped.length,
      total_input_tokens: totalIn,
      total_output_tokens: totalOut,
      total_cached_tokens: totalCache,
      api_spend_usd: Number(apiSpend.toFixed(4)),
      api_reported_usd: scoped.reduce((sum, r) => sum + (r.billing_type === "api" && r.cost_source === "reported" ? r.cost_usd : 0), 0),
      api_estimated_usd: scoped.reduce((sum, r) => sum + (r.billing_type === "api" && r.cost_source === "estimated_api" ? r.cost_usd : 0), 0),
      api_unknown_runs: scoped.filter(r => r.billing_type === "api" && !["reported", "estimated_api"].includes(r.cost_source)).length,
      subscription_equiv_usd: Number(subEquiv.toFixed(4)),
      total_equivalent_usd: Number((apiSpend + subEquiv).toFixed(4)),
      total_duration_ms: scoped.reduce((a, r) => a + (r.duration_ms || 90_000), 0),
    },
    by_provider: Array.from(byProvMap.values()),
    by_model: Array.from(byModelMap.values()),
    by_project: Array.from(byProjMap.values()),
    history_count: matches.length,
    per_prompt: matches.slice(offset, offset + (history.limit ?? 100)).map((r) => ({
      id: r.id,
      task_title: r.task_title,
      provider: r.provider,
      model: r.model,
      effort: r.effort,
      billing_type: r.billing_type,
      status: r.status,
      input_tokens: r.input_tokens,
      output_tokens: r.output_tokens,
      cached_tokens: r.cached_tokens,
      cost_usd: r.cost_usd,
      estimated_equivalent_usd: r.estimated_equivalent_usd,
      cost_source: r.cost_source,
      duration_ms: r.duration_ms || 120_000,
      started_at: r.started_at,
      project_name: r.project_name || "acme-checkout",
    })),
  };
}

function isoFromNow(minutes: number): string {
  return new Date(Date.now() + minutes * 60_000).toISOString();
}

const DEMO_QUOTAS: QuotasResponse = {
  fetched_at: new Date().toISOString(),
  providers: [
    {
      provider: "agy",
      display_name: "Antigravity (Google AI Ultra)",
      source: "demo-live",
      status: "live",
      groups: [
        {
          name: "Gemini 4 & Claude Pool",
          buckets: [
            { id: "neon", name: "Gemini 4 Neon", window: "5h rolling", remaining_pct: 82, used_pct: 18, reset_time: isoFromNow(194) },
            { id: "carbon", name: "Gemini 4 Carbon", window: "5h rolling", remaining_pct: 68, used_pct: 32, reset_time: isoFromNow(194) },
            { id: "opus", name: "Claude Opus 5.5", window: "5h rolling", remaining_pct: 74, used_pct: 26, reset_time: isoFromNow(160) },
          ],
        },
      ],
    },
    {
      provider: "codex",
      display_name: "OpenAI Codex (Pro)",
      source: "demo-live",
      status: "live",
      groups: [
        {
          name: "Codex Session & Weekly",
          buckets: [
            { id: "cdx_5h", name: "5-hour window", window: "5h rolling", remaining_pct: 79, used_pct: 21, reset_time: isoFromNow(245) },
            { id: "cdx_7d", name: "Weekly quota", window: "7d rolling", remaining_pct: 88, used_pct: 12, reset_time: isoFromNow(7200) },
          ],
        },
      ],
    },
    {
      provider: "openrouter",
      display_name: "OpenRouter API",
      source: "demo-live",
      status: "live",
      balance: {
        total_credits_usd: 25.0,
        total_account_usage_usd: 4.18,
        account_remaining_usd: 20.82,
        usage_daily_usd: 0.04,
        usage_monthly_usd: 1.92,
      },
    },
    {
      provider: "lutheos",
      display_name: "Lutheos API",
      source: "demo-live",
      status: "live",
      balance: {
        total_credits_usd: 15.0,
        total_account_usage_usd: 1.45,
        account_remaining_usd: 13.55,
        usage_daily_usd: 0.01,
        usage_monthly_usd: 0.64,
      },
    },
  ],
};

function buildDiffPreview(run: RunRecord): DiffPreviewResponse {
  const thread = buildResumeThread(run, state.runs);
  const activeSibling = thread.find((r) => r.id !== run.id && isActiveRunStatus(r.status));
  const mergedInThread = thread.find((r) => Boolean(r.merged_at));
  const isAbsoluteTip = thread.length === 0 || thread[thread.length - 1].id === run.id;
  const isClosedRes =
    run.resolution_status === "superseded" ||
    run.resolution_status === "dismissed" ||
    run.resolution_status === "retried";
  const alreadyMerged = Boolean(run.merged_at || mergedInThread);
  const rawBaseBranch = (run.base_branch || "").trim();
  const hasExplicitTarget = Boolean(rawBaseBranch && rawBaseBranch !== "HEAD");
  const warnings: string[] = [];
  const warningCodes: Array<{ code: string; message: string; params?: Record<string, string | number> }> = [];
  const pushWarn = (code: string, message: string, params?: Record<string, string | number>) => {
    warnings.push(message);
    warningCodes.push(params ? { code, message, params } : { code, message });
  };
  if (!alreadyMerged) {
    if (!hasExplicitTarget) {
      pushWarn("no_target_branch", "No explicit target branch is set for this merge (detached HEAD).");
    }
    if (run.status !== "done") {
      pushWarn("run_not_done", "Wait for this worker to finish (`done`) before merging its worktree branch.");
    }
    if (isClosedRes) {
      pushWarn("closed_resolution", `Run is marked '${run.resolution_status}' and cannot be merged.`, {
        resolution: String(run.resolution_status ?? ""),
        sub: String(run.superseded_by_run_id ?? ""),
      });
    }
    if (!run.branch_name || !run.worktree_path) {
      pushWarn("no_active_worktree", "This run no longer has an active worktree branch to merge.");
    }
    if (activeSibling) {
      pushWarn("active_sibling", `Another turn in this thread (${activeSibling.id}) is still active.`, {
        runId: activeSibling.id,
      });
    }
    if (!isAbsoluteTip) {
      const tip = thread[thread.length - 1];
      if (tip.status === "done") {
        pushWarn("newer_turn_done", `Open the latest turn (${tip.id}) in this thread to review and merge.`, {
          runId: tip.id,
        });
      } else {
        pushWarn(
          "newer_turn_dirty",
          `Later turn ${tip.id} (${tip.status}) already touched this shared worktree. Resume it or discard.`,
          { runId: tip.id, status: tip.status },
        );
      }
    }
  }
  return {
    run_id: run.id,
    run_status: run.status,
    branch_name: run.branch_name || `agents/main/${run.role_name}`,
    target_branch: rawBaseBranch,
    current_branch: rawBaseBranch || "HEAD",
    repo_clean: true,
    already_merged: alreadyMerged,
    diff_truncated: false,
    totals_partial: false,
    can_merge:
      hasExplicitTarget &&
      run.status === "done" &&
      Boolean(run.branch_name && run.worktree_path) &&
      !run.merged_at &&
      !mergedInThread &&
      !activeSibling &&
      isAbsoluteTip &&
      !isClosedRes,
    sensitive_files: [],
    warnings,
    warning_codes: warningCodes,
    diff_stat: run.git_diff_stat || "2 files changed, 84 insertions(+), 6 deletions(-)",
    total_files: 2,
    total_additions: 84,
    total_deletions: 6,
    files: [
      {
        path: run.role_name === "frontend" ? "src/components/PaymentRecoveryDrawer.tsx" : "backend/webhooks/idempotency.py",
        status: "modified",
        additions: 62,
        deletions: 6,
        sensitive: false,
        patch: [
          "@@ -18,9 +18,21 @@",
          " def claim_webhook_event(conn, event_id: str, payload_hash: str) -> bool:",
          "-    cur = conn.execute('INSERT INTO webhook_events VALUES (?, ?)', (event_id, payload_hash))",
          "-    return True",
          "+    cur = conn.execute(",
          "+        'INSERT OR IGNORE INTO webhook_events(id, payload_hash, processed_at) VALUES (?, ?, CURRENT_TIMESTAMP)',",
          "+        (event_id, payload_hash),",
          "+    )",
          "+    return cur.rowcount == 1",
        ].join("\n"),
      },
      {
        path: "tests/test_webhook_idempotency.py",
        status: "added",
        additions: 22,
        deletions: 0,
        sensitive: false,
        patch: [
          "@@ -0,0 +1,12 @@",
          "+def test_duplicate_webhook_delivery_is_ignored_atomically(db):",
          "+    assert claim_webhook_event(db, 'evt_123', 'sha256:abc') is True",
          "+    assert claim_webhook_event(db, 'evt_123', 'sha256:abc') is False",
        ].join("\n"),
      },
    ],
  };
}

function scheduleDemoQueue(emitEvenIfUnchanged = false): void {
  const executing = state.runs.filter(
    (r) => demoDynamicRunIds.has(r.id) && (r.status === "starting" || r.status === "running"),
  );
  let activeGlobal = executing.length;
  const activeByProv = new Map<string, number>();
  for (const r of executing) {
    activeByProv.set(r.provider, (activeByProv.get(r.provider) || 0) + 1);
  }

  // Strict FIFO promotion of user-dispatched queued demo runs (using monotonic enqueue sequence)
  const queuedFifo = state.runs
    .filter((r) => demoDynamicRunIds.has(r.id) && r.status === "queued")
    .sort((a, b) => (demoQueueOrder.get(a.id) ?? 0) - (demoQueueOrder.get(b.id) ?? 0));

  let changed = false;
  for (const cand of queuedFifo) {
    if (activeGlobal >= DEMO_MAX_CONCURRENT_RUNS) break;
    const provCount = activeByProv.get(cand.provider) || 0;
    if (provCount >= DEMO_MAX_CONCURRENT_PER_PROVIDER) continue;

    cand.status = "starting";
    cand.last_activity_at = new Date().toISOString();
    activeGlobal += 1;
    activeByProv.set(cand.provider, provCount + 1);
    changed = true;

    const runId = cand.id;
    clearDemoRunTimer(runId);
    const startTimer = window.setTimeout(() => {
      demoTimers.delete(runId);
      const target = state.runs.find((r) => r.id === runId);
      if (!target || target.status !== "starting") return;
      target.status = "running";
      target.last_activity_at = new Date().toISOString();
      if (target.isolation === "worktree" && !target.worktree_path) {
        const proj = state.projects.find((p) => p.id === target.project_id) || state.projects[0];
        target.worktree_path = `${proj.root_path}/.pm-worktrees/${runId}`;
        target.branch_name = `agents/demo/${target.role_name || "worker"}-${runId.slice(-4)}`;
      }
      emitUpdate();

      const finishTimer = window.setTimeout(() => {
        demoTimers.delete(runId);
        const doneTarget = state.runs.find((r) => r.id === runId);
        if (!doneTarget || doneTarget.status !== "running") return;
        doneTarget.status = "done";
        doneTarget.exit_code = 0;
        doneTarget.duration_ms = 5_800;
        doneTarget.input_tokens = 24_000;
        doneTarget.output_tokens = 1_800;
        doneTarget.cached_tokens = 16_500;
        doneTarget.cost_usd = doneTarget.billing_type === "api" ? 0.002 : 0;
        doneTarget.estimated_equivalent_usd = 0.032;
        doneTarget.finished_at = new Date().toISOString();
        doneTarget.last_activity_at = doneTarget.finished_at;
        doneTarget.kanban_column = "done";
        doneTarget.summary = doneTarget.resumed_from_run_id
          ? `Follow-up completed in Interactive Demo Sandbox for "${doneTarget.prompt.slice(0, 90)}" — inspect Diff & Merge on this latest turn.`
          : "Completed inside the Interactive Demo Sandbox — click Diff & Merge to inspect simulated changes.";
        if (doneTarget.supersedes_run_id) {
          const old = state.runs.find((r) => r.id === doneTarget.supersedes_run_id);
          if (old) {
            old.resolution_status = "superseded";
            old.superseded_by_run_id = doneTarget.id;
            old.kanban_column = null;
          }
        }
        scheduleDemoQueue(true);
      }, 5_600);
      demoTimers.set(runId, finishTimer);
    }, 350);
    demoTimers.set(runId, startTimer);
  }

  if (changed || emitEvenIfUnchanged) emitUpdate();
}

let demoGuardrails: Record<string, unknown> = {
  max_depth: 1,
  max_runs_per_tree: 8,
  max_concurrent_runs: DEMO_MAX_CONCURRENT_RUNS,
  max_concurrent_per_provider: DEMO_MAX_CONCURRENT_PER_PROVIDER,
  default_write_isolation: "worktree",
  default_read_isolation: "readonly",
  default_timeout_seconds: 900,
  default_stall_timeout_seconds: 300,
  default_autonomy_profile: "project_autonomous",
  auto_resolve_matching_failures: true,
  allow_worker_subdelegation: false,
  allow_paid_api_delegation: false,
  max_daily_paid_api_usd: 2.0,
  retired_models: ["gpt-6.2-sol"],
};

function computeDemoPaidApiProtection() {
  const enabled = Boolean(demoGuardrails.allow_paid_api_delegation);
  const maxDaily = Math.max(0, Number(demoGuardrails.max_daily_paid_api_usd ?? 2.0) || 0);
  const spentToday = 0.05;
  const remaining = Math.max(0, Number((maxDaily - spentToday).toFixed(4)));
  const capReached = maxDaily <= 0 || spentToday >= maxDaily;
  return {
    allow_paid_api_delegation: enabled,
    max_daily_paid_api_usd: maxDaily,
    spent_today_usd: spentToday,
    remaining_today_usd: remaining,
    daily_cap_reached: capReached,
    effective_allowed: enabled && !capReached,
  };
}

export const demoApi = {
  getHealth: async () => ({
    status: "ok",
    version: "demo",
    db_id: "demo-sandbox-memory",
  }),
  getSseTicket: async () => ({ ticket: "demo-static-ticket", expires_in: 3600 }),
  getRoster: async (): Promise<RosterResponse> => ({
    providers: DEMO_PROVIDERS,
    guardrails: { ...demoGuardrails },
    paid_api_protection: computeDemoPaidApiProtection(),
    retired_models: Array.isArray(demoGuardrails.retired_models)
      ? (demoGuardrails.retired_models as string[])
      : ["gpt-6.2-sol"],
    roster: {
      guardrails: { ...demoGuardrails },
      providers: Object.fromEntries(DEMO_PROVIDERS.map((p) => [p.id, p])),
    },
  }),
  saveRoster: async (roster: Record<string, unknown>) => {
    if (roster.guardrails && typeof roster.guardrails === "object") {
      demoGuardrails = {
        ...demoGuardrails,
        ...(roster.guardrails as Record<string, unknown>),
      };
    }
    return {
      status: "ok",
      providers: DEMO_PROVIDERS,
      roster: {
        ...roster,
        guardrails: { ...demoGuardrails },
      },
    };
  },
  discoverModels: async () => ({
    status: "ok",
    updated_providers: DEMO_PROVIDERS.map((p) => p.id),
    providers: DEMO_PROVIDERS,
    roster: { providers: Object.fromEntries(DEMO_PROVIDERS.map((p) => [p.id, p])) },
  }),
  getQuotas: async () => ({ ...DEMO_QUOTAS, fetched_at: new Date().toISOString() }),
  runSync: async () => ({
    status: "ok",
    actions: [
      { target: "agy", kind: "skill_symlink", status: "synced (demo)", path: "~/.gemini/skills/kadvora-orchestrator" },
      { target: "codex", kind: "instructions", status: "synced (demo)", path: "~/.codex/AGENTS.md" },
      { target: "claude", kind: "instructions", status: "synced (demo)", path: "~/.claude/CLAUDE.md" },
    ],
  }),
  getProjects: async () => snapshot().projects,
  updateProject: async (
    projectId: string,
    patch: {
      name?: string;
      icon?: string;
      color?: string;
      autonomy_profile?: ProjectRecord["autonomy_profile"];
      auto_retry_on_recoverable_failure?: boolean;
    },
  ) => {
    const p = state.projects.find((x) => x.id === projectId);
    if (!p) throw new Error("Project not found");
    if (patch.name !== undefined) {
      const cleanName = patch.name.trim();
      if (!cleanName || cleanName.length > 80) {
        throw new Error("Project name must be between 1 and 80 characters.");
      }
      p.name = cleanName;
      for (const r of state.runs) {
        if (r.project_id === projectId) r.project_name = cleanName;
      }
    }
    if (patch.icon !== undefined) p.icon = patch.icon.trim().toLowerCase();
    if (patch.color !== undefined) p.color = patch.color.trim().toLowerCase();
    if (patch.autonomy_profile !== undefined) p.autonomy_profile = patch.autonomy_profile;
    if (patch.auto_retry_on_recoverable_failure !== undefined) {
      p.auto_retry_on_recoverable_failure = patch.auto_retry_on_recoverable_failure;
    }
    emitUpdate();
    return { status: "updated", project: { ...p } };
  },
  updateProjectAutonomy: async (
    projectId: string,
    autonomyProfile: string,
    autoRetryOnRecoverableFailure?: boolean,
  ) => {
    const p = state.projects.find((x) => x.id === projectId);
    if (!p) throw new Error("Project not found");
    p.autonomy_profile = autonomyProfile as ProjectRecord["autonomy_profile"];
    if (autoRetryOnRecoverableFailure !== undefined) {
      p.auto_retry_on_recoverable_failure = autoRetryOnRecoverableFailure;
    }
    emitUpdate();
    return { status: "ok", project: { ...p } };
  },
  discoverProjects: async () =>
    state.projects.map((p) => ({ name: p.name, root_path: p.root_path, is_git: true, registered: true })),
  getBoard: async (rootRunId?: string) =>
    rootRunId ? state.board.filter((b) => b.root_run_id === rootRunId) : [...state.board],
  getRuns: async (projectId?: string) =>
    (projectId ? state.runs.filter((r) => r.project_id === projectId) : state.runs).map((r) => ({ ...r })),
  getRunsWithRevision: async (projectId?: string) => ({
    runs: (projectId ? state.runs.filter((r) => r.project_id === projectId) : state.runs).map((r) => ({ ...r })),
    revision: demoRevision,
    epoch: "demo",
  }),
  getRunDetail: async (runId: string) => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    return {
      run: { ...run },
      events: state.events[runId] || [
        { id: 1, run_id: runId, seq: 1, ts: run.started_at, kind: "status", title: `Demo worker started (${run.provider} · ${run.model})`, payload: {} },
        { id: 2, run_id: runId, seq: 2, ts: run.finished_at || run.last_activity_at || run.started_at, kind: run.status === "failed" ? "error" : "text", title: run.error_message || run.summary || "Working in sandbox...", payload: {} },
      ],
    };
  },
  createRun: async (payload: {
    provider: string;
    task_title: string;
    prompt: string;
    project_path: string;
    model?: string;
    effort?: string;
    isolation?: string;
    role_name?: string;
    caller_label?: string;
    root_run_id?: string | null;
    parent_run_id?: string | null;
    supersedes_run_id?: string | null;
    autonomy_profile?: string | null;
    max_budget_usd?: number | null;
  }) => {
    const id = `run_demo_${Math.random().toString(36).slice(2, 7)}`;
    const project = state.projects.find((p) => p.root_path === payload.project_path) || state.projects[0];
    const prov = DEMO_PROVIDERS.find((p) => p.id === payload.provider);
    if (!prov) {
      throw new Error(`Unknown provider '${payload.provider}' in demo roster.`);
    }
    const chosenModelCheck = (payload.model || prov.default_model || "").trim().toLowerCase();
    const retiredList = Array.isArray(demoGuardrails.retired_models)
      ? (demoGuardrails.retired_models as string[]).map((m) => String(m).trim().toLowerCase())
      : ["gpt-6.2-sol"];
    if (chosenModelCheck && retiredList.includes(chosenModelCheck)) {
      throw new Error(`Model '${payload.model || prov.default_model}' is retired in Guardrails.`);
    }
    if (prov.billing === "api") {
      const paidState = computeDemoPaidApiProtection();
      if (!paidState.allow_paid_api_delegation) {
        throw new Error(
          `Paid API provider '${prov.id}' is disabled by default (double spend protection). Enable it in Settings → Guardrails.`,
        );
      }
      if (paidState.daily_cap_reached) {
        throw new Error(
          `Daily paid API spend cap reached ($${paidState.spent_today_usd.toFixed(2)} / $${paidState.max_daily_paid_api_usd.toFixed(2)} USD).`,
        );
      }
    }
    const roleLow = (payload.role_name || "worker").trim().toLowerCase();
    const normTitle = normalizeTitleForCollision(payload.task_title || "");
    if (normTitle.length >= 6) {
      const dup = state.runs.find(
        (r) =>
          r.project_id === project.id &&
          isActiveRunStatus(r.status) &&
          r.origin === "delegated" &&
          r.id !== payload.supersedes_run_id &&
          (r.role_name || "").trim().toLowerCase() === roleLow &&
          normalizeTitleForCollision(r.task_title) === normTitle,
      );
      if (dup) {
        throw new Error(
          `Active run ${dup.id} is already running this exact task (${roleLow} · '${dup.task_title}').`,
        );
      }
    }
    const previous = state.runs.find(r => r.id === payload.supersedes_run_id);
    const resolvedParentId = payload.parent_run_id || previous?.parent_run_id || null;
    const explicitParent = state.runs.find(r => r.id === resolvedParentId);
    const resolvedRootId = explicitParent?.root_run_id || payload.root_run_id || previous?.root_run_id || id;
    const isolation = prov.kind === "api" ? "readonly" : payload.isolation || "worktree";
    const nowIso = new Date().toISOString();
    const newRun: RunRecord = {
      id,
      project_id: project.id,
      project_name: project.name,
      project_root_path: project.root_path,
      root_run_id: resolvedRootId,
      parent_run_id: resolvedParentId,
      depth: explicitParent ? explicitParent.depth + 1 : resolvedParentId ? 1 : 0,
      call_chain: explicitParent ? `${explicitParent.call_chain} -> ${prov.id}` : prov.id,
      caller_label: payload.caller_label || "Demo Sandbox",
      autonomy_profile: payload.autonomy_profile || project.autonomy_profile,
      max_budget_usd: payload.max_budget_usd ?? null,
      role_name: payload.role_name || "worker",
      provider: prov.id,
      model: payload.model || prov.default_model,
      effort: payload.effort || prov.default_effort,
      mode: isolation === "readonly" ? "plan" : "auto",
      isolation,
      billing_type: prov.billing,
      provider_session_id: prov.kind === "cli" ? `demo_${id}` : null,
      task_title: payload.task_title || "Simulated demo task",
      prompt: payload.prompt,
      command_preview: `${prov.id} --model ${payload.model || prov.default_model}`,
      status: "queued",
      base_branch: project.id === "prj_acme" ? "feature/checkout-v24" : "main",
      base_commit: "a4f912c",
      worktree_path: null,
      branch_name: null,
      pid: null,
      exit_code: null,
      input_tokens: 0,
      output_tokens: 0,
      cached_tokens: 0,
      cost_usd: 0,
      estimated_equivalent_usd: 0,
      cost_source: prov.billing === "api" ? "estimated_api" : "estimated_subscription",
      duration_ms: 0,
      started_at: nowIso,
      last_activity_at: nowIso,
      finished_at: null,
      summary: "Simulated worker queued/active in the interactive browser demo.",
      git_diff_stat: "",
      git_diff: "",
      error_message: "",
      kanban_column: null,
      archived_from_office: false,
      origin: "delegated",
      supersedes_run_id: payload.supersedes_run_id || null,
      resolution_status: null,
    };

    if (payload.supersedes_run_id) {
      const prev = previous;
      if (prev) {
        if (isActiveRunStatus(prev.status)) {
          clearDemoRunTimer(prev.id);
          prev.status = "killed";
          prev.finished_at = nowIso;
          prev.error_message = `Stopped automatically when superseded by ${id}`;
        }
        prev.resolution_status = "retried";
        prev.superseded_by_run_id = id;
      }
    }
    demoDynamicRunIds.add(id);
    demoQueueOrder.set(id, ++demoQueueSeq);
    state.runs.unshift(newRun);
    scheduleDemoQueue(true);

    return {
      status: "started",
      run_status: newRun.status,
      run_id: id,
      supersedes_run_id: payload.supersedes_run_id || null,
    };
  },
  resolveRun: async (
    runId: string,
    payload: { resolution: "superseded" | "dismissed"; superseded_by_run_id?: string | null; note?: string },
  ) => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    run.resolution_status = payload.resolution;
    run.superseded_by_run_id = payload.superseded_by_run_id || null;
    run.resolution_note = payload.note || "";
    run.kanban_column = null;
    emitUpdate();
    return { status: "ok", run: { ...run } };
  },
  resumeRun: async (runId: string, prompt: string) => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    if (isActiveRunStatus(run.status)) {
      throw new Error("Blocked: cannot resume an active or queued run.");
    }
    if (!run.provider_session_id) {
      throw new Error("This run did not capture a resumable provider session_id.");
    }
    if (run.resolution_status === "superseded" || run.resolution_status === "dismissed") {
      throw new Error("Blocked: cannot resume a superseded or dismissed run.");
    }
    if (run.superseded_by_run_id) {
      const sub = state.runs.find((r) => r.id === run.superseded_by_run_id);
      if (sub && (isActiveRunStatus(sub.status) || sub.status === "done")) {
        throw new Error(`Blocked: replacement run ${sub.id} is already ${sub.status}.`);
      }
    }
    const thread = buildResumeThread(run, state.runs);
    const activeSibling = thread.find((r) => r.id !== run.id && isActiveRunStatus(r.status));
    if (activeSibling) {
      throw new Error(`Blocked: another turn (${activeSibling.id}) in this thread is already active.`);
    }
    const existingChild = state.runs.find(
      (r) =>
        r.resumed_from_run_id === run.id &&
        (isActiveRunStatus(r.status) ||
          r.status === "done" ||
          ((r.status === "failed" || r.status === "killed") && r.resolution_status !== "dismissed")),
    );
    if (existingChild) {
      throw new Error(`Blocked: turn already continued in ${existingChild.id}. Resume from the latest turn.`);
    }
    if (run.isolation === "worktree") {
      const mergedPeer = thread.find((r) => Boolean(r.merged_at));
      if (mergedPeer) {
        throw new Error(`Blocked: worktree thread already merged in ${mergedPeer.id}.`);
      }
      if (!run.worktree_path) {
        throw new Error("Blocked: worktree was discarded; launch a fresh task instead.");
      }
    }

    const newId = `run_demo_${Math.random().toString(36).slice(2, 7)}`;
    const nowIso = new Date().toISOString();
    const isReplacingFailed = run.status === "failed" || run.status === "killed";
    const followTitle =
      run.task_title.startsWith("Continuación:") || run.task_title.startsWith("Follow-up:")
        ? run.task_title
        : `Follow-up: ${run.task_title}`;
    const nextTurn: RunRecord = {
      ...run,
      id: newId,
      task_title: followTitle,
      prompt,
      status: "queued",
      pid: null,
      exit_code: null,
      input_tokens: 0,
      output_tokens: 0,
      cached_tokens: 0,
      cost_usd: 0,
      estimated_equivalent_usd: 0,
      started_at: nowIso,
      last_activity_at: nowIso,
      finished_at: null,
      duration_ms: 0,
      summary: `Resuming session ${run.provider_session_id} in demo...`,
      git_diff: "",
      git_diff_stat: "",
      error_message: "",
      kanban_column: null,
      archived_from_office: false,
      resumed_from_run_id: run.id,
      supersedes_run_id: isReplacingFailed ? run.id : null,
      superseded_by_run_id: null,
      resolution_status: null,
      resolution_note: "",
      auto_postmortem_done: false,
      auto_triage: null,
      retry_count: 0,
      merged_at: null,
    };
    if (isReplacingFailed) {
      run.resolution_status = "retried";
      run.superseded_by_run_id = newId;
    }
    demoDynamicRunIds.add(newId);
    demoQueueOrder.set(newId, ++demoQueueSeq);
    state.runs.unshift(nextTurn);
    scheduleDemoQueue(true);
    return { status: "resuming", run_id: newId, resumed_from: runId };
  },
  killRun: async (runId: string, reason: string) => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    if (run.status === "done" || run.status === "failed") {
      throw new Error(`Run is already in terminal state (${run.status}).`);
    }
    clearDemoRunTimer(runId);
    run.status = "killed";
    run.error_message = reason || "Stopped manually in demo";
    run.finished_at = new Date().toISOString();
    run.last_activity_at = run.finished_at;
    run.kanban_column = "attention";
    scheduleDemoQueue(true);
    return { ...run };
  },
  postmortemRun: async (runId: string, saveAsLesson = false): Promise<PostMortemReport> => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    const report: PostMortemReport = {
      run_id: run.id,
      project_id: run.project_id,
      project_name: run.project_name || "acme-checkout",
      task_title: run.task_title,
      provider: run.provider,
      model: run.model,
      status: run.status,
      branch_name: run.branch_name,
      worktree_path: run.worktree_path,
      failure_category: run.auto_triage?.failure_category || "runtime_error",
      recoverable: true,
      root_cause: run.auto_triage?.root_cause || run.error_message || "Simulated post-mortem diagnostic.",
      recommendation: run.auto_triage?.recommendation || "Retry with --supersedes to preserve lineage.",
      errors: [run.error_message || "Simulated diagnostic entry"],
      last_tools: ["read_file", "grep_search"],
      git_diff_stat: run.git_diff_stat,
      suggested_lesson_title: `Avoid ${run.auto_triage?.failure_category || "failure"} on ${run.role_name}`,
      suggested_rule_snippet: "Use isolated worktrees and retry with --supersedes.",
      generated_at: new Date().toISOString(),
    };
    if (saveAsLesson) {
      const lesson: LessonRecord = {
        id: `les_demo_${Date.now()}`,
        project_id: run.project_id,
        project_name: run.project_name,
        run_id: run.id,
        title: report.suggested_lesson_title,
        root_cause: report.root_cause,
        rule_snippet: report.suggested_rule_snippet,
        scope: "project",
        applied_to_agents_md: false,
        created_at: new Date().toISOString(),
      };
      state.lessons.unshift(lesson);
      report.saved_lesson = lesson;
    }
    return report;
  },
  getDiffPreview: async (runId: string, _squash = false): Promise<DiffPreviewResponse> => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    return buildDiffPreview(run);
  },
  mergeRun: async (runId: string, squash = false, cleanup = true) => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    if (run.status !== "done") throw new Error("Only completed (`done`) runs can be merged.");
    if (
      run.resolution_status === "superseded" ||
      run.resolution_status === "dismissed" ||
      run.resolution_status === "retried"
    ) {
      throw new Error(`Run is marked '${run.resolution_status}' and cannot be merged.`);
    }
    if (!run.branch_name || !run.worktree_path) {
      throw new Error("This run does not have an active worktree branch to merge.");
    }
    if (!run.base_branch?.trim() || run.base_branch.trim() === "HEAD") {
      throw new Error("No explicit target branch is set for this merge (detached HEAD).");
    }
    const thread = buildResumeThread(run, state.runs);
    const activeSibling = thread.find((r) => r.id !== run.id && isActiveRunStatus(r.status));
    if (activeSibling) throw new Error(`Another turn (${activeSibling.id}) in this thread is still active.`);
    const mergedPeer = thread.find((r) => Boolean(r.merged_at));
    if (mergedPeer) throw new Error(`Thread was already merged in ${mergedPeer.id}.`);
    const absTip = thread[thread.length - 1];
    if (absTip && absTip.id !== run.id) {
      throw new Error(`Later turn ${absTip.id} (${absTip.status}) already ran on this shared worktree.`);
    }
    const wt = run.worktree_path;
    run.merged_at = new Date().toISOString();
    if (cleanup && wt) {
      for (const peer of state.runs) {
        if (peer.worktree_path === wt) {
          peer.worktree_path = null;
        }
      }
    }
    emitUpdate();
    return {
      status: "merged",
      source_branch: run.branch_name || "agents/demo/branch",
      target_branch: run.base_branch || "main",
      pre_merge_backup_ref: `refs/kadvora-backups/pre-merge-${run.base_branch || "main"}-${run.id}`,
      ...(squash && cleanup && run.branch_name?.startsWith("agents/")
        ? { source_backup_ref: `refs/kadvora-backups/pre-squash-${run.id}` }
        : {}),
      worktree_cleaned: cleanup,
      branch_deleted: cleanup,
    };
  },
  discardRun: async (runId: string) => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    if (isActiveRunStatus(run.status)) {
      throw new Error("Cannot discard worktree while agent is active.");
    }
    const wt = run.worktree_path;
    if (wt) {
      const activeSibling = state.runs.find(
        (r) => r.id !== run.id && r.worktree_path === wt && isActiveRunStatus(r.status),
      );
      if (activeSibling) {
        throw new Error(`Cannot discard worktree while active run ${activeSibling.id} is using it.`);
      }
      for (const peer of state.runs) {
        if (peer.worktree_path === wt) {
          peer.worktree_path = null;
        }
      }
    } else {
      run.worktree_path = null;
    }
    emitUpdate();
    return {
      status: "discarded",
      backup_ref: "refs/kadvora-backups/demo-discard",
      snapshotted_uncommitted: true,
    };
  },
  getTemplates: async () => [...state.templates],
  createTemplate: async (payload: {
    name: string;
    description?: string;
    category?: string;
    default_budget_usd?: number | null;
    steps: MissionTemplateRecord["steps"];
  }) => {
    const tpl: MissionTemplateRecord = {
      id: `tpl_demo_${Date.now()}`,
      name: payload.name,
      description: payload.description || "",
      category: payload.category || "Custom",
      default_budget_usd: payload.default_budget_usd ?? null,
      steps: payload.steps,
      kanban_columns: [],
      board_agreements: [],
      is_builtin: false,
      created_at: new Date().toISOString(),
    };
    state.templates.unshift(tpl);
    return tpl;
  },
  deleteTemplate: async (templateId: string) => {
    state.templates = state.templates.filter((t) => t.id !== templateId);
    return { status: "deleted" };
  },
  launchTemplate: async (templateId: string, payload: { provider_override?: string | null }) => {
    const tpl = state.templates.find((t) => t.id === templateId);
    if (!tpl?.steps.length || tpl.steps.length > Number(demoGuardrails.max_runs_per_tree)) {
      throw new Error("Check template size and mission limits.");
    }
    for (const step of tpl.steps) {
      const target = resolveStep(step, payload.provider_override || "", DEMO_PROVIDERS);
      if (target.issue) throw new Error(target.id + " · " + target.issue);
    }
    const waveSet = new Set((tpl?.steps || []).map((s) => s.parallel_group || 1));
    return {
      status: "launched",
      template_id: templateId,
      template_name: tpl?.name || "Full-Stack Feature Pipeline",
      root_run_id: "run_demo_dir01",
      total_steps: tpl?.steps.length || 4,
      wave_count: Math.max(1, waveSet.size),
      first_wave_run_ids: ["run_demo_dir01"],
    };
  },
  getMission: async (rootRunId: string, _light = false): Promise<MissionTree> => {
    const runs = state.runs
      .filter((r) => r.root_run_id === rootRunId)
      .map((r) => ({ ...r }))
      .reverse();
    const caps = runs.map((r) => r.max_budget_usd).filter((v): v is number => typeof v === "number" && v > 0);
    const cap = caps.length > 0 ? Math.min(...caps) : null;
    const apiSpend = runs.reduce((a, r) => a + (r.billing_type === "api" ? r.cost_usd : 0), 0);
    const equivSpend = runs.reduce((a, r) => a + r.estimated_equivalent_usd, 0);
    const trackedSpend = runs.reduce(
      (a, r) => a + (r.billing_type === "api" ? r.cost_usd : r.estimated_equivalent_usd),
      0,
    );
    const pct = cap ? Math.round((trackedSpend / cap) * 1000) / 10 : 0;
    return {
      root_run_id: rootRunId,
      runs,
      messages: state.messages.filter((m) => m.root_run_id === rootRunId).map((m) => ({ ...m })),
      board: state.board.filter((b) => b.root_run_id === rootRunId).map((b) => ({ ...b })),
      budget: {
        root_run_id: rootRunId,
        max_budget_usd: cap,
        spent_usd: Math.round(trackedSpend * 1e6) / 1e6,
        api_spend_usd: Math.round(apiSpend * 1e6) / 1e6,
        equiv_spend_usd: Math.round(equivSpend * 1e6) / 1e6,
        pct,
        status: !cap ? "unlimited" : trackedSpend >= cap ? "exceeded" : pct >= 80 ? "warning" : "ok",
      },
      totals: {
        run_count: runs.length,
        input_tokens: runs.reduce((a, r) => a + r.input_tokens, 0),
        output_tokens: runs.reduce((a, r) => a + r.output_tokens, 0),
        cached_tokens: runs.reduce((a, r) => a + r.cached_tokens, 0),
        api_cost_usd: runs.reduce((a, r) => a + r.cost_usd, 0),
        estimated_equivalent_usd: equivSpend,
      },
    };
  },
  postMessage: async (
    rootRunId: string,
    payload: { from_label: string; to_target: string; body: string; kind?: string },
  ) => {
    const msg: AgentMessage = {
      id: `msg_demo_${Date.now()}`,
      root_run_id: rootRunId,
      from_run_id: null,
      from_label: payload.from_label,
      to_target: payload.to_target,
      kind: payload.kind || "note",
      body: payload.body,
      read_at: null,
      created_at: new Date().toISOString(),
    };
    state.messages.push(msg);
    emitUpdate();
    return msg;
  },
  postBoard: async (
    rootRunId: string,
    payload: { key: string; value: string; updated_by_label?: string },
  ) => {
    const existing = state.board.find((b) => b.root_run_id === rootRunId && b.key === payload.key);
    const entry: BoardEntry = {
      root_run_id: rootRunId,
      key: payload.key,
      value: payload.value,
      updated_by_run_id: null,
      updated_by_label: payload.updated_by_label || "Demo User",
      updated_at: new Date().toISOString(),
    };
    if (existing) {
      Object.assign(existing, entry);
    } else {
      state.board.push(entry);
    }
    emitUpdate();
    return entry;
  },
  getUsage: async (projectId?: string, days = 30, history?: UsageHistoryQuery) => buildUsageSummary(projectId, days, history),
  getUsageComparison: async (
    projectId?: string,
    days = 7,
    normalizePrices = true,
  ): Promise<UsageComparisonResponse> => {
    const scale = Math.max(1, Math.round(days / 7));
    const projFactor = projectId ? 0.55 : 1;
    const curResolved = Math.max(8, Math.round(28 * scale * projFactor));
    const prevResolved = Math.max(8, Math.round(24 * scale * projFactor));
    const curCostPerTask = normalizePrices ? 0.94 : 0.98;
    const prevCostPerTask = normalizePrices ? 1.68 : 1.54;
    const curTotalEq = Number((curResolved * curCostPerTask).toFixed(2));
    const prevTotalEq = Number((prevResolved * prevCostPerTask).toFixed(2));
    const nowMs = Date.now();
    const dayMs = 86_400_000;
    const curStart = new Date(nowMs - days * dayMs).toISOString();
    const prevStart = new Date(nowMs - days * 2 * dayMs).toISOString();
    const nowIso = new Date(nowMs).toISOString();

    return {
      window_days: days,
      normalize_prices: normalizePrices,
      min_required_resolved: 8,
      verdict: "improved",
      reason_code: "efficiency_gain_verified",
      current: {
        start_at: curStart,
        end_at: nowIso,
        started_tasks: curResolved + 2,
        resolved_tasks: curResolved,
        external_director_runs: Math.max(2, Math.round(6 * scale * projFactor)),
        measured_token_runs: curResolved,
        telemetry_coverage_pct: 96.4,
        cost_per_resolved_task_usd: curCostPerTask,
        total_equivalent_usd: curTotalEq,
        api_spend_usd: Number((0.18 * scale * projFactor).toFixed(4)),
        first_pass_rate_pct: 89.3,
        rework_rate_pct: 10.7,
        median_duration_s: 41.2,
        p90_duration_s: 118.5,
        cache_hit_pct: 84.6,
        light_tier_share_pct: 39.3,
        by_tier: [
          {
            tier: "architecture_deep",
            run_count: Math.max(2, Math.round(curResolved * 0.25)),
            share_pct: 25.0,
            equivalent_usd: Number((curTotalEq * 0.56).toFixed(2)),
          },
          {
            tier: "coding_standard",
            run_count: Math.max(3, Math.round(curResolved * 0.357)),
            share_pct: 35.7,
            equivalent_usd: Number((curTotalEq * 0.37).toFixed(2)),
          },
          {
            tier: "mechanical_light",
            run_count: Math.max(3, Math.round(curResolved * 0.393)),
            share_pct: 39.3,
            equivalent_usd: Number((curTotalEq * 0.07).toFixed(2)),
          },
        ],
        by_model: [
          {
            provider: "codex",
            model: "gpt-6.3-astra",
            tier: "architecture_deep",
            run_count: Math.max(2, Math.round(curResolved * 0.25)),
            equivalent_usd: Number((curTotalEq * 0.56).toFixed(2)),
            first_pass_rate_pct: 92.9,
          },
          {
            provider: "agy",
            model: "gemini-4-neon-high",
            tier: "coding_standard",
            run_count: Math.max(3, Math.round(curResolved * 0.357)),
            equivalent_usd: Number((curTotalEq * 0.37).toFixed(2)),
            first_pass_rate_pct: 90.0,
          },
          {
            provider: "codex",
            model: "gpt-6-luna",
            tier: "mechanical_light",
            run_count: Math.max(3, Math.round(curResolved * 0.393)),
            equivalent_usd: Number((curTotalEq * 0.07).toFixed(2)),
            first_pass_rate_pct: 86.4,
          },
        ],
      },
      previous: {
        start_at: prevStart,
        end_at: curStart,
        started_tasks: prevResolved + 3,
        resolved_tasks: prevResolved,
        external_director_runs: Math.max(2, Math.round(5 * scale * projFactor)),
        measured_token_runs: prevResolved - 1,
        telemetry_coverage_pct: 91.7,
        cost_per_resolved_task_usd: prevCostPerTask,
        total_equivalent_usd: prevTotalEq,
        api_spend_usd: Number((0.31 * scale * projFactor).toFixed(4)),
        first_pass_rate_pct: 87.5,
        rework_rate_pct: 12.5,
        median_duration_s: 54.8,
        p90_duration_s: 152.0,
        cache_hit_pct: 79.2,
        light_tier_share_pct: 8.3,
        by_tier: [
          {
            tier: "architecture_deep",
            run_count: Math.max(4, Math.round(prevResolved * 0.625)),
            share_pct: 62.5,
            equivalent_usd: Number((prevTotalEq * 0.78).toFixed(2)),
          },
          {
            tier: "coding_standard",
            run_count: Math.max(2, Math.round(prevResolved * 0.292)),
            share_pct: 29.2,
            equivalent_usd: Number((prevTotalEq * 0.2).toFixed(2)),
          },
          {
            tier: "mechanical_light",
            run_count: Math.max(1, Math.round(prevResolved * 0.083)),
            share_pct: 8.3,
            equivalent_usd: Number((prevTotalEq * 0.02).toFixed(2)),
          },
        ],
        by_model: [
          {
            provider: "codex",
            model: "gpt-6.3-astra",
            tier: "architecture_deep",
            run_count: Math.max(4, Math.round(prevResolved * 0.625)),
            equivalent_usd: Number((prevTotalEq * 0.78).toFixed(2)),
            first_pass_rate_pct: 88.0,
          },
          {
            provider: "agy",
            model: "gemini-4-neon-high",
            tier: "coding_standard",
            run_count: Math.max(2, Math.round(prevResolved * 0.292)),
            equivalent_usd: Number((prevTotalEq * 0.2).toFixed(2)),
            first_pass_rate_pct: 85.7,
          },
        ],
      },
      deltas: {
        cost_per_resolved_pct: Number(
          (((curCostPerTask - prevCostPerTask) / prevCostPerTask) * 100).toFixed(1),
        ),
        first_pass_pp: 1.8,
        rework_pp: -1.8,
        median_duration_pct: -24.8,
        p90_duration_pct: -22.0,
        api_spend_delta_usd: Number(((-0.13 * scale * projFactor)).toFixed(4)),
      },
    };
  },
  getCatalog: async (): Promise<ModelCatalogResponse> => buildDemoCatalog(false),
  refreshCatalog: async (): Promise<ModelCatalogResponse> => buildDemoCatalog(true),
  getLessons: async (projectId?: string) =>
    projectId
      ? state.lessons.filter((l) => l.project_id === projectId || l.scope === "global")
      : [...state.lessons],
  createLesson: async (payload: {
    project_id: string;
    title: string;
    root_cause: string;
    rule_snippet: string;
    run_id?: string | null;
    scope?: "project" | "global";
  }) => {
    const lesson: LessonRecord = {
      id: `les_demo_${Date.now()}`,
      project_id: payload.project_id,
      run_id: payload.run_id || null,
      title: payload.title,
      root_cause: payload.root_cause,
      rule_snippet: payload.rule_snippet,
      scope: payload.scope || "project",
      applied_to_agents_md: false,
      created_at: new Date().toISOString(),
    };
    state.lessons.unshift(lesson);
    return lesson;
  },
  applyLesson: async (lessonId: string, scope: "project" | "global" = "project") => {
    const l = state.lessons.find((x) => x.id === lessonId);
    if (l) {
      l.applied_to_agents_md = true;
      if (scope === "global") l.applied_global = true;
    }
    return { status: "applied", scope, path: scope === "global" ? "~/.gemini/GEMINI.md (demo)" : "AGENTS.md (demo)" };
  },
  getKanbanColumns: async (projectId?: string) =>
    projectId ? state.kanbanColumns.filter((c) => c.project_id === projectId) : [...state.kanbanColumns],
  createKanbanColumn: async (payload: {
    project_id: string;
    title: string;
    subtitle?: string;
    color?: string;
    slug?: string;
    created_by?: string;
  }) => {
    const col: KanbanColumnRecord = {
      id: `col_demo_${Date.now()}`,
      project_id: payload.project_id,
      slug: payload.slug || payload.title.toLowerCase().replace(/[^a-z0-9]+/g, "_"),
      title: payload.title,
      subtitle: payload.subtitle || "",
      color: payload.color || "violet",
      position: 25,
      is_system: false,
      created_by: payload.created_by || "Demo User",
      created_at: new Date().toISOString(),
    };
    state.kanbanColumns.push(col);
    emitUpdate();
    return col;
  },
  deleteKanbanColumn: async (columnId: string) => {
    const idx = state.kanbanColumns.findIndex((c) => c.id === columnId);
    if (idx === -1) throw new Error("Column not found");
    const [removed] = state.kanbanColumns.splice(idx, 1);
    emitUpdate();
    return { status: "deleted", column: removed };
  },
  moveRunKanban: async (runId: string, columnSlug: string | null) => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    if ((run.status === "failed" || run.status === "killed") && columnSlug === "done") {
      throw new Error("Failed runs cannot be moved to Done — resolve or dismiss them instead.");
    }
    run.kanban_column = columnSlug;
    emitUpdate();
    return { status: "ok", run: { ...run } };
  },
  archiveRun: async (runId: string, archived = true) => {
    const run = state.runs.find((r) => r.id === runId);
    if (!run) throw new Error("Run not found");
    run.archived_from_office = archived;
    emitUpdate();
    return { status: "ok", run: { ...run } };
  },
};

let demoCatalogSyncedAt = new Date(Date.now() - 42 * 60_000).toISOString();

function buildDemoCatalog(refreshed: boolean): ModelCatalogResponse {
  if (refreshed) {
    demoCatalogSyncedAt = new Date().toISOString();
  }
  return {
    updated_at: demoCatalogSyncedAt,
    stale: false,
    ttl_hours: 24,
    sources: {
      models_dev: {
        status: "live",
        updated_at: demoCatalogSyncedAt,
        item_count: 842,
      },
      openrouter: {
        status: "live",
        updated_at: demoCatalogSyncedAt,
        item_count: 348,
      },
      artificial_analysis: {
        status: "live",
        updated_at: demoCatalogSyncedAt,
        item_count: 194,
        tier: "free",
      },
    },
    models: [
      {
        provider: "codex",
        model: "gpt-6.3-astra",
        canonical_id: "openai/gpt-6.3-astra",
        family: "openai",
        tier: "architecture_deep",
        identity_confidence: "exact",
        context_window: 400000,
        pricing_per_1m: { input: 8.0, cache_read: 0.4, output: 40.0, source: "models_dev" },
        aa: {
          slug: "gpt-6-3-astra",
          intelligence_index: 86.4,
          coding_index: 88.9,
          output_tokens_per_second: 94.0,
        },
        local: {
          sample_size: 19,
          confident: true,
          first_pass_success_rate: 0.947,
          median_equivalent_usd: 1.85,
          median_duration_ms: 68400,
        },
      },
      {
        provider: "codex",
        model: "gpt-6-luna",
        canonical_id: "openai/gpt-6-luna",
        family: "openai",
        tier: "mechanical_light",
        identity_confidence: "exact",
        context_window: 256000,
        pricing_per_1m: { input: 0.1, cache_read: 0.01, output: 0.5, source: "models_dev" },
        aa: {
          slug: "gpt-6-luna",
          intelligence_index: 69.2,
          coding_index: 71.5,
          output_tokens_per_second: 238.0,
        },
        local: {
          sample_size: 14,
          confident: true,
          first_pass_success_rate: 0.857,
          median_equivalent_usd: 0.04,
          median_duration_ms: 19200,
        },
      },
      {
        provider: "agy",
        model: "gemini-4-carbon-high",
        canonical_id: "google/gemini-4-carbon",
        family: "gemini",
        tier: "architecture_deep",
        identity_confidence: "canonical",
        context_window: 2000000,
        pricing_per_1m: { input: 4.0, cache_read: 0.2, output: 20.0, source: "models_dev" },
        aa: {
          slug: "gemini-4-carbon",
          intelligence_index: 85.8,
          coding_index: 86.2,
          output_tokens_per_second: 112.0,
        },
        local: {
          sample_size: 11,
          confident: true,
          first_pass_success_rate: 0.909,
          median_equivalent_usd: 1.12,
          median_duration_ms: 54000,
        },
      },
      {
        provider: "agy",
        model: "gemini-4-neon-high",
        canonical_id: "google/gemini-4-neon",
        family: "gemini",
        tier: "coding_standard",
        identity_confidence: "canonical",
        context_window: 1000000,
        pricing_per_1m: { input: 3.0, cache_read: 0.15, output: 15.0, source: "models_dev" },
        aa: {
          slug: "gemini-4-neon",
          intelligence_index: 82.9,
          coding_index: 84.7,
          output_tokens_per_second: 148.0,
        },
        local: {
          sample_size: 22,
          confident: true,
          first_pass_success_rate: 0.909,
          median_equivalent_usd: 0.76,
          median_duration_ms: 41000,
        },
      },
      {
        provider: "agy",
        model: "gemini-4-hydrogen-medium",
        canonical_id: "google/gemini-4-hydrogen",
        family: "gemini",
        tier: "mechanical_light",
        identity_confidence: "canonical",
        context_window: 1000000,
        pricing_per_1m: { input: 1.5, cache_read: 0.075, output: 7.5, source: "models_dev" },
        aa: {
          slug: "gemini-4-hydrogen",
          intelligence_index: 75.4,
          coding_index: 77.1,
          output_tokens_per_second: 265.0,
        },
        local: {
          sample_size: 9,
          confident: true,
          first_pass_success_rate: 0.889,
          median_equivalent_usd: 0.24,
          median_duration_ms: 23500,
        },
      },
      {
        provider: "claude",
        model: "claude-opus-5-6",
        canonical_id: "anthropic/claude-opus-5-6",
        family: "anthropic",
        tier: "architecture_deep",
        identity_confidence: "exact",
        context_window: 500000,
        pricing_per_1m: { input: 15.0, cache_read: 1.5, output: 75.0, source: "models_dev" },
        aa: {
          slug: "claude-opus-5-6",
          intelligence_index: 86.1,
          coding_index: 87.8,
          output_tokens_per_second: 78.0,
        },
        local: {
          sample_size: 7,
          confident: true,
          first_pass_success_rate: 0.928,
          median_equivalent_usd: 2.35,
          median_duration_ms: 72000,
        },
      },
      {
        provider: "claude",
        model: "claude-sonnet-5-6",
        canonical_id: "anthropic/claude-sonnet-5-6",
        family: "anthropic",
        tier: "coding_standard",
        identity_confidence: "exact",
        context_window: 500000,
        pricing_per_1m: { input: 3.0, cache_read: 0.3, output: 15.0, source: "models_dev" },
        aa: {
          slug: "claude-sonnet-5-6",
          intelligence_index: 82.1,
          coding_index: 84.3,
          output_tokens_per_second: 124.0,
        },
        local: {
          sample_size: 16,
          confident: true,
          first_pass_success_rate: 0.875,
          median_equivalent_usd: 0.82,
          median_duration_ms: 46000,
        },
      },
      {
        provider: "opencode",
        model: "deepseek-v4.1-flash-1214",
        canonical_id: "deepseek/deepseek-v4.1-flash",
        family: "open_weights",
        tier: "mechanical_light",
        identity_confidence: "canonical",
        context_window: 164000,
        pricing_per_1m: { input: 0.15, cache_read: 0.003, output: 0.6, source: "openrouter" },
        aa: {
          slug: "deepseek-v4-1-flash",
          intelligence_index: 73.8,
          coding_index: 76.4,
          output_tokens_per_second: 196.0,
        },
        local: {
          sample_size: 6,
          confident: true,
          first_pass_success_rate: 0.833,
          median_equivalent_usd: 0.03,
          median_duration_ms: 21000,
        },
      },
    ],
  };
}
