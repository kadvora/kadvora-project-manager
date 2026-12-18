/**
 * Helpers de paginación compartidos (Lessons + modal de la Zona Café).
 * Puros y sin dependencias de React para poder testearlos con `node --test`.
 */

export type PaginationSlot = number | "ellipsis";

/** Número máximo de huecos que ocupa la botonera numérica (7 = 5 páginas + 1 elipsis + extremos). */
export const PAGINATION_MAX_SLOTS = 7;

/**
 * Devuelve siempre ≤ 7 huecos para que la barra tenga un ancho acotado y no salte
 * ni se desborde a varias líneas cuando hay muchas páginas.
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
  /** Índice (0-based) del primer elemento de la página. */
  start: number;
  /** Índice (exclusivo) del último elemento de la página. */
  end: number;
}

/** Calcula la ventana de la página actual, saneando página fuera de rango y tamaños inválidos. */
export function computePageWindow(totalItems: number, page: number, pageSize: number): PageWindow {
  const size = Math.max(1, Math.floor(pageSize) || 1);
  const items = Math.max(0, Math.floor(totalItems) || 0);
  const totalPages = Math.max(1, Math.ceil(items / size));
  const safePage = Math.min(Math.max(1, Math.floor(page) || 1), totalPages);
  const start = (safePage - 1) * size;
  return { totalPages, safePage, start, end: Math.min(start + size, items) };
}

/**
 * Altura reservada para la lista paginada. Se "ratchetea" (solo crece) mientras no cambie
 * la clave de maquetación (filtro, búsqueda, tamaño de página, idioma…) ni el ancho,
 * de modo que una última página con menos elementos no encoja el contenedor.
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
  /** false si la muestra está distorsionada (tarjetas expandidas, confirmación inline, carga…). */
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
    // Nueva maquetación: el contenedor ya se renderizó sin altura reservada, la muestra es natural.
    return { key: sample.key, width: sample.width, height };
  }
  if (!isReservedHeightValid(prev, sample.key, sample.width)) {
    // Solo cambió el ancho: la muestra está inflada por la altura anterior; se libera y se vuelve a medir.
    return { key: sample.key, width: sample.width, height: 0 };
  }
  if (height > prev.height) {
    return { ...prev, height };
  }
  return prev;
}
