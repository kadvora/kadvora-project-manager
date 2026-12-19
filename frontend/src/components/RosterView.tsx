import { useEffect, useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ChevronsUpDown,
  Cpu,
  Globe,
  Info,
  KeyRound,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { formatModelName, getProviderTheme } from "../officeData";
import type { ProviderStatus, RosterResponse } from "../types";
import { StyledSelect } from "./StyledSelect";

const BUILTIN_PROVIDER_IDS = new Set([
  "agy",
  "codex",
  "claude",
  "opencode",
  "openrouter",
  "lutheos",
  "openuncensored",
]);

interface RosterViewProps {
  rosterData: RosterResponse | null;
  onUpdated: () => void;
}

export function RosterView({ rosterData, onUpdated }: RosterViewProps) {
  const { t } = useI18n();
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [discovering, setDiscovering] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, Partial<ProviderStatus>>>({});
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  const [customModelMode, setCustomModelMode] = useState<Record<string, boolean>>({});
  const [modelSearches, setModelSearches] = useState<Record<string, string>>({});
  const [showInfo, setShowInfo] = useState(false);
  const [addingApi, setAddingApi] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [newApiId, setNewApiId] = useState("");
  const [newApiName, setNewApiName] = useState("");
  const [newApiBaseUrl, setNewApiBaseUrl] = useState("");
  const [newApiKeyEnv, setNewApiKeyEnv] = useState("");
  const [newApiKeyEnvTouched, setNewApiKeyEnvTouched] = useState(false);
  const [newApiModel, setNewApiModel] = useState("");

  useEffect(() => {
    if (!rosterData) return;
    const present = new Set(rosterData.providers.map((provider) => provider.id));
    setEdits((drafts) => {
      if (Object.keys(drafts).every((id) => present.has(id))) return drafts;
      return Object.fromEntries(Object.entries(drafts).filter(([id]) => present.has(id)));
    });
  }, [rosterData]);

  if (!rosterData) {
    return <p className="text-sm text-[var(--ui-text-muted)]">{t("roster.loading")}</p>;
  }

  const providersList = rosterData.providers;
  const availableCount = providersList.filter((p) => p.available).length;
  const monthlySubTotal = providersList.reduce((acc, p) => {
    const draft = { ...p, ...(edits[p.id] || {}) };
    if (draft.billing === "subscription" && p.available) {
      return acc + (draft.monthly_subscription_usd || 0);
    }
    return acc;
  }, 0);
  const apiCount = providersList.filter(
    (p) => ({ ...p, ...(edits[p.id] || {}) }).billing === "api",
  ).length;

  const allExpanded =
    providersList.length > 0 && providersList.every((p) => expandedIds.has(p.id));

  function toggleProvider(id: string) {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAll() {
    if (allExpanded) {
      setExpandedIds(new Set());
    } else {
      setExpandedIds(new Set(providersList.map((p) => p.id)));
    }
  }

  function updateLocal(id: string, patch: Partial<ProviderStatus>) {
    setEdits((prev) => ({ ...prev, [id]: { ...(prev[id] || {}), ...patch } }));
  }

  async function handleSave() {
    if (!rosterData) return;
    setSaving(true);
    setFeedback(null);
    setError(null);
    try {
      const nextRoster = structuredClone(rosterData.roster) as {
        providers: Record<string, Record<string, unknown>>;
      };
      for (const [id, patch] of Object.entries(edits)) {
        if (!nextRoster.providers[id]) continue;
        if (patch.enabled_setting !== undefined) nextRoster.providers[id].enabled = patch.enabled_setting;
        if (patch.default_model !== undefined) nextRoster.providers[id].default_model = patch.default_model;
        if (patch.default_effort !== undefined) nextRoster.providers[id].default_effort = patch.default_effort;
        if (patch.billing !== undefined) nextRoster.providers[id].billing = patch.billing;
        if (patch.subscription_label !== undefined) {
          nextRoster.providers[id].subscription_label = patch.subscription_label;
        }
        if (patch.monthly_subscription_usd !== undefined) {
          nextRoster.providers[id].monthly_subscription_usd = patch.monthly_subscription_usd;
        }
        if (patch.base_url !== undefined) {
          nextRoster.providers[id].base_url = patch.base_url.trim();
        }
        if (patch.api_key_env !== undefined) {
          nextRoster.providers[id].api_key_env = patch.api_key_env.trim();
        }
      }
      await api.saveRoster(nextRoster);
      setEdits({});
      setFeedback(t("roster.savedFeedback"));
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("roster.errorSave"));
    } finally {
      setSaving(false);
    }
  }

  async function handleAddApiProvider(e: React.FormEvent) {
    e.preventDefault();
    if (!rosterData) return;
    const rawId = newApiId
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "_")
      .replace(/^_+|_+$/g, "");
    if (!rawId || !newApiBaseUrl.trim()) {
      setError(t("roster.errorInvalidApi"));
      return;
    }
    const envVar = (newApiKeyEnv.trim() || `${rawId.toUpperCase()}_API_KEY`).replace(/[^A-Za-z0-9_]/g, "_");
    const displayName = newApiName.trim() || `${rawId} API`;
    const defModel = newApiModel.trim();

    setSaving(true);
    setFeedback(null);
    setError(null);
    try {
      const nextRoster = structuredClone(rosterData.roster) as {
        providers: Record<string, Record<string, unknown>>;
      };
      nextRoster.providers[rawId] = {
        enabled: "auto",
        display_name: displayName,
        billing: "api",
        subscription_label: t("roster.customApiSubLabel"),
        monthly_subscription_usd: 0.0,
        base_url: newApiBaseUrl.trim().replace(/\/+$/, ""),
        api_key_env: envVar,
        default_model: defModel,
        default_effort: "medium",
        models: defModel ? [defModel] : [],
        strengths: [t("roster.customApiStrength", { env: envVar })],
      };
      await api.saveRoster(nextRoster);
      setAddingApi(false);
      setNewApiId("");
      setNewApiName("");
      setNewApiBaseUrl("");
      setNewApiKeyEnv("");
      setNewApiKeyEnvTouched(false);
      setNewApiModel("");
      setExpandedIds((prev) => new Set(prev).add(rawId));
      setFeedback(t("roster.addedApiFeedback", { name: displayName, env: envVar }));
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("roster.errorAddApi"));
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteCustomProvider(id: string) {
    if (!rosterData || BUILTIN_PROVIDER_IDS.has(id)) return;
    setSaving(true);
    setFeedback(null);
    setError(null);
    try {
      const nextRoster = structuredClone(rosterData.roster) as {
        providers: Record<string, Record<string, unknown>>;
      };
      delete nextRoster.providers[id];
      await api.saveRoster(nextRoster);
      setConfirmDeleteId(null);
      setEdits((prev) => {
        const next = { ...prev };
        delete next[id];
        return next;
      });
      setFeedback(t("roster.deletedFeedback", { id }));
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("roster.errorDelete"));
    } finally {
      setSaving(false);
    }
  }

  async function handleDiscoverModels() {
    setDiscovering(true);
    setFeedback(null);
    setError(null);
    try {
      const res = await api.discoverModels();
      if (res.updated_providers.length > 0) {
        setFeedback(t("roster.discoveredFeedback", { providers: res.updated_providers.join(", ") }));
      } else {
        setFeedback(t("roster.discoveredEmpty"));
      }
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("roster.errorDiscover"));
    } finally {
      setDiscovering(false);
    }
  }

  async function handleSync() {
    setSyncing(true);
    setFeedback(null);
    setError(null);
    try {
      const res = await api.runSync(false);
      const count = res.actions.filter((a) => a.status !== "skipped").length;
      setFeedback(t("roster.syncFeedback", { count }));
    } catch (err) {
      setError(err instanceof Error ? err.message : t("roster.errorSync"));
    } finally {
      setSyncing(false);
    }
  }

  const hasChanges = Object.keys(edits).length > 0;

  return (
    <div className="space-y-4">
      {/* Unified Studio Header Card */}
      <div className="ui-card rounded-2xl px-4 py-3.5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl tone-accent">
              <Cpu className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold tracking-tight text-[var(--ui-text)]">
                {t("roster.title")}
              </h2>
              <p className="text-xs text-[var(--ui-text-muted)]">
                {t("roster.subtitleBefore")}{" "}
                <code className="font-mono text-[var(--ui-text-secondary)]">roster.yaml</code>.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setAddingApi((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                addingApi ? "ui-btn-primary" : "ui-btn-secondary"
              }`}
            >
              <Plus className="h-3.5 w-3.5" />
              {t("roster.addApiBtn")}
            </button>
            <button
              type="button"
              disabled={discovering}
              onClick={handleDiscoverModels}
              className="inline-flex items-center gap-1.5 rounded-lg tone-accent px-3 py-1.5 text-xs font-semibold hover:opacity-90 disabled:opacity-45 transition"
            >
              <Sparkles className={`h-3.5 w-3.5 ${discovering ? "animate-spin" : ""}`} />
              {discovering ? t("roster.discoveringBtn") : t("roster.discoverBtn")}
            </button>
            <button
              type="button"
              disabled={syncing}
              onClick={handleSync}
              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
              {t("roster.syncBtn")}
            </button>
            {hasChanges && (
              <button
                type="button"
                onClick={() => setEdits({})}
                className="ui-btn-secondary inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                {t("roster.discardBtn")}
              </button>
            )}
            <button
              type="button"
              disabled={!hasChanges || saving}
              onClick={handleSave}
              className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? t("roster.savingBtn") : t("roster.saveBtn")}
            </button>
          </div>
        </div>

        {/* Summary KPI Strip + Expand All + Quick Help */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--ui-border)] pt-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full tone-ok px-2.5 py-0.5 font-semibold tabular-nums">
              <CheckCircle2 className="h-3.5 w-3.5" />
              {t("roster.kpiActive", { available: availableCount, total: providersList.length })}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full tone-info px-2.5 py-0.5 font-medium tabular-nums">
              {t("roster.kpiSubscriptions", { amount: monthlySubTotal.toFixed(0) })}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full tone-neutral px-2.5 py-0.5 font-medium tabular-nums">
              {t("roster.kpiPayg", { count: apiCount })}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              aria-expanded={showInfo}
              onClick={() => setShowInfo((v) => !v)}
              className="ui-btn-ghost inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs"
            >
              <Info className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
              {t("roster.helpBtn")}
            </button>
            <button
              type="button"
              onClick={toggleAll}
              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs"
            >
              <ChevronsUpDown className="h-3.5 w-3.5" />
              {allExpanded ? t("roster.collapseAll") : t("roster.expandAll")}
            </button>
          </div>
        </div>

        {showInfo && (
          <div className="ui-inset flex items-start gap-2 rounded-xl px-3.5 py-2.5 text-xs text-[var(--ui-text-secondary)]">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-[var(--ui-accent-text)]" />
            <span>
              <strong className="text-[var(--ui-text)]">{t("roster.helpCliStrong")}</strong>{" "}
              {t("roster.helpCliDesc")}{" "}
              <strong className="text-[var(--ui-text)]">{t("roster.helpApiStrong")}</strong>{" "}
              {t("roster.helpApiDescBefore")}{" "}
              <code className="font-mono text-[var(--ui-text)]">~/.config/kadvora-pm/.env</code>{" "}
              {t("roster.helpApiDescAfter")}
            </span>
          </div>
        )}
      </div>

      {/* Inline "+ Add API" composer for any custom OpenAI-compatible provider */}
      {addingApi && (
        <form
          onSubmit={handleAddApiProvider}
          className="ui-card rounded-2xl border-[var(--ui-accent-border)] p-4 space-y-3"
        >
          <div className="flex items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-[var(--ui-text)]">
                {t("roster.addFormTitle")}
              </h3>
              <p className="text-xs text-[var(--ui-text-muted)]">
                {t("roster.addFormSubtitle")}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setAddingApi(false)}
              className="ui-btn-ghost rounded-lg p-1.5"
              aria-label={t("roster.closeFormAria")}
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2 lg:grid-cols-5">
            <label className="space-y-1">
              <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                {t("roster.fieldId")}
              </span>
              <input
                type="text"
                required
                value={newApiId}
                onChange={(e) => {
                  const v = e.target.value;
                  setNewApiId(v);
                  if (!newApiKeyEnvTouched) {
                    const slug = v.trim().toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_+|_+$/g, "");
                    setNewApiKeyEnv(slug ? `${slug}_API_KEY` : "");
                  }
                }}
                placeholder={t("roster.fieldIdPlaceholder")}
                className="ui-input w-full px-3 py-1.5 font-mono text-xs"
              />
            </label>
            <label className="space-y-1">
              <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                {t("roster.fieldDisplayName")}
              </span>
              <input
                type="text"
                value={newApiName}
                onChange={(e) => setNewApiName(e.target.value)}
                placeholder={t("roster.fieldDisplayNamePlaceholder")}
                className="ui-input w-full px-3 py-1.5 text-xs"
              />
            </label>
            <label className="space-y-1 lg:col-span-2">
              <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                {t("roster.fieldBaseUrl")}
              </span>
              <input
                type="url"
                required
                value={newApiBaseUrl}
                onChange={(e) => setNewApiBaseUrl(e.target.value)}
                placeholder={t("roster.fieldBaseUrlPlaceholder")}
                className="ui-input w-full px-3 py-1.5 font-mono text-xs"
              />
            </label>
            <label className="space-y-1">
              <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                {t("roster.fieldEnvVar")}
              </span>
              <input
                type="text"
                required
                value={newApiKeyEnv}
                onChange={(e) => {
                  setNewApiKeyEnvTouched(true);
                  setNewApiKeyEnv(e.target.value);
                }}
                placeholder="VENICE_API_KEY"
                className="ui-input w-full px-3 py-1.5 font-mono text-xs"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <input
              type="text"
              value={newApiModel}
              onChange={(e) => setNewApiModel(e.target.value)}
              placeholder={t("roster.fieldDefaultModelPlaceholder")}
              className="ui-input min-w-[260px] flex-1 px-3 py-1.5 font-mono text-xs"
            />
            <button
              type="submit"
              disabled={saving}
              className="ui-btn-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-xs"
            >
              <Plus className="h-3.5 w-3.5" />
              {t("roster.saveApiProviderBtn")}
            </button>
          </div>
        </form>
      )}

      {feedback && <div className="rounded-xl tone-ok px-4 py-2.5 text-sm">{feedback}</div>}
      {error && <div className="rounded-xl tone-danger px-4 py-2.5 text-sm">{error}</div>}

      {/* Expandable Provider Rows */}
      <div className="space-y-2.5">
        {providersList.map((p) => {
          const draft = { ...p, ...(edits[p.id] || {}) };
          const hasDraft = Boolean(edits[p.id] && Object.keys(edits[p.id]).length > 0);
          const isOpen = expandedIds.has(p.id);
          const theme = getProviderTheme(p.id);
          const allOptions = Array.from(
            new Set([...(p.models || []), ...(draft.default_model ? [draft.default_model] : [])]),
          );
          const searchQ = (modelSearches[p.id] || "").trim().toLowerCase();
          const filteredOptions = searchQ
            ? allOptions.filter((m) => m.toLowerCase().includes(searchQ))
            : allOptions;
          const visibleOptions =
            draft.default_model && !filteredOptions.includes(draft.default_model)
              ? [draft.default_model, ...filteredOptions]
              : filteredOptions;
          const isCustom = Boolean(customModelMode[p.id]) || allOptions.length === 0;
          const isCustomProvider = !BUILTIN_PROVIDER_IDS.has(p.id);

          return (
            <div
              key={p.id}
              className={`ui-card relative overflow-hidden rounded-xl transition ${
                isOpen ? "border-[var(--ui-accent-border)]" : "hover:border-[var(--ui-border-strong)]"
              }`}
            >
              {/* Subtle left provider color bar (always visible even when expanded) */}
              <span
                aria-hidden="true"
                className="pointer-events-none absolute inset-y-0 left-0 z-10 w-1"
                style={{ backgroundColor: theme.hoodie }}
              />

              {/* Compact Collapsed Header */}
              <div className="flex flex-wrap items-center justify-between gap-3 py-3 pl-4 pr-4">
                <button
                  type="button"
                  aria-expanded={isOpen}
                  onClick={() => toggleProvider(p.id)}
                  className="flex min-w-0 flex-1 flex-wrap items-center gap-3 text-left group"
                >
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[var(--ui-surface-2)] text-[var(--ui-text-muted)] group-hover:text-[var(--ui-accent-text)] transition">
                    {isOpen ? (
                      <ChevronDown className="h-4 w-4" />
                    ) : (
                      <ChevronRight className="h-4 w-4" />
                    )}
                  </span>

                  <div className="w-[230px] shrink-0">
                    <div className="flex items-center gap-2">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-sm"
                        style={{ backgroundColor: theme.hoodie }}
                      />
                      <h3 className="text-sm font-bold text-[var(--ui-text)] group-hover:text-[var(--ui-accent-text)] transition">
                        {p.display_name}
                      </h3>
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-medium ${
                          p.kind === "cli" ? "tone-info" : "tone-neutral"
                        }`}
                      >
                        {p.kind === "cli" ? t("roster.kindCli") : t("roster.kindApi")}
                      </span>
                      {hasDraft && (
                        <span className="rounded-full tone-warn px-2 py-0.5 text-[11px] font-semibold">
                          {t("roster.unsavedBadge")}
                        </span>
                      )}
                    </div>
                    <p className="mt-0.5 text-xs text-[var(--ui-text-muted)] truncate">
                      {draft.subscription_label ||
                        (draft.billing === "api"
                          ? t("roster.fallbackApiLabel")
                          : t("roster.fallbackSubLabel"))}
                    </p>
                  </div>

                  {/* Quick At-a-Glance Chips */}
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="rounded-md border border-[var(--ui-border)] bg-[var(--ui-inset)] px-2.5 py-1 font-mono font-medium text-[var(--ui-text-secondary)]">
                      {formatModelName(draft.default_model, p.id)}
                    </span>
                    {p.kind === "api" && draft.api_key_env && (
                      <span className="inline-flex items-center gap-1 rounded-md tone-neutral px-2 py-1 font-mono text-[11px]">
                        <KeyRound className="h-3 w-3 opacity-75" />
                        {draft.api_key_env}
                      </span>
                    )}
                    <span className="rounded-md tone-neutral px-2 py-1 font-mono">
                      {allOptions.length}{" "}
                      {allOptions.length === 1 ? t("roster.modelSingular") : t("roster.modelPlural")}
                    </span>
                    <span
                      className={`rounded-md px-2.5 py-1 font-medium tabular-nums ${
                        draft.billing === "api" ? "tone-ok" : "tone-info"
                      }`}
                    >
                      {draft.billing === "api"
                        ? t("roster.billingChipApi")
                        : draft.monthly_subscription_usd
                          ? t("roster.billingChipSubPrice", {
                              amount: draft.monthly_subscription_usd,
                            })
                          : t("roster.billingChipSub")}
                    </span>
                  </div>
                </button>

                <div className="flex shrink-0 items-center gap-2.5">
                  {p.available ? (
                    <span className="inline-flex items-center gap-1 rounded-full tone-ok px-2.5 py-0.5 text-xs font-semibold">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      {t("roster.statusAvailable")}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full tone-neutral px-2.5 py-0.5 text-xs font-medium">
                      <XCircle className="h-3.5 w-3.5" />
                      {t("roster.statusUnavailable")}
                    </span>
                  )}

                  <button
                    type="button"
                    onClick={() => toggleProvider(p.id)}
                    className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs"
                  >
                    <SlidersHorizontal className="h-3.5 w-3.5" />
                    {isOpen ? t("roster.hideBtn") : t("roster.configureBtn")}
                  </button>
                </div>
              </div>

              {/* Expanded Configuration Drawer */}
              {isOpen && (
                <div className="border-t border-[var(--ui-border)] bg-[var(--ui-inset)]/65 px-5 py-4 space-y-4">
                  <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
                    <label className="space-y-1">
                      <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                        {t("roster.activationLabel")}
                      </span>
                      <StyledSelect
                        value={String(draft.enabled_setting)}
                        onChange={(v) => {
                          updateLocal(p.id, {
                            enabled_setting: v === "auto" ? "auto" : v === "true",
                          });
                        }}
                        className="w-full"
                      >
                        <option value="auto">{t("roster.activationAuto")}</option>
                        <option value="true">{t("roster.activationForce")}</option>
                        <option value="false">{t("roster.activationOff")}</option>
                      </StyledSelect>
                    </label>

                    <label className="space-y-1">
                      <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                        {t("roster.billingLabel")}
                      </span>
                      <StyledSelect
                        value={draft.billing}
                        onChange={(v) =>
                          updateLocal(p.id, { billing: v as "subscription" | "api" })
                        }
                        className="w-full"
                      >
                        <option value="subscription">{t("roster.billingOptionSub")}</option>
                        <option value="api">{t("roster.billingOptionApi")}</option>
                      </StyledSelect>
                    </label>

                    <label className="space-y-1">
                      <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                        {t("roster.effortLabel")}
                      </span>
                      <StyledSelect
                        value={draft.default_effort}
                        onChange={(v) => updateLocal(p.id, { default_effort: v })}
                        className="w-full"
                      >
                        <option value="low">low</option>
                        <option value="medium">medium</option>
                        <option value="high">high</option>
                        <option value="xhigh">xhigh</option>
                      </StyledSelect>
                    </label>

                    <div className="space-y-1 sm:col-span-2">
                      <div className="flex items-center justify-between gap-2">
                        <label
                          htmlFor={`model-field-${p.id}`}
                          className="text-xs font-medium text-[var(--ui-text-secondary)]"
                        >
                          {t("roster.defaultModelLabel", { count: allOptions.length })}
                        </label>
                        {allOptions.length > 0 && (
                          <button
                            type="button"
                            onClick={() =>
                              setCustomModelMode((prev) => ({ ...prev, [p.id]: !prev[p.id] }))
                            }
                            className="text-xs font-medium text-[var(--ui-accent-text)] hover:underline"
                          >
                            {isCustom ? t("roster.chooseFromList") : t("roster.enterManualId")}
                          </button>
                        )}
                      </div>
                      {isCustom ? (
                        <input
                          id={`model-field-${p.id}`}
                          type="text"
                          value={draft.default_model}
                          onChange={(e) => updateLocal(p.id, { default_model: e.target.value })}
                          placeholder={t("roster.manualModelPlaceholder")}
                          className="ui-input w-full px-3 py-2 font-mono text-sm"
                        />
                      ) : (
                        <div className="space-y-1.5">
                          {allOptions.length > 15 && (
                            <div className="relative">
                              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--ui-text-muted)]" />
                              <input
                                type="text"
                                aria-label={t("roster.filterModelsAria", { name: p.display_name })}
                                value={modelSearches[p.id] || ""}
                                onChange={(e) =>
                                  setModelSearches((prev) => ({ ...prev, [p.id]: e.target.value }))
                                }
                                placeholder={t("roster.filterModelsPlaceholder", {
                                  count: allOptions.length,
                                  name: p.display_name,
                                })}
                                className="ui-input w-full py-1.5 pl-8 pr-3 font-mono text-xs"
                              />
                            </div>
                          )}
                          <StyledSelect
                            id={`model-field-${p.id}`}
                            value={draft.default_model}
                            onChange={(v) => updateLocal(p.id, { default_model: v })}
                            className="w-full"
                          >
                            {visibleOptions.map((m) => (
                              <option key={m} value={m}>
                                {formatModelName(m, p.id)} ({m})
                              </option>
                            ))}
                          </StyledSelect>
                        </div>
                      )}
                    </div>

                    <label className="space-y-1">
                      <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                        {t("roster.monthlyFeeLabel")}
                      </span>
                      <input
                        type="number"
                        min={0}
                        step={1}
                        value={draft.monthly_subscription_usd}
                        onChange={(e) =>
                          updateLocal(p.id, { monthly_subscription_usd: Number(e.target.value) || 0 })
                        }
                        className="ui-input w-full px-3 py-2 font-mono text-sm"
                      />
                    </label>

                    {p.kind === "api" && (
                      <>
                        <label className="space-y-1 sm:col-span-2">
                          <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--ui-text-secondary)]">
                            <Globe className="h-3.5 w-3.5 opacity-75" />
                            {t("roster.baseUrlLabel")}
                          </span>
                          <input
                            type="text"
                            value={draft.base_url || ""}
                            onChange={(e) => updateLocal(p.id, { base_url: e.target.value })}
                            placeholder={t("roster.baseUrlPlaceholder")}
                            className="ui-input w-full px-3 py-2 font-mono text-xs"
                          />
                        </label>
                        <label className="space-y-1">
                          <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--ui-text-secondary)]">
                            <KeyRound className="h-3.5 w-3.5 opacity-75" />
                            {t("roster.apiKeyEnvLabel")}
                          </span>
                          <input
                            type="text"
                            value={draft.api_key_env || ""}
                            onChange={(e) => updateLocal(p.id, { api_key_env: e.target.value })}
                            placeholder={t("roster.apiKeyEnvPlaceholder")}
                            className="ui-input w-full px-3 py-2 font-mono text-xs"
                          />
                        </label>
                      </>
                    )}

                    <label className="space-y-1 sm:col-span-2 lg:col-span-3">
                      <span className="block text-xs font-medium text-[var(--ui-text-secondary)]">
                        {t("roster.planLabel")}
                      </span>
                      <input
                        type="text"
                        value={draft.subscription_label}
                        onChange={(e) => updateLocal(p.id, { subscription_label: e.target.value })}
                        placeholder={t("roster.planPlaceholder")}
                        className="ui-input w-full px-3 py-2 text-sm"
                      />
                    </label>
                  </div>

                  {/* Compact Footer: Strengths chips + Binary/Env path + Delete custom */}
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--ui-border)] pt-3 text-xs">
                    {p.strengths.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {p.strengths.map((s, idx) => (
                          <span
                            key={idx}
                            className="rounded-md tone-neutral px-2 py-0.5 text-xs"
                          >
                            {s}
                          </span>
                        ))}
                      </div>
                    )}
                    <div className="flex items-center gap-3">
                      <span className="font-mono text-xs text-[var(--ui-text-muted)]">
                        {p.binary_path || p.note || t("roster.envConfiguredFallback")}
                      </span>
                      {isCustomProvider &&
                        (confirmDeleteId === p.id ? (
                          <div className="inline-flex items-center gap-1.5 rounded-lg tone-danger px-2.5 py-1">
                            <span>{t("roster.deleteConfirmPrompt")}</span>
                            <button
                              type="button"
                              disabled={saving}
                              onClick={() => handleDeleteCustomProvider(p.id)}
                              className="ui-btn-solid-danger rounded px-2 py-0.5 text-xs"
                            >
                              {t("roster.yes")}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              className="ui-btn-secondary rounded px-2 py-0.5 text-xs"
                            >
                              {t("roster.no")}
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(p.id)}
                            className="ui-btn-ghost inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs hover:text-[var(--sem-danger-text)]"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            {t("roster.deleteBtn")}
                          </button>
                        ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
