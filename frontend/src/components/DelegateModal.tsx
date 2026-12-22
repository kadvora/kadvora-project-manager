import { EffortControl } from "./EffortControl";
import { useEffect, useRef, useState } from "react";
import { FolderGit2, KeyRound, Link2, Play, Search, Timer, X } from "lucide-react";
import { effortMode, inheritedAutonomy, validBudget } from "../dispatch";
import { api } from "../api";
import { useModalFocusTrap } from "../hooks/useModalFocusTrap";
import { useI18n } from "../i18n";
import { formatProviderShortLabel, formatRoleName, getProviderTheme } from "../officeData";
import { isActiveRunStatus } from "../officeLayout";
import type { ProjectRecord, ProviderStatus, RunRecord } from "../types";
import { StyledSelect } from "./StyledSelect";

export interface HirePreset {
  role: string;
  provider?: string;
  isolation?: string;
  taskTitle?: string;
  prompt?: string;
  projectPath?: string;
  fromQuickBar?: boolean;
}

interface DiscoveredProject {
  name: string;
  root_path: string;
  is_git: boolean;
  registered: boolean;
}

interface DelegateModalProps {
  open: boolean;
  providers: ProviderStatus[];
  projects: ProjectRecord[];
  selectedProjectId?: string;
  seedRun: RunRecord | null;
  hirePreset?: HirePreset | null;
  onClose: () => void;
  onCreated: (notice?: string) => void;
}

export function DelegateModal({
  open,
  providers,
  projects,
  selectedProjectId,
  seedRun,
  hirePreset,
  onClose,
  onCreated,
}: DelegateModalProps) {
  const { lang, t } = useI18n();
  const availableProviders = providers.filter((p) => p.available);
  const firstProvider = availableProviders[0] || providers[0];
  const [provider, setProvider] = useState(firstProvider?.id || "agy");
  const [model, setModel] = useState(firstProvider?.default_model || "gemini-4-neon-high");
  const [modelFilter, setModelFilter] = useState("");
  const [effort, setEffort] = useState(firstProvider?.default_effort || "high");
  const [isolation, setIsolation] = useState("worktree");
  const [roleName, setRoleName] = useState("worker");
  const [discoveredProjects, setDiscoveredProjects] = useState<DiscoveredProject[]>([]);
  const [customPathMode, setCustomPathMode] = useState(false);
  const [projectPath, setProjectPath] = useState(projects[0]?.root_path || "");
  const [taskTitle, setTaskTitle] = useState("");
  const [prompt, setPrompt] = useState("");
  const [maxBudgetInput, setMaxBudgetInput] = useState("");
  const [timeoutInput, setTimeoutInput] = useState("");
  const [supersedesRunId, setSupersedesRunId] = useState<string | null>(null);
  const [autonomyOverride, setAutonomyOverride] = useState<string>();
  const autonomyProfile = autonomyOverride ?? inheritedAutonomy(projects, projectPath) ?? "inherit";

  function changeDestination(path: string) {
    setProjectPath(path);
    setAutonomyOverride(undefined);
  }
  const [busy, setBusy] = useState(false);
  const [hydratingPrompt, setHydratingPrompt] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const submittingRef = useRef(false);
  const initKeyRef = useRef<string | null>(null);
  const promptEditedRef = useRef(false);
  const dialogRef = useRef<HTMLFormElement | null>(null);
  useModalFocusTrap(dialogRef, open);

  const handleCancelAndClose = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    submittingRef.current = false;
    promptEditedRef.current = false;
    setBusy(false);
    setError(null);
    onClose();
  };

  useEffect(() => {
    if (!open) {
      abortRef.current?.abort();
      abortRef.current = null;
      submittingRef.current = false;
      initKeyRef.current = null;
      setBusy(false);
      setHydratingPrompt(false);
      return;
    }

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") handleCancelAndClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Discover projects under ~/projects whenever the modal opens
  useEffect(() => {
    if (!open) return;
    let active = true;
    api
      .discoverProjects()
      .then((list) => {
        if (!active) return;
        setDiscoveredProjects(list);
        if (list.length > 0) {
          setProjectPath((prev) => prev || list[0].root_path);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [open]);

  const seedRunId = seedRun?.id || "";
  const hirePresetKey = hirePreset
    ? `${hirePreset.role}:${hirePreset.provider || ""}:${hirePreset.isolation || ""}:${hirePreset.projectPath || ""}:${hirePreset.taskTitle || ""}`
    : "";

  useEffect(() => {
    if (!open) return;
    const nextInitKey = `${seedRunId}|${hirePresetKey}|${selectedProjectId || ""}`;
    // Prevent SSE re-renders of `runs` / `seedRun` from wiping user edits while modal is open!
    if (initKeyRef.current === nextInitKey) return;
    initKeyRef.current = nextInitKey;

    submittingRef.current = false;
    promptEditedRef.current = false;
    setBusy(false);
    setHydratingPrompt(false);
    setError(null);
    setCustomPathMode(false);
    setModelFilter("");
    setMaxBudgetInput(
      seedRun?.max_budget_usd != null && seedRun.max_budget_usd > 0
        ? String(seedRun.max_budget_usd)
        : "",
    );

    const activeReal = projects.find((p) => p.id === selectedProjectId) || projects[0];
    const defaultPath = activeReal?.root_path || "";
    setAutonomyOverride(seedRun?.project_root_path ? seedRun.autonomy_profile || undefined : undefined);

    let active = true;
    if (seedRun) {
      const seedProv = providers.find((p) => p.id === seedRun.provider);
      if (seedProv) {
        setProvider(seedProv.id);
        setModel(seedRun.model || seedProv.default_model);
        setEffort(
          seedRun.effort || (seedProv.id === "codex" ? "inherit" : seedProv.default_effort),
        );
      }
      setTaskTitle(seedRun.task_title);
      setPrompt(seedRun.prompt);
      setRoleName(seedRun.role_name || "worker");
      const isSeedActive = isActiveRunStatus(seedRun.status);
      // Never inherit `inplace` when replacing an active/stuck run (force safe `worktree` isolation)
      const safeIsolation =
        isSeedActive && seedRun.isolation === "inplace"
          ? "worktree"
          : seedRun.isolation || "worktree";
      setIsolation(safeIsolation);
      setProjectPath(seedRun.project_root_path || defaultPath);
      const isClosedRes =
        seedRun.resolution_status === "superseded" ||
        seedRun.resolution_status === "dismissed" ||
        seedRun.resolution_status === "retried";
      const canSupersedeSeed =
        !isClosedRes &&
        (seedRun.status === "failed" ||
          seedRun.status === "killed" ||
          isActiveRunStatus(seedRun.status));
      setSupersedesRunId(canSupersedeSeed ? seedRun.id : null);
      const suggestedTimeout = seedRun.auto_triage?.suggested_timeout_seconds;
      setTimeoutInput(
        typeof suggestedTimeout === "number" && suggestedTimeout >= 10
          ? String(suggestedTimeout)
          : "",
      );

      // Hydrate full untruncated prompt from detail endpoint when retrying from lightweight SSE run list
      const mayBeTruncated = (seedRun.prompt || "").length >= 290;
      if (mayBeTruncated) {
        setHydratingPrompt(true);
      }
      api
        .getRunDetail(seedRun.id)
        .then((res) => {
          if (active && !promptEditedRef.current && res?.run?.prompt) {
            setPrompt(res.run.prompt);
          }
        })
        .catch((err) => {
          if (active && mayBeTruncated) {
            setError(err instanceof Error ? err.message : t("inspector.errorLoadDetail"));
          }
        })
        .finally(() => {
          if (active) setHydratingPrompt(false);
        });
    } else if (hirePreset) {
      const preferred =
        providers.find((p) => p.id === hirePreset.provider && p.available) ||
        availableProviders[0] ||
        providers[0];
      if (preferred) {
        setProvider(preferred.id);
        setModel(preferred.default_model);
        setEffort(preferred.id === "codex" ? "inherit" : preferred.default_effort);
      }
      setRoleName(hirePreset.role || "worker");
      setIsolation(hirePreset.isolation || "worktree");
      setTaskTitle(hirePreset.taskTitle || "");
      setPrompt(hirePreset.prompt || "");
      setProjectPath(hirePreset.projectPath || defaultPath);
      setSupersedesRunId(null);
      setTimeoutInput("");
    } else {
      const def = availableProviders[0] || providers[0];
      if (def) {
        setProvider(def.id);
        setModel(def.default_model);
        setEffort(def.id === "codex" ? "inherit" : def.default_effort);
      }
      setRoleName("worker");
      setIsolation("worktree");
      setTaskTitle("");
      setPrompt("");
      setProjectPath(defaultPath);
      setSupersedesRunId(null);
      setTimeoutInput("");
    }
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, seedRunId, hirePresetKey, selectedProjectId]);

  if (!open) return null;

  const selectedProvider = providers.find((p) => p.id === provider);
  const selectedTheme = getProviderTheme(provider);
  const allProviderModels = Array.from(
    new Set([model, ...(selectedProvider?.models || [])].filter(Boolean)),
  );
  const filteredModels = modelFilter.trim()
    ? allProviderModels.filter((m) => m.toLowerCase().includes(modelFilter.trim().toLowerCase()))
    : allProviderModels;
  const visibleModelOptions =
    model && !filteredModels.includes(model) ? [model, ...filteredModels] : filteredModels;
  const apiOnly = selectedProvider?.kind === "api";
  const providerUnavailable = !selectedProvider?.available;
  const projectChoices: DiscoveredProject[] = (() => {
    const map = new Map<string, DiscoveredProject>();
    for (const p of discoveredProjects) map.set(p.root_path, p);
    for (const p of projects) {
      if (!map.has(p.root_path)) {
        map.set(p.root_path, { name: p.name, root_path: p.root_path, is_git: true, registered: true });
      }
    }
    if (projectPath && !map.has(projectPath)) {
      map.set(projectPath, {
        name: projectPath.split("/").filter(Boolean).pop() || projectPath,
        root_path: projectPath,
        is_git: false,
        registered: false,
      });
    }
    return Array.from(map.values());
  })();

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (submittingRef.current || busy || hydratingPrompt || providerUnavailable) return;
    if (!taskTitle.trim() || !prompt.trim()) return;
    setError(null);

    const resolvedProjectPath = projectPath.trim() || projects[0]?.root_path || "";
    if (!resolvedProjectPath) {
      setError(t("delegate.errorProjectPathRequired"));
      return;
    }

    const parsedBudget = maxBudgetInput.trim() ? Number(maxBudgetInput.trim()) : null;
    if (!validBudget(parsedBudget)) {
      setError(t("delegate.errorBudget"));
      return;
    }

    const parsedTimeout = timeoutInput.trim() ? Number(timeoutInput.trim()) : null;
    if (
      parsedTimeout !== null &&
      (!Number.isInteger(parsedTimeout) || parsedTimeout < 10 || parsedTimeout > 7200)
    ) {
      setError(t("delegate.errorTimeout"));
      return;
    }

    submittingRef.current = true;
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    try {
      await api.createRun(
        {
          provider,
          model: model || undefined,
          effort:
            effortMode(provider, model) === "adjustable" && effort && effort !== "inherit"
              ? effort
              : undefined,
          isolation: apiOnly ? "readonly" : isolation,
          role_name: roleName || "worker",
          project_path: resolvedProjectPath,
          task_title: taskTitle.trim(),
          prompt: prompt.trim(),
          caller_label: t("api.webPanelCaller"),
          root_run_id: seedRun ? seedRun.root_run_id : undefined,
          supersedes_run_id: supersedesRunId || undefined,
          timeout_seconds: parsedTimeout,
          max_budget_usd: parsedBudget,
          autonomy_profile: autonomyOverride,
        },
        controller.signal,
      );
      setTaskTitle("");
      setPrompt("");
      const providerLabel = formatProviderShortLabel(provider, lang);
      onCreated(
        supersedesRunId
          ? t("delegate.noticeRetry", { provider: providerLabel, runId: supersedesRunId })
          : t("delegate.noticeLaunched", { role: roleName || "worker", provider: providerLabel }),
      );
      onClose();
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : t("delegate.errorLaunch"));
      }
    } finally {
      submittingRef.current = false;
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      setBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--ui-backdrop)] p-4 backdrop-blur-xs"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleCancelAndClose();
      }}
    >
      <form
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="delegate-modal-title"
        onSubmit={handleSubmit}
        className="ui-card-solid flex max-h-[90vh] w-full max-w-xl flex-col overflow-hidden rounded-2xl"
      >
        <div className="flex shrink-0 items-center justify-between border-b border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-5 py-4">
          <h3 id="delegate-modal-title" className="text-base font-semibold text-[var(--ui-text)]">
            {supersedesRunId
              ? t("delegate.titleRetry")
              : seedRun
                ? t("delegate.titleRelaunch")
                : hirePreset
                  ? t("delegate.titleHire", { role: formatRoleName(hirePreset.role, lang) })
                  : t("delegate.titleDefault")}
          </h3>
          <button
            type="button"
            onClick={handleCancelAndClose}
            className="ui-btn-ghost rounded-lg p-1.5"
            aria-label={t("common.close")}
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5 text-sm">
          {error && <div className="rounded-xl tone-danger px-3.5 py-2.5 text-sm">{error}</div>}

          {supersedesRunId && (
            <div
              className={`rounded-xl px-3.5 py-2.5 text-xs space-y-1.5 ${
                seedRun && isActiveRunStatus(seedRun.status)
                  ? "tone-danger"
                  : "tone-accent"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-semibold">
                  <Link2 className="h-3.5 w-3.5 shrink-0" />
                  {t("delegate.supersedesPrefix")} <code className="font-mono">{supersedesRunId}</code>
                  {seedRun && isActiveRunStatus(seedRun.status) && (
                    <span>{t("delegate.supersedesActiveHint")}</span>
                  )}
                </span>
                <button
                  type="button"
                  onClick={() => setSupersedesRunId(null)}
                  className="rounded-md border border-current/30 px-2 py-0.5 text-[11px] font-medium hover:bg-current/10 transition"
                >
                  {t("delegate.unlink")}
                </button>
              </div>
              <p className="opacity-90 leading-relaxed">
                {seedRun && isActiveRunStatus(seedRun.status)
                  ? t("delegate.supersedesActiveDesc")
                  : t("delegate.supersedesFailedDesc")}
              </p>
              {seedRun?.auto_triage?.recommendation && (
                <p className="rounded-lg bg-[var(--ui-surface)]/80 px-2.5 py-1.5 text-[var(--ui-text-secondary)]">
                  <strong>{t("delegate.priorDiagnosis")}</strong> {seedRun.auto_triage.recommendation}
                </p>
              )}
            </div>
          )}

          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                {t("delegate.providerLabel")}
              </span>
              <StyledSelect
                value={provider}
                onChange={(v) => {
                  const id = v;
                  setProvider(id);
                  setModelFilter("");
                  const found = providers.find((p) => p.id === id);
                  if (found) {
                    setModel(found.default_model);
                    setEffort(found.id === "codex" ? "inherit" : found.default_effort);
                  }
                }}
                className="w-full"
                options={providers.map((p) => ({
                  value: p.id,
                  label: p.display_name,
                  disabled: !p.available && p.kind === "cli",
                  accent: getProviderTheme(p.id).accent,
                  description: p.available
                    ? undefined
                    : p.kind === "api"
                      ? t("delegate.missingKey", { env: p.api_key_env || "API key" })
                      : t("delegate.notInstalled"),
                }))}
              />
            </label>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-1.5">
                <label
                  htmlFor="delegate-model-select"
                  className="text-xs font-medium text-[var(--ui-text-secondary)]"
                >
                  {t("delegate.modelLabel")}
                </label>
                <span
                  className="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold text-neutral-950"
                  style={{ backgroundColor: selectedTheme.accent }}
                >
                  {formatProviderShortLabel(provider, lang)} ({allProviderModels.length})
                </span>
              </div>
              {allProviderModels.length > 12 && (
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--ui-text-muted)]" />
                  <input
                    type="text"
                    aria-label={t("delegate.filterModelsAria")}
                    value={modelFilter}
                    onChange={(e) => setModelFilter(e.target.value)}
                    placeholder={t("delegate.filterModelsPlaceholder", {
                      provider: formatProviderShortLabel(provider, lang),
                    })}
                    className="ui-input w-full py-1.5 pl-8 pr-2.5 font-mono text-xs"
                  />
                </div>
              )}
              <StyledSelect
                id="delegate-model-select"
                value={model}
                onChange={(v) => setModel(v)}
                className="w-full" mono
              >
                {visibleModelOptions.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </StyledSelect>
            </div>
          </div>

          {selectedProvider && (
            <div
              className={`flex flex-wrap items-center justify-between gap-2 rounded-xl px-3.5 py-2 text-xs ${
                selectedProvider.available
                  ? selectedProvider.kind === "cli"
                    ? "tone-info"
                    : "ui-inset text-[var(--ui-text-secondary)]"
                  : "tone-warn"
              }`}
            >
              <span className="inline-flex items-center gap-1.5 font-semibold">
                <KeyRound className="h-3.5 w-3.5 shrink-0" />
                {selectedProvider.kind === "cli"
                  ? t("delegate.cliAgentBadge")
                  : t("delegate.apiDirectBadge", { env: selectedProvider.api_key_env || "API_KEY" })}
              </span>
              <span className="truncate font-mono opacity-85" title={selectedProvider.base_url || selectedProvider.binary_path || ""}>
                {selectedProvider.kind === "cli"
                  ? selectedProvider.binary_path || selectedProvider.note
                  : selectedProvider.available
                    ? t("delegate.apiEditHint")
                    : t("delegate.apiMissingEnvHint", { env: selectedProvider.api_key_env || "API_KEY" })}
              </span>
            </div>
          )}

          {apiOnly && (
            <p className="text-xs leading-relaxed text-[var(--ui-text-secondary)]">
              {t("delegate.contextNotice")}
            </p>
          )}

          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
            <label className="space-y-1.5">
              <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                {t("delegate.effortLabel")}
              </span>
              <EffortControl provider={provider} model={model} value={effort} onChange={setEffort} />
            </label>

            <label className="space-y-1.5">
              <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                {t("delegate.isolationLabel")}
              </span>
              <StyledSelect
                disabled={apiOnly}
                value={apiOnly ? "readonly" : isolation}
                onChange={(v) => setIsolation(v)}
                className="w-full"
              >
                <option value="worktree">{t("delegate.isolationWorktree")}</option>
                <option value="readonly">{t("delegate.isolationReadonly")}</option>
                <option value="inplace">{t("delegate.isolationInplace")}</option>
              </StyledSelect>
            </label>

            <label className="space-y-1.5">
              <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                {t("delegate.roleLabel")}
              </span>
              <input
                type="text"
                value={roleName}
                onChange={(e) => setRoleName(e.target.value)}
                placeholder={t("delegate.rolePlaceholder")}
                className="ui-input w-full px-3 py-2"
              />
            </label>
          </div>

          {/* Quick Real Project Picker + manual path toggle */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <label
                htmlFor="delegate-project-path"
                className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--ui-text-secondary)]"
              >
                <FolderGit2 className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
                {t("delegate.projectLabel")}
              </label>
              {projectChoices.length > 0 && (
                <button
                  type="button"
                  onClick={() => setCustomPathMode((v) => !v)}
                  className="text-xs font-medium text-[var(--ui-accent-text)] hover:underline"
                >
                  {customPathMode ? t("delegate.chooseFromProjects") : t("delegate.enterManualPath")}
                </button>
              )}
            </div>
            {customPathMode || projectChoices.length === 0 ? (
              <input
                id="delegate-project-path"
                type="text"
                value={projectPath}
                onChange={(e) => changeDestination(e.target.value)}
                placeholder={t("delegate.projectPathPlaceholder")}
                className="ui-input w-full px-3 py-2 font-mono"
              />
            ) : (
              <StyledSelect
                id="delegate-project-path"
                value={projectPath}
                onChange={changeDestination}
                className="w-full"
              >
                {projectChoices.map((proj) => (
                  <option key={proj.root_path} value={proj.root_path}>
                    {proj.name} {proj.is_git ? "(Git)" : ""} — {proj.root_path}
                  </option>
                ))}
              </StyledSelect>
            )}
          </div>

          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
            <label className="block space-y-1.5">
              <span className="flex items-center justify-between gap-2 text-xs font-medium text-[var(--ui-text-secondary)]">
                <span>{t("delegate.autonomyLabel")}</span>
              </span>
              <StyledSelect
                value={autonomyProfile}
                onChange={(v) => setAutonomyOverride(v === "inherit" ? undefined : v)}
                className="w-full"
              >
                <option value="inherit">{t("delegate.inheritProfile")}</option>
                <option value="project_autonomous">
                  {t("delegate.autonomyProject")}
                </option>
                <option value="supervised">
                  {t("delegate.autonomySupervised")}
                </option>
                <option value="full_auto">
                  {t("delegate.autonomyFullAuto")}
                </option>
              </StyledSelect>
            </label>

            <label className="block space-y-1.5">
              <span className="flex items-center justify-between gap-2 text-xs font-medium text-[var(--ui-text-secondary)]">
                <span className="inline-flex items-center gap-1">
                  <Timer className="h-3.5 w-3.5 text-[var(--ui-text-muted)]" />
                  {t("delegate.timeoutLabel")}
                </span>
                <span className="font-normal text-[var(--ui-text-muted)]">10–7200</span>
              </span>
              <input
                type="number"
                min="10"
                max="7200"
                step="1"
                value={timeoutInput}
                onChange={(e) => setTimeoutInput(e.target.value)}
                placeholder={t("delegate.timeoutPlaceholder")}
                className="ui-input w-full px-3 py-2 font-mono"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="flex items-center justify-between gap-2 text-xs font-medium text-[var(--ui-text-secondary)]">
                <span>{t("delegate.budgetLabel")}</span>
                <span className="font-normal text-[var(--ui-text-muted)]">80% / 100%</span>
              </span>
              <input
                type="number"
                min="0"
                max="10000"
                step="any"
                value={maxBudgetInput}
                onChange={(e) => setMaxBudgetInput(e.target.value)}
                placeholder={t("delegate.budgetPlaceholder")}
                className="ui-input w-full px-3 py-2 font-mono"
              />
            </label>
          </div>

          <label className="block space-y-1.5">
            <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
              {t("delegate.taskTitleLabel")}
            </span>
            <input
              type="text"
              required
              value={taskTitle}
              onChange={(e) => setTaskTitle(e.target.value)}
              placeholder={t("delegate.taskTitlePlaceholder")}
              className="ui-input w-full px-3 py-2"
            />
          </label>

          <label className="block space-y-1.5">
            <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
              {t("delegate.promptLabel")}
            </span>
            <textarea
              required
              rows={4}
              readOnly={hydratingPrompt}
              value={prompt}
              onChange={(e) => {
                if (hydratingPrompt) return;
                promptEditedRef.current = true;
                setPrompt(e.target.value);
              }}
              placeholder={hydratingPrompt ? t("common.loading") : t("delegate.promptPlaceholder")}
              className="ui-input w-full p-3"
            />
          </label>
        </div>

        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2.5 border-t border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-5 py-3.5">
          <span className="text-xs text-[var(--ui-text-muted)]">
            {hydratingPrompt ? t("common.loading") : t("delegate.footerHint")}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleCancelAndClose}
              className="ui-btn-secondary rounded-lg px-4 py-2 text-sm"
            >
              {busy ? t("delegate.abortAndClose") : t("common.cancel")}
            </button>
            <button
              type="submit"
              disabled={busy || hydratingPrompt || providerUnavailable}
              className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm"
            >
              <Play className="h-4 w-4" />
              {busy
                ? t("delegate.launching")
                : supersedesRunId
                  ? t("delegate.launchRetry")
                  : t("delegate.launchAgent")}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
