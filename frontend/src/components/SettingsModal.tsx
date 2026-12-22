import { useEffect, useId, useRef, useState } from "react";
import {
  Check,
  FolderKanban,
  Moon,
  RefreshCw,
  Settings,
  Shield,
  SlidersHorizontal,
  Sun,
  Sunrise,
  Sunset,
  X,
} from "lucide-react";
import { api, isDemoMode } from "../api";
import { useModalFocusTrap } from "../hooks/useModalFocusTrap";
import { useI18n, type MessageKey } from "../i18n";
import type { DayMode } from "../officeData";
import {
  getProjectColorVars,
  PROJECT_COLOR_IDS,
  PROJECT_ICON_IDS,
  resolveProjectVisual,
  type ProjectColorId,
  type ProjectIconId,
} from "../projectIcons";
import type {
  AutonomyProfile,
  HealthResponse,
  ProjectRecord,
  RosterResponse,
} from "../types";
import { ProjectIcon } from "./ProjectIcon";
import { StyledSelect } from "./StyledSelect";

export type SettingsTab = "projects" | "guardrails" | "system";
type UiTheme = "dark" | "light";

interface SettingsModalProps {
  open: boolean;
  initialTab?: SettingsTab;
  projects: ProjectRecord[];
  selectedProjectId: string;
  rosterData: RosterResponse | null;
  theme: UiTheme;
  onChangeTheme: (theme: UiTheme) => void;
  dayMode: DayMode;
  onChangeDayMode: (mode: DayMode) => void;
  onProjectsUpdated: (project: ProjectRecord) => void;
  onRosterUpdated: () => void;
  onClose: () => void;
}

interface GuardrailDraft {
  max_concurrent_runs: number;
  max_concurrent_per_provider: number;
  max_depth: number;
  max_runs_per_tree: number;
  default_timeout_seconds: number;
  default_stall_timeout_seconds: number;
  auto_resolve_matching_failures: boolean;
  allow_paid_api_delegation: boolean;
  max_daily_paid_api_usd: number;
}

function readGuardrailsDraft(rosterData: RosterResponse | null): GuardrailDraft {
  const g = (rosterData?.guardrails || {}) as Record<string, unknown>;
  const num = (key: string, fallback: number): number => {
    const v = g[key];
    return typeof v === "number" && Number.isFinite(v) ? Math.round(v) : fallback;
  };
  const floatNum = (key: string, fallback: number): number => {
    const v = g[key];
    return typeof v === "number" && Number.isFinite(v) ? Math.max(0, Math.min(1000, Number(v.toFixed(2)))) : fallback;
  };
  return {
    max_concurrent_runs: num("max_concurrent_runs", 3),
    max_concurrent_per_provider: num("max_concurrent_per_provider", 2),
    max_depth: num("max_depth", 1),
    max_runs_per_tree: num("max_runs_per_tree", 8),
    default_timeout_seconds: num("default_timeout_seconds", 900),
    default_stall_timeout_seconds: num("default_stall_timeout_seconds", 300),
    auto_resolve_matching_failures: g.auto_resolve_matching_failures !== false,
    allow_paid_api_delegation: g.allow_paid_api_delegation === true,
    max_daily_paid_api_usd: floatNum("max_daily_paid_api_usd", 2.0),
  };
}

function clampFloat(raw: string, fallback: number, min: number, max: number): number {
  const parsed = Number.parseFloat(raw);
  if (!Number.isFinite(parsed)) return fallback;
  return Number(Math.max(min, Math.min(max, parsed)).toFixed(2));
}

function clampInt(raw: string, fallback: number, min: number, max: number): number {
  const parsed = Number.parseInt(raw, 10);
  if (!Number.isFinite(parsed)) return fallback;
  return Math.max(min, Math.min(max, parsed));
}

export function SettingsModal({
  open,
  initialTab = "projects",
  projects,
  selectedProjectId,
  rosterData,
  theme,
  onChangeTheme,
  dayMode,
  onChangeDayMode,
  onProjectsUpdated,
  onRosterUpdated,
  onClose,
}: SettingsModalProps) {
  const { lang, setLang, t } = useI18n();
  const demoMode = isDemoMode();
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  useModalFocusTrap(dialogRef, open);

  const [tab, setTab] = useState<SettingsTab>(initialTab);

  // Projects tab state
  const [editingProjectId, setEditingProjectId] = useState<string>("");
  const [projectDrafts, setProjectDrafts] = useState<Record<string, Partial<ProjectRecord>>>({});
  const [savingProject, setSavingProject] = useState(false);
  const [projectStatus, setProjectStatus] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Guardrails tab state
  const [limitsDraft, setLimitsDraft] = useState<GuardrailDraft | null>(null);
  const savedGuardrails = readGuardrailsDraft(rosterData);
  const guardrails = limitsDraft ?? savedGuardrails;
  function setGuardrails(update: (current: GuardrailDraft) => GuardrailDraft) {
    setLimitsDraft((current) => update(current ?? savedGuardrails));
  }
  const [savingGuardrails, setSavingGuardrails] = useState(false);
  const [guardrailsStatus, setGuardrailsStatus] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // System tab state
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [syncResult, setSyncResult] = useState<{
    kind: "ok" | "err";
    text: string;
    actions?: Array<{ target: string; kind: string; status: string; path: string }>;
  } | null>(null);

  // Reset active tab & load health on open
  useEffect(() => {
    if (!open) {
      setEditingProjectId("");
      return;
    }
    setTab(initialTab);
    setProjectStatus(null);
    setGuardrailsStatus(null);
    setSyncResult(null);
    setLimitsDraft(null);
    api
      .getHealth()
      .then(setHealth)
      .catch(() => {});
    setEditingProjectId(selectedProjectId);
    setProjectDrafts({});
  }, [open, initialTab, selectedProjectId]);

  // Pin the editor to the chosen project, independently of live list ordering.
  const activeProject = projects.find((p) => p.id === editingProjectId)
    ?? projects.find((p) => p.id === selectedProjectId)
    ?? projects[0];
  useEffect(() => {
    if (!open || !activeProject || activeProject.id === editingProjectId) return;
    setEditingProjectId(activeProject.id);
  }, [open, activeProject?.id, editingProjectId]);

  const draftId = activeProject?.id ?? "";
  const projectDraft = projectDrafts[draftId] ?? {};
  function setProjectDraft(draft: Partial<ProjectRecord>) {
    setProjectDrafts(all => ({ ...all, [draftId]: draft }));
  }

  const projName = projectDraft.name ?? activeProject?.name ?? "";
  const projIcon = projectDraft.icon ?? activeProject?.icon ?? "";
  const projColor = projectDraft.color ?? activeProject?.color ?? "";
  const projAutonomy = projectDraft.autonomy_profile ?? activeProject?.autonomy_profile ?? "project_autonomous";
  const projAutoRetry = projectDraft.auto_retry_on_recoverable_failure ??
    Boolean(activeProject?.auto_retry_on_recoverable_failure);

  // Escape to close (StyledSelect stops propagation when its popover is open)
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const projectDirty = activeProject
    ? projName.trim() !== activeProject.name ||
      projIcon !== (activeProject.icon || "") ||
      projColor !== (activeProject.color || "") ||
      projAutonomy !== (activeProject.autonomy_profile || "project_autonomous") ||
      projAutoRetry !== Boolean(activeProject.auto_retry_on_recoverable_failure)
    : false;

  const guardrailsDirty =
    guardrails.max_concurrent_runs !== savedGuardrails.max_concurrent_runs ||
    guardrails.max_concurrent_per_provider !== savedGuardrails.max_concurrent_per_provider ||
    guardrails.max_depth !== savedGuardrails.max_depth ||
    guardrails.max_runs_per_tree !== savedGuardrails.max_runs_per_tree ||
    guardrails.default_timeout_seconds !== savedGuardrails.default_timeout_seconds ||
    guardrails.default_stall_timeout_seconds !== savedGuardrails.default_stall_timeout_seconds ||
    guardrails.auto_resolve_matching_failures !== savedGuardrails.auto_resolve_matching_failures ||
    guardrails.allow_paid_api_delegation !== savedGuardrails.allow_paid_api_delegation ||
    guardrails.max_daily_paid_api_usd !== savedGuardrails.max_daily_paid_api_usd;

  const previewProject = activeProject
    ? {
        ...activeProject,
        name: projName.trim() || activeProject.name,
        icon: projIcon,
        color: projColor,
      }
    : null;
  const resolvedPreview = resolveProjectVisual(previewProject);

  async function handleSaveProject() {
    if (!activeProject || savingProject) return;
    const cleanName = projName.trim();
    if (!cleanName || cleanName.length > 80) {
      setProjectStatus({ kind: "err", text: t("settings.projects.nameRequired") });
      return;
    }
    setSavingProject(true);
    setProjectStatus(null);
    try {
      const { project } = await api.updateProject(activeProject.id, {
        name: cleanName,
        icon: projIcon,
        color: projColor,
        autonomy_profile: projAutonomy,
        auto_retry_on_recoverable_failure: projAutoRetry,
      });
      setProjectStatus({ kind: "ok", text: t("settings.projects.saved") });
      onProjectsUpdated(project);
      setProjectDrafts(all => all[draftId] === projectDraft ? { ...all, [draftId]: {} } : all);
    } catch (err) {
      setProjectStatus({
        kind: "err",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSavingProject(false);
    }
  }

  function handleResetProject() {
    setProjectDraft({});
    setProjectStatus(null);
  }

  async function handleSaveGuardrails() {
    if (!rosterData?.roster || savingGuardrails) return;
    setSavingGuardrails(true);
    setGuardrailsStatus(null);
    try {
      const existingGuardrails =
        (rosterData.roster.guardrails as Record<string, unknown> | undefined) || {};
      const nextRoster: Record<string, unknown> = {
        ...rosterData.roster,
        guardrails: {
          ...existingGuardrails,
          max_concurrent_runs: clampInt(String(guardrails.max_concurrent_runs), 3, 1, 16),
          max_concurrent_per_provider: clampInt(
            String(guardrails.max_concurrent_per_provider),
            2,
            1,
            16,
          ),
          max_depth: clampInt(String(guardrails.max_depth), 1, 1, 6),
          max_runs_per_tree: clampInt(String(guardrails.max_runs_per_tree), 8, 1, 50),
          default_timeout_seconds: clampInt(
            String(guardrails.default_timeout_seconds),
            900,
            30,
            7200,
          ),
          default_stall_timeout_seconds: clampInt(
            String(guardrails.default_stall_timeout_seconds),
            300,
            0,
            3600,
          ),
          auto_resolve_matching_failures: guardrails.auto_resolve_matching_failures,
          allow_paid_api_delegation: guardrails.allow_paid_api_delegation,
          max_daily_paid_api_usd: clampFloat(String(guardrails.max_daily_paid_api_usd), 2.0, 0, 1000),
        },
      };
      await api.saveRoster(nextRoster);
      setGuardrailsStatus({ kind: "ok", text: t("settings.guardrails.saved") });
      onRosterUpdated();
    } catch (err) {
      setGuardrailsStatus({
        kind: "err",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSavingGuardrails(false);
    }
  }

  async function handleRunSync() {
    if (syncing) return;
    setSyncing(true);
    setSyncResult(null);
    try {
      const res = await api.runSync(false);
      setSyncResult({
        kind: "ok",
        text: t("settings.system.syncDone", { count: res.actions.length }),
        actions: res.actions,
      });
    } catch (err) {
      setSyncResult({
        kind: "err",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSyncing(false);
    }
  }

  const navTabs: Array<{ id: SettingsTab; label: string; icon: typeof FolderKanban }> = [
    { id: "projects", label: t("settings.tab.projects"), icon: FolderKanban },
    { id: "guardrails", label: t("settings.tab.guardrails"), icon: Shield },
    { id: "system", label: t("settings.tab.system"), icon: SlidersHorizontal },
  ];

  const lightingOptions: Array<{ id: DayMode; label: string; icon: typeof Sun }> = [
    { id: "auto", label: t("settings.system.lightingAuto"), icon: Sun },
    { id: "day", label: t("office.phase.day"), icon: Sun },
    { id: "dusk", label: t("office.phase.dusk"), icon: Sunset },
    { id: "night", label: t("office.phase.night"), icon: Moon },
    { id: "dawn", label: t("office.phase.dawn"), icon: Sunrise },
  ];

  const colorLabelKey = (c: ProjectColorId): MessageKey =>
    `settings.projects.color.${c}` as MessageKey;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--ui-backdrop)] p-3 sm:p-5 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
        className="ui-card-solid flex h-[min(740px,88vh)] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-[var(--ui-border-strong)] shadow-[var(--ui-shadow-modal)]"
      >
        {/* Top Modal Header + 1-click Theme & Language quick toggles */}
        <div className="flex items-center justify-between gap-2 border-b border-[var(--ui-border)] px-4 py-3 sm:px-5 sm:py-3.5">
          <div className="flex min-w-0 items-center gap-2">
            <Settings className="h-4.5 w-4.5 shrink-0 text-[var(--ui-accent-text)]" />
            <h2 id={titleId} className="font-display truncate text-base font-bold text-[var(--ui-text)]">
              {t("settings.title")}
            </h2>
          </div>

          <div className="ml-auto flex shrink-0 items-center gap-1.5 sm:gap-2">
            {/* Quick Language Switch */}
            <div
              role="group"
              aria-label={t("header.languageSwitchLabel")}
              className="inline-flex items-center rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface-2)] p-0.5 text-xs font-semibold"
            >
              {(["es", "en"] as const).map((code) => {
                const active = lang === code;
                return (
                  <button
                    key={code}
                    type="button"
                    onClick={() => setLang(code)}
                    aria-pressed={active}
                    title={code === "es" ? t("header.switchToEs") : t("header.switchToEn")}
                    className={`rounded-md px-2 py-1 leading-4 transition cursor-pointer ${
                      active
                        ? "ui-pill-active"
                        : "border border-transparent text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                    }`}
                  >
                    {code.toUpperCase()}
                  </button>
                );
              })}
            </div>

            {/* Quick Theme Switch */}
            <button
              type="button"
              onClick={() => onChangeTheme(theme === "dark" ? "light" : "dark")}
              aria-label={theme === "dark" ? t("header.switchToLight") : t("header.switchToDark")}
              title={theme === "dark" ? t("header.switchToLight") : t("header.switchToDark")}
              className="ui-btn-secondary inline-flex h-8 items-center justify-center gap-1.5 rounded-lg px-2 sm:px-2.5 text-xs font-medium cursor-pointer"
            >
              {theme === "dark" ? (
                <>
                  <Sun className="h-3.5 w-3.5 text-[var(--sem-warn-text)]" />
                  <span className="hidden sm:inline">{t("header.themeLight")}</span>
                </>
              ) : (
                <>
                  <Moon className="h-3.5 w-3.5 text-[var(--ui-text-secondary)]" />
                  <span className="hidden sm:inline">{t("header.themeDark")}</span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={onClose}
              aria-label={t("settings.closeAria")}
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-transparent text-[var(--ui-text-muted)] hover:border-[var(--ui-border)] hover:bg-[var(--ui-surface-2)] hover:text-[var(--ui-text)] transition cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Body: Responsive Navigation Sidebar (desktop) / 3-Column Equal Tabs (mobile) + Scrollable Content */}
        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          <nav
            aria-label={t("settings.navAria")}
            className="grid shrink-0 grid-cols-3 gap-1 border-b border-[var(--ui-border)] bg-[var(--ui-inset)]/70 p-2 md:flex md:w-48 md:flex-col md:border-b-0 md:border-r md:p-3"
          >
            {navTabs.map((item) => {
              const Icon = item.icon;
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  aria-current={active ? "page" : undefined}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-xs font-medium whitespace-nowrap transition cursor-pointer md:justify-start md:gap-2.5 md:px-3 md:text-sm ${
                    active
                      ? "bg-[var(--ui-accent-bg)] text-[var(--ui-text)] font-semibold ring-1 ring-[var(--ui-accent-border)]"
                      : "text-[var(--ui-text-secondary)] hover:bg-[var(--ui-surface-2)] hover:text-[var(--ui-text)]"
                  }`}
                >
                  <Icon
                    className={`h-3.5 w-3.5 shrink-0 md:h-4 md:w-4 ${
                      active ? "text-[var(--ui-accent-text)]" : "text-[var(--ui-text-muted)]"
                    }`}
                  />
                  <span className="truncate">{item.label}</span>
                </button>
              );
            })}
          </nav>

          {/* Active Section (scrollable body + optional pinned footer so modal height stays 100% constant across tabs) */}
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="min-h-0 flex-1 overflow-y-auto p-5">
            {tab === "projects" && (
              <div className="space-y-5">
                {projects.length === 0 ? (
                  <p className="rounded-xl border border-[var(--ui-border)] bg-[var(--ui-inset)] px-4 py-6 text-sm text-[var(--ui-text-muted)]">
                    {t("settings.projects.empty")}
                  </p>
                ) : (
                  <>
                    {/* Horizontal / Wrap Project Selector Strip */}
                    <div>
                      <div className="mb-2 text-xs font-medium text-[var(--ui-text-muted)]">
                        {t("settings.projects.listLabel")}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {projects.map((p) => {
                          const isSelected = p.id === editingProjectId;
                          return (
                            <button
                              key={p.id}
                              type="button"
                              disabled={savingProject}
                              onClick={() => {
                                if (p.id === editingProjectId) return;
                                setProjectStatus(null);
                                setEditingProjectId(p.id);
                              }}
                              className={`inline-flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-sm font-medium transition cursor-pointer ${
                                isSelected
                                  ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)] text-[var(--ui-text)]"
                                  : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-secondary)] hover:border-[var(--ui-border-strong)] hover:text-[var(--ui-text)]"
                              }`}
                            >
                              <ProjectIcon project={p} size="xs" />
                              <span className="max-w-[180px] truncate">{p.name}</span>
                              {typeof p.total_runs === "number" && (
                                <span className="rounded bg-[var(--ui-inset)] px-1.5 py-0.5 font-mono text-[11px] tabular-nums text-[var(--ui-text-muted)]">
                                  {p.total_runs}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {activeProject && previewProject && (
                      <div className="space-y-5 border-t border-[var(--ui-border)] pt-4">
                        {/* Live Identity Preview + Name Input */}
                        <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
                          <div className="flex items-center gap-3 pt-1">
                            <ProjectIcon project={previewProject} variant="badge" size="md" />
                            <div className="sm:hidden">
                              <div className="text-sm font-semibold text-[var(--ui-text)]">
                                {previewProject.name}
                              </div>
                              <div className="font-mono text-xs text-[var(--ui-text-muted)] truncate max-w-[220px]">
                                {activeProject.root_path}
                              </div>
                            </div>
                          </div>

                          <div className="min-w-0 flex-1 space-y-1.5">
                            <label
                              htmlFor="settings-project-name"
                              className="block text-xs font-medium text-[var(--ui-text-secondary)]"
                            >
                              {t("settings.projects.displayName")}
                            </label>
                            <input
                              id="settings-project-name"
                              type="text"
                              value={projName}
                              maxLength={80}
                              onChange={(e) => setProjectDraft({ ...projectDraft, name: e.target.value })}
                              className="ui-input w-full px-3 py-2 text-sm"
                            />
                            <div
                              className="truncate font-mono text-xs text-[var(--ui-text-muted)]"
                              title={`${t("settings.projects.pathLabel")}: ${activeProject.root_path}`}
                            >
                              {activeProject.root_path}
                            </div>
                          </div>
                        </div>

                        {/* Curated Icon Grid (18 Lucide Icons + Auto) */}
                        <div className="space-y-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-medium text-[var(--ui-text-secondary)]">
                              {t("settings.projects.iconLabel")}
                            </span>
                            <button
                              type="button"
                              onClick={() => setProjectDraft({ ...projectDraft, icon: "" })}
                              aria-pressed={projIcon === ""}
                              className={`rounded-md border px-2 py-0.5 text-xs font-medium transition cursor-pointer ${
                                projIcon === ""
                                  ? "border-[var(--ui-accent-border)] bg-[var(--ui-accent-bg)] text-[var(--ui-accent-text)]"
                                  : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-muted)] hover:text-[var(--ui-text)]"
                              }`}
                            >
                              {t("settings.projects.autoOption")}
                            </button>
                          </div>

                          <div className="grid grid-cols-6 gap-1.5 sm:grid-cols-9">
                            {PROJECT_ICON_IDS.map((iconId: ProjectIconId) => {
                              const isChosen = projIcon === iconId;
                              const isResolvedAuto = projIcon === "" && resolvedPreview.icon === iconId;
                              return (
                                <button
                                  key={iconId}
                                  type="button"
                                  onClick={() => setProjectDraft({ ...projectDraft, icon: iconId })}
                                  aria-label={iconId}
                                  aria-pressed={isChosen}
                                  title={iconId}
                                  className={`flex h-9 w-full items-center justify-center rounded-lg border transition cursor-pointer ${
                                    isChosen
                                      ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)] ring-1 ring-[var(--ui-accent-border)]"
                                      : isResolvedAuto
                                        ? "border-dashed border-[var(--ui-accent-border)] bg-[var(--ui-inset)]"
                                        : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] hover:border-[var(--ui-border-strong)] hover:bg-[var(--ui-surface-hover)]"
                                  }`}
                                >
                                  <ProjectIcon
                                    iconId={iconId}
                                    colorId={resolvedPreview.color}
                                    inheritColor={!isChosen && !isResolvedAuto}
                                    size="sm"
                                    className={!isChosen && !isResolvedAuto ? "text-[var(--ui-text-secondary)]" : ""}
                                  />
                                </button>
                              );
                            })}
                          </div>
                          {projIcon === "" && (
                            <p className="text-xs text-[var(--ui-text-muted)]">
                              {t("settings.projects.autoIconHint")}
                            </p>
                          )}
                        </div>

                        {/* Semantic Color Swatches (9 + Auto) */}
                        <div className="space-y-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-medium text-[var(--ui-text-secondary)]">
                              {t("settings.projects.colorLabel")}
                            </span>
                            <button
                              type="button"
                              onClick={() => setProjectDraft({ ...projectDraft, color: "" })}
                              aria-pressed={projColor === ""}
                              className={`rounded-md border px-2 py-0.5 text-xs font-medium transition cursor-pointer ${
                                projColor === ""
                                  ? "border-[var(--ui-accent-border)] bg-[var(--ui-accent-bg)] text-[var(--ui-accent-text)]"
                                  : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-muted)] hover:text-[var(--ui-text)]"
                              }`}
                            >
                              {t("settings.projects.autoOption")}
                            </button>
                          </div>

                          <div className="flex flex-wrap items-center gap-2">
                            {PROJECT_COLOR_IDS.map((colorId) => {
                              const vars = getProjectColorVars(colorId);
                              const isChosen = projColor === colorId;
                              const isResolvedAuto = projColor === "" && resolvedPreview.color === colorId;
                              const label = t(colorLabelKey(colorId));
                              return (
                                <button
                                  key={colorId}
                                  type="button"
                                  onClick={() => setProjectDraft({ ...projectDraft, color: colorId })}
                                  aria-label={label}
                                  aria-pressed={isChosen}
                                  title={label}
                                  style={{
                                    borderColor: isChosen || isResolvedAuto ? vars.dot : undefined,
                                    backgroundColor: isChosen ? vars.bg : undefined,
                                  }}
                                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition cursor-pointer ${
                                    isChosen
                                      ? "text-[var(--ui-text)]"
                                      : isResolvedAuto
                                        ? "border-dashed bg-[var(--ui-inset)] text-[var(--ui-text)]"
                                        : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-secondary)] hover:border-[var(--ui-border-strong)]"
                                  }`}
                                >
                                  <span
                                    aria-hidden="true"
                                    style={{ backgroundColor: vars.dot }}
                                    className="h-2.5 w-2.5 rounded-full"
                                  />
                                  <span>{label}</span>
                                  {isChosen && <Check className="h-3 w-3" style={{ color: vars.fg }} />}
                                </button>
                              );
                            })}
                          </div>
                        </div>

                        {/* Project Execution Policy */}
                        <div className="space-y-3 border-t border-[var(--ui-border)] pt-4">
                          <h3 className="text-sm font-semibold text-[var(--ui-text)]">
                            {t("settings.projects.policyHeading")}
                          </h3>

                          <div className="grid gap-4 sm:grid-cols-2">
                            <div className="space-y-1.5">
                              <label className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                                {t("settings.projects.autonomyLabel")}
                              </label>
                              <StyledSelect
                                value={projAutonomy}
                                onChange={(val) => setProjectDraft({ ...projectDraft, autonomy_profile: val as AutonomyProfile })}
                                aria-label={t("settings.projects.autonomyLabel")}
                                size="sm"
                                className="w-full"
                                options={[
                                  { value: "supervised", label: t("office.autonomy.supervised") },
                                  {
                                    value: "project_autonomous",
                                    label: t("office.autonomy.projectAutonomous"),
                                  },
                                  { value: "full_auto", label: t("office.autonomy.fullAuto") },
                                ]}
                              />
                            </div>

                            <div className="flex items-start justify-between gap-3 rounded-xl border border-[var(--ui-border)] bg-[var(--ui-inset)] px-3 py-2.5">
                              <div className="space-y-0.5">
                                <div className="text-xs font-medium text-[var(--ui-text)]">
                                  {t("settings.projects.autoRetryLabel")}
                                </div>
                                <p className="text-[11px] leading-snug text-[var(--ui-text-muted)]">
                                  {t("settings.projects.autoRetryDesc")}
                                </p>
                              </div>
                              <button
                                type="button"
                                role="switch"
                                aria-checked={projAutoRetry}
                                aria-label={t("settings.projects.autoRetryLabel")}
                                onClick={() => setProjectDraft({ ...projectDraft, auto_retry_on_recoverable_failure: !projAutoRetry })}
                                className={`relative mt-0.5 inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition cursor-pointer ${
                                  projAutoRetry
                                    ? "border-[var(--ui-accent)] bg-[var(--ui-accent)]"
                                    : "border-[var(--ui-border-strong)] bg-[var(--ui-surface-2)]"
                                }`}
                              >
                                <span
                                  className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-xs transition-transform ${
                                    projAutoRetry ? "translate-x-4" : "translate-x-0.5"
                                  }`}
                                />
                              </button>
                            </div>
                          </div>
                        </div>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {tab === "guardrails" && (
              <div className="space-y-5">
                <div className="space-y-1">
                  <h3 className="text-sm font-semibold text-[var(--ui-text)]">
                    {t("settings.guardrails.heading")}
                  </h3>
                  <p className="text-xs text-[var(--ui-text-muted)]">
                    {t("settings.guardrails.desc")}
                  </p>
                </div>

                {!rosterData ? (
                  <p className="text-sm text-[var(--ui-text-muted)]">
                    {t("settings.guardrails.unavailable")}
                  </p>
                ) : (
                  <>
                    <div className="grid gap-4 sm:grid-cols-2">
                      <label className="space-y-1">
                        <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                          {t("settings.guardrails.maxConcurrent")}
                        </span>
                        <input
                          type="number"
                          min={1}
                          max={16}
                          value={guardrails.max_concurrent_runs}
                          onChange={(e) =>
                            setGuardrails((g) => ({
                              ...g,
                              max_concurrent_runs: clampInt(e.target.value, g.max_concurrent_runs, 1, 16),
                            }))
                          }
                          className="ui-input w-full px-3 py-2 text-sm tabular-nums"
                        />
                        <span className="block text-[11px] text-[var(--ui-text-muted)]">
                          {t("settings.guardrails.maxConcurrentHint")}
                        </span>
                      </label>

                      <label className="space-y-1">
                        <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                          {t("settings.guardrails.maxPerProvider")}
                        </span>
                        <input
                          type="number"
                          min={1}
                          max={16}
                          value={guardrails.max_concurrent_per_provider}
                          onChange={(e) =>
                            setGuardrails((g) => ({
                              ...g,
                              max_concurrent_per_provider: clampInt(
                                e.target.value,
                                g.max_concurrent_per_provider,
                                1,
                                16,
                              ),
                            }))
                          }
                          className="ui-input w-full px-3 py-2 text-sm tabular-nums"
                        />
                        <span className="block text-[11px] text-[var(--ui-text-muted)]">
                          {t("settings.guardrails.maxPerProviderHint")}
                        </span>
                      </label>

                      <label className="space-y-1">
                        <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                          {t("settings.guardrails.maxDepth")}
                        </span>
                        <input
                          type="number"
                          min={1}
                          max={6}
                          value={guardrails.max_depth}
                          onChange={(e) =>
                            setGuardrails((g) => ({
                              ...g,
                              max_depth: clampInt(e.target.value, g.max_depth, 1, 6),
                            }))
                          }
                          className="ui-input w-full px-3 py-2 text-sm tabular-nums"
                        />
                        <span className="block text-[11px] text-[var(--ui-text-muted)]">
                          {t("settings.guardrails.maxDepthHint")}
                        </span>
                      </label>

                      <label className="space-y-1">
                        <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                          {t("settings.guardrails.maxRunsPerTree")}
                        </span>
                        <input
                          type="number"
                          min={1}
                          max={50}
                          value={guardrails.max_runs_per_tree}
                          onChange={(e) =>
                            setGuardrails((g) => ({
                              ...g,
                              max_runs_per_tree: clampInt(e.target.value, g.max_runs_per_tree, 1, 50),
                            }))
                          }
                          className="ui-input w-full px-3 py-2 text-sm tabular-nums"
                        />
                        <span className="block text-[11px] text-[var(--ui-text-muted)]">
                          {t("settings.guardrails.maxRunsPerTreeHint")}
                        </span>
                      </label>

                      <label className="space-y-1">
                        <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                          {t("settings.guardrails.timeoutSeconds")}
                        </span>
                        <input
                          type="number"
                          min={30}
                          max={7200}
                          step={30}
                          value={guardrails.default_timeout_seconds}
                          onChange={(e) =>
                            setGuardrails((g) => ({
                              ...g,
                              default_timeout_seconds: clampInt(
                                e.target.value,
                                g.default_timeout_seconds,
                                30,
                                7200,
                              ),
                            }))
                          }
                          className="ui-input w-full px-3 py-2 text-sm tabular-nums"
                        />
                        <span className="block text-[11px] text-[var(--ui-text-muted)]">
                          {t("settings.guardrails.timeoutHint")}
                        </span>
                      </label>

                      <label className="space-y-1">
                        <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                          {t("settings.guardrails.stallTimeoutSeconds")}
                        </span>
                        <input
                          type="number"
                          min={0}
                          max={3600}
                          step={30}
                          value={guardrails.default_stall_timeout_seconds}
                          onChange={(e) =>
                            setGuardrails((g) => ({
                              ...g,
                              default_stall_timeout_seconds: clampInt(
                                e.target.value,
                                g.default_stall_timeout_seconds,
                                0,
                                3600,
                              ),
                            }))
                          }
                          className="ui-input w-full px-3 py-2 text-sm tabular-nums"
                        />
                        <span className="block text-[11px] text-[var(--ui-text-muted)]">
                          {t("settings.guardrails.stallHint")}
                        </span>
                      </label>
                    </div>

                    <div className="flex items-start justify-between gap-3 rounded-xl border border-[var(--ui-border)] bg-[var(--ui-inset)] px-3.5 py-3">
                      <div className="space-y-0.5">
                        <div className="text-xs font-medium text-[var(--ui-text)]">
                          {t("settings.guardrails.autoResolveLabel")}
                        </div>
                        <p className="text-[11px] leading-snug text-[var(--ui-text-muted)]">
                          {t("settings.guardrails.autoResolveDesc")}
                        </p>
                      </div>
                      <button
                        type="button"
                        role="switch"
                        aria-checked={guardrails.auto_resolve_matching_failures}
                        aria-label={t("settings.guardrails.autoResolveLabel")}
                        onClick={() =>
                          setGuardrails((g) => ({
                            ...g,
                            auto_resolve_matching_failures: !g.auto_resolve_matching_failures,
                          }))
                        }
                        className={`relative mt-0.5 inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition cursor-pointer ${
                          guardrails.auto_resolve_matching_failures
                            ? "border-[var(--ui-accent)] bg-[var(--ui-accent)]"
                            : "border-[var(--ui-border-strong)] bg-[var(--ui-surface-2)]"
                        }`}
                      >
                        <span
                          className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-xs transition-transform ${
                            guardrails.auto_resolve_matching_failures
                              ? "translate-x-4"
                              : "translate-x-0.5"
                          }`}
                        />
                      </button>
                    </div>

                    {/* Double Paid-API Protection (OFF by default + Daily USD Hard Cap) */}
                    <div className="space-y-3 rounded-xl border border-[var(--ui-border-strong)] bg-[var(--ui-inset)] px-3.5 py-3.5">
                      <div className="text-xs font-semibold text-[var(--ui-text)]">
                        {t("settings.guardrails.paidApiHeading")}
                      </div>

                      <div className="flex items-start justify-between gap-3">
                        <div className="space-y-0.5">
                          <div className="text-xs font-medium text-[var(--ui-text)]">
                            {t("settings.guardrails.paidApiToggleLabel")}
                          </div>
                          <p className="text-[11px] leading-snug text-[var(--ui-text-muted)]">
                            {t("settings.guardrails.paidApiToggleDesc")}
                          </p>
                        </div>
                        <button
                          type="button"
                          role="switch"
                          aria-checked={guardrails.allow_paid_api_delegation}
                          aria-label={t("settings.guardrails.paidApiToggleLabel")}
                          onClick={() =>
                            setGuardrails((g) => ({
                              ...g,
                              allow_paid_api_delegation: !g.allow_paid_api_delegation,
                            }))
                          }
                          className={`relative mt-0.5 inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition cursor-pointer ${
                            guardrails.allow_paid_api_delegation
                              ? "border-[var(--ui-accent)] bg-[var(--ui-accent)]"
                              : "border-[var(--ui-border-strong)] bg-[var(--ui-surface-2)]"
                          }`}
                        >
                          <span
                            className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-xs transition-transform ${
                              guardrails.allow_paid_api_delegation
                                ? "translate-x-4"
                                : "translate-x-0.5"
                            }`}
                          />
                        </button>
                      </div>

                      <label className="block space-y-1 border-t border-[var(--ui-border)] pt-2.5">
                        <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                          {t("settings.guardrails.paidApiCapLabel")}
                        </span>
                        <input
                          type="number"
                          min={0}
                          max={1000}
                          step={0.5}
                          value={guardrails.max_daily_paid_api_usd}
                          onChange={(e) =>
                            setGuardrails((g) => ({
                              ...g,
                              max_daily_paid_api_usd: clampFloat(
                                e.target.value,
                                g.max_daily_paid_api_usd,
                                0,
                                1000,
                              ),
                            }))
                          }
                          className="ui-input w-full sm:max-w-[220px] px-3 py-1.5 text-sm tabular-nums"
                        />
                        <span className="block text-[11px] text-[var(--ui-text-muted)]">
                          {t("settings.guardrails.paidApiCapHint", {
                            spent: (rosterData?.paid_api_protection?.spent_today_usd ?? 0).toFixed(2),
                          })}
                        </span>
                      </label>
                    </div>
                  </>
                )}
              </div>
            )}

            {tab === "system" && (
              <div className="space-y-6">
                {/* Appearance & Language */}
                <div className="space-y-4">
                  <h3 className="text-sm font-semibold text-[var(--ui-text)]">
                    {t("settings.system.appearanceHeading")}
                  </h3>

                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                        {t("settings.system.themeLabel")}
                      </span>
                      <div className="grid grid-cols-2 gap-1.5">
                        {(["dark", "light"] as const).map((mode) => {
                          const active = theme === mode;
                          return (
                            <button
                              key={mode}
                              type="button"
                              aria-pressed={active}
                              onClick={() => onChangeTheme(mode)}
                              className={`inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition cursor-pointer ${
                                active
                                  ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)] text-[var(--ui-text)] font-semibold"
                                  : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                              }`}
                            >
                              {mode === "dark" ? (
                                <Moon className="h-3.5 w-3.5" />
                              ) : (
                                <Sun className="h-3.5 w-3.5" />
                              )}
                              <span>
                                {mode === "dark" ? t("header.themeDark") : t("header.themeLight")}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    <div className="space-y-1.5">
                      <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                        {t("settings.system.languageLabel")}
                      </span>
                      <div className="grid grid-cols-2 gap-1.5">
                        {([
                          { code: "es", label: "Español" },
                          { code: "en", label: "English" },
                        ] as const).map((item) => {
                          const active = lang === item.code;
                          return (
                            <button
                              key={item.code}
                              type="button"
                              aria-pressed={active}
                              onClick={() => setLang(item.code)}
                              className={`inline-flex items-center justify-center rounded-lg border px-3 py-2 text-xs font-medium transition cursor-pointer ${
                                active
                                  ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)] text-[var(--ui-text)] font-semibold"
                                  : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                              }`}
                            >
                              {item.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </div>

                  {/* 2D Office Lighting Cycle */}
                  <div className="space-y-1.5">
                    <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                      {t("settings.system.lightingLabel")}
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {lightingOptions.map((opt) => {
                        const Icon = opt.icon;
                        const active = dayMode === opt.id;
                        return (
                          <button
                            key={opt.id}
                            type="button"
                            aria-pressed={active}
                            onClick={() => onChangeDayMode(opt.id)}
                            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition cursor-pointer ${
                              active
                                ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)] text-[var(--ui-text)] font-semibold"
                                : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                            }`}
                          >
                            <Icon className="h-3.5 w-3.5" />
                            <span>{opt.label}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </div>

                {/* CLI Sync */}
                <div className="space-y-3 border-t border-[var(--ui-border)] pt-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1 space-y-1">
                      <h3 className="text-sm font-semibold text-[var(--ui-text)]">
                        {t("settings.system.syncHeading")}
                      </h3>
                      <p className="text-xs text-[var(--ui-text-muted)]">
                        {t("settings.system.syncDesc")}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={syncing}
                      onClick={handleRunSync}
                      className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium cursor-pointer disabled:opacity-50"
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
                      <span>
                        {syncing ? t("settings.system.syncing") : t("settings.system.syncAction")}
                      </span>
                    </button>
                  </div>

                  {syncResult && (
                    <div
                      className={`rounded-lg px-3 py-2.5 text-xs ${
                        syncResult.kind === "ok" ? "tone-ok" : "tone-danger"
                      }`}
                    >
                      <div className="font-medium">{syncResult.text}</div>
                      {syncResult.actions && syncResult.actions.length > 0 && (
                        <ul className="mt-1.5 space-y-0.5 font-mono text-[11px] opacity-90">
                          {syncResult.actions.slice(0, 6).map((act, idx) => (
                            <li key={`${act.target}-${act.kind}-${idx}`}>
                              {act.target}: {act.status}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>

                {/* System Info */}
                <div className="space-y-2.5 border-t border-[var(--ui-border)] pt-5">
                  <h3 className="text-sm font-semibold text-[var(--ui-text)]">
                    {t("settings.system.diagHeading")}
                  </h3>
                  <dl className="grid gap-2.5 rounded-xl border border-[var(--ui-border)] bg-[var(--ui-inset)] p-3.5 text-xs sm:grid-cols-3">
                    <div>
                      <dt className="text-[var(--ui-text-muted)]">{t("settings.system.version")}</dt>
                      <dd className="mt-0.5 font-mono font-medium text-[var(--ui-text)]">
                        {health?.version || "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[var(--ui-text-muted)]">{t("settings.system.dbId")}</dt>
                      <dd className="mt-0.5 truncate font-mono font-medium text-[var(--ui-text)]">
                        {health?.db_id || "—"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[var(--ui-text-muted)]">{t("settings.system.mode")}</dt>
                      <dd className="mt-0.5 font-medium text-[var(--ui-text)]">
                        {demoMode ? t("settings.system.modeDemo") : t("settings.system.modeLive")}
                      </dd>
                    </div>
                  </dl>
                </div>
              </div>
            )}
            </div>

            {tab === "projects" && activeProject && (
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[var(--ui-border)] bg-[var(--ui-inset)]/50 px-5 py-3">
                <div className="min-w-0 flex-1">
                  {projectStatus && (
                    <span
                      className={`inline-block rounded-md px-2.5 py-1 text-xs font-medium ${
                        projectStatus.kind === "ok" ? "tone-ok" : "tone-danger"
                      }`}
                    >
                      {projectStatus.text}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!projectDirty || savingProject}
                    onClick={handleResetProject}
                    className="ui-btn-secondary rounded-lg px-3 py-2 text-xs font-medium disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                  >
                    {t("settings.projects.reset")}
                  </button>
                  <button
                    type="button"
                    disabled={!projectDirty || savingProject}
                    onClick={handleSaveProject}
                    className="ui-btn-primary rounded-lg px-4 py-2 text-xs font-semibold disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                  >
                    {savingProject
                      ? t("settings.projects.saving")
                      : t("settings.projects.save")}
                  </button>
                </div>
              </div>
            )}

            {tab === "guardrails" && rosterData && (
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[var(--ui-border)] bg-[var(--ui-inset)]/50 px-5 py-3">
                <div className="min-w-0 flex-1">
                  {guardrailsStatus && (
                    <span
                      className={`inline-block rounded-md px-2.5 py-1 text-xs font-medium ${
                        guardrailsStatus.kind === "ok" ? "tone-ok" : "tone-danger"
                      }`}
                    >
                      {guardrailsStatus.text}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!guardrailsDirty || savingGuardrails}
                    onClick={() => {
                      setLimitsDraft(null);
                      setGuardrailsStatus(null);
                    }}
                    className="ui-btn-secondary rounded-lg px-3 py-2 text-xs font-medium disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                  >
                    {t("settings.guardrails.reset")}
                  </button>
                  <button
                    type="button"
                    disabled={!guardrailsDirty || savingGuardrails}
                    onClick={handleSaveGuardrails}
                    className="ui-btn-primary rounded-lg px-4 py-2 text-xs font-semibold disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                  >
                    {savingGuardrails
                      ? t("settings.guardrails.saving")
                      : t("settings.guardrails.save")}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
