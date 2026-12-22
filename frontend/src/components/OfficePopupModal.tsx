import { useEffect, useMemo, useRef, useState } from "react";
import { useModalFocusTrap } from "../hooks/useModalFocusTrap";
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  Building2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  ClipboardList,
  Code2,
  Coffee,
  Coins,
  FlaskConical,
  GitBranch,
  GitMerge,
  Globe,
  KanbanSquare,
  Plus,
  ShieldAlert,
  ShieldCheck,
  UserPlus,
  X,
} from "lucide-react";
import { api } from "../api";
import { localizeKanbanColumn, useI18n } from "../i18n";
import {
  explainLessonPlain,
  formatAgreementKey,
  formatModelName,
  formatProviderShortLabel,
  formatRoleName,
  getHrRoleTemplates,
  getProviderTheme,
  getQaTaskTemplates,
  getSecurityAuditTemplates,
} from "../officeData";
import { buildPaginationSlots } from "../pagination";
import type {
  AgentMessage,
  BoardEntry,
  KanbanColumnRecord,
  LessonRecord,
  ProviderStatus,
  QuotasResponse,
  RunRecord,
  UsageSummary,
} from "../types";
import { QuotaCardsGrid } from "./CostsView";
import type { HirePreset } from "./DelegateModal";
import { HorizontalScrollRail } from "./HorizontalScrollRail";
import { WeeklyEfficiencyPanel } from "./WeeklyEfficiencyPanel";
import {
  classifyRunDepartment,
  collapseRunsByThread,
  dedupeWorktreeBranchRuns,
  getPendingMergeRuns,
  getRunStatusTone,
} from "../officeLayout";
import { resolveRunColumnSlug } from "./MissionControl";

export type OfficeHotspotKind =
  | "accounting"
  | "kanban"
  | "contracts"
  | "lessons"
  | "hr"
  | "security"
  | "qa"
  | "cafe"
  | null;

interface OfficePopupModalProps {
  hotspot: OfficeHotspotKind;
  projectId: string;
  projectName: string;
  runs: RunRecord[];
  messages: AgentMessage[];
  boardEntries: BoardEntry[];
  kanbanColumns: KanbanColumnRecord[];
  providers: ProviderStatus[];
  selectedRunId?: string | null;
  onClose: () => void;
  onSelectRun: (run: RunRecord) => void;
  onInspectDiff?: (run: RunRecord) => void;
  onHirePreset: (preset: HirePreset) => void;
  onNavigateTab: (tab: "mission" | "costs" | "lessons" | "roster") => void;
}

const COL_TOP_BAR: Record<string, string> = {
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

const CAFE_PAGE_SIZES = [8, 15, 25] as const;

export function OfficePopupModal({
  hotspot,
  projectId,
  projectName,
  runs,
  messages,
  boardEntries,
  kanbanColumns,
  providers,
  selectedRunId = null,
  onClose,
  onSelectRun,
  onInspectDiff,
  onHirePreset,
  onNavigateTab,
}: OfficePopupModalProps) {
  const { lang, locale, t } = useI18n();
  const [quotas, setQuotas] = useState<QuotasResponse | null>(null);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [lessons, setLessons] = useState<LessonRecord[]>([]);
  const [expandedLessonTech, setExpandedLessonTech] = useState<Set<string>>(new Set());
  const [expandedBoardTech, setExpandedBoardTech] = useState<Set<string>>(new Set());
  const [loadingQuotas, setLoadingQuotas] = useState(false);
  const [accountingTab, setAccountingTab] = useState<"quotas" | "scorecard">("quotas");
  const [cafePage, setCafePage] = useState(1);
  const [cafePageSize, setCafePageSize] = useState<number>(CAFE_PAGE_SIZES[0]);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const contentRef = useRef<HTMLDivElement | null>(null);
  const inspectorOpen = Boolean(selectedRunId);
  useModalFocusTrap(dialogRef, Boolean(hotspot), inspectorOpen);

  const cafeCompletedRuns = useMemo(() => {
    if (hotspot !== "cafe") return [];
    const doneVisible = runs.filter((r) => r.status === "done");
    return collapseRunsByThread(doneVisible, runs).sort(
      (a, b) =>
        new Date(b.finished_at || b.started_at).getTime() -
        new Date(a.finished_at || a.started_at).getTime(),
    );
  }, [hotspot, runs]);

  useEffect(() => {
    if (hotspot === "cafe") {
      setCafePage(1);
    }
  }, [hotspot, projectId]);

  useEffect(() => {
    if (!hotspot || inspectorOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [hotspot, inspectorOpen, onClose]);

  useEffect(() => {
    if (hotspot === "accounting") {
      setLoadingQuotas(true);
      api
        .getQuotas(false)
        .then(setQuotas)
        .catch(() => {})
        .finally(() => setLoadingQuotas(false));
      api.getUsage(projectId || undefined, 30).then(setUsage).catch(() => {});
    } else if (hotspot === "lessons") {
      setExpandedLessonTech(new Set());
      api.getLessons(projectId || undefined, true).then(setLessons).catch(() => {});
    }
  }, [hotspot, projectId]);

  if (!hotspot) return null;

  const meta = {
    accounting: {
      title: t("popup.accounting.title"),
      icon: Coins,
      color: "text-[var(--sem-ok-text)]",
      targetTab: "costs" as const,
      cta: t("popup.accounting.cta"),
    },
    hr: {
      title: t("popup.hr.title", { project: projectName }),
      icon: UserPlus,
      color: "text-[var(--sem-violet-text)]",
      targetTab: "roster" as const,
      cta: t("popup.hr.cta"),
    },
    security: {
      title: t("popup.security.title", { project: projectName }),
      icon: ShieldAlert,
      color: "text-[var(--sem-danger-text)]",
      targetTab: "mission" as const,
      cta: t("popup.security.cta"),
    },
    qa: {
      title: t("popup.qa.title", { project: projectName }),
      icon: FlaskConical,
      color: "text-[var(--sem-info-text)]",
      targetTab: "mission" as const,
      cta: t("popup.qa.cta"),
    },
    kanban: {
      title: t("popup.kanban.title", { project: projectName }),
      icon: KanbanSquare,
      color: "text-[var(--sem-info-text)]",
      targetTab: "mission" as const,
      cta: t("popup.kanban.cta"),
    },
    contracts: {
      title: t("popup.contracts.title"),
      icon: ClipboardList,
      color: "text-[var(--ui-accent-text)]",
      targetTab: "mission" as const,
      cta: t("popup.contracts.cta"),
    },
    lessons: {
      title: t("popup.lessons.title", { project: projectName }),
      icon: BookOpen,
      color: "text-[var(--sem-warn-text)]",
      targetTab: "lessons" as const,
      cta: t("popup.lessons.cta"),
    },
    cafe: {
      title: t("popup.cafe.title", { project: projectName }),
      icon: Coffee,
      color: "text-[var(--sem-low-text)]",
      targetTab: "mission" as const,
      cta: t("popup.cafe.cta"),
    },
  }[hotspot];

  const Icon = meta.icon;
  const hrRoleTemplates = getHrRoleTemplates(lang);
  const securityAuditTemplates = getSecurityAuditTemplates(lang);
  const qaTaskTemplates = getQaTaskTemplates(lang);

  const formatPopupRunStatus = (r: RunRecord): string => {
    if (r.resolution_status === "superseded") return t("popup.resolution.superseded");
    if (r.resolution_status === "dismissed") return t("popup.resolution.dismissed");
    if (r.resolution_status === "retried") return t("popup.resolution.retried");
    switch (r.status) {
      case "running":
        return t("status.running");
      case "starting":
        return t("status.starting");
      case "done":
        return t("status.done");
      case "failed":
        return t("status.failed");
      case "killed":
        return t("status.killed");
      case "queued":
        return t("status.queued");
    }
  };

  const popupCols = (() => {
    const scoped = projectId
      ? kanbanColumns.filter((c) => c.project_id === projectId)
      : kanbanColumns;
    const map = new Map<string, KanbanColumnRecord>();
    for (const c of scoped) {
      if (!map.has(c.slug)) map.set(c.slug, c);
    }
    const list = Array.from(map.values()).sort((a, b) => a.position - b.position);
    if (list.length > 0) return list;
    const systemAuthor = t("common.system");
    return [
      { id: "q", project_id: "", slug: "queued", title: "Queued", subtitle: "", color: "slate", position: 10, is_system: true, created_by: systemAuthor, created_at: "" },
      { id: "r", project_id: "", slug: "running", title: "Running", subtitle: "", color: "sky", position: 20, is_system: true, created_by: systemAuthor, created_at: "" },
      { id: "a", project_id: "", slug: "attention", title: "Attention / Review", subtitle: "", color: "rose", position: 30, is_system: true, created_by: systemAuthor, created_at: "" },
      { id: "d", project_id: "", slug: "done", title: "Done", subtitle: "", color: "emerald", position: 40, is_system: true, created_by: systemAuthor, created_at: "" },
    ];
  })();
  const popupSlugs = new Set(popupCols.map((c) => c.slug));
  const activeProviders = providers.filter((p) => p.available);

  const cafeTotalItems = cafeCompletedRuns.length;
  const cafeTotalPages = Math.max(1, Math.ceil(cafeTotalItems / cafePageSize));
  const cafeSafePage = Math.min(cafePage, cafeTotalPages);
  const cafePageStart = (cafeSafePage - 1) * cafePageSize;
  const cafePageItems = cafeCompletedRuns.slice(cafePageStart, cafePageStart + cafePageSize);
  const cafePageSlots = buildPaginationSlots(cafeSafePage, cafeTotalPages);

  function goToCafePage(nextPage: number) {
    const clamped = Math.max(1, Math.min(cafeTotalPages, nextPage));
    setCafePage(clamped);
    contentRef.current?.scrollTo({ top: 0 });
  }

  function toggleTech(id: string) {
    setExpandedLessonTech((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--ui-backdrop)] p-4 backdrop-blur-xs"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="office-popup-title"
        className={`ui-card-solid flex w-full max-w-5xl flex-col overflow-hidden rounded-2xl ${
          hotspot === "kanban"
            ? "h-[630px] max-h-[90vh]"
            : hotspot === "cafe"
              ? "h-[680px] max-h-[88vh]"
              : hotspot === "accounting"
                ? "h-[min(720px,88vh)]"
                : "max-h-[88vh]"
        }`}
      >
        {/* Header */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-5 py-4">
          <div className="flex items-center gap-2.5 min-w-0">
            <Icon className={`h-5 w-5 shrink-0 ${meta.color}`} />
            <h3 id="office-popup-title" className="text-base font-bold text-[var(--ui-text)] truncate">
              {meta.title}
            </h3>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => {
                onClose();
                onNavigateTab(meta.targetTab);
              }}
              className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-sm"
            >
              {meta.cta}
              <ArrowRight className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="ui-btn-ghost rounded-lg p-1.5"
              aria-label={t("popup.closeAria")}
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Content */}
        <div ref={contentRef} className="flex-1 overflow-y-auto p-5 space-y-5">
          {hotspot === "accounting" && (
            <>
              <div
                role="tablist"
                aria-label={t("popup.accounting.tabsAria")}
                className="inline-flex rounded-xl border border-[var(--ui-border-strong)] bg-[var(--ui-inset)] p-1 text-sm"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={accountingTab === "quotas"}
                  onClick={() => setAccountingTab("quotas")}
                  className={`rounded-lg px-3.5 py-1.5 font-medium transition ${
                    accountingTab === "quotas"
                      ? "ui-pill-active"
                      : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                  }`}
                >
                  {t("popup.accounting.tabQuotas")}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={accountingTab === "scorecard"}
                  onClick={() => setAccountingTab("scorecard")}
                  className={`rounded-lg px-3.5 py-1.5 font-medium transition ${
                    accountingTab === "scorecard"
                      ? "ui-pill-active"
                      : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                  }`}
                >
                  {t("popup.accounting.tabScorecard")}
                </button>
              </div>

              {accountingTab === "quotas" ? (
                <>
                  <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
                    <div className="ui-inset rounded-xl p-4">
                      <div className="text-xs font-medium text-[var(--sem-ok-text)]">
                        {t("popup.accounting.apiSpend30d")}
                      </div>
                      <div className="mt-1.5 font-mono text-2xl font-bold text-[var(--ui-text)] tabular-nums">
                        ${(usage?.totals.api_spend_usd || 0).toFixed(4)}
                      </div>
                      {usage?.totals.api_reported_usd != null && (
                        <p className="mt-1 text-xs text-[var(--ui-text-muted)]">
                          {t("costs.breakdown", {
                            reported: usage.totals.api_reported_usd.toFixed(4),
                            estimated: usage.totals.api_estimated_usd.toFixed(4),
                            unknown: usage.totals.api_unknown_runs,
                          })}
                        </p>
                      )}
                    </div>
                    <div className="ui-inset rounded-xl p-4">
                      <div className="text-xs font-medium text-[var(--sem-info-text)]">
                        {t("popup.accounting.subEquiv")}
                      </div>
                      <div className="mt-1.5 font-mono text-2xl font-bold text-[var(--ui-text)] tabular-nums">
                        ~${(usage?.totals.subscription_equiv_usd || 0).toFixed(2)}
                      </div>
                    </div>
                    <div className="ui-inset rounded-xl p-4">
                      <div className="text-xs font-medium text-[var(--ui-text-muted)]">
                        {t("popup.accounting.promptsTokens")}
                      </div>
                      <div className="mt-1.5 font-mono text-2xl font-bold text-[var(--ui-text)] tabular-nums">
                        {usage?.totals.total_runs || 0}{" "}
                        <span className="text-xs font-normal text-[var(--ui-text-muted)]">
                          ({((usage?.totals.total_input_tokens || 0) + (usage?.totals.total_output_tokens || 0)).toLocaleString(locale)} tok)
                        </span>
                      </div>
                    </div>
                  </div>
                  <QuotaCardsGrid
                    quotas={quotas}
                    loading={loadingQuotas}
                    compact
                    onRefresh={() => {
                      setLoadingQuotas(true);
                      api
                        .getQuotas(true)
                        .then(setQuotas)
                        .catch(() => {})
                        .finally(() => setLoadingQuotas(false));
                    }}
                  />
                </>
              ) : (
                <WeeklyEfficiencyPanel
                  projectId={projectId || undefined}
                  compact
                />
              )}
            </>
          )}

          {hotspot === "hr" && (
            <div className="space-y-5">
              <div className="rounded-xl tone-violet px-4 py-3 text-sm leading-relaxed">
                <strong>{t("popup.hr.bannerLead")}</strong> {t("popup.hr.bannerBeforeProject")}{" "}
                <strong>{projectName}</strong> {t("popup.hr.bannerBeforeCmd")}{" "}
                <code className="rounded bg-current/10 px-1.5 py-0.5 font-mono text-xs">
                  pm delegate
                </code>
                {t("popup.hr.bannerAfterCmd")}
              </div>

              <div>
                <h4 className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[var(--ui-text-muted)]">
                  {t("popup.hr.providersHeading", {
                    active: activeProviders.length,
                    total: providers.length,
                  })}
                </h4>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                  {providers.map((p) => (
                    <div
                      key={p.id}
                      className={`rounded-xl px-3.5 py-2.5 text-sm ${
                        p.available ? "tone-ok" : "tone-neutral opacity-75"
                      }`}
                    >
                      <div className="font-semibold">
                        {p.display_name} {p.available ? "✓" : t("popup.hr.providerInactive")}
                      </div>
                      <div className="mt-0.5 font-mono text-xs opacity-90 truncate" title={p.default_model}>
                        {p.default_model || t("popup.hr.noModel")} ·{" "}
                        {p.kind === "api"
                          ? p.api_key_env || "API"
                          : p.subscription_label || t("popup.hr.subscription")}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <div className="mb-3 flex items-center justify-between gap-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sem-violet-text)]">
                    {t("popup.hr.quickHireHeading")}
                  </h4>
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      onHirePreset({ role: "worker" });
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg tone-violet px-3 py-1.5 text-sm font-semibold hover:opacity-90 transition"
                  >
                    <Plus className="h-4 w-4" />
                    {t("popup.hr.customProfile")}
                  </button>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {hrRoleTemplates.map((tpl) => (
                    <button
                      key={tpl.role}
                      type="button"
                      onClick={() => {
                        onClose();
                        onHirePreset({
                          role: tpl.role,
                          provider: tpl.recommendedProvider,
                          isolation: tpl.isolation,
                          taskTitle: tpl.sampleTask,
                        });
                      }}
                      className="ui-inset flex flex-col justify-between rounded-xl p-4 text-left hover:border-[var(--sem-violet-border)] transition"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-sm font-bold text-[var(--ui-text)]">{tpl.label}</span>
                          <span className="rounded-md tone-violet px-2 py-0.5 font-mono text-xs">
                            {tpl.isolation === "readonly"
                              ? t("popup.isolation.readonly")
                              : t("popup.isolation.worktree")}
                          </span>
                        </div>
                        <p className="mt-1.5 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                          {tpl.description}
                        </p>
                      </div>
                      <div className="mt-3 flex items-center justify-between border-t border-[var(--ui-border)] pt-2.5 text-xs">
                        <span className="text-[var(--ui-text-muted)]">
                          {t("popup.hr.suggestedLabel")}{" "}
                          <strong className="text-[var(--ui-text)]">{tpl.recommendedProvider}</strong>
                        </span>
                        <span className="font-semibold text-[var(--sem-violet-text)]">
                          {t("popup.hr.hireAction")}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          {hotspot === "security" && (
            <div className="space-y-5">
              <div className="rounded-xl tone-danger px-4 py-3 text-sm leading-relaxed">
                <strong>{t("popup.security.bannerLead")}</strong> {t("popup.security.bannerPart1")}{" "}
                <strong>{projectName}</strong> {t("popup.security.bannerPart2")}{" "}
                <strong>{t("popup.security.bannerReadonly")}</strong>{" "}
                {t("popup.security.bannerPart3")}{" "}
                <strong>Antigravity, Codex, Claude</strong> {t("popup.security.bannerOrWith")}{" "}
                <strong>OpenCode</strong> {t("popup.security.bannerPart4")}
              </div>

              <div>
                <div className="mb-3 flex items-center justify-between gap-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sem-danger-text)]">
                    {t("popup.security.oneClickHeading")}
                  </h4>
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      onHirePreset({ role: "security", isolation: "readonly" });
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg tone-danger px-3 py-1.5 text-xs font-semibold hover:opacity-90 transition"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    {t("popup.security.customAudit")}
                  </button>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {securityAuditTemplates.map((tpl) => (
                    <button
                      key={tpl.id}
                      type="button"
                      onClick={() => {
                        onClose();
                        onHirePreset({
                          role: tpl.role,
                          provider: tpl.recommendedProvider,
                          isolation: tpl.isolation,
                          taskTitle: tpl.sampleTask,
                          prompt: tpl.samplePrompt,
                        });
                      }}
                      className="ui-inset flex flex-col justify-between rounded-xl p-4 text-left hover:border-[var(--sem-danger-border)] transition"
                    >
                      <div>
                        <div className="flex items-start justify-between gap-2">
                          <span className="text-sm font-bold text-[var(--ui-text)] leading-snug">
                            {tpl.label}
                          </span>
                          <span className="shrink-0 rounded-md tone-danger px-2 py-0.5 font-mono text-[11px]">
                            {tpl.badge}
                          </span>
                        </div>
                        <p className="mt-1.5 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                          {tpl.description}
                        </p>
                      </div>
                      <div className="mt-3 flex items-center justify-between border-t border-[var(--ui-border)] pt-2.5 text-xs">
                        <span className="text-[var(--ui-text-muted)]">
                          {t("popup.engineLabel")}{" "}
                          <strong className="text-[var(--ui-text)]">{tpl.recommendedProvider}</strong>
                        </span>
                        <span className="font-semibold text-[var(--sem-danger-text)]">
                          {t("popup.security.launchAction")}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                {(() => {
                  const secRuns = runs.filter(
                    (r) => classifyRunDepartment(r).preferredZone === "security",
                  );
                  return (
                    <>
                      <h4 className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[var(--ui-text-muted)]">
                        {t("popup.security.historyHeading", { count: secRuns.length })}
                      </h4>
                      {secRuns.length === 0 ? (
                        <p className="ui-inset rounded-xl p-4 text-xs text-[var(--ui-text-muted)]">
                          {t("popup.security.emptyHistory")}
                        </p>
                      ) : (
                        <div className="space-y-2">
                          {secRuns.slice(0, 6).map((r) => (
                            <button
                              key={r.id}
                              type="button"
                              onClick={() => onSelectRun(r)}
                              className="ui-inset flex w-full items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-left hover:border-[var(--ui-accent)] transition"
                            >
                              <div className="min-w-0">
                                <div className="flex items-center gap-2 text-xs">
                                  <span
                                    className="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold text-neutral-950"
                                    style={{ backgroundColor: getProviderTheme(r.provider).accent }}
                                  >
                                    {formatProviderShortLabel(r.provider, lang)}
                                  </span>
                                  <span className="font-mono text-[var(--ui-text-muted)]">
                                    {formatModelName(r.model, r.provider)}
                                  </span>
                                </div>
                                <div className="mt-1 truncate text-sm font-semibold text-[var(--ui-text)]">
                                  {r.task_title}
                                </div>
                              </div>
                              <span
                                className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${getRunStatusTone(r)}`}
                              >
                                {formatPopupRunStatus(r)}
                              </span>
                            </button>
                          ))}
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>
            </div>
          )}

          {hotspot === "qa" && (
            <div className="space-y-5">
              <div className="rounded-xl tone-info px-4 py-3 text-sm leading-relaxed">
                <strong>{t("popup.qa.bannerLead")}</strong> {t("popup.qa.bannerPart1")}{" "}
                <strong>{projectName}</strong> {t("popup.qa.bannerPart2")}{" "}
                <code className="font-mono text-xs">qa</code> {t("popup.qa.bannerOr")}{" "}
                <code className="font-mono text-xs">tester</code> {t("popup.qa.bannerPart3")}
              </div>

              {(() => {
                const pendingBranches = getPendingMergeRuns(runs);
                if (pendingBranches.length === 0) return null;
                return (
                  <div className="rounded-xl border border-[var(--sem-warn-border)] bg-[var(--sem-warn-bg)] p-3.5 space-y-2.5">
                    <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--sem-warn-text)]">
                      <GitMerge className="h-3.5 w-3.5 shrink-0" />
                      {t("popup.qa.pendingHeading", { count: pendingBranches.length })}
                    </h4>
                    <div className="space-y-2">
                      {pendingBranches.slice(0, 6).map((r) => (
                        <button
                          key={r.id}
                          type="button"
                          onClick={() => {
                            if (onInspectDiff) onInspectDiff(r);
                            else onSelectRun(r);
                          }}
                          className="flex w-full items-center justify-between gap-3 rounded-xl border border-[var(--ui-border)] bg-[var(--ui-surface)] px-3.5 py-2.5 text-left hover:border-[var(--ui-accent)] transition cursor-pointer"
                        >
                          <div className="min-w-0">
                            <div className="text-sm font-semibold text-[var(--ui-text)] truncate">
                              {r.task_title}
                            </div>
                            <div className="mt-0.5 flex items-center gap-1.5 font-mono text-xs text-[var(--sem-warn-text)] truncate">
                              <GitBranch className="h-3.5 w-3.5 shrink-0" />
                              {r.branch_name} → {r.base_branch}
                            </div>
                          </div>
                          <span className="shrink-0 rounded-lg tone-warn px-2.5 py-1 text-xs font-semibold">
                            {t("popup.qa.inspectMerge")}
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                );
              })()}

              <div>
                <div className="mb-3 flex items-center justify-between gap-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sem-info-text)]">
                    {t("popup.qa.oneClickHeading")}
                  </h4>
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      onHirePreset({ role: "qa", isolation: "readonly" });
                    }}
                    className="inline-flex items-center gap-1.5 rounded-lg tone-info px-3 py-1.5 text-xs font-semibold hover:opacity-90 transition"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    {t("popup.qa.customTask")}
                  </button>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {qaTaskTemplates.map((tpl) => (
                    <button
                      key={tpl.id}
                      type="button"
                      onClick={() => {
                        onClose();
                        onHirePreset({
                          role: tpl.role,
                          provider: tpl.recommendedProvider,
                          isolation: tpl.isolation,
                          taskTitle: tpl.sampleTask,
                          prompt: tpl.samplePrompt,
                        });
                      }}
                      className="ui-inset flex flex-col justify-between rounded-xl p-4 text-left hover:border-[var(--sem-info-border)] transition"
                    >
                      <div>
                        <div className="flex items-start justify-between gap-2">
                          <span className="text-sm font-bold text-[var(--ui-text)] leading-snug">
                            {tpl.label}
                          </span>
                          <span className="shrink-0 rounded-md tone-info px-2 py-0.5 font-mono text-[11px]">
                            {tpl.badge}
                          </span>
                        </div>
                        <p className="mt-1.5 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                          {tpl.description}
                        </p>
                      </div>
                      <div className="mt-3 flex items-center justify-between border-t border-[var(--ui-border)] pt-2.5 text-xs">
                        <span className="text-[var(--ui-text-muted)]">
                          {t("popup.engineLabel")}{" "}
                          <strong className="text-[var(--ui-text)]">{tpl.recommendedProvider}</strong>
                        </span>
                        <span className="font-semibold text-[var(--sem-info-text)]">
                          {t("popup.qa.launchAction")}
                        </span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                {(() => {
                  const qaRuns = runs.filter(
                    (r) => classifyRunDepartment(r).preferredZone === "qa",
                  );
                  return (
                    <>
                      <h4 className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[var(--ui-text-muted)]">
                        {t("popup.qa.historyHeading", { count: qaRuns.length })}
                      </h4>
                      {qaRuns.length === 0 ? (
                        <p className="ui-inset rounded-xl p-4 text-xs text-[var(--ui-text-muted)]">
                          {t("popup.qa.emptyHistory")}
                        </p>
                      ) : (
                        <div className="space-y-2">
                          {qaRuns.slice(0, 6).map((r) => (
                            <button
                              key={r.id}
                              type="button"
                              onClick={() => onSelectRun(r)}
                              className="ui-inset flex w-full items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-left hover:border-[var(--ui-accent)] transition"
                            >
                              <div className="min-w-0">
                                <div className="flex items-center gap-2 text-xs">
                                  <span
                                    className="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold text-neutral-950"
                                    style={{ backgroundColor: getProviderTheme(r.provider).accent }}
                                  >
                                    {formatProviderShortLabel(r.provider, lang)}
                                  </span>
                                  <span className="font-mono text-[var(--ui-text-muted)]">
                                    {formatModelName(r.model, r.provider)}
                                  </span>
                                </div>
                                <div className="mt-1 truncate text-sm font-semibold text-[var(--ui-text)]">
                                  {r.task_title}
                                </div>
                              </div>
                              <span
                                className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${getRunStatusTone(r)}`}
                              >
                                {formatPopupRunStatus(r)}
                              </span>
                            </button>
                          ))}
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>

              <div>
                {(() => {
                  const branchRuns = dedupeWorktreeBranchRuns(runs);
                  const pendingIds = new Set(getPendingMergeRuns(runs).map((r) => r.id));
                  return (
                    <>
                      <h4 className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[var(--ui-text-muted)]">
                        {t("popup.qa.branchesHeading", { count: branchRuns.length })}
                      </h4>
                      {branchRuns.length === 0 ? (
                        <p className="ui-inset rounded-xl p-4 text-xs text-[var(--ui-text-muted)]">
                          {t("popup.qa.emptyBranches")}
                        </p>
                      ) : (
                        <div className="space-y-2">
                          {branchRuns.slice(0, 6).map((r) => {
                            const isPending = pendingIds.has(r.id);
                            return (
                              <button
                                key={r.id}
                                type="button"
                                onClick={() => {
                                  if (onInspectDiff) onInspectDiff(r);
                                  else onSelectRun(r);
                                }}
                                className="ui-inset flex w-full items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-left hover:border-[var(--ui-accent)] transition cursor-pointer"
                              >
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <span className="text-sm font-semibold text-[var(--ui-text)] truncate">
                                      {r.task_title}
                                    </span>
                                    {isPending ? (
                                      <span className="shrink-0 rounded tone-warn px-1.5 py-0.5 text-[10px] font-bold uppercase">
                                        {t("popup.qa.badgeUnmerged")}
                                      </span>
                                    ) : r.merged_at ? (
                                      <span className="shrink-0 rounded tone-ok px-1.5 py-0.5 text-[10px] font-bold uppercase">
                                        {t("popup.qa.badgeMerged")}
                                      </span>
                                    ) : null}
                                  </div>
                                  <div className="mt-0.5 flex items-center gap-1.5 font-mono text-xs text-[var(--sem-ok-text)] truncate">
                                    <GitBranch className="h-3.5 w-3.5 shrink-0" />
                                    {r.branch_name} → {r.base_branch}
                                  </div>
                                </div>
                                <span
                                  className={`shrink-0 rounded-lg px-2.5 py-1 text-xs font-semibold ${
                                    isPending ? "tone-warn" : "tone-ok"
                                  }`}
                                >
                                  {t("popup.qa.inspectMerge")}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </>
                  );
                })()}
              </div>
            </div>
          )}

          {hotspot === "kanban" && (
            <HorizontalScrollRail
              heightClass="h-[470px]"
              hintText={t("popup.kanban.railHint")}
            >
              {popupCols.map((col) => {
                const items = runs.filter((r) => resolveRunColumnSlug(r, popupSlugs) === col.slug);
                const topBar = COL_TOP_BAR[col.color] || COL_TOP_BAR.indigo;
                const localizedCol = localizeKanbanColumn(col, lang);
                return (
                  <div
                    key={col.id}
                    className="ui-inset flex h-full w-[285px] shrink-0 flex-col overflow-hidden rounded-xl"
                  >
                    <div className={`h-1 w-full shrink-0 ${topBar}`} />
                    <div className="shrink-0 border-b border-[var(--ui-border)] px-3.5 py-2.5">
                      <div className="flex items-center justify-between text-sm font-bold text-[var(--ui-text)]">
                        <span className="truncate">{localizedCol.title}</span>
                        <span className="rounded-full bg-[var(--ui-surface-2)] px-2 py-0.5 font-mono text-xs text-[var(--ui-text-secondary)] tabular-nums">
                          {items.length}
                        </span>
                      </div>
                      {!col.is_system && (
                        <div className="mt-0.5 text-xs text-[var(--ui-accent-text)]">
                          {t("popup.kanban.createdBy", { author: col.created_by })}
                        </div>
                      )}
                    </div>

                    <div data-kanban-vscroll className="flex-1 space-y-2.5 overflow-y-auto p-3">
                      {items.length === 0 ? (
                        <div className="rounded-lg border border-dashed border-[var(--ui-border-strong)] p-4 text-center text-xs text-[var(--ui-text-muted)]">
                          {t("popup.kanban.emptyColumn")}
                        </div>
                      ) : (
                        items.map((r) => (
                          <button
                            key={r.id}
                            type="button"
                            onClick={() => onSelectRun(r)}
                            className="ui-card w-full rounded-xl p-3 text-left hover:border-[var(--ui-accent)] transition"
                          >
                            <div className="flex flex-wrap items-center gap-1.5 text-xs font-semibold">
                              <span
                                className="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold text-neutral-950"
                                style={{ backgroundColor: getProviderTheme(r.provider).accent }}
                              >
                                {formatProviderShortLabel(r.provider, lang)}
                              </span>
                              <span className="text-[var(--ui-accent-text)]">
                                {formatRoleName(r.role_name, lang)} · {formatModelName(r.model, r.provider)}
                              </span>
                            </div>
                            <div className="mt-1 text-sm font-medium text-[var(--ui-text)] leading-snug">
                              {r.task_title}
                            </div>
                          </button>
                        ))
                      )}
                    </div>
                  </div>
                );
              })}
            </HorizontalScrollRail>
          )}

          {hotspot === "contracts" && (
            <div className="space-y-3.5">
              <div className="rounded-xl tone-accent px-3.5 py-2.5 text-xs leading-relaxed">
                <strong>{t("popup.contracts.bannerLead")}</strong> {t("popup.contracts.bannerBody")}{" "}
                <strong>{t("popup.contracts.bannerHr")}</strong>.
              </div>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="space-y-2.5">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sem-ok-text)]">
                    {t("popup.contracts.agreementsHeading", { count: boardEntries.length })}
                  </h4>
                  {boardEntries.length === 0 ? (
                    <p className="text-xs text-[var(--ui-text-muted)]">
                      {t("popup.contracts.emptyAgreements")}
                    </p>
                  ) : (
                    boardEntries.map((b) => {
                      const friendly = formatAgreementKey(b.key, lang);
                      const boardId = `${b.root_run_id}-${b.key}`;
                      const techOpen = expandedBoardTech.has(boardId);
                      return (
                        <div key={boardId} className="ui-inset rounded-xl p-3 space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[13px] font-bold text-[var(--sem-ok-text)]">
                              {friendly.label}
                            </span>
                            <span className="font-mono text-[11px] text-[var(--ui-text-muted)]">
                              {b.updated_by_label}
                            </span>
                          </div>
                          <p className="text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                            {friendly.plainSummary || friendly.hint}
                          </p>
                          <button
                            type="button"
                            aria-expanded={techOpen}
                            onClick={() =>
                              setExpandedBoardTech((prev) => {
                                const next = new Set(prev);
                                if (next.has(boardId)) next.delete(boardId);
                                else next.add(boardId);
                                return next;
                              })
                            }
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--ui-text-muted)] hover:text-[var(--ui-accent-text)]"
                          >
                            <Code2 className="h-3 w-3" />
                            {techOpen
                              ? t("popup.hideTechDetail")
                              : t("popup.showTechDetailKey", { key: b.key })}
                            {techOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                          </button>
                          {techOpen && (
                            <p className="rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface)] p-2 font-mono text-xs text-[var(--ui-text-secondary)] whitespace-pre-wrap">
                              {b.value}
                            </p>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
                <div className="space-y-2.5">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--ui-accent-text)]">
                    {t("popup.contracts.chatHeading", { count: messages.length })}
                  </h4>
                  {messages.length === 0 ? (
                    <p className="text-xs text-[var(--ui-text-muted)]">
                      {t("popup.contracts.emptyMessages")}
                    </p>
                  ) : (
                    messages.slice(-8).map((m) => (
                      <div key={m.id} className="ui-inset rounded-xl p-3 text-xs leading-relaxed">
                        <div className="font-semibold text-[var(--ui-text)]">
                          {m.from_label} →{" "}
                          {m.to_target === "all"
                            ? t("popup.contracts.wholeTeam")
                            : formatRoleName(m.to_target, lang)}
                        </div>
                        <p className="mt-0.5 text-[var(--ui-text-secondary)]">{m.body}</p>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          )}

          {hotspot === "cafe" && (
            <div className="space-y-4">
              <div className="rounded-xl tone-low px-4 py-3 text-sm leading-relaxed">
                <strong>{t("popup.cafe.bannerLead")}</strong> {t("popup.cafe.bannerBody")}
              </div>
              <div>
                <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sem-low-text)]">
                    {t("popup.cafe.completedHeading", { count: cafeTotalItems })}
                  </h4>
                  {cafeTotalItems > CAFE_PAGE_SIZES[0] && (
                    <div className="inline-flex items-center gap-2 text-xs text-[var(--ui-text-muted)]">
                      <span>{t("popup.cafe.perPage")}</span>
                      <div className="inline-flex items-center rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface-2)] p-0.5">
                        {CAFE_PAGE_SIZES.map((size) => (
                          <button
                            key={size}
                            type="button"
                            onClick={() => {
                              setCafePageSize(size);
                              setCafePage(1);
                              contentRef.current?.scrollTo({ top: 0 });
                            }}
                            aria-pressed={cafePageSize === size}
                            className={`rounded-md px-2 py-0.5 font-mono text-[11px] font-semibold tabular-nums transition ${
                              cafePageSize === size
                                ? "ui-pill-active"
                                : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                            }`}
                          >
                            {size}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>

                {cafeTotalItems === 0 ? (
                  <p className="text-sm text-[var(--ui-text-muted)]">{t("popup.cafe.empty")}</p>
                ) : (
                  <div className="space-y-2">
                    {cafePageItems.map((run) => {
                      const theme = getProviderTheme(run.provider);
                      const isInspecting = selectedRunId === run.id;
                      return (
                        <button
                          key={run.id}
                          type="button"
                          onClick={() => {
                            onSelectRun(run);
                          }}
                          className={`flex w-full items-center justify-between gap-3 rounded-xl border px-4 py-3 text-left transition-colors ${
                            isInspecting
                              ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)]"
                              : "ui-inset hover:border-[var(--ui-accent)]"
                          }`}
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span
                                className="h-2.5 w-2.5 shrink-0 rounded-sm"
                                style={{ backgroundColor: theme.hoodie }}
                              />
                              <span className="text-sm font-semibold text-[var(--ui-text)]">
                                {formatRoleName(run.role_name, lang)}
                              </span>
                              <span
                                className="rounded px-1.5 py-0.5 font-mono text-[10.5px] font-bold text-neutral-950"
                                style={{ backgroundColor: theme.accent }}
                              >
                                {formatProviderShortLabel(run.provider, lang)}
                              </span>
                              <span className="font-mono text-xs text-[var(--ui-text-muted)] truncate">
                                {formatModelName(run.model, run.provider)}
                              </span>
                            </div>
                            <p className="mt-1 text-xs leading-snug text-[var(--ui-text-secondary)] truncate">
                              {run.task_title}
                            </p>
                          </div>
                          <span className="shrink-0 rounded-full tone-ok px-2.5 py-0.5 text-xs font-semibold">
                            {formatPopupRunStatus(run)}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          )}

          {hotspot === "lessons" && (
            <div className="space-y-4">
              <div className="rounded-xl tone-warn px-4 py-3 text-sm leading-relaxed">
                <strong>{t("popup.lessons.bannerLead")}</strong>{" "}
                {t("popup.lessons.bannerBeforeProject")} <strong>{projectName}</strong>{" "}
                {t("popup.lessons.bannerAfterProject")}
              </div>
              {lessons.length === 0 ? (
                <p className="text-sm text-[var(--ui-text-muted)]">
                  {t("popup.lessons.empty")}
                </p>
              ) : (
                lessons.map((l) => {
                  const plain = explainLessonPlain(l, lang);
                  const techOpen = expandedLessonTech.has(l.id);
                  return (
                    <div key={l.id} className="ui-inset rounded-xl p-4 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-sm font-bold text-[var(--ui-text)]">{l.title}</span>
                        {l.scope === "global" || l.applied_global ? (
                          <span className="inline-flex items-center gap-1 rounded-full tone-violet px-2.5 py-0.5 text-xs font-semibold">
                            <Globe className="h-3.5 w-3.5" />
                            {t("popup.lessons.scopeGlobal")}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full tone-neutral px-2.5 py-0.5 text-xs">
                            <Building2 className="h-3.5 w-3.5 text-[var(--sem-info-text)]" />
                            {t("popup.lessons.scopeProject", {
                              project: l.project_name || projectName,
                            })}
                          </span>
                        )}
                      </div>

                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                        <div className="rounded-xl border border-[var(--sem-danger-border)] bg-[var(--sem-danger-bg)] p-3">
                          <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--sem-danger-text)]">
                            <AlertCircle className="h-3.5 w-3.5" />
                            {t("popup.lessons.whatFailed")}
                          </div>
                          <p className="mt-1 text-sm leading-relaxed text-[var(--ui-text)]">
                            {plain.whatHappened}
                          </p>
                        </div>
                        <div className="rounded-xl border border-[var(--sem-ok-border)] bg-[var(--sem-ok-bg)] p-3">
                          <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--sem-ok-text)]">
                            <ShieldCheck className="h-3.5 w-3.5" />
                            {t("popup.lessons.howPrevented")}
                          </div>
                          <p className="mt-1 text-sm leading-relaxed text-[var(--ui-text)]">
                            {plain.howItPrevents}
                          </p>
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={() => toggleTech(l.id)}
                        className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--ui-text-muted)] hover:text-[var(--ui-accent-text)]"
                      >
                        <Code2 className="h-3.5 w-3.5" />
                        {techOpen ? t("popup.hideTechDetail") : t("popup.lessons.showTechDetail")}
                        {techOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                      </button>

                      {techOpen && (
                        <div className="rounded-xl border border-[var(--ui-border)] bg-[var(--ui-surface)] p-3 space-y-2">
                          <p className="text-xs text-[var(--ui-text-secondary)]">{l.root_cause}</p>
                          <pre className="font-mono text-xs text-[var(--ui-accent-text)] whitespace-pre-wrap">
                            {l.rule_snippet}
                          </pre>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          )}
        </div>

        {/* Sticky Pagination Footer for Café Zone (always visible without scrolling) */}
        {hotspot === "cafe" && cafeTotalPages > 1 && (
          <nav
            aria-label={t("popup.cafe.paginationAria")}
            className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-5 py-3 text-xs"
          >
            <span className="tabular-nums text-[var(--ui-text-muted)]">
              {t("popup.cafe.showingRange", {
                start: cafePageStart + 1,
                end: Math.min(cafePageStart + cafePageSize, cafeTotalItems),
                total: cafeTotalItems,
              })}
            </span>
            <div className="flex flex-wrap items-center gap-1">
              <button
                type="button"
                disabled={cafeSafePage <= 1}
                onClick={() => goToCafePage(cafeSafePage - 1)}
                className="ui-btn-secondary inline-flex min-w-[92px] items-center justify-center gap-1 rounded-lg px-2.5 py-1 text-xs"
              >
                <ChevronLeft className="h-3.5 w-3.5 shrink-0" />
                {t("popup.cafe.prevPage")}
              </button>

              {cafePageSlots.map((slot, idx) =>
                slot === "ellipsis" ? (
                  <span
                    key={`slot-${idx}`}
                    aria-hidden="true"
                    className="inline-flex h-7 w-8 items-center justify-center text-[var(--ui-text-muted)] select-none"
                  >
                    …
                  </span>
                ) : (
                  <button
                    key={`slot-${idx}`}
                    type="button"
                    onClick={() => goToCafePage(slot)}
                    aria-current={slot === cafeSafePage ? "page" : undefined}
                    className={`inline-flex h-7 w-8 items-center justify-center rounded-lg text-xs font-semibold tabular-nums ${
                      slot === cafeSafePage ? "ui-pill-active" : "ui-btn-secondary"
                    }`}
                  >
                    {slot}
                  </button>
                ),
              )}

              <button
                type="button"
                disabled={cafeSafePage >= cafeTotalPages}
                onClick={() => goToCafePage(cafeSafePage + 1)}
                className="ui-btn-secondary inline-flex min-w-[92px] items-center justify-center gap-1 rounded-lg px-2.5 py-1 text-xs"
              >
                {t("popup.cafe.nextPage")}
                <ChevronRight className="h-3.5 w-3.5 shrink-0" />
              </button>
            </div>
          </nav>
        )}
      </div>
    </div>
  );
}
