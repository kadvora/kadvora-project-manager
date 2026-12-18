import {
  Children,
  Fragment,
  isValidElement,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactElement,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";

/**
 * StyledSelect — themed replacement for the native `<select>`.
 *
 * - Same visual language as `ProjectSelectorDropdown` (graphite/copper tokens, dark + light).
 * - The menu is rendered in a portal with `position: fixed` and flips up/down, so it is never
 *   clipped by modals/drawers with `overflow-*` nor by the bottom of the viewport.
 * - Combobox/listbox ARIA pattern (focus stays on the trigger, `aria-activedescendant`),
 *   keyboard: ↑ ↓ Home End Enter Space Escape Tab + single-character typeahead.
 * - Drop-in API: pass `<option>` / `<optgroup>` children (like a native select) or an
 *   `options` array when you need subtitles or an accent dot. `onChange` receives the value.
 */

export interface StyledSelectOption {
  value: string;
  label: string;
  /** Secondary line shown under the label inside the menu. */
  description?: string;
  disabled?: boolean;
  /** Optional group header (consecutive options sharing a group are rendered together). */
  group?: string;
  /** Optional accent colour rendered as a small dot (e.g. provider colour). */
  accent?: string;
}

export interface StyledSelectProps {
  value: string;
  onChange: (value: string) => void;
  /** Native-like `<option>` / `<optgroup>` children. Ignored when `options` is provided. */
  children?: ReactNode;
  options?: StyledSelectOption[];
  id?: string;
  disabled?: boolean;
  /** `sm` for compact toolbars (text-xs), `md` for form fields. */
  size?: "sm" | "md";
  /** `field` = bordered input look, `ghost` = borderless (for use inside an existing pill). */
  variant?: "field" | "ghost";
  mono?: boolean;
  /** Layout classes for the wrapper (width, max-width, margins…). */
  className?: string;
  title?: string;
  placeholder?: string;
  /** Minimum width of the floating menu in px (defaults to trigger width, at least 176). */
  menuMinWidth?: number;
  "aria-label"?: string;
  "aria-labelledby"?: string;
}

const MENU_MAX_HEIGHT_PX = 288;
const MENU_GAP_PX = 6;
const VIEWPORT_MARGIN_PX = 8;
const DEFAULT_MENU_MIN_WIDTH_PX = 176;

function flattenText(node: ReactNode): string {
  if (node === null || node === undefined || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(flattenText).join("");
  if (isValidElement(node)) {
    return flattenText((node.props as { children?: ReactNode }).children);
  }
  return "";
}

function parseChildren(children: ReactNode, group?: string, out: StyledSelectOption[] = []) {
  Children.forEach(children, (child) => {
    if (!isValidElement(child)) return;
    const element = child as ReactElement<{
      value?: string | number;
      label?: string;
      disabled?: boolean;
      children?: ReactNode;
    }>;
    if (element.type === Fragment) {
      parseChildren(element.props.children, group, out);
    } else if (element.type === "optgroup") {
      parseChildren(element.props.children, element.props.label ?? "", out);
    } else if (element.type === "option") {
      const text = flattenText(element.props.children).replace(/\s+/g, " ").trim();
      const value =
        element.props.value !== undefined && element.props.value !== null
          ? String(element.props.value)
          : text;
      out.push({
        value,
        label: element.props.label ?? text,
        disabled: Boolean(element.props.disabled),
        group,
      });
    }
  });
  return out;
}

interface MenuPosition {
  left: number;
  width: number;
  top?: number;
  bottom?: number;
  maxHeight: number;
  placement: "top" | "bottom";
}

export function StyledSelect({
  value,
  onChange,
  children,
  options,
  id,
  disabled = false,
  size = "md",
  variant = "field",
  mono = false,
  className = "",
  title,
  placeholder = "—",
  menuMinWidth,
  "aria-label": ariaLabel,
  "aria-labelledby": ariaLabelledBy,
}: StyledSelectProps) {
  const [open, setOpen] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState(-1);
  const [position, setPosition] = useState<MenuPosition | null>(null);

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const optionRefs = useRef<Array<HTMLDivElement | null>>([]);
  const swallowSpaceUpRef = useRef(false);

  const baseId = useId();
  const triggerId = id ?? `${baseId}-trigger`;
  const listboxId = `${baseId}-listbox`;

  const items = useMemo<StyledSelectOption[]>(
    () => options ?? parseChildren(children),
    [options, children],
  );

  const selectedIndex = items.findIndex((item) => item.value === value);
  const selectedItem = selectedIndex >= 0 ? items[selectedIndex] : null;
  const hasAnyDescription = items.some((item) => Boolean(item.description));

  const enabledIndexes = useMemo(
    () => items.map((item, idx) => (item.disabled ? -1 : idx)).filter((idx) => idx >= 0),
    [items],
  );

  const computePosition = useCallback(() => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect || typeof window === "undefined") return;

    const viewportW = window.innerWidth;
    const viewportH = window.innerHeight;

    const groupCount = new Set(items.map((item) => item.group).filter(Boolean)).size;
    const rowHeight = hasAnyDescription ? 50 : 36;
    const desired = Math.min(
      MENU_MAX_HEIGHT_PX,
      items.length * rowHeight + groupCount * 26 + 14,
    );

    const spaceBelow = viewportH - rect.bottom - MENU_GAP_PX - VIEWPORT_MARGIN_PX;
    const spaceAbove = rect.top - MENU_GAP_PX - VIEWPORT_MARGIN_PX;
    const placeTop = spaceBelow < desired && spaceAbove > spaceBelow;
    const available = placeTop ? spaceAbove : spaceBelow;
    const maxHeight = Math.max(112, Math.min(MENU_MAX_HEIGHT_PX, available));

    const minWidth = menuMinWidth ?? DEFAULT_MENU_MIN_WIDTH_PX;
    const width = Math.min(Math.max(rect.width, minWidth), viewportW - VIEWPORT_MARGIN_PX * 2);
    const left = Math.min(
      Math.max(VIEWPORT_MARGIN_PX, rect.left),
      Math.max(VIEWPORT_MARGIN_PX, viewportW - width - VIEWPORT_MARGIN_PX),
    );

    setPosition(
      placeTop
        ? { left, width, bottom: viewportH - rect.top + MENU_GAP_PX, maxHeight, placement: "top" }
        : { left, width, top: rect.bottom + MENU_GAP_PX, maxHeight, placement: "bottom" },
    );
  }, [items, hasAnyDescription, menuMinWidth]);

  const closeMenu = useCallback((returnFocus = false) => {
    setOpen(false);
    if (returnFocus) {
      window.requestAnimationFrame(() => triggerRef.current?.focus());
    }
  }, []);

  const openMenu = useCallback(
    (mode: "selected" | "first" | "last" = "selected") => {
      if (disabled || enabledIndexes.length === 0) return;
      computePosition();
      let next = enabledIndexes[0];
      if (mode === "last") next = enabledIndexes[enabledIndexes.length - 1];
      else if (mode === "selected" && selectedIndex >= 0 && !items[selectedIndex].disabled) {
        next = selectedIndex;
      }
      setHighlightedIndex(next);
      setOpen(true);
    },
    [computePosition, disabled, enabledIndexes, items, selectedIndex],
  );

  const commit = useCallback(
    (index: number) => {
      const item = items[index];
      if (!item || item.disabled) return;
      if (item.value !== value) onChange(item.value);
      closeMenu(true);
    },
    [items, value, onChange, closeMenu],
  );

  // Close when the control becomes disabled / options vanish while open
  useEffect(() => {
    if (open && (disabled || items.length === 0)) setOpen(false);
  }, [open, disabled, items.length]);

  // Close on outside pointer, reposition on scroll / resize
  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      if (triggerRef.current?.contains(target) || panelRef.current?.contains(target)) return;
      closeMenu(false);
    };
    const handleReposition = (event?: Event) => {
      if (event?.target instanceof Node && panelRef.current?.contains(event.target)) return;
      computePosition();
    };
    document.addEventListener("pointerdown", handlePointerDown);
    window.addEventListener("resize", handleReposition);
    window.addEventListener("scroll", handleReposition, true);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      window.removeEventListener("resize", handleReposition);
      window.removeEventListener("scroll", handleReposition, true);
    };
  }, [open, closeMenu, computePosition]);

  // Keep the highlighted option visible inside the scroll area
  useLayoutEffect(() => {
    if (!open || highlightedIndex < 0) return;
    optionRefs.current[highlightedIndex]?.scrollIntoView({ block: "nearest" });
  }, [open, highlightedIndex, position]);

  const moveHighlight = (direction: 1 | -1) => {
    if (enabledIndexes.length === 0) return;
    const current = enabledIndexes.indexOf(highlightedIndex);
    const nextPos =
      current < 0
        ? direction === 1
          ? 0
          : enabledIndexes.length - 1
        : (current + direction + enabledIndexes.length) % enabledIndexes.length;
    setHighlightedIndex(enabledIndexes[nextPos]);
  };

  const handleKeyDown = (event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;

    if (!open) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        event.stopPropagation();
        openMenu("selected");
      }
      // Enter / Space fall through to the native button click, which toggles the menu.
      return;
    }

    switch (event.key) {
      case "Escape": {
        // Only close the menu — never the surrounding modal / drawer.
        event.preventDefault();
        event.stopPropagation();
        closeMenu(true);
        return;
      }
      case "Tab": {
        closeMenu(false);
        return;
      }
      case "ArrowDown": {
        event.preventDefault();
        event.stopPropagation();
        moveHighlight(1);
        return;
      }
      case "ArrowUp": {
        event.preventDefault();
        event.stopPropagation();
        moveHighlight(-1);
        return;
      }
      case "Home": {
        event.preventDefault();
        event.stopPropagation();
        if (enabledIndexes.length > 0) setHighlightedIndex(enabledIndexes[0]);
        return;
      }
      case "End": {
        event.preventDefault();
        event.stopPropagation();
        if (enabledIndexes.length > 0) {
          setHighlightedIndex(enabledIndexes[enabledIndexes.length - 1]);
        }
        return;
      }
      case "Enter":
      case " ": {
        event.preventDefault();
        event.stopPropagation();
        if (event.key === " ") swallowSpaceUpRef.current = true;
        if (highlightedIndex >= 0) commit(highlightedIndex);
        return;
      }
      default: {
        if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
          const needle = event.key.toLowerCase();
          const start = Math.max(0, enabledIndexes.indexOf(highlightedIndex) + 1);
          for (let offset = 0; offset < enabledIndexes.length; offset++) {
            const idx = enabledIndexes[(start + offset) % enabledIndexes.length];
            if (items[idx].label.toLowerCase().startsWith(needle)) {
              setHighlightedIndex(idx);
              break;
            }
          }
        }
      }
    }
  };

  // Firefox fires the button click on Space *keyup* even if keydown was prevented.
  const handleKeyUp = (event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (event.key === " " && swallowSpaceUpRef.current) {
      swallowSpaceUpRef.current = false;
      event.preventDefault();
    }
  };

  const activeOptionId =
    open && highlightedIndex >= 0 ? `${listboxId}-opt-${highlightedIndex}` : undefined;

  const sizeClasses =
    variant === "ghost"
      ? `gap-1.5 px-1 py-0.5 ${size === "sm" ? "text-xs" : "text-sm"}`
      : size === "sm"
        ? "gap-1.5 px-2.5 py-1 text-xs"
        : "gap-3 px-3 py-2 text-sm";
  const variantClasses =
    variant === "ghost"
      ? `border border-transparent bg-transparent text-[var(--ui-text)] focus-visible:ring-0 hover:text-[var(--ui-accent-text)] ${
          open ? "text-[var(--ui-accent-text)]" : ""
        }`
      : open
        ? "border border-[var(--ui-accent)] bg-[var(--ui-surface-hover)] text-[var(--ui-text)] shadow-[0_0_0_2px_var(--ui-accent-border)]"
        : "border border-[var(--ui-border-strong)] bg-[var(--ui-inset)] text-[var(--ui-text)] hover:border-[var(--ui-accent)] hover:bg-[var(--ui-surface-hover)]";

  const panelStyle: CSSProperties | undefined = position
    ? {
        position: "fixed",
        left: position.left,
        width: position.width,
        top: position.top,
        bottom: position.bottom,
        zIndex: 80,
      }
    : undefined;

  // Flat render list with group headers inserted when the group changes
  const rendered: ReactNode[] = [];
  let lastGroup: string | undefined;
  items.forEach((item, idx) => {
    if (item.group && item.group !== lastGroup) {
      rendered.push(
        <div
          key={`group-${idx}`}
          role="presentation"
          className={`px-2.5 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wider text-[var(--ui-text-muted)] ${
            idx === 0 ? "pt-1" : "mt-1 border-t border-[var(--ui-border)]"
          }`}
        >
          {item.group}
        </div>,
      );
    }
    lastGroup = item.group;

    const isSelected = idx === selectedIndex;
    const isHighlighted = idx === highlightedIndex;
    rendered.push(
      <div
        key={`${item.value}-${idx}`}
        ref={(el) => {
          optionRefs.current[idx] = el;
        }}
        id={`${listboxId}-opt-${idx}`}
        role="option"
        aria-selected={isSelected}
        aria-disabled={item.disabled || undefined}
        // Keep keyboard focus on the trigger while interacting with the menu
        onMouseDown={(event) => event.preventDefault()}
        onMouseEnter={() => {
          if (!item.disabled) setHighlightedIndex(idx);
        }}
        onClick={() => commit(idx)}
        className={`flex items-center gap-2.5 rounded-lg border px-2.5 py-1.5 transition-colors duration-100 ${
          item.disabled
            ? "cursor-not-allowed border-transparent text-[var(--ui-text-muted)] opacity-55"
            : "cursor-pointer"
        } ${
          item.disabled
            ? ""
            : isSelected
              ? isHighlighted
                ? "border-[var(--ui-accent)] bg-[var(--ui-accent-bg)] text-[var(--ui-text)]"
                : "border-[var(--ui-accent-border)] bg-[var(--ui-accent-bg)] text-[var(--ui-text)]"
              : isHighlighted
                ? "border-transparent bg-[var(--ui-surface-hover)] text-[var(--ui-text)]"
                : "border-transparent bg-transparent text-[var(--ui-text-secondary)]"
        }`}
      >
        {item.accent && (
          <span
            aria-hidden="true"
            className="h-2 w-2 shrink-0 rounded-full"
            style={{ backgroundColor: item.accent }}
          />
        )}
        <span className="min-w-0 flex-1">
          <span
            className={`block truncate leading-tight ${size === "sm" ? "text-xs" : "text-sm"} ${
              mono ? "font-mono" : ""
            } ${isSelected ? "font-semibold" : "font-medium"}`}
            title={item.label}
          >
            {item.label}
          </span>
          {item.description && (
            <span
              className={`mt-0.5 block truncate text-[11px] leading-tight ${
                isSelected ? "text-[var(--ui-text-secondary)]" : "text-[var(--ui-text-muted)]"
              }`}
              title={item.description}
            >
              {item.description}
            </span>
          )}
        </span>
        <span className="flex h-4 w-4 shrink-0 items-center justify-center">
          {isSelected && <Check className="h-4 w-4 text-[var(--ui-accent-text)]" />}
        </span>
      </div>,
    );
  });

  return (
    <div className={`relative inline-flex min-w-0 max-w-full ${className}`}>
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        aria-activedescendant={activeOptionId}
        aria-label={ariaLabel}
        aria-labelledby={ariaLabelledBy}
        disabled={disabled}
        title={title ?? selectedItem?.label}
        onClick={() => (open ? closeMenu(false) : openMenu("selected"))}
        onKeyDown={handleKeyDown}
        onKeyUp={handleKeyUp}
        className={`group flex w-full min-w-0 select-none items-center justify-between rounded-lg font-medium transition duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ui-accent)]/50 disabled:cursor-not-allowed disabled:opacity-55 ${
          disabled ? "" : "cursor-pointer"
        } ${sizeClasses} ${variantClasses} ${mono ? "font-mono" : ""}`}
      >
        <span className="flex min-w-0 items-center gap-2">
          {selectedItem?.accent && (
            <span
              aria-hidden="true"
              className="h-2 w-2 shrink-0 rounded-full"
              style={{ backgroundColor: selectedItem.accent }}
            />
          )}
          <span
            className={`truncate ${selectedItem ? "" : "text-[var(--ui-text-muted)]"}`}
          >
            {selectedItem ? selectedItem.label : placeholder}
          </span>
        </span>
        <ChevronDown
          aria-hidden="true"
          className={`shrink-0 transition-transform duration-200 ease-out ${
            size === "sm" ? "h-3.5 w-3.5" : "h-4 w-4"
          } ${
            open
              ? "rotate-180 text-[var(--ui-accent-text)]"
              : "text-[var(--ui-text-muted)] group-hover:text-[var(--ui-text-secondary)]"
          }`}
        />
      </button>

      {open &&
        position &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={panelRef}
            data-placement={position.placement}
            style={panelStyle}
            className="ui-dropdown-panel rounded-xl p-1.5"
          >
            <div
              id={listboxId}
              role="listbox"
              aria-labelledby={ariaLabel ? undefined : (ariaLabelledBy ?? triggerId)}
              aria-label={ariaLabel}
              className="space-y-0.5 overflow-y-auto overscroll-contain"
              style={{ maxHeight: position.maxHeight - 12 }}
            >
              {rendered}
            </div>
          </div>,
          document.body,
        )}
    </div>
  );
}
