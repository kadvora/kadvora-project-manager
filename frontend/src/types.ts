export type Lang = "es" | "en";

export interface ProviderStatus {
  id: string;
  display_name: string;
  kind: "cli" | "api";
  installed: boolean;
  available: boolean;
  enabled_setting: boolean | "auto";
  binary_path: string | null;
  version: string | null;
  billing: "subscription" | "api";
  subscription_label: string;
  monthly_subscription_usd: number;
  default_model: string;
  default_effort: string;
  models: string[];
  strengths: string[];
  note: string;
  base_url?: string;
  api_key_env?: string;
  api_key_env_fallbacks?: string[];
}

export type AutonomyProfile = "supervised" | "project_autonomous" | "full_auto";
export type ResolutionStatus = "superseded" | "retried" | "dismissed" | null;

export interface AutoTriageReport {
  run_id: string;
  failure_category: string;
  recoverable: boolean;
  root_cause: string;
  recommendation: string;
  suggested_timeout_seconds?: number | null;
  suggested_retry_command?: string;
  errors?: string[];
  last_tools?: string[];
  suggested_lesson_title?: string;
  suggested_rule_snippet?: string;
  generated_at?: string;
}

export interface ProjectRecord {
  id: string;
  name: string;
  root_path: string;
  icon?: string;
  color?: string;
  autonomy_profile?: AutonomyProfile;
  auto_retry_on_recoverable_failure?: boolean;
  created_at: string;
  last_seen_at: string;
  total_runs?: number;
  active_runs?: number;
  total_api_cost_usd?: number;
  total_equiv_usd?: number;
}

export interface ProjectPatchPayload {
  name?: string;
  icon?: string;
  color?: string;
  autonomy_profile?: AutonomyProfile;
  auto_retry_on_recoverable_failure?: boolean;
}

export interface HealthResponse {
  status: string;
  version: string;
  db_id: string;
}

export interface RunRecord {
  id: string;
  project_id: string;
  project_name?: string;
  project_root_path?: string;
  root_run_id: string;
  parent_run_id: string | null;
  depth: number;
  call_chain: string;
  caller_label: string;
  role_name: string;
  provider: string;
  model: string;
  effort: string;
  mode: string;
  isolation: string;
  billing_type: "subscription" | "api";
  provider_session_id: string | null;
  task_title: string;
  prompt: string;
  command_preview: string;
  status: "queued" | "starting" | "running" | "done" | "failed" | "killed";
  base_branch: string | null;
  base_commit: string | null;
  worktree_path: string | null;
  branch_name: string | null;
  pid: number | null;
  exit_code: number | null;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  cost_usd: number;
  estimated_equivalent_usd: number;
  cost_source: string;
  duration_ms: number;
  queued_duration_ms?: number;
  started_at: string;
  execution_started_at?: string | null;
  finished_at: string | null;
  summary: string;
  git_diff_stat: string;
  git_diff: string;
  error_message: string;
  kanban_column?: string | null;
  archived_from_office?: boolean;
  max_budget_usd?: number | null;
  origin?: "delegated" | "director" | "subagent" | string;
  autonomy_profile?: AutonomyProfile | string;
  supersedes_run_id?: string | null;
  superseded_by_run_id?: string | null;
  resolution_status?: ResolutionStatus;
  resolution_note?: string;
  auto_postmortem_done?: boolean;
  auto_triage?: AutoTriageReport | null;
  retry_count?: number;
  resumed_from_run_id?: string | null;
  merged_at?: string | null;
  last_activity_at?: string;
}

export interface TreeBudgetStatus {
  root_run_id: string;
  max_budget_usd: number | null;
  spent_usd: number;
  api_spend_usd: number;
  equiv_spend_usd: number;
  pct: number;
  status: "ok" | "warning" | "exceeded" | "unlimited";
}

export interface DiffPreviewFile {
  path: string;
  status: "added" | "modified" | "deleted" | "renamed" | string;
  additions: number;
  deletions: number;
  sensitive: boolean;
  truncated?: boolean;
  patch: string;
}

export interface DiffPreviewWarningItem {
  code: string;
  message: string;
  params?: Record<string, string | number>;
}

export interface DiffPreviewResponse {
  run_id: string;
  run_status: string;
  branch_name: string;
  target_branch: string;
  current_branch: string;
  repo_clean: boolean;
  can_merge: boolean;
  sensitive_files: string[];
  warnings: string[];
  warning_codes?: DiffPreviewWarningItem[];
  diff_stat: string;
  diff_truncated?: boolean;
  totals_partial?: boolean;
  already_merged?: boolean;
  total_files: number;
  total_additions: number;
  total_deletions: number;
  files: DiffPreviewFile[];
}

export interface MissionTemplateStep {
  role_name: string;
  provider: string;
  model: string;
  isolation: string;
  parallel_group: number;
  task_title: string;
  prompt_template: string;
}

export interface MissionTemplateRecord {
  id: string;
  name: string;
  description: string;
  category: string;
  default_budget_usd: number | null;
  steps: MissionTemplateStep[];
  kanban_columns: Array<{ title: string; subtitle?: string; color?: string }>;
  board_agreements: Array<{ key: string; value: string }>;
  is_builtin: boolean;
  created_at: string;
}

export interface KanbanColumnRecord {
  id: string;
  project_id: string;
  slug: string;
  title: string;
  subtitle: string;
  color: "slate" | "sky" | "indigo" | "violet" | "amber" | "orange" | "rose" | "emerald" | "cyan" | string;
  position: number;
  is_system: boolean;
  created_by: string;
  created_at: string;
}

export interface RunEvent {
  id: number;
  run_id: string;
  seq: number;
  ts: string;
  kind: string;
  title: string;
  payload: Record<string, unknown>;
}

export interface AgentMessage {
  id: string;
  root_run_id: string;
  from_run_id: string | null;
  from_label: string;
  to_target: string;
  kind: string;
  body: string;
  read_at: string | null;
  created_at: string;
}

export interface BoardEntry {
  root_run_id: string;
  key: string;
  value: string;
  updated_by_run_id: string | null;
  updated_by_label: string;
  updated_at: string;
}

export interface MissionTree {
  root_run_id: string;
  runs: RunRecord[];
  messages: AgentMessage[];
  board: BoardEntry[];
  budget?: TreeBudgetStatus;
  totals: {
    run_count: number;
    input_tokens: number;
    output_tokens: number;
    cached_tokens: number;
    api_cost_usd: number;
    estimated_equivalent_usd: number;
  };
}

export interface UsageHistoryQuery {
  search?: string;
  provider?: string;
  limit?: number;
  offset?: number;
}

export interface UsageSummary {
  history_count: number;
  window_days: number;
  totals: {
    total_runs: number;
    total_input_tokens: number;
    total_output_tokens: number;
    total_cached_tokens: number;
    api_spend_usd: number;
    api_reported_usd: number;
    api_estimated_usd: number;
    api_unknown_runs: number;
    subscription_equiv_usd: number;
    total_equivalent_usd: number;
    total_duration_ms: number;
  };
  by_provider: Array<{
    provider: string;
    billing_type: string;
    run_count: number;
    input_tokens: number;
    output_tokens: number;
    cached_tokens: number;
    api_spend_usd: number;
    estimated_equivalent_usd: number;
    duration_ms: number;
  }>;
  by_model: Array<{
    provider: string;
    model: string;
    billing_type: string;
    run_count: number;
    input_tokens: number;
    output_tokens: number;
    cached_tokens: number;
    api_spend_usd: number;
    estimated_equivalent_usd: number;
  }>;
  by_project: Array<{
    project_id: string;
    project_name: string;
    run_count: number;
    input_tokens: number;
    output_tokens: number;
    api_spend_usd: number;
    estimated_equivalent_usd: number;
  }>;
  per_prompt: Array<{
    id: string;
    task_title: string;
    provider: string;
    model: string;
    effort: string;
    billing_type: string;
    status: string;
    input_tokens: number;
    output_tokens: number;
    cached_tokens: number;
    cost_usd: number;
    estimated_equivalent_usd: number;
    cost_source: string;
    duration_ms: number;
    started_at: string;
    project_name: string;
  }>;
}

export interface PostMortemReport {
  run_id: string;
  project_id: string;
  project_name: string;
  task_title: string;
  provider: string;
  model: string;
  status: string;
  branch_name: string | null;
  worktree_path: string | null;
  failure_category?: string;
  recoverable?: boolean;
  root_cause: string;
  recommendation?: string;
  suggested_timeout_seconds?: number | null;
  suggested_retry_command?: string;
  errors: string[];
  last_tools: string[];
  git_diff_stat: string;
  suggested_lesson_title: string;
  suggested_rule_snippet: string;
  generated_at?: string;
  saved_lesson?: LessonRecord;
}

export interface LessonRecord {
  id: string;
  project_id: string;
  project_name?: string;
  project_root_path?: string;
  run_id: string | null;
  title: string;
  root_cause: string;
  rule_snippet: string;
  plain_problem?: string;
  plain_prevention?: string;
  scope?: "project" | "global";
  applied_to_agents_md: boolean;
  applied_global?: boolean;
  created_at: string;
}

export interface PaidApiProtectionState {
  allow_paid_api_delegation: boolean;
  max_daily_paid_api_usd: number;
  spent_today_usd: number;
  remaining_today_usd: number;
  daily_cap_reached: boolean;
  effective_allowed: boolean;
}

export interface RosterResponse {
  providers: ProviderStatus[];
  guardrails: Record<string, unknown>;
  paid_api_protection?: PaidApiProtectionState;
  recommended_by_role?: Record<string, unknown>;
  recommended_by_tier?: Record<string, unknown>;
  model_intelligence?: CatalogModelEntry[];
  catalog_status?: {
    updated_at: string | null;
    stale: boolean;
    sources: Record<string, CatalogSourceStatus>;
  };
  affinity_policy?: Record<string, unknown>;
  retired_models?: string[];
  roster: Record<string, unknown>;
}

export interface CatalogSourceStatus {
  status: "live" | "stale" | "unconfigured" | "invalid_key" | "forbidden_tier" | "never_synced" | "error" | string;
  updated_at: string | null;
  item_count: number;
  tier?: string;
  error?: string;
}

export interface CatalogModelEntry {
  provider: string;
  model: string;
  canonical_id: string;
  family: string;
  tier: "architecture_deep" | "coding_standard" | "mechanical_light" | string;
  identity_confidence: "exact" | "canonical" | "unresolved" | string;
  is_active?: boolean;
  has_modified_weights?: boolean;
  context_window?: number | null;
  pricing_per_1m?: {
    input: number;
    cache_read: number;
    output: number;
    source: string;
  } | null;
  aa?: {
    slug?: string | null;
    coding_index?: number | null;
    engineering_index?: number | null;
    intelligence_index?: number | null;
    agentic_index?: number | null;
    output_tokens_per_second?: number | null;
  } | null;
  local?: {
    sample_size: number;
    confident: boolean;
    first_pass_success_rate: number | null;
    median_equivalent_usd: number | null;
    median_duration_ms?: number | null;
  };
}

export interface ModelCatalogResponse {
  updated_at: string | null;
  stale: boolean;
  ttl_hours: number;
  sources: Record<string, CatalogSourceStatus>;
  models: CatalogModelEntry[];
}

export interface UsageTierSummary {
  tier: "architecture_deep" | "coding_standard" | "mechanical_light" | string;
  run_count: number;
  share_pct: number;
  equivalent_usd: number;
}

export interface UsageComparisonPeriod {
  start_at: string;
  end_at: string;
  started_tasks: number;
  resolved_tasks: number;
  external_director_runs: number;
  measured_token_runs: number;
  telemetry_coverage_pct: number;
  cost_per_resolved_task_usd: number | null;
  total_equivalent_usd: number;
  api_spend_usd: number;
  first_pass_rate_pct: number | null;
  rework_rate_pct: number | null;
  median_duration_s: number | null;
  p90_duration_s: number | null;
  cache_hit_pct: number;
  light_tier_share_pct: number;
  by_tier: UsageTierSummary[];
  by_model: Array<{
    provider: string;
    model: string;
    tier: string;
    run_count: number;
    equivalent_usd: number;
    first_pass_rate_pct: number;
  }>;
}

export interface UsageComparisonResponse {
  window_days: number;
  normalize_prices: boolean;
  min_required_resolved: number;
  verdict: "improved" | "regressed" | "inconclusive";
  reason_code: "efficiency_gain_verified" | "quality_or_cost_regression" | "steady_within_band" | "insufficient_sample" | string;
  current: UsageComparisonPeriod;
  previous: UsageComparisonPeriod;
  deltas: {
    cost_per_resolved_pct: number | null;
    first_pass_pp: number | null;
    rework_pp: number | null;
    median_duration_pct: number | null;
    p90_duration_pct: number | null;
    api_spend_delta_usd: number;
  };
}

export interface QuotaBucket {
  id: string;
  name: string;
  window: string;
  remaining_pct: number | null;
  used_pct: number | null;
  reset_time?: string | null;
  description?: string;
}

export interface QuotaGroup {
  name: string;
  description?: string;
  buckets: QuotaBucket[];
}

export interface ProviderQuota {
  provider: string;
  display_name: string;
  source: string;
  status: "live" | "setup_hint" | "not_installed" | "unconfigured" | "error";
  groups?: QuotaGroup[];
  balance?: {
    limit_usd?: number | null;
    limit_remaining_usd?: number | null;
    usage_total_usd?: number | null;
    usage_daily_usd?: number | null;
    usage_weekly_usd?: number | null;
    usage_monthly_usd?: number | null;
    total_credits_usd?: number | null;
    total_account_usage_usd?: number | null;
    account_remaining_usd?: number | null;
  } | null;
  note?: string;
  updated_at?: string;
}

export interface QuotasResponse {
  fetched_at: string;
  providers: ProviderQuota[];
}
