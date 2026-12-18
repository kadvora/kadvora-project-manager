import type { CSSProperties } from "react";
import {
  BarChart3,
  Bot,
  Boxes,
  Building2,
  Cloud,
  Cpu,
  CreditCard,
  Database,
  FolderKanban,
  Gamepad2,
  Globe,
  Rocket,
  Shield,
  ShoppingCart,
  Smartphone,
  Sparkles,
  Terminal,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import {
  getProjectColorVars,
  resolveProjectVisual,
  type ProjectColorId,
  type ProjectIconId,
  type ProjectVisualInput,
} from "../projectIcons";

export const PROJECT_ICON_COMPONENTS: Record<ProjectIconId, LucideIcon> = {
  "folder-kanban": FolderKanban,
  globe: Globe,
  "shopping-cart": ShoppingCart,
  "bar-chart-3": BarChart3,
  cpu: Cpu,
  terminal: Terminal,
  database: Database,
  shield: Shield,
  rocket: Rocket,
  smartphone: Smartphone,
  bot: Bot,
  boxes: Boxes,
  sparkles: Sparkles,
  wrench: Wrench,
  cloud: Cloud,
  "credit-card": CreditCard,
  "gamepad-2": Gamepad2,
  "building-2": Building2,
};

export interface ProjectIconProps {
  project?: ProjectVisualInput | null;
  iconId?: ProjectIconId;
  colorId?: ProjectColorId;
  /** Render inside a tinted rounded square badge (`badge`) or as a standalone SVG (`plain`). */
  variant?: "plain" | "badge";
  size?: "xs" | "sm" | "md";
  /** Override semantic color tint (e.g. inherit currentColor inside active primary pills). */
  inheritColor?: boolean;
  className?: string;
}

const ICON_SIZE_CLASS: Record<NonNullable<ProjectIconProps["size"]>, string> = {
  xs: "h-3.5 w-3.5",
  sm: "h-4 w-4",
  md: "h-4.5 w-4.5",
};

const BADGE_SIZE_CLASS: Record<NonNullable<ProjectIconProps["size"]>, string> = {
  xs: "h-5 w-5 rounded",
  sm: "h-7 w-7 rounded-md",
  md: "h-9 w-9 rounded-lg",
};

export function ProjectIcon({
  project,
  iconId,
  colorId,
  variant = "plain",
  size = "sm",
  inheritColor = false,
  className = "",
}: ProjectIconProps) {
  const resolved = resolveProjectVisual(project);
  const finalIcon = iconId ?? resolved.icon;
  const finalColor = colorId ?? resolved.color;
  const Icon = PROJECT_ICON_COMPONENTS[finalIcon] ?? FolderKanban;
  const vars = getProjectColorVars(finalColor);

  if (variant === "badge") {
    const badgeStyle: CSSProperties = inheritColor
      ? {}
      : {
          color: vars.fg,
          backgroundColor: vars.bg,
          borderColor: vars.border,
        };
    return (
      <span
        aria-hidden="true"
        style={badgeStyle}
        className={`inline-flex shrink-0 items-center justify-center border transition-colors ${BADGE_SIZE_CLASS[size]} ${className}`}
      >
        <Icon className={size === "md" ? "h-4 w-4" : "h-3.5 w-3.5"} />
      </span>
    );
  }

  return (
    <Icon
      aria-hidden="true"
      style={inheritColor ? undefined : { color: vars.fg }}
      className={`shrink-0 ${ICON_SIZE_CLASS[size]} ${className}`}
    />
  );
}
