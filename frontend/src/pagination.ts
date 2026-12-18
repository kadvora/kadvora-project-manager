/**
 * Shared pagination helpers (Lessons view + Café Zone modal).
 * Pure and React-free so they can be unit-tested directly with `node --test`.
 */

export type PaginationSlot = number | "ellipsis";

/** Maximum number of slots occupied by the numeric page bar (7 = 5 pages + 1 ellipsis + endpoints). */
export const PAGINATION_MAX_SLOTS = 7;

/**
 * Always returns at most 7 slots so the pagination bar keeps a bounded width
 * and never jumps or wraps onto multiple lines when there are many pages.
 */
export function buildPaginationSlots(current: number, total: number): PaginationSlot[] {
  if (total <= PAGINATION_MAX_SLOTS) {
    return Array.from({ length: total }, (_, idx) => idx + 1);
  }
  if (current <= 4) {
    return [1, 2, 3, 4, 5, "ellipsis", total];
  }
  if (current >= total - 3) {
    return [1, "ellipsis", total - 4, total - 3, total - 2, total - 1, total];
  }
  return [1, "ellipsis", current - 1, current, current + 1, "ellipsis", total];
}

export interface PageWindow {
  totalPages: number;
  safePage: number;
  /** 0-based index of the first item on the page. */
  start: number;
  /** Exclusive index of the last item on the page. */
  end: number;
}

/** Computes the current page window, clamping out-of-range pages and invalid page sizes. */
export function computePageWindow(totalItems: number, page: number, pageSize: number): PageWindow {
  const size = Math.max(1, Math.floor(pageSize) || 1);
  const items = Math.max(0, Math.floor(totalItems) || 0);
  const totalPages = Math.max(1, Math.ceil(items / size));
  const safePage = Math.min(Math.max(1, Math.floor(page) || 1), totalPages);
  const start = (safePage - 1) * size;
  return { totalPages, safePage, start, end: Math.min(start + size, items) };
}

/**
 * Reserved height for a paginated list. Ratchets (only grows) while neither the layout key
 * (filter, search, page size, language, etc.) nor the container width changes, so a shorter
 * final page does not shrink the container.
 */
export interface ReservedHeight {
  key: string;
  width: number;
  height: number;
}

export interface HeightSample {
  key: string;
  width: number;
  height: number;
  /** False when the sample is distorted (expanded cards, inline confirmation, loading, etc.). */
  measurable: boolean;
}

const WIDTH_TOLERANCE_PX = 1;

export function isReservedHeightValid(
  reserved: ReservedHeight,
  key: string,
  width: number,
): boolean {
  return reserved.key === key && Math.abs(reserved.width - width) <= WIDTH_TOLERANCE_PX;
}

export function nextReservedHeight(prev: ReservedHeight, sample: HeightSample): ReservedHeight {
  const height = sample.measurable ? Math.ceil(sample.height) : 0;
  if (prev.key !== sample.key) {
    // New layout key: the container already rendered without a reserved height, so this sample is natural.
    return { key: sample.key, width: sample.width, height };
  }
  if (!isReservedHeightValid(prev, sample.key, sample.width)) {
    // Only the width changed: the sample is inflated by the previous reserved height; release and remeasure.
    return { key: sample.key, width: sample.width, height: 0 };
  }
  if (height > prev.height) {
    return { ...prev, height };
  }
  return prev;
}
