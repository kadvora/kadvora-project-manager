import { useLayoutEffect, useRef, useState } from "react";
import { nextReservedHeight, type ReservedHeight } from "../pagination";

/**
 * Reserva la altura (min-height) de una lista paginada para que la última página, con menos
 * elementos, no encoja el contenedor y desplace los controles de paginación.
 *
 * - `layoutKey`: cambia cuando cambia la maquetación (filtro, búsqueda, tamaño de página, idioma…).
 * - `measurable`: false mientras la muestra esté distorsionada (tarjetas expandidas, confirmaciones…).
 * - `contentSignature`: cambia cuando cambia el contenido (página actual, ids) para re-medir.
 */
export function useReservedListHeight(
  layoutKey: string,
  measurable: boolean,
  contentSignature: string,
) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [reserved, setReserved] = useState<ReservedHeight>({ key: "", width: 0, height: 0 });

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      setReserved((prev) =>
        nextReservedHeight(prev, {
          key: layoutKey,
          width: el.offsetWidth,
          height: el.offsetHeight,
          measurable,
        }),
      );
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [layoutKey, measurable, contentSignature, reserved.width]);

  const minHeight = reserved.key === layoutKey && reserved.height > 0 ? reserved.height : undefined;
  return { ref, minHeight };
}
