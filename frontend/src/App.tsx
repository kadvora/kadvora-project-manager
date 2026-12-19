import { useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  Building2,
  Coins,
  Cpu,
  Layers,
  Plus,
  Settings,
  Sparkles,
} from "lucide-react";
import { api, isDemoMode } from "./api";
import { subscribeDemoUpdates } from "./demoBackend";
import { useI18n } from "./i18n";
import type { DayMode } from "./officeData";
import { CostsView } from "./components/CostsView";
import { DelegateModal, type HirePreset } from "./components/DelegateModal";
import { clearQuickBarDraft } from "./components/DirectorQuickBar";
import { KadvoraLogo } from "./components/KadvoraLogo";
import { LessonsView } from "./components/LessonsView";
import { MissionControl } from "./components/MissionControl";
import { Office2D } from "./components/Office2D";
import { ProjectSelectorDropdown } from "./components/ProjectSelectorDropdown";
import { RosterView } from "./components/RosterView";
import { RunInspectorDrawer, type DrawerTab } from "./components/RunInspectorDrawer";
import { SettingsModal, type SettingsTab } from "./components/SettingsModal";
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

function getInitialDayMode(): DayMode {
  try {
    const saved = localStorage.getItem("kadvora-office-daymode");
    if (saved === "auto" || saved === "dawn" || saved === "day" || saved === "dusk" || saved === "night") {
      return saved;
    }
  } catch {
    // ignore storage errors
  }
  return "auto";
}

export default function App() {
  const { t } = useI18n();
  const demoMode = isDemoMode();
  const [theme, setTheme] = useState<UiTheme>(getInitialTheme);
  const [dayMode, setDayMode] = useState<DayMode>(getInitialDayMode);
  const [activeTab, setActiveTab] = useState<MainTab>("office");
  const [selectedProjectId, setSelectedProjectId] = useState<string>(() => (demoMode ? "prj_acme" : ""));

  const [historyOffset, setHistoryOffset] = useState(0);
  const selectProject = (id: string) => {
    setSelectedProjectId(id);
    setHistoryOffset(0);
  };
  const [rosterData, setRosterData] = useState<RosterResponse | null>(null);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [boardEntries, setBoardEntries] = useState<BoardEntry[]>([]);
  const [kanbanColumns, setKanbanColumns] = useState<KanbanColumnRecord[]>([]);
  const [launchNotice, setLaunchNotice] = useState<string | null>(null);
  const [sseConnected, setSseConnected] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const lastRevisionRef = useRef(0);
  const lastEpochRef = useRef("");
  const sseConnectedRef = useRef(false);

  const [selectedRun, setSelectedRun] = useState<RunRecord | null>(null);
  const [inspectorInitialTab, setInspectorInitialTab] = useState<DrawerTab>("stream");
  const [inspectorTabKey, setInspectorTabKey] = useState(0);
  const [delegateOpen, setDelegateOpen] = useState(false);

  const handleSelectRun = useCallback((run: RunRecord) => {
    setInspectorInitialTab("stream");
    setSelectedRun(run);
  }, []);

  const handleInspectDiff = useCallback((run: RunRecord) => {
    setInspectorInitialTab("diff");
    setInspectorTabKey((k) => k + 1);
    setSelectedRun(run);
  }, []);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("projects");
  const [relaunchSeed, setRelaunchSeed] = useState<RunRecord | null>(null);
  const [hirePreset, setHirePreset] = useState<HirePreset | null>(null);

  const openSettings = useCallback((initialTab: SettingsTab = "projects") => {
    setSettingsTab(initialTab);
    setSettingsOpen(true);
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("kadvora-pm-theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  useEffect(() => {
    try {
      localStorage.setItem("kadvora-office-daymode", dayMode);
    } catch {
      // ignore storage errors
    }
  }, [dayMode]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === ",") {
        e.preventDefault();
        setSettingsOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const loadRoster = useCallback(() => {
    api
      .getRoster()
      .then(setRosterData)
      .catch(() => {});
  }, []);

  const manualRefresh = useCallback(() => {
    loadRoster();
    // When SSE is connected, avoid triggering 5 parallel HTTP GETs that can race out-of-order;
    // SSE pushes authoritative snapshots within 0.5s while refreshKey nudges the open Inspector.
    if (!sseConnectedRef.current) {
      const reqRev = lastRevisionRef.current;
      const reqEpoch = lastEpochRef.current;
      const isStaleFallback = () =>
        sseConnectedRef.current ||
        lastEpochRef.current !== reqEpoch ||
        lastRevisionRef.current > reqRev;

      api
        .getProjects()
        .then((list) => {
          if (!isStaleFallback()) setProjects(list);
        })
        .catch(() => {});
      api
        .getRunsWithRevision(selectedProjectId || undefined, historyOffset)
        .then(({ runs: fetchedRuns, revision, epoch }) => {
          if (isStaleFallback()) return;
          const epochChanged = Boolean(epoch && lastEpochRef.current && epoch !== lastEpochRef.current);
          if (!epochChanged && revision > 0 && revision < lastRevisionRef.current) return;
          if (epoch) lastEpochRef.current = epoch;
          if (revision > 0) lastRevisionRef.current = revision;
          setRuns(fetchedRuns);
        })
        .catch(() => {});
      api
        .getBoard()
        .then((list) => {
          if (!isStaleFallback()) setBoardEntries(list);
        })
        .catch(() => {});
      api
        .getKanbanColumns()
        .then((list) => {
          if (!isStaleFallback()) setKanbanColumns(list);
        })
        .catch(() => {});
    }
    setRefreshKey((k) => k + 1);
  }, [loadRoster, selectedProjectId, historyOffset]);

  useEffect(() => {
    loadRoster();
  }, [loadRoster]);

  // Single root-level authenticated SSE stream (or reactive in-memory demo sandbox when VITE_DEMO_MODE=true)
  useEffect(() => {
    if (demoMode) {
      sseConnectedRef.current = true;
      setSseConnected(true);
      return subscribeDemoUpdates((data) => {
        const epochChanged = Boolean(
          data.db_epoch && lastEpochRef.current && data.db_epoch !== lastEpochRef.current,
        );
        if (!epochChanged && typeof data.revision === "number" && data.revision < lastRevisionRef.current) {
          return;
        }
        if (data.db_epoch) lastEpochRef.current = data.db_epoch;
        if (typeof data.revision === "number") lastRevisionRef.current = data.revision;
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

    const applyPayload = (evt: MessageEvent, isSnapshot: boolean) => {
      try {
        const data = JSON.parse(evt.data);
        const rev = typeof data.revision === "number" ? data.revision : null;
        const epoch = typeof data.db_epoch === "string" ? data.db_epoch : "";
        const epochChanged = Boolean(epoch && lastEpochRef.current && epoch !== lastEpochRef.current);
        // Always accept authoritative `snapshot` (handles DB reset/recreation cleanly); guard monotonic order on `update`
        if (!isSnapshot && !epochChanged && rev !== null && rev < lastRevisionRef.current) {
          return;
        }
        if (epoch) lastEpochRef.current = epoch;
        if (rev !== null) lastRevisionRef.current = rev;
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

    const onSnapshot = (evt: MessageEvent) => applyPayload(evt, true);
    const onUpdate = (evt: MessageEvent) => applyPayload(evt, false);

    const connect = async () => {
      if (cancelled) return;
      try {
        const { ticket } = await api.getSseTicket();
        if (cancelled) return;
        const params = new URLSearchParams({ ticket, offset: String(historyOffset) });
        if (selectedProjectId) params.set("history_project", selectedProjectId);
        const stream = new EventSource("/api/events/stream?" + params);
        es = stream;
        stream.onopen = () => {
          if (!cancelled) {
            sseConnectedRef.current = true;
            setSseConnected(true);
          }
        };
        stream.onerror = () => {
          if (cancelled) return;
          sseConnectedRef.current = false;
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
        stream.addEventListener("snapshot", onSnapshot);
        stream.addEventListener("update", onUpdate);
      } catch {
        if (cancelled) return;
        sseConnectedRef.current = false;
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
      sseConnectedRef.current = false;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (es) {
        es.removeEventListener("snapshot", onSnapshot);
        es.removeEventListener("update", onUpdate);
        es.close();
      }
    };
  }, [demoMode, selectedProjectId, historyOffset]);

  const headerProviders = rosterData?.providers || [];
  const availableProviderCount = headerProviders.filter((p) => p.available).length;

  const needsProvider = rosterData !== null && availableProviderCount === 0;
  const historyTotal = projects.reduce((total, project) =>
    !selectedProjectId || project.id === selectedProjectId ? total + (project.total_runs ?? 0) : total, 0);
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

  const activeRunningCount = filteredRuns.filter(
    (r) => r.status === "running" || r.status === "starting",
  ).length;

  const activeSelectedRun = selectedRun
    ? runs.find((r) => r.id === selectedRun.id) ?? selectedRun
    : null;

  const runsRef = useRef<RunRecord[]>(runs);
  runsRef.current = runs;
  const openRunSeqRef = useRef<number>(0);
  const selectedRunRef = useRef<RunRecord | null>(selectedRun);
  selectedRunRef.current = selectedRun;

  const handleOpenRunById = useCallback((runId: string) => {
    const seq = ++openRunSeqRef.current;
    const found = runsRef.current.find((r) => r.id === runId);
    if (found) {
      setSelectedRun(found);
      return;
    }
    const wasOpen = Boolean(selectedRunRef.current);
    api
      .getRunDetail(runId)
      .then((res) => {
        if (openRunSeqRef.current !== seq) return;
        if (wasOpen && !selectedRunRef.current) return;
        if (res?.run) setSelectedRun(res.run);
      })
      .catch(() => {});
  }, []);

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
            <div className="flex min-w-0 flex-wrap items-center gap-2 sm:gap-3.5">
              <div className="flex items-center gap-2.5">
                <KadvoraLogo className="h-8 w-8" />
                <h1 className="font-display flex items-baseline gap-1.5 text-[1.0625rem] font-bold text-[var(--ui-text)]">
                  <span>Kadvora</span>
                  <span className="hidden sm:inline font-sans text-sm font-medium tracking-normal text-[var(--ui-text-muted)]">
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
                {rosterData && (
                  <button
                    type="button"
                    onClick={() => setActiveTab("roster")}
                    title={t("header.providersTitle")}
                    className="inline-flex items-center gap-1.5 rounded-full border border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-2.5 py-0.5 text-xs font-medium text-[var(--ui-text-secondary)] hover:border-[var(--ui-accent)] hover:text-[var(--ui-text)] transition"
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

            {/* Global Controls (clean 4-control bar: Project, Templates, Delegate, Settings) */}
            <div className="flex min-w-0 flex-wrap items-center gap-2.5">
              <ProjectSelectorDropdown
                projects={projects}
                runs={runs}
                value={selectedProjectId}
                onChange={selectProject}
                onCustomizeProjects={() => openSettings("projects")}
              />

              <button
                type="button"
                onClick={() => setTemplatesOpen(true)}
                className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 sm:px-3.5 py-2.5 sm:py-2 text-sm cursor-pointer"
                aria-label={t("header.templates")}
                title={t("header.templatesTitle")}
              >
                <Sparkles className="h-4 w-4 text-[var(--ui-accent-text)]" />
                <span className="hidden sm:inline">{t("header.templates")}</span>
              </button>

              {!needsProvider && (
                <button
                  type="button"
                  onClick={() => {
                    setRelaunchSeed(null);
                    setHirePreset(null);
                    setDelegateOpen(true);
                  }}
                  className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm shadow-xs cursor-pointer"
                >
                  <Plus className="h-4 w-4" />
                  {t("header.delegateTask")}
                </button>
              )}

              <button
                type="button"
                onClick={() => openSettings("projects")}
                aria-label={t("header.settingsAria")}
                title={t("header.settingsTitle")}
                className="ui-btn-secondary group inline-flex h-9.5 w-9.5 items-center justify-center rounded-lg cursor-pointer"
              >
                <Settings className="h-4 w-4 text-[var(--ui-text-secondary)] transition-transform duration-300 group-hover:rotate-45 group-hover:text-[var(--ui-accent-text)]" />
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
              allRuns={runs}
              messages={filteredMessages}
              boardEntries={filteredBoard}
              kanbanColumns={kanbanColumns}
              projects={projects}
              providers={headerProviders}
              selectedProjectId={selectedProjectId}
              selectedRunId={activeSelectedRun?.id ?? null}
              archivedCount={archivedOfficeRuns.length}
              dayMode={dayMode}
              onChangeDayMode={setDayMode}
              onRestoreArchived={() => {
                Promise.all(archivedOfficeRuns.map((r) => api.archiveRun(r.id, false)))
                  .then(manualRefresh)
                  .catch(() => {});
              }}
              onSelectProject={selectProject}
              onSelectRun={handleSelectRun}
              onInspectDiff={handleInspectDiff}
              onOpenRunById={handleOpenRunById}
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
              allRuns={runs}
              messages={filteredMessages}
              boardEntries={filteredBoard}
              kanbanColumns={kanbanColumns}
              projects={projects}
              providers={headerProviders}
              selectedProjectId={selectedProjectId}
              onSelectRun={handleSelectRun}
              onInspectDiff={handleInspectDiff}
              onOpenRunById={handleOpenRunById}
              onHirePreset={(preset) => {
                setRelaunchSeed(null);
                setHirePreset(preset);
                setDelegateOpen(true);
              }}
              onResume={(run) => {
                setInspectorInitialTab("resume");
                setInspectorTabKey(k => k + 1);
                setSelectedRun(run);
              }}
              onRelaunch={(run) => {
                setSelectedRun(null);
                setHirePreset(null);
                setRelaunchSeed(run);
                setDelegateOpen(true);
              }}
              onRefresh={manualRefresh}
            />
          )}

          {(activeTab === "office" || activeTab === "mission") && (historyTotal > 100 || historyOffset > 0) && (
            <nav className="mt-4 flex flex-wrap items-center justify-end gap-3 text-xs" aria-label={t("history.label")}>
              <span className="text-[var(--ui-text-muted)]">
                {t("history.pinned", { page: historyOffset / 100 + 1, total: Math.ceil(historyTotal / 100) })}
              </span>
              <button type="button" className="ui-btn-secondary rounded-lg px-3 py-2"
                disabled={!historyOffset} onClick={() => setHistoryOffset(Math.max(0, historyOffset - 100))}>
                {t("lessons.prevPage")}
              </button>
              <button type="button" className="ui-btn-secondary rounded-lg px-3 py-2"
                disabled={historyOffset + 100 >= historyTotal} onClick={() => setHistoryOffset(historyOffset + 100)}>
                {t("lessons.nextPage")}
              </button>
            </nav>
          )}

          {activeTab === "costs" && (
            <CostsView
              projectId={selectedProjectId || undefined}
              providers={headerProviders}
              refreshKey={refreshKey}
            />
          )}

          {/* Keep unsaved provider edits in memory across main tab changes. */}
          <div hidden={activeTab !== "roster"}>
            <RosterView rosterData={rosterData} onUpdated={loadRoster} />
          </div>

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
        initialTab={inspectorInitialTab}
        initialTabKey={inspectorTabKey}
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
          if (hirePreset?.fromQuickBar) {
            clearQuickBarDraft();
          }
          if (notice) setLaunchNotice(notice);
          manualRefresh();
        }}
      />

      {/* Reusable Team Pipeline Templates modal */}
      <TeamTemplatesModal
        guardrails={rosterData?.guardrails}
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

      {/* Global Settings modal (Projects identity/policy, Guardrails, Appearance & System) */}
      <SettingsModal
        open={settingsOpen}
        initialTab={settingsTab}
        projects={projects}
        selectedProjectId={selectedProjectId}
        rosterData={rosterData}
        theme={theme}
        onChangeTheme={setTheme}
        dayMode={dayMode}
        onChangeDayMode={setDayMode}
        onProjectsUpdated={(saved) => {
          setProjects((list) => list.map((p) => p.id === saved.id ? { ...p, ...saved } : p));
          manualRefresh();
        }}
        onRosterUpdated={loadRoster}
        onClose={() => setSettingsOpen(false)}
      />
    </div>
  );
}
