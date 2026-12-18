import {
  Fragment,
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { Check, ChevronDown, LayoutGrid, Search, SlidersHorizontal } from "lucide-react";
import { useI18n } from "../i18n";
import type { ProjectRecord, RunRecord } from "../types";
import { ProjectIcon } from "./ProjectIcon";

export interface ProjectSelectorDropdownProps {
  projects: ProjectRecord[];
  runs: RunRecord[];
  value: string;
  onChange: (projectId: string) => void;
  onCustomizeProjects?: () => void;
}

interface ProjectOptionItem {
  id: string;
  name: string;
  shortPath: string;
  activeRuns: number;
  totalRuns: number;
  isAll: boolean;
  project?: ProjectRecord;
}

const SEARCH_THRESHOLD = 7;
const PANEL_MAX_WIDTH_PX = 304;

function formatShortProjectPath(rootPath: string | undefined): string {
  if (!rootPath) return "";
  const segments = rootPath.split(/[\\/]+/).filter(Boolean);
  if (segments.length === 0) return "";
  if (segments.length <= 2) return segments.join("/");
  return `…/${segments.slice(-2).join("/")}`;
}

export function ProjectSelectorDropdown({
  projects,
  runs,
  value,
  onChange,
  onCustomizeProjects,
}: ProjectSelectorDropdownProps) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [alignRight, setAlignRight] = useState(false);
  const [query, setQuery] = useState("");
  const [highlightedIndex, setHighlightedIndex] = useState(0);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const baseId = useId();
  const triggerId = `${baseId}-trigger`;
  const listboxId = `${baseId}-listbox`;

  const countsByProject = useMemo(() => {
    const map = new Map<string, { active: number; total: number }>();
    for (const run of runs) {
      const current = map.get(run.project_id) ?? { active: 0, total: 0 };
      current.total += 1;
      if (run.status === "running") current.active += 1;
      map.set(run.project_id, current);
    }
    return map;
  }, [runs]);

  const projectItems = useMemo<ProjectOptionItem[]>(() => {
    return projects.map((project) => {
      const live = countsByProject.get(project.id);
      const activeRuns = runs.length > 0 ? (live?.active ?? 0) : (project.active_runs ?? 0);
      const totalRuns = Math.max(project.total_runs ?? 0, live?.total ?? 0);
      return {
        id: project.id,
        name: project.name,
        shortPath: formatShortProjectPath(project.root_path),
        activeRuns,
        totalRuns,
        isAll: false,
        project,
      };
    });
  }, [projects, countsByProject, runs.length]);

  const totalActiveRuns = useMemo(
    () => projectItems.reduce((sum, item) => sum + item.activeRuns, 0),
    [projectItems],
  );

  const showSearch = projects.length >= SEARCH_THRESHOLD;

  const visibleOptions = useMemo<ProjectOptionItem[]>(() => {
    const trimmed = query.trim().toLowerCase();
    const allOption: ProjectOptionItem = {
      id: "",
      name: t("header.allProjects"),
      shortPath: "",
      activeRuns: totalActiveRuns,
      totalRuns: projectItems.reduce((sum, item) => sum + item.totalRuns, 0),
      isAll: true,
    };

    if (!trimmed) {
      return [allOption, ...projectItems];
    }

    return projectItems.filter(
      (item) =>
        item.name.toLowerCase().includes(trimmed) ||
        item.shortPath.toLowerCase().includes(trimmed),
    );
  }, [projectItems, query, t, totalActiveRuns]);

  const selectedProject = useMemo(
    () => projectItems.find((item) => item.id === value) ?? null,
    [projectItems, value],
  );

  const computeAlignment = useCallback(() => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect || typeof window === "undefined") return;
    const wouldOverflowRight = rect.left + PANEL_MAX_WIDTH_PX > window.innerWidth - 16;
    const fitsAlignedRight = rect.right - PANEL_MAX_WIDTH_PX >= 16;
    setAlignRight(wouldOverflowRight && fitsAlignedRight);
  }, []);

  const openMenu = useCallback(
    (initialIndex?: number) => {
      computeAlignment();
      setQuery("");
      const selectedIdx = value
        ? Math.max(0, projectItems.findIndex((item) => item.id === value) + 1)
        : 0;
      setHighlightedIndex(initialIndex ?? selectedIdx);
      setOpen(true);
    },
    [computeAlignment, projectItems, value],
  );

  const closeMenu = useCallback((returnFocus = false) => {
    setOpen(false);
    setQuery("");
    if (returnFocus) {
      window.requestAnimationFrame(() => triggerRef.current?.focus());
    }
  }, []);

  const selectOption = useCallback(
    (option: ProjectOptionItem) => {
      onChange(option.id);
      closeMenu(true);
    },
    [closeMenu, onChange],
  );

  // Close on click / tap outside
  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: PointerEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        closeMenu(false);
      }
    };
    const handleResize = () => computeAlignment();
    document.addEventListener("pointerdown", handlePointerDown);
    window.addEventListener("resize", handleResize);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      window.removeEventListener("resize", handleResize);
    };
  }, [open, closeMenu, computeAlignment]);

  // Keep highlighted index valid when search narrows options
  useEffect(() => {
    if (!open) return;
    if (visibleOptions.length === 0) {
      setHighlightedIndex(-1);
    } else if (highlightedIndex < 0 || highlightedIndex >= visibleOptions.length) {
      setHighlightedIndex(0);
    }
  }, [open, visibleOptions.length, highlightedIndex]);

  // Focus search input when opening large project lists
  useEffect(() => {
    if (open && showSearch) {
      window.requestAnimationFrame(() => searchInputRef.current?.focus());
    }
  }, [open, showSearch]);

  // Keep keyboard-highlighted option visible inside scroll area
  useEffect(() => {
    if (!open || highlightedIndex < 0) return;
    optionRefs.current[highlightedIndex]?.scrollIntoView({ block: "nearest" });
  }, [open, highlightedIndex]);

  const handleContainerKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    const targetIsSearch = event.target === searchInputRef.current;

    if (!open) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        openMenu();
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        openMenu(Math.max(0, projectItems.length));
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openMenu();
      }
      return;
    }

    switch (event.key) {
      case "Escape": {
        event.preventDefault();
        closeMenu(true);
        return;
      }
      case "Tab": {
        closeMenu(false);
        return;
      }
      case "ArrowDown": {
        event.preventDefault();
        if (visibleOptions.length === 0) return;
        setHighlightedIndex((prev) => (prev + 1) % visibleOptions.length);
        return;
      }
      case "ArrowUp": {
        event.preventDefault();
        if (visibleOptions.length === 0) return;
        setHighlightedIndex((prev) => (prev <= 0 ? visibleOptions.length - 1 : prev - 1));
        return;
      }
      case "Home": {
        if (targetIsSearch) return;
        event.preventDefault();
        if (visibleOptions.length > 0) setHighlightedIndex(0);
        return;
      }
      case "End": {
        if (targetIsSearch) return;
        event.preventDefault();
        if (visibleOptions.length > 0) setHighlightedIndex(visibleOptions.length - 1);
        return;
      }
      case "Enter": {
        event.preventDefault();
        const chosen = visibleOptions[highlightedIndex];
        if (chosen) selectOption(chosen);
        return;
      }
      case " ": {
        if (targetIsSearch) return;
        event.preventDefault();
        const chosen = visibleOptions[highlightedIndex];
        if (chosen) selectOption(chosen);
        return;
      }
      default: {
        // Quick single-character typeahead when search box is not displayed
        if (
          !targetIsSearch &&
          event.key.length === 1 &&
          !event.ctrlKey &&
          !event.metaKey &&
          !event.altKey
        ) {
          const needle = event.key.toLowerCase();
          const start = highlightedIndex >= 0 ? highlightedIndex + 1 : 0;
          const total = visibleOptions.length;
          for (let offset = 0; offset < total; offset++) {
            const idx = (start + offset) % total;
            if (visibleOptions[idx].name.toLowerCase().startsWith(needle)) {
              setHighlightedIndex(idx);
              break;
            }
          }
        }
      }
    }
  };

  const activeOptionId =
    open && highlightedIndex >= 0 && highlightedIndex < visibleOptions.length
      ? `${listboxId}-opt-${highlightedIndex}`
      : undefined;

  const projectCountSummary =
    projects.length === 1
      ? t("header.projectCountOne")
      : t("header.projectCount", { count: projects.length });

  const allProjectsSubtitle =
    totalActiveRuns > 0
      ? `${projectCountSummary} · ${t("header.activeRunsCompact", { count: totalActiveRuns })}`
      : projectCountSummary;

  const triggerAriaLabel = selectedProject
    ? `${t("header.filterByProject")}: ${selectedProject.name}`
    : `${t("header.filterByProject")}: ${t("header.allProjectsCount", { count: projects.length })}`;

  return (
    <div
      ref={containerRef}
      className="relative"
      onKeyDown={handleContainerKeyDown}
    >
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        aria-activedescendant={activeOptionId}
        aria-label={triggerAriaLabel}
        onClick={() => (open ? closeMenu(false) : openMenu())}
        className={`group inline-flex min-w-[208px] max-w-[268px] items-center justify-between gap-3 rounded-lg border px-3 py-2 text-sm font-medium transition duration-150 cursor-pointer select-none ${
          open
            ? "border-[var(--ui-accent)] bg-[var(--ui-surface-hover)] text-[var(--ui-text)] shadow-[0_0_0_2px_var(--ui-accent-border)]"
            : "border-[var(--ui-border-strong)] bg-[var(--ui-surface-2)] text-[var(--ui-text)] hover:border-[var(--ui-accent)] hover:bg-[var(--ui-surface-hover)]"
        }`}
      >
        <span className="flex min-w-0 items-center gap-2">
          {selectedProject ? (
            <ProjectIcon project={selectedProject.project} size="sm" />
          ) : (
            <LayoutGrid className="h-4 w-4 shrink-0 text-[var(--ui-text-muted)] transition-colors group-hover:text-[var(--ui-accent-text)]" />
          )}
          <span className="truncate">
            {selectedProject ? selectedProject.name : t("header.allProjects")}
          </span>
        </span>

        <span className="flex shrink-0 items-center gap-2">
          {selectedProject ? (
            selectedProject.activeRuns > 0 && (
              <span
                className="inline-flex items-center gap-1 rounded-full tone-ok px-1.5 py-0.5 text-[11px] font-semibold tabular-nums leading-none"
                title={t("header.activeRunsCompact", { count: selectedProject.activeRuns })}
              >
                <span className="h-1.5 w-1.5 rounded-full bg-[var(--sem-ok-bar)]" />
                {selectedProject.activeRuns}
              </span>
            )
          ) : (
            <span className="inline-flex min-w-[1.375rem] items-center justify-center rounded-md border border-[var(--ui-border)] bg-[var(--ui-inset)] px-1.5 py-0.5 text-[11px] font-semibold tabular-nums leading-none text-[var(--ui-text-secondary)]">
              {projects.length}
            </span>
          )}
          <ChevronDown
            className={`h-4 w-4 shrink-0 transition-transform duration-200 ease-out ${
              open
                ? "rotate-180 text-[var(--ui-accent-text)]"
                : "text-[var(--ui-text-muted)] group-hover:text-[var(--ui-text-secondary)]"
            }`}
          />
        </span>
      </button>

      {open && (
        <div
          data-align={alignRight ? "right" : "left"}
          className={`ui-dropdown-panel absolute top-[calc(100%+8px)] z-50 w-[min(304px,calc(100vw-2.5rem))] rounded-xl p-1.5 ${
            alignRight ? "right-0" : "left-0"
          }`}
        >
          {showSearch && (
            <div className="relative mb-1.5 px-0.5 pt-0.5">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--ui-text-muted)]" />
              <input
                ref={searchInputRef}
                type="text"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setHighlightedIndex(0);
                }}
                placeholder={t("header.searchProjects")}
                aria-label={t("header.searchProjects")}
                className="ui-input w-full py-1.5 pl-8 pr-2.5 text-xs"
              />
            </div>
          )}

          <div
            id={listboxId}
            role="listbox"
            aria-labelledby={triggerId}
            className="max-h-[304px] space-y-0.5 overflow-y-auto overscroll-contain"
          >
            {visibleOptions.length === 0 ? (
              <div className="px-3 py-4 text-center text-xs text-[var(--ui-text-muted)]">
                {t("header.noProjectsMatch")}
              </div>
            ) : (
              visibleOptions.map((item, idx) => {
                const isSelected = item.id === value;
                const isHighlighted = idx === highlightedIndex;
                const showDividerAfterAll = item.isAll && visibleOptions.length > 1;

                const runsLabel =
                  item.totalRuns === 1
                    ? t("header.runsCountOne")
                    : t("header.runsCount", { count: item.totalRuns });

                return (
                  <Fragment key={item.id || "__all__"}>
                    <button
                      ref={(el) => {
                        optionRefs.current[idx] = el;
                      }}
                      id={`${listboxId}-opt-${idx}`}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      tabIndex={-1}
                      onMouseEnter={() => setHighlightedIndex(idx)}
                      onClick={() => selectOption(item)}
                      className={`flex w-full items-center gap-2.5 rounded-lg border px-2.5 py-2 text-left transition-colors duration-100 cursor-pointer ${
                        isSelected
                          ? isHighlighted
                            ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)] text-[var(--ui-text)]"
                            : "border-[var(--ui-accent-border)] bg-[var(--ui-accent-bg)] text-[var(--ui-text)]"
                          : isHighlighted
                            ? "border-transparent bg-[var(--ui-surface-hover)] text-[var(--ui-text)]"
                            : "border-transparent bg-transparent text-[var(--ui-text-secondary)]"
                      }`}
                    >
                      {item.isAll ? (
                        <span
                          className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md border transition-colors ${
                            isSelected
                              ? "border-[var(--ui-accent-border)] bg-[var(--ui-inset)] text-[var(--ui-accent-text)]"
                              : "border-[var(--ui-border)] bg-[var(--ui-surface-2)] text-[var(--ui-text-muted)]"
                          }`}
                        >
                          <LayoutGrid className="h-3.5 w-3.5" />
                        </span>
                      ) : (
                        <ProjectIcon project={item.project} variant="badge" size="sm" />
                      )}

                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-1.5">
                          <span
                            className={`truncate text-sm leading-tight ${
                              isSelected ? "font-semibold text-[var(--ui-text)]" : "font-medium"
                            }`}
                            title={item.name}
                          >
                            {item.name}
                          </span>
                          {!item.isAll && item.activeRuns > 0 && (
                            <span
                              className="inline-flex shrink-0 items-center gap-1 rounded-full tone-ok px-1.5 py-0.5 text-[10px] font-semibold tabular-nums leading-none"
                              title={t("header.activeRunsCompact", { count: item.activeRuns })}
                            >
                              <span className="h-1.5 w-1.5 rounded-full bg-[var(--sem-ok-bar)]" />
                              {item.activeRuns}
                            </span>
                          )}
                        </span>

                        {item.isAll ? (
                          <span
                            className={`mt-0.5 block truncate text-[11px] tabular-nums leading-tight ${
                              isSelected
                                ? "text-[var(--ui-text-secondary)]"
                                : "text-[var(--ui-text-muted)]"
                            }`}
                          >
                            {allProjectsSubtitle}
                          </span>
                        ) : item.shortPath ? (
                          <span
                            className={`mt-0.5 block truncate font-mono text-[11px] leading-tight ${
                              isSelected
                                ? "text-[var(--ui-text-secondary)]"
                                : "text-[var(--ui-text-muted)]"
                            }`}
                            title={item.shortPath}
                          >
                            {item.shortPath}
                          </span>
                        ) : null}
                      </span>

                      <span className="flex shrink-0 items-center gap-1.5">
                        {!item.isAll && item.totalRuns > 0 && (
                          <span
                            className={`rounded-md px-1.5 py-0.5 text-[11px] font-medium tabular-nums leading-none ${
                              isSelected
                                ? "text-[var(--ui-text-secondary)]"
                                : "text-[var(--ui-text-muted)]"
                            }`}
                            title={runsLabel}
                          >
                            {item.totalRuns}
                          </span>
                        )}
                        <span className="flex h-4 w-4 items-center justify-center">
                          {isSelected && (
                            <Check className="h-4 w-4 text-[var(--ui-accent-text)]" />
                          )}
                        </span>
                      </span>
                    </button>

                    {showDividerAfterAll && (
                      <div
                        aria-hidden="true"
                        className="my-1.5 border-t border-[var(--ui-border)]"
                      />
                    )}
                  </Fragment>
                );
              })
            )}

            {projects.length === 0 && !query && (
              <>
                <div aria-hidden="true" className="my-1.5 border-t border-[var(--ui-border)]" />
                <div className="px-3 py-2 text-xs text-[var(--ui-text-muted)]">
                  {t("header.noProjectsYet")}
                </div>
              </>
            )}
          </div>

          {onCustomizeProjects && projects.length > 0 && (
            <div className="mt-1.5 border-t border-[var(--ui-border)] pt-1.5">
              <button
                type="button"
                onClick={() => {
                  closeMenu(false);
                  onCustomizeProjects();
                }}
                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-[var(--ui-text-muted)] hover:bg-[var(--ui-surface-hover)] hover:text-[var(--ui-text)] transition cursor-pointer"
              >
                <SlidersHorizontal className="h-3.5 w-3.5 text-[var(--ui-accent-text)]" />
                <span>{t("header.customizeProjects")}</span>
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
