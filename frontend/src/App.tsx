import { useCallback, useEffect, useState } from "react";
import {
  BookOpen,
  Building2,
  Coins,
  Cpu,
  Layers,
  Moon,
  Plus,
  Sparkles,
  Sun,
} from "lucide-react";
import { api, isDemoMode } from "./api";
import { subscribeDemoUpdates } from "./demoBackend";
import { useI18n } from "./i18n";
import { CostsView } from "./components/CostsView";
import { DelegateModal, type HirePreset } from "./components/DelegateModal";
import { KadvoraLogo } from "./components/KadvoraLogo";
import { LessonsView } from "./components/LessonsView";
import { MissionControl } from "./components/MissionControl";
import { Office2D } from "./components/Office2D";
import { RosterView } from "./components/RosterView";
import { RunInspectorDrawer } from "./components/RunInspectorDrawer";
import { TeamTemplatesModal } from "./components/TeamTemplatesModal";
import type {
  AgentMessage,
  BoardEntry,
  KanbanColumnRecord,
  ProjectRecord,
  RosterResponse,
  RunRecord,
} from "./types";

type MainTab = "office" | "mission" | "costs" | "roster" | "lessons";
type UiTheme = "dark" | "light";

function getInitialTheme(): UiTheme {
  try {
    const saved = localStorage.getItem("kadvora-pm-theme");
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // ignore storage errors
  }
  return "dark";
}

export default function App() {
  const { lang, setLang, t } = useI18n();
  const demoMode = isDemoMode();
  const [theme, setTheme] = useState<UiTheme>(getInitialTheme);
  const [activeTab, setActiveTab] = useState<MainTab>("office");
  const [selectedProjectId, setSelectedProjectId] = useState<string>(() => (demoMode ? "prj_acme" : ""));

  const [rosterData, setRosterData] = useState<RosterResponse | null>(null);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [boardEntries, setBoardEntries] = useState<BoardEntry[]>([]);
  const [kanbanColumns, setKanbanColumns] = useState<KanbanColumnRecord[]>([]);
  const [launchNotice, setLaunchNotice] = useState<string | null>(null);
  const [sseConnected, setSseConnected] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  const [selectedRun, setSelectedRun] = useState<RunRecord | null>(null);
  const [delegateOpen, setDelegateOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [relaunchSeed, setRelaunchSeed] = useState<RunRecord | null>(null);
  const [hirePreset, setHirePreset] = useState<HirePreset | null>(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("kadvora-pm-theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  const loadRoster = useCallback(() => {
    api
      .getRoster()
      .then(setRosterData)
      .catch(() => {});
  }, []);

  const manualRefresh = useCallback(() => {
    loadRoster();
    api.getProjects().then(setProjects).catch(() => {});
    api.getRuns().then(setRuns).catch(() => {});
    api.getBoard().then(setBoardEntries).catch(() => {});
    api.getKanbanColumns().then(setKanbanColumns).catch(() => {});
    setRefreshKey((k) => k + 1);
  }, [loadRoster]);

  useEffect(() => {
    loadRoster();
  }, [loadRoster]);

  // Single root-level authenticated SSE stream (or reactive in-memory demo sandbox when VITE_DEMO_MODE=true)
  useEffect(() => {
    if (demoMode) {
      setSseConnected(true);
      return subscribeDemoUpdates((data) => {
        setRuns(data.runs);
        setProjects(data.projects);
        setMessages(data.messages);
        setBoardEntries(data.board);
        setKanbanColumns(data.kanban_columns);
        setRefreshKey((k) => k + 1);
      });
    }

    let cancelled = false;
    let es: EventSource | null = null;
    let reconnectTimer: number | null = null;

    const applyPayload = (evt: MessageEvent) => {
      try {
        const data = JSON.parse(evt.data);
        if (Array.isArray(data.runs)) setRuns(data.runs);
        if (Array.isArray(data.projects)) setProjects(data.projects);
        if (Array.isArray(data.messages)) setMessages(data.messages);
        if (Array.isArray(data.board)) setBoardEntries(data.board);
        if (Array.isArray(data.kanban_columns)) setKanbanColumns(data.kanban_columns);
        setRefreshKey((k) => k + 1);
      } catch {
        // ignore malformed frames
      }
    };

    const connect = async () => {
      if (cancelled) return;
      try {
        const { ticket } = await api.getSseTicket();
        if (cancelled) return;
        const stream = new EventSource(`/api/events/stream?ticket=${encodeURIComponent(ticket)}`);
        es = stream;
        stream.onopen = () => {
          if (!cancelled) setSseConnected(true);
        };
        stream.onerror = () => {
          if (cancelled) return;
          setSseConnected(false);
          stream.close();
          if (es === stream) es = null;
          if (reconnectTimer === null) {
            reconnectTimer = window.setTimeout(() => {
              reconnectTimer = null;
              void connect();
            }, 1500);
          }
        };
        stream.addEventListener("snapshot", applyPayload);
        stream.addEventListener("update", applyPayload);
      } catch {
        if (cancelled) return;
        setSseConnected(false);
        if (reconnectTimer === null) {
          reconnectTimer = window.setTimeout(() => {
            reconnectTimer = null;
            void connect();
          }, 2000);
        }
      }
    };

    void connect();

    return () => {
      cancelled = true;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (es) {
        es.removeEventListener("snapshot", applyPayload);
        es.removeEventListener("update", applyPayload);
        es.close();
      }
    };
  }, [demoMode]);

  const headerProviders = rosterData?.providers || [];
  const availableProviderCount = headerProviders.filter((p) => p.available).length;

  const filteredRuns = selectedProjectId
    ? runs.filter((r) => r.project_id === selectedProjectId)
    : runs;
  const archivedOfficeRuns = filteredRuns.filter((r) => r.archived_from_office);
  const visibleRootIds = new Set(filteredRuns.map((r) => r.root_run_id));
  const filteredMessages = selectedProjectId
    ? messages.filter((m) => visibleRootIds.has(m.root_run_id))
    : messages;
  const filteredBoard = selectedProjectId
    ? boardEntries.filter((b) => visibleRootIds.has(b.root_run_id))
    : boardEntries;

  const activeRunningCount = filteredRuns.filter((r) => r.status === "running").length;

  const activeSelectedRun = selectedRun
    ? runs.find((r) => r.id === selectedRun.id) ?? selectedRun
    : null;

  const handleOpenRunById = useCallback(
    (runId: string) => {
      const found = runs.find((r) => r.id === runId);
      if (found) {
        setSelectedRun(found);
        return;
      }
      api
        .getRunDetail(runId)
        .then((res) => {
          if (res?.run) setSelectedRun(res.run);
        })
        .catch(() => {});
    },
    [runs],
  );

  const navItems: Array<{ id: MainTab; label: string; icon: typeof Building2 }> = [
    { id: "office", label: t("nav.office"), icon: Building2 },
    { id: "mission", label: t("nav.missions"), icon: Layers },
    { id: "costs", label: t("nav.costs"), icon: Coins },
    { id: "roster", label: t("nav.roster"), icon: Cpu },
    { id: "lessons", label: t("nav.lessons"), icon: BookOpen },
  ];

  const containerClass =
    activeTab === "mission"
      ? "mx-auto w-full max-w-[1920px] px-5 lg:px-8"
      : "mx-auto w-full max-w-[1680px] px-5 lg:px-8";

  return (
    <div className="relative min-h-screen bg-[var(--ui-bg)] text-[var(--ui-text)] transition-colors duration-200">
      {/* Subtle living studio background */}
      <div className="ambient-backdrop" aria-hidden="true">
        <div className="ambient-grid" />
        <div className="ambient-orb ambient-orb-1" />
        <div className="ambient-orb ambient-orb-2" />
        <div className="ambient-orb ambient-orb-3" />
      </div>

      {/* Foreground application shell */}
      <div className="relative z-10 flex min-h-screen flex-col">
        {/* Top Bar */}
        <header className="sticky top-0 z-30 border-b border-[var(--ui-border)] bg-[var(--ui-header)] backdrop-blur-xl">
          <div className={`${containerClass} flex flex-wrap items-center justify-between gap-3 py-3`}>
            {/* Brand + Live status */}
            <div className="flex items-center gap-3.5">
              <div className="flex items-center gap-2.5">
                <KadvoraLogo className="h-8 w-8" />
                <h1 className="font-display flex items-baseline gap-1.5 text-[1.0625rem] font-bold text-[var(--ui-text)]">
                  <span>Kadvora</span>
                  <span className="font-sans text-sm font-medium tracking-normal text-[var(--ui-text-muted)]">
                    Project Manager
                  </span>
                </h1>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                    sseConnected ? "tone-ok" : "tone-warn"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      sseConnected ? "bg-[var(--sem-ok-bar)]" : "bg-[var(--sem-warn-bar)]"
                    }`}
                  />
                  {demoMode
                    ? t("header.demoInteractive")
                    : sseConnected
                      ? t("header.live")
                      : t("header.reconnecting")}
                </span>
                {headerProviders.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setActiveTab("roster")}
                    title={t("header.providersTitle")}
                    className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-2.5 py-0.5 text-xs font-medium text-[var(--ui-text-secondary)] hover:border-[var(--ui-accent)] hover:text-[var(--ui-text)] transition"
                  >
                    <Cpu className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
                    {t("header.providersCount", {
                      available: availableProviderCount,
                      total: headerProviders.length,
                    })}
                  </button>
                )}
              </div>
            </div>

            {/* Global Controls */}
            <div className="flex flex-wrap items-center gap-2.5">
              <select
                value={selectedProjectId}
                onChange={(e) => setSelectedProjectId(e.target.value)}
                aria-label={t("header.filterByProject")}
                className="ui-input px-3 py-2 text-sm"
              >
                <option value="">{t("header.allProjectsCount", { count: projects.length })}</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>

              <div
                role="group"
                aria-label={t("header.languageSwitchLabel")}
                className="inline-flex items-center rounded-lg border border-[var(--ui-border-strong)] bg-[var(--ui-surface-2)] p-0.5 text-xs font-semibold"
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
                      className={`rounded-md px-2 py-1.5 leading-4 transition ${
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

              <button
                type="button"
                onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
                aria-label={theme === "dark" ? t("header.switchToLight") : t("header.switchToDark")}
                title={theme === "dark" ? t("header.switchToLight") : t("header.switchToDark")}
                className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm"
              >
                {theme === "dark" ? (
                  <>
                    <Sun className="h-4 w-4 text-[var(--sem-warn-text)]" />
                    <span className="hidden sm:inline">{t("header.themeLight")}</span>
                  </>
                ) : (
                  <>
                    <Moon className="h-4 w-4 text-[var(--ui-text-secondary)]" />
                    <span className="hidden sm:inline">{t("header.themeDark")}</span>
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => setTemplatesOpen(true)}
                className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm"
                title={t("header.templatesTitle")}
              >
                <Sparkles className="h-4 w-4 text-[var(--ui-accent-text)]" />
                {t("header.templates")}
              </button>

              <button
                type="button"
                onClick={() => {
                  setRelaunchSeed(null);
                  setHirePreset(null);
                  setDelegateOpen(true);
                }}
                className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm shadow-xs"
              >
                <Plus className="h-4 w-4" />
                {t("header.delegateTask")}
              </button>
            </div>
          </div>

          {/* Navigation tabs */}
          <nav aria-label={t("nav.ariaLabel")} className="border-t border-[var(--ui-border)]">
            <div className={`${containerClass} flex items-center gap-1.5 overflow-x-auto py-1.5`}>
              {navItems.map((item) => {
                const Icon = item.icon;
                const active = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setActiveTab(item.id)}
                    aria-current={active ? "page" : undefined}
                    className={`relative inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium whitespace-nowrap transition ${
                      active
                        ? "bg-[var(--ui-accent-bg)] text-[var(--ui-text)] font-semibold ring-1 ring-[var(--ui-accent-border)]"
                        : "text-[var(--ui-text-muted)] hover:bg-[var(--ui-surface-2)] hover:text-[var(--ui-text)]"
                    }`}
                  >
                    <Icon
                      className={`h-4 w-4 ${
                        active ? "text-[var(--ui-accent-text)]" : "text-[var(--ui-text-muted)]"
                      }`}
                    />
                    {item.label}
                    {item.id === "mission" && activeRunningCount > 0 && (
                      <span className="ml-0.5 rounded-full tone-accent px-2 py-0.5 text-xs font-semibold tabular-nums">
                        {activeRunningCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </nav>
        </header>

        {/* Main Content */}
        <main className={`${containerClass} flex-1 py-5`}>
          {launchNotice && (
            <div className="mb-4 flex items-center justify-between gap-3 rounded-xl tone-ok px-4 py-3 text-sm">
              <span>{launchNotice}</span>
              <button
                type="button"
                onClick={() => setLaunchNotice(null)}
                className="rounded-lg border border-current/25 px-3 py-1 text-xs font-semibold hover:bg-current/10 transition"
              >
                {t("common.close")}
              </button>
            </div>
          )}

          {activeTab === "office" && (
            <Office2D
              runs={filteredRuns}
              messages={filteredMessages}
              boardEntries={filteredBoard}
              kanbanColumns={kanbanColumns}
              projects={projects}
              providers={headerProviders}
              selectedProjectId={selectedProjectId}
              archivedCount={archivedOfficeRuns.length}
              onRestoreArchived={() => {
                Promise.all(archivedOfficeRuns.map((r) => api.archiveRun(r.id, false)))
                  .then(manualRefresh)
                  .catch(() => {});
              }}
              onSelectProject={setSelectedProjectId}
              onSelectRun={setSelectedRun}
              onOpenDelegate={() => {
                setRelaunchSeed(null);
                setHirePreset(null);
                setDelegateOpen(true);
              }}
              onHirePreset={(preset) => {
                setRelaunchSeed(null);
                setHirePreset(preset);
                setDelegateOpen(true);
              }}
              onNavigateTab={(tab) => setActiveTab(tab)}
              onRefresh={manualRefresh}
            />
          )}

          {activeTab === "mission" && (
            <MissionControl
              runs={filteredRuns}
              messages={filteredMessages}
              boardEntries={filteredBoard}
              kanbanColumns={kanbanColumns}
              projects={projects}
              selectedProjectId={selectedProjectId}
              onSelectRun={setSelectedRun}
              onOpenRunById={handleOpenRunById}
              onRelaunch={(run) => {
                setSelectedRun(null);
                setHirePreset(null);
                setRelaunchSeed(run);
                setDelegateOpen(true);
              }}
              onRefresh={manualRefresh}
            />
          )}

          {activeTab === "costs" && (
            <CostsView
              projectId={selectedProjectId || undefined}
              providers={headerProviders}
              refreshKey={refreshKey}
            />
          )}

          {activeTab === "roster" && (
            <RosterView rosterData={rosterData} onUpdated={loadRoster} />
          )}

          {activeTab === "lessons" && (
            <LessonsView
              projectId={selectedProjectId || undefined}
              refreshKey={refreshKey}
              onOpenRunById={handleOpenRunById}
            />
          )}
        </main>

        {/* Discreet footer bar */}
        <footer className="mt-6 border-t border-[var(--ui-border)] bg-[var(--ui-header)]/60">
          <div
            className={`${containerClass} flex flex-wrap items-center justify-between gap-2 py-3.5 text-xs text-[var(--ui-text-muted)]`}
          >
            <span className="inline-flex items-center gap-2">
              <KadvoraLogo className="h-4 w-4" />
              <span>
                <strong className="font-display font-bold text-[var(--ui-text-secondary)]">Kadvora</strong>{" "}
                Project Manager · {t("footer.tagline")}
              </span>
            </span>
            <span className="font-mono">pm start · pm stop · pm restart · pm server status</span>
          </div>
        </footer>
      </div>

      {/* Slide-over Inspector */}
      <RunInspectorDrawer
        run={activeSelectedRun}
        runs={filteredRuns}
        refreshKey={refreshKey}
        onClose={() => setSelectedRun(null)}
        onOpenRunById={handleOpenRunById}
        onRefresh={manualRefresh}
        onRelaunch={(run) => {
          setSelectedRun(null);
          setHirePreset(null);
          setRelaunchSeed(run);
          setDelegateOpen(true);
        }}
      />

      {/* Delegate / Re-launch / HR Hiring modal */}
      <DelegateModal
        open={delegateOpen}
        providers={headerProviders}
        projects={projects}
        selectedProjectId={selectedProjectId || undefined}
        seedRun={relaunchSeed}
        hirePreset={hirePreset}
        onClose={() => {
          setDelegateOpen(false);
          setHirePreset(null);
        }}
        onCreated={(notice) => {
          if (notice) setLaunchNotice(notice);
          manualRefresh();
        }}
      />

      {/* Reusable Team Pipeline Templates modal */}
      <TeamTemplatesModal
        open={templatesOpen}
        providers={headerProviders}
        projects={projects}
        selectedProjectId={selectedProjectId || undefined}
        onClose={() => setTemplatesOpen(false)}
        onLaunched={(notice) => {
          setLaunchNotice(notice);
          manualRefresh();
        }}
      />
    </div>
  );
}
