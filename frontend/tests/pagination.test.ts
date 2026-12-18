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
  it("lista todas las páginas cuando caben", () => {
    assert.deepEqual(buildPaginationSlots(1, 1), [1]);
    assert.deepEqual(buildPaginationSlots(3, 7), [1, 2, 3, 4, 5, 6, 7]);
  });

  it("nunca supera el máximo de huecos (ancho de barra acotado)", () => {
    for (const total of [8, 12, 50, 200]) {
      for (let current = 1; current <= total; current++) {
        const slots = buildPaginationSlots(current, total);
        assert.ok(slots.length <= PAGINATION_MAX_SLOTS, `${current}/${total}`);
        assert.ok(slots.includes(current), `incluye la página actual ${current}/${total}`);
        assert.equal(slots[0], 1);
        assert.equal(slots[slots.length - 1], total);
      }
    }
  });

  it("usa elipsis al inicio, al final y en medio", () => {
    assert.deepEqual(buildPaginationSlots(1, 20), [1, 2, 3, 4, 5, "ellipsis", 20]);
    assert.deepEqual(buildPaginationSlots(20, 20), [1, "ellipsis", 16, 17, 18, 19, 20]);
    assert.deepEqual(buildPaginationSlots(10, 20), [1, "ellipsis", 9, 10, 11, "ellipsis", 20]);
  });
});

describe("computePageWindow", () => {
  it("calcula la última página con menos elementos", () => {
    const w = computePageWindow(12, 3, 5);
    assert.deepEqual(w, { totalPages: 3, safePage: 3, start: 10, end: 12 });
  });

  it("sanea páginas fuera de rango y listas vacías", () => {
    assert.equal(computePageWindow(12, 99, 5).safePage, 3);
    assert.equal(computePageWindow(12, 0, 5).safePage, 1);
    assert.deepEqual(computePageWindow(0, 1, 5), { totalPages: 1, safePage: 1, start: 0, end: 0 });
  });
});

describe("nextReservedHeight (altura reservada anti layout-shift)", () => {
  const empty: ReservedHeight = { key: "", width: 0, height: 0 };
  const base = { key: "all||5|es", width: 900 };

  it("conserva la altura de la página completa al llegar a una última página más corta", () => {
    let state = nextReservedHeight(empty, { ...base, height: 420, measurable: true });
    assert.equal(state.height, 420);
    // Última página con 2 tarjetas: el contenedor mediría menos (o igual por el min-height).
    state = nextReservedHeight(state, { ...base, height: 160, measurable: true });
    assert.equal(state.height, 420);
  });

  it("solo crece (ratchet) y devuelve la misma referencia si nada cambia", () => {
    const first = nextReservedHeight(empty, { ...base, height: 300, measurable: true });
    assert.equal(nextReservedHeight(first, { ...base, height: 300, measurable: true }), first);
    assert.equal(nextReservedHeight(first, { ...base, height: 380, measurable: true }).height, 380);
  });

  it("ignora muestras no medibles (tarjetas expandidas)", () => {
    const first = nextReservedHeight(empty, { ...base, height: 300, measurable: true });
    const after = nextReservedHeight(first, { ...base, height: 900, measurable: false });
    assert.equal(after, first);
  });

  it("reinicia al cambiar filtro / búsqueda / tamaño de página / idioma", () => {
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

  it("libera la reserva si cambia el ancho (desktop ↔ mobile) para re-medir", () => {
    const first = nextReservedHeight(empty, { ...base, height: 500, measurable: true });
    const resized = nextReservedHeight(first, { ...base, width: 390, height: 500, measurable: true });
    assert.equal(resized.height, 0);
    assert.equal(resized.width, 390);
    // Re-medición natural en el nuevo ancho.
    const remeasured = nextReservedHeight(resized, { ...base, width: 390, height: 760, measurable: true });
    assert.equal(remeasured.height, 760);
  });
});
