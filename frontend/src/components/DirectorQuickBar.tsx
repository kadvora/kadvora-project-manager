import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Cpu,
  Eye,
  GitBranch,
  GitMerge,
  Loader2,
  Send,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import { api } from "../api";
import {
  QUICK_BAR_ROLES,
  type TriageIsolation,
  type TriageRole,
  triageDirectorPrompt,
} from "../directorTriage";
import { useI18n } from "../i18n";
import {
  formatModelName,
  formatProviderShortLabel,
  formatRoleName,
  getProviderTheme,
} from "../officeData";
import {
  PENDING_MERGE_WARN_THRESHOLD,
  getPendingMergeRuns,
  isExecutingRunStatus,
} from "../officeLayout";
import type { ProjectRecord, ProviderStatus, RunRecord } from "../types";
import type { HirePreset } from "./DelegateModal";
import { ProjectIcon } from "./ProjectIcon";
import { StyledSelect } from "./StyledSelect";

interface QuickDispatchReceipt {
  runId: string;
  taskTitle: string;
  runStatus: string;
  providerId: string;
  roleName: string;
  isolation: string;
}

interface QuickBarSharedState {
  prompt: string;
  localProjectId: string;
  roleOverride: TriageRole | null;
  isolationOverride: TriageIsolation | null;
  providerOverride: string | null;
  inFlight: boolean;
  receipt: QuickDispatchReceipt | null;
  error: string | null;
}

let sharedState: QuickBarSharedState = {
  prompt: "",
  localProjectId: "",
  roleOverride: null,
  isolationOverride: null,
  providerOverride: null,
  inFlight: false,
  receipt: null,
  error: null,
};

const storeListeners = new Set<() => void>();

function notifyStore(): void {
  for (const fn of storeListeners) fn();
}

function updateSharedState(patch: Partial<QuickBarSharedState>): void {
  sharedState = { ...sharedState, ...patch };
  notifyStore();
}

function subscribeQuickBar(listener: () => void): () => void {
  storeListeners.add(listener);
  return () => storeListeners.delete(listener);
}

function getQuickBarSnapshot(): QuickBarSharedState {
  return sharedState;
}

/**
 * Clear the Quick Bar draft and manual overrides (e.g., after launching via "Advanced options" modal).
 */
export function clearQuickBarDraft(): void {
  updateSharedState({
    prompt: "",
    roleOverride: null,
    isolationOverride: null,
    providerOverride: null,
    error: null,
  });
}

interface DirectorQuickBarProps {
  projects: ProjectRecord[];
  providers: ProviderStatus[];
  runs: RunRecord[];
  allRuns?: RunRecord[];
  selectedProjectId: string;
  onOpenRunById?: (runId: string) => void;
  onInspectDiff?: (run: RunRecord) => void;
  onOpenAdvanced?: (preset: HirePreset) => void;
  onRefresh: () => void;
  className?: string;
}

export function DirectorQuickBar({
  projects,
  providers,
  runs,
  allRuns,
  selectedProjectId,
  onOpenRunById,
  onInspectDiff,
  onOpenAdvanced,
  onRefresh,
  className = "",
}: DirectorQuickBarProps) {
  const { lang, t } = useI18n();
  const state = useSyncExternalStore(subscribeQuickBar, getQuickBarSnapshot);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Keep local target project valid when projects list loads or changes
  useEffect(() => {
    if (selectedProjectId) return;
    if (projects.length > 0 && !projects.some((p) => p.id === state.localProjectId)) {
      updateSharedState({ localProjectId: projects[0].id });
    }
  }, [selectedProjectId, projects, state.localProjectId]);

  const targetProject = useMemo(() => {
    const chosenId = selectedProjectId || state.localProjectId;
    return projects.find((p) => p.id === chosenId) || projects[0] || null;
  }, [projects, selectedProjectId, state.localProjectId]);

  const availableProviders = useMemo(
    () => providers.filter((p) => p.available),
    [providers],
  );
  const selectableProviders = availableProviders.length > 0 ? availableProviders : providers;

  // Live deterministic local triage (<5ms, $0) aware of role override & active title collisions
  const triagePool = allRuns ?? runs;
  const autoPlan = useMemo(
    () =>
      triageDirectorPrompt(state.prompt, providers, triagePool, {
        roleOverride: state.roleOverride,
        targetProjectId: targetProject?.id,
      }),
    [state.prompt, providers, triagePool, state.roleOverride, targetProject?.id],
  );

  const effectiveRole: TriageRole = state.roleOverride ?? autoPlan.roleName;
  const effectiveProviderObj = useMemo(() => {
    const desiredId = state.providerOverride ?? autoPlan.providerId;
    return (
      selectableProviders.find((p) => p.id === desiredId) ||
      selectableProviders[0] ||
      null
    );
  }, [state.providerOverride, autoPlan.providerId, selectableProviders]);

  const isSelectedProviderApi = effectiveProviderObj?.kind === "api";
  const isSecurityRole = effectiveRole === "security";
  const isReadonlyLocked = isSelectedProviderApi || isSecurityRole;
  const effectiveIsolation: TriageIsolation = isReadonlyLocked
    ? "readonly"
    : (state.isolationOverride ?? autoPlan.isolation);
  const effectiveProviderId = effectiveProviderObj?.id || autoPlan.providerId;
  const effectiveModel = effectiveProviderObj?.default_model || autoPlan.model;

  // True global operational concurrency counters (never understated when filtered to 1 project)
  const { runningCount, queuedCount } = useMemo(() => {
    let running = 0;
    let queued = 0;
    for (const r of triagePool) {
      if (isExecutingRunStatus(r.status)) running += 1;
      else if (r.status === "queued") queued += 1;
    }
    return { runningCount: running, queuedCount: queued };
  }, [triagePool]);

  const pendingMergeRuns = useMemo(
    () => getPendingMergeRuns(triagePool, targetProject?.id),
    [triagePool, targetProject?.id],
  );
  const showPendingWarn =
    pendingMergeRuns.length >= PENDING_MERGE_WARN_THRESHOLD && effectiveIsolation === "worktree";

  const trimmedPrompt = state.prompt.trim();
  const hasTyped = trimmedPrompt.length >= 3;
  const canSubmit =
    trimmedPrompt.length >= 6 &&
    Boolean(targetProject) &&
    availableProviders.length > 0 &&
    !state.inFlight;

  function updatePrompt(next: string) {
    updateSharedState({
      prompt: next,
      error: state.error ? null : state.error,
    });
  }

  function handleOpenAdvanced() {
    if (!onOpenAdvanced) return;
    onOpenAdvanced({
      role: effectiveRole,
      provider: effectiveProviderId,
      isolation: effectiveIsolation,
      taskTitle: autoPlan.taskTitle || undefined,
      prompt: trimmedPrompt || undefined,
      projectPath: targetProject?.root_path,
      fromQuickBar: true,
    });
  }

  async function handleDispatch() {
    if (!canSubmit || sharedState.inFlight || !targetProject) return;
    const finalTitle = autoPlan.taskTitle || trimmedPrompt.slice(0, 72);
    const finalPrompt = trimmedPrompt;
    const roleSnapshot = effectiveRole;
    const isolationSnapshot = effectiveIsolation;
    const providerSnapshot = effectiveProviderId;

    updateSharedState({ inFlight: true, error: null, receipt: null });
    try {
      const res = await api.createRun({
        provider: providerSnapshot,
        model: effectiveModel || undefined,
        effort:
          providerSnapshot === "codex"
            ? undefined
            : effectiveProviderObj?.default_effort || undefined,
        isolation: isolationSnapshot,
        role_name: roleSnapshot,
        project_path: targetProject.root_path,
        task_title: finalTitle,
        prompt: finalPrompt,
        caller_label: t("quickBar.callerLabel"),
      });
      const stillMatchesSubmitted = sharedState.prompt.trim() === finalPrompt;
      updateSharedState({
        inFlight: false,
        prompt: stillMatchesSubmitted ? "" : sharedState.prompt,
        roleOverride: stillMatchesSubmitted ? null : sharedState.roleOverride,
        isolationOverride: stillMatchesSubmitted ? null : sharedState.isolationOverride,
        providerOverride: stillMatchesSubmitted ? null : sharedState.providerOverride,
        receipt: {
          runId: res.run_id || "",
          taskTitle: finalTitle,
          runStatus: res.run_status || res.status || "queued",
          providerId: providerSnapshot,
          roleName: roleSnapshot,
          isolation: isolationSnapshot,
        },
      });
      // Always refresh global app state even if user switched tabs mid-flight
      onRefresh();
      if (mountedRef.current) {
        window.requestAnimationFrame(() => textareaRef.current?.focus());
      }
    } catch (err) {
      updateSharedState({
        inFlight: false,
        error: err instanceof Error ? err.message : t("quickBar.errorDispatch"),
      });
    }
  }

  const hasManualOverride = Boolean(
    state.roleOverride || state.isolationOverride || state.providerOverride,
  );

  return (
    <section
      aria-label={t("quickBar.sectionAria")}
      className={`ui-card rounded-2xl px-4 py-3.5 ${className}`}
    >
      {/* Top operational row: heading + target project selector + live global concurrency readout */}
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--ui-text)]">
            <Sparkles className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
            {t("quickBar.heading")}
          </span>
          {projects.length > 0 ? (
            selectedProjectId && targetProject ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-2.5 py-0.5 text-xs font-medium text-[var(--ui-text-secondary)] max-w-[220px] truncate">
                <ProjectIcon project={targetProject} size="xs" />
                <span className="truncate">{targetProject.name}</span>
              </span>
            ) : (
              <label className="inline-flex items-center gap-1.5 text-xs text-[var(--ui-text-muted)]">
                <ProjectIcon project={targetProject} size="xs" />
                <StyledSelect
                  aria-label={t("quickBar.projectAria")}
                  value={targetProject?.id || ""}
                  onChange={(v) => updateSharedState({ localProjectId: v })}
                  className="max-w-[210px]"
                  size="sm"
                  options={projects.map((p) => ({ value: p.id, label: p.name }))}
                />
              </label>
            )
          ) : (
            <span className="rounded-full tone-warn px-2.5 py-0.5 text-xs font-medium">
              {t("quickBar.noProjects")}
            </span>
          )}
          {availableProviders.length === 0 && providers.length > 0 && (
            <span className="rounded-full tone-warn px-2.5 py-0.5 text-xs font-medium">
              {t("quickBar.noProviders")}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {pendingMergeRuns.length > 0 && (
            <button
              type="button"
              onClick={() => {
                const first = pendingMergeRuns[0];
                if (onInspectDiff) onInspectDiff(first);
                else onOpenRunById?.(first.id);
              }}
              title={t("quickBar.pendingMergeChipTitle")}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold tabular-nums transition hover:opacity-90 cursor-pointer ${
                pendingMergeRuns.length >= PENDING_MERGE_WARN_THRESHOLD ? "tone-warn" : "tone-info"
              }`}
            >
              <GitMerge className="h-3 w-3 shrink-0" />
              {t("quickBar.pendingMergeChip", { count: pendingMergeRuns.length })}
            </button>
          )}
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--ui-border)] bg-[var(--ui-inset)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--ui-text-secondary)] tabular-nums">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                runningCount > 0 ? "bg-[var(--sem-info-bar)]" : "bg-[var(--ui-text-muted)]"
              }`}
            />
            {t("quickBar.concurrencyStat", { running: runningCount, queued: queuedCount })}
          </span>
          {onOpenAdvanced && (
            <button
              type="button"
              onClick={handleOpenAdvanced}
              aria-label={t("quickBar.advancedBtn")}
              className="ui-btn-ghost inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium"
              title={t("quickBar.advancedTitle")}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">{t("quickBar.advancedBtn")}</span>
            </button>
          )}
        </div>
      </div>

      {isSelectedProviderApi && (
        <p className="text-xs leading-relaxed text-[var(--ui-text-secondary)]">{t("delegate.contextNotice")}</p>
      )}
      {/* Main inline prompt composer + primary dispatch button */}
      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-end">
        <div className="relative flex-1 min-w-0">
          <textarea
            ref={textareaRef}
            rows={2}
            disabled={state.inFlight}
            aria-label={t("quickBar.inputAria")}
            value={state.prompt}
            onChange={(e) => updatePrompt(e.target.value)}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                void handleDispatch();
              }
            }}
            placeholder={t("quickBar.placeholder")}
            className="ui-input block w-full resize-none rounded-xl px-3.5 py-2.5 text-sm leading-snug disabled:opacity-60"
          />
        </div>

        <button
          type="button"
          disabled={!canSubmit}
          onClick={() => void handleDispatch()}
          className="ui-btn-primary inline-flex shrink-0 items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold shadow-xs sm:self-stretch sm:min-w-[168px]"
        >
          {state.inFlight ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              {t("quickBar.submitting")}
            </>
          ) : (
            <>
              <Send className="h-4 w-4" />
              {t("quickBar.dispatchBtn")}
            </>
          )}
        </button>
      </div>

      {/* Live deterministic triage strip (editable role, isolation, provider & generated title preview) */}
      <div className="mt-2.5 flex flex-wrap items-center gap-2 text-xs">
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--ui-text-muted)]">
          {hasManualOverride ? t("quickBar.triageCustom") : t("quickBar.triageAuto")}
        </span>

        {/* Role selector pill */}
        <StyledSelect
          aria-label={t("quickBar.roleAria")}
          value={effectiveRole}
          disabled={state.inFlight}
          onChange={(v) => {
            const nextRole = v as TriageRole;
            updateSharedState({
              roleOverride: nextRole,
              // When switching to/from Security, let isolation recalculate cleanly unless explicitly locked
              isolationOverride: nextRole === "security" ? "readonly" : null,
            });
          }}
          size="sm"
          options={QUICK_BAR_ROLES.map((r) => ({ value: r, label: formatRoleName(r, lang) }))}
        />

        {/* Isolation quick toggle (worktree vs readonly; locked to readonly for API providers & Security SOC) */}
        <button
          type="button"
          disabled={state.inFlight || isReadonlyLocked}
          onClick={() =>
            updateSharedState({
              isolationOverride: effectiveIsolation === "worktree" ? "readonly" : "worktree",
            })
          }
          title={
            isSelectedProviderApi
              ? t("quickBar.isolationApiLocked")
              : isSecurityRole
                ? t("quickBar.isolationSecurityLocked")
                : effectiveIsolation === "worktree"
                  ? t("quickBar.isolationWorktreeHint")
                  : t("quickBar.isolationReadonlyHint")
          }
          className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-semibold transition disabled:opacity-65 ${
            effectiveIsolation === "worktree" ? "tone-ok" : "tone-info"
          }`}
        >
          {effectiveIsolation === "worktree" ? (
            <GitBranch className="h-3.5 w-3.5" />
          ) : (
            <Eye className="h-3.5 w-3.5" />
          )}
          {effectiveIsolation === "worktree"
            ? t("quickBar.isolationWorktree")
            : t("quickBar.isolationReadonly")}
        </button>

        {/* Provider compact selector with WCAG 2.4.7 visible keyboard focus ring */}
        {selectableProviders.length > 0 && (
          <label className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--ui-border)] bg-[var(--ui-inset)] px-2 py-0.5 text-xs focus-within:border-[var(--ui-accent)] focus-within:ring-2 focus-within:ring-[var(--ui-accent)]/40">
            <Cpu className="h-3 w-3 shrink-0 text-[var(--ui-text-muted)]" />
            <StyledSelect
              aria-label={t("quickBar.providerAria")}
              value={effectiveProviderId}
              disabled={state.inFlight}
              onChange={(v) => updateSharedState({ providerOverride: v })}
              className="max-w-[210px]"
              variant="ghost"
              size="sm"
              menuMinWidth={240}
              options={selectableProviders.map((p) => ({
                value: p.id,
                label: formatProviderShortLabel(p.id, lang),
                description: p.default_model
                  ? formatModelName(p.default_model, p.id)
                  : undefined,
                accent: getProviderTheme(p.id).accent,
              }))}
            />
          </label>
        )}

        {/* Live specific task title preview — wraps to full line cleanly on narrow 390px screens */}
        {hasTyped && autoPlan.taskTitle && (
          <span
            className="min-w-[12rem] basis-full truncate text-[11px] text-[var(--ui-text-muted)] sm:basis-auto sm:flex-1"
            title={autoPlan.taskTitle}
          >
            {t("quickBar.titlePreview")}{" "}
            <strong className="font-medium text-[var(--ui-text-secondary)]">
              {autoPlan.taskTitle}
            </strong>
          </span>
        )}

        {hasManualOverride && (
          <button
            type="button"
            onClick={() =>
              updateSharedState({
                roleOverride: null,
                isolationOverride: null,
                providerOverride: null,
              })
            }
            className="text-[11px] font-medium text-[var(--ui-accent-text)] hover:underline"
          >
            {t("quickBar.resetAuto")}
          </button>
        )}
      </div>

      {/* Soft guardrail warning when >= 5 unmerged worktrees accumulate in target project */}
      {showPendingWarn && (
        <div
          role="status"
          className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--sem-warn-border)] bg-[var(--sem-warn-bg)] px-3 py-2 text-xs text-[var(--sem-warn-text)]"
        >
          <div className="flex items-start gap-2 min-w-0">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <div className="min-w-0">
              <div className="font-semibold">
                {t("quickBar.pendingWarnTitle", { count: pendingMergeRuns.length })}
              </div>
              <div className="text-[11px] opacity-90">{t("quickBar.pendingWarnDesc")}</div>
            </div>
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                const first = pendingMergeRuns[0];
                if (onInspectDiff) onInspectDiff(first);
                else onOpenRunById?.(first.id);
              }}
              className="inline-flex items-center gap-1 rounded-md border border-current/30 px-2.5 py-1 text-[11px] font-semibold hover:bg-current/10 transition cursor-pointer"
            >
              <GitMerge className="h-3 w-3" />
              {t("quickBar.pendingWarnReview")}
            </button>
            <button
              type="button"
              onClick={() => updateSharedState({ isolationOverride: "readonly" })}
              className="inline-flex items-center gap-1 rounded-md border border-current/25 px-2.5 py-1 text-[11px] font-medium hover:bg-current/10 transition cursor-pointer"
            >
              <Eye className="h-3 w-3" />
              {t("quickBar.pendingWarnSwitchReadonly")}
            </button>
          </div>
        </div>
      )}

      {/* Always-mounted live region for reliable screen-reader receipt announcements */}
      <div aria-live="polite" aria-atomic="true">
        {state.receipt && (
          <div
            role="status"
            className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--sem-ok-border)] bg-[var(--sem-ok-bg)] px-3 py-2 text-xs text-[var(--sem-ok-text)]"
          >
            <div className="flex items-center gap-2 min-w-0">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span className="truncate">
                {state.receipt.runStatus === "queued"
                  ? t("quickBar.receiptQueued", {
                      title: state.receipt.taskTitle,
                      role: formatRoleName(state.receipt.roleName, lang),
                    })
                  : t("quickBar.receiptStarted", {
                      title: state.receipt.taskTitle,
                      role: formatRoleName(state.receipt.roleName, lang),
                    })}
              </span>
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              {state.receipt.runId && onOpenRunById && (
                <button
                  type="button"
                  onClick={() => onOpenRunById(state.receipt!.runId)}
                  className="inline-flex items-center gap-1 rounded-md border border-current/25 px-2 py-1 font-mono text-[11px] font-semibold hover:bg-current/10 transition"
                >
                  {t("quickBar.openRun", { runId: state.receipt.runId })}
                  <ArrowUpRight className="h-3 w-3" />
                </button>
              )}
              <button
                type="button"
                onClick={() => updateSharedState({ receipt: null })}
                aria-label={t("common.close")}
                className="rounded-md p-1.5 hover:bg-current/10 transition"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>

      {state.error && (
        <div
          role="alert"
          className="mt-2.5 flex items-center justify-between gap-2 rounded-xl border border-[var(--sem-danger-border)] bg-[var(--sem-danger-bg)] px-3 py-2 text-xs text-[var(--sem-danger-text)]"
        >
          <span className="min-w-0 break-words">{state.error}</span>
          <button
            type="button"
            onClick={() => updateSharedState({ error: null })}
            aria-label={t("common.close")}
            className="shrink-0 rounded-md p-1.5 hover:bg-current/10 transition"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
    </section>
  );
}
