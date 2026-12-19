import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useI18n } from "../i18n";

interface HorizontalScrollRailProps {
  children: ReactNode;
  /** Fixed outer height class so columns stay completely stable and scroll vertically inside */
  heightClass?: string;
  hintText?: string;
  /** Optional toolbar action rendered next to Left/Right buttons (e.g. "+ New column") */
  toolbarAction?: ReactNode;
}

/**
 * Trello-style horizontal rail with:
 * - Left/Right quick slide buttons (+ optional top-right action button)
 * - Click-and-drag pan on empty space / headers
 * - Mouse wheel horizontal sliding (Shift+wheel, trackpad, or wheel when not vertically scrolling a column)
 */
export function HorizontalScrollRail({
  children,
  heightClass = "h-[600px]",
  hintText,
  toolbarAction,
}: HorizontalScrollRailProps) {
  const { t } = useI18n();
  const resolvedHint = hintText ?? t("rail.defaultHint");
  const railRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{ active: boolean; startX: number; scrollLeft: number }>({
    active: false,
    startX: 0,
    scrollLeft: 0,
  });
  const [dragging, setDragging] = useState(false);
  const [canLeft, setCanLeft] = useState(false);
  const [canRight, setCanRight] = useState(false);

  const updateBounds = useCallback(() => {
    const el = railRef.current;
    if (!el) return;
    setCanLeft(el.scrollLeft > 4);
    setCanRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 4);
  }, []);

  useEffect(() => {
    updateBounds();
    const el = railRef.current;
    if (!el) return;
    const ro = new ResizeObserver(updateBounds);
    ro.observe(el);
    window.addEventListener("resize", updateBounds);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", updateBounds);
    };
  }, [updateBounds, children]);

  useEffect(() => {
    const el = railRef.current;
    if (!el) return;
    const handleWheel = (e: WheelEvent) => {
      if (el.scrollWidth <= el.clientWidth + 2) return;
      if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;

      if (e.shiftKey) {
        e.preventDefault();
        el.scrollLeft += e.deltaY;
        return;
      }

      const target = e.target as HTMLElement | null;
      const vScroll = target?.closest("[data-kanban-vscroll]") as HTMLElement | null;
      if (vScroll && vScroll.scrollHeight > vScroll.clientHeight + 2) {
        const atTop = vScroll.scrollTop <= 1;
        const atBottom = vScroll.scrollTop + vScroll.clientHeight >= vScroll.scrollHeight - 1;
        if ((e.deltaY < 0 && !atTop) || (e.deltaY > 0 && !atBottom)) {
          return; // Let the inner column scroll vertically
        }
      }

      const canMoveLeft = e.deltaY < 0 && el.scrollLeft > 0;
      const canMoveRight = e.deltaY > 0 && el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
      if (canMoveLeft || canMoveRight) {
        e.preventDefault();
        el.scrollLeft += e.deltaY;
      }
    };
    el.addEventListener("wheel", handleWheel, { passive: false });
    return () => el.removeEventListener("wheel", handleWheel);
  }, []);

  function slideBy(delta: number) {
    railRef.current?.scrollBy({ left: delta, behavior: "smooth" });
  }

  function onMouseDown(e: React.MouseEvent<HTMLDivElement>) {
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, a, input, select, textarea, option")) return;
    const el = railRef.current;
    if (!el) return;
    dragRef.current = { active: true, startX: e.clientX, scrollLeft: el.scrollLeft };
    setDragging(true);
  }

  function onMouseMove(e: React.MouseEvent<HTMLDivElement>) {
    if (!dragRef.current.active || !railRef.current) return;
    const dx = e.clientX - dragRef.current.startX;
    railRef.current.scrollLeft = dragRef.current.scrollLeft - dx;
  }

  function stopDrag() {
    if (!dragRef.current.active) return;
    dragRef.current.active = false;
    setDragging(false);
  }

  return (
    <div className="space-y-3">
      <div hidden={!toolbarAction && !hintText && !canLeft && !canRight}
        className="flex flex-wrap items-center justify-between gap-2.5 text-xs text-[var(--ui-text-muted)]">
        <span>{resolvedHint}</span>
        <div className="flex flex-wrap items-center gap-2">
          {toolbarAction}
          <button
            type="button"
            disabled={!canLeft}
            onClick={() => slideBy(-340)}
            aria-label={t("rail.scrollLeftAria")}
            className="ui-btn-secondary inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-sm"
          >
            <ChevronLeft className="h-4 w-4" />
            {t("rail.left")}
          </button>
          <button
            type="button"
            disabled={!canRight}
            onClick={() => slideBy(340)}
            aria-label={t("rail.scrollRightAria")}
            className="ui-btn-secondary inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-sm"
          >
            {t("rail.right")}
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="relative">
        <div
          ref={railRef}
          onScroll={updateBounds}
          onMouseDown={onMouseDown}
          onMouseMove={onMouseMove}
          onMouseUp={stopDrag}
          onMouseLeave={stopDrag}
          className={`flex items-stretch gap-3.5 overflow-x-auto pb-2 ${heightClass} ${
            dragging ? "cursor-grabbing select-none" : "cursor-grab"
          }`}
        >
          {children}
        </div>
        {canLeft && (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 left-0 w-8 bg-gradient-to-r from-[var(--ui-bg)] to-transparent"
          />
        )}
        {canRight && (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-0 w-10 bg-gradient-to-l from-[var(--ui-bg)] to-transparent"
          />
        )}
      </div>
    </div>
  );
}
