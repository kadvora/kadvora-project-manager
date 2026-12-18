import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BookOpen,
  Coffee,
  Coins,
  FlaskConical,
  GitMerge,
  KanbanSquare,
  MessageSquare,
  Moon,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Sun,
  Sunrise,
  Sunset,
  UserPlus,
  Zap,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import {
  assignDistinctAppearances,
  formatModelName,
  formatProviderShortLabel,
  formatRoleName,
  formatRunDuration,
  formatUsageSummaryLine,
  getAgentAppearance,
  getProviderTheme,
  resolveDayPhase,
  type DayMode,
} from "../officeData";
import {
  DIRECTOR_SLOT,
  NAMEPLATE_MAX_W,
  OFFICE_H as H,
  OFFICE_W as W,
  buildWalkPath,
  createEmptySeatMemory,
  getPendingMergeRuns,
  planOfficeFloor,
  type Point,
  type StickySeatMemory,
  type ZoneId,
} from "../officeLayout";
import type {
  AgentMessage,
  BoardEntry,
  KanbanColumnRecord,
  ProjectRecord,
  ProviderStatus,
  RunRecord,
} from "../types";
import type { HirePreset } from "./DelegateModal";
import { DirectorQuickBar } from "./DirectorQuickBar";
import { OfficeCat, OfficeRoomHotspots, PixelChibi, PixelOfficeBackdrop } from "./OfficePixelArt";
import { OfficePopupModal, type OfficeHotspotKind } from "./OfficePopupModal";
import { ProjectIcon } from "./ProjectIcon";
import { StyledSelect } from "./StyledSelect";

interface Office2DProps {
  runs: RunRecord[];
  allRuns?: RunRecord[];
  messages: AgentMessage[];
  boardEntries: BoardEntry[];
  kanbanColumns: KanbanColumnRecord[];
  projects: ProjectRecord[];
  providers: ProviderStatus[];
  selectedProjectId: string;
  selectedRunId?: string | null;
  archivedCount: number;
  dayMode?: DayMode;
  onChangeDayMode?: (mode: DayMode) => void;
  onRestoreArchived: () => void;
  onSelectProject: (projectId: string) => void;
  onSelectRun: (run: RunRecord) => void;
  onInspectDiff?: (run: RunRecord) => void;
  onOpenRunById?: (runId: string) => void;
  onOpenDelegate: () => void;
  onHirePreset: (preset: HirePreset) => void;
  onNavigateTab: (tab: "mission" | "costs" | "lessons" | "roster") => void;
  onRefresh?: () => void;
}

interface MotionState {
  x: number;
  y: number;
  zone: ZoneId;
  path: Point[];
  walking: boolean;
  facing: "left" | "right";
  stepPhase: number;
}

export function Office2D({
  runs,
  allRuns,
  messages,
  boardEntries,
  kanbanColumns,
  projects,
  providers,
  selectedProjectId,
  selectedRunId = null,
  archivedCount,
  dayMode: controlledDayMode,
  onChangeDayMode,
  onRestoreArchived,
  onSelectProject,
  onSelectRun,
  onInspectDiff,
  onOpenRunById,
  onOpenDelegate,
  onHirePreset,
  onNavigateTab,
  onRefresh,
}: Office2DProps) {
  const { lang, t } = useI18n();
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [hoveredHotspot, setHoveredHotspot] = useState<OfficeHotspotKind>(null);
  const [activeHotspot, setActiveHotspot] = useState<OfficeHotspotKind>(null);

  const handleEnterHotspot = useCallback((kind: Exclude<OfficeHotspotKind, null>) => {
    setHoveredHotspot(kind);
  }, []);

  const handleLeaveHotspot = useCallback((kind: Exclude<OfficeHotspotKind, null>) => {
    setHoveredHotspot((prev) => (prev === kind ? null : prev));
  }, []);

  const handleClickHotspot = useCallback((kind: Exclude<OfficeHotspotKind, null>) => {
    setActiveHotspot(kind);
  }, []);
  const [savingAutonomy, setSavingAutonomy] = useState(false);
  const [clockNow, setClockNow] = useState(() => Date.now());
  const [internalDayMode, setInternalDayMode] = useState<DayMode>(() => {
    try {
      const saved = window.localStorage.getItem("kadvora-office-daymode");
      if (saved === "auto" || saved === "dawn" || saved === "day" || saved === "dusk" || saved === "night") {
        return saved;
      }
    } catch {
      // ignore storage restrictions
    }
    return "auto";
  });
  const dayMode = controlledDayMode ?? internalDayMode;

  const clockDate = useMemo(() => new Date(clockNow), [clockNow]);
  const dayPhase = useMemo(() => resolveDayPhase(dayMode, clockDate), [dayMode, clockDate]);

  function cycleDayMode() {
    const order: DayMode[] = ["auto", "day", "dusk", "night", "dawn"];
    const next = order[(order.indexOf(dayMode) + 1) % order.length];
    if (onChangeDayMode) {
      onChangeDayMode(next);
    } else {
      setInternalDayMode(next);
      try {
        window.localStorage.setItem("kadvora-office-daymode", next);
      } catch {
        // ignore storage restrictions
      }
    }
  }

  const activeProjectId = selectedProjectId || projects[0]?.id || "";
  const activeProjectObj = projects.find((p) => p.id === activeProjectId) || null;

  // Sticky seat memory so an agent NEVER hops between desks/chairs while working in the same room
  const stickySeatsRef = useRef<StickySeatMemory>(createEmptySeatMemory(""));

  const {
    targetActors,
    cardRuns,
    occupiedDeskKey,
    hasDelegatedDirector,
    extraDirectorRunsCount,
    extraSecurityRunsCount,
    extraQaRunsCount,
    infraActive,
    hiddenLoungeCount,
    hiddenActiveCount,
    activeRunningCount,
  } = useMemo(() => {
    const officeKey = activeProjectId || "all";
    if (stickySeatsRef.current.officeKey !== officeKey) {
      stickySeatsRef.current = createEmptySeatMemory(officeKey);
    }

    const plan = planOfficeFloor(runs, messages, stickySeatsRef.current);
    return {
      targetActors: plan.targetActors,
      cardRuns: plan.cardRuns,
      occupiedDeskKey: plan.occupiedDeskIndices.join(","),
      hasDelegatedDirector: plan.hasActiveDirectorRun,
      extraDirectorRunsCount: plan.extraDirectorRunsCount,
      extraSecurityRunsCount: plan.extraSecurityRunsCount,
      extraQaRunsCount: plan.extraQaRunsCount,
      infraActive: plan.infraActive,
      hiddenLoungeCount: plan.hiddenLoungeCount,
      hiddenActiveCount: plan.hiddenActiveCount,
      activeRunningCount: plan.activeRunningCount,
    };
  }, [runs, messages, activeProjectId]);

  // Stable Set identity so React.memo(PixelOfficeBackdrop) never re-renders unless occupied desks change
  const occupiedDesks = useMemo(
    () =>
      new Set<number>(
        occupiedDeskKey
          ? occupiedDeskKey.split(",").map((s) => Number(s))
          : [],
      ),
    [occupiedDeskKey],
  );

  // Resident Director presence: show your active main orchestrator (agy/codex/claude/opencode)
  // seated in Despacho Director whenever no delegated worker occupies DIRECTOR_SLOT
  const residentDirector = useMemo(() => {
    if (hasDelegatedDirector) return null;
    const preferredOrder = ["agy", "codex", "claude", "opencode"];
    let chosenProvider =
      providers.find((p) => p.kind === "cli" && p.available && p.id === "agy") ||
      preferredOrder
        .map((id) => providers.find((p) => p.id === id && p.available))
        .find(Boolean) ||
      providers.find((p) => p.available);

    // If recent runs show an explicit caller (e.g., Codex or Claude), reflect that orchestrator
    const recentCaller = runs[0]?.caller_label?.toLowerCase() || "";
    if (recentCaller) {
      for (const pid of preferredOrder) {
        if (recentCaller.includes(pid)) {
          const match = providers.find((p) => p.id === pid);
          if (match) {
            chosenProvider = match;
            break;
          }
        }
      }
    }

    const providerId = chosenProvider?.id || "agy";
    const modelId = chosenProvider?.default_model || "gemini-4-neon-high";
    const modelLabel = formatModelName(modelId, providerId);
    const activeWorkers = targetActors.filter(
      (a) => a.status === "running" || a.status === "starting" || a.status === "meeting",
    ).length;

    return {
      id: "__resident_director__",
      provider: providerId,
      modelLabel,
      coordinating: activeWorkers > 0,
      activeWorkers,
    };
  }, [hasDelegatedDirector, providers, runs, targetActors]);

  // Collision-free deterministic appearances across all visible characters in the office
  // so no two on-screen agents share hair style, top color, or non-none accessory,
  // and looks stay rock-solid while walking between rooms.
  const appearanceMap = useMemo(() => {
    const items: Array<{
      id: string;
      roleName?: string | null;
      provider?: string | null;
      model?: string | null;
    }> = [];
    if (residentDirector) {
      items.push({
        id: residentDirector.id,
        roleName: "director",
        provider: residentDirector.provider,
        model: residentDirector.modelLabel,
      });
    }
    for (const actor of targetActors) {
      items.push({
        id: actor.id,
        roleName: actor.run.role_name,
        provider: actor.provider,
        model: actor.run.model,
      });
    }
    return assignDistinctAppearances(items);
  }, [residentDirector, targetActors]);

  const motionRef = useRef<Record<string, MotionState>>({});
  const [renderedPos, setRenderedPos] = useState<Record<string, MotionState>>({});
  const rafIdRef = useRef<number>(0);

  const ensureMotionLoop = useMemo(
    () => () => {
      if (rafIdRef.current) return;
      let lastTs = performance.now();

      const tick = (now: number) => {
        const dt = Math.min(0.05, (now - lastTs) / 1000);
        lastTs = now;
        const map = motionRef.current;
        let changed = false;
        let anyRemaining = false;
        const speed = 260;

        for (const state of Object.values(map)) {
          if (state.path.length === 0) {
            if (state.walking) {
              state.walking = false;
              changed = true;
            }
            continue;
          }
          changed = true;
          state.walking = true;
          state.stepPhase += dt * 9;
          let remaining = speed * dt;

          while (remaining > 0 && state.path.length > 0) {
            const next = state.path[0];
            const dx = next.x - state.x;
            const dy = next.y - state.y;
            const dist = Math.hypot(dx, dy);
            if (Math.abs(dx) > 1) {
              state.facing = dx < 0 ? "left" : "right";
            }
            if (dist <= remaining) {
              state.x = next.x;
              state.y = next.y;
              state.path.shift();
              remaining -= dist;
            } else {
              state.x += (dx / dist) * remaining;
              state.y += (dy / dist) * remaining;
              remaining = 0;
            }
          }
          if (state.path.length === 0) {
            state.walking = false;
          } else {
            anyRemaining = true;
          }
        }

        if (changed) {
          setRenderedPos(
            Object.fromEntries(Object.entries(map).map(([k, v]) => [k, { ...v }])),
          );
        }

        if (anyRemaining) {
          rafIdRef.current = requestAnimationFrame(tick);
        } else {
          rafIdRef.current = 0;
        }
      };

      rafIdRef.current = requestAnimationFrame(tick);
    },
    [],
  );

  useEffect(() => {
    const map = motionRef.current;
    const activeIds = new Set(targetActors.map((a) => a.id));
    let dirty = false;
    let hasPathToWalk = false;

    for (const id of Object.keys(map)) {
      if (!activeIds.has(id)) {
        delete map[id];
        dirty = true;
      }
    }

    for (const actor of targetActors) {
      const existing = map[actor.id];
      if (!existing) {
        map[actor.id] = {
          x: actor.target.x,
          y: actor.target.y,
          zone: actor.zone,
          path: [],
          walking: false,
          facing: "right",
          stepPhase: 0,
        };
        dirty = true;
      } else {
        const currentDest =
          existing.path.length > 0
            ? existing.path[existing.path.length - 1]
            : { x: existing.x, y: existing.y };
        if (Math.hypot(currentDest.x - actor.target.x, currentDest.y - actor.target.y) > 4) {
          existing.path = buildWalkPath(
            { x: existing.x, y: existing.y },
            existing.zone,
            actor.target,
            actor.zone,
          );
          existing.zone = actor.zone;
          existing.walking = existing.path.length > 0;
          dirty = true;
        }
        if (existing.path.length > 0) hasPathToWalk = true;
      }
    }
    if (dirty) {
      setRenderedPos(Object.fromEntries(Object.entries(map).map(([k, v]) => [k, { ...v }])));
    }
    if (hasPathToWalk) {
      ensureMotionLoop();
    }
  }, [targetActors, ensureMotionLoop]);

  useEffect(() => {
    return () => {
      if (rafIdRef.current) {
        cancelAnimationFrame(rafIdRef.current);
        rafIdRef.current = 0;
      }
    };
  }, []);

  const activeCount = activeRunningCount;
  const pendingMergeRuns = useMemo(() => getPendingMergeRuns(runs), [runs]);

  useEffect(() => {
    setClockNow(Date.now());
    const intervalMs = activeCount > 0 ? 5000 : 30_000;
    const timer = window.setInterval(() => setClockNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [activeCount]);
  const meetingCount = targetActors.filter((a) => a.zone === "meeting").length;
  const securityActive = targetActors.some(
    (a) => a.zone === "security" && (a.status === "running" || a.status === "starting"),
  );
  const qaActive = targetActors.some(
    (a) => a.zone === "qa" && (a.status === "running" || a.status === "starting"),
  );

  async function handleChangeAutonomy(nextProfile: string) {
    if (!activeProjectObj) return;
    setSavingAutonomy(true);
    try {
      await api.updateProjectAutonomy(activeProjectObj.id, nextProfile);
      onRefresh?.();
    } catch {
      // ignore transient network errors
    } finally {
      setSavingAutonomy(false);
    }
  }
  const activeOfficeLabel = selectedProjectId
    ? projects.find((p) => p.id === selectedProjectId)?.name || t("office.projectOfficeFallback")
    : projects.length > 1
      ? t("office.allProjects")
      : projects[0]?.name || t("office.mainHq");

  const dayPhaseLabel =
    dayPhase === "day"
      ? t("office.phase.day")
      : dayPhase === "dawn"
        ? t("office.phase.dawn")
        : dayPhase === "dusk"
          ? t("office.phase.dusk")
          : t("office.phase.night");

  return (
    <div className="space-y-4">
      {/* Compact single-row Office Floor Switcher */}
      <div className="ui-card flex flex-wrap items-center justify-between gap-3 rounded-2xl px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-[var(--ui-text-muted)] mr-1">
            {t("office.label")}
          </span>
          {projects.length > 0 ? (
            <>
              {projects.map((p) => {
                const isSelected = selectedProjectId === p.id;
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => onSelectProject(p.id)}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                      isSelected
                        ? "ui-pill-active"
                        : "border border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-secondary)] hover:border-[var(--ui-accent)] hover:text-[var(--ui-text)]"
                    }`}
                  >
                    <ProjectIcon project={p} size="xs" inheritColor={isSelected} />
                    {p.name}
                    {typeof p.total_runs === "number" && (
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-xs tabular-nums ${
                          isSelected
                            ? "bg-current/15"
                            : "bg-[var(--ui-inset)] text-[var(--ui-text-muted)]"
                        }`}
                      >
                        {p.total_runs}
                      </span>
                    )}
                  </button>
                );
              })}
              <button
                type="button"
                onClick={() => onSelectProject("")}
                className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                  !selectedProjectId
                    ? "ui-pill-active"
                    : "border border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                }`}
              >
                {t("common.all")}
              </button>
            </>
          ) : (
            <span className="text-sm font-semibold text-[var(--ui-text)]">{activeOfficeLabel}</span>
          )}
          <span className="hidden xl:inline text-xs text-[var(--ui-text-muted)] sm:border-l sm:border-[var(--ui-border)] sm:pl-3">
            {t("office.clickHint")}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={cycleDayMode}
            title={t("office.dayCycleTitle")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-2.5 py-1 text-xs font-medium text-[var(--ui-text-secondary)] hover:border-[var(--ui-accent)] hover:text-[var(--ui-text)] transition"
          >
            {dayPhase === "day" ? (
              <Sun className="h-3.5 w-3.5 text-amber-400 shrink-0" />
            ) : dayPhase === "dawn" ? (
              <Sunrise className="h-3.5 w-3.5 text-rose-400 shrink-0" />
            ) : dayPhase === "dusk" ? (
              <Sunset className="h-3.5 w-3.5 text-orange-400 shrink-0" />
            ) : (
              <Moon className="h-3.5 w-3.5 text-sky-300 shrink-0" />
            )}
            <span>
              {dayMode === "auto"
                ? t("office.phase.auto", { phase: dayPhaseLabel })
                : dayPhaseLabel}
            </span>
          </button>
          {activeProjectObj && (
            <label
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-2.5 py-1 text-xs text-[var(--ui-text-secondary)]"
              title={t("office.autonomyTitle")}
            >
              <ShieldCheck className="h-3.5 w-3.5 text-[var(--sem-ok-text)] shrink-0" />
              <span className="hidden sm:inline font-medium">{t("office.autonomyLabel")}</span>
              <StyledSelect
                aria-label={t("office.autonomyAria")}
                disabled={savingAutonomy}
                value={activeProjectObj.autonomy_profile || "project_autonomous"}
                onChange={(v) => handleChangeAutonomy(v)}
                variant="ghost" size="sm"
              >
                <option value="supervised">
                  {t("office.autonomy.supervised")}
                </option>
                <option value="project_autonomous">
                  {t("office.autonomy.projectAutonomous")}
                </option>
                <option value="full_auto">
                  {t("office.autonomy.fullAuto")}
                </option>
              </StyledSelect>
            </label>
          )}
          <span className="inline-flex items-center gap-1.5 rounded-full tone-ok px-3 py-1 text-xs font-semibold tabular-nums">
            <span className="h-2 w-2 rounded-full bg-[var(--sem-ok-bar)] animate-pulse" />
            {t("office.activeCount", { count: activeCount })}
          </span>
          {pendingMergeRuns.length > 0 && (
            <button
              type="button"
              onClick={() => setActiveHotspot("qa")}
              title={t("office.pendingMergeTitle")}
              className="inline-flex items-center gap-1.5 rounded-full tone-warn px-3 py-1 text-xs font-semibold tabular-nums hover:opacity-90 transition cursor-pointer"
            >
              <GitMerge className="h-3.5 w-3.5 shrink-0" />
              {t("office.pendingMergeCount", { count: pendingMergeRuns.length })}
            </button>
          )}
          {meetingCount > 0 && (
            <button
              type="button"
              onClick={() => setActiveHotspot("contracts")}
              className="inline-flex items-center gap-1.5 rounded-full tone-accent px-3 py-1 text-xs font-semibold tabular-nums hover:opacity-90 transition"
              title={t("office.meetingChipTitle")}
            >
              <MessageSquare className="h-3.5 w-3.5" />
              {t("office.meetingCount", { count: meetingCount })}
            </button>
          )}
          {archivedCount > 0 && (
            <button
              type="button"
              onClick={onRestoreArchived}
              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              {t("office.restoreArchived", { count: archivedCount })}
            </button>
          )}
        </div>
      </div>

      {/* Main Widescreen 6-Room Office Stage */}
      <div className="overflow-x-auto pb-1">
        <div className="relative mx-auto min-w-[860px] max-w-[1540px]">
          <div className="office-stage-frame overflow-hidden rounded-2xl bg-[#0b0e14]">
            <svg
              viewBox={`0 0 ${W} ${H}`}
              className="block h-auto w-full pixel-art"
              role="img"
              aria-label={t("office.stageAria")}
            >
              <PixelOfficeBackdrop
                meetingActive={meetingCount > 0}
                securityActive={securityActive}
                qaActive={qaActive}
                infraActive={infraActive}
                dayPhase={dayPhase}
                clockHours={clockDate.getHours()}
                clockMinutes={clockDate.getMinutes()}
                occupiedDeskIndices={occupiedDesks}
              />

              <OfficeRoomHotspots
                hoveredHotspot={hoveredHotspot}
                onHoverHotspot={handleEnterHotspot}
                onLeaveHotspot={handleLeaveHotspot}
                onClickHotspot={handleClickHotspot}
              />

              {/* Resident live Director (your active orchestrator chat) seated in Despacho Director */}
              {residentDirector && (
                <g
                  transform={`translate(${DIRECTOR_SLOT.x}, ${DIRECTOR_SLOT.y})`}
                  className="cursor-pointer"
                  onMouseEnter={() => setHoveredId(residentDirector.id)}
                  onMouseLeave={() =>
                    setHoveredId((prev) => (prev === residentDirector.id ? null : prev))
                  }
                  onClick={() => setActiveHotspot("kanban")}
                >
                  <PixelChibi
                    theme={getProviderTheme(residentDirector.provider)}
                    appearance={
                      appearanceMap[residentDirector.id] ??
                      getAgentAppearance({
                        id: residentDirector.id,
                        roleName: "director",
                        provider: residentDirector.provider,
                        model: residentDirector.modelLabel,
                      })
                    }
                    walking={false}
                    stepPhase={0}
                    facing="right"
                    working={residentDirector.coordinating}
                    inLounge={false}
                    isError={false}
                    isMeeting={false}
                    hovered={hoveredId === residentDirector.id}
                  />
                </g>
              )}

              {[...targetActors]
                .sort((a, b) => (renderedPos[a.id]?.y ?? a.target.y) - (renderedPos[b.id]?.y ?? b.target.y))
                .map((actor) => {
                  const pos = renderedPos[actor.id] || {
                    x: actor.target.x,
                    y: actor.target.y,
                    walking: false,
                    facing: "right" as const,
                    stepPhase: 0,
                  };
                  const theme = getProviderTheme(actor.provider);
                  const appearance =
                    appearanceMap[actor.id] ??
                    getAgentAppearance({
                      id: actor.id,
                      roleName: actor.run.role_name,
                      provider: actor.provider,
                      model: actor.run.model,
                    });
                  return (
                    <g
                      key={actor.id}
                      transform={`translate(${pos.x}, ${pos.y})`}
                      className="cursor-pointer"
                      onMouseEnter={() => setHoveredId(actor.id)}
                      onMouseLeave={() => setHoveredId((prev) => (prev === actor.id ? null : prev))}
                      onClick={() => onSelectRun(actor.run)}
                    >
                      <PixelChibi
                        theme={theme}
                        appearance={appearance}
                        walking={pos.walking}
                        stepPhase={pos.stepPhase}
                        facing={pos.facing}
                        working={actor.status === "running" || actor.status === "starting" || actor.status === "meeting"}
                        inLounge={actor.zone === "lounge"}
                        isError={actor.status === "failed" || actor.status === "killed"}
                        isMeeting={actor.zone === "meeting"}
                        hovered={hoveredId === actor.id}
                      />
                    </g>
                  );
                })}

              {/* Roaming, interactive animated Office Cat in Zona Café */}
              <OfficeCat />
            </svg>
          </div>

          {/* Interactive Hotspot Buttons & Overflow Badges (Room Title Plaques are scale-locked inside SVG!) */}
          <div className="pointer-events-none absolute inset-0 z-10">
            {/* ROOM 1: DESPACHO DIRECTOR */}
            {extraDirectorRunsCount > 0 && (
              <button
                type="button"
                onClick={() => setActiveHotspot("kanban")}
                title={t("office.hotspot.extraDirectorTitle")}
                className="pointer-events-auto absolute rounded border border-amber-400/75 bg-neutral-950/95 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-200 shadow hover:bg-amber-950 transition"
                style={{ left: "1.9%", top: "9.8%" }}
              >
                {extraDirectorRunsCount === 1
                  ? t("office.hotspot.extraTaskOne", { count: extraDirectorRunsCount })
                  : t("office.hotspot.extraTasksMany", { count: extraDirectorRunsCount })}
              </button>
            )}
            <button
              type="button"
              onMouseEnter={() => handleEnterHotspot("kanban")}
              onMouseLeave={() => handleLeaveHotspot("kanban")}
              onClick={() => setActiveHotspot("kanban")}
              className="pointer-events-auto absolute inline-flex items-center gap-1 rounded border border-sky-400/75 bg-neutral-950/92 px-2 py-0.5 font-mono text-[10.5px] font-bold text-sky-200 shadow hover:bg-sky-900 transition-colors"
              style={{ left: "19.2%", top: "10.3%" }}
            >
              <KanbanSquare className="h-3 w-3 shrink-0" />
              {t("office.hotspot.viewKanban")}
            </button>
            <button
              type="button"
              onMouseEnter={() => handleEnterHotspot("lessons")}
              onMouseLeave={() => handleLeaveHotspot("lessons")}
              onClick={() => setActiveHotspot("lessons")}
              className="pointer-events-auto absolute inline-flex items-center gap-1 rounded border border-amber-400/65 bg-neutral-950/92 px-2 py-0.5 font-mono text-[10.5px] font-bold text-amber-200 shadow hover:bg-amber-900 transition-colors"
              style={{ left: "2.2%", top: "19.4%" }}
            >
              <BookOpen className="h-3 w-3 shrink-0" />
              {t("office.hotspot.lessons")}
            </button>

            {/* ROOM 2: SALA DE REUNIONES */}
            <button
              type="button"
              onMouseEnter={() => handleEnterHotspot("contracts")}
              onMouseLeave={() => handleLeaveHotspot("contracts")}
              onClick={() => setActiveHotspot("contracts")}
              className={`pointer-events-auto absolute -translate-x-1/2 inline-flex items-center gap-1.5 rounded-lg border-2 border-indigo-400 px-2.5 py-0.5 font-mono text-[10.5px] font-bold text-indigo-200 shadow-lg transition-colors whitespace-nowrap ${
                hoveredHotspot === "contracts" ? "bg-indigo-950" : "bg-neutral-950/95 hover:bg-indigo-950"
              }`}
              style={{ left: "40.5%", top: "10.3%" }}
            >
              <MessageSquare className="h-3.5 w-3.5 shrink-0" />
              {t("office.hotspot.boardAndChat")}
            </button>

            {/* ROOM 3: SEGURIDAD · SOC */}
            {extraSecurityRunsCount > 0 && (
              <button
                type="button"
                onMouseEnter={() => handleEnterHotspot("security")}
                onMouseLeave={() => handleLeaveHotspot("security")}
                onClick={() => setActiveHotspot("security")}
                title={t("office.hotspot.extraSecurityTitle")}
                className="pointer-events-auto absolute rounded border border-rose-400/75 bg-neutral-950/95 px-1.5 py-0.5 font-mono text-[10px] font-bold text-rose-200 shadow hover:bg-rose-950 transition-colors whitespace-nowrap"
                style={{ left: "54.4%", top: "9.8%" }}
              >
                {t("office.hotspot.extraInRoom", { count: extraSecurityRunsCount })}
              </button>
            )}
            <button
              type="button"
              onMouseEnter={() => handleEnterHotspot("security")}
              onMouseLeave={() => handleLeaveHotspot("security")}
              onClick={() => setActiveHotspot("security")}
              className={`pointer-events-auto absolute -translate-x-1/2 inline-flex items-center gap-1.5 rounded-lg border-2 border-rose-400 px-2.5 py-0.5 font-mono text-[10.5px] font-bold text-rose-200 shadow-lg transition-colors whitespace-nowrap ${
                hoveredHotspot === "security" ? "bg-rose-950" : "bg-neutral-950/95 hover:bg-rose-950"
              }`}
              style={{ left: "65.0%", top: "36.8%" }}
            >
              <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
              {t("office.hotspot.securityAudit")}
            </button>

            {/* ROOM 4: CONTABILIDAD */}
            <button
              type="button"
              onMouseEnter={() => handleEnterHotspot("accounting")}
              onMouseLeave={() => handleLeaveHotspot("accounting")}
              onClick={() => setActiveHotspot("accounting")}
              className={`pointer-events-auto absolute -translate-x-1/2 inline-flex items-center gap-1.5 rounded-lg border-2 border-emerald-400 px-2.5 py-0.5 font-mono text-[10.5px] font-bold text-emerald-200 shadow-lg transition-colors whitespace-nowrap ${
                hoveredHotspot === "accounting" ? "bg-emerald-950" : "bg-neutral-950/95 hover:bg-emerald-950"
              }`}
              style={{ left: "87.8%", top: "34.4%" }}
            >
              <Coins className="h-3.5 w-3.5 shrink-0" />
              {t("office.hotspot.accountingQuotas")}
            </button>

            {/* ROOM 5: ZONA DE DESARROLLO */}
            {hiddenActiveCount > 0 && (
              <button
                type="button"
                onClick={() => setActiveHotspot("kanban")}
                className="pointer-events-auto absolute rounded border border-sky-400/75 bg-neutral-950/92 px-2 py-0.5 font-mono text-[10px] font-bold text-sky-200 shadow hover:bg-sky-900 transition-colors whitespace-nowrap"
                style={{ left: "1.9%", top: "54.2%" }}
                title={t("office.hotspot.hiddenActiveTitle")}
              >
                {t("office.hotspot.extraQueued", { count: hiddenActiveCount })}
              </button>
            )}

            {/* ROOM 6: QA & RELEASES */}
            {extraQaRunsCount > 0 && (
              <button
                type="button"
                onMouseEnter={() => handleEnterHotspot("qa")}
                onMouseLeave={() => handleLeaveHotspot("qa")}
                onClick={() => setActiveHotspot("qa")}
                title={t("office.hotspot.extraQaTitle")}
                className="pointer-events-auto absolute rounded border border-cyan-400/75 bg-neutral-950/95 px-1.5 py-0.5 font-mono text-[10px] font-bold text-cyan-200 shadow hover:bg-cyan-950 transition-colors whitespace-nowrap"
                style={{ left: "44.8%", top: "59.8%" }}
              >
                {t("office.hotspot.extraInRoom", { count: extraQaRunsCount })}
              </button>
            )}
            <button
              type="button"
              onMouseEnter={() => handleEnterHotspot("qa")}
              onMouseLeave={() => handleLeaveHotspot("qa")}
              onClick={() => setActiveHotspot("qa")}
              className={`pointer-events-auto absolute -translate-x-1/2 inline-flex items-center gap-1.5 rounded-lg border-2 border-cyan-400 px-2.5 py-0.5 font-mono text-[10.5px] font-bold text-cyan-200 shadow-lg transition-colors whitespace-nowrap ${
                hoveredHotspot === "qa" ? "bg-cyan-950" : "bg-neutral-950/95 hover:bg-cyan-950"
              }`}
              style={{ left: "53.5%", top: "89.2%" }}
            >
              <FlaskConical className="h-3.5 w-3.5 shrink-0" />
              {t("office.hotspot.qaTestsMerge")}
              {pendingMergeRuns.length > 0 && (
                <span className="ml-0.5 rounded-full bg-amber-400 px-1.5 py-0.25 text-[9.5px] font-extrabold text-neutral-950 tabular-nums">
                  {pendingMergeRuns.length}
                </span>
              )}
            </button>

            {/* ROOM 7: RRHH */}
            <button
              type="button"
              onMouseEnter={() => handleEnterHotspot("hr")}
              onMouseLeave={() => handleLeaveHotspot("hr")}
              onClick={() => setActiveHotspot("hr")}
              className={`pointer-events-auto absolute -translate-x-1/2 inline-flex items-center gap-1.5 rounded-lg border-2 border-violet-400 px-2.5 py-0.5 font-mono text-[10.5px] font-bold text-violet-200 shadow-lg transition-colors whitespace-nowrap ${
                hoveredHotspot === "hr" ? "bg-violet-950" : "bg-neutral-950/95 hover:bg-violet-950"
              }`}
              style={{ left: "71.9%", top: "89.2%" }}
            >
              <UserPlus className="h-3.5 w-3.5 shrink-0" />
              {t("office.hotspot.hrHire")}
            </button>

            {/* ROOM 8: ZONA CAFÉ */}
            {hiddenLoungeCount > 0 && (
              <button
                type="button"
                onClick={() => setActiveHotspot("cafe")}
                className="pointer-events-auto absolute inline-flex items-center gap-1 rounded border border-orange-400/75 bg-neutral-950/95 px-2 py-0.5 font-mono text-[10px] font-bold text-orange-200 shadow hover:bg-orange-950 transition-colors whitespace-nowrap"
                style={{ left: "81.8%", top: "54.2%" }}
                title={t("office.hotspot.hiddenLoungeTitle", { count: hiddenLoungeCount })}
              >
                <Coffee className="h-3 w-3 shrink-0" />
                {t("office.hotspot.extraHistory", { count: hiddenLoungeCount })}
              </button>
            )}
          </div>

          {/* Unclipped HTML Nameplates + Edge-Aware Hover Popover Cards */}
          <div className="pointer-events-none absolute inset-0 z-20">
            {residentDirector && (() => {
              const dirTheme = getProviderTheme(residentDirector.provider);
              const isHovered = hoveredId === residentDirector.id;
              const leftPct = (DIRECTOR_SLOT.x / W) * 100;
              const topPct = ((DIRECTOR_SLOT.y + 25) / H) * 100;
              return (
                <div
                  key={residentDirector.id}
                  className="pointer-events-auto absolute -translate-x-1/2 w-max"
                  style={{ left: `${leftPct}%`, top: `${topPct}%`, zIndex: isHovered ? 45 : 24 }}
                  onMouseEnter={() => setHoveredId(residentDirector.id)}
                  onMouseLeave={() =>
                    setHoveredId((prev) => (prev === residentDirector.id ? null : prev))
                  }
                >
                  {isHovered && (
                    <div
                      className="absolute left-0 top-11 w-80 rounded-xl border-2 bg-[#14161b]/98 p-3.5 text-left shadow-2xl"
                      style={{ borderColor: dirTheme.accent }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-bold text-white">
                          {t("office.director.popoverTitle")}
                        </span>
                        <span
                          className="rounded px-2 py-0.5 font-mono text-xs font-bold text-neutral-950 whitespace-nowrap"
                          style={{ backgroundColor: dirTheme.accent }}
                        >
                          {formatProviderShortLabel(residentDirector.provider, lang)}
                        </span>
                      </div>
                      <div className="mt-1 font-mono text-xs font-semibold text-neutral-300">
                        {residentDirector.modelLabel}
                      </div>
                      <p className="mt-2 text-xs leading-relaxed text-neutral-200">
                        {residentDirector.coordinating
                          ? residentDirector.activeWorkers === 1
                            ? t("office.director.coordinatingOne", {
                                count: residentDirector.activeWorkers,
                              })
                            : t("office.director.coordinatingMany", {
                                count: residentDirector.activeWorkers,
                              })
                          : t("office.director.idle")}
                      </p>
                      <div className="mt-2.5 flex items-center justify-between text-xs text-neutral-400">
                        <span className="font-mono text-emerald-300">
                          {residentDirector.coordinating
                            ? t("office.director.statusCoordinating")
                            : t("office.director.statusAvailable")}
                        </span>
                        <span className="font-semibold text-teal-300">
                          {t("office.director.clickKanban")}
                        </span>
                      </div>
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={() => setActiveHotspot("kanban")}
                    className="group flex flex-col items-center rounded-lg border-2 bg-neutral-950/95 px-1.5 py-0.5 shadow-lg transition-colors"
                    style={{
                      borderColor: isHovered ? "#ffffff" : dirTheme.hoodie,
                      maxWidth: `${NAMEPLATE_MAX_W}px`,
                    }}
                  >
                    <span className="whitespace-nowrap text-[11px] font-bold leading-tight text-white">
                      {formatRoleName("director", lang)}
                    </span>
                    <span
                      className="text-center font-mono text-[9px] font-semibold tracking-tight leading-[1.15]"
                      style={{ color: dirTheme.accent }}
                    >
                      {dirTheme.badge} · {residentDirector.modelLabel}
                    </span>
                  </button>
                </div>
              );
            })()}

            {targetActors.map((actor) => {
              const pos = renderedPos[actor.id] || { x: actor.target.x, y: actor.target.y, walking: false };
              const theme = getProviderTheme(actor.provider);
              const localizedRoleLabel = formatRoleName(actor.run.role_name, lang);
              const leftPct = (pos.x / W) * 100;
              const topPct = ((pos.y + 25) / H) * 100;
              const isHovered = hoveredId === actor.id;
              const isErr = actor.status === "failed" || actor.status === "killed";

              const openBelow = pos.y < 235;
              const horizClass =
                pos.x < 220
                  ? "left-0"
                  : pos.x > W - 220
                    ? "right-0"
                    : "left-1/2 -translate-x-1/2";

              return (
                <div
                  key={actor.id}
                  className="pointer-events-auto absolute -translate-x-1/2 w-max"
                  style={{
                    left: `${leftPct}%`,
                    top: `${topPct}%`,
                    zIndex: isHovered ? 45 : 25,
                  }}
                  onMouseEnter={() => setHoveredId(actor.id)}
                  onMouseLeave={() => setHoveredId((prev) => (prev === actor.id ? null : prev))}
                >
                  {isHovered && (
                    <div
                      className={`absolute w-80 rounded-xl border-2 bg-[#14161b]/98 p-3.5 text-left shadow-2xl ${horizClass} ${
                        openBelow ? "top-11" : "bottom-13"
                      }`}
                      style={{ borderColor: isErr ? "#f43f5e" : theme.accent }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="text-sm font-bold text-white truncate">
                            {localizedRoleLabel}
                          </span>
                          {actor.run.origin === "director" && (
                            <span className="rounded bg-sky-500/20 border border-sky-400/50 px-1.5 py-0.5 text-[10px] font-semibold text-sky-200 whitespace-nowrap">
                              {t("office.origin.direct")}
                            </span>
                          )}
                          {actor.run.origin === "subagent" && (
                            <span className="rounded bg-violet-500/20 border border-violet-400/50 px-1.5 py-0.5 text-[10px] font-semibold text-violet-200 whitespace-nowrap">
                              {t("office.origin.subagent")}
                            </span>
                          )}
                        </div>
                        <span
                          className="rounded px-2 py-0.5 font-mono text-xs font-bold text-neutral-950 whitespace-nowrap"
                          style={{ backgroundColor: theme.accent }}
                        >
                          {formatProviderShortLabel(actor.provider, lang)}
                        </span>
                      </div>
                      <div className="mt-1 font-mono text-xs font-semibold text-neutral-300 break-all">
                        {actor.modelLabel}
                      </div>
                      <p className="mt-2 text-xs leading-relaxed text-neutral-200 whitespace-normal break-words">
                        {actor.taskTitle}
                      </p>
                      <div className="mt-2.5 rounded-lg bg-black/50 px-2.5 py-1.5 font-mono text-xs text-neutral-300">
                        {formatUsageSummaryLine(actor.run, lang)}
                      </div>
                      <div className="mt-2 flex items-center justify-between text-xs text-neutral-400">
                        <span className="tabular-nums">{formatRunDuration(actor.run, clockNow)}</span>
                        <span className="font-semibold text-teal-300">
                          {t("office.agent.clickInspect")}
                        </span>
                      </div>
                    </div>
                  )}

                  <button
                    type="button"
                    onClick={() => onSelectRun(actor.run)}
                    className="group flex flex-col items-center rounded-lg border-2 bg-neutral-950/95 px-1.5 py-0.5 shadow-lg transition-colors"
                    style={{
                      borderColor: isErr ? "#ef4444" : isHovered ? "#ffffff" : theme.hoodie,
                      maxWidth: `${NAMEPLATE_MAX_W}px`,
                    }}
                  >
                    <span className="whitespace-nowrap text-[11px] font-bold leading-tight text-white">
                      {localizedRoleLabel}
                      {pos.walking && <span className="ml-1 text-amber-300">→</span>}
                    </span>
                    <span
                      className="text-center font-mono text-[9px] font-semibold tracking-tight leading-[1.15]"
                      style={{ color: theme.accent }}
                    >
                      {theme.badge} · {actor.modelLabel}
                    </span>
                  </button>
                </div>
              );
            })}
          </div>

          {/* Keep 100% of the 8-room office unobstructed even with 0 active runs */}
        </div>
      </div>

      {/* Inline Director Quick Dispatch Bar below the 8-room SVG stage (outside overflow-x-auto, never sticky z-40) */}
      <DirectorQuickBar
        projects={projects}
        providers={providers}
        runs={runs}
        allRuns={allRuns}
        selectedProjectId={selectedProjectId}
        onOpenRunById={onOpenRunById}
        onInspectDiff={onInspectDiff}
        onOpenAdvanced={onHirePreset}
        onRefresh={() => onRefresh?.()}
        className="mx-auto max-w-[1540px]"
      />

      {/* Non-blocking studio welcome bar below the 8-room stage when no active runs exist yet */}
      {targetActors.length === 0 && (
        <div className="ui-card mx-auto flex max-w-[1540px] flex-wrap items-center justify-between gap-3 rounded-2xl px-5 py-3.5">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl tone-accent">
              <Coffee className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <h3 className="text-sm font-semibold text-[var(--ui-text)]">
                {t("office.empty.title")}
              </h3>
              <p className="text-xs text-[var(--ui-text-secondary)]">
                {t("office.empty.prefix")}
                <strong>{t("office.empty.roomSecurity")}</strong>,{" "}
                <strong>{t("office.empty.roomQa")}</strong>,{" "}
                <strong>{t("office.empty.roomHr")}</strong>,{" "}
                <strong>{t("office.empty.roomAccounting")}</strong>
                {t("office.empty.orRun")}
                <code className="rounded bg-[var(--ui-surface-2)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--ui-accent-text)]">
                  pm delegate
                </code>
                {t("office.empty.suffix")}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onOpenDelegate}
            className="ui-btn-primary inline-flex shrink-0 items-center gap-1.5 rounded-lg px-4 py-2 text-sm"
          >
            <Zap className="h-4 w-4" />
            {t("office.empty.launchFirst")}
          </button>
        </div>
      )}

      {/* Bottom clickable full cards (up to 8 recent runs, incl. those grouped into Zona Café history) */}
      {cardRuns.length > 0 && (
        <div className="mx-auto grid max-w-[1540px] grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
          {cardRuns.map((run) => {
            const floorActor = targetActors.find((a) => a.run.id === run.id);
            const isClosedDone = run.status === "done";
            const status = floorActor ? floorActor.status : isClosedDone ? "done" : run.status;
            const zone = floorActor?.zone;
            const roleLabel = formatRoleName(run.role_name, lang);
            const modelLabel = floorActor?.modelLabel || formatModelName(run.model, run.provider);
            const theme = getProviderTheme(run.provider);
            const isErr = status === "failed" || status === "killed";
            const usageLine = formatUsageSummaryLine(run, lang);
            return (
              <button
                key={run.id}
                type="button"
                onClick={() => onSelectRun(run)}
                onMouseEnter={() => {
                  if (floorActor) setHoveredId(floorActor.id);
                }}
                onMouseLeave={() =>
                  setHoveredId((prev) => (floorActor && prev === floorActor.id ? null : prev))
                }
                className="ui-card group relative flex flex-col justify-between overflow-hidden rounded-xl p-4 text-left transition duration-150 hover:-translate-y-0.5 hover:border-[var(--ui-accent)]"
              >
                <span
                  aria-hidden="true"
                  className="absolute inset-x-0 top-0 h-[3px] opacity-85 transition-opacity group-hover:opacity-100"
                  style={{ backgroundColor: isErr ? "#f43f5e" : theme.hoodie }}
                />
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span
                        className="h-3 w-3 shrink-0 rounded-sm shadow-xs"
                        style={{ backgroundColor: theme.hoodie }}
                      />
                      <span className="text-sm font-bold text-[var(--ui-text)]">{roleLabel}</span>
                    </div>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                        isErr
                          ? "tone-danger"
                          : zone === "meeting"
                            ? "tone-accent"
                            : status === "done"
                              ? "tone-ok"
                              : status === "queued"
                                ? "tone-neutral"
                                : "tone-info"
                      }`}
                    >
                      {zone === "meeting"
                        ? t("office.card.meeting")
                        : status === "running"
                          ? t("status.running")
                          : status === "starting"
                            ? t("status.starting")
                            : status === "done"
                              ? t("status.done")
                              : status === "failed"
                                ? t("office.card.blockedReview")
                                : status === "killed"
                                  ? t("status.killed")
                                  : t("status.queued")}
                    </span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono text-xs">
                    <span
                      className="rounded px-1.5 py-0.5 text-[11px] font-bold text-neutral-950"
                      style={{ backgroundColor: theme.accent }}
                    >
                      {formatProviderShortLabel(run.provider, lang)}
                    </span>
                    {run.origin === "subagent" && (
                      <span className="rounded tone-accent px-1.5 py-0.5 text-[10px] font-semibold">
                        {t("office.origin.subagent")}
                      </span>
                    )}
                    {run.origin === "director" && (
                      <span className="rounded tone-info px-1.5 py-0.5 text-[10px] font-semibold">
                        {t("office.origin.director")}
                      </span>
                    )}
                    <span className="font-medium text-[var(--ui-text-muted)] truncate">
                      {modelLabel}
                    </span>
                  </div>
                  <p className="mt-2 text-sm leading-snug text-[var(--ui-text-secondary)]">
                    {run.task_title}
                  </p>
                </div>
                <div
                  title={usageLine}
                  className="mt-3 border-t border-[var(--ui-border)] pt-2.5 font-mono text-[11.5px] text-[var(--ui-text-muted)] tabular-nums truncate"
                >
                  {usageLine}
                </div>
              </button>
            );
          })}
        </div>
      )}

      {/* Interactive Office Pop-Up Modal (5 hotspots incl. RRHH) */}
      <OfficePopupModal
        hotspot={activeHotspot}
        projectId={activeProjectId}
        projectName={activeOfficeLabel}
        runs={runs}
        messages={messages}
        boardEntries={boardEntries}
        kanbanColumns={kanbanColumns}
        providers={providers}
        selectedRunId={selectedRunId}
        onClose={() => setActiveHotspot(null)}
        onSelectRun={onSelectRun}
        onInspectDiff={onInspectDiff}
        onHirePreset={onHirePreset}
        onNavigateTab={onNavigateTab}
      />
    </div>
  );
}
