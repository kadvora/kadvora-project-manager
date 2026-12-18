import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  PAGINATION_MAX_SLOTS,
  buildPaginationSlots,
  computePageWindow,
  nextReservedHeight,
  type ReservedHeight,
} from "../src/pagination.ts";

describe("buildPaginationSlots", () => {
  it("lists all pages when they fit", () => {
    assert.deepEqual(buildPaginationSlots(1, 1), [1]);
    assert.deepEqual(buildPaginationSlots(3, 7), [1, 2, 3, 4, 5, 6, 7]);
  });

  it("never exceeds the maximum slot count (bounded bar width)", () => {
    for (const total of [8, 12, 50, 200]) {
      for (let current = 1; current <= total; current++) {
        const slots = buildPaginationSlots(current, total);
        assert.ok(slots.length <= PAGINATION_MAX_SLOTS, `${current}/${total}`);
        assert.ok(slots.includes(current), `includes current page ${current}/${total}`);
        assert.equal(slots[0], 1);
        assert.equal(slots[slots.length - 1], total);
      }
    }
  });

  it("uses ellipsis at the start, at the end, and in the middle", () => {
    assert.deepEqual(buildPaginationSlots(1, 20), [1, 2, 3, 4, 5, "ellipsis", 20]);
    assert.deepEqual(buildPaginationSlots(20, 20), [1, "ellipsis", 16, 17, 18, 19, 20]);
    assert.deepEqual(buildPaginationSlots(10, 20), [1, "ellipsis", 9, 10, 11, "ellipsis", 20]);
  });
});

describe("computePageWindow", () => {
  it("computes the final page with fewer items", () => {
    const w = computePageWindow(12, 3, 5);
    assert.deepEqual(w, { totalPages: 3, safePage: 3, start: 10, end: 12 });
  });

  it("clamps out-of-range pages and handles empty lists", () => {
    assert.equal(computePageWindow(12, 99, 5).safePage, 3);
    assert.equal(computePageWindow(12, 0, 5).safePage, 1);
    assert.deepEqual(computePageWindow(0, 1, 5), { totalPages: 1, safePage: 1, start: 0, end: 0 });
  });
});

describe("nextReservedHeight (anti-layout-shift reserved height)", () => {
  const empty: ReservedHeight = { key: "", width: 0, height: 0 };
  const base = { key: "all||5|es", width: 900 };

  it("preserves full-page height when navigating to a shorter final page", () => {
    let state = nextReservedHeight(empty, { ...base, height: 420, measurable: true });
    assert.equal(state.height, 420);
    // Final page with 2 cards: the container would measure shorter (or equal due to min-height).
    state = nextReservedHeight(state, { ...base, height: 160, measurable: true });
    assert.equal(state.height, 420);
  });

  it("only grows (ratchet) and returns the same reference when nothing changes", () => {
    const first = nextReservedHeight(empty, { ...base, height: 300, measurable: true });
    assert.equal(nextReservedHeight(first, { ...base, height: 300, measurable: true }), first);
    assert.equal(nextReservedHeight(first, { ...base, height: 380, measurable: true }).height, 380);
  });

  it("ignores non-measurable samples (expanded cards)", () => {
    const first = nextReservedHeight(empty, { ...base, height: 300, measurable: true });
    const after = nextReservedHeight(first, { ...base, height: 900, measurable: false });
    assert.equal(after, first);
  });

  it("resets when filter, search, page size, or language changes", () => {
    const first = nextReservedHeight(empty, { ...base, height: 500, measurable: true });
    const filtered = nextReservedHeight(first, {
      key: "pending||5|es",
      width: 900,
      height: 120,
      measurable: true,
    });
    assert.equal(filtered.height, 120);
    assert.equal(filtered.key, "pending||5|es");
  });

  it("releases the reservation on width change (desktop ↔ mobile) to remeasure", () => {
    const first = nextReservedHeight(empty, { ...base, height: 500, measurable: true });
    const resized = nextReservedHeight(first, { ...base, width: 390, height: 500, measurable: true });
    assert.equal(resized.height, 0);
    assert.equal(resized.width, 390);
    // Natural remeasurement at the new width.
    const remeasured = nextReservedHeight(resized, { ...base, width: 390, height: 760, measurable: true });
    assert.equal(remeasured.height, 760);
  });
});
