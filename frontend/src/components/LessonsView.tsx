import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  Building2,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  ChevronsUpDown,
  Code2,
  ExternalLink,
  FileCode2,
  Globe,
  HelpCircle,
  Loader2,
  Search,
  ShieldCheck,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { useReservedListHeight } from "../hooks/useReservedListHeight";
import { explainLessonPlain } from "../officeData";
import { buildPaginationSlots, computePageWindow } from "../pagination";
import type { LessonRecord } from "../types";
import { StyledSelect } from "./StyledSelect";

interface LessonsViewProps {
  projectId?: string;
  refreshKey: number;
  onOpenRunById?: (runId: string) => void;
}

type LessonFilter = "all" | "global" | "project" | "pending";

export function LessonsView({ projectId, refreshKey, onOpenRunById }: LessonsViewProps) {
  const { lang, t } = useI18n();
  const [lessons, setLessons] = useState<LessonRecord[]>([]);
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  const [expandedTechIds, setExpandedTechIds] = useState<Set<string>>(new Set());
  const [showGuide, setShowGuide] = useState(false);

  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<LessonFilter>("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(5);

  const [loading, setLoading] = useState(true);
  const [confirmTarget, setConfirmTarget] = useState<{ id: string; scope: "project" | "global" } | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const hasLoadedRef = useRef(false);
  const lastFetchTsRef = useRef(0);

  // Reset pagination & confirmation ONLY when switching project (never on live SSE updates!)
  useEffect(() => {
    setSuccessMsg(null);
    setConfirmTarget(null);
    setPage(1);
    hasLoadedRef.current = false;
    lastFetchTsRef.current = 0;
  }, [projectId]);

  useEffect(() => {
    const now = Date.now();
    // Throttle silent background SSE refetches to avoid HTTP storms while agents stream
    if (hasLoadedRef.current && now - lastFetchTsRef.current < 2500) {
      return;
    }
    lastFetchTsRef.current = now;

    let active = true;
    if (!hasLoadedRef.current) {
      setLoading(true);
    }
    setErrorMsg(null);
    api
      .getLessons(projectId, true)
      .then((data) => {
        if (active) {
          setLessons(data);
          hasLoadedRef.current = true;
        }
      })
      .catch((err) => {
        if (active) setErrorMsg(err instanceof Error ? err.message : t("lessons.errorLoad"));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [projectId, refreshKey]);

  const filteredLessons = useMemo(() => {
    const q = search.trim().toLowerCase();
    return lessons.filter((l) => {
      const appliedProject = Boolean(l.applied_to_agents_md);
      const appliedGlobal = Boolean(l.applied_global);
      const isGlobal = l.scope === "global" || appliedGlobal;

      if (filter === "global" && !isGlobal) return false;
      if (filter === "project" && isGlobal) return false;
      if (filter === "pending" && (appliedProject || appliedGlobal)) return false;

      if (q) {
        const plain = explainLessonPlain(l, lang);
        return (
          l.title.toLowerCase().includes(q) ||
          (l.project_name || "").toLowerCase().includes(q) ||
          plain.whatHappened.toLowerCase().includes(q) ||
          plain.howItPrevents.toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [lessons, search, filter, lang]);

  const { totalPages, safePage, start: pageStart, end: pageEnd } = computePageWindow(
    filteredLessons.length,
    page,
    pageSize,
  );
  const pageLessons = filteredLessons.slice(pageStart, pageEnd);
  const pageSlots = buildPaginationSlots(safePage, totalPages);

  // Reserve list height (tallest page seen with collapsed cards) so that a shorter
  // final page does not shrink the container or shift the pagination bar.
  const hasExpandedOnPage = pageLessons.some((l) => expandedIds.has(l.id));
  const confirmingOnPage = pageLessons.some((l) => l.id === confirmTarget?.id);
  const { ref: listRef, minHeight: listMinHeight } = useReservedListHeight(
    `${projectId ?? ""}|${filter}|${search.trim().toLowerCase()}|${pageSize}|${lang}`,
    !loading && !hasExpandedOnPage && !confirmingOnPage,
    `${loading}|${safePage}|${pageLessons.map((l) => l.id).join(",")}`,
  );

  const allOnPageExpanded =
    pageLessons.length > 0 && pageLessons.every((l) => expandedIds.has(l.id));

  function toggleCard(id: string) {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAllOnPage() {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (allOnPageExpanded) {
        for (const l of pageLessons) next.delete(l.id);
      } else {
        for (const l of pageLessons) next.add(l.id);
      }
      return next;
    });
  }

  function toggleTech(id: string) {
    setExpandedTechIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function handleApply(id: string, scope: "project" | "global") {
    setSuccessMsg(null);
    setErrorMsg(null);
    setBusyId(id);
    try {
      const res = await api.applyLesson(id, scope);
      setSuccessMsg(
        scope === "global"
          ? t("lessons.appliedGlobal", { path: res.path })
          : t("lessons.appliedProject", { path: res.path }),
      );
      setConfirmTarget(null);
      const fresh = await api.getLessons(projectId, true);
      setLessons(fresh);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : t("lessons.errorApply"));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-4">
      {/* Compact Header + Controls */}
      <div className="ui-card rounded-2xl px-4 py-3.5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl tone-warn">
              <BookOpen className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold tracking-tight text-[var(--ui-text)]">
                {t("lessons.title")}
              </h2>
              <p className="text-xs text-[var(--ui-text-muted)]">
                {t("lessons.subtitle")}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              aria-expanded={showGuide}
              onClick={() => setShowGuide((v) => !v)}
              className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
            >
              <HelpCircle className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
              {showGuide ? t("lessons.hideGuide") : t("lessons.howItWorks")}
            </button>
            {pageLessons.length > 0 && (
              <button
                type="button"
                onClick={toggleAllOnPage}
                className="ui-btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs"
              >
                <ChevronsUpDown className="h-3.5 w-3.5" />
                {allOnPageExpanded ? t("lessons.collapsePage") : t("lessons.expandPage")}
              </button>
            )}
          </div>
        </div>

        {/* Collapsible 3-step quick guide */}
        {showGuide && (
          <div className="grid grid-cols-1 gap-2.5 border-t border-[var(--ui-border)] pt-3 sm:grid-cols-3">
            <div className="ui-inset rounded-xl p-3">
              <div className="text-xs font-semibold text-[var(--sem-warn-text)]">
                {t("lessons.guide1Title")}
              </div>
              <p className="mt-1 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                {t("lessons.guide1Body")}
              </p>
            </div>
            <div className="ui-inset rounded-xl p-3">
              <div className="text-xs font-semibold text-[var(--sem-ok-text)]">
                {t("lessons.guide2Title")}
              </div>
              <p className="mt-1 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                {t("lessons.guide2Before")}{" "}
                <code className="font-mono text-[var(--ui-text)]">AGENTS.md</code>{" "}
                {t("lessons.guide2After")}
              </p>
            </div>
            <div className="ui-inset rounded-xl p-3">
              <div className="text-xs font-semibold text-[var(--sem-violet-text)]">
                {t("lessons.guide3Title")}
              </div>
              <p className="mt-1 text-xs leading-relaxed text-[var(--ui-text-secondary)]">
                {t("lessons.guide3Before")}{" "}
                <strong className="text-[var(--ui-text)]">{t("lessons.guide3Strong")}</strong>{" "}
                {t("lessons.guide3After")} <code className="font-mono">pm sync</code>.
              </p>
            </div>
          </div>
        )}

        {/* Search + Filter pills */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-[var(--ui-border)] pt-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ["all", t("lessons.filterAll", { count: lessons.length })],
                ["global", t("lessons.filterGlobal")],
                ["project", t("lessons.filterProject")],
                ["pending", t("lessons.filterPending")],
              ] as Array<[LessonFilter, string]>
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => {
                  setFilter(id);
                  setPage(1);
                }}
                className={`rounded-lg px-3 py-1 text-xs font-medium transition ${
                  filter === id
                    ? "ui-pill-active"
                    : "border border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-secondary)] hover:text-[var(--ui-text)]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="relative min-w-[220px] flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--ui-text-muted)]" />
            <input
              type="text"
              aria-label={t("lessons.searchAria")}
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder={t("lessons.searchPlaceholder")}
              className="ui-input w-full pl-8 pr-3 py-1.5 text-xs"
            />
          </div>
        </div>
      </div>

      {successMsg && <div className="rounded-xl tone-ok px-4 py-2.5 text-sm">{successMsg}</div>}
      {errorMsg && <div className="rounded-xl tone-danger px-4 py-2.5 text-sm">{errorMsg}</div>}

      {loading ? (
        <div className="ui-card flex items-center justify-center gap-2 rounded-2xl p-10 text-sm text-[var(--ui-text-muted)]">
          <Loader2 className="h-4 w-4 animate-spin text-[var(--ui-accent-text)]" />
          {t("lessons.loading")}
        </div>
      ) : filteredLessons.length === 0 ? (
        <div className="ui-card rounded-2xl p-10 text-center">
          <BookOpen className="mx-auto mb-2.5 h-9 w-9 text-[var(--ui-text-muted)]" />
          <p className="text-sm font-semibold text-[var(--ui-text)]">
            {t("lessons.emptyTitle")}
          </p>
          <p className="mt-1 text-xs text-[var(--ui-text-secondary)]">
            {t("lessons.emptyBefore")} <strong>{t("lessons.emptyStrong")}</strong>{" "}
            {t("lessons.emptyAfter")}
          </p>
        </div>
      ) : (
        <>
          {/* Compact Accordion List */}
          <div ref={listRef} style={{ minHeight: listMinHeight }} className="space-y-2">
            {pageLessons.map((l) => {
              const appliedProject = Boolean(l.applied_to_agents_md);
              const appliedGlobal = Boolean(l.applied_global);
              const isGlobalScope = l.scope === "global" || appliedGlobal;
              const confirming = confirmTarget?.id === l.id ? confirmTarget : null;
              const isOpen = expandedIds.has(l.id);
              const techOpen = expandedTechIds.has(l.id);
              const plain = explainLessonPlain(l, lang);

              return (
                <div
                  key={l.id}
                  className={`ui-card overflow-hidden rounded-xl transition ${
                    isOpen ? "border-[var(--ui-accent-border)]" : "hover:border-[var(--ui-border-strong)]"
                  }`}
                >
                  {/* Compact clickable accordion header row */}
                  <div className="flex flex-col gap-2.5 md:flex-row md:items-center md:justify-between px-4 py-2.5">
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      onClick={() => toggleCard(l.id)}
                      className="flex min-w-0 flex-1 items-center gap-2.5 text-left group"
                    >
                      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[var(--ui-surface-2)] text-[var(--ui-text-muted)] group-hover:text-[var(--ui-accent-text)] transition">
                        {isOpen ? (
                          <ChevronDown className="h-4 w-4" />
                        ) : (
                          <ChevronRight className="h-4 w-4" />
                        )}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-sm font-semibold text-[var(--ui-text)] group-hover:text-[var(--ui-accent-text)] transition [overflow-wrap:anywhere]">
                            {l.title}
                          </h3>
                          {isGlobalScope ? (
                            <span className="inline-flex max-w-full [overflow-wrap:anywhere] items-center gap-1 rounded-full tone-violet px-2 py-0.5 text-[11px] font-semibold">
                              <Globe className="h-3 w-3" />
                              {t("lessons.badgeGlobal")}
                            </span>
                          ) : appliedProject ? (
                            <span className="inline-flex max-w-full [overflow-wrap:anywhere] items-center gap-1 rounded-full tone-ok px-2 py-0.5 text-[11px] font-semibold">
                              <Building2 className="h-3 w-3" />
                              {t("lessons.badgeActiveProject", { project: l.project_name || "" })}
                            </span>
                          ) : (
                            <span className="inline-flex max-w-full [overflow-wrap:anywhere] items-center gap-1 rounded-full tone-neutral px-2 py-0.5 text-[11px] font-medium">
                              <Building2 className="h-3 w-3 text-[var(--ui-text-muted)]" />
                              {t("lessons.badgePendingProject", { project: l.project_name || "" })}
                            </span>
                          )}
                        </div>
                      </div>
                    </button>

                    {/* Compact right-side status / action buttons */}
                    <div className="flex min-w-0 flex-wrap items-center md:max-w-[55%] gap-1.5">
                      {confirming ? (
                        <div className="inline-flex flex-wrap items-center gap-1.5 rounded-lg tone-accent px-2.5 py-1 text-xs">
                          <span className="font-medium">
                            {confirming.scope === "global"
                              ? t("lessons.confirmGlobal")
                              : t("lessons.confirmProject")}
                          </span>
                          <button
                            type="button"
                            disabled={busyId === l.id}
                            onClick={() => handleApply(l.id, confirming.scope)}
                            className="ui-btn-primary rounded px-2 py-0.5 text-xs"
                          >
                            {t("lessons.yes")}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmTarget(null)}
                            className="ui-btn-secondary rounded px-2 py-0.5 text-xs"
                          >
                            {t("lessons.no")}
                          </button>
                        </div>
                      ) : (
                        <>
                          {appliedProject ? (
                            <span className="inline-flex items-center gap-1 rounded-full tone-ok px-2 py-0.5 text-xs font-medium">
                              <Check className="h-3 w-3" />
                              {t("lessons.chipOffice")}
                            </span>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmTarget({ id: l.id, scope: "project" })}
                              className="ui-btn-secondary inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs"
                            >
                              <FileCode2 className="h-3.5 w-3.5 text-[var(--sem-ok-text)]" />
                              {t("lessons.btnThisOffice")}
                            </button>
                          )}
                          {appliedGlobal ? (
                            <span className="inline-flex items-center gap-1 rounded-full tone-violet px-2 py-0.5 text-xs font-medium">
                              <Check className="h-3 w-3" />
                              {t("lessons.chipAll")}
                            </span>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmTarget({ id: l.id, scope: "global" })}
                              className="inline-flex items-center gap-1 rounded-lg tone-violet px-2.5 py-1 text-xs font-medium hover:opacity-90 transition"
                            >
                              <Globe className="h-3.5 w-3.5" />
                              {t("lessons.btnGlobal")}
                            </button>
                          )}
                        </>
                      )}
                      <button
                        type="button"
                        onClick={() => toggleCard(l.id)}
                        aria-label={isOpen ? t("lessons.collapseLessonAria") : t("lessons.expandLessonAria")}
                        className="ui-btn-ghost rounded-md px-2 py-1 text-xs font-medium"
                      >
                        {isOpen ? t("lessons.hide") : t("lessons.view")}
                      </button>
                    </div>
                  </div>

                  {/* Expanded Body */}
                  {isOpen && (
                    <div className="border-t border-[var(--ui-border)] bg-[var(--ui-inset)]/60 px-4 py-3.5 space-y-3">
                      <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                        <div className="rounded-xl border border-[var(--sem-danger-border)] bg-[var(--sem-danger-bg)] p-3">
                          <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--sem-danger-text)]">
                            <AlertCircle className="h-3.5 w-3.5" />
                            {t("lessons.whatFailedHeading")}
                          </div>
                          <p className="mt-1 text-[13px] leading-relaxed text-[var(--ui-text)]">
                            {plain.whatHappened}
                          </p>
                        </div>
                        <div className="rounded-xl border border-[var(--sem-ok-border)] bg-[var(--sem-ok-bg)] p-3">
                          <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[var(--sem-ok-text)]">
                            <ShieldCheck className="h-3.5 w-3.5" />
                            {t("lessons.howPreventedHeading")}
                          </div>
                          <p className="mt-1 text-[13px] leading-relaxed text-[var(--ui-text)]">
                            {plain.howItPrevents}
                          </p>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <button
                          type="button"
                          aria-expanded={techOpen}
                          onClick={() => toggleTech(l.id)}
                          className="inline-flex items-center gap-1.5 font-medium text-[var(--ui-text-muted)] hover:text-[var(--ui-accent-text)] transition"
                        >
                          <Code2 className="h-3.5 w-3.5" />
                          {techOpen
                            ? t("lessons.hideTechDetail")
                            : t("lessons.showTechDetail")}
                          {techOpen ? (
                            <ChevronUp className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronDown className="h-3.5 w-3.5" />
                          )}
                        </button>

                        {l.run_id && (
                          <button
                            type="button"
                            onClick={() => onOpenRunById?.(l.run_id!)}
                            className="inline-flex items-center gap-1 rounded-md border border-[var(--ui-border)] bg-[var(--ui-surface-2)] px-2 py-0.5 font-mono text-xs text-[var(--ui-accent-text)] hover:border-[var(--ui-accent)] transition"
                          >
                            {t("lessons.viewOriginalTask", { runId: l.run_id })}
                            <ExternalLink className="h-3 w-3" />
                          </button>
                        )}
                      </div>

                      {techOpen && (
                        <div className="ui-inset space-y-2 rounded-xl p-3 text-xs">
                          <div>
                            <div className="font-semibold uppercase tracking-wider text-[var(--ui-text-muted)]">
                              {t("lessons.techRootCause")}
                            </div>
                            <p className="mt-0.5 text-[var(--ui-text-secondary)]">{l.root_cause}</p>
                          </div>
                          <div>
                            <div className="font-semibold uppercase tracking-wider text-[var(--ui-text-muted)]">
                              {t("lessons.techRuleInjected")}
                            </div>
                            <pre className="mt-1 overflow-x-auto rounded-lg border border-[var(--ui-border)] bg-[var(--ui-surface)] p-2.5 font-mono text-xs text-[var(--ui-accent-text)] whitespace-pre-wrap">
                              {l.rule_snippet}
                            </pre>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Pagination Bar: sticky + bounded width => predictable position on any page */}
          <nav
            aria-label={t("lessons.paginationAria")}
            className="ui-card sticky bottom-3 z-10 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl px-4 py-2.5 text-xs"
          >
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[var(--ui-text-muted)]">
              <label className="inline-flex items-center gap-1.5">
                <span>{t("lessons.perPageLabel")}</span>
                <StyledSelect
                  aria-label={t("lessons.perPageAria")}
                  value={String(pageSize)}
                  onChange={(val) => {
                    setPageSize(Number(val));
                    setPage(1);
                  }}
                  size="sm"
                  menuMinWidth={88}
                  options={[
                    { value: "5", label: "5" },
                    { value: "10", label: "10" },
                    { value: "20", label: "20" },
                  ]}
                />
              </label>
              <span className="tabular-nums" aria-live="polite">
                {t("lessons.showingBefore")}{" "}
                <strong className="text-[var(--ui-text)]">
                  {pageStart + 1}–{pageEnd}
                </strong>{" "}
                {t("lessons.showingOf")}{" "}
                <strong className="text-[var(--ui-text)]">{filteredLessons.length}</strong>{" "}
                {t("lessons.showingAfter")}
              </span>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-1">
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setPage(Math.max(1, safePage - 1))}
                className="ui-btn-secondary inline-flex min-w-[92px] items-center justify-center gap-1 rounded-lg px-2.5 py-1 text-xs"
              >
                <ChevronLeft className="h-3.5 w-3.5 shrink-0" />
                {t("lessons.prevPage")}
              </button>

              {pageSlots.map((slot, idx) =>
                slot === "ellipsis" ? (
                  <span
                    key={`slot-${idx}`}
                    aria-hidden="true"
                    className="inline-flex h-7 w-8 select-none items-center justify-center text-[var(--ui-text-muted)]"
                  >
                    …
                  </span>
                ) : (
                  <button
                    key={`slot-${idx}`}
                    type="button"
                    onClick={() => setPage(slot)}
                    aria-label={t("lessons.pageAria", { page: slot })}
                    aria-current={slot === safePage ? "page" : undefined}
                    className={`inline-flex h-7 w-8 items-center justify-center rounded-lg text-xs font-semibold tabular-nums transition ${
                      slot === safePage ? "ui-pill-active" : "ui-btn-secondary"
                    }`}
                  >
                    {slot}
                  </button>
                ),
              )}

              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setPage(Math.min(totalPages, safePage + 1))}
                className="ui-btn-secondary inline-flex min-w-[92px] items-center justify-center gap-1 rounded-lg px-2.5 py-1 text-xs"
              >
                {t("lessons.nextPage")}
                <ChevronRight className="h-3.5 w-3.5 shrink-0" />
              </button>
            </div>
          </nav>
        </>
      )}
    </div>
  );
}
