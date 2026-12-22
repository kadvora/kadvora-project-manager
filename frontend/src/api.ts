import { demoApi } from "./demoBackend";
import { EN_COMMON, ES_COMMON, getCurrentLang } from "./i18n/core";
import type {
  AgentMessage,
  BoardEntry,
  DiffPreviewResponse,
  HealthResponse,
  KanbanColumnRecord,
  LessonRecord,
  MissionTemplateRecord,
  MissionTemplateStep,
  MissionTree,
  ModelCatalogResponse,
  PostMortemReport,
  ProjectPatchPayload,
  ProjectRecord,
  QuotasResponse,
  RosterResponse,
  RunEvent,
  RunRecord,
  UsageComparisonResponse,
  UsageSummary,
  UsageHistoryQuery,
} from "./types";

export function isDemoMode(): boolean {
  const viteEnv = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;
  if (viteEnv?.VITE_DEMO_MODE === "true") return true;
  if (typeof window !== "undefined") {
    try {
      return new URLSearchParams(window.location.search).get("demo") === "1";
    } catch {
      return false;
    }
  }
  return false;
}

export function getLocalAuthToken(): string {
  if (typeof document !== "undefined") {
    const meta = document.querySelector<HTMLMetaElement>('meta[name="kadvora-token"]');
    if (meta?.content?.trim()) return meta.content.trim();
  }
  const viteEnv = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;
  return viteEnv?.VITE_KADVORA_TOKEN?.trim() || "";
}

async function reqWithResponse<T>(
  url: string,
  init?: RequestInit & { timeoutMs?: number },
): Promise<{ data: T; response: Response }> {
  const { timeoutMs, signal: externalSignal, ...fetchInit } = init || {};
  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  const timer =
    typeof timeoutMs === "number" && timeoutMs > 0
      ? window.setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, timeoutMs)
      : null;

  try {
    const authToken = getLocalAuthToken();
    const baseHeaders: Record<string, string> = { "Content-Type": "application/json" };
    if (authToken) {
      baseHeaders["X-Kadvora-Token"] = authToken;
    }
    const res = await fetch(url, {
      headers: { ...baseHeaders, ...(fetchInit.headers || {}) },
      ...fetchInit,
      signal: controller.signal,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const body = await res.json();
        if (body?.detail) detail = String(body.detail);
      } catch {
        // ignore non-json error bodies
      }
      throw new Error(detail);
    }
    const data = (await res.json()) as T;
    return { data, response: res };
  } catch (err) {
    const dict = getCurrentLang() === "en" ? EN_COMMON : ES_COMMON;
    if (timedOut) {
      throw new Error(dict["api.serverUnreachable"]);
    }
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error(dict["api.requestCancelled"]);
    }
    throw err;
  } finally {
    if (timer !== null) window.clearTimeout(timer);
    if (externalSignal) externalSignal.removeEventListener("abort", onExternalAbort);
  }
}

async function req<T>(
  url: string,
  init?: RequestInit & { timeoutMs?: number },
): Promise<T> {
  const { data } = await reqWithResponse<T>(url, init);
  return data;
}

const httpApi = {
  getHealth: () => req<HealthResponse>("/api/health"),
  getSseTicket: () =>
    req<{ ticket: string; expires_in: number }>("/api/auth/sse-ticket", { method: "POST" }),
  getRoster: () => req<RosterResponse>("/api/roster"),
  saveRoster: (roster: Record<string, unknown>) =>
    req<{ status: string; providers: RosterResponse["providers"]; roster: Record<string, unknown> }>(
      "/api/roster",
      { method: "PUT", body: JSON.stringify({ roster }) },
    ),
  discoverModels: () =>
    req<{
      status: string;
      updated_providers: string[];
      providers: RosterResponse["providers"];
      roster: Record<string, unknown>;
    }>("/api/roster/discover", { method: "POST" }),
  getQuotas: (refresh = false) => req<QuotasResponse>(`/api/quotas?refresh=${refresh}`),
  runSync: (syncAll = false) =>
    req<{ status: string; actions: Array<{ target: string; kind: string; status: string; path: string }> }>(
      `/api/sync?sync_all=${syncAll}`,
      { method: "POST" },
    ),
  getProjects: () => req<ProjectRecord[]>("/api/projects"),
  updateProject: (projectId: string, patch: ProjectPatchPayload) =>
    req<{ status: string; project: ProjectRecord }>(
      `/api/projects/${encodeURIComponent(projectId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      },
    ),
  updateProjectAutonomy: (
    projectId: string,
    autonomyProfile: string,
    autoRetryOnRecoverableFailure?: boolean,
  ) =>
    req<{ status: string; project: ProjectRecord }>(
      `/api/projects/${encodeURIComponent(projectId)}/autonomy`,
      {
        method: "PUT",
        body: JSON.stringify({
          autonomy_profile: autonomyProfile,
          ...(autoRetryOnRecoverableFailure !== undefined
            ? { auto_retry_on_recoverable_failure: autoRetryOnRecoverableFailure }
            : {}),
        }),
      },
    ),
  discoverProjects: () =>
    req<Array<{ name: string; root_path: string; is_git: boolean; registered: boolean }>>(
      "/api/projects/discover",
    ),
  getBoard: (rootRunId?: string) =>
    req<BoardEntry[]>(
      rootRunId ? `/api/board?root_run_id=${encodeURIComponent(rootRunId)}` : "/api/board",
    ),
  getRuns: (projectId?: string) =>
    req<RunRecord[]>(
      projectId
        ? `/api/runs?light=true&project_id=${encodeURIComponent(projectId)}`
        : "/api/runs?light=true",
    ),
  getRunsWithRevision: async (projectId?: string, offset = 0) => {
    const params = new URLSearchParams({ light: "true", dashboard: "true", offset: String(offset) });
    if (projectId) params.set("history_project", projectId);
    const url = "/api/runs?" + params;
    const { data, response } = await reqWithResponse<RunRecord[]>(url);
    const revHeader = response.headers.get("X-Hub-Revision");
    const epochHeader = response.headers.get("X-Hub-Epoch") || "";
    const parsed = revHeader ? Number.parseInt(revHeader, 10) : 0;
    return { runs: data, revision: Number.isFinite(parsed) ? parsed : 0, epoch: epochHeader };
  },
  getRunDetail: (runId: string) =>
    req<{ run: RunRecord; events: RunEvent[] }>(`/api/runs/${encodeURIComponent(runId)}`, {
      timeoutMs: 10000,
    }),
  createRun: (
    payload: {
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
      timeout_seconds?: number | null;
      max_budget_usd?: number | null;
      autonomy_profile?: string | null;
      auto_retry_on_recoverable_failure?: boolean | null;
    },
    signal?: AbortSignal,
  ) =>
    req<{ status: string; run_status?: string; run_id?: string; supersedes_run_id?: string | null }>("/api/runs", {
      method: "POST",
      body: JSON.stringify(payload),
      timeoutMs: 10000,
      signal,
    }),
  resolveRun: (
    runId: string,
    payload: {
      resolution: "superseded" | "dismissed";
      superseded_by_run_id?: string | null;
      note?: string;
    },
  ) =>
    req<{ status: string; run: RunRecord }>(`/api/runs/${encodeURIComponent(runId)}/resolve`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  resumeRun: (runId: string, prompt: string) => {
    const dict = getCurrentLang() === "en" ? EN_COMMON : ES_COMMON;
    return req<{ status: string; run_id: string; resumed_from: string }>(
      `/api/runs/${encodeURIComponent(runId)}/resume`,
      {
        method: "POST",
        body: JSON.stringify({ prompt, caller_label: dict["api.webPanelCaller"] }),
      },
    );
  },
  killRun: (runId: string, reason: string) =>
    req<RunRecord>(`/api/runs/${encodeURIComponent(runId)}/kill`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  postmortemRun: (runId: string, saveAsLesson = false) =>
    req<PostMortemReport>(`/api/runs/${encodeURIComponent(runId)}/postmortem`, {
      method: "POST",
      body: JSON.stringify({ save_as_lesson: saveAsLesson }),
    }),
  getDiffPreview: (runId: string, squash = false) =>
    req<DiffPreviewResponse>(
      `/api/runs/${encodeURIComponent(runId)}/diff-preview${squash ? "?squash=true" : ""}`,
    ),
  mergeRun: (runId: string, squash = false, cleanup = true) =>
    req<{
      status: string;
      source_branch: string;
      target_branch: string;
      pre_merge_backup_ref?: string;
      source_backup_ref?: string;
      worktree_cleaned?: boolean;
      branch_deleted?: boolean;
      cleanup_error?: string;
      restore_error?: string;
    }>(
      `/api/runs/${encodeURIComponent(runId)}/merge`,
      { method: "POST", body: JSON.stringify({ squash, cleanup }) },
    ),
  discardRun: (runId: string) =>
    req<{ status: string; backup_ref?: string; snapshotted_uncommitted?: boolean }>(
      `/api/runs/${encodeURIComponent(runId)}/discard`,
      {
        method: "POST",
      },
    ),
  getTemplates: () => req<MissionTemplateRecord[]>("/api/templates"),
  createTemplate: (payload: {
    name: string;
    description?: string;
    category?: string;
    default_budget_usd?: number | null;
    steps: MissionTemplateStep[];
    kanban_columns?: Array<{ title: string; subtitle?: string; color?: string }>;
    board_agreements?: Array<{ key: string; value: string }>;
  }) =>
    req<MissionTemplateRecord>("/api/templates", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteTemplate: (templateId: string) =>
    req<{ status: string }>(`/api/templates/${encodeURIComponent(templateId)}`, {
      method: "DELETE",
    }),
  launchTemplate: (
    templateId: string,
    payload: {
      project_path: string;
      goal: string;
      max_budget_usd?: number | null;
      provider_override?: string | null;
      caller_label?: string;
    },
  ) =>
    req<{
      status: string;
      template_id: string;
      template_name: string;
      root_run_id: string;
      total_steps: number;
      wave_count: number;
      first_wave_run_ids: string[];
    }>(`/api/templates/${encodeURIComponent(templateId)}/launch`, {
      method: "POST",
      body: JSON.stringify(payload),
      timeoutMs: 12000,
    }),
  getMission: (rootRunId: string, light = false) =>
    req<MissionTree>(
      `/api/missions/${encodeURIComponent(rootRunId)}${light ? "?light=true" : ""}`,
    ),
  postMessage: (
    rootRunId: string,
    payload: { from_label: string; to_target: string; body: string; kind?: string },
  ) =>
    req<AgentMessage>(`/api/missions/${encodeURIComponent(rootRunId)}/messages`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  postBoard: (
    rootRunId: string,
    payload: { key: string; value: string; updated_by_label?: string },
  ) =>
    req<BoardEntry>(`/api/missions/${encodeURIComponent(rootRunId)}/board`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getUsage: (projectId?: string, days = 30, history: UsageHistoryQuery = {}) => {
    const params = new URLSearchParams({ days: String(days) });
    if (history.search) params.set("search", history.search);
    if (history.provider) params.set("provider", history.provider);
    if (history.limit) params.set("limit", String(history.limit));
    if (history.offset) params.set("offset", String(history.offset));
    if (projectId) params.set("project_id", projectId);
    return req<UsageSummary>(`/api/usage?${params.toString()}`);
  },
  getUsageComparison: (projectId?: string, days = 7, normalizePrices = true) => {
    const params = new URLSearchParams({
      days: String(days),
      normalize_prices: String(normalizePrices),
    });
    if (projectId) params.set("project_id", projectId);
    return req<UsageComparisonResponse>(`/api/usage/compare?${params.toString()}`);
  },
  getCatalog: () => req<ModelCatalogResponse>("/api/catalog"),
  refreshCatalog: () => req<ModelCatalogResponse>("/api/catalog/refresh", { method: "POST" }),
  getLessons: (projectId?: string, includeGlobal = true) => {
    const params = new URLSearchParams();
    if (projectId) params.set("project_id", projectId);
    params.set("include_global", String(includeGlobal));
    return req<LessonRecord[]>(`/api/lessons?${params.toString()}`);
  },
  createLesson: (payload: {
    project_id: string;
    title: string;
    root_cause: string;
    rule_snippet: string;
    run_id?: string | null;
    scope?: "project" | "global";
  }) => req<LessonRecord>("/api/lessons", { method: "POST", body: JSON.stringify(payload) }),
  applyLesson: (lessonId: string, scope: "project" | "global" = "project") =>
    req<{ status: string; scope: string; path: string }>(
      `/api/lessons/${encodeURIComponent(lessonId)}/apply`,
      {
        method: "POST",
        body: JSON.stringify({ scope }),
      },
    ),
  getKanbanColumns: (projectId?: string) =>
    req<KanbanColumnRecord[]>(
      projectId
        ? `/api/kanban/columns?project_id=${encodeURIComponent(projectId)}`
        : "/api/kanban/columns",
    ),
  createKanbanColumn: (payload: {
    project_id: string;
    title: string;
    subtitle?: string;
    color?: string;
    slug?: string;
    created_by?: string;
  }) =>
    req<KanbanColumnRecord>("/api/kanban/columns", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteKanbanColumn: (columnId: string) =>
    req<{ status: string; column: KanbanColumnRecord }>(
      `/api/kanban/columns/${encodeURIComponent(columnId)}`,
      { method: "DELETE" },
    ),
  moveRunKanban: (runId: string, columnSlug: string | null) =>
    req<{ status: string; run: RunRecord }>(`/api/runs/${encodeURIComponent(runId)}/kanban`, {
      method: "POST",
      body: JSON.stringify({ column_slug: columnSlug }),
    }),
  archiveRun: (runId: string, archived = true) =>
    req<{ status: string; run: RunRecord }>(`/api/runs/${encodeURIComponent(runId)}/archive`, {
      method: "POST",
      body: JSON.stringify({ archived }),
    }),
};

export const api: typeof httpApi = isDemoMode() ? demoApi : httpApi;
