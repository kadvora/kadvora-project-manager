import { useEffect, useMemo, useRef, useState } from "react";
import {
  Coins,
  FolderGit2,
  GitBranch,
  Play,
  Plus,
  Sparkles,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { resolveStep, validBudget } from "../dispatch";
import { api } from "../api";
import { useModalFocusTrap } from "../hooks/useModalFocusTrap";
import { useI18n } from "../i18n";
import { formatProviderShortLabel, formatRoleName, getProviderTheme } from "../officeData";
import type {
  Lang,
  MissionTemplateRecord,
  MissionTemplateStep,
  ProjectRecord,
  ProviderStatus,
} from "../types";
import { StyledSelect } from "./StyledSelect";

interface TeamTemplatesModalProps {
  open: boolean;
  providers: ProviderStatus[];
  guardrails?: Record<string, unknown>;
  projects: ProjectRecord[];
  selectedProjectId?: string;
  onClose: () => void;
  onLaunched: (notice: string) => void;
}

interface DiscoveredProject {
  name: string;
  root_path: string;
  is_git: boolean;
  registered: boolean;
}

function buildEmptyStep(lang: Lang): MissionTemplateStep {
  return {
    role_name: "backend",
    provider: "agy",
    model: "",
    isolation: "worktree",
    parallel_group: 1,
    task_title: lang === "en" ? "Task: {{goal}}" : "Tarea: {{goal}}",
    prompt_template:
      lang === "en"
        ? "Implement {{goal}} following project rules and verify with tests."
        : "Implementa {{goal}} siguiendo las reglas del proyecto y verifica con tests.",
  };
}

function buildDefaultSteps(lang: Lang): MissionTemplateStep[] {
  const base = buildEmptyStep(lang);
  return [
    {
      ...base,
      role_name: "architect",
      isolation: "readonly",
      parallel_group: 1,
      task_title: "Plan: {{goal}}",
    },
    {
      ...base,
      role_name: "backend",
      isolation: "worktree",
      parallel_group: 2,
      task_title: lang === "en" ? "Implementation: {{goal}}" : "Implementación: {{goal}}",
    },
    {
      ...base,
      role_name: "qa",
      isolation: "readonly",
      parallel_group: 3,
      task_title: "QA: {{goal}}",
    },
  ];
}

function localizeTemplateMeta(
  tpl: MissionTemplateRecord,
  lang: Lang,
): { name: string; description: string } {
  if (!tpl.is_builtin) {
    return { name: tpl.name, description: tpl.description };
  }
  if (lang === "en") {
    if (tpl.id === "tpl_fullstack_feature") {
      return {
        name: "Full-Stack Feature Pipeline",
        description:
          "Architect pins the shared contract on the board → Backend and Frontend build in parallel in isolated worktrees → QA validates tests → Security audits before merge.",
      };
    }
    if (tpl.id === "tpl_security_qa_audit") {
      return {
        name: "Cross-Audit (Security + QA)",
        description:
          "Two read-only specialists in parallel: Security audits vulnerabilities and secrets while QA reviews test coverage, performance, and technical debt.",
      };
    }
    if (tpl.id === "tpl_bugfix_regression") {
      return {
        name: "Quick Bugfix + Regression Test",
        description:
          "A developer diagnoses and fixes the issue in an isolated worktree, followed by QA verifying that the bug cannot regress.",
      };
    }
  } else if (lang === "es") {
    if (tpl.id === "tpl_fullstack_feature") {
      return {
        name: "Feature Full-Stack Completa",
        description:
          "Arquitecto fija el contrato en la pizarra → Backend y Frontend desarrollan en paralelo en worktrees aislados → QA valida tests → Seguridad audita antes del merge.",
      };
    }
    if (tpl.id === "tpl_security_qa_audit") {
      return {
        name: "Auditoría Cruzada (Seguridad + QA)",
        description:
          "Dos especialistas en paralelo y solo lectura: Seguridad revisa vulnerabilidades y secretos mientras QA analiza tests, rendimiento y deuda técnica.",
      };
    }
    if (tpl.id === "tpl_bugfix_regression") {
      return {
        name: "Bugfix Rápido + Test de Regresión",
        description:
          "Un desarrollador diagnostica y corrige en worktree aislado, seguido de QA validando que el bug no pueda volver a producirse.",
      };
    }
    if (tpl.id === "tpl_fullstack_sprint") {
      return {
        name: "Sprint Full-Stack Completo",
        description:
          "Contrato del Arquitecto → Backend + Frontend en paralelo en worktrees → Seguridad OWASP + verificación QA.",
      };
    }
  }
  return { name: tpl.name, description: tpl.description };
}

export function TeamTemplatesModal({
  open,
  providers,
  guardrails,
  projects,
  selectedProjectId,
  onClose,
  onLaunched,
}: TeamTemplatesModalProps) {
  const { lang, t } = useI18n();
  const [templates, setTemplates] = useState<MissionTemplateRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState<string>("");
  const [mode, setMode] = useState<"launch" | "create">("launch");
  const [discovered, setDiscovered] = useState<DiscoveredProject[]>([]);
  const [projectPath, setProjectPath] = useState(projects[0]?.root_path || "");
  const [goal, setGoal] = useState("");
  const [budgetInput, setBudgetInput] = useState("");
  const [providerOverride, setProviderOverride] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Create custom template form state
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newBudget, setNewBudget] = useState("2.0");
  const stepsTouchedRef = useRef(false);
  const [newSteps, setNewSteps] = useState<MissionTemplateStep[]>(() => buildDefaultSteps(lang));

  const dialogRef = useRef<HTMLDivElement | null>(null);
  useModalFocusTrap(dialogRef, open);

  // Keep untouched default steps localized when switching ES <-> EN
  useEffect(() => {
    if (!stepsTouchedRef.current) {
      setNewSteps(buildDefaultSteps(lang));
    }
  }, [lang]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const loadTemplates = () => {
    setLoading(true);
    api
      .getTemplates()
      .then((list) => {
        setTemplates(list);
        if (list.length > 0 && !list.some((t) => t.id === selectedId)) {
          setSelectedId(list[0].id);
          setBudgetInput(
            list[0].default_budget_usd != null ? String(list[0].default_budget_usd) : "",
          );
        }
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : t("templates.errorLoad"));
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (!open) return;
    setError(null);
    setConfirmDeleteId(null);
    const active = projects.find((p) => p.id === selectedProjectId) || projects[0];
    setProjectPath(active?.root_path || "");
    loadTemplates();
    api
      .discoverProjects()
      .then((list) => {
        setDiscovered(list);
        if (list.length > 0) {
          setProjectPath((prev) => prev || list[0].root_path);
        }
      })
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, selectedProjectId]);

  const selectedTemplate = useMemo(
    () => templates.find((t) => t.id === selectedId) || templates[0] || null,
    [templates, selectedId],
  );

  const groupedWaves = useMemo(() => {
    if (!selectedTemplate) return [];
    const map = new Map<number, MissionTemplateStep[]>();
    for (const st of selectedTemplate.steps) {
      const g = st.parallel_group || 1;
      const arr = map.get(g) || [];
      arr.push(st);
      map.set(g, arr);
    }
    return Array.from(map.entries()).sort((a, b) => a[0] - b[0]);
  }, [selectedTemplate]);

  const projectChoices: DiscoveredProject[] = useMemo(() => {
    const map = new Map<string, DiscoveredProject>();
    for (const p of discovered) map.set(p.root_path, p);
    for (const p of projects) {
      if (!map.has(p.root_path)) {
        map.set(p.root_path, { name: p.name, root_path: p.root_path, is_git: true, registered: true });
      }
    }
    return Array.from(map.values());
  }, [discovered, projects]);

  if (!open) return null;

  const inheritedBudget = selectedTemplate?.default_budget_usd ?? Number(guardrails?.default_max_budget_usd);
  const runLimit = Number(guardrails?.max_runs_per_tree ?? 8);
  const exceedsLimit = (selectedTemplate?.steps.length ?? 0) > runLimit;
  const targets = selectedTemplate?.steps.map(step => resolveStep(step, providerOverride, providers)) ?? [];
  const blocked = targets.find(target => target.issue);
  const usesApi = targets.some(target => providers.some(p => p.id === target.id && p.kind === "api"));

  async function handleLaunch(e: React.FormEvent) {
    e.preventDefault();
    if (busy || blocked || exceedsLimit || !selectedTemplate || !goal.trim()) return;
    setError(null);
    const resolvedProjectPath = projectPath.trim() || projects[0]?.root_path || "";
    if (!resolvedProjectPath) {
      setError(t("templates.errorProjectPathRequired"));
      return;
    }
    const parsedBudget = budgetInput.trim() ? Number(budgetInput.trim()) : null;
    if (!validBudget(parsedBudget)) {
      setError(t("templates.errorBudget"));
      return;
    }

    setBusy(true);
    try {
      const res = await api.launchTemplate(selectedTemplate.id, {
        project_path: resolvedProjectPath,
        goal: goal.trim(),
        max_budget_usd: parsedBudget,
        provider_override: providerOverride || null,
      });
      setGoal("");
      const displayName = localizeTemplateMeta(selectedTemplate, lang).name || res.template_name;
      onLaunched(
        t("templates.noticeLaunched", {
          name: displayName,
          steps: res.total_steps,
          waves: res.wave_count,
          rootId: res.root_run_id,
        }),
      );
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("templates.errorLaunch"));
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateTemplate(e: React.FormEvent) {
    e.preventDefault();
    if (!newName.trim() || newSteps.length === 0) return;
    setError(null);
    const parsedBudget = newBudget.trim() ? Number(newBudget.trim()) : null;
    if (!validBudget(parsedBudget)) {
      setError(t("templates.errorBudget"));
      return;
    }
    setBusy(true);
    try {
      const created = await api.createTemplate({
        name: newName.trim(),
        description: newDesc.trim(),
        category: "custom",
        default_budget_usd: parsedBudget,
        steps: newSteps,
      });
      setNewName("");
      setNewDesc("");
      stepsTouchedRef.current = false;
      setNewSteps(buildDefaultSteps(lang));
      setSelectedId(created.id);
      setBudgetInput(created.default_budget_usd != null ? String(created.default_budget_usd) : "");
      setMode("launch");
      loadTemplates();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("templates.errorSave"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteTemplate(id: string) {
    setBusy(true);
    setError(null);
    try {
      await api.deleteTemplate(id);
      setConfirmDeleteId(null);
      loadTemplates();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("templates.errorDelete"));
    } finally {
      setBusy(false);
    }
  }

  const availableProviders = providers.filter((p) => p.available);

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
        aria-labelledby="team-templates-title"
        className="ui-card-solid flex h-[min(760px,90vh)] w-full max-w-4xl flex-col overflow-hidden rounded-2xl"
      >
        {/* Header */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-5 py-4">
          <div className="flex items-center gap-2.5">
            <Sparkles className="h-5 w-5 text-[var(--ui-accent-text)]" />
            <div>
              <h3 id="team-templates-title" className="text-base font-bold text-[var(--ui-text)]">
                {t("templates.title")}
              </h3>
              <p className="text-xs text-[var(--ui-text-muted)]">
                {t("templates.subtitle")}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setMode(mode === "launch" ? "create" : "launch")}
              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
            >
              <Plus className="h-3.5 w-3.5" />
              {mode === "launch" ? t("templates.newTemplateBtn") : t("templates.backToTemplatesBtn")}
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label={t("templates.closeAria")}
              className="ui-btn-ghost rounded-lg p-1.5"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4 text-sm">
          {error && <div className="rounded-xl tone-danger px-3.5 py-2.5 text-sm">{error}</div>}

          {mode === "launch" ? (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
              {/* Left: Template cards */}
              <div className="lg:col-span-5 space-y-2.5">
                <div className="text-xs font-semibold uppercase tracking-wider text-[var(--ui-text-muted)]">
                  {t("templates.chooseHeading", { count: templates.length })}
                </div>
                {loading && templates.length === 0 ? (
                  <p className="text-xs text-[var(--ui-text-muted)]">{t("templates.loadingList")}</p>
                ) : (
                  templates.map((tpl) => {
                    const active = selectedTemplate?.id === tpl.id;
                    const localized = localizeTemplateMeta(tpl, lang);
                    return (
                      <div
                        key={tpl.id}
                        className={`rounded-xl border p-3.5 transition ${
                          active
                            ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)]"
                            : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] hover:border-[var(--ui-border-strong)]"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedId(tpl.id);
                              setBudgetInput(
                                tpl.default_budget_usd != null ? String(tpl.default_budget_usd) : "",
                              );
                            }}
                            className="flex-1 text-left"
                          >
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-semibold text-[var(--ui-text)]">{localized.name}</span>
                              {tpl.is_builtin ? (
                                <span className="rounded tone-neutral px-1.5 py-0.5 text-[10px] font-medium">
                                  {t("templates.badgeBuiltin")}
                                </span>
                              ) : (
                                <span className="rounded tone-accent px-1.5 py-0.5 text-[10px] font-medium">
                                  {t("templates.badgeCustom")}
                                </span>
                              )}
                            </div>
                            <p className="mt-1 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                              {localized.description || t("templates.defaultDesc")}
                            </p>
                            <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] font-mono text-[var(--ui-text-muted)]">
                              <span className="inline-flex items-center gap-1">
                                <Users className="h-3 w-3" />
                                {t("templates.agentsCount", { count: tpl.steps.length })}
                              </span>
                              {tpl.default_budget_usd != null && (
                                <span className="inline-flex items-center gap-1 text-[var(--sem-warn-text)]">
                                  <Coins className="h-3 w-3" />
                                  {t("templates.budgetCapBadge", {
                                    amount: tpl.default_budget_usd.toFixed(2),
                                  })}
                                </span>
                              )}
                            </div>
                          </button>
                          {!tpl.is_builtin && (
                            confirmDeleteId === tpl.id ? (
                              <div className="flex shrink-0 items-center gap-1">
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => handleDeleteTemplate(tpl.id)}
                                  className="ui-btn-solid-danger rounded px-2 py-0.5 text-[11px]"
                                >
                                  {t("templates.deleteConfirm")}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setConfirmDeleteId(null)}
                                  className="ui-btn-secondary rounded px-2 py-0.5 text-[11px]"
                                >
                                  {t("templates.deleteNo")}
                                </button>
                              </div>
                            ) : (
                              <button
                                type="button"
                                onClick={() => setConfirmDeleteId(tpl.id)}
                                aria-label={t("templates.deleteAria", { name: localized.name })}
                                className="ui-btn-ghost rounded p-1 text-[var(--sem-danger-text)]"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            )
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              {/* Right: Pipeline Preview + Launch Form */}
              <form onSubmit={handleLaunch} className="lg:col-span-7 space-y-4">
                {selectedTemplate && (
                  <>
                    <div className="ui-inset rounded-xl p-3.5 space-y-2.5">
                      <div className="text-xs font-semibold uppercase tracking-wider text-[var(--ui-text-muted)]">
                        {t("templates.waveSequence", { count: groupedWaves.length })}
                      </div>
                      <div className="space-y-2">
                        {groupedWaves.map(([waveNum, waveSteps]) => (
                          <div key={waveNum} className="flex flex-wrap items-center gap-2">
                            <span className="rounded bg-[var(--ui-surface-2)] px-2 py-0.5 font-mono text-[11px] font-bold text-[var(--ui-text-muted)]">
                              {t("templates.waveLabel", { num: waveNum })}
                            </span>
                            {waveSteps.map((st, idx) => {
                              const target = resolveStep(st, providerOverride, providers);
                              const th = getProviderTheme(target.id);
                              return (
                                <span
                                  key={`${waveNum}-${idx}`}
                                  className="inline-flex max-w-full flex-wrap items-center gap-1.5 rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface)] px-2.5 py-1 text-xs [overflow-wrap:anywhere]"
                                >
                                  <span
                                    className="h-2 w-2 rounded-full"
                                    style={{ backgroundColor: th.accent }}
                                  />
                                  <strong className="text-[var(--ui-text)]">
                                    {formatRoleName(st.role_name, lang)}
                                  </strong>
                                  <span className="font-mono text-[11px] text-[var(--ui-text-muted)]">
                                    {formatProviderShortLabel(target.id, lang)} · {target.model || "—"} · {st.isolation}
                                  </span>
                                </span>
                              );
                            })}
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="space-y-3">
                      <label className="block space-y-1.5">
                        <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--ui-text-secondary)]">
                          <FolderGit2 className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
                          {t("templates.targetProject")}
                        </span>
                        {projectChoices.length > 0 ? (
                          <StyledSelect
                            value={projectPath}
                            onChange={(v) => setProjectPath(v)}
                            className="w-full"
                          >
                            {projectChoices.map((p) => (
                              <option key={p.root_path} value={p.root_path}>
                                {p.name} {p.is_git ? "(Git)" : ""} — {p.root_path}
                              </option>
                            ))}
                          </StyledSelect>
                        ) : (
                          <input
                            type="text"
                            value={projectPath}
                            onChange={(e) => setProjectPath(e.target.value)}
                            placeholder={t("templates.projectPathPlaceholder")}
                            className="ui-input w-full px-3 py-2 font-mono"
                          />
                        )}
                      </label>

                      <label className="block space-y-1.5">
                        <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                          {t("templates.goalLabel")}
                        </span>
                        <textarea
                          required
                          rows={3}
                          value={goal}
                          onChange={(e) => setGoal(e.target.value)}
                          placeholder={t("templates.goalPlaceholder")}
                          className="ui-input w-full p-3"
                        />
                      </label>

                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <label className="block space-y-1.5">
                          <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                            {t("templates.budgetCapLabel")}
                          </span>
                          <input
                            type="number"
                            min="0"
                            max="10000"
                            step="any"
                            value={budgetInput}
                            onChange={(e) => setBudgetInput(e.target.value)}
                            placeholder={inheritedBudget > 0
                              ? t("templates.inheritedBudget", { amount: String(inheritedBudget) })
                              : t("templates.defaultBudget")}
                            className="ui-input w-full px-3 py-2 font-mono"
                          />
                        </label>
                        <label className="block space-y-1.5">
                          <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                            {t("templates.forceProviderLabel")}
                          </span>
                          <StyledSelect
                            value={providerOverride}
                            onChange={(v) => setProviderOverride(v)}
                            className="w-full"
                          >
                            <option value="">{t("templates.perStepProviderOption")}</option>
                            {availableProviders.map((p) => (
                              <option key={p.id} value={p.id}>
                                {p.display_name}
                              </option>
                            ))}
                          </StyledSelect>
                        </label>
                      </div>
                    </div>

                    {usesApi && (
                      <p className="text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                        {t("delegate.contextNotice")}
                      </p>
                    )}
                    {exceedsLimit && (
                      <p role="alert" className="rounded-lg tone-danger p-3 text-sm">
                        {t("templates.overLimit", { count: selectedTemplate.steps.length, limit: runLimit })}
                      </p>
                    )}
                    {blocked && (
                      <p role="alert" className="rounded-lg tone-danger p-3 text-sm">
                        {t(blocked.issue === "readonly" ? "templates.readOnlyProvider" : "templates.unavailableProvider", { provider: blocked.id })}
                      </p>
                    )}
                    <div className="flex items-center justify-between gap-3 border-t border-[var(--ui-border)] pt-3">
                      <span className="inline-flex items-center gap-1.5 text-xs text-[var(--ui-text-muted)]">
                        <GitBranch className="h-3.5 w-3.5" />
                        {t("templates.worktreeFooterHint")}
                      </span>
                      <button
                        type="submit"
                        disabled={busy || Boolean(blocked) || exceedsLimit || !goal.trim()}
                        className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm disabled:opacity-50"
                      >
                        <Play className="h-4 w-4" />
                        {busy
                          ? t("templates.launchingTeam")
                          : t("templates.launchTeam", { count: selectedTemplate.steps.length })}
                      </button>
                    </div>
                  </>
                )}
              </form>
            </div>
          ) : (
            <form onSubmit={handleCreateTemplate} className="space-y-4">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <label className="sm:col-span-2 block space-y-1.5">
                  <span className="text-xs font-medium text-[var(--ui-text-secondary)]">
                    {t("templates.createNameLabel")}
                  </span>
                  <input
                    required
                    type="text"
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder={t("templates.createNamePlaceholder")}
                    className="ui-input w-full px-3 py-2"
                  />
                </label>
                <label className="block space-y-1.5">
                  <span className="text-xs font-medium text-[var(--ui-text-secondary)]">
                    {t("templates.createBudgetLabel")}
                  </span>
                  <input
                    type="number"
                    min="0"
                    step="any"
                    max="10000"
                    value={newBudget}
                    onChange={(e) => setNewBudget(e.target.value)}
                    className="ui-input w-full px-3 py-2 font-mono"
                  />
                </label>
              </div>
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-[var(--ui-text-secondary)]">
                  {t("templates.createDescLabel")}
                </span>
                <input
                  type="text"
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder={t("templates.createDescPlaceholder")}
                  className="ui-input w-full px-3 py-2"
                />
              </label>

              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-[var(--ui-text-muted)]">
                    {t("templates.stepsHeading", { count: newSteps.length })}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      stepsTouchedRef.current = true;
                      setNewSteps((prev) => [
                        ...prev,
                        { ...buildEmptyStep(lang), parallel_group: prev.length + 1 },
                      ]);
                    }}
                    className="ui-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    {t("templates.addAgent")}
                  </button>
                </div>

                {newSteps.map((st, idx) => (
                  <div
                    key={idx}
                    className="ui-inset rounded-xl p-3 space-y-2"
                  >
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                      <input
                        type="text"
                        value={st.role_name}
                        onChange={(e) => {
                          stepsTouchedRef.current = true;
                          setNewSteps((prev) =>
                            prev.map((x, i) => (i === idx ? { ...x, role_name: e.target.value } : x)),
                          );
                        }}
                        placeholder={t("templates.stepRolePlaceholder")}
                        className="ui-input px-2.5 py-1.5 text-xs"
                      />
                      <StyledSelect
                        value={st.provider}
                        onChange={(v) => {
                          stepsTouchedRef.current = true;
                          setNewSteps((prev) =>
                            prev.map((x, i) => (i === idx ? { ...x, provider: v } : x)),
                          );
                        }}
                        size="sm"
                      >
                        {providers.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.display_name}
                          </option>
                        ))}
                      </StyledSelect>
                      <StyledSelect
                        value={st.isolation}
                        onChange={(v) => {
                          stepsTouchedRef.current = true;
                          setNewSteps((prev) =>
                            prev.map((x, i) => (i === idx ? { ...x, isolation: v } : x)),
                          );
                        }}
                        size="sm"
                      >
                        <option value="worktree">worktree</option>
                        <option value="readonly">readonly</option>
                      </StyledSelect>
                      <input
                        type="number"
                        min={1}
                        max={10}
                        value={st.parallel_group}
                        onChange={(e) => {
                          stepsTouchedRef.current = true;
                          setNewSteps((prev) =>
                            prev.map((x, i) =>
                              i === idx ? { ...x, parallel_group: Math.max(1, Number(e.target.value) || 1) } : x,
                            ),
                          );
                        }}
                        title={t("templates.stepWaveTitle")}
                        className="ui-input px-2.5 py-1.5 text-xs font-mono"
                      />
                      <button
                        type="button"
                        disabled={newSteps.length <= 1}
                        onClick={() => {
                          stepsTouchedRef.current = true;
                          setNewSteps((prev) => prev.filter((_, i) => i !== idx));
                        }}
                        className="ui-btn-secondary rounded-lg px-2 py-1.5 text-xs text-[var(--sem-danger-text)] disabled:opacity-40"
                      >
                        {t("templates.stepRemove")}
                      </button>
                    </div>
                    <input
                      type="text"
                      value={st.task_title}
                      onChange={(e) => {
                        stepsTouchedRef.current = true;
                        setNewSteps((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, task_title: e.target.value } : x)),
                        );
                      }}
                      placeholder={t("templates.stepTitlePlaceholder")}
                      className="ui-input w-full px-2.5 py-1.5 text-xs"
                    />
                    <input
                      type="text"
                      value={st.prompt_template}
                      onChange={(e) => {
                        stepsTouchedRef.current = true;
                        setNewSteps((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, prompt_template: e.target.value } : x,
                          ),
                        );
                      }}
                      placeholder={t("templates.stepPromptPlaceholder")}
                      className="ui-input w-full px-2.5 py-1.5 text-xs"
                    />
                  </div>
                ))}
              </div>

              <div className="flex justify-end gap-2 border-t border-[var(--ui-border)] pt-3">
                <button
                  type="button"
                  onClick={() => setMode("launch")}
                  className="ui-btn-secondary rounded-lg px-4 py-2 text-sm"
                >
                  {t("common.cancel")}
                </button>
                <button
                  type="submit"
                  disabled={busy || !newName.trim()}
                  className="ui-btn-primary rounded-lg px-4 py-2 text-sm disabled:opacity-50"
                >
                  {t("templates.saveTemplate")}
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
