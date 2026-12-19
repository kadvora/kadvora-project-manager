import { RunEffort } from "./EffortControl";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useModalFocusTrap } from "../hooks/useModalFocusTrap";
import {
  AlertOctagon,
  Archive,
  ArrowUpRight,
  BookPlus,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronRight,
  Coins,
  FileDiff,
  GitBranch,
  GitMerge,
  Layers,
  Link2,
  OctagonX,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import {
  formatDurationMs,
  formatModelName,
  formatProviderShortLabel,
  formatRoleName,
  formatRunDuration,
  formatUsageSummaryLine,
  getProviderTheme,
  getRunOutcome,
} from "../officeData";
import {
  buildResumeThread,
  getRunStatusTone,
  getThreadDiscardTip,
  getThreadRootId,
  isActiveRunStatus,
} from "../officeLayout";
import type {
  DiffPreviewResponse,
  PostMortemReport,
  RunEvent,
  RunRecord,
  TreeBudgetStatus,
} from "../types";
import { StyledSelect } from "./StyledSelect";

interface RunInspectorDrawerProps {
  run: RunRecord | null;
  runs?: RunRecord[];
  refreshKey: number;
  initialTab?: DrawerTab;
  initialTabKey?: number;
  onClose: () => void;
  onOpenRunById?: (runId: string) => void;
  onRefresh: () => void;
  onRelaunch: (run: RunRecord) => void;
}

export type DrawerTab = "stream" | "summary" | "diff" | "resume" | "postmortem";

const MAX_THREAD_DRAFTS = 48;
const threadResumeDrafts = new Map<string, string>();

function setThreadResumeDraft(threadKey: string, value: string): void {
  if (!threadKey) return;
  if (!value) {
    threadResumeDrafts.delete(threadKey);
    return;
  }
  if (threadResumeDrafts.has(threadKey)) {
    threadResumeDrafts.delete(threadKey);
  } else if (threadResumeDrafts.size >= MAX_THREAD_DRAFTS) {
    const oldest = threadResumeDrafts.keys().next().value;
    if (oldest) threadResumeDrafts.delete(oldest);
  }
  threadResumeDrafts.set(threadKey, value);
}

export function RunInspectorDrawer({
  run,
  runs = [],
  refreshKey,
  initialTab = "stream",
  initialTabKey = 0,
  onClose,
  onOpenRunById,
  onRefresh,
  onRelaunch,
}: RunInspectorDrawerProps) {
  const { lang, locale, t } = useI18n();
  const [tab, setTab] = useState<DrawerTab>("stream");
  const [detail, setDetail] = useState<RunRecord | null>(run);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [followEvents, setFollowEvents] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  const positions = useRef<Partial<Record<DrawerTab, number>>>({});
  const headerRef = useRef<HTMLDivElement>(null);
  const confirmRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    positions.current = {};
    if (headerRef.current) headerRef.current.scrollTop = 0;
  }, [run?.id]);
  useLayoutEffect(() => {
    if (bodyRef.current) bodyRef.current.scrollTop = positions.current[tab] ?? 0;
  }, [run?.id, tab]);
  const lastEvent = events.at(-1);
  useEffect(() => {
    if (tab === "stream" && followEvents && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
    }
  }, [tab, followEvents, lastEvent?.id]);
  const [resumePrompt, setResumePrompt] = useState("");
  const [killReason, setKillReason] = useState("");
  const [confirmAction, setConfirmAction] = useState<"kill" | "merge" | "discard" | "resolve" | null>(null);
  useLayoutEffect(() => {
    if (confirmAction) confirmRef.current?.scrollIntoView({ block: "nearest" });
  }, [confirmAction]);
  const [resolveMode, setResolveMode] = useState<"dismissed" | "superseded">("dismissed");
  const [resolveSubRunId, setResolveSubRunId] = useState("");
  const [resolveNote, setResolveNote] = useState("");
  const [pmReport, setPmReport] = useState<PostMortemReport | null>(null);
  const [ruleDraft, setRuleDraft] = useState("");
  const [lessonSaved, setLessonSaved] = useState(false);
  const [diffPreview, setDiffPreview] = useState<DiffPreviewResponse | null>(null);
  const [loadingDiff, setLoadingDiff] = useState(false);
  const [expandedDiffFiles, setExpandedDiffFiles] = useState<Set<string>>(new Set());
  const [squashMerge, setSquashMerge] = useState(false);
  const [treeBudget, setTreeBudget] = useState<TreeBudgetStatus | null>(null);
  const [missionRuns, setMissionRuns] = useState<RunRecord[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const activeRunIdRef = useRef<string | null>(null);
  const prevRootRunIdRef = useRef<string | null>(null);
  const prevDraftCtxRef = useRef<{ runId: string; threadRootId: string } | null>(null);
  const missionSeqRef = useRef<number>(0);
  const missionAppliedRef = useRef<number>(0);
  const inFlightRef = useRef<boolean>(false);
  const dirtyRef = useRef<boolean>(false);
  const lastCompletedTsRef = useRef<number>(0);
  const cooldownTimerRef = useRef<number | null>(null);
  const detailReqSeqRef = useRef<number>(0);
  const diffReqSeqRef = useRef<number>(0);
  const lastAppliedTabKeyRef = useRef<number>(0);

  useModalFocusTrap(dialogRef, Boolean(run));

  useEffect(() => {
    if (!run) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [run, onClose]);

  const fetchRunDetailSingleFlight = (targetRunId: string, immediate = false) => {
    if (activeRunIdRef.current !== targetRunId) return;
    if (inFlightRef.current) {
      dirtyRef.current = true;
      return;
    }
    const elapsed = Date.now() - lastCompletedTsRef.current;
    const minIntervalMs = 1200;
    if (!immediate && lastCompletedTsRef.current > 0 && elapsed < minIntervalMs) {
      if (cooldownTimerRef.current === null) {
        const waitMs = Math.max(50, minIntervalMs - elapsed);
        cooldownTimerRef.current = window.setTimeout(() => {
          cooldownTimerRef.current = null;
          if (activeRunIdRef.current === targetRunId) {
            fetchRunDetailSingleFlight(targetRunId, true);
          }
        }, waitMs);
      }
      return;
    }
    if (cooldownTimerRef.current !== null) {
      window.clearTimeout(cooldownTimerRef.current);
      cooldownTimerRef.current = null;
    }
    inFlightRef.current = true;
    dirtyRef.current = false;
    const reqSeq = ++detailReqSeqRef.current;
    api
      .getRunDetail(targetRunId)
      .then((res) => {
        if (detailReqSeqRef.current !== reqSeq || activeRunIdRef.current !== targetRunId) return;
        setDetail(res.run);
        setEvents(res.events);
        if (res.run.auto_triage?.suggested_rule_snippet) {
          setRuleDraft((prev) => prev || res.run.auto_triage?.suggested_rule_snippet || "");
        }
      })
      .catch((err) => {
        if (detailReqSeqRef.current !== reqSeq || activeRunIdRef.current !== targetRunId) return;
        setError(err instanceof Error ? err.message : t("inspector.errorLoadDetail"));
      })
      .finally(() => {
        if (detailReqSeqRef.current !== reqSeq || activeRunIdRef.current !== targetRunId) return;
        inFlightRef.current = false;
        lastCompletedTsRef.current = Date.now();
        if (dirtyRef.current) {
          dirtyRef.current = false;
          fetchRunDetailSingleFlight(targetRunId, false);
        }
      });
  };

  useEffect(() => {
    detailReqSeqRef.current += 1;
    activeRunIdRef.current = run?.id ?? null;
    inFlightRef.current = false;
    dirtyRef.current = false;
    lastCompletedTsRef.current = 0;
    if (cooldownTimerRef.current !== null) {
      window.clearTimeout(cooldownTimerRef.current);
      cooldownTimerRef.current = null;
    }
    setDetail(run);
    setTab(initialTab);
    setBusy(false);
    setKillReason("");
    setConfirmAction(null);
    setNotice(null);
    setError(null);
    setLessonSaved(false);
    setEvents([]);
    setFollowEvents(false);
    setPmReport(null);
    setRuleDraft(run?.auto_triage?.suggested_rule_snippet || "");
    setResolveNote("");
    setResolveSubRunId(run?.superseded_by_run_id || "");
    setResolveMode(run?.superseded_by_run_id ? "superseded" : "dismissed");
    setDiffPreview(null);
    setExpandedDiffFiles(new Set());
    setSquashMerge(false);
    const nextRootId = run?.root_run_id ?? null;
    if (nextRootId !== prevRootRunIdRef.current) {
      prevRootRunIdRef.current = nextRootId;
      setTreeBudget(null);
      setMissionRuns([]);
      missionAppliedRef.current = 0;
    }
    diffReqSeqRef.current += 1;
    if (run?.id) {
      fetchRunDetailSingleFlight(run.id, true);
    }
    return () => {
      if (cooldownTimerRef.current !== null) {
        window.clearTimeout(cooldownTimerRef.current);
        cooldownTimerRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.id]);

  const openRunId = run?.id;
  useEffect(() => {
    if (!openRunId || !initialTabKey || lastAppliedTabKeyRef.current === initialTabKey) return;
    lastAppliedTabKeyRef.current = initialTabKey;
    setTab(initialTab);
  }, [initialTabKey, initialTab, openRunId]);

  // Compact lineage signature for the open run's mission so `getMission` ONLY refetches when
  // mission runs or budget spend actually change (never on unrelated 0.5s SSE refreshKey ticks!).
  const missionLineageSig = useMemo(() => {
    if (!run) return "";
    return runs
      .filter((r) => r.root_run_id === run.root_run_id)
      .map(
        (r) =>
          `${r.id}:${r.status}:${r.resolution_status ?? ""}:${r.merged_at ?? ""}:${r.worktree_path ?? ""}:${
            run.max_budget_usd ? `${r.cost_usd}:${r.estimated_equivalent_usd}` : ""
          }`,
      )
      .join("|");
  }, [runs, run?.root_run_id, run?.max_budget_usd]);

  // Load light mission lineage (multi-turn thread history + optional mission budget cap) with seq ordering
  useEffect(() => {
    if (!run) {
      setTreeBudget(null);
      setMissionRuns([]);
      return;
    }
    const seq = ++missionSeqRef.current;
    const rootId = run.root_run_id;
    const hasCap = Boolean(run.max_budget_usd);
    api
      .getMission(rootId, true)
      .then((m) => {
        if (
          seq <= missionAppliedRef.current ||
          prevRootRunIdRef.current !== rootId ||
          m.root_run_id !== rootId
        ) {
          return;
        }
        missionAppliedRef.current = seq;
        if (Array.isArray(m.runs)) setMissionRuns(m.runs);
        setTreeBudget(hasCap && m.budget ? m.budget : null);
      })
      .catch(() => {});
  }, [run?.root_run_id, run?.max_budget_usd, missionLineageSig]);

  // Load structured diff review gate preview whenever the Git Diff tab, merge confirmation, or squash mode changes (race-safe)
  const loadDiffPreview = (runId: string, squash = squashMerge) => {
    const seq = ++diffReqSeqRef.current;
    setLoadingDiff(true);
    api
      .getDiffPreview(runId, squash)
      .then((preview) => {
        if (diffReqSeqRef.current !== seq) return;
        setDiffPreview(preview);
        setExpandedDiffFiles(
          new Set(
            preview.files
              .filter((f) => !f.sensitive)
              .slice(0, 4)
              .map((f) => f.path),
          ),
        );
      })
      .catch((err) => {
        if (diffReqSeqRef.current !== seq) return;
        setDiffPreview(null);
        setError(err instanceof Error ? err.message : t("inspector.errorLoadDiff"));
      })
      .finally(() => {
        if (diffReqSeqRef.current === seq) setLoadingDiff(false);
      });
  };

  const confirmingMerge = confirmAction === "merge";
  useEffect(() => {
    if (!openRunId || (tab !== "diff" && !confirmingMerge)) return;
    loadDiffPreview(openRunId, squashMerge);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openRunId, tab, squashMerge, confirmingMerge]);

  // Single-flight coalesced refresh on SSE ticks: never cancels an in-flight getRunDetail
  // for the same run, avoids starvation, and refreshes immediately on terminal/resolution transitions.
  useEffect(() => {
    if (!run) return;
    const isActiveRun =
      isActiveRunStatus(run.status) || Boolean(detail && isActiveRunStatus(detail.status));
    const statusChanged = Boolean(detail && detail.id === run.id && detail.status !== run.status);
    const resolutionChanged = Boolean(
      detail &&
        detail.id === run.id &&
        (detail.resolution_status !== run.resolution_status ||
          detail.superseded_by_run_id !== run.superseded_by_run_id ||
          detail.auto_postmortem_done !== run.auto_postmortem_done ||
          detail.merged_at !== run.merged_at),
    );
    const activityChanged = Boolean(
      detail &&
        detail.id === run.id &&
        run.last_activity_at &&
        detail.last_activity_at !== run.last_activity_at,
    );
    if (!isActiveRun && !statusChanged && !resolutionChanged && !activityChanged) {
      return;
    }
    fetchRunDetailSingleFlight(run.id, statusChanged || resolutionChanged || (!isActiveRun && activityChanged));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.status, run?.resolution_status, run?.superseded_by_run_id, run?.auto_postmortem_done, run?.merged_at, run?.last_activity_at, refreshKey]);

  const currentMaybe = run ? (detail && detail.id === run.id ? detail : run) : null;

  const { lineagePool, threadTurns, threadRootId } = useMemo(() => {
    if (!currentMaybe) {
      return { lineagePool: [] as RunRecord[], threadTurns: [] as RunRecord[], threadRootId: "" };
    }
    const merged = new Map<string, RunRecord>();
    for (const r of missionRuns) merged.set(r.id, r);
    for (const r of runs) merged.set(r.id, r);
    merged.set(currentMaybe.id, currentMaybe);
    const pool = Array.from(merged.values());
    const turns = buildResumeThread(currentMaybe, pool);
    const rootId = getThreadRootId(currentMaybe, merged);
    return { lineagePool: pool, threadTurns: turns, threadRootId: rootId };
  }, [currentMaybe, missionRuns, runs]);

  // Persist & restore follow-up prompt drafts per multi-turn thread root ID
  useEffect(() => {
    if (!run || !threadRootId) {
      prevDraftCtxRef.current = null;
      setResumePrompt("");
      return;
    }
    const prev = prevDraftCtxRef.current;
    if (prev && prev.runId === run.id && prev.threadRootId !== threadRootId) {
      // Same run whose root key refined after `missionRuns` loaded: prioritize the live draft!
      const liveDraft = threadResumeDrafts.get(prev.threadRootId);
      threadResumeDrafts.delete(prev.threadRootId);
      if (liveDraft) {
        setThreadResumeDraft(threadRootId, liveDraft);
        prevDraftCtxRef.current = { runId: run.id, threadRootId };
        return;
      }
    }
    prevDraftCtxRef.current = { runId: run.id, threadRootId };
    setResumePrompt(threadResumeDrafts.get(threadRootId) ?? "");
  }, [run?.id, threadRootId]);

  if (!run || !currentMaybe) return null;
  const current: RunRecord = currentMaybe;
  const formatStatusLabel = (st: RunRecord["status"]): string =>
    st === "running"
      ? t("status.running")
      : st === "starting"
        ? t("status.starting")
        : st === "done"
          ? t("inspector.statusDone")
          : st === "failed"
            ? t("status.failed")
            : st === "killed"
              ? t("status.killed")
              : t("status.queued");

  const isFailedOrKilled = current.status === "failed" || current.status === "killed";
  const isResolvedFailure =
    current.resolution_status === "superseded" || current.resolution_status === "dismissed";
  const substituteRun = current.superseded_by_run_id
    ? lineagePool.find((r) => r.id === current.superseded_by_run_id)
    : undefined;
  const hasActiveOrDoneSub = Boolean(
    current.superseded_by_run_id &&
      (!substituteRun ||
        isActiveRunStatus(substituteRun.status) ||
        substituteRun.status === "done"),
  );
  const newerChildTurn =
    lineagePool.find(
      (r) =>
        r.resumed_from_run_id === current.id &&
        (isActiveRunStatus(r.status) ||
          r.status === "done" ||
          ((r.status === "failed" || r.status === "killed") && r.resolution_status !== "dismissed")),
    ) ?? null;
  const nonDismissedTurns = threadTurns.filter((tr) => tr.resolution_status !== "dismissed");
  const latestThreadTurn =
    nonDismissedTurns.length > 0
      ? nonDismissedTurns[nonDismissedTurns.length - 1]
      : threadTurns[threadTurns.length - 1] ?? current;
  const absoluteTipTurn = threadTurns[threadTurns.length - 1] ?? current;
  const currentTurnIdx = threadTurns.findIndex((tr) => tr.id === current.id);
  const latestTurnIdx = threadTurns.findIndex((tr) => tr.id === latestThreadTurn.id);
  const isResumeTip = !newerChildTurn && latestThreadTurn.id === current.id;
  // Strictly require the absolute last turn executed on the shared worktree before allowing Merge
  // (prevents merging T1 when a later failed/dismissed T2 left broken edits in the shared worktree!).
  const isAbsoluteMergeTip = absoluteTipTurn.id === current.id;
  // Allow discarding an abandoned shared worktree from the latest non-closed turn (avoids deadlock when T2 was superseded).
  const discardTipTurn = getThreadDiscardTip(current, lineagePool);
  const isDiscardTip = discardTipTurn.id === current.id;
  const threadIdSet = new Set(threadTurns.map((tr) => tr.id));
  const activeSiblingTurn =
    lineagePool.find(
      (r) =>
        r.id !== current.id &&
        isActiveRunStatus(r.status) &&
        (threadIdSet.has(r.id) ||
          (Boolean(current.worktree_path) && r.worktree_path === current.worktree_path) ||
          (Boolean(current.provider_session_id) && r.provider_session_id === current.provider_session_id)),
    ) ?? null;
  const mergedThreadTurn = threadTurns.find((tr) => Boolean(tr.merged_at)) ?? null;
  const isWorktreeDiscarded = current.isolation === "worktree" && !current.worktree_path;
  const budgetExceeded = Boolean(treeBudget && treeBudget.status === "exceeded");
  const activeInplaceConflict =
    current.isolation === "inplace"
      ? runs.find(
          (r) =>
            r.id !== current.id &&
            r.project_id === current.project_id &&
            r.isolation === "inplace" &&
            isActiveRunStatus(r.status),
        ) ?? null
      : null;

  const canResumeRun =
    Boolean(current.provider_session_id) &&
    !isActiveRunStatus(current.status) &&
    !isResolvedFailure &&
    !(current.resolution_status === "retried" && hasActiveOrDoneSub) &&
    isResumeTip &&
    !activeSiblingTurn &&
    !budgetExceeded &&
    !activeInplaceConflict &&
    !(current.isolation === "worktree" && (Boolean(mergedThreadTurn) || isWorktreeDiscarded));
  const canMergeRun =
    current.status === "done" &&
    !current.merged_at &&
    !mergedThreadTurn &&
    !isResolvedFailure &&
    current.resolution_status !== "retried" &&
    isAbsoluteMergeTip &&
    !activeSiblingTurn &&
    Boolean(current.branch_name && current.worktree_path);
  const canDiscardRun =
    Boolean(current.branch_name && current.worktree_path) &&
    !isActiveRunStatus(current.status) &&
    isDiscardTip &&
    !activeSiblingTurn;
  const resumeFailedTurn = Boolean(isFailedOrKilled && current.resumed_from_run_id && current.provider_session_id);
  const canRelaunchAsRetry = !isResolvedFailure && !(current.resolution_status === "retried" && hasActiveOrDoneSub);
  const doneCandidates = runs
    .filter((r) => r.project_id === current.project_id && r.status === "done" && r.id !== current.id)
    .slice(0, 15);
  const effectiveTriage = pmReport || current.auto_triage || null;
  const { failure, response } = getRunOutcome(current, effectiveTriage?.root_cause);
  const showFailure = isFailedOrKilled || Boolean(failure);

  async function handleKill() {
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      const killed = await api.killRun(
        current.id,
        killReason.trim() || t("inspector.killReasonDefault"),
      );
      setDetail(killed);
      lastCompletedTsRef.current = 0;
      fetchRunDetailSingleFlight(current.id, true);
      setConfirmAction(null);
      setNotice(t("inspector.noticeKilled"));
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("inspector.errorKill"));
    } finally {
      setBusy(false);
    }
  }

  async function handleResume() {
    if (!resumePrompt.trim() || !canResumeRun) return;
    const originRunId = current.id;
    const originThreadRoot = threadRootId;
    const submittedPrompt = resumePrompt.trim();
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      const res = await api.resumeRun(originRunId, submittedPrompt);
      setThreadResumeDraft(originThreadRoot, "");
      onRefresh();
      if (activeRunIdRef.current !== originRunId) return;
      setResumePrompt("");
      if (res?.run_id && onOpenRunById) {
        onOpenRunById(res.run_id);
      } else {
        lastCompletedTsRef.current = 0;
        fetchRunDetailSingleFlight(originRunId, true);
        setNotice(t("inspector.noticeResumed"));
      }
    } catch (err) {
      if (activeRunIdRef.current === originRunId) {
        setError(err instanceof Error ? err.message : t("inspector.errorResume"));
      }
    } finally {
      setBusy(false);
    }
  }

  async function handlePostMortem(saveAsLesson = false) {
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      const report = await api.postmortemRun(current.id, saveAsLesson);
      setPmReport(report);
      setRuleDraft(report.suggested_rule_snippet);
      if (saveAsLesson) {
        setLessonSaved(true);
        setNotice(t("inspector.noticePostmortemLesson"));
        onRefresh();
      }
      setTab("postmortem");
    } catch (err) {
      setError(err instanceof Error ? err.message : t("inspector.errorPostmortem"));
    } finally {
      setBusy(false);
    }
  }

  async function handleResolveFailed() {
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      const res = await api.resolveRun(current.id, {
        resolution: resolveMode,
        superseded_by_run_id: resolveMode === "superseded" ? resolveSubRunId || null : null,
        note: resolveNote.trim(),
      });
      setDetail(res.run);
      setConfirmAction(null);
      setResolveNote("");
      setNotice(
        resolveMode === "superseded"
          ? t("inspector.noticeResolvedSuperseded")
          : t("inspector.noticeResolvedDismissed"),
      );
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("inspector.errorResolve"));
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveLesson() {
    const src = pmReport || current.auto_triage;
    if (!src) return;
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      await api.createLesson({
        project_id: current.project_id,
        run_id: current.id,
        title: src.suggested_lesson_title || `Post-mortem: ${current.task_title.slice(0, 80)}`,
        root_cause: src.root_cause,
        rule_snippet: ruleDraft || src.suggested_rule_snippet || src.recommendation || src.root_cause,
      });
      setLessonSaved(true);
      setNotice(t("inspector.noticeLessonSaved"));
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("inspector.errorSaveLesson"));
    } finally {
      setBusy(false);
    }
  }

  async function handleMerge() {
    if (!canMergeRun) return;
    const operationRunId = current.id;
    const operationSquash = squashMerge;
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      const res = await api.mergeRun(operationRunId, operationSquash, true);
      onRefresh();
      if (activeRunIdRef.current !== operationRunId) return;
      setDetail((prev) =>
        prev?.id === operationRunId
          ? {
              ...prev,
              merged_at: new Date().toISOString(),
              ...(res.worktree_cleaned ? { worktree_path: null } : {}),
            }
          : prev,
      );
      lastCompletedTsRef.current = 0;
      fetchRunDetailSingleFlight(operationRunId, true);
      setConfirmAction(null);
      const backupNote = res.pre_merge_backup_ref
        ? t("inspector.backupRefNote", { ref: res.pre_merge_backup_ref })
        : "";
      const sourceBackupNote = res.source_backup_ref
        ? t("inspector.sourceBackupRefNote", { ref: res.source_backup_ref })
        : "";
      const cleanedNote =
        res.worktree_cleaned && res.branch_deleted
          ? t("inspector.worktreeCleanedNote")
          : res.worktree_cleaned
            ? t("inspector.worktreeOnlyCleanedNote")
            : "";
      const operationWarnings = [
        res.cleanup_error ? t("inspector.cleanupWarning", { error: res.cleanup_error }) : "",
        res.restore_error ? t("inspector.restoreWarning", { error: res.restore_error }) : "",
      ].filter(Boolean);
      setNotice(
        [
          t("inspector.noticeMerged", {
            squash: operationSquash ? "(squash) " : "",
            source: res.source_branch,
            target: res.target_branch,
            backup: backupNote,
            cleaned: cleanedNote,
          }),
          sourceBackupNote,
          ...operationWarnings,
        ]
          .filter(Boolean)
          .join(" · "),
      );
      if (tab === "diff" && !confirmingMerge) loadDiffPreview(operationRunId, operationSquash);
    } catch (err) {
      if (activeRunIdRef.current === operationRunId) {
        setError(err instanceof Error ? err.message : t("inspector.errorMerge"));
      }
    } finally {
      if (activeRunIdRef.current === operationRunId) {
        setBusy(false);
      }
    }
  }

  async function handleDiscard() {
    const operationRunId = current.id;
    setBusy(true);
    setNotice(null);
    setError(null);
    try {
      const res = await api.discardRun(operationRunId);
      onRefresh();
      if (activeRunIdRef.current !== operationRunId) return;
      ++diffReqSeqRef.current;
      setLoadingDiff(false);
      setDetail((prev) => (prev?.id === operationRunId ? { ...prev, worktree_path: null } : prev));
      setDiffPreview(null);
      setExpandedDiffFiles(new Set());
      lastCompletedTsRef.current = 0;
      fetchRunDetailSingleFlight(operationRunId, true);
      setConfirmAction(null);
      const backupNote = res.backup_ref ? t("inspector.rescueRefNote", { ref: res.backup_ref }) : "";
      setNotice(t("inspector.noticeDiscarded", { backup: backupNote }));
    } catch (err) {
      if (activeRunIdRef.current === operationRunId) {
        setError(err instanceof Error ? err.message : t("inspector.errorDiscard"));
      }
    } finally {
      if (activeRunIdRef.current === operationRunId) {
        setBusy(false);
      }
    }
  }

  async function handleArchive() {
    setBusy(true);
    setError(null);
    try {
      await api.archiveRun(current.id, true);
      onRefresh();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("inspector.errorArchive"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-[60] flex justify-end bg-[var(--ui-backdrop)] backdrop-blur-[2px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="inspector-drawer-title"
        className="flex h-full min-w-0 w-full max-w-2xl flex-col overflow-y-auto border-l border-[var(--ui-border-strong)] bg-[var(--ui-surface-solid)]"
        style={{ boxShadow: "var(--ui-shadow-modal)" }}
      >
        <div ref={headerRef} className="max-h-[45dvh] shrink-0 overflow-y-auto [overflow-wrap:anywhere]">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-[var(--ui-border)] px-5 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className="inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 font-mono text-xs font-bold text-neutral-950"
                style={{ backgroundColor: getProviderTheme(current.provider).accent }}
              >
                {formatProviderShortLabel(current.provider, lang)}
              </span>
              <span
                title={current.model || "default"}
                className="rounded-md tone-accent px-2 py-0.5 font-mono text-xs font-semibold"
              >
                {formatModelName(current.model, current.provider)}
              </span>
              <span className="rounded-md tone-neutral px-2 py-0.5 text-xs font-medium">
                {formatRoleName(current.role_name, lang)}
              </span>
              <RunEffort provider={current.provider} model={current.model} effort={current.effort} />
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                  current.status === "running" || current.status === "starting"
                    ? "tone-info"
                    : current.status === "done"
                      ? "tone-ok"
                      : current.status === "failed"
                        ? "tone-danger"
                        : current.status === "killed"
                          ? "tone-warn"
                          : "tone-neutral"
                }`}
              >
                {formatStatusLabel(current.status)}
              </span>
              {current.resolution_status === "superseded" && (
                <span className="rounded-full tone-info px-2.5 py-0.5 text-xs font-semibold">
                  {t("resolution.superseded")}
                </span>
              )}
              {current.resolution_status === "dismissed" && (
                <span className="rounded-full tone-neutral px-2.5 py-0.5 text-xs font-semibold">
                  {t("resolution.dismissed")}
                </span>
              )}
              {current.resolution_status === "retried" && (
                <span className="rounded-full tone-accent px-2.5 py-0.5 text-xs font-semibold">
                  {t("inspector.retryInProgress")}
                </span>
              )}
            </div>
            <h2
              id="inspector-drawer-title"
              className="mt-2 text-base font-bold text-[var(--ui-text)] leading-snug"
            >
              {current.task_title}
            </h2>
            <p className="mt-1 text-xs text-[var(--ui-text-muted)]">
              <span className="font-mono">{current.id}</span> · {t("inspector.calledBy")}{" "}
              <strong className="text-[var(--ui-text-secondary)]">{current.caller_label}</strong> ·{" "}
              {(current.queued_duration_ms ?? 0) >= 1000
                ? t("inspector.queueAndExec", {
                    queued: formatDurationMs(current.queued_duration_ms ?? 0),
                    exec: formatRunDuration(current),
                  })
                : formatRunDuration(current)}{" "}
              · {formatUsageSummaryLine(current, lang)}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="ui-btn-ghost rounded-lg p-1.5"
            aria-label={t("inspector.closeAria")}
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Action bar */}
        <div className="flex flex-wrap items-center gap-2 border-b border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-5 py-3 text-sm">
          {isActiveRunStatus(current.status) ? (
            <button
              type="button"
              onClick={() => setConfirmAction("kill")}
              className="inline-flex items-center gap-1.5 rounded-lg tone-danger px-3 py-1.5 text-xs font-semibold hover:opacity-90 transition"
            >
              <OctagonX className="h-3.5 w-3.5" />
              {t("inspector.actionKill")}
            </button>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={handleArchive}
              title={t("inspector.actionArchiveTitle")}
              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
            >
              <Archive className="h-3.5 w-3.5" />
              {t("inspector.actionArchive")}
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => handlePostMortem(false)}
            className="inline-flex items-center gap-1.5 rounded-lg tone-warn px-3 py-1.5 text-xs font-semibold hover:opacity-90 transition"
          >
            <AlertOctagon className="h-3.5 w-3.5" />
            {t("inspector.actionPostmortem")}
          </button>
          {isFailedOrKilled && (
            <button
              type="button"
              disabled={busy}
              onClick={() => handlePostMortem(true)}
              className="inline-flex items-center gap-1.5 rounded-lg tone-ok px-3 py-1.5 text-xs font-semibold hover:opacity-90 transition"
            >
              <BookPlus className="h-3.5 w-3.5" />
              {t("inspector.actionPostmortemLesson")}
            </button>
          )}
          {canRelaunchAsRetry && (
            <button
              type="button"
              disabled={busy}
              onClick={() => resumeFailedTurn ? setTab("resume") : onRelaunch(current)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                isFailedOrKilled
                  ? "tone-accent hover:opacity-90"
                  : "ui-btn-secondary"
              }`}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              {resumeFailedTurn ? t("inspector.tabResume") : isFailedOrKilled
                ? t("inspector.actionRetryReplace")
                : isActiveRunStatus(current.status)
                  ? t("inspector.actionReplaceStuck")
                  : t("inspector.actionRelaunchModel")}
            </button>
          )}
          {isFailedOrKilled && !isResolvedFailure && (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setResolveMode(current.superseded_by_run_id ? "superseded" : "dismissed");
                setResolveSubRunId(current.superseded_by_run_id || doneCandidates[0]?.id || "");
                setConfirmAction("resolve");
              }}
              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
            >
              <CheckCheck className="h-3.5 w-3.5" />
              {t("inspector.actionResolve")}
            </button>
          )}
          {(current.merged_at || mergedThreadTurn) && (
            <span className="inline-flex items-center gap-1 rounded-lg tone-ok px-2.5 py-1.5 text-xs font-semibold">
              <Check className="h-3.5 w-3.5" />
              {current.merged_at
                ? t("inspector.badgeMerged")
                : t("inspector.badgeMergedInThread", { runId: mergedThreadTurn?.id || "" })}
            </span>
          )}
          {canMergeRun && (
            <button
              type="button"
              disabled={busy || Boolean(diffPreview && !diffPreview.can_merge)}
              onClick={() => {
                if (!diffPreview) {
                  setTab("diff");
                  return;
                }
                setConfirmAction("merge");
              }}
              title={
                diffPreview
                  ? diffPreview.can_merge
                    ? t("inspector.mergeTitleCan", {
                        branch: current.branch_name || "",
                        base: current.base_branch || "",
                      })
                    : t("inspector.mergeTitleBlocked")
                  : t("inspector.mergeTitleOpenDiff")
              }
              className="inline-flex items-center gap-1.5 rounded-lg tone-ok px-3 py-1.5 text-xs font-semibold hover:opacity-90 transition disabled:opacity-45"
            >
              <GitMerge className="h-3.5 w-3.5" />
              {diffPreview
                ? t("inspector.mergeInto", { base: current.base_branch || "" })
                : t("inspector.reviewAndMerge", { base: current.base_branch || "" })}
            </button>
          )}
          {current.branch_name && current.worktree_path && !isActiveRunStatus(current.status) && (
            <button
              type="button"
              disabled={busy || !canDiscardRun}
              onClick={() => setConfirmAction("discard")}
              title={
                canDiscardRun
                  ? t("inspector.actionDiscard")
                  : isActiveRunStatus(current.status)
                    ? t("inspector.resumeBlockedActive")
                    : activeSiblingTurn
                      ? t("inspector.discardDisabledSiblingActive", { runId: activeSiblingTurn.id })
                      : t("inspector.discardDisabledNonTip", { runId: discardTipTurn.id })
              }
              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs hover:text-[var(--sem-danger-text)] disabled:opacity-45"
            >
              <Trash2 className="h-3.5 w-3.5" />
              {t("inspector.actionDiscard")}
            </button>
          )}
        </div>

        {/* Inline confirmation banner */}
        {confirmAction && (
          <div ref={confirmRef} className="border-b border-[var(--sem-warn-border)] bg-[var(--sem-warn-bg)] px-5 py-3.5 text-sm space-y-2.5">
            {confirmAction === "kill" && (
              <>
                <p className="font-semibold text-[var(--sem-warn-text)]">
                  {t("inspector.confirmKillTitle")}
                </p>
                <input
                  type="text"
                  aria-label={t("inspector.confirmKillAria")}
                  value={killReason}
                  onChange={(e) => setKillReason(e.target.value)}
                  className="ui-input w-full px-3 py-2"
                  placeholder={t("inspector.killReasonDefault")}
                />
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleKill}
                    className="ui-btn-solid-danger rounded-lg px-3.5 py-1.5 text-sm"
                  >
                    {t("inspector.confirmKillBtn")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmAction(null)}
                    className="ui-btn-secondary rounded-lg px-3.5 py-1.5 text-sm"
                  >
                    {t("common.cancel")}
                  </button>
                </div>
              </>
            )}
            {confirmAction === "merge" && (
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[var(--ui-text)]">
                    {t("inspector.confirmMergePrefix")}{" "}
                    <code className="font-mono text-xs">{current.branch_name}</code>{" "}
                    {t("inspector.confirmMergeInto")}{" "}
                    <code className="font-mono text-xs">{current.base_branch}</code>?
                  </span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={busy || loadingDiff || !canMergeRun || !diffPreview?.can_merge}
                      onClick={handleMerge}
                      className="ui-btn-solid-ok rounded-lg px-3.5 py-1.5 text-sm"
                    >
                      {t("inspector.confirmMergeBtn")}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmAction(null)}
                      className="ui-btn-secondary rounded-lg px-3.5 py-1.5 text-sm"
                    >
                      {t("common.cancel")}
                    </button>
                  </div>
                </div>
                <label className="inline-flex items-center gap-2 text-xs text-[var(--ui-text-secondary)] cursor-pointer">
                  <input
                    type="checkbox"
                    checked={squashMerge}
                    disabled={busy}
                    onChange={(e) => setSquashMerge(e.target.checked)}
                    className="rounded border-[var(--ui-border)]"
                  />
                  {t("inspector.squashConfirmLabel")}
                </label>
              </div>
            )}
            {confirmAction === "discard" && (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[var(--sem-danger-text)]">
                  {t("inspector.confirmDiscardPrefix")}{" "}
                  <code className="font-mono text-xs">{current.branch_name}</code>?
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleDiscard}
                    className="ui-btn-solid-danger rounded-lg px-3.5 py-1.5 text-sm"
                  >
                    {t("inspector.confirmDiscardBtn")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmAction(null)}
                    className="ui-btn-secondary rounded-lg px-3.5 py-1.5 text-sm"
                  >
                    {t("common.cancel")}
                  </button>
                </div>
              </div>
            )}
            {confirmAction === "resolve" && (
              <div className="space-y-2.5">
                <p className="font-semibold text-[var(--sem-warn-text)]">
                  {t("inspector.confirmResolveTitle")}
                </p>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => setResolveMode("dismissed")}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                      resolveMode === "dismissed" ? "ui-pill-active" : "ui-btn-secondary"
                    }`}
                  >
                    {t("inspector.resolveDismissedBtn")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setResolveMode("superseded")}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                      resolveMode === "superseded" ? "ui-pill-active" : "ui-btn-secondary"
                    }`}
                  >
                    {t("inspector.resolveSupersededBtn")}
                  </button>
                </div>
                {resolveMode === "superseded" && (
                  <StyledSelect
                    aria-label={t("inspector.resolveSubSelectAria")}
                    value={resolveSubRunId}
                    onChange={(v) => setResolveSubRunId(v)}
                    className="w-full" size="sm"
                  >
                    <option value="">{t("inspector.resolveUnlinked")}</option>
                    {doneCandidates.map((cand) => (
                      <option key={cand.id} value={cand.id}>
                        {cand.task_title} ({cand.id})
                      </option>
                    ))}
                  </StyledSelect>
                )}
                <input
                  type="text"
                  aria-label={t("inspector.resolveNoteAria")}
                  value={resolveNote}
                  onChange={(e) => setResolveNote(e.target.value)}
                  className="ui-input w-full px-3 py-2 text-xs"
                  placeholder={t("inspector.resolveNotePlaceholder")}
                />
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleResolveFailed}
                    className="ui-btn-primary rounded-lg px-3.5 py-1.5 text-xs"
                  >
                    {t("inspector.confirmResolveBtn")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmAction(null)}
                    className="ui-btn-secondary rounded-lg px-3.5 py-1.5 text-xs"
                  >
                    {t("common.cancel")}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {notice && (
          <div className="border-b border-[var(--sem-ok-border)] bg-[var(--sem-ok-bg)] px-5 py-2.5 text-sm text-[var(--sem-ok-text)]">
            {notice}
          </div>
        )}
        {error && (
          <div className="border-b border-[var(--sem-danger-border)] bg-[var(--sem-danger-bg)] px-5 py-2.5 text-sm text-[var(--sem-danger-text)]">
            {error}
          </div>
        )}

        {/* Unclipped Metadata strip */}
        <div className="space-y-1.5 border-b border-[var(--ui-border)] bg-[var(--ui-inset)] px-5 py-3 text-xs text-[var(--ui-text-secondary)]">
          <div className="break-all">
            <Terminal className="mr-1.5 inline h-3.5 w-3.5 text-[var(--ui-text-muted)]" />
            <code className="font-mono text-[var(--ui-text)]">
              {current.command_preview || "-"}
            </code>
          </div>
          {current.branch_name ? (
            <div className="font-mono text-[var(--sem-ok-text)] break-all">
              <GitBranch className="mr-1.5 inline h-3.5 w-3.5" />
              {current.base_branch} → {current.branch_name}
            </div>
          ) : (
            <div>{t("inspector.isolationPrefix", { isolation: current.isolation })}</div>
          )}
          {(current.superseded_by_run_id || current.supersedes_run_id || current.resolution_note) && (
            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              {current.superseded_by_run_id && (
                <button
                  type="button"
                  onClick={() => onOpenRunById?.(current.superseded_by_run_id!)}
                  className="inline-flex items-center gap-1 rounded-md tone-info px-2 py-1 font-mono text-[11px] font-semibold hover:opacity-90 transition"
                >
                  <Link2 className="h-3 w-3" />
                  {current.resolution_status === "retried"
                    ? t("inspector.linkRetry")
                    : t("inspector.linkSupersededBy")}{" "}
                  {current.superseded_by_run_id}
                  <ArrowUpRight className="h-3 w-3" />
                </button>
              )}
              {current.supersedes_run_id && (
                <button
                  type="button"
                  onClick={() => onOpenRunById?.(current.supersedes_run_id!)}
                  className="inline-flex items-center gap-1 rounded-md tone-accent px-2 py-1 font-mono text-[11px] font-semibold hover:opacity-90 transition"
                >
                  <Link2 className="h-3 w-3" />
                  {t("inspector.linkSupersedes")} {current.supersedes_run_id}
                  <ArrowUpRight className="h-3 w-3" />
                </button>
              )}
              {current.resolution_note && (
                <span className="text-[var(--ui-text-secondary)]">
                  · {current.resolution_note}
                </span>
              )}
            </div>
          )}
          {threadTurns.length > 1 && (
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5 rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface)] px-2.5 py-2">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-[var(--ui-text-secondary)] mr-1">
                <Layers className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
                {t("inspector.threadLabel", { count: threadTurns.length })}
              </span>
              {threadTurns.map((turn, idx) => {
                const isSelected = turn.id === current.id;
                const isLatest = turn.id === latestThreadTurn.id;
                return (
                  <button
                    key={turn.id}
                    type="button"
                    aria-current={isSelected ? "step" : undefined}
                    onClick={() => {
                      if (!isSelected) onOpenRunById?.(turn.id);
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 font-mono text-[11px] font-semibold transition ${
                      isSelected
                        ? "ui-pill-active"
                        : `${getRunStatusTone(turn)} hover:opacity-90`
                    }`}
                    title={`${turn.id} · ${formatStatusLabel(turn.status)}`}
                  >
                    <span>{t("inspector.threadTurnPill", { num: idx + 1 })}</span>
                    {isLatest && (
                      <span className="rounded bg-black/15 px-1 py-px text-[9px] uppercase tracking-wider">
                        {t("inspector.threadTipBadge")}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
          {treeBudget && treeBudget.max_budget_usd !== null && (
            <div className="mt-1.5 rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface)] px-3 py-2">
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--ui-text)]">
                  <Coins className="h-3.5 w-3.5 text-[var(--sem-warn-text)]" />
                  {t("inspector.missionBudget")}
                </span>
                <span
                  className={`font-mono font-bold tabular-nums ${
                    treeBudget.status === "exceeded"
                      ? "text-[var(--sem-danger-text)]"
                      : treeBudget.status === "warning"
                        ? "text-[var(--sem-warn-text)]"
                        : "text-[var(--sem-ok-text)]"
                  }`}
                >
                  ${treeBudget.spent_usd.toFixed(4)} / ${treeBudget.max_budget_usd.toFixed(2)} ({treeBudget.pct}%)
                </span>
              </div>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[var(--ui-surface-2)]">
                <div
                  className={`h-full rounded-full transition-all ${
                    treeBudget.status === "exceeded"
                      ? "bg-[var(--sem-danger-bar)]"
                      : treeBudget.status === "warning"
                        ? "bg-[var(--sem-warn-bar)]"
                        : "bg-[var(--sem-ok-bar)]"
                  }`}
                  style={{ width: `${Math.min(100, treeBudget.pct)}%` }}
                />
              </div>
            </div>
          )}
        </div>

        </div>
        {/* Tabs */}
        <div className="flex shrink-0 gap-1 overflow-x-auto border-b border-[var(--ui-border)] px-5 pt-2 text-sm">
          {(
            [
              ["stream", t("inspector.tabStream", { count: events.length })],
              ["summary", t("inspector.tabSummary")],
              ["diff", t("inspector.tabDiff")],
              ["resume", t("inspector.tabResume")],
              ["postmortem", t("inspector.tabPostmortem")],
            ] as Array<[DrawerTab, string]>
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`border-b-2 px-3.5 py-2.5 font-medium whitespace-nowrap transition ${
                tab === id
                  ? "border-[var(--ui-accent)] text-[var(--ui-text)]"
                  : "border-transparent text-[var(--ui-text-muted)] hover:text-[var(--ui-text)]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* Body */}
        {tab === "stream" && isActiveRunStatus(current.status) && (
          <div className="flex items-center justify-between gap-2 border-b border-[var(--ui-border)] px-5 py-1 text-xs">
            <span className="text-[var(--ui-text-secondary)]">
              {lastEvent
                ? t("inspector.latestEvent", { time: new Date(lastEvent.ts).toLocaleTimeString(locale, { hour12: false }) })
                : t("inspector.waitingEvents")}
            </span>
            <button type="button" aria-pressed={followEvents} onClick={() => setFollowEvents((v) => !v)}
              className={`inline-flex min-h-9 items-center gap-1.5 rounded-lg px-2 font-semibold ${followEvents ? "ui-pill-active" : "ui-btn-secondary"}`}>
              <ChevronDown className="h-4 w-4" aria-hidden="true" />
              {t("inspector.followEvents")}
            </button>
          </div>
        )}
        <div
          key={`${current.id}-${tab}`}
          ref={bodyRef}
          onScroll={(event) => {
            const el = event.currentTarget;
            positions.current[tab] = el.scrollTop;
            if (tab === "stream" && followEvents && el.scrollHeight - el.scrollTop - el.clientHeight > 24) {
              setFollowEvents(false);
            }
          }}
          className="min-h-0 flex-1 overflow-y-auto p-5 text-sm [overflow-wrap:anywhere]"
        >
          {tab === "stream" && (
            <div className="space-y-2.5">
              {events.length === 0 ? (
                <p className="text-[var(--ui-text-muted)]">{t("inspector.noEvents")}</p>
              ) : (
                events.map((ev) => (
                  <div
                    key={ev.id}
                    className={`rounded-xl px-3.5 py-2.5 ${
                      ev.kind === "error" || ev.kind === "stderr"
                        ? "tone-danger"
                        : ev.kind === "warning"
                          ? "tone-warn"
                          : ev.kind === "subagent_spawn"
                            ? "tone-accent"
                            : "ui-inset text-[var(--ui-text)]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 text-xs opacity-75">
                      <span className="font-mono uppercase tracking-wider">
                        #{ev.seq} · {ev.kind}
                      </span>
                      <span className="tabular-nums">
                        {new Date(ev.ts).toLocaleTimeString(locale, { hour12: false })}
                      </span>
                    </div>
                    <p className="mt-1 text-sm font-medium">{ev.title}</p>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "summary" && (
            <div className="space-y-4">
              {showFailure && (
                <div className="tone-danger space-y-2 rounded-xl p-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="inline-flex items-center gap-2 font-semibold">
                      <AlertOctagon className="h-4 w-4" aria-hidden="true" />
                      {current.status === "killed" ? t("inspector.stopped") : t("inspector.runError")}
                    </h4>
                    <button type="button" onClick={() => setTab("postmortem")}
                      className="inline-flex min-h-9 items-center gap-1 rounded-lg px-2 text-xs font-semibold hover:bg-current/10">
                      {t("inspector.openPostmortem")}
                      <ChevronRight className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>
                  {failure && <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed">{failure}</pre>}
                </div>
              )}
              <div>
                <h4 className="mb-1.5 text-sm font-semibold text-[var(--ui-text)]">
                  {t("inspector.promptSent")}
                </h4>
                <pre className="ui-inset whitespace-pre-wrap rounded-xl p-3.5 font-mono text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                  {current.prompt}
                </pre>
              </div>
              {(!showFailure || response) && (
                <div>
                  <h4 className="mb-1.5 text-sm font-semibold text-[var(--ui-text)]">
                    {t("inspector.responseResult")}
                  </h4>
                  <pre className="ui-inset whitespace-pre-wrap rounded-xl p-3.5 font-mono text-xs leading-relaxed text-[var(--ui-text)]">
                    {response || t("inspector.noFinalOutput")}
                  </pre>
                </div>
              )}
            </div>
          )}

          {tab === "diff" && (
            <div className="space-y-4">
              {/* Safe Merge Review Gate Header */}
              {current.branch_name && (() => {
                const isAlreadyMerged = Boolean(
                  diffPreview?.already_merged || current.merged_at || mergedThreadTurn,
                );
                const mergedTarget = diffPreview?.target_branch || current.base_branch || "main";
                return (
                <div className="rounded-xl border border-[var(--ui-border)] bg-[var(--ui-surface-2)] p-3.5 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-[var(--ui-text)]">
                      {isAlreadyMerged || diffPreview?.can_merge ? (
                        <ShieldCheck className="h-4 w-4 text-[var(--sem-ok-text)]" />
                      ) : (
                        <ShieldAlert className="h-4 w-4 text-[var(--sem-warn-text)]" />
                      )}
                      <span>{t("inspector.diffGateTitle")}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => loadDiffPreview(current.id)}
                      disabled={loadingDiff}
                      className="ui-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs"
                    >
                      <RefreshCw className={`h-3 w-3 ${loadingDiff ? "animate-spin" : ""}`} />
                      {t("inspector.refreshDiff")}
                    </button>
                  </div>

                  {diffPreview && (
                    <>
                      <div className="flex flex-wrap gap-2 text-xs">
                        <span className="rounded-md bg-[var(--ui-inset)] px-2 py-1 font-mono text-[var(--ui-text-secondary)]">
                          {diffPreview.total_files}{" "}
                          {diffPreview.total_files === 1
                            ? t("inspector.fileSingular")
                            : t("inspector.filePlural")}
                          {diffPreview.totals_partial ? " (~)" : ""}
                        </span>
                        <span className="rounded-md tone-ok px-2 py-1 font-mono font-semibold">
                          +{diffPreview.total_additions}
                        </span>
                        <span className="rounded-md tone-danger px-2 py-1 font-mono font-semibold">
                          -{diffPreview.total_deletions}
                        </span>
                        {isAlreadyMerged ? (
                          <span className="inline-flex items-center gap-1 rounded-md tone-ok px-2 py-1 font-semibold">
                            <Check className="h-3.5 w-3.5" />
                            {t("inspector.mergedIntoChip", { target: mergedTarget })}
                          </span>
                        ) : (
                          <>
                            <span
                              className={`rounded-md px-2 py-1 font-medium ${
                                diffPreview.repo_clean ? "tone-ok" : "tone-warn"
                              }`}
                            >
                              {diffPreview.repo_clean ? t("inspector.repoClean") : t("inspector.repoDirty")}
                            </span>
                            <span
                              className={`rounded-md px-2 py-1 font-medium ${
                                diffPreview.sensitive_files.length === 0 ? "tone-ok" : "tone-danger"
                              }`}
                            >
                              {diffPreview.sensitive_files.length === 0
                                ? t("inspector.noSensitiveFiles")
                                : t("inspector.sensitiveFilesBlocked", {
                                    count: diffPreview.sensitive_files.length,
                                  })}
                            </span>
                          </>
                        )}
                      </div>

                      {diffPreview.diff_truncated && (
                        <div role="status" className="rounded-lg tone-warn px-3 py-2 text-xs">
                          {t("inspector.diffTruncatedWarning")}
                        </div>
                      )}

                      {!isAlreadyMerged &&
                        ((diffPreview.warning_codes && diffPreview.warning_codes.length > 0) ||
                          diffPreview.warnings.length > 0) && (
                          <div className="space-y-1.5">
                            {(diffPreview.warning_codes && diffPreview.warning_codes.length > 0
                              ? diffPreview.warning_codes.map((item) => {
                                  const p = item.params || {};
                                  switch (item.code) {
                                    case "no_target_branch":
                                      return t("inspector.warnNoTargetBranch");
                                    case "repo_dirty":
                                      return t("inspector.warnRepoDirty");
                                    case "sensitive_files":
                                      return t("inspector.warnSensitiveFiles", { files: String(p.files ?? "") });
                                    case "missing_diff_base":
                                      return t("inspector.warnMissingDiffBase");
                                    case "staged_delete_recreated":
                                      return t("inspector.warnStagedDeleteRecreated", {
                                        files: String(p.files ?? ""),
                                      });
                                    case "run_not_done":
                                      return t("inspector.warnRunNotDone");
                                    case "no_active_worktree":
                                      return t("inspector.warnNoActiveWorktree");
                                    case "active_sibling":
                                      return t("inspector.warnActiveSibling", { runId: String(p.runId ?? "") });
                                    case "newer_turn_done":
                                      return t("inspector.warnNewerTurnDone", { runId: String(p.runId ?? "") });
                                    case "newer_turn_dirty":
                                      return t("inspector.warnNewerTurnDirty", {
                                        runId: String(p.runId ?? ""),
                                        status: String(p.status ?? ""),
                                      });
                                    case "closed_resolution":
                                      return t("inspector.warnClosedResolution", {
                                        resolution: String(p.resolution ?? ""),
                                      });
                                    case "already_merged_lineage":
                                      return t("inspector.warnAlreadyMergedLineage", {
                                        runId: String(p.runId ?? ""),
                                      });
                                    case "active_inplace_run":
                                      return t("inspector.warnActiveInplaceRun", {
                                        runId: String(p.runId ?? ""),
                                      });
                                    case "worktree_state":
                                      return t("inspector.warnWorktreeState", {
                                        detail: String(p.detail ?? item.message),
                                      });
                                    case "pending_git_op":
                                      return t("inspector.warnPendingGitOp", {
                                        detail: String(p.detail ?? item.message),
                                      });
                                    case "repo_status_error":
                                      return t("inspector.warnRepoStatusError", {
                                        detail: String(p.detail ?? item.message),
                                      });
                                    case "diff_cmd_error":
                                      return t("inspector.warnDiffCmdError", {
                                        detail: String(p.detail ?? item.message),
                                      });
                                    case "missing_source_branch":
                                      return t("inspector.warnMissingSourceBranch", {
                                        branch: String(p.branch ?? ""),
                                      });
                                    case "missing_target_branch":
                                      return t("inspector.warnMissingTargetBranch", {
                                        branch: String(p.branch ?? ""),
                                      });
                                    default:
                                      return item.message;
                                  }
                                })
                              : diffPreview.warnings
                            ).map((w, i) => (
                              <div key={i} className="rounded-lg tone-danger px-3 py-2 text-xs">
                                {w}
                              </div>
                            ))}
                          </div>
                        )}

                      {isAlreadyMerged ? (
                        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg tone-ok px-3 py-2 text-xs">
                          <span className="inline-flex items-center gap-1.5 font-medium">
                            <Check className="h-3.5 w-3.5 shrink-0" />
                            {current.worktree_path
                              ? t("inspector.mergedStatusKept", { target: mergedTarget })
                              : t("inspector.mergedStatusCleaned", { target: mergedTarget })}
                          </span>
                          {current.worktree_path && (
                            <button
                              type="button"
                              disabled={busy || !canDiscardRun}
                              onClick={() => setConfirmAction("discard")}
                              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs text-[var(--sem-danger-text)] disabled:opacity-45"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              {t("inspector.discardWithBackup")}
                            </button>
                          )}
                        </div>
                      ) : (
                        !isActiveRunStatus(current.status) && (
                          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--ui-border)] pt-2.5">
                            <label className="inline-flex items-center gap-2 text-xs text-[var(--ui-text-secondary)] cursor-pointer">
                              <input
                                type="checkbox"
                                checked={squashMerge}
                                disabled={busy}
                                onChange={(e) => setSquashMerge(e.target.checked)}
                                className="rounded border-[var(--ui-border)]"
                              />
                              {t("inspector.squashDiffLabel")}
                            </label>
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                disabled={busy || !diffPreview.can_merge || !canMergeRun}
                                onClick={() => setConfirmAction("merge")}
                                title={
                                  canMergeRun
                                    ? t("inspector.approveMergeTitleCan")
                                    : activeSiblingTurn
                                      ? t("inspector.mergeDisabledSiblingActive", { runId: activeSiblingTurn.id })
                                      : !isAbsoluteMergeTip
                                        ? absoluteTipTurn.status === "done"
                                          ? t("inspector.mergeDisabledNonTip", { runId: absoluteTipTurn.id })
                                          : t("inspector.mergeDisabledTouchedWorktree", { runId: absoluteTipTurn.id })
                                        : t("inspector.approveMergeTitleBlocked")
                                }
                                className="ui-btn-solid-ok inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs disabled:opacity-45"
                              >
                                <GitMerge className="h-3.5 w-3.5" />
                                {t("inspector.approveAndMerge")}
                              </button>
                              {current.worktree_path && (
                                <button
                                  type="button"
                                  disabled={busy || !canDiscardRun}
                                  onClick={() => setConfirmAction("discard")}
                                  title={
                                    canDiscardRun
                                      ? t("inspector.discardWithBackup")
                                      : isActiveRunStatus(current.status)
                                        ? t("inspector.resumeBlockedActive")
                                        : activeSiblingTurn
                                          ? t("inspector.discardDisabledSiblingActive", { runId: activeSiblingTurn.id })
                                          : t("inspector.discardDisabledNonTip", { runId: discardTipTurn.id })
                                  }
                                  className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs text-[var(--sem-danger-text)] disabled:opacity-45"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                  {t("inspector.discardWithBackup")}
                                </button>
                              )}
                            </div>
                          </div>
                        )
                      )}
                    </>
                  )}
                </div>
                );
              })()}

              {/* Per-file Collapsible Diff Cards */}
              {diffPreview && diffPreview.files.length > 0 ? (
                <div className="space-y-2.5">
                  {diffPreview.files.map((file) => {
                    const isOpen = expandedDiffFiles.has(file.path);
                    const toggleFile = () => {
                      setExpandedDiffFiles((prev) => {
                        const next = new Set(prev);
                        if (next.has(file.path)) next.delete(file.path);
                        else next.add(file.path);
                        return next;
                      });
                    };
                    return (
                      <div
                        key={file.path}
                        className={`overflow-hidden rounded-xl border ${
                          file.sensitive
                            ? "border-[var(--sem-danger-border)]"
                            : "border-[var(--ui-border)]"
                        } bg-[var(--ui-inset)]`}
                      >
                        <button
                          type="button"
                          onClick={toggleFile}
                          className="flex w-full items-center justify-between gap-2 bg-[var(--ui-surface-2)] px-3.5 py-2.5 text-left hover:opacity-95 transition"
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            {isOpen ? (
                              <ChevronDown className="h-4 w-4 shrink-0 text-[var(--ui-text-muted)]" />
                            ) : (
                              <ChevronRight className="h-4 w-4 shrink-0 text-[var(--ui-text-muted)]" />
                            )}
                            <span
                              className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase ${
                                file.status === "added"
                                  ? "tone-ok"
                                  : file.status === "deleted"
                                    ? "tone-danger"
                                    : "tone-info"
                              }`}
                            >
                              {file.status === "added"
                                ? t("inspector.fileStatusAdded")
                                : file.status === "deleted"
                                  ? t("inspector.fileStatusDeleted")
                                  : t("inspector.fileStatusModified")}
                            </span>
                            <span className="truncate font-mono text-xs font-semibold text-[var(--ui-text)]">
                              {file.path}
                            </span>
                            {file.sensitive && (
                              <span className="rounded tone-danger px-1.5 py-0.5 text-[10px] font-bold">
                                {t("inspector.badgeSensitive")}
                              </span>
                            )}
                            {file.truncated && (
                              <span className="rounded tone-warn px-1.5 py-0.5 text-[10px] font-bold">
                                {t("inspector.badgeTruncated")}
                              </span>
                            )}
                          </div>
                          <div className="flex shrink-0 items-center gap-2 font-mono text-xs tabular-nums">
                            <span className="text-[var(--diff-add)]">+{file.additions}</span>
                            <span className="text-[var(--diff-del)]">-{file.deletions}</span>
                          </div>
                        </button>
                        {isOpen && (
                          <pre className="max-h-80 overflow-auto border-t border-[var(--ui-border)] p-3 font-mono text-xs leading-relaxed">
                            {file.patch.split("\n").map((line, i) => (
                              <div
                                key={i}
                                className={
                                  line.startsWith("+") && !line.startsWith("+++")
                                    ? "bg-emerald-500/8 text-[var(--diff-add)]"
                                    : line.startsWith("-") && !line.startsWith("---")
                                      ? "bg-rose-500/8 text-[var(--diff-del)]"
                                      : line.startsWith("@@")
                                        ? "text-[var(--diff-hunk)] font-semibold"
                                        : "text-[var(--ui-text-muted)]"
                                }
                              >
                                {line}
                              </div>
                            ))}
                          </pre>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : current.git_diff_stat ? (
                <>
                  <pre className="ui-inset overflow-x-auto rounded-xl p-3.5 font-mono text-xs text-[var(--sem-ok-text)]">
                    {current.git_diff_stat}
                  </pre>
                  <pre className="ui-inset overflow-x-auto rounded-xl p-3.5 font-mono text-xs leading-relaxed">
                    {(current.git_diff || "").split("\n").map((line, i) => (
                      <div
                        key={i}
                        className={
                          line.startsWith("+") && !line.startsWith("+++")
                            ? "text-[var(--diff-add)]"
                            : line.startsWith("-") && !line.startsWith("---")
                              ? "text-[var(--diff-del)]"
                              : line.startsWith("@@")
                                ? "text-[var(--diff-hunk)]"
                                : "text-[var(--ui-text-muted)]"
                        }
                      >
                        {line}
                      </div>
                    ))}
                  </pre>
                </>
              ) : (
                <div className="ui-inset rounded-xl p-8 text-center text-sm text-[var(--ui-text-muted)]">
                  <FileDiff className="mx-auto mb-2 h-8 w-8 opacity-60" />
                  {t("inspector.noGitChanges", { isolation: current.isolation })}
                </div>
              )}
            </div>
          )}

          {tab === "resume" && (
            <div className="space-y-4">
              {threadTurns.length > 1 && (
                <div className="space-y-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--ui-text-muted)]">
                    {t("inspector.threadHistoryTitle", { count: threadTurns.length })}
                  </h4>
                  <div className="space-y-2">
                    {threadTurns.map((turn, idx) => {
                      const isCurr = turn.id === current.id;
                      const outcome = getRunOutcome(turn, turn.auto_triage?.root_cause);
                      return (
                        <button
                          key={turn.id}
                          type="button"
                          onClick={() => {
                            if (!isCurr) onOpenRunById?.(turn.id);
                          }}
                          className={`w-full rounded-xl border p-3 text-left transition ${
                            isCurr
                              ? "border-[var(--ui-accent)] bg-[var(--ui-surface-2)]"
                              : "border-[var(--ui-border)] bg-[var(--ui-inset)] hover:border-[var(--ui-accent)]"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <span className="font-mono font-semibold text-[var(--ui-text)]">
                              {t("inspector.threadTurnHeader", { num: idx + 1, id: turn.id })}
                            </span>
                            <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${getRunStatusTone(turn)}`}>
                              {formatStatusLabel(turn.status)}
                            </span>
                          </div>
                          {turn.prompt && (
                            <p className="mt-1.5 line-clamp-2 font-mono text-[11px] text-[var(--ui-text-secondary)]">
                              {turn.prompt}
                            </p>
                          )}
                          {outcome.failure && (
                            <p className="mt-1 line-clamp-2 text-xs text-[var(--sem-danger-text)]">
                              {outcome.failure}
                            </p>
                          )}
                          {outcome.response && (
                            <p className="mt-1 line-clamp-2 text-xs text-[var(--ui-text-muted)]">
                              {outcome.response}
                            </p>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {!canResumeRun ? (
                <div className="rounded-xl tone-warn p-4 text-sm space-y-2.5">
                  <p className="font-semibold">
                    {!current.provider_session_id
                      ? t("inspector.resumeNoSession")
                      : isActiveRunStatus(current.status)
                        ? t("inspector.resumeBlockedActive")
                        : isResolvedFailure
                          ? t("inspector.resumeBlockedClosed", {
                              status:
                                current.resolution_status === "superseded"
                                  ? t("resolution.superseded")
                                  : t("resolution.dismissed"),
                            })
                          : current.resolution_status === "retried" && hasActiveOrDoneSub
                            ? t("inspector.resumeBlockedRetried")
                            : activeSiblingTurn
                              ? t("inspector.resumeBlockedSiblingActive", { runId: activeSiblingTurn.id })
                              : !isResumeTip
                                ? t("inspector.resumeBlockedNotTip", {
                                    runId: (newerChildTurn || latestThreadTurn).id,
                                  })
                                : current.isolation === "worktree" && mergedThreadTurn
                                  ? t("inspector.resumeBlockedMerged", { runId: mergedThreadTurn.id })
                                  : current.isolation === "worktree" && isWorktreeDiscarded
                                    ? t("inspector.resumeBlockedDiscarded")
                                    : budgetExceeded
                                      ? t("inspector.resumeBlockedBudget")
                                      : activeInplaceConflict
                                        ? t("inspector.resumeBlockedInplace", {
                                            runId: activeInplaceConflict.id,
                                          })
                                        : t("inspector.resumeBlockedRetried")}
                  </p>
                  <p className="text-xs opacity-90 leading-relaxed">
                    {!current.provider_session_id
                      ? t("inspector.resumeNoSessionHint")
                      : t("inspector.resumeBlockedHint")}
                  </p>
                  {(activeSiblingTurn ||
                    (!isResolvedFailure &&
                      !isResumeTip &&
                      latestTurnIdx > currentTurnIdx)) && (
                    <button
                      type="button"
                      onClick={() =>
                        onOpenRunById?.((activeSiblingTurn || newerChildTurn || latestThreadTurn).id)
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg tone-info px-3 py-1.5 font-mono text-xs font-semibold hover:opacity-90 transition"
                    >
                      {t("inspector.openLatestTurn", {
                        runId: (activeSiblingTurn || newerChildTurn || latestThreadTurn).id,
                      })}
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </button>
                  )}
                  {current.superseded_by_run_id && (
                    <button
                      type="button"
                      onClick={() => onOpenRunById?.(current.superseded_by_run_id!)}
                      className="inline-flex items-center gap-1.5 rounded-lg tone-info px-3 py-1.5 font-mono text-xs font-semibold hover:opacity-90 transition"
                    >
                      {t("inspector.openSubstituteRun", { runId: current.superseded_by_run_id })}
                      <ArrowUpRight className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              ) : (
                <>
                  <p className="text-sm leading-relaxed text-[var(--ui-text-secondary)]">
                    {t("inspector.resumeNativeBefore")}{" "}
                    <code className="rounded bg-[var(--ui-surface-2)] px-1.5 py-0.5 font-mono text-xs text-[var(--ui-accent-text)]">
                      {current.provider_session_id}
                    </code>
                    {t("inspector.resumeNativeAfter")}
                  </p>
                  <textarea
                    rows={5}
                    disabled={busy}
                    aria-label={t("inspector.resumeAria")}
                    value={resumePrompt}
                    onChange={(e) => {
                      const next = e.target.value;
                      setResumePrompt(next);
                      setThreadResumeDraft(threadRootId, next);
                    }}
                    placeholder={t("inspector.resumePlaceholder")}
                    className="ui-input w-full p-3.5 disabled:opacity-60"
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      disabled={busy || !resumePrompt.trim()}
                      onClick={handleResume}
                      className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm"
                    >
                      <Play className="h-4 w-4" />
                      {t("inspector.resumeSubmit")}
                    </button>
                    {resumePrompt.trim().length > 0 && (
                      <span role="status" className="text-xs text-[var(--ui-text-muted)]">
                        {t("inspector.threadDraftSaved")}
                      </span>
                    )}
                  </div>
                </>
              )}
            </div>
          )}

          {tab === "postmortem" && (
            <div className="space-y-4">
              {!effectiveTriage ? (
                <div className="ui-inset rounded-xl p-6 text-center">
                  <p className="text-sm text-[var(--ui-text-secondary)]">
                    {t("inspector.pmEmptyBefore")}{" "}
                    <code className="font-mono text-xs text-[var(--ui-text)]">AGENTS.md</code>.
                  </p>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handlePostMortem(false)}
                    className="ui-btn-solid-warn mt-4 inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm"
                  >
                    <AlertOctagon className="h-4 w-4" />
                    {t("inspector.pmGenerateNow")}
                  </button>
                </div>
              ) : (
                <>
                  <div className="rounded-xl border border-[var(--sem-warn-border)] bg-[var(--sem-warn-bg)] p-4 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h4 className="text-xs font-bold uppercase tracking-wider text-[var(--sem-warn-text)]">
                        {pmReport ? t("inspector.pmRootCauseTitle") : t("inspector.pmAutoTriageTitle")}
                      </h4>
                      {effectiveTriage.failure_category && (
                        <span className="rounded-md bg-[var(--ui-surface)] px-2 py-0.5 font-mono text-[11px] font-semibold text-[var(--ui-text)]">
                          {effectiveTriage.failure_category}
                        </span>
                      )}
                    </div>
                    <p className="text-sm leading-relaxed text-[var(--ui-text)]">
                      {effectiveTriage.root_cause}
                    </p>
                    {effectiveTriage.recommendation && (
                      <p className="rounded-lg bg-[var(--ui-surface)]/80 px-3 py-2 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                        <strong>{t("inspector.pmRecommendation")}</strong> {effectiveTriage.recommendation}
                      </p>
                    )}
                    {effectiveTriage.suggested_retry_command && (
                      <div className="rounded-lg bg-[var(--ui-inset)] px-3 py-2 font-mono text-[11px] text-[var(--ui-text-secondary)] break-all">
                        {effectiveTriage.suggested_retry_command}
                      </div>
                    )}
                  </div>
                  {(effectiveTriage.errors || []).length > 0 && (
                    <div>
                      <h4 className="mb-1.5 text-sm font-semibold text-[var(--ui-text)]">
                        {t("inspector.pmCapturedErrors")}
                      </h4>
                      <ul className="ui-inset space-y-1.5 rounded-xl p-3.5 font-mono text-xs text-[var(--sem-danger-text)]">
                        {(effectiveTriage.errors || []).map((e, i) => (
                          <li key={i}>• {e}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  <div>
                    <h4 className="mb-1.5 text-sm font-semibold text-[var(--ui-text)]">
                      {t("inspector.pmProposedRule")}
                    </h4>
                    <textarea
                      rows={4}
                      aria-label={t("inspector.pmProposedRuleAria")}
                      value={ruleDraft || effectiveTriage.suggested_rule_snippet || ""}
                      onChange={(e) => setRuleDraft(e.target.value)}
                      className="ui-input w-full p-3.5 font-mono text-xs"
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={handleSaveLesson}
                      className="ui-btn-solid-ok inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm"
                    >
                      {lessonSaved ? <Check className="h-4 w-4" /> : <Save className="h-4 w-4" />}
                      {lessonSaved ? t("inspector.pmLessonSavedBtn") : t("inspector.pmSaveLessonBtn")}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handlePostMortem(false)}
                      className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm"
                    >
                      <RefreshCw className="h-4 w-4" />
                      {t("inspector.pmRegenerateBtn")}
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
