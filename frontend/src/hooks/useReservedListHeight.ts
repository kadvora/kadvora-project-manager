import { useLayoutEffect, useRef, useState } from "react";
import { nextReservedHeight, type ReservedHeight } from "../pagination";

/**
 * Reserves the minimum height (`min-height`) of a paginated list so that a shorter
 * final page does not shrink the container and shift the pagination controls.
 *
 * - `layoutKey`: changes when the layout context changes (filter, search, page size, language, etc.).
 * - `measurable`: false while the height sample is distorted (expanded cards, inline confirmations, etc.).
 * - `contentSignature`: changes when the visible items change (current page, item IDs) to remeasure.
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
