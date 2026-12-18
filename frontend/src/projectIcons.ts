/**
 * Pure project visual identity registry (zero React/DOM imports so Node 22 unit tests can import directly).
 * Mirrors ALLOWED_PROJECT_ICONS and ALLOWED_PROJECT_COLORS in backend/src/kadvora_pm/db.py.
 */

export const PROJECT_ICON_IDS = [
  "folder-kanban",
  "globe",
  "shopping-cart",
  "bar-chart-3",
  "cpu",
  "terminal",
  "database",
  "shield",
  "rocket",
  "smartphone",
  "bot",
  "boxes",
  "sparkles",
  "wrench",
  "cloud",
  "credit-card",
  "gamepad-2",
  "building-2",
] as const;

export type ProjectIconId = (typeof PROJECT_ICON_IDS)[number];

export const PROJECT_COLOR_IDS = [
  "amber",
  "emerald",
  "sky",
  "indigo",
  "violet",
  "cyan",
  "orange",
  "rose",
  "slate",
] as const;

export type ProjectColorId = (typeof PROJECT_COLOR_IDS)[number];

const ICON_SET = new Set<string>(PROJECT_ICON_IDS);
const COLOR_SET = new Set<string>(PROJECT_COLOR_IDS);

// Auto-color pool excludes neutral slate so projects pop cleanly without manual setup
const AUTO_COLOR_POOL: readonly ProjectColorId[] = [
  "amber",
  "emerald",
  "sky",
  "violet",
  "cyan",
  "indigo",
  "orange",
  "rose",
];

const ICON_KEYWORD_RULES: ReadonlyArray<{ pattern: RegExp; icon: ProjectIconId }> = [
  { pattern: /\b(checkout|shop|store|cart|commerce|magento|woo|order|delivery)\b/i, icon: "shopping-cart" },
  { pattern: /\b(analytics|pulse|metric|chart|report|telemetry|bi|dashboard|stats)\b/i, icon: "bar-chart-3" },
  { pattern: /\b(pay|billing|stripe|invoice|wallet|finance|bank)\b/i, icon: "credit-card" },
  { pattern: /\b(sec|security|auth|vault|shield|sonar|lock|audit|soc|guard)\b/i, icon: "shield" },
  { pattern: /\b(pm|project manager|hub|orchestrat|agent|ai|llm|neural|model)\b/i, icon: "cpu" },
  { pattern: /\b(bot|chat|assistant|copilot|voice)\b/i, icon: "bot" },
  { pattern: /\b(db|sql|postgres|mysql|redis|mongo|data|warehouse|etl)\b/i, icon: "database" },
  { pattern: /\b(api|backend|server|cli|daemon|worker|core|engine)\b/i, icon: "terminal" },
  { pattern: /\b(cloud|infra|k8s|docker|devops|deploy|terraform|ops|system)\b/i, icon: "cloud" },
  { pattern: /\b(mobile|ios|android|flutter|native|phone)\b/i, icon: "smartphone" },
  { pattern: /\b(game|play|arcade|pixel|unity|godot)\b/i, icon: "gamepad-2" },
  { pattern: /\b(brand|design|studio|ui|theme|creative|art)\b/i, icon: "sparkles" },
  { pattern: /\b(sdk|pkg|package|mono|lib|module|plugin|ext)\b/i, icon: "boxes" },
  { pattern: /\b(tool|util|kit|script|fix|helper|cli-tool)\b/i, icon: "wrench" },
  { pattern: /\b(launch|ship|release|starter|rocket|app)\b/i, icon: "rocket" },
  { pattern: /\b(web|site|landing|blog|portfolio|portal|front|frontend|docs)\b/i, icon: "globe" },
  { pattern: /\b(hq|office|corp|org|company|enterprise)\b/i, icon: "building-2" },
];

export interface ProjectVisualInput {
  id?: string;
  name?: string;
  root_path?: string;
  icon?: string | null;
  color?: string | null;
}

export interface ResolvedProjectVisual {
  icon: ProjectIconId;
  color: ProjectColorId;
  isAutoIcon: boolean;
  isAutoColor: boolean;
}

export function isValidProjectIcon(value: string | null | undefined): value is ProjectIconId {
  return Boolean(value && ICON_SET.has(value.trim().toLowerCase()));
}

export function isValidProjectColor(value: string | null | undefined): value is ProjectColorId {
  return Boolean(value && COLOR_SET.has(value.trim().toLowerCase()));
}

export function inferProjectIcon(project: Pick<ProjectVisualInput, "name" | "root_path">): ProjectIconId {
  const normalize = (raw: string | undefined): string =>
    (raw || "")
      .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
      .replace(/[/_.-]+/g, " ")
      .trim();

  // Check display name first so parent directory names (e.g. /magento/LockSonar) don't override tool identity
  for (const candidate of [normalize(project.name), normalize(project.root_path)]) {
    if (!candidate) continue;
    for (const rule of ICON_KEYWORD_RULES) {
      if (rule.pattern.test(candidate)) return rule.icon;
    }
  }
  return "folder-kanban";
}

function stableHash(input: string): number {
  let hash = 2166136261;
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

export function inferProjectColor(project: Pick<ProjectVisualInput, "id" | "name" | "root_path">): ProjectColorId {
  const seed = (project.id || project.name || project.root_path || "default").trim().toLowerCase();
  return AUTO_COLOR_POOL[stableHash(seed) % AUTO_COLOR_POOL.length];
}

export function resolveProjectVisual(project: ProjectVisualInput | null | undefined): ResolvedProjectVisual {
  if (!project) {
    return {
      icon: "folder-kanban",
      color: "amber",
      isAutoIcon: true,
      isAutoColor: true,
    };
  }
  const cleanIcon = (project.icon || "").trim().toLowerCase();
  const cleanColor = (project.color || "").trim().toLowerCase();
  const hasExplicitIcon = isValidProjectIcon(cleanIcon);
  const hasExplicitColor = isValidProjectColor(cleanColor);
  return {
    icon: hasExplicitIcon ? cleanIcon : inferProjectIcon(project),
    color: hasExplicitColor ? cleanColor : inferProjectColor(project),
    isAutoIcon: !hasExplicitIcon,
    isAutoColor: !hasExplicitColor,
  };
}

export function getProjectColorVars(color: ProjectColorId): {
  fg: string;
  bg: string;
  border: string;
  dot: string;
} {
  return {
    fg: `var(--proj-${color}-fg)`,
    bg: `var(--proj-${color}-bg)`,
    border: `var(--proj-${color}-border)`,
    dot: `var(--proj-${color}-dot)`,
  };
}
