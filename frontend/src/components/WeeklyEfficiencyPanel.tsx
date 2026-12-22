import { useEffect, useRef, useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Database,
  HelpCircle,
  RefreshCw,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type {
  CatalogSourceStatus,
  ModelCatalogResponse,
  UsageComparisonResponse,
} from "../types";

interface WeeklyEfficiencyPanelProps {
  projectId?: string;
  refreshKey?: number;
  compact?: boolean;
  catalog?: ModelCatalogResponse | null;
  onCatalogUpdated?: (next: ModelCatalogResponse) => void;
}

const WINDOW_OPTIONS = [7, 14, 30] as const;

function formatSignedPct(val: number | null | undefined, suffix = "%"): string {
  if (val == null || Number.isNaN(val)) return "—";
  const sign = val > 0 ? "+" : "";
  return `${sign}${val.toFixed(1)}${suffix}`;
}

export function formatTierLabel(
  tier: string,
  t: (key: never, vars?: Record<string, string | number>) => string,
): { label: string; tone: string; bar: string } {
  if (tier === "architecture_deep") {
    return {
      label: t("costs.scorecard.tierArch" as never),
      tone: "tone-violet",
      bar: "bg-[var(--sem-violet-text)]",
    };
  }
  if (tier === "mechanical_light") {
    return {
      label: t("costs.scorecard.tierLight" as never),
      tone: "tone-ok",
      bar: "bg-[var(--sem-ok-bar)]",
    };
  }
  return {
    label: t("costs.scorecard.tierStandard" as never),
    tone: "tone-info",
    bar: "bg-[var(--sem-info-bar)]",
  };
}

function renderSourceBadge(
  src: CatalogSourceStatus | undefined,
  t: (key: never, vars?: Record<string, string | number>) => string,
): { text: string; tone: string } {
  if (!src || src.status === "never_synced") {
    return { text: t("costs.catalog.neverSynced" as never), tone: "tone-neutral" };
  }
  if (src.status === "live") {
    return {
      text: t("costs.catalog.statusLive" as never, { count: src.item_count || 0 }),
      tone: "tone-ok",
    };
  }
  if (src.status === "stale") {
    return {
      text: t("costs.catalog.statusStale" as never, { count: src.item_count || 0 }),
      tone: "tone-warn",
    };
  }
  if (src.status === "unconfigured") {
    return { text: t("costs.catalog.statusUnconfigured" as never), tone: "tone-neutral" };
  }
  if (src.status === "invalid_key" || src.status === "forbidden_tier") {
    return { text: t("costs.catalog.statusInvalidKey" as never), tone: "tone-danger" };
  }
  return { text: t("costs.catalog.statusError" as never), tone: "tone-warn" };
}

export function WeeklyEfficiencyPanel({
  projectId,
  refreshKey = 0,
  compact = false,
  catalog: externalCatalog,
  onCatalogUpdated,
}: WeeklyEfficiencyPanelProps) {
  const { locale, t } = useI18n();
  const [windowDays, setWindowDays] = useState<number>(7);
  const [normalizePrices, setNormalizePrices] = useState<boolean>(true);
  const [expanded, setExpanded] = useState<boolean>(true);
  const [comparison, setComparison] = useState<UsageComparisonResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [localCatalog, setLocalCatalog] = useState<ModelCatalogResponse | null>(
    externalCatalog ?? null,
  );
  const [refreshingCatalog, setRefreshingCatalog] = useState<boolean>(false);
  const [manualTick, setManualTick] = useState<number>(0);
  const reqSeqRef = useRef<number>(0);

  const catalog = externalCatalog !== undefined ? externalCatalog : localCatalog;

  useEffect(() => {
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setLoadError(null);
    api
      .getUsageComparison(projectId || undefined, windowDays, normalizePrices)
      .then((res) => {
        if (reqSeqRef.current === seq) {
          setComparison(res);
          setLoadError(null);
        }
      })
      .catch((err) => {
        if (reqSeqRef.current === seq) {
          setComparison(null);
          setLoadError(err instanceof Error ? err.message : t("costs.errorLoadUsage"));
        }
      })
      .finally(() => {
        if (reqSeqRef.current === seq) {
          setLoading(false);
        }
      });
  }, [projectId, windowDays, normalizePrices, refreshKey, manualTick, t]);

  useEffect(() => {
    if (externalCatalog !== undefined) return;
    let active = true;
    api
      .getCatalog()
      .then((res) => {
        if (active) setLocalCatalog(res);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [externalCatalog, refreshKey, manualTick]);

  async function handleRefreshCatalog() {
    setRefreshingCatalog(true);
    try {
      const next = await api.refreshCatalog();
      setLocalCatalog(next);
      onCatalogUpdated?.(next);
      setManualTick((v) => v + 1);
    } catch {
      // Keep existing catalog state on transient offline failure
    } finally {
      setRefreshingCatalog(false);
    }
  }

  const verdictMeta = (() => {
    if (!comparison || comparison.verdict === "inconclusive") {
      return {
        badge: t("costs.scorecard.verdictInconclusive"),
        tone: "tone-neutral",
        icon: HelpCircle,
        reason:
          comparison?.reason_code === "steady_within_band"
            ? t("costs.scorecard.reasonSteady")
            : t("costs.scorecard.reasonInsufficient", {
                min: comparison?.min_required_resolved ?? 8,
                cur: comparison?.current.resolved_tasks ?? 0,
                prev: comparison?.previous.resolved_tasks ?? 0,
              }),
      };
    }
    if (comparison.verdict === "improved") {
      return {
        badge: t("costs.scorecard.verdictImproved"),
        tone: "tone-ok",
        icon: CheckCircle2,
        reason:
          comparison.reason_code === "speed_gain_verified"
            ? t("costs.scorecard.reasonSpeedImproved")
            : t("costs.scorecard.reasonImproved"),
      };
    }
    return {
      badge: t("costs.scorecard.verdictRegressed"),
      tone: "tone-danger",
      icon: TrendingUp,
      reason: t("costs.scorecard.reasonRegressed"),
    };
  })();

  const VerdictIcon = verdictMeta.icon;
  const cur = comparison?.current;
  const prev = comparison?.previous;
  const deltas = comparison?.deltas;

  const wrapperClass = compact
    ? "space-y-4"
    : "ui-card rounded-2xl p-5 space-y-4";

  return (
    <section className={wrapperClass}>
      {/* Header Row */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1 min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            {!compact && (
              <TrendingDown className="h-5 w-5 shrink-0 text-[var(--sem-ok-text)]" />
            )}
            <h3
              className={`${
                compact ? "text-sm font-bold" : "text-base font-semibold"
              } tracking-tight text-[var(--ui-text)]`}
            >
              {t("costs.scorecard.title")}
            </h3>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${verdictMeta.tone}`}
            >
              <VerdictIcon className="h-3.5 w-3.5" />
              {verdictMeta.badge}
            </span>
          </div>
          <p className="text-xs text-[var(--ui-text-secondary)]">
            {verdictMeta.reason}
          </p>
        </div>

        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          {/* Price normalization toggle */}
          <button
            type="button"
            onClick={() => setNormalizePrices((v) => !v)}
            title={t("costs.scorecard.normalizeHint")}
            className="ui-btn-secondary rounded-lg px-2.5 py-1.5 text-xs font-medium"
          >
            {normalizePrices
              ? t("costs.scorecard.normalizeLabel")
              : t("costs.scorecard.historicalLabel")}
          </button>

          {/* Window selector: 7d / 14d / 30d */}
          <div className="inline-flex rounded-lg border border-[var(--ui-border-strong)] bg-[var(--ui-inset)] p-0.5">
            {WINDOW_OPTIONS.map((w) => (
              <button
                key={w}
                type="button"
                onClick={() => setWindowDays(w)}
                className={`rounded-md px-2.5 py-1 font-mono text-xs font-semibold transition ${
                  windowDays === w
                    ? "ui-pill-active"
                    : "text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                }`}
              >
                {w}d vs {w}d
              </button>
            ))}
          </div>

          {!compact && (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              aria-expanded={expanded}
              aria-label={
                expanded ? t("costs.scorecard.collapse") : t("costs.scorecard.expand")
              }
              className="ui-btn-ghost rounded-lg p-1.5"
            >
              {expanded ? (
                <ChevronUp className="h-4 w-4" />
              ) : (
                <ChevronDown className="h-4 w-4" />
              )}
            </button>
          )}
        </div>
      </div>

      {(compact || expanded) && (
        <>
          {loadError ? (
            <div className="rounded-xl tone-danger px-4 py-3 text-xs">{loadError}</div>
          ) : loading && !comparison ? (
            <div className="ui-inset rounded-xl p-4 text-xs text-[var(--ui-text-muted)]">
              {t("costs.scorecard.loading")}
            </div>
          ) : cur && prev && deltas ? (
            <div className="space-y-4">
              {/* 5 Scorecard Metrics */}
              <div
                className={`grid grid-cols-1 gap-3 ${
                  compact ? "sm:grid-cols-2 lg:grid-cols-3" : "sm:grid-cols-2 xl:grid-cols-5"
                }`}
              >
                {/* 1. Cost per resolved task */}
                <div className="ui-inset rounded-xl p-3.5 space-y-1">
                  <div className="text-xs font-medium text-[var(--ui-text-secondary)]">
                    {t("costs.scorecard.kpiCostPerTask")}
                  </div>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-mono text-xl font-bold text-[var(--ui-text)] tabular-nums">
                      {cur.cost_per_resolved_task_usd != null
                        ? `~$${cur.cost_per_resolved_task_usd.toFixed(2)}`
                        : "—"}
                    </span>
                    {deltas.cost_per_resolved_pct != null && (
                      <span
                        className={`inline-flex items-center gap-0.5 font-mono text-xs font-bold tabular-nums ${
                          deltas.cost_per_resolved_pct <= 0
                            ? "text-[var(--sem-ok-text)]"
                            : "text-[var(--sem-danger-text)]"
                        }`}
                      >
                        {deltas.cost_per_resolved_pct <= 0 ? (
                          <ArrowDownRight className="h-3.5 w-3.5" />
                        ) : (
                          <ArrowUpRight className="h-3.5 w-3.5" />
                        )}
                        {formatSignedPct(deltas.cost_per_resolved_pct)}
                      </span>
                    )}
                  </div>
                  <div className="font-mono text-[11px] text-[var(--ui-text-muted)] tabular-nums">
                    {t("costs.scorecard.prevLabel", {
                      value:
                        prev.cost_per_resolved_task_usd != null
                          ? `~$${prev.cost_per_resolved_task_usd.toFixed(2)}`
                          : "—",
                    })}
                  </div>
                </div>

                {/* 2. First-pass success rate */}
                <div className="ui-inset rounded-xl p-3.5 space-y-1">
                  <div className="text-xs font-medium text-[var(--ui-text-secondary)]">
                    {t("costs.scorecard.kpiFirstPass")}
                  </div>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-mono text-xl font-bold text-[var(--ui-text)] tabular-nums">
                      {cur.first_pass_rate_pct != null
                        ? `${cur.first_pass_rate_pct.toFixed(1)}%`
                        : "—"}
                    </span>
                    {deltas.first_pass_pp != null && (
                      <span
                        className={`font-mono text-xs font-bold tabular-nums ${
                          deltas.first_pass_pp >= 0
                            ? "text-[var(--sem-ok-text)]"
                            : "text-[var(--sem-danger-text)]"
                        }`}
                      >
                        {formatSignedPct(deltas.first_pass_pp, " pp")}
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-[var(--ui-text-muted)] tabular-nums">
                    {t("costs.scorecard.resolvedCount", {
                      resolved: cur.resolved_tasks,
                      coverage: cur.telemetry_coverage_pct.toFixed(0),
                    })}
                  </div>
                </div>

                {/* 3. Rework rate */}
                <div className="ui-inset rounded-xl p-3.5 space-y-1">
                  <div className="text-xs font-medium text-[var(--ui-text-secondary)]">
                    {t("costs.scorecard.kpiRework")}
                  </div>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-mono text-xl font-bold text-[var(--ui-text)] tabular-nums">
                      {cur.rework_rate_pct != null
                        ? `${cur.rework_rate_pct.toFixed(1)}%`
                        : "—"}
                    </span>
                    {deltas.rework_pp != null && (
                      <span
                        className={`font-mono text-xs font-bold tabular-nums ${
                          deltas.rework_pp <= 0
                            ? "text-[var(--sem-ok-text)]"
                            : "text-[var(--sem-danger-text)]"
                        }`}
                      >
                        {formatSignedPct(deltas.rework_pp, " pp")}
                      </span>
                    )}
                  </div>
                  <div className="font-mono text-[11px] text-[var(--ui-text-muted)] tabular-nums">
                    {t("costs.scorecard.prevLabel", {
                      value:
                        prev.rework_rate_pct != null
                          ? `${prev.rework_rate_pct.toFixed(1)}%`
                          : "—",
                    })}
                  </div>
                </div>

                {/* 4. Median & P90 duration */}
                <div className="ui-inset rounded-xl p-3.5 space-y-1">
                  <div className="text-xs font-medium text-[var(--ui-text-secondary)]">
                    {t("costs.scorecard.kpiDuration")}
                  </div>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-mono text-xl font-bold text-[var(--ui-text)] tabular-nums">
                      {cur.median_duration_s != null
                        ? `${cur.median_duration_s.toFixed(0)}s`
                        : "—"}
                    </span>
                    {deltas.median_duration_pct != null && (
                      <span
                        className={`font-mono text-xs font-bold tabular-nums ${
                          deltas.median_duration_pct <= 0
                            ? "text-[var(--sem-ok-text)]"
                            : "text-[var(--sem-warn-text)]"
                        }`}
                      >
                        {formatSignedPct(deltas.median_duration_pct)}
                      </span>
                    )}
                  </div>
                  <div className="font-mono text-[11px] text-[var(--ui-text-muted)] tabular-nums">
                    P90:{" "}
                    {cur.p90_duration_s != null ? `${cur.p90_duration_s.toFixed(0)}s` : "—"} ·
                    Caché {cur.cache_hit_pct.toFixed(0)}%
                  </div>
                </div>

                {/* 5. Actual Paid API spend */}
                <div className="ui-inset rounded-xl p-3.5 space-y-1">
                  <div className="text-xs font-medium text-[var(--ui-text-secondary)]">
                    {t("costs.scorecard.kpiApiSpend")}
                  </div>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-mono text-xl font-bold text-[var(--ui-text)] tabular-nums">
                      ${cur.api_spend_usd.toFixed(4)}
                    </span>
                    <span
                      className={`font-mono text-xs font-bold tabular-nums ${
                        deltas.api_spend_delta_usd <= 0
                          ? "text-[var(--sem-ok-text)]"
                          : "text-[var(--sem-warn-text)]"
                      }`}
                    >
                      {deltas.api_spend_delta_usd > 0 ? "+" : ""}$
                      {deltas.api_spend_delta_usd.toFixed(3)}
                    </span>
                  </div>
                  <div className="font-mono text-[11px] text-[var(--ui-text-muted)] tabular-nums">
                    {t("costs.scorecard.prevLabel", {
                      value: `$${prev.api_spend_usd.toFixed(4)}`,
                    })}
                  </div>
                </div>
              </div>

              {/* 3-Tier Execution Mix Bar */}
              {cur.by_tier.length > 0 && (
                <div className="ui-inset rounded-xl p-3.5 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-[var(--ui-text)]">
                      {t("costs.scorecard.tierMixTitle")}
                    </span>
                    <span className="font-mono text-[var(--ui-text-muted)] tabular-nums">
                      Equiv. total: ~${cur.total_equivalent_usd.toFixed(2)}
                    </span>
                  </div>
                  <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-[var(--ui-surface-2)]">
                    {cur.by_tier.map((row) => {
                      if (row.share_pct <= 0) return null;
                      const meta = formatTierLabel(row.tier, t);
                      return (
                        <div
                          key={row.tier}
                          className={`h-full transition-all ${meta.bar}`}
                          style={{ width: `${Math.max(3, row.share_pct)}%` }}
                          title={`${meta.label}: ${row.share_pct}%`}
                        />
                      );
                    })}
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
                    {cur.by_tier.map((row) => {
                      const meta = formatTierLabel(row.tier, t);
                      return (
                        <div key={row.tier} className="inline-flex items-center gap-1.5">
                          <span className={`h-2 w-2 rounded-full ${meta.bar}`} />
                          <span className="font-medium text-[var(--ui-text-secondary)]">
                            {meta.label}:
                          </span>
                          <span className="font-mono text-[var(--ui-text)] tabular-nums">
                            {t("costs.scorecard.tierRuns", {
                              count: row.run_count,
                              pct: row.share_pct.toFixed(0),
                            })}
                          </span>
                          <span className="font-mono text-[var(--ui-text-muted)] tabular-nums">
                            (~${row.equivalent_usd.toFixed(2)})
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          ) : null}

          {/* 3-Source Live Catalog Strip */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--ui-border)] pt-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--ui-text-secondary)]">
                <Database className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
                {t("costs.catalog.stripTitle")}:
              </span>
              {(
                [
                  ["models_dev", t("costs.catalog.sourceModelsDev")],
                  ["openrouter", t("costs.catalog.sourceOpenRouter")],
                  ["artificial_analysis", t("costs.catalog.sourceAA")],
                ] as const
              ).map(([key, label]) => {
                const badge = renderSourceBadge(catalog?.sources?.[key], t);
                return (
                  <span
                    key={key}
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-mono text-[11px] ${badge.tone}`}
                  >
                    <strong>{label}</strong> · {badge.text}
                  </span>
                );
              })}
            </div>

            <div className="flex items-center gap-2.5">
              <span className="font-mono text-[11px] text-[var(--ui-text-muted)]">
                {catalog?.updated_at
                  ? t("costs.catalog.updatedAt", {
                      time: new Date(catalog.updated_at).toLocaleString(locale, {
                        month: "short",
                        day: "numeric",
                        hour: "2-digit",
                        minute: "2-digit",
                      }),
                    })
                  : t("costs.catalog.neverSynced")}
              </span>
              <button
                type="button"
                disabled={refreshingCatalog}
                onClick={handleRefreshCatalog}
                className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${refreshingCatalog ? "animate-spin" : ""}`}
                />
                {refreshingCatalog
                  ? t("costs.catalog.refreshingBtn")
                  : t("costs.catalog.refreshBtn")}
              </button>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
