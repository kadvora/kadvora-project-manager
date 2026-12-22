import { RunEffort } from "./EffortControl";
import { useEffect, useRef, useState } from "react";
import {
  Activity,
  Coins,
  Cpu,
  Database,
  DollarSign,
  FolderKanban,
  Gauge,
  Layers,
  RefreshCw,
  Search,
  Wallet,
} from "lucide-react";
import { api } from "../api";
import { translate, useI18n } from "../i18n";
import {
  computeCacheHitPct,
  formatApiCost,
  formatModelName,
  formatProviderShortLabel,
  getProviderTheme,
} from "../officeData";
import type {
  Lang,
  ModelCatalogResponse,
  ProviderQuota,
  ProviderStatus,
  QuotasResponse,
  UsageSummary,
} from "../types";
import { StyledSelect } from "./StyledSelect";
import { WeeklyEfficiencyPanel, formatTierLabel } from "./WeeklyEfficiencyPanel";

interface CostsViewProps {
  projectId?: string;
  providers: ProviderStatus[];
  refreshKey: number;
}

type BreakdownTab = "provider" | "project" | "model" | "catalog";

export interface QuotaLevel {
  barClass: string;
  textClass: string;
  badgeClass: string;
  label: string;
  severity: "ok" | "warn" | "low" | "critical";
}

export function quotaLevelFromPct(remainingPct: number, lang: Lang = "es"): QuotaLevel {
  if (remainingPct >= 60) {
    return {
      barClass: "bg-[var(--sem-ok-bar)]",
      textClass: "text-[var(--sem-ok-text)]",
      badgeClass: "tone-ok",
      label: translate(lang, "costs.level.ok"),
      severity: "ok",
    };
  }
  if (remainingPct >= 35) {
    return {
      barClass: "bg-[var(--sem-warn-bar)]",
      textClass: "text-[var(--sem-warn-text)]",
      badgeClass: "tone-warn",
      label: translate(lang, "costs.level.warn"),
      severity: "warn",
    };
  }
  if (remainingPct >= 15) {
    return {
      barClass: "bg-[var(--sem-low-bar)]",
      textClass: "text-[var(--sem-low-text)]",
      badgeClass: "tone-low",
      label: translate(lang, "costs.level.low"),
      severity: "low",
    };
  }
  return {
    barClass: "bg-[var(--sem-danger-bar)]",
    textClass: "text-[var(--sem-danger-text)]",
    badgeClass: "tone-danger",
    label: translate(lang, "costs.level.critical"),
    severity: "critical",
  };
}

export function quotaLevelFromBalance(
  balance: NonNullable<ProviderQuota["balance"]>,
  lang: Lang = "es",
): { pct: number; level: QuotaLevel } {
  const remaining = balance.account_remaining_usd ?? balance.limit_remaining_usd;
  const total = balance.total_credits_usd ?? balance.limit_usd;
  if (remaining != null && total != null && total > 0) {
    const pct = Math.max(0, Math.min(100, (remaining / total) * 100));
    return { pct, level: quotaLevelFromPct(pct, lang) };
  }
  if (remaining != null) {
    const pct = remaining >= 10 ? 85 : remaining >= 5 ? 48 : remaining >= 2 ? 24 : 8;
    return { pct, level: quotaLevelFromPct(pct, lang) };
  }
  return { pct: 100, level: quotaLevelFromPct(100, lang) };
}

function formatReset(iso?: string | null, fallback?: string, lang: Lang = "es"): string {
  if (fallback && fallback.length <= 70) return fallback;
  if (!iso) return "";
  const diffMs = new Date(iso).getTime() - Date.now();
  if (Number.isNaN(diffMs) || diffMs <= 0) return translate(lang, "costs.resetSoon");
  const mins = Math.round(diffMs / 60_000);
  if (mins < 60) return translate(lang, "costs.resetsInMins", { mins });
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return translate(lang, "costs.resetsInHours", { hrs, mins: mins % 60 });
  const days = Math.floor(hrs / 24);
  return translate(lang, "costs.resetsInDays", { days, hrs: hrs % 24 });
}

export function QuotaCardsGrid({
  quotas,
  loading,
  onRefresh,
  compact = false,
}: {
  quotas: QuotasResponse | null;
  loading: boolean;
  onRefresh?: () => void;
  compact?: boolean;
}) {
  const { lang, t } = useI18n();
  const items: ProviderQuota[] = quotas?.providers || [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <Gauge className="h-5 w-5 text-[var(--sem-ok-text)]" />
            <h3 className="text-lg font-semibold tracking-tight text-[var(--ui-text)]">
              {t("costs.quotasTitle")}
            </h3>
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-[var(--ui-text-muted)]">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[var(--sem-ok-bar)]" /> ≥60% {t("costs.level.ok")}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[var(--sem-warn-bar)]" /> 35–59% {t("costs.level.warn")}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[var(--sem-low-bar)]" /> 15–34% {t("costs.level.low")}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-[var(--sem-danger-bar)]" /> &lt;15% {t("costs.level.critical")}
            </span>
          </div>
        </div>
        {onRefresh && (
          <button
            type="button"
            disabled={loading}
            onClick={onRefresh}
            className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            {loading ? t("costs.refreshingQuotas") : t("costs.refreshQuotas")}
          </button>
        )}
      </div>

      {items.length === 0 ? (
        <div className="ui-card rounded-2xl p-6 text-center text-sm text-[var(--ui-text-muted)]">
          {loading ? t("costs.loadingQuotas") : t("costs.noQuotas")}
        </div>
      ) : (
      <div
        className={`grid grid-cols-1 gap-4 ${
          compact
            ? "md:grid-cols-2"
            : items.length > 4
              ? "md:grid-cols-2 xl:grid-cols-3"
              : "md:grid-cols-2 xl:grid-cols-4"
        }`}
      >
        {items.map((pq) => (
          <div
            key={pq.provider}
            className="ui-card flex flex-col justify-between rounded-2xl p-4 space-y-2.5"
          >
            <div>
              <div className="flex items-start justify-between gap-2">
                <span className="min-w-0 text-sm font-bold leading-snug text-[var(--ui-text)]">
                  {pq.display_name}
                </span>
                <span
                  className={`shrink-0 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                    pq.status === "live"
                      ? "tone-ok"
                      : pq.status === "error"
                        ? "tone-danger"
                        : "tone-neutral"
                  }`}
                >
                  {pq.status === "live"
                    ? t("costs.statusLive")
                    : pq.status === "not_installed"
                      ? t("costs.statusNotInstalled")
                      : pq.status === "unconfigured"
                        ? t("costs.statusUnconfigured")
                        : pq.status === "setup_hint"
                          ? t("costs.statusSetupHint")
                          : t("costs.statusWarning")}
                </span>
              </div>
              <p className="mt-0.5 font-mono text-xs text-[var(--ui-text-muted)] truncate" title={pq.source}>
                {pq.source}
              </p>

              {/* Subscription percentage buckets — compact 2-col layout when a group has 2 buckets */}
              {pq.groups && pq.groups.length > 0 && (
                <div className="mt-3 space-y-3">
                  {pq.groups.map((grp) => (
                    <div key={grp.name} className="space-y-2">
                      <div className="text-xs font-semibold text-[var(--ui-text-secondary)]">
                        {grp.name}
                      </div>
                      <div
                        className={
                          grp.buckets.length >= 2 && (pq.groups?.length || 0) > 1
                            ? "grid grid-cols-2 gap-2.5"
                            : "space-y-2.5"
                        }
                      >
                        {grp.buckets.map((b) => {
                          const pct = b.remaining_pct ?? 0;
                          const level = quotaLevelFromPct(pct, lang);
                          const dense = grp.buckets.length >= 2 && (pq.groups?.length || 0) > 1;
                          const resetLabel = formatReset(b.reset_time, b.description, lang);
                          return (
                            <div key={b.id || b.name} className="space-y-1">
                              <div className="flex items-center justify-between gap-1 text-xs">
                                <span className="text-[var(--ui-text-secondary)] truncate">
                                  {b.window === "5h"
                                    ? "5h"
                                    : b.window === "weekly"
                                      ? t("costs.windowWeekly")
                                      : b.name}
                                </span>
                                <div className="flex items-center gap-1 shrink-0">
                                  {!dense && (
                                    <span
                                      className={`rounded-full px-2 py-0.5 text-xs font-semibold ${level.badgeClass}`}
                                    >
                                      {level.label}
                                    </span>
                                  )}
                                  <span className={`font-mono text-xs font-bold tabular-nums ${level.textClass}`}>
                                    {pct.toFixed(0)}%
                                  </span>
                                </div>
                              </div>
                              <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--ui-surface-2)]">
                                <div
                                  className={`h-full rounded-full transition-all ${level.barClass}`}
                                  style={{ width: `${Math.max(2, pct)}%` }}
                                />
                              </div>
                              {(b.reset_time || b.description) && (
                                <div
                                  className="text-xs text-[var(--ui-text-muted)] truncate"
                                  title={resetLabel}
                                >
                                  {resetLabel}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* API balance (OpenRouter) with 4-color traffic-light semaphore */}
              {pq.balance &&
                (() => {
                  const { pct: balPct, level: balLevel } = quotaLevelFromBalance(pq.balance, lang);
                  const remainingUsd = pq.balance.account_remaining_usd ?? pq.balance.limit_remaining_usd;
                  const totalUsd = pq.balance.total_credits_usd ?? pq.balance.limit_usd;
                  return (
                    <div className="mt-3.5 space-y-2.5">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--ui-text-secondary)]">
                          <Wallet className={`h-4 w-4 ${balLevel.textClass}`} />
                          {t("costs.remainingBalance")}
                        </span>
                        <div className="flex items-center gap-2">
                          <span
                            className={`rounded-full px-2 py-0.5 text-xs font-semibold ${balLevel.badgeClass}`}
                          >
                            {balLevel.label}
                          </span>
                          <span className={`font-mono text-xl font-bold tabular-nums ${balLevel.textClass}`}>
                            {remainingUsd != null ? `$${remainingUsd.toFixed(2)}` : t("costs.noCap")}
                          </span>
                        </div>
                      </div>
                      {remainingUsd != null && (
                        <div className="space-y-1.5">
                          <div className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--ui-surface-2)]">
                            <div
                              className={`h-full rounded-full transition-all ${balLevel.barClass}`}
                              style={{ width: `${Math.max(3, balPct)}%` }}
                            />
                          </div>
                          {totalUsd != null && totalUsd > 0 && (
                            <div className="flex justify-between font-mono text-xs text-[var(--ui-text-muted)] tabular-nums">
                              <span>{t("costs.pctAvailable", { pct: balPct.toFixed(0) })}</span>
                              <span>{t("costs.ofTotal", { amount: totalUsd.toFixed(2) })}</span>
                            </div>
                          )}
                        </div>
                      )}
                      <div className="ui-inset grid grid-cols-3 gap-2 rounded-xl p-2.5 text-center font-mono text-xs tabular-nums">
                        <div>
                          <div className="text-[var(--ui-text-muted)]">{t("costs.today")}</div>
                          <div className="mt-0.5 font-semibold text-[var(--ui-text)]">
                            ${(pq.balance.usage_daily_usd || 0).toFixed(3)}
                          </div>
                        </div>
                        <div>
                          <div className="text-[var(--ui-text-muted)]">{t("costs.sevenDays")}</div>
                          <div className="mt-0.5 font-semibold text-[var(--ui-text)]">
                            ${(pq.balance.usage_weekly_usd || 0).toFixed(3)}
                          </div>
                        </div>
                        <div>
                          <div className="text-[var(--ui-text-muted)]">{t("costs.month")}</div>
                          <div className="mt-0.5 font-semibold text-[var(--ui-text)]">
                            ${(pq.balance.usage_monthly_usd || 0).toFixed(2)}
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })()}

              {/* Live API provider without USD balance endpoint (e.g. Lutheos, OpenUncensored, custom APIs) */}
              {pq.status === "live" &&
                !pq.balance &&
                (!pq.groups || pq.groups.length === 0) &&
                pq.note && (
                  <p className="mt-3 rounded-xl tone-ok px-3 py-2.5 text-xs leading-relaxed">
                    {pq.note}
                  </p>
                )}

              {/* Helpful note when not live */}
              {pq.status !== "live" && pq.note && (
                <p className="ui-inset mt-3 rounded-xl p-3 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                  {pq.note}
                </p>
              )}
            </div>
          </div>
        ))}
      </div>
      )}
    </div>
  );
}

export function CostsView({ projectId, providers, refreshKey }: CostsViewProps) {
  const { lang, locale, t } = useI18n();
  const [days, setDays] = useState(30);
  const [breakdownTab, setBreakdownTab] = useState<BreakdownTab>("provider");
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [quotas, setQuotas] = useState<QuotasResponse | null>(null);
  const [catalog, setCatalog] = useState<ModelCatalogResponse | null>(null);
  const [loadingUsage, setLoadingUsage] = useState(true);
  const [loadingQuotas, setLoadingQuotas] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [providerFilter, setProviderFilter] = useState<string>("all");
  const [catalogScope, setCatalogScope] = useState<"active" | "all">("active");
  const [catalogSearch, setCatalogSearch] = useState<string>("");

  function loadQuotas(force = false) {
    setLoadingQuotas(true);
    api
      .getQuotas(force)
      .then(setQuotas)
      .catch(() => {})
      .finally(() => setLoadingQuotas(false));
  }

  useEffect(() => {
    loadQuotas(false);
    api.getCatalog().then(setCatalog).catch(() => {});
  }, []);

  const pageSize = 100;
  const [history, setHistory] = useState({ projectId, offset: 0 });
  const offset = history.projectId === projectId ? history.offset : 0;
  useEffect(() => {
    setHistory({ projectId, offset: 0 });
  }, [projectId]);
  const [query, setQuery] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 200);
    return () => window.clearTimeout(timer);
  }, [search]);

  // Coalesce stream notifications without cancelling in-flight requests on every frame.
  const [usageRevision, setUsageRevision] = useState(refreshKey);
  const lastRefresh = useRef(Date.now());
  useEffect(() => {
    if (usageRevision === refreshKey) return;
    const wait = Math.max(0, 3000 - (Date.now() - lastRefresh.current));
    const timer = window.setTimeout(() => {
      lastRefresh.current = Date.now();
      setUsageRevision(refreshKey);
    }, wait);
    return () => window.clearTimeout(timer);
  }, [refreshKey, usageRevision]);

  const loadedPeriod = useRef("");
  const period = JSON.stringify([projectId, days]);
  const scope = JSON.stringify([period, providerFilter, query, offset]);
  const [loadedScope, setLoadedScope] = useState("");
  useEffect(() => {
    let active = true;
    if (loadedPeriod.current !== period) {
      setLoadingUsage(true);
      setUsage(null);
    }
    setError(null);
    api.getUsage(projectId, days, {
      search: query,
      provider: providerFilter === "all" ? undefined : providerFilter,
      limit: pageSize,
      offset,
    }).then((data) => {
      if (!active) return;
      if (offset > 0 && data.history_count <= offset) {
        setHistory({ projectId, offset: 0 });
        return;
      }
      setUsage(data);
      setLoadedScope(scope);
      loadedPeriod.current = period;
    }).catch((err) => {
      if (active) setError(err instanceof Error ? err.message : t("costs.errorLoadUsage"));
    }).finally(() => {
      if (active) setLoadingUsage(false);
    });
    return () => { active = false; };
  }, [projectId, days, usageRevision, query, providerFilter, offset, period, scope]);

  const effectiveProviders = providers;
  const totals = usage?.totals;
  const totalTokens = (totals?.total_input_tokens || 0) + (totals?.total_output_tokens || 0);
  const cacheRatio = totals
    ? computeCacheHitPct(totals.total_input_tokens, totals.total_cached_tokens)
    : 0;

  const monthlySubTotal = effectiveProviders
    .filter((p) => p.available && p.billing === "subscription")
    .reduce((acc, p) => acc + (p.monthly_subscription_usd || 0), 0);

  const waitingForHistory = scope !== loadedScope || query !== search.trim();
  const filteredPrompts = waitingForHistory ? [] : usage?.per_prompt ?? [];
  const count = waitingForHistory ? 0 : usage?.history_count ?? filteredPrompts.length;

  const maxProviderEquiv = Math.max(
    0.0001,
    ...(usage?.by_provider || []).map((p) => Math.max(p.api_spend_usd, p.estimated_equivalent_usd)),
  );

  return (
    <div className="space-y-6">
      {/* 1. HERO: Live Remaining Quotas & Balances */}
      <QuotaCardsGrid
        quotas={quotas}
        loading={loadingQuotas}
        onRefresh={() => loadQuotas(true)}
      />

      {error && <div className="rounded-xl tone-danger px-4 py-3 text-sm">{error}</div>}

      {/* 2. KPI Summary + Time Window */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-lg font-semibold tracking-tight text-[var(--ui-text)]">
            {t("costs.accumulatedTitle")}
          </h3>
          <div className="inline-flex rounded-lg border border-[var(--ui-border-strong)] bg-[var(--ui-inset)] p-1">
            {[7, 30, 90].map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => { setDays(d); setHistory({ projectId, offset: 0 }); }}
                className={`rounded-md px-3.5 py-1 text-sm font-medium transition ${
                  days === d
                    ? "ui-pill-active"
                    : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                }`}
              >
                {d}d
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="ui-card rounded-2xl p-5">
            <div className="flex items-center justify-between text-sm font-medium text-[var(--sem-ok-text)]">
              <span>{t("costs.kpiApiSpend")}</span>
              <DollarSign className="h-4 w-4" />
            </div>
            <div className="mt-2 font-mono text-2xl font-bold text-[var(--ui-text)] tabular-nums">
              ${(totals?.api_spend_usd || 0).toFixed(4)}
            </div>
            <p className="mt-1.5 text-xs text-[var(--ui-text-muted)]">
              {totals?.api_reported_usd == null ? t("costs.kpiApiSpendSub") : t("costs.breakdown", {
                reported: totals.api_reported_usd.toFixed(4),
                estimated: totals.api_estimated_usd.toFixed(4),
                unknown: totals.api_unknown_runs,
              })}
            </p>
          </div>

          <div className="ui-card rounded-2xl p-5">
            <div className="flex items-center justify-between text-sm font-medium text-[var(--sem-info-text)]">
              <span>{t("costs.kpiSubEquiv")}</span>
              <Coins className="h-4 w-4" />
            </div>
            <div className="mt-2 font-mono text-2xl font-bold text-[var(--ui-text)] tabular-nums">
              ~${(totals?.subscription_equiv_usd || 0).toFixed(2)}
            </div>
            <p className="mt-1.5 text-xs text-[var(--ui-text-muted)]">
              {t("costs.kpiSubPlans", { amount: monthlySubTotal.toFixed(0) })}
            </p>
          </div>

          <div className="ui-card rounded-2xl p-5">
            <div className="flex items-center justify-between text-sm font-medium text-[var(--ui-text-secondary)]">
              <span>{t("costs.kpiTotalTokens")}</span>
              <Cpu className="h-4 w-4 text-[var(--ui-accent-text)]" />
            </div>
            <div className="mt-2 font-mono text-2xl font-bold text-[var(--ui-text)] tabular-nums">
              {totalTokens.toLocaleString(locale)}
            </div>
            <p className="mt-1.5 text-xs text-[var(--ui-text-muted)]">
              {t("costs.kpiCacheSaved")}{" "}
              <strong className="text-[var(--sem-ok-text)]">{cacheRatio}%</strong>
            </p>
          </div>

          <div className="ui-card rounded-2xl p-5">
            <div className="flex items-center justify-between text-sm font-medium text-[var(--ui-text-secondary)]">
              <span>{t("costs.kpiPromptsRun")}</span>
              <Activity className="h-4 w-4 text-[var(--sem-warn-text)]" />
            </div>
            <div className="mt-2 font-mono text-2xl font-bold text-[var(--ui-text)] tabular-nums">
              {totals?.total_runs || 0}
            </div>
            <p className="mt-1.5 text-xs text-[var(--ui-text-muted)]">
              {t("costs.kpiAgentTime", {
                seconds: ((totals?.total_duration_ms || 0) / 1000).toFixed(0),
              })}
            </p>
          </div>
        </div>
      </div>

      {/* 2.5. Weekly Efficiency & Quality Scorecard (7d vs 7d) + Live Catalog Strip */}
      <WeeklyEfficiencyPanel
        projectId={projectId}
        refreshKey={usageRevision}
        catalog={catalog}
        onCatalogUpdated={setCatalog}
      />

      {/* 3. Single Clean Tabbed Breakdown Card */}
      <div className="ui-card rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex flex-wrap rounded-xl border border-[var(--ui-border-strong)] bg-[var(--ui-inset)] p-1 text-sm">
            <button
              type="button"
              onClick={() => setBreakdownTab("provider")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium transition ${
                breakdownTab === "provider"
                  ? "ui-pill-active"
                  : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
              }`}
            >
              <Layers className="h-4 w-4" />
              {t("costs.tabProvider")}
            </button>
            <button
              type="button"
              onClick={() => setBreakdownTab("project")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium transition ${
                breakdownTab === "project"
                  ? "ui-pill-active"
                  : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
              }`}
            >
              <FolderKanban className="h-4 w-4" />
              {t("costs.tabProject")}
            </button>
            <button
              type="button"
              onClick={() => setBreakdownTab("model")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium transition ${
                breakdownTab === "model"
                  ? "ui-pill-active"
                  : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
              }`}
            >
              <Cpu className="h-4 w-4" />
              {t("costs.tabModel")}
            </button>
            <button
              type="button"
              onClick={() => setBreakdownTab("catalog")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 font-medium transition ${
                breakdownTab === "catalog"
                  ? "ui-pill-active"
                  : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
              }`}
            >
              <Database className="h-4 w-4" />
              {t("costs.tabCatalog")}
            </button>
          </div>
          <span className="text-xs font-medium text-[var(--ui-text-muted)]">
            {t("costs.lastDays", { days })}
          </span>
        </div>

        {loadingUsage ? (
          <p className="py-4 text-sm text-[var(--ui-text-muted)]">{t("costs.loadingBreakdown")}</p>
        ) : breakdownTab === "provider" ? (
          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
            {(usage?.by_provider || []).length === 0 ? (
              <p className="text-sm text-[var(--ui-text-muted)]">{t("costs.emptyProvider")}</p>
            ) : (
              usage!.by_provider.map((row) => {
                const value = Math.max(row.api_spend_usd, row.estimated_equivalent_usd);
                const pct = Math.max(5, Math.round((value / maxProviderEquiv) * 100));
                const isApi = row.billing_type === "api";
                return (
                  <div
                    key={`${row.provider}-${row.billing_type}`}
                    className="ui-inset rounded-xl p-4 space-y-2.5"
                  >
                    <div className="flex items-center justify-between text-sm">
                      <div className="flex items-center gap-2">
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-sm"
                          style={{ backgroundColor: getProviderTheme(row.provider).hoodie }}
                        />
                        <span className="font-bold text-[var(--ui-text)]">
                          {formatProviderShortLabel(row.provider, lang)}
                        </span>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                            isApi ? "tone-ok" : "tone-info"
                          }`}
                        >
                          {isApi ? t("costs.badgeApiPayg") : t("costs.badgeSubscription")}
                        </span>
                      </div>
                      <span className="font-mono text-sm font-bold text-[var(--ui-text)] tabular-nums">
                        {isApi
                          ? `$${row.api_spend_usd.toFixed(4)}`
                          : `~$${row.estimated_equivalent_usd.toFixed(2)} eq.`}
                      </span>
                    </div>
                    <div className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--ui-surface-2)]">
                      <div
                        className={`h-full rounded-full ${
                          isApi ? "bg-[var(--sem-ok-bar)]" : "bg-[var(--sem-info-bar)]"
                        }`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                    <div className="flex justify-between text-xs text-[var(--ui-text-muted)] tabular-nums">
                      <span>
                        {row.run_count} prompts ·{" "}
                        {(row.input_tokens + row.output_tokens).toLocaleString(locale)} tok
                      </span>
                      <span>{(row.duration_ms / 1000).toFixed(0)}s</span>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        ) : breakdownTab === "project" ? (
          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
            {(usage?.by_project || []).length === 0 ? (
              <p className="text-sm text-[var(--ui-text-muted)]">{t("costs.emptyProject")}</p>
            ) : (
              usage!.by_project.map((proj) => (
                <div key={proj.project_id} className="ui-inset rounded-xl p-4 space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-base font-semibold text-[var(--ui-text)]">
                      {proj.project_name}
                    </span>
                    <span className="rounded-full tone-neutral px-2.5 py-0.5 text-xs font-medium">
                      {proj.run_count} prompts
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-sm tabular-nums">
                    <span className="text-[var(--sem-ok-text)]">
                      {t("costs.projectApiReal", { amount: proj.api_spend_usd.toFixed(4) })}
                    </span>
                    <span className="text-[var(--sem-info-text)]">
                      {t("costs.projectEquivTotal", {
                        amount: proj.estimated_equivalent_usd.toFixed(2),
                      })}
                    </span>
                  </div>
                  <div className="text-xs text-[var(--ui-text-muted)] tabular-nums">
                    {t("costs.totalTokensCount", {
                      count: (proj.input_tokens + proj.output_tokens).toLocaleString(locale),
                    })}
                  </div>
                </div>
              ))
            )}
          </div>
        ) : breakdownTab === "model" ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {(usage?.by_model || []).length === 0 ? (
              <p className="text-sm text-[var(--ui-text-muted)]">{t("costs.emptyModel")}</p>
            ) : (
              usage!.by_model.map((m) => (
                <div
                  key={`${m.provider}-${m.model}-${m.billing_type}`}
                  className="ui-inset rounded-xl p-3.5 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-sm font-semibold text-[var(--ui-text)] truncate" title={m.model}>
                      {formatModelName(m.model, m.provider)}
                    </span>
                    <span
                      className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[11px] font-bold text-neutral-950"
                      style={{ backgroundColor: getProviderTheme(m.provider).accent }}
                    >
                      {formatProviderShortLabel(m.provider, lang)}
                    </span>
                  </div>
                  <div className="flex items-center justify-between font-mono text-xs tabular-nums">
                    <span className="text-[var(--ui-text-muted)]">
                      {m.run_count} runs · {(m.input_tokens + m.output_tokens).toLocaleString(locale)} tok
                    </span>
                    <span
                      className={
                        m.billing_type === "api"
                          ? "text-[var(--sem-ok-text)] font-bold"
                          : "text-[var(--sem-info-text)] font-semibold"
                      }
                    >
                      {m.billing_type === "api"
                        ? `$${m.api_spend_usd.toFixed(4)}`
                        : `~$${m.estimated_equivalent_usd.toFixed(2)}`}
                    </span>
                  </div>
                </div>
              ))
            )}
          </div>
        ) : (
          <div className="space-y-3.5">
            {(() => {
              const allModels = catalog?.models || [];
              const activeModels = allModels.filter((m) => m.is_active !== false);
              const basePool =
                catalogScope === "active" && activeModels.length > 0 ? activeModels : allModels;
              const q = catalogSearch.trim().toLowerCase();
              const visibleModels = q
                ? basePool.filter(
                    (m) =>
                      m.model.toLowerCase().includes(q) ||
                      m.provider.toLowerCase().includes(q) ||
                      m.canonical_id.toLowerCase().includes(q),
                  )
                : basePool;

              return (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <div className="inline-flex rounded-lg border border-[var(--ui-border-strong)] bg-[var(--ui-inset)] p-0.5 text-xs">
                        <button
                          type="button"
                          onClick={() => setCatalogScope("active")}
                          className={`rounded-md px-3 py-1 font-medium transition ${
                            catalogScope === "active"
                              ? "ui-pill-active"
                              : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                          }`}
                        >
                          {t("costs.catalog.filterActive", { count: activeModels.length })}
                        </button>
                        <button
                          type="button"
                          onClick={() => setCatalogScope("all")}
                          className={`rounded-md px-3 py-1 font-medium transition ${
                            catalogScope === "all"
                              ? "ui-pill-active"
                              : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                          }`}
                        >
                          {t("costs.catalog.filterAll", { count: allModels.length })}
                        </button>
                      </div>
                      <span className="text-xs text-[var(--ui-text-muted)]">
                        {t("costs.catalog.freeTierNote")}
                      </span>
                    </div>

                    <div className="relative">
                      <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--ui-text-muted)]" />
                      <input
                        type="text"
                        value={catalogSearch}
                        onChange={(e) => setCatalogSearch(e.target.value)}
                        placeholder={t("costs.catalog.searchPlaceholder")}
                        aria-label={t("costs.catalog.searchPlaceholder")}
                        className="ui-input py-1.5 pl-8 pr-3 text-xs"
                      />
                    </div>
                  </div>

                  <div className="overflow-x-auto">
                    {visibleModels.length === 0 ? (
                      <p className="py-4 text-sm text-[var(--ui-text-muted)]">{t("costs.catalog.empty")}</p>
                    ) : (
                      <table className="w-full text-left text-sm">
                        <thead>
                          <tr className="border-b border-[var(--ui-border)] text-xs uppercase tracking-wider text-[var(--ui-text-muted)]">
                            <th className="pb-3 pr-3 font-semibold">{t("costs.catalog.colModel")}</th>
                            <th className="pb-3 pr-3 font-semibold">{t("costs.catalog.colTier")}</th>
                            <th className="pb-3 pr-3 font-semibold text-right">{t("costs.catalog.colRates")}</th>
                            <th className="pb-3 pr-3 font-semibold text-right">{t("costs.catalog.colBenchmarks")}</th>
                            <th className="pb-3 pr-3 font-semibold text-right">{t("costs.catalog.colSpeed")}</th>
                            <th className="pb-3 font-semibold text-right">{t("costs.catalog.colLocal")}</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[var(--ui-border)]">
                          {visibleModels.map((entry) => {
                            const tierMeta = formatTierLabel(entry.tier, t);
                            const rates = entry.pricing_per_1m;
                            const aa = entry.aa;
                            const codeOrEng = aa?.coding_index ?? aa?.engineering_index ?? null;
                            const local = entry.local;
                            return (
                              <tr key={`${entry.provider}:${entry.model}`} className="hover:bg-[var(--ui-surface-2)]/50">
                                <td className="py-3 pr-3">
                                  <div className="flex items-center gap-2">
                                    <span
                                      className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold text-neutral-950"
                                      style={{ backgroundColor: getProviderTheme(entry.provider).accent }}
                                    >
                                      {formatProviderShortLabel(entry.provider, lang)}
                                    </span>
                                    <span className="font-mono text-xs font-semibold text-[var(--ui-text)]">
                                      {entry.model}
                                    </span>
                                  </div>
                                </td>
                                <td className="py-3 pr-3">
                                  <span className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${tierMeta.tone}`}>
                                    {tierMeta.label}
                                  </span>
                                </td>
                                <td className="py-3 pr-3 text-right font-mono text-xs tabular-nums text-[var(--ui-text)]">
                                  {rates ? (
                                    <span>
                                      ${rates.input.toFixed(2)} ·{" "}
                                      <span className="text-[var(--sem-ok-text)]">${rates.cache_read.toFixed(3)}</span> · $
                                      {rates.output.toFixed(2)}
                                    </span>
                                  ) : (
                                    <span className="text-[var(--ui-text-muted)]">{t("costs.catalog.noRates")}</span>
                                  )}
                                </td>
                                <td className="py-3 pr-3 text-right font-mono text-xs tabular-nums">
                                  {aa && (aa.intelligence_index != null || codeOrEng != null) ? (
                                    <span className="text-[var(--ui-text)]">
                                      {aa.intelligence_index != null ? aa.intelligence_index.toFixed(1) : "—"} /{" "}
                                      <strong className="text-[var(--sem-info-text)]">
                                        {codeOrEng != null ? codeOrEng.toFixed(1) : "—"}
                                      </strong>
                                    </span>
                                  ) : entry.has_modified_weights ? (
                                    <span
                                      className="text-[11px] text-[var(--ui-text-muted)]"
                                      title={t("costs.catalog.modifiedWeightsHint")}
                                    >
                                      {t("costs.catalog.modifiedWeights")}
                                    </span>
                                  ) : (
                                    <span className="text-[var(--ui-text-muted)]">{t("costs.catalog.noAA")}</span>
                                  )}
                                </td>
                                <td className="py-3 pr-3 text-right font-mono text-xs tabular-nums text-[var(--ui-text-secondary)]">
                                  {aa?.output_tokens_per_second != null
                                    ? `${aa.output_tokens_per_second.toFixed(0)} tok/s`
                                    : t("costs.catalog.noAA")}
                                </td>
                                <td className="py-3 text-right font-mono text-xs tabular-nums">
                                  {local && local.sample_size > 0 ? (
                                    local.confident && local.first_pass_success_rate != null ? (
                                      <span className="text-[var(--sem-ok-text)] font-semibold">
                                        {t("costs.catalog.localSample", {
                                          rate: (local.first_pass_success_rate * 100).toFixed(0),
                                          n: local.sample_size,
                                        })}
                                      </span>
                                    ) : (
                                      <span className="text-[var(--ui-text-muted)]">
                                        {t("costs.catalog.localLowSample", { n: local.sample_size })}
                                      </span>
                                    )
                                  ) : (
                                    <span className="text-[var(--ui-text-muted)]">—</span>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    )}
                  </div>
                </>
              );
            })()}
          </div>
        )}
      </div>

      {/* 4. Per-prompt history */}
      <div className="ui-card rounded-2xl p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-base font-semibold text-[var(--ui-text)]">
            {t("costs.historyTitle", { count })}
          </h3>
          <div className="flex flex-wrap items-center gap-2.5">
            <StyledSelect
              aria-label={t("costs.filterProviderAria")}
              value={providerFilter}
              onChange={(v) => { setProviderFilter(v); setHistory({ projectId, offset: 0 }); }}
              
            >
              <option value="all">{t("costs.allProviders")}</option>
              {effectiveProviders.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.display_name}
                </option>
              ))}
            </StyledSelect>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-[var(--ui-text-muted)]" />
              <input
                type="text"
                aria-label={t("costs.searchAria")}
                value={search}
                maxLength={300}
                onChange={(e) => { setSearch(e.target.value); setHistory({ projectId, offset: 0 }); }}
                placeholder={t("costs.searchPlaceholder")}
                className="ui-input pl-9 pr-3 py-2 text-sm"
              />
            </div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-[var(--ui-border)] text-xs uppercase tracking-wider text-[var(--ui-text-muted)]">
                <th className="pb-3 font-semibold">{t("costs.colTask")}</th>
                <th className="pb-3 font-semibold">{t("costs.colModel")}</th>
                <th className="pb-3 font-semibold text-right">{t("costs.colTokens")}</th>
                <th className="pb-3 font-semibold text-right">{t("costs.colDuration")}</th>
                <th className="pb-3 font-semibold text-right">{t("costs.colSpend")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--ui-border)]">
              {waitingForHistory && !error ? (
                <tr><td colSpan={5} className="py-4 text-center">{t("common.loading")}</td></tr>
              ) : filteredPrompts.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-sm text-[var(--ui-text-muted)]">
                    {t("costs.noMatchingPrompts")}
                  </td>
                </tr>
              ) : (
                filteredPrompts.map((row) => (
                  <tr key={row.id} className="hover:bg-[var(--ui-surface-2)] transition">
                    <td className="py-3 pr-4 max-w-md">
                      <div className="font-medium text-[var(--ui-text)] leading-snug">
                        {row.task_title}
                      </div>
                      <div className="mt-0.5 text-xs text-[var(--ui-text-muted)]">
                        {row.project_name} · <span className="font-mono">{row.id}</span>
                      </div>
                    </td>
                    <td className="py-3 pr-4 whitespace-nowrap">
                      <div className="font-mono text-sm font-medium text-[var(--ui-text)]">
                        {formatModelName(row.model, row.provider)}
                      </div>
                      <div className="mt-0.5 flex items-center gap-1.5 text-xs text-[var(--ui-text-muted)]">
                        <span
                          className="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold text-neutral-950"
                          style={{ backgroundColor: getProviderTheme(row.provider).accent }}
                        >
                          {formatProviderShortLabel(row.provider, lang)}
                        </span>
                        <RunEffort provider={row.provider} model={row.model} effort={row.effort} />
                      </div>
                    </td>
                    <td className="py-3 text-right font-mono text-sm text-[var(--ui-text-secondary)] whitespace-nowrap tabular-nums">
                      {(row.input_tokens + row.output_tokens).toLocaleString(locale)}
                      {row.cached_tokens > 0 && (
                        <span className="ml-1.5 text-xs font-medium text-[var(--sem-ok-text)]">
                          ({computeCacheHitPct(row.input_tokens, row.cached_tokens)}%c)
                        </span>
                      )}
                    </td>
                    <td className="py-3 text-right text-sm text-[var(--ui-text-muted)] whitespace-nowrap tabular-nums">
                      {(row.duration_ms / 1000).toFixed(1)}s
                    </td>
                    <td className="py-3 text-right font-mono text-sm whitespace-nowrap tabular-nums">
                      {row.billing_type === "api" ? (
                        <span className="text-[var(--sem-ok-text)] font-bold">
                          {formatApiCost(row, lang)}
                        </span>
                      ) : (
                        <span className="text-[var(--sem-info-text)] font-medium">
                          ~${row.estimated_equivalent_usd.toFixed(4)}
                        </span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        {count > pageSize && (
          <div className="mt-4 flex flex-wrap items-center justify-end gap-3 text-xs">
            <span aria-live="polite" className="tabular-nums text-[var(--ui-text-muted)]">
              {offset + 1}–{offset + filteredPrompts.length} {t("lessons.showingOf")} {count}
            </span>
            <button type="button" className="ui-btn-secondary rounded-lg px-3 py-2"
              disabled={offset === 0} onClick={() => setHistory({ projectId, offset: offset - pageSize })}>
              {t("lessons.prevPage")}
            </button>
            <button type="button" className="ui-btn-secondary rounded-lg px-3 py-2"
              disabled={offset + pageSize >= count} onClick={() => setHistory({ projectId, offset: offset + pageSize })}>
              {t("lessons.nextPage")}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
