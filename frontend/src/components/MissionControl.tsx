import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  ArrowUpRight,
  BookPlus,
  Bot,
  CheckCheck,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardList,
  Clock,
  Code2,
  GitBranch,
  GitMerge,
  History,
  KanbanSquare,
  Layers,
  Loader2,
  MessageSquare,
  OctagonX,
  Plus,
  RotateCcw,
  Send,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api";
import { localizeKanbanColumn, translate, useI18n } from "../i18n";
import { HorizontalScrollRail } from "./HorizontalScrollRail";
import {
  formatAgreementKey,
  formatLastActivity,
  formatModelName,
  formatProviderShortLabel,
  formatRoleName,
  formatRunDuration,
  formatUsageSummaryLine,
  getProviderTheme,
} from "../officeData";
import { getMergeFilter, isActiveRunStatus, isExecutingRunStatus, isResolvedFailedRun } from "../officeLayout";
import type {
  AgentMessage,
  BoardEntry,
  KanbanColumnRecord,
  Lang,
  ProjectRecord,
  ProviderStatus,
  RunRecord,
} from "../types";
import type { HirePreset } from "./DelegateModal";
import { DirectorQuickBar } from "./DirectorQuickBar";
import { StyledSelect } from "./StyledSelect";

interface MissionControlProps {
  runs: RunRecord[];
  allRuns?: RunRecord[];
  messages: AgentMessage[];
  boardEntries: BoardEntry[];
  kanbanColumns: KanbanColumnRecord[];
  projects: ProjectRecord[];
  providers?: ProviderStatus[];
  selectedProjectId: string;
  onSelectRun: (run: RunRecord) => void;
  onInspectDiff?: (run: RunRecord) => void;
  onOpenRunById?: (runId: string) => void;
  onHirePreset?: (preset: HirePreset) => void;
  onResume: (run: RunRecord) => void;
  onRelaunch?: (run: RunRecord) => void;
  onRefresh: () => void;
}

type ViewMode = "kanban" | "tree";

const COLOR_DOTS: Record<string, string> = {
  slate: "bg-neutral-400",
  sky: "bg-sky-500 animate-pulse",
  indigo: "bg-teal-500",
  violet: "bg-violet-500",
  cyan: "bg-cyan-500",
  amber: "bg-amber-500",
  orange: "bg-orange-500",
  rose: "bg-rose-500",
  emerald: "bg-emerald-500",
};

const COLOR_TOP_BAR: Record<string, string> = {
  slate: "bg-neutral-400/60",
  sky: "bg-sky-500",
  indigo: "bg-teal-500",
  violet: "bg-violet-500",
  cyan: "bg-cyan-500",
  amber: "bg-amber-500",
  orange: "bg-orange-500",
  rose: "bg-rose-500",
  emerald: "bg-emerald-500",
};

const FALLBACK_COLUMNS: KanbanColumnRecord[] = [
  {
    id: "sys_queued",
    project_id: "",
    slug: "queued",
    title: "Queued / Plan",
    subtitle: "Waiting for turn",
    color: "slate",
    position: 10,
    is_system: true,
    created_by: "System",
    created_at: "",
  },
  {
    id: "sys_running",
    project_id: "",
    slug: "running",
    title: "Working",
    subtitle: "Running now",
    color: "sky",
    position: 20,
    is_system: true,
    created_by: "System",
    created_at: "",
  },
  {
    id: "sys_attention",
    project_id: "",
    slug: "attention",
    title: "Attention / Review",
    subtitle: "Needs Post-Mortem",
    color: "rose",
    position: 30,
    is_system: true,
    created_by: "System",
    created_at: "",
  },
  {
    id: "sys_done",
    project_id: "",
    slug: "done",
    title: "Done",
    subtitle: "Ready to review / Merge",
    color: "emerald",
    position: 40,
    is_system: true,
    created_by: "System",
    created_at: "",
  },
];

const RESOLVED_HISTORY_COLUMN: KanbanColumnRecord = {
  id: "sys_resolved_history",
  project_id: "",
  slug: "resolved",
  title: "Resolved History",
  subtitle: "Superseded or dismissed failures (not successes)",
  color: "slate",
  position: 999,
  is_system: true,
  created_by: "System",
  created_at: "",
};

export function formatFailureCategoryLabel(category?: string, lang: Lang = "es"): string {
  switch (category) {
    case "headless_permission_denied":
      return translate(lang, "kanban.failure.headless_permission_denied");
    case "headless_mcp_permission_denied":
      return translate(lang, "kanban.failure.headless_mcp_permission_denied");
    case "stalled_no_output":
      return translate(lang, "kanban.failure.stalled_no_output");
    case "timeout":
      return translate(lang, "kanban.failure.timeout");
    case "rate_limit":
      return translate(lang, "kanban.failure.rate_limit");
    case "transient_api_error":
      return translate(lang, "kanban.failure.transient_api_error");
    case "config_or_model_error":
      return translate(lang, "kanban.failure.config_or_model_error");
    case "process_interrupted":
      return translate(lang, "kanban.failure.process_interrupted");
    default:
      return translate(lang, "kanban.failure.default");
  }
}

const SYSTEM_COLUMN_SLUGS = new Set(["queued", "running", "attention", "done"]);

export function resolveRunColumnSlug(run: RunRecord, validSlugs: Set<string>): string {
  if (isResolvedFailedRun(run)) {
    return "resolved";
  }
  const isFailedOrKilled = run.status === "failed" || run.status === "killed";
  // Unresolved failures/kills must always surface in Error / Review even if previously placed in a custom column
  if (isFailedOrKilled) return "attention";
  // Custom user/director columns override placement; system columns are ALWAYS derived from run.status
  // so runs never remain visually trapped in `queued` or `running` after transitioning states.
  if (
    run.kanban_column &&
    validSlugs.has(run.kanban_column) &&
    !SYSTEM_COLUMN_SLUGS.has(run.kanban_column)
  ) {
    return run.kanban_column;
  }
  if (run.status === "queued" || run.status === "starting") return "queued";
  if (run.status === "running") return "running";
  return "done";
}

function sortMissionDFS(group: RunRecord[]): RunRecord[] {
  const byId = new Map(group.map((r) => [r.id, r]));
  const children = new Map<string | null, RunRecord[]>();
  for (const r of group) {
    const parentKey = r.parent_run_id && byId.has(r.parent_run_id) ? r.parent_run_id : null;
    const list = children.get(parentKey) || [];
    list.push(r);
    children.set(parentKey, list);
  }
  for (const list of children.values()) {
    list.sort((a, b) => a.started_at.localeCompare(b.started_at));
  }
  const ordered: RunRecord[] = [];
  const visited = new Set<string>();
  function walk(parentId: string | null) {
    for (const node of children.get(parentId) || []) {
      if (visited.has(node.id)) continue;
      visited.add(node.id);
      ordered.push(node);
      walk(node.id);
    }
  }
  walk(null);
  for (const r of group) {
    if (!visited.has(r.id)) ordered.push(r);
  }
  return ordered;
}

export function MissionControl({
  runs,
  allRuns,
  messages,
  boardEntries,
  kanbanColumns,
  projects,
  providers = [],
  selectedProjectId,
  onSelectRun,
  onInspectDiff,
  onOpenRunById,
  onHirePreset,
  onResume,
  onRelaunch,
  onRefresh,
}: MissionControlProps) {
  const { lang, locale, t } = useI18n();
  const [viewMode, setViewMode] = useState<ViewMode>("kanban");
  const [showResolvedHistory, setShowResolvedHistory] = useState(false);
  const [mergeProject, setMergeProject] = useState<string | null>(null);
  const [commsOpen, setCommsOpen] = useState(false);
  const [expandedBoardKeys, setExpandedBoardKeys] = useState<Set<string>>(new Set());
  const [confirmKillId, setConfirmKillId] = useState<string | null>(null);
  const [confirmDeleteColId, setConfirmDeleteColId] = useState<string | null>(null);
  const [resolvingRunId, setResolvingRunId] = useState<string | null>(null);
  const [resolveMode, setResolveMode] = useState<"dismissed" | "superseded">("dismissed");
  const [resolveSubRunId, setResolveSubRunId] = useState<string>("");
  const [resolveNote, setResolveNote] = useState<string>("");
  const [busyId, setBusyId] = useState<string | null>(null);

  // Add new column composer
  const [addingCol, setAddingCol] = useState(false);
  const [newColTitle, setNewColTitle] = useState("");
  const [newColSubtitle, setNewColSubtitle] = useState("");
  const [newColColor, setNewColColor] = useState("violet");

  const [msgTarget, setMsgTarget] = useState("all");
  const [msgDraft, setMsgDraft] = useState("");
  const [boardKey, setBoardKey] = useState("");
  const [boardVal, setBoardVal] = useState("");
  const [sending, setSending] = useState(false);

  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [infoBanner, setInfoBanner] = useState<string | null>(null);

  const effectiveProjectId = selectedProjectId || projects[0]?.id || runs[0]?.project_id || "";

  // Deduplicate columns by slug in order of position, localizing system columns
  const displayColumns = useMemo(() => {
    const scoped = selectedProjectId
      ? kanbanColumns.filter((c) => c.project_id === selectedProjectId)
      : kanbanColumns;
    const bySlug = new Map<string, KanbanColumnRecord>();
    for (const col of scoped) {
      if (!bySlug.has(col.slug)) {
        bySlug.set(col.slug, col);
      }
    }
    const rawList = Array.from(bySlug.values()).sort((a, b) => a.position - b.position);
    const list = rawList.length > 0 ? rawList : FALLBACK_COLUMNS;
    return list.map((col) => {
      const loc = localizeKanbanColumn(col, lang);
      return { ...col, title: loc.title, subtitle: loc.subtitle };
    });
  }, [kanbanColumns, selectedProjectId, lang]);

  const validSlugs = useMemo(() => new Set(displayColumns.map((c) => c.slug)), [displayColumns]);

  const runById = useMemo(() => new Map(runs.map((r) => [r.id, r])), [runs]);
  const resolvedFailedRuns = useMemo(() => runs.filter(isResolvedFailedRun), [runs]);
  const {
    active: isPendingFilterActive,
    pendingIds: pendingMergeIdSet,
    visibleRuns,
    hiddenActive,
    hiddenAttention,
  } = useMemo(() => getMergeFilter(runs, selectedProjectId, mergeProject), [runs, selectedProjectId, mergeProject]);
  // Don't silently reactivate the filter when a new diff arrives or the user returns to a project.
  if (mergeProject !== null && !isPendingFilterActive) setMergeProject(null);

  const [now, setNow] = useState(Date.now);
  const hasLiveCards = visibleRuns.some((run) => isExecutingRunStatus(run.status));
  useEffect(() => {
    if (!hasLiveCards) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 10_000);
    return () => window.clearInterval(timer);
  }, [hasLiveCards]);

  function lastActivity(run: RunRecord) {
    if (!isExecutingRunStatus(run.status)) return null;
    const age = formatLastActivity(run.last_activity_at, lang, now);
    if (!age || !run.last_activity_at) return null;
    return (
      <time dateTime={run.last_activity_at} title={new Date(run.last_activity_at).toLocaleString(locale)}
        className="inline-flex items-center gap-1.5 text-xs text-[var(--ui-text-secondary)] tabular-nums">
        <Clock aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
        {t("kanban.lastActivity", { age })}
      </time>
    );
  }

  const boardColumns = useMemo(() => {
    if (isPendingFilterActive) {
      const occupied = new Set(visibleRuns.map((r) => resolveRunColumnSlug(r, validSlugs)));
      return displayColumns.filter((col) => occupied.has(col.slug));
    }
    if (!showResolvedHistory) return displayColumns;
    const locResolved = localizeKanbanColumn(RESOLVED_HISTORY_COLUMN, lang);
    return [
      ...displayColumns,
      { ...RESOLVED_HISTORY_COLUMN, title: locResolved.title, subtitle: locResolved.subtitle },
    ];
  }, [displayColumns, showResolvedHistory, lang, isPendingFilterActive, visibleRuns, validSlugs]);

  const [selectedCommsRoot, setSelectedCommsRoot] = useState<string>("all");

  const missionMap = new Map<string, RunRecord[]>();
  for (const run of visibleRuns) {
    const key = run.root_run_id || run.id;
    const list = missionMap.get(key) || [];
    list.push(run);
    missionMap.set(key, list);
  }
  // The board filter must never change the selected chat thread or its recipients.
  const commsRoots = new Map<string, RunRecord>();
  for (const run of runs) {
    const root = run.root_run_id || run.id;
    if (!commsRoots.has(root)) commsRoots.set(root, run);
  }
  const missionIds = Array.from(commsRoots.keys());
  const effectiveCommsRoot =
    selectedCommsRoot !== "all" && missionIds.includes(selectedCommsRoot)
      ? selectedCommsRoot
      : "all";
  const activeCommsRoot =
    effectiveCommsRoot === "all" ? missionIds[0] || "" : effectiveCommsRoot;

  const visibleMessages =
    effectiveCommsRoot === "all"
      ? messages
      : messages.filter((m) => m.root_run_id === effectiveCommsRoot);
  const visibleBoard =
    effectiveCommsRoot === "all"
      ? boardEntries
      : boardEntries.filter((b) => b.root_run_id === effectiveCommsRoot);

  const recipientOptions = useMemo(() => {
    const base: Array<{ value: string; label: string }> = [
      { value: "all", label: t("kanban.recipientAll") },
      { value: "director", label: t("kanban.recipientDirector") },
    ];
    const seen = new Set(base.map((o) => o.value));
    for (const r of runs) {
      const key = (r.role_name || "").trim().toLowerCase();
      if (key && !seen.has(key)) {
        seen.add(key);
        base.push({ value: key, label: formatRoleName(r.role_name, lang) });
      }
    }
    return base;
  }, [runs, lang, t]);

  async function handleAddColumn(preset?: { title: string; subtitle: string; color: string }) {
    const title = (preset ? preset.title : newColTitle).trim();
    const subtitle = (preset ? preset.subtitle : newColSubtitle).trim();
    const color = preset ? preset.color : newColColor;
    if (!title) return;
    setErrorBanner(null);

    if (!effectiveProjectId) {
      setErrorBanner(t("kanban.errorSelectProjectForCol"));
      return;
    }
    setSending(true);
    try {
      await api.createKanbanColumn({
        project_id: effectiveProjectId,
        title,
        subtitle,
        color,
        created_by: t("kanban.userLabel"),
      });
      setNewColTitle("");
      setNewColSubtitle("");
      setAddingCol(false);
      setInfoBanner(t("kanban.infoColCreated", { title }));
      onRefresh();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : t("kanban.errorCreateCol"));
      setInfoBanner(null);
    } finally {
      setSending(false);
    }
  }

  async function handleDeleteColumn(col: KanbanColumnRecord) {
    setErrorBanner(null);
    setBusyId(col.id);
    try {
      await api.deleteKanbanColumn(col.id);
      setConfirmDeleteColId(null);
      onRefresh();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : t("kanban.errorDeleteCol"));
      setInfoBanner(null);
    } finally {
      setBusyId(null);
    }
  }

  async function handleMoveRun(runId: string, columnSlug: string) {
    setErrorBanner(null);
    const targetSlug = columnSlug === "auto" ? null : columnSlug;
    setBusyId(runId);
    try {
      await api.moveRunKanban(runId, targetSlug);
      onRefresh();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : t("kanban.errorMoveRun"));
      setInfoBanner(null);
    } finally {
      setBusyId(null);
    }
  }

  async function handleKill(runId: string) {
    setBusyId(runId);
    setErrorBanner(null);
    try {
      await api.killRun(runId, t("kanban.killReason"));
      setConfirmKillId(null);
      onRefresh();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : t("kanban.errorKill"));
    } finally {
      setBusyId(null);
    }
  }

  async function handleQuickPostMortemLesson(run: RunRecord) {
    setBusyId(run.id);
    setErrorBanner(null);
    try {
      const report = await api.postmortemRun(run.id, true);
      setInfoBanner(
        report.saved_lesson
          ? t("kanban.infoPostmortemLesson", { title: report.saved_lesson.title })
          : t("kanban.infoPostmortemDone", { runId: run.id }),
      );
      onRefresh();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : t("kanban.errorPostmortem"));
    } finally {
      setBusyId(null);
    }
  }

  function openInlineResolve(run: RunRecord) {
    setResolvingRunId(run.id);
    const defaultSub =
      run.superseded_by_run_id ||
      runs.find((r) => r.project_id === run.project_id && r.status === "done" && r.id !== run.id)?.id ||
      "";
    setResolveMode(run.superseded_by_run_id ? "superseded" : "dismissed");
    setResolveSubRunId(defaultSub);
    setResolveNote("");
  }

  async function handleConfirmResolve(run: RunRecord) {
    setBusyId(run.id);
    setErrorBanner(null);
    try {
      await api.resolveRun(run.id, {
        resolution: resolveMode,
        superseded_by_run_id: resolveMode === "superseded" ? resolveSubRunId || null : null,
        note: resolveNote.trim(),
      });
      setResolvingRunId(null);
      setResolveNote("");
      setInfoBanner(
        resolveMode === "superseded"
          ? t("kanban.infoResolvedSuperseded", { title: run.task_title })
          : t("kanban.infoResolvedDismissed", { title: run.task_title }),
      );
      onRefresh();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : t("kanban.errorResolve"));
    } finally {
      setBusyId(null);
    }
  }

  function handleNavigateToRun(targetRunId: string) {
    const found = runById.get(targetRunId);
    if (found) {
      onSelectRun(found);
    } else if (onOpenRunById) {
      onOpenRunById(targetRunId);
    }
  }

  async function handleSendMsg() {
    if (!msgDraft.trim() || !activeCommsRoot) return;
    setSending(true);
    try {
      await api.postMessage(activeCommsRoot, {
        from_label: t("kanban.userLabel"),
        to_target: msgTarget || "all",
        body: msgDraft.trim(),
        kind: "note",
      });
      setMsgDraft("");
      onRefresh();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : t("kanban.errorSendMsg"));
    } finally {
      setSending(false);
    }
  }

  async function handleAddBoard() {
    if (!boardKey.trim() || !boardVal.trim() || !activeCommsRoot) return;
    setSending(true);
    try {
      await api.postBoard(activeCommsRoot, {
        key: boardKey.trim(),
        value: boardVal.trim(),
        updated_by_label: t("kanban.userLabel"),
      });
      setBoardKey("");
      setBoardVal("");
      onRefresh();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : t("kanban.errorAddBoard"));
    } finally {
      setSending(false);
    }
  }

  const quickBar = (
    <DirectorQuickBar
      projects={projects}
      providers={providers}
      runs={runs}
      allRuns={allRuns}
      selectedProjectId={selectedProjectId}
      onOpenRunById={onOpenRunById}
      onInspectDiff={onInspectDiff}
      onOpenAdvanced={onHirePreset}
      onRefresh={onRefresh}
    />
  );

  if (runs.length === 0) {
    return (
      <div className="space-y-4">
        {quickBar}
        <div className="ui-card rounded-2xl p-12 text-center">
          <KanbanSquare className="mx-auto mb-3 h-10 w-10 text-[var(--ui-text-muted)]" />
          <h3 className="text-base font-semibold text-[var(--ui-text)]">{t("kanban.emptyTitle")}</h3>
          <p className="mt-1.5 text-sm text-[var(--ui-text-secondary)]">
            {t("kanban.emptyDescBefore")}{" "}
            <code className="rounded bg-[var(--ui-surface-2)] px-1.5 py-0.5 font-mono text-xs text-[var(--ui-accent-text)]">
              pm delegate
            </code>{" "}
            {t("kanban.emptyDescAfter")}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {quickBar}
      {/* Compact Single-Row Header Toolbar (no duplicate project dropdown) */}
      <div className="ui-card flex flex-wrap items-center justify-between gap-3 rounded-2xl px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-base font-semibold tracking-tight text-[var(--ui-text)]">
            {t("kanban.title")}
          </h2>
          <p className="text-xs text-[var(--ui-text-muted)]">
            {t("kanban.subtitle")}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Kanban vs Tree View toggle */}
          <div className="inline-flex rounded-lg border border-[var(--ui-border-strong)] bg-[var(--ui-inset)] p-0.5 text-sm">
            <button
              type="button"
              onClick={() => setViewMode("kanban")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 font-medium transition ${
                viewMode === "kanban"
                  ? "ui-pill-active"
                  : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
              }`}
            >
              <KanbanSquare className="h-4 w-4" />
              {t("kanban.viewKanban", { count: boardColumns.length })}
            </button>
            <button
              type="button"
              onClick={() => setViewMode("tree")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 font-medium transition ${
                viewMode === "tree"
                  ? "ui-pill-active"
                  : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
              }`}
            >
              <Layers className="h-4 w-4" />
              {t("kanban.viewTree")}
            </button>
          </div>

          {pendingMergeIdSet.size > 0 && (
            <button
              type="button"
              aria-pressed={isPendingFilterActive}
              onClick={() => {
                if (!isPendingFilterActive) setShowResolvedHistory(false);
                setMergeProject(isPendingFilterActive ? null : selectedProjectId);
              }}
              title={t("kanban.pendingMergeTitle")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-semibold transition cursor-pointer ${
                isPendingFilterActive ? "ui-pill-active" : "tone-warn hover:opacity-90"
              }`}
            >
              <GitMerge className="h-4 w-4 shrink-0" />
              <span>{t("kanban.pendingMergeBtn")}</span>
              <span className="rounded-full border border-current/25 bg-[var(--ui-surface)]/80 px-1.5 py-0.5 font-mono text-xs font-semibold tabular-nums">
                {pendingMergeIdSet.size}
              </span>
            </button>
          )}

          <button
            type="button"
            aria-pressed={showResolvedHistory}
            onClick={() => {
              setMergeProject(null);
              setShowResolvedHistory((v) => !v);
            }}
            title={t("kanban.toggleResolvedTitle")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition ${
              showResolvedHistory ? "ui-pill-active" : "ui-btn-secondary"
            }`}
          >
            <History className="h-4 w-4" />
            <span>{t("kanban.toggleResolvedLabel")}</span>
            <span className="rounded-full border border-[var(--ui-border)] bg-[var(--ui-surface)] px-1.5 py-0.5 font-mono text-xs font-semibold text-[var(--ui-text)] tabular-nums">
              {resolvedFailedRuns.length}
            </span>
          </button>

          <button
            type="button"
            aria-expanded={commsOpen}
            onClick={() => setCommsOpen((v) => !v)}
            className="ui-btn-secondary inline-flex items-center gap-2 rounded-lg px-3.5 py-1.5 text-sm"
          >
            <ClipboardList className="h-4 w-4 text-[var(--sem-ok-text)]" />
            {t("kanban.commsBtn", { count: visibleBoard.length + visibleMessages.length })}
            {commsOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {isPendingFilterActive && (
        <div className="tone-warn flex flex-wrap items-center justify-between gap-2 rounded-xl px-4 py-2 text-sm">
          <div role="status" className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <strong>{t("kanban.mergeFilter")}</strong>
            <span>{t("kanban.hiddenActive", { count: hiddenActive })}</span>
            <span>{t("kanban.hiddenAttention", { count: hiddenAttention })}</span>
          </div>
          <button type="button" onClick={() => setMergeProject(null)}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-lg px-2 font-semibold hover:bg-current/10">
            <X className="h-4 w-4" aria-hidden="true" />
            {t("kanban.clearMergeFilter")}
          </button>
        </div>
      )}

      {errorBanner && (
        <div className="flex items-center justify-between gap-2 rounded-xl tone-danger px-4 py-2.5 text-sm">
          <span>{errorBanner}</span>
          <button
            type="button"
            onClick={() => setErrorBanner(null)}
            aria-label={t("kanban.closeErrorAria")}
            className="rounded p-1 hover:bg-current/10"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}
      {infoBanner && (
        <div className="flex items-center justify-between gap-2 rounded-xl tone-accent px-4 py-2.5 text-sm">
          <span>{infoBanner}</span>
          <button
            type="button"
            onClick={() => setInfoBanner(null)}
            aria-label={t("kanban.closeNoticeAria")}
            className="rounded p-1 hover:bg-current/10"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Compact inline "+ Nueva columna" bar opened from toolbar */}
      {viewMode === "kanban" && addingCol && !isPendingFilterActive && (
        <div className="ui-card rounded-2xl border-[var(--ui-accent-border)] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="text-sm font-semibold text-[var(--ui-text)]">
                {t("kanban.addColTitle")}
              </h4>
              <span className="text-xs text-[var(--ui-text-muted)]">{t("kanban.quickPresets")}</span>
              {[
                { title: t("kanban.presetQaTitle"), subtitle: t("kanban.presetQaSub"), color: "violet" },
                { title: t("kanban.presetBlockedTitle"), subtitle: t("kanban.presetBlockedSub"), color: "orange" },
                { title: t("kanban.presetMergeTitle"), subtitle: t("kanban.presetMergeSub"), color: "cyan" },
                { title: t("kanban.presetApprovalTitle"), subtitle: t("kanban.presetApprovalSub"), color: "amber" },
              ].map((preset) => (
                <button
                  key={preset.title}
                  type="button"
                  onClick={() => handleAddColumn(preset)}
                  className="ui-btn-secondary rounded-md px-2.5 py-1 text-xs"
                >
                  + {preset.title}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setAddingCol(false)}
              className="ui-btn-ghost rounded-lg p-1.5"
              aria-label={t("kanban.closeAddColAria")}
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <input
              type="text"
              aria-label={t("kanban.colNameAria")}
              value={newColTitle}
              onChange={(e) => setNewColTitle(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleAddColumn()}
              placeholder={t("kanban.colNamePlaceholder")}
              className="ui-input min-w-[220px] flex-1 px-3 py-2"
            />
            <input
              type="text"
              aria-label={t("kanban.colDescAria")}
              value={newColSubtitle}
              onChange={(e) => setNewColSubtitle(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleAddColumn()}
              placeholder={t("kanban.colDescPlaceholder")}
              className="ui-input min-w-[260px] flex-[1.4] px-3 py-2"
            />
            <StyledSelect
              aria-label={t("kanban.colColorAria")}
              value={newColColor}
              onChange={(v) => setNewColColor(v)}
              
            >
              <option value="violet">{t("kanban.colorViolet")}</option>
              <option value="indigo">{t("kanban.colorIndigo")}</option>
              <option value="cyan">{t("kanban.colorCyan")}</option>
              <option value="amber">{t("kanban.colorAmber")}</option>
              <option value="orange">{t("kanban.colorOrange")}</option>
              <option value="emerald">{t("kanban.colorEmerald")}</option>
              <option value="rose">{t("kanban.colorRose")}</option>
            </StyledSelect>
            <button
              type="button"
              disabled={sending || !newColTitle.trim()}
              onClick={() => handleAddColumn()}
              className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm"
            >
              <Plus className="h-4 w-4" />
              {t("kanban.createColBtn")}
            </button>
          </div>
        </div>
      )}

      {/* VIEW 1: FULL-WIDTH FIXED-HEIGHT HORIZONTAL KANBAN BOARD */}
      {viewMode === "kanban" && (
        <HorizontalScrollRail
          heightClass="h-[610px]"
          toolbarAction={!isPendingFilterActive && (
            <button
              type="button"
              onClick={() => setAddingCol((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-semibold transition ${
                addingCol ? "ui-btn-primary" : "tone-accent hover:opacity-90"
              }`}
            >
              <Plus className="h-4 w-4" />
              {t("kanban.newColBtn")}
            </button>
          )}
        >
          {boardColumns.map((col) => {
            const locCol = localizeKanbanColumn(col, lang);
            const dotClass = COLOR_DOTS[col.color] || COLOR_DOTS.indigo;
            const topBarClass = COLOR_TOP_BAR[col.color] || COLOR_TOP_BAR.indigo;
            const isResolvedColumn = col.slug === "resolved";
            const cards = visibleRuns.filter(
              (r) => resolveRunColumnSlug(r, validSlugs) === col.slug,
            );
            const isConfirmingDel = confirmDeleteColId === col.id;

            return (
              <div
                key={col.id}
                className="ui-card flex h-full min-w-[292px] flex-1 max-w-[340px] shrink-0 flex-col overflow-hidden rounded-2xl"
              >
                {/* Thin color accent bar at top */}
                <div className={`h-1 w-full shrink-0 ${topBarClass}`} />

                {/* Column header */}
                <div className="shrink-0 border-b border-[var(--ui-border)] px-3.5 py-3 space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${dotClass}`} />
                        <h3 className="text-sm font-bold tracking-tight text-[var(--ui-text)] truncate">
                          {locCol.title}
                        </h3>
                      </div>
                      {locCol.subtitle && (
                        <p className="mt-0.5 text-xs text-[var(--ui-text-muted)] truncate" title={locCol.subtitle}>
                          {locCol.subtitle}
                        </p>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span className="rounded-full bg-[var(--ui-surface-2)] border border-[var(--ui-border)] px-2 py-0.5 font-mono text-xs font-semibold text-[var(--ui-text-secondary)] tabular-nums">
                        {cards.length}
                      </span>
                      {!col.is_system && !isConfirmingDel && (
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteColId(col.id)}
                          title={t("kanban.deleteColTitle")}
                          aria-label={t("kanban.deleteColAria", { title: locCol.title })}
                          className="ui-btn-ghost rounded-md p-1 hover:text-[var(--sem-danger-text)]"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      )}
                    </div>
                  </div>

                  {!col.is_system && (
                    <div className="inline-flex max-w-full items-center gap-1 rounded-md tone-neutral px-2 py-0.5 text-xs font-medium truncate">
                      <Bot className="h-3 w-3 shrink-0 text-[var(--ui-accent-text)]" />
                      <span className="truncate">{t("kanban.createdBy", { author: col.created_by })}</span>
                    </div>
                  )}

                  {isConfirmingDel && (
                    <div className="flex items-center justify-between gap-2 rounded-lg tone-danger px-2.5 py-1.5 text-xs">
                      <span className="font-medium">{t("kanban.deleteColConfirm")}</span>
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          disabled={busyId === col.id}
                          onClick={() => handleDeleteColumn(col)}
                          className="ui-btn-solid-danger rounded px-2.5 py-0.5 text-xs"
                        >
                          {t("kanban.yes")}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteColId(null)}
                          className="ui-btn-secondary rounded px-2.5 py-0.5 text-xs"
                        >
                          {t("kanban.no")}
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                {/* Independently vertically scrollable cards stack */}
                <div data-kanban-vscroll className="flex-1 space-y-2.5 overflow-y-auto p-2.5">
                  {cards.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-[var(--ui-border-strong)] p-5 text-center text-xs text-[var(--ui-text-muted)]">
                      {t("kanban.emptyColumn")}
                    </div>
                  ) : (
                    cards.map((run) => {
                      const theme = getProviderTheme(run.provider);
                      const isConfirming = confirmKillId === run.id;
                      const isResolved = isResolvedFailedRun(run);
                      const isResolvingInline = resolvingRunId === run.id;
                      const subRun = run.superseded_by_run_id
                        ? runById.get(run.superseded_by_run_id)
                        : undefined;
                      const doneCandidates = isResolvingInline
                        ? runs
                            .filter((r) => r.project_id === run.project_id && r.status === "done" && r.id !== run.id)
                            .slice(0, 12)
                        : [];

                      return (
                        <div
                          key={run.id}
                          className={`ui-inset group rounded-xl p-3 transition hover:border-[var(--ui-accent)] ${
                            isResolved ? "opacity-90 border-dashed" : ""
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() => onSelectRun(run)}
                            className="w-full text-left"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-1.5">
                              <span className="inline-flex items-center gap-1.5 rounded-md border border-[var(--ui-border)] bg-[var(--ui-surface)] px-2 py-0.5 text-xs font-bold text-[var(--ui-text)]">
                                <span
                                  className="h-2.5 w-2.5 rounded-sm"
                                  style={{ backgroundColor: theme.hoodie }}
                                />
                                {formatRoleName(run.role_name, lang)}
                              </span>
                              <div className="flex items-center gap-1.5 max-w-[165px]">
                                {run.resolution_status === "superseded" && (
                                  <span className="rounded-md tone-info px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide">
                                    {t("resolution.superseded")}
                                  </span>
                                )}
                                {run.resolution_status === "dismissed" && (
                                  <span className="rounded-md tone-neutral px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide">
                                    {t("resolution.dismissed")}
                                  </span>
                                )}
                                {run.resolution_status === "retried" && (
                                  <span className="rounded-md tone-accent px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide">
                                    {t("resolution.retried")}
                                  </span>
                                )}
                                <span className="rounded-md bg-[var(--ui-surface-2)] px-1.5 py-0.5 text-xs text-[var(--ui-text-muted)] truncate">
                                  {run.project_name || t("kanban.projectFallback")}
                                </span>
                              </div>
                            </div>

                            <p className="mt-2 text-sm font-semibold leading-snug text-[var(--ui-text)] group-hover:text-[var(--ui-accent-text)] transition">
                              {run.task_title}
                            </p>

                            {lastActivity(run)}
                            <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
                              <span
                                className="rounded px-1.5 py-0.5 font-mono text-[11px] font-bold text-neutral-950"
                                style={{ backgroundColor: theme.accent }}
                              >
                                {formatProviderShortLabel(run.provider, lang)}
                              </span>
                              {run.origin === "director" && (
                                <span className="rounded tone-info px-1.5 py-0.5 text-[10px] font-semibold">
                                  {t("kanban.originDirector")}
                                </span>
                              )}
                              {run.origin === "subagent" && (
                                <span className="rounded tone-accent px-1.5 py-0.5 text-[10px] font-semibold">
                                  {t("kanban.originSubagent")}
                                </span>
                              )}
                              <span className="rounded border border-[var(--ui-border)] bg-[var(--ui-surface)] px-2 py-0.5 font-mono font-medium text-[var(--ui-text-secondary)]">
                                {formatModelName(run.model, run.provider)}
                              </span>
                              <span className="text-[var(--ui-text-muted)] truncate">
                                ← {run.caller_label}
                              </span>
                            </div>

                            {run.branch_name && (() => {
                              const isPendingMerge = pendingMergeIdSet.has(run.id);
                              return (
                                <div
                                  title={run.branch_name}
                                  className={`mt-2 flex items-center justify-between gap-1.5 rounded-lg px-2 py-1 font-mono text-xs ${
                                    isPendingMerge ? "tone-warn" : "tone-ok"
                                  }`}
                                >
                                  <span className="flex min-w-0 items-center gap-1.5">
                                    <GitBranch className="h-3.5 w-3.5 shrink-0" />
                                    <span className="truncate">{run.branch_name}</span>
                                  </span>
                                  {isPendingMerge ? (
                                    <span className="shrink-0 rounded border border-current/30 bg-[var(--ui-surface)]/75 px-1.5 py-0.5 font-sans text-[10px] font-bold uppercase tracking-wide">
                                      {t("kanban.badgeUnmerged")}
                                    </span>
                                  ) : run.merged_at ? (
                                    <span className="shrink-0 rounded border border-current/25 bg-[var(--ui-surface)]/70 px-1.5 py-0.5 font-sans text-[10px] font-bold uppercase tracking-wide">
                                      {t("kanban.badgeMerged")}
                                    </span>
                                  ) : null}
                                </div>
                              );
                            })()}

                            {/* Compact auto-triage hint for unresolved failures */}
                            {!isResolved &&
                              (run.status === "failed" || run.status === "killed") &&
                              run.auto_triage && (
                                <div className="mt-2 rounded-lg border border-[var(--sem-warn-border)] bg-[var(--sem-warn-bg)] px-2.5 py-1.5 text-[11px] leading-snug">
                                  <div className="font-semibold text-[var(--sem-warn-text)]">
                                    <span>
                                      {t(run.status === "failed" ? "status.failed" : "status.killed")} · {formatFailureCategoryLabel(run.auto_triage.failure_category, lang)}
                                    </span>
                                    {run.auto_triage.suggested_timeout_seconds && (
                                      <span className="block font-medium">
                                        {t("kanban.retryTimeout", { seconds: run.auto_triage.suggested_timeout_seconds })}
                                      </span>
                                    )}
                                  </div>
                                  <p className="mt-0.5 line-clamp-2 text-[var(--ui-text-secondary)]">
                                    {run.auto_triage.recommendation}
                                  </p>
                                </div>
                              )}

                            {/* Resolution note on resolved history cards */}
                            {isResolved && run.resolution_note && (
                              <p className="mt-2 rounded-lg bg-[var(--ui-surface)] px-2.5 py-1.5 text-[11px] leading-snug text-[var(--ui-text-secondary)]">
                                {run.resolution_note}
                              </p>
                            )}

                            {typeof run.max_budget_usd === "number" && run.max_budget_usd > 0 && (() => {
                              const spend = run.billing_type === "api" ? run.cost_usd : run.estimated_equivalent_usd;
                              const pct = Math.min(100, Math.round((spend / run.max_budget_usd) * 100));
                              const tone = pct >= 100 ? "tone-danger" : pct >= 80 ? "tone-warn" : "tone-neutral";
                              return (
                                <div className={`mt-2 flex items-center justify-between gap-2 rounded-lg px-2 py-1 font-mono text-[11px] tabular-nums ${tone}`}>
                                  <span>{t("kanban.budgetCap", { amount: run.max_budget_usd.toFixed(2) })}</span>
                                  <span className="font-bold">{pct}%</span>
                                </div>
                              );
                            })()}

                            <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-[var(--ui-border)] pt-2 text-xs text-[var(--ui-text-muted)] tabular-nums">
                              <span className="font-mono truncate" title={formatUsageSummaryLine(run, lang)}>
                                {formatUsageSummaryLine(run, lang)}
                              </span>
                              <span className="shrink-0 font-mono">
                                {formatRunDuration(run)}
                              </span>
                            </div>
                          </button>

                          {/* 1-click Diff Gate & Merge shortcut on completed unmerged worktree cards */}
                          {pendingMergeIdSet.has(run.id) && (
                            <button
                              type="button"
                              onClick={() => (onInspectDiff ? onInspectDiff(run) : onSelectRun(run))}
                              className="mt-2 inline-flex w-full items-center justify-center gap-1.5 rounded-lg tone-warn px-2.5 py-1.5 text-xs font-semibold hover:opacity-90 transition cursor-pointer"
                            >
                              <GitMerge className="h-3.5 w-3.5 shrink-0" />
                              {t("kanban.reviewMergeBtn")}
                            </button>
                          )}

                          {/* Clickable link to substitute run when superseded or currently retried */}
                          {run.superseded_by_run_id && (
                            <button
                              type="button"
                              onClick={() => handleNavigateToRun(run.superseded_by_run_id!)}
                              className="mt-2 inline-flex w-full items-center justify-between gap-1.5 rounded-lg tone-info px-2.5 py-1.5 text-xs font-semibold hover:opacity-90 transition"
                            >
                              <span className="truncate">
                                {run.resolution_status === "retried"
                                  ? t("kanban.retryPrefix")
                                  : t("kanban.supersededByPrefix")}
                                {subRun ? subRun.task_title : run.superseded_by_run_id}
                              </span>
                              <ArrowUpRight className="h-3.5 w-3.5 shrink-0" />
                            </button>
                          )}

                          {/* Move card to any column (disabled for resolved historical cards; failed/killed cannot move to 'done') */}
                          {!isResolvedColumn && !isResolved && (() => {
                            const customTargets = displayColumns.filter(
                              (c) => !c.is_system && !SYSTEM_COLUMN_SLUGS.has(c.slug),
                            );
                            if (customTargets.length === 0) return null;
                            const selectVal =
                              run.kanban_column && !SYSTEM_COLUMN_SLUGS.has(run.kanban_column)
                                ? run.kanban_column
                                : "auto";
                            return (
                              <div className="mt-2.5 flex items-center gap-2 border-t border-[var(--ui-border)] pt-2.5">
                                <ArrowRightLeft className="h-3.5 w-3.5 shrink-0 text-[var(--ui-text-muted)]" />
                                <StyledSelect
                                  aria-label={t("kanban.moveCardAria")}
                                  disabled={busyId === run.id}
                                  value={selectVal}
                                  onChange={(v) => handleMoveRun(run.id, v)}
                                  className="w-full" size="sm"
                                >
                                  <option value="auto">{t("kanban.moveAuto")}</option>
                                  {customTargets.map((targetCol) => (
                                    <option key={targetCol.slug} value={targetCol.slug}>
                                      → {localizeKanbanColumn(targetCol, lang).title}
                                    </option>
                                  ))}
                                </StyledSelect>
                              </div>
                            );
                          })()}

                          {/* Inline quick action per status */}
                          {isActiveRunStatus(run.status) && (
                            <div className="mt-2.5">
                              {!isConfirming ? (
                                <button
                                  type="button"
                                  onClick={() => setConfirmKillId(run.id)}
                                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg tone-danger py-1.5 text-xs font-semibold hover:opacity-90 transition"
                                >
                                  <OctagonX className="h-3.5 w-3.5" />
                                  {t("kanban.stopAgent")}
                                </button>
                              ) : (
                                <div className="flex items-center justify-between gap-1.5 rounded-lg tone-danger px-2.5 py-1.5 text-xs">
                                  <span className="font-medium">{t("kanban.stopConfirm")}</span>
                                  <div className="flex gap-1.5">
                                    <button
                                      type="button"
                                      disabled={busyId === run.id}
                                      onClick={() => handleKill(run.id)}
                                      className="ui-btn-solid-danger rounded px-2.5 py-0.5 text-xs"
                                    >
                                      {t("kanban.yes")}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setConfirmKillId(null)}
                                      className="ui-btn-secondary rounded px-2.5 py-0.5 text-xs"
                                    >
                                      {t("kanban.no")}
                                    </button>
                                  </div>
                                </div>
                              )}
                            </div>
                          )}

                          {/* 1-click triage actions on unresolved failed/killed cards */}
                          {(run.status === "failed" || run.status === "killed") && !isResolved && (() => {
                            const resumeFailedTurn = Boolean(run.resumed_from_run_id && run.provider_session_id);
                            const hasLiveRetry = Boolean(
                              run.resolution_status === "retried" &&
                                subRun &&
                                (isActiveRunStatus(subRun.status) || subRun.status === "done"),
                            );
                            return (
                              <div className="mt-2.5 space-y-2 border-t border-[var(--ui-border)] pt-2.5">
                                <div className="grid grid-cols-2 gap-1.5">
                                  {onRelaunch && (
                                    <button
                                      type="button"
                                      disabled={busyId === run.id || hasLiveRetry}
                                      onClick={() => resumeFailedTurn ? onResume(run) : onRelaunch(run)}
                                      title={
                                        hasLiveRetry
                                          ? t("kanban.retryActiveTitle", { runId: run.superseded_by_run_id || "" })
                                          : resumeFailedTurn ? t("inspector.tabResume") : t("kanban.retryHintTitle")
                                      }
                                      className="inline-flex items-center justify-center gap-1 rounded-lg tone-accent px-2 py-1.5 text-xs font-semibold hover:opacity-90 transition disabled:opacity-45"
                                    >
                                      <RotateCcw className="h-3.5 w-3.5 shrink-0" />
                                      {hasLiveRetry ? t("kanban.retryInProgress") : resumeFailedTurn ? t("inspector.tabResume") : t("kanban.retryBtn")}
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    disabled={busyId === run.id}
                                    onClick={() => handleQuickPostMortemLesson(run)}
                                    title={t("kanban.quickLessonTitle")}
                                    className="inline-flex items-center justify-center gap-1 rounded-lg tone-warn px-2 py-1.5 text-xs font-semibold hover:opacity-90 transition"
                                  >
                                    <BookPlus className="h-3.5 w-3.5 shrink-0" />
                                    {t("kanban.quickLessonBtn")}
                                  </button>
                                </div>

                              {!isResolvingInline ? (
                                <button
                                  type="button"
                                  disabled={busyId === run.id}
                                  onClick={() => openInlineResolve(run)}
                                  className="ui-btn-secondary inline-flex w-full items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs"
                                >
                                  <CheckCheck className="h-3.5 w-3.5" />
                                  {t("kanban.resolveBtn")}
                                </button>
                              ) : (
                                <div className="rounded-lg border border-[var(--ui-border-strong)] bg-[var(--ui-surface)] p-2.5 space-y-2 text-xs">
                                  <div className="flex gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => setResolveMode("dismissed")}
                                      className={`flex-1 rounded-md px-2 py-1 font-medium transition ${
                                        resolveMode === "dismissed" ? "ui-pill-active" : "ui-btn-secondary"
                                      }`}
                                    >
                                      {t("kanban.resolveDismiss")}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setResolveMode("superseded")}
                                      className={`flex-1 rounded-md px-2 py-1 font-medium transition ${
                                        resolveMode === "superseded" ? "ui-pill-active" : "ui-btn-secondary"
                                      }`}
                                    >
                                      {t("kanban.resolveSuperseded")}
                                    </button>
                                  </div>
                                  {resolveMode === "superseded" && doneCandidates.length > 0 && (
                                    <StyledSelect
                                      aria-label={t("kanban.resolveSubSelectAria")}
                                      value={resolveSubRunId}
                                      onChange={(v) => setResolveSubRunId(v)}
                                      className="w-full" size="sm"
                                    >
                                      <option value="">{t("kanban.resolveUnlinked")}</option>
                                      {doneCandidates.map((cand) => (
                                        <option key={cand.id} value={cand.id}>
                                          {cand.task_title.slice(0, 32)} ({cand.id.slice(-6)})
                                        </option>
                                      ))}
                                    </StyledSelect>
                                  )}
                                  <input
                                    type="text"
                                    aria-label={t("kanban.resolveNoteAria")}
                                    value={resolveNote}
                                    onChange={(e) => setResolveNote(e.target.value)}
                                    onKeyDown={(e) => e.key === "Enter" && handleConfirmResolve(run)}
                                    placeholder={t("kanban.resolveNotePlaceholder")}
                                    className="ui-input w-full px-2 py-1 text-xs"
                                  />
                                  <div className="flex gap-1.5">
                                    <button
                                      type="button"
                                      disabled={busyId === run.id}
                                      onClick={() => handleConfirmResolve(run)}
                                      className="ui-btn-primary flex-1 rounded-md px-2.5 py-1 text-xs"
                                    >
                                      {t("kanban.confirm")}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setResolvingRunId(null)}
                                      className="ui-btn-secondary rounded-md px-2.5 py-1 text-xs"
                                    >
                                      {t("common.cancel")}
                                    </button>
                                  </div>
                                </div>
                              )}
                            </div>
                            );
                          })()}
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            );
          })}
        </HorizontalScrollRail>
      )}

      {/* VIEW 2: HIERARCHICAL TREE VIEW */}
      {viewMode === "tree" && (
        <div className="space-y-4">
          {Array.from(missionMap.entries()).map(([rootId, group]) => {
            const orderedAll = sortMissionDFS(group);
            const hiddenResolved = showResolvedHistory
              ? 0
              : orderedAll.filter(isResolvedFailedRun).length;
            const ordered = showResolvedHistory
              ? orderedAll
              : orderedAll.filter((r) => !isResolvedFailedRun(r));
            if (ordered.length === 0) return null;
            return (
              <div key={rootId} className="ui-card overflow-hidden rounded-2xl">
                <div className="flex items-center justify-between border-b border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-5 py-3 text-sm">
                  <span className="font-semibold text-[var(--ui-text)]">
                    {ordered[0]?.project_name} ·{" "}
                    <code className="font-mono text-xs text-[var(--ui-accent-text)]">{rootId}</code>
                  </span>
                  <span className="text-xs text-[var(--ui-text-muted)]">
                    {t("kanban.treeAgentsCount", { count: ordered.length })}
                    {hiddenResolved > 0 ? t("kanban.treeHiddenResolved", { count: hiddenResolved }) : ""}
                  </span>
                </div>
                <div className="divide-y divide-[var(--ui-border)]">
                  {ordered.map((run) => {
                    const isResolved = isResolvedFailedRun(run);
                    return (
                      <div
                        key={run.id}
                        className={`flex flex-wrap items-center justify-between gap-2 px-5 py-3 hover:bg-[var(--ui-surface-2)] transition ${
                          isResolved ? "opacity-75" : ""
                        }`}
                        style={{ paddingLeft: isPendingFilterActive ? 20 : 20 + Math.min(run.depth, 3) * 28 }}
                      >
                        <button
                          type="button"
                          onClick={() => onSelectRun(run)}
                          className="flex flex-1 flex-wrap items-center gap-2.5 text-left text-sm"
                        >
                          {run.status === "running" || run.status === "starting" ? (
                            <Loader2 className="h-4 w-4 animate-spin text-[var(--sem-info-text)]" />
                          ) : run.status === "done" ? (
                            <CheckCircle2 className="h-4 w-4 text-[var(--sem-ok-text)]" />
                          ) : run.status === "queued" ? (
                            <Clock className="h-4 w-4 text-[var(--ui-text-muted)]" />
                          ) : isResolved ? (
                            <CheckCheck className="h-4 w-4 text-[var(--ui-text-muted)]" />
                          ) : (
                            <AlertTriangle className="h-4 w-4 text-[var(--sem-danger-text)]" />
                          )}
                          {run.depth > 0 && !isPendingFilterActive && (
                            <span className="font-mono text-[var(--ui-text-muted)]">└─</span>
                          )}
                          <span className="font-medium text-[var(--ui-text)]">{run.task_title}</span>
                          {lastActivity(run)}
                          {run.resolution_status === "superseded" && (
                            <span className="rounded tone-info px-1.5 py-0.5 text-[10px] font-bold uppercase">
                              {t("resolution.superseded")}
                            </span>
                          )}
                          {run.resolution_status === "dismissed" && (
                            <span className="rounded tone-neutral px-1.5 py-0.5 text-[10px] font-bold uppercase">
                              {t("resolution.dismissed")}
                            </span>
                          )}
                          <span
                            className="rounded px-1.5 py-0.5 font-mono text-[11px] font-bold text-neutral-950"
                            style={{ backgroundColor: getProviderTheme(run.provider).accent }}
                          >
                            {formatProviderShortLabel(run.provider, lang)}
                          </span>
                          <span className="rounded border border-[var(--ui-border)] bg-[var(--ui-inset)] px-2 py-0.5 font-mono text-xs text-[var(--ui-text-secondary)]">
                            {formatModelName(run.model, run.provider)}
                          </span>
                          <span className="rounded tone-accent px-2 py-0.5 text-xs font-medium">
                            {formatRoleName(run.role_name, lang)}
                          </span>
                        </button>
                        <div className="flex items-center gap-2">
                          {run.superseded_by_run_id && (
                            <button
                              type="button"
                              onClick={() => handleNavigateToRun(run.superseded_by_run_id!)}
                              className="inline-flex items-center gap-1 rounded-md tone-info px-2 py-0.5 font-mono text-[11px] font-semibold hover:opacity-90"
                            >
                              → {run.superseded_by_run_id.slice(-6)}
                              <ArrowUpRight className="h-3 w-3" />
                            </button>
                          )}
                          <span className="font-mono text-xs text-[var(--ui-text-muted)] tabular-nums">
                            {formatUsageSummaryLine(run, lang)}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Collapsible Compact Agreements & Inter-Agent Chat drawer */}
      {commsOpen && (
        <div className="ui-card rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl tone-accent px-3.5 py-2 text-xs leading-relaxed">
            <span>
              <strong>{t("kanban.commsIntroLead")}</strong> {t("kanban.commsIntroBody")}{" "}
              <em>{t("kanban.commsIntroHint")}</em>
            </span>
            {missionIds.length > 1 && (
              <label className="inline-flex items-center gap-1.5 shrink-0">
                <span className="font-semibold">{t("kanban.threadLabel")}</span>
                <StyledSelect
                  value={effectiveCommsRoot}
                  onChange={(v) => setSelectedCommsRoot(v)}
                  size="sm" mono
                >
                  <option value="all">{t("kanban.allSessions", { count: missionIds.length })}</option>
                  {missionIds.map((mid) => {
                    const first = commsRoots.get(mid);
                    return (
                      <option key={mid} value={mid}>
                        {(first?.task_title || mid).slice(0, 34)} ({mid.slice(-6)})
                      </option>
                    );
                  })}
                </StyledSelect>
              </label>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="space-y-2.5">
              <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--sem-ok-text)]">
                <ClipboardList className="h-3.5 w-3.5" />
                {t("kanban.agreementsTitle", { count: visibleBoard.length })}
              </div>
              <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
                {visibleBoard.length === 0 ? (
                  <p className="text-xs text-[var(--ui-text-muted)]">
                    {t("kanban.noAgreements")}
                  </p>
                ) : (
                  visibleBoard.map((b) => {
                    const friendly = formatAgreementKey(b.key, lang);
                    const boardId = `${b.root_run_id}-${b.key}`;
                    const techShown = expandedBoardKeys.has(boardId);
                    return (
                      <div key={boardId} className="ui-inset rounded-xl p-2.5 space-y-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[13px] font-semibold text-[var(--sem-ok-text)]">
                            {friendly.label}
                          </span>
                          <span className="text-[11px] text-[var(--ui-text-muted)]">
                            {b.updated_by_label}
                          </span>
                        </div>
                        <p className="text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                          {friendly.plainSummary || friendly.hint}
                        </p>
                        <button
                          type="button"
                          aria-expanded={techShown}
                          onClick={() =>
                            setExpandedBoardKeys((prev) => {
                              const next = new Set(prev);
                              if (next.has(boardId)) next.delete(boardId);
                              else next.add(boardId);
                              return next;
                            })
                          }
                          className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--ui-text-muted)] hover:text-[var(--ui-accent-text)] transition"
                        >
                          <Code2 className="h-3 w-3" />
                          {techShown ? t("kanban.hideTechDetail") : t("kanban.showTechDetail", { key: b.key })}
                          {techShown ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                        </button>
                        {techShown && (
                          <p className="rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface)] px-2.5 py-1.5 font-mono text-xs text-[var(--ui-text-secondary)] whitespace-pre-wrap">
                            {b.value}
                          </p>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
              <div className="space-y-1.5 border-t border-[var(--ui-border)] pt-2.5">
                <div className="text-xs font-medium text-[var(--sem-ok-text)]">
                  {t("kanban.pinAgreementLabel")}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <input
                    type="text"
                    aria-label={t("kanban.agreementKeyAria")}
                    value={boardKey}
                    onChange={(e) => setBoardKey(e.target.value)}
                    placeholder={t("kanban.agreementKeyPlaceholder")}
                    className="ui-input w-40 px-2.5 py-1.5 font-mono text-xs"
                  />
                  <input
                    type="text"
                    aria-label={t("kanban.agreementValAria")}
                    value={boardVal}
                    onChange={(e) => setBoardVal(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && handleAddBoard()}
                    placeholder={t("kanban.agreementValPlaceholder")}
                    className="ui-input min-w-[160px] flex-1 px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    disabled={sending}
                    onClick={handleAddBoard}
                    className="ui-btn-solid-ok inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    {t("kanban.pinBtn")}
                  </button>
                </div>
              </div>
            </div>

            <div className="space-y-2.5">
              <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--ui-accent-text)]">
                <MessageSquare className="h-3.5 w-3.5" />
                {t("kanban.chatTitle", { count: visibleMessages.length })}
              </div>
              <div className="space-y-1.5 max-h-56 overflow-y-auto pr-1">
                {visibleMessages.length === 0 ? (
                  <p className="text-xs text-[var(--ui-text-muted)]">{t("kanban.noMessages")}</p>
                ) : (
                  visibleMessages.map((m) => (
                    <div key={m.id} className="ui-inset rounded-xl px-3 py-2 text-xs leading-relaxed">
                      <span className="mr-1.5 rounded tone-accent px-1.5 py-0.5 font-mono text-[11px]">
                        {m.kind}
                      </span>
                      <span className="font-semibold text-[var(--ui-text)]">
                        {m.from_label} →{" "}
                        {m.to_target === "all"
                          ? t("kanban.recipientAll")
                          : formatRoleName(m.to_target, lang)}
                        :
                      </span>{" "}
                      <span className="text-[var(--ui-text-secondary)]">{m.body}</span>
                    </div>
                  ))
                )}
              </div>
              <div className="space-y-1.5 border-t border-[var(--ui-border)] pt-2.5">
                <div className="text-xs font-medium text-[var(--ui-accent-text)]">
                  {t("kanban.sendNoticeLabel")}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <StyledSelect
                    aria-label={t("kanban.recipientAria")}
                    value={msgTarget}
                    onChange={(v) => setMsgTarget(v)}
                    size="sm"
                  >
                    {recipientOptions.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {t("kanban.recipientPrefix", { label: opt.label })}
                      </option>
                    ))}
                  </StyledSelect>
                  <input
                    type="text"
                    aria-label={t("kanban.messageAria")}
                    value={msgDraft}
                    onChange={(e) => setMsgDraft(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && handleSendMsg()}
                    placeholder={t("kanban.messagePlaceholder")}
                    className="ui-input min-w-[160px] flex-1 px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    disabled={sending}
                    onClick={handleSendMsg}
                    className="ui-btn-primary inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs"
                  >
                    <Send className="h-3.5 w-3.5" />
                    {t("kanban.sendBtn")}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
