import type { Lang, LessonRecord, RunRecord } from "./types.ts";

export interface ProviderTheme {
  id: string;
  label: string;
  badge: string;
  hoodie: string;
  hoodieShade: string;
  accent: string;
  hair: string;
  skin: string;
  screen: string;
  accessory: "crown" | "glasses" | "headset" | "beanie" | "visor";
}

export const PROVIDER_THEMES: Record<string, ProviderTheme> = {
  codex: {
    id: "codex",
    label: "OpenAI Codex",
    badge: "CDX",
    hoodie: "#10b981",
    hoodieShade: "#047857",
    accent: "#6ee7b7",
    hair: "#3b2314",
    skin: "#fcd3a8",
    screen: "#34d399",
    accessory: "glasses",
  },
  agy: {
    id: "agy",
    label: "Antigravity",
    badge: "AGY",
    hoodie: "#38bdf8",
    hoodieShade: "#0369a1",
    accent: "#7dd3fc",
    hair: "#1e293b",
    skin: "#fde0b8",
    screen: "#38bdf8",
    accessory: "headset",
  },
  claude: {
    id: "claude",
    label: "Claude Code",
    badge: "CLD",
    hoodie: "#f97316",
    hoodieShade: "#c2410c",
    accent: "#fdba74",
    hair: "#581c87",
    skin: "#f5c69d",
    screen: "#fb923c",
    accessory: "beanie",
  },
  opencode: {
    id: "opencode",
    label: "OpenCode",
    badge: "OPC",
    hoodie: "#a78bfa",
    hoodieShade: "#6d28d9",
    accent: "#ddd6fe",
    hair: "#0f172a",
    skin: "#fcd3a8",
    screen: "#a78bfa",
    accessory: "visor",
  },
  openrouter: {
    id: "openrouter",
    label: "OpenRouter API",
    badge: "OR",
    hoodie: "#ec4899",
    hoodieShade: "#be185d",
    accent: "#f9a8d4",
    hair: "#7c2d12",
    skin: "#fde0b8",
    screen: "#f472b6",
    accessory: "visor",
  },
  lutheos: {
    id: "lutheos",
    label: "Lutheos API",
    badge: "LTH",
    hoodie: "#f59e0b",
    hoodieShade: "#b45309",
    accent: "#fcd34d",
    hair: "#451a03",
    skin: "#fde0b8",
    screen: "#fbbf24",
    accessory: "visor",
  },
  openuncensored: {
    id: "openuncensored",
    label: "OpenUncensored API",
    badge: "OUC",
    hoodie: "#ef4444",
    hoodieShade: "#b91c1c",
    accent: "#fca5a5",
    hair: "#1f2937",
    skin: "#fcd3a8",
    screen: "#f87171",
    accessory: "glasses",
  },
};

const CUSTOM_PROVIDER_PALETTES: Array<Pick<ProviderTheme, "hoodie" | "hoodieShade" | "accent" | "screen" | "accessory">> = [
  { hoodie: "#06b6d4", hoodieShade: "#0e7490", accent: "#67e8f9", screen: "#22d3ee", accessory: "visor" },
  { hoodie: "#84cc16", hoodieShade: "#4d7c0f", accent: "#bef264", screen: "#a3e635", accessory: "glasses" },
  { hoodie: "#8b5cf6", hoodieShade: "#5b21b6", accent: "#c4b5fd", screen: "#a78bfa", accessory: "headset" },
  { hoodie: "#eab308", hoodieShade: "#a16207", accent: "#fde047", screen: "#facc15", accessory: "beanie" },
  { hoodie: "#14b8a6", hoodieShade: "#0f766e", accent: "#5eead4", screen: "#2dd4bf", accessory: "visor" },
];

export type HairStyle =
  | "short"
  | "spiky"
  | "bob"
  | "ponytail"
  | "curly"
  | "sidepart"
  | "bun"
  | "long_wavy"
  | "mohawk"
  | "bald_shine"
  | "twin_buns"
  | "swept_bangs";

export type FacialFeature = "none" | "beard" | "goatee" | "mustache" | "freckles" | "blush";

export type OutfitStyle =
  | "executive"
  | "architect"
  | "qa_lab"
  | "security_soc"
  | "infra_vest"
  | "creative"
  | "developer"
  | "jacket_open"
  | "striped_sweater"
  | "collar_shirt";

export type AccessoryStyle =
  | "crown"
  | "glasses"
  | "round_glasses"
  | "sunglasses"
  | "headset"
  | "headphones"
  | "beanie"
  | "cap"
  | "beret"
  | "visor"
  | "scarf"
  | "headband"
  | "none";

export interface AgentAppearance {
  outfit: OutfitStyle;
  topColor: string;
  topShade: string;
  shirtColor: string;
  pantsColor: string;
  shoeColor: string;
  hairStyle: HairStyle;
  hairColor: string;
  hairHighlight: string;
  skin: string;
  facialFeature: FacialFeature;
  accessory: AccessoryStyle;
  badgeAccent: string;
}

export type DayPhase = "dawn" | "day" | "dusk" | "night";
export type DayMode = "auto" | DayPhase;

export function resolveDayPhase(mode: DayMode, now: Date = new Date()): DayPhase {
  if (mode !== "auto") return mode;
  const hour = now.getHours();
  if (hour >= 6 && hour < 9) return "dawn";
  if (hour >= 9 && hour < 18) return "day";
  if (hour >= 18 && hour < 21) return "dusk";
  return "night";
}

function stableHash(seed: string): number {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i++) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h >>> 0;
}

interface OutfitPalette {
  top: string;
  shade: string;
  shirt: string;
  pants: string;
  shoe: string;
}

type RoleBucket = "director" | "security" | "qa" | "infra" | "architect" | "creative" | "developer";

const SKIN_TONES = ["#fde0b8", "#fcd3a8", "#f3be90", "#e2aa7d", "#c68658", "#8d5535"];

const HAIR_PALETTES: Array<{ base: string; hi: string }> = [
  { base: "#18181b", hi: "#3f3f46" }, // Jet black
  { base: "#451a03", hi: "#78350f" }, // Warm chestnut
  { base: "#9a3412", hi: "#ea580c" }, // Copper auburn
  { base: "#a16207", hi: "#eab308" }, // Sandy blonde
  { base: "#d4b483", hi: "#fef08a" }, // Platinum wheat
  { base: "#334155", hi: "#94a3b8" }, // Steel silver
  { base: "#581c87", hi: "#a855f7" }, // Deep plum
  { base: "#134e4a", hi: "#14b8a6" }, // Dark teal
  { base: "#7f1d1d", hi: "#ef4444" }, // Burgundy crimson
  { base: "#1e3a8a", hi: "#60a5fa" }, // Midnight indigo
];

const HAIR_STYLES: HairStyle[] = [
  "short",
  "spiky",
  "bob",
  "ponytail",
  "curly",
  "sidepart",
  "bun",
  "long_wavy",
  "mohawk",
  "bald_shine",
  "twin_buns",
  "swept_bangs",
];

const FACIAL_FEATURES: FacialFeature[] = [
  "none",
  "beard",
  "goatee",
  "mustache",
  "freckles",
  "blush",
];

const DEV_OUTFIT_PALETTES: OutfitPalette[] = [
  { top: "#0284c7", shade: "#0369a1", shirt: "#f8fafc", pants: "#1e293b", shoe: "#e2e8f0" }, // Cobalt
  { top: "#059669", shade: "#047857", shirt: "#fef3c7", pants: "#1f2937", shoe: "#f1f5f9" }, // Emerald
  { top: "#d97706", shade: "#b45309", shirt: "#1e293b", pants: "#27272a", shoe: "#fef3c7" }, // Forge Amber
  { top: "#7c3aed", shade: "#5b21b6", shirt: "#f8fafc", pants: "#1e1b4b", shoe: "#e9d5ff" }, // Violet
  { top: "#e11d48", shade: "#9f1239", shirt: "#fff1f2", pants: "#18181b", shoe: "#ffe4e6" }, // Crimson
  { top: "#0d9488", shade: "#115e59", shirt: "#ecfeff", pants: "#1e293b", shoe: "#ccfbf1" }, // Teal
  { top: "#4f46e5", shade: "#3730a3", shirt: "#e0e7ff", pants: "#0f172a", shoe: "#c7d2fe" }, // Royal Indigo
  { top: "#c2410c", shade: "#9a3412", shirt: "#ffedd5", pants: "#292524", shoe: "#fed7aa" }, // Terracotta
  { top: "#65a30d", shade: "#4d7c0f", shirt: "#f7fee7", pants: "#1c1917", shoe: "#d9f99d" }, // Olive Moss
  { top: "#c026d3", shade: "#86198f", shirt: "#fae8ff", pants: "#18181b", shoe: "#f5d0fe" }, // Berry Magenta
  { top: "#475569", shade: "#334155", shirt: "#bae6fd", pants: "#0f172a", shoe: "#e2e8f0" }, // Slate Denim
  { top: "#ca8a04", shade: "#a16207", shirt: "#fef9c3", pants: "#1f2937", shoe: "#fde68a" }, // Golden Ochre
];

const CREATIVE_OUTFIT_PALETTES: OutfitPalette[] = [
  { top: "#db2777", shade: "#9d174d", shirt: "#fdf2f8", pants: "#1f2937", shoe: "#fce7f3" }, // Hot Pink
  { top: "#ea580c", shade: "#9a3412", shirt: "#fff7ed", pants: "#27272a", shoe: "#ffedd5" }, // Tangerine
  { top: "#8b5cf6", shade: "#6d28d9", shirt: "#f5f3ff", pants: "#1e293b", shoe: "#ede9fe" }, // Lavender
  { top: "#0891b2", shade: "#155e75", shirt: "#ecfeff", pants: "#18181b", shoe: "#cffafe" }, // Cerulean
  { top: "#f43f5e", shade: "#be123c", shirt: "#fff1f2", pants: "#1e293b", shoe: "#fecdd3" }, // Coral
  { top: "#10b981", shade: "#047857", shirt: "#ecfdf5", pants: "#18181b", shoe: "#a7f3d0" }, // Mint Jade
  { top: "#eab308", shade: "#a16207", shirt: "#1e293b", pants: "#27272a", shoe: "#fef08a" }, // Marigold
  { top: "#2563eb", shade: "#1d4ed8", shirt: "#eff6ff", pants: "#0f172a", shoe: "#bfdbfe" }, // Periwinkle
];

const ARCHITECT_OUTFIT_PALETTES: OutfitPalette[] = [
  { top: "#312e81", shade: "#1e1b4b", shirt: "#6366f1", pants: "#18181b", shoe: "#e2e8f0" },
  { top: "#3f3f46", shade: "#27272a", shirt: "#d97706", pants: "#18181b", shoe: "#e2e8f0" },
  { top: "#1e3a5f", shade: "#172554", shirt: "#38bdf8", pants: "#0f172a", shoe: "#e0f2fe" },
  { top: "#3b1d5a", shade: "#2e1065", shirt: "#c084fc", pants: "#18181b", shoe: "#f3e8ff" },
  { top: "#1f3a33", shade: "#064e3b", shirt: "#34d399", pants: "#0f172a", shoe: "#d1fae5" },
];

const QA_SHIRT_COLORS = ["#0891b2", "#0d9488", "#0284c7", "#10b981", "#6366f1", "#d97706"];

const EXECUTIVE_SHIRT_COLORS = ["#f8fafc", "#fef3c7", "#e0f2fe", "#fce7f3"];

const SECURITY_OUTFIT_PALETTES: OutfitPalette[] = [
  { top: "#334155", shade: "#1e293b", shirt: "#991b1b", pants: "#0f172a", shoe: "#f43f5e" },
  { top: "#292524", shade: "#1c1917", shirt: "#b91c1c", pants: "#09090b", shoe: "#fb7185" },
  { top: "#1e293b", shade: "#0f172a", shirt: "#b45309", pants: "#020617", shoe: "#fbbf24" },
  { top: "#3b2338", shade: "#271425", shirt: "#be123c", pants: "#0f172a", shoe: "#f43f5e" },
];

const INFRA_OUTFIT_PALETTES: OutfitPalette[] = [
  { top: "#374151", shade: "#1f2937", shirt: "#f59e0b", pants: "#111827", shoe: "#fbbf24" },
  { top: "#2f3e46", shade: "#1b262c", shirt: "#84cc16", pants: "#0f172a", shoe: "#bef264" },
  { top: "#44403c", shade: "#292524", shirt: "#f97316", pants: "#1c1917", shoe: "#fdba74" },
  { top: "#263850", shade: "#172554", shirt: "#eab308", pants: "#0f172a", shoe: "#fde047" },
];

const DEV_OUTFIT_STYLES: OutfitStyle[] = [
  "developer",
  "jacket_open",
  "striped_sweater",
  "collar_shirt",
];

const CREATIVE_OUTFIT_STYLES: OutfitStyle[] = [
  "creative",
  "striped_sweater",
  "jacket_open",
  "collar_shirt",
];

const ROLE_ACCESSORY_POOLS: Record<RoleBucket, AccessoryStyle[]> = {
  director: ["crown"],
  security: ["visor", "sunglasses", "headset", "glasses", "cap", "headphones"],
  qa: ["round_glasses", "glasses", "headset", "headband", "headphones", "beret", "none"],
  infra: ["headset", "beanie", "cap", "sunglasses", "headphones", "visor"],
  architect: ["round_glasses", "scarf", "glasses", "beret", "sunglasses", "none"],
  creative: [
    "beret",
    "scarf",
    "round_glasses",
    "headband",
    "headphones",
    "beanie",
    "sunglasses",
    "glasses",
    "none",
  ],
  developer: [
    "headset",
    "headphones",
    "glasses",
    "round_glasses",
    "beanie",
    "cap",
    "sunglasses",
    "visor",
    "headband",
    "scarf",
    "beret",
    "none",
  ],
};

const ALL_NON_CROWN_ACCESSORIES: AccessoryStyle[] = [
  "glasses",
  "round_glasses",
  "sunglasses",
  "headset",
  "headphones",
  "beanie",
  "cap",
  "beret",
  "visor",
  "scarf",
  "headband",
  "none",
];

const HAT_ACCESSORIES = new Set<AccessoryStyle>(["beanie", "cap", "beret"]);
const HAT_INCOMPATIBLE_HAIR = new Set<HairStyle>(["bun", "twin_buns", "mohawk", "bald_shine"]);

function isAccessoryCompatibleWithHair(accessory: AccessoryStyle, hairStyle: HairStyle): boolean {
  if (HAT_ACCESSORIES.has(accessory) && HAT_INCOMPATIBLE_HAIR.has(hairStyle)) {
    return false;
  }
  return true;
}

function resolveRoleBucket(roleName?: string | null): RoleBucket {
  const roleKey = (roleName || "worker").trim().toLowerCase();
  if (["director", "orchestrator", "pm", "lead", "manager"].includes(roleKey)) {
    return "director";
  }
  if (
    roleKey.includes("security") ||
    roleKey.includes("seguridad") ||
    roleKey.includes("auditor") ||
    roleKey === "sec"
  ) {
    return "security";
  }
  if (roleKey === "qa" || roleKey === "qa-docs" || roleKey.includes("test") || roleKey === "release") {
    return "qa";
  }
  if (
    roleKey.includes("infra") ||
    roleKey.includes("devops") ||
    roleKey.includes("setup") ||
    roleKey.includes("bootstrap") ||
    roleKey.includes("docker") ||
    roleKey === "ops"
  ) {
    return "infra";
  }
  if (roleKey === "architect" || roleKey === "arquitecto") {
    return "architect";
  }
  if (roleKey === "frontend" || roleKey === "designer" || roleKey === "ui" || roleKey === "ux") {
    return "creative";
  }
  return "developer";
}

function getPalettePoolForBucket(bucket: RoleBucket): OutfitPalette[] {
  switch (bucket) {
    case "security":
      return [...SECURITY_OUTFIT_PALETTES, ...DEV_OUTFIT_PALETTES];
    case "infra":
      return [...INFRA_OUTFIT_PALETTES, ...DEV_OUTFIT_PALETTES];
    case "architect":
      return [...ARCHITECT_OUTFIT_PALETTES, ...DEV_OUTFIT_PALETTES];
    case "creative":
      return [...CREATIVE_OUTFIT_PALETTES, ...DEV_OUTFIT_PALETTES];
    case "developer":
    default:
      return [...DEV_OUTFIT_PALETTES, ...CREATIVE_OUTFIT_PALETTES];
  }
}

/**
 * Generates a distinctive, deterministic 16-bit character appearance per agent:
 * - Role determines signature outfit silhouette (Executive suit, Architect turtleneck,
 *   QA lab coat, Security SOC tactical jacket, Infra vest, Creative cardigan/knits,
 *   or Dev hoodie / open jacket / striped sweater / collared shirt).
 * - Run/model seed diversifies hair style (12), hair color (10), skin tone (6),
 *   facial features (6), palettes, and accessories (13) so two runs on the same
 *   provider (or even same role) never look like clones.
 * - Provider theme accent is preserved in the lapel badge & screen/nameplate glow.
 */
export function getAgentAppearance(opts: {
  id?: string | null;
  roleName?: string | null;
  provider?: string | null;
  model?: string | null;
}): AgentAppearance {
  const theme = getProviderTheme(opts.provider);
  const roleKey = (opts.roleName || "worker").trim().toLowerCase();
  const bucket = resolveRoleBucket(opts.roleName);
  const seedKey = `${opts.id || ""}|${roleKey}|${(opts.model || "").trim().toLowerCase()}|${theme.id}`;
  const h1 = stableHash(seedKey);
  const h2 = stableHash(`${seedKey}:face`);
  const h3 = stableHash(`${seedKey}:acc`);
  const h4 = stableHash(`${seedKey}:feat`);

  const skin = SKIN_TONES[h2 % SKIN_TONES.length];
  const hairPal = HAIR_PALETTES[(h1 >>> 3) % HAIR_PALETTES.length];
  const hairStyle = HAIR_STYLES[(h1 >>> 7) % HAIR_STYLES.length];
  const facialFeature = FACIAL_FEATURES[h4 % FACIAL_FEATURES.length];

  if (bucket === "director") {
    return {
      outfit: "executive",
      topColor: "#27272a",
      topShade: "#18181b",
      shirtColor: EXECUTIVE_SHIRT_COLORS[0],
      pantsColor: "#18181b",
      shoeColor: "#d97706",
      hairStyle: "sidepart",
      hairColor: "#27272a",
      hairHighlight: "#52525b",
      skin: "#fde0b8",
      facialFeature: "none",
      accessory: "crown",
      badgeAccent: "#f59e0b",
    };
  }

  if (bucket === "security") {
    const secHair = HAIR_STYLES[(h1 + 1) % HAIR_STYLES.length];
    const secPal = SECURITY_OUTFIT_PALETTES[h1 % SECURITY_OUTFIT_PALETTES.length];
    const compatAcc = ROLE_ACCESSORY_POOLS.security.filter((acc) =>
      isAccessoryCompatibleWithHair(acc, secHair),
    );
    return {
      outfit: "security_soc",
      topColor: secPal.top,
      topShade: secPal.shade,
      shirtColor: secPal.shirt,
      pantsColor: secPal.pants,
      shoeColor: secPal.shoe,
      hairStyle: secHair,
      hairColor: hairPal.base,
      hairHighlight: hairPal.hi,
      skin,
      facialFeature,
      accessory: compatAcc[h3 % compatAcc.length] ?? "visor",
      badgeAccent: theme.accent,
    };
  }

  if (bucket === "qa") {
    const compatAcc = ROLE_ACCESSORY_POOLS.qa.filter((acc) =>
      isAccessoryCompatibleWithHair(acc, hairStyle),
    );
    return {
      outfit: "qa_lab",
      topColor: "#e2e8f0",
      topShade: "#cbd5e1",
      shirtColor: QA_SHIRT_COLORS[h1 % QA_SHIRT_COLORS.length],
      pantsColor: "#1e293b",
      shoeColor: "#22d3ee",
      hairStyle,
      hairColor: hairPal.base,
      hairHighlight: hairPal.hi,
      skin,
      facialFeature,
      accessory: compatAcc[h3 % compatAcc.length] ?? "round_glasses",
      badgeAccent: theme.accent,
    };
  }

  if (bucket === "infra") {
    const infraPal = INFRA_OUTFIT_PALETTES[h1 % INFRA_OUTFIT_PALETTES.length];
    const compatAcc = ROLE_ACCESSORY_POOLS.infra.filter((acc) =>
      isAccessoryCompatibleWithHair(acc, hairStyle),
    );
    return {
      outfit: "infra_vest",
      topColor: infraPal.top,
      topShade: infraPal.shade,
      shirtColor: infraPal.shirt,
      pantsColor: infraPal.pants,
      shoeColor: infraPal.shoe,
      hairStyle,
      hairColor: hairPal.base,
      hairHighlight: hairPal.hi,
      skin,
      facialFeature,
      accessory: compatAcc[h3 % compatAcc.length] ?? "headset",
      badgeAccent: theme.accent,
    };
  }

  if (bucket === "architect") {
    const pick = ARCHITECT_OUTFIT_PALETTES[h1 % ARCHITECT_OUTFIT_PALETTES.length];
    const compatAcc = ROLE_ACCESSORY_POOLS.architect.filter((acc) =>
      isAccessoryCompatibleWithHair(acc, hairStyle),
    );
    return {
      outfit: "architect",
      topColor: pick.top,
      topShade: pick.shade,
      shirtColor: pick.shirt,
      pantsColor: pick.pants,
      shoeColor: pick.shoe,
      hairStyle,
      hairColor: hairPal.base,
      hairHighlight: hairPal.hi,
      skin,
      facialFeature,
      accessory: compatAcc[h3 % compatAcc.length] ?? "round_glasses",
      badgeAccent: theme.accent,
    };
  }

  if (bucket === "creative") {
    const pal = CREATIVE_OUTFIT_PALETTES[h1 % CREATIVE_OUTFIT_PALETTES.length];
    const outfit = CREATIVE_OUTFIT_STYLES[(h2 >>> 4) % CREATIVE_OUTFIT_STYLES.length];
    const compatAcc = ROLE_ACCESSORY_POOLS.creative.filter((acc) =>
      isAccessoryCompatibleWithHair(acc, hairStyle),
    );
    return {
      outfit,
      topColor: pal.top,
      topShade: pal.shade,
      shirtColor: pal.shirt,
      pantsColor: pal.pants,
      shoeColor: pal.shoe,
      hairStyle,
      hairColor: hairPal.base,
      hairHighlight: hairPal.hi,
      skin,
      facialFeature,
      accessory: compatAcc[h3 % compatAcc.length] ?? "beret",
      badgeAccent: theme.accent,
    };
  }

  // Developer / Backend / Fullstack / Reviewer / Worker
  const devPal = DEV_OUTFIT_PALETTES[h1 % DEV_OUTFIT_PALETTES.length];
  const devOutfit = DEV_OUTFIT_STYLES[(h2 >>> 4) % DEV_OUTFIT_STYLES.length];
  const compatAcc = ROLE_ACCESSORY_POOLS.developer.filter((acc) =>
    isAccessoryCompatibleWithHair(acc, hairStyle),
  );
  return {
    outfit: devOutfit,
    topColor: devPal.top,
    topShade: devPal.shade,
    shirtColor: devPal.shirt,
    pantsColor: devPal.pants,
    shoeColor: devPal.shoe,
    hairStyle,
    hairColor: hairPal.base,
    hairHighlight: hairPal.hi,
    skin,
    facialFeature,
    accessory: compatAcc[h3 % compatAcc.length] ?? "headset",
    badgeAccent: theme.accent,
  };
}

/**
 * Deterministically assigns collision-free appearances across all characters currently
 * visible in the office scene (up to 12 simultaneous actors):
 * - Preserves role archetypes (Director always keeps `executive` + `crown`, QA keeps
 *   `qa_lab`, Security keeps `security_soc`, Architect keeps `architect`, Infra keeps `infra_vest`).
 * - Canonically orders directors first then by `id`, so characters never flicker or change
 *   clothes when reordering or walking between rooms.
 * - Eliminates collisions in `hairStyle`, `topColor` (or `shirtColor` for fixed uniforms),
 *   non-`"none"` `accessory`, `hairColor`, and diversifies `facialFeature` & dev silhouettes.
 */
export function assignDistinctAppearances(
  items: Array<{
    id: string;
    roleName?: string | null;
    provider?: string | null;
    model?: string | null;
  }>,
): Record<string, AgentAppearance> {
  const result: Record<string, AgentAppearance> = {};
  if (items.length === 0) return result;

  // Canonical order: directors first (so the Director claims executive/sidepart/crown cleanly),
  // then deterministic lexicographic order by id so walking/re-sorting never mutates looks.
  const ordered = [...items].sort((a, b) => {
    const aDir = resolveRoleBucket(a.roleName) === "director" ? 0 : 1;
    const bDir = resolveRoleBucket(b.roleName) === "director" ? 0 : 1;
    if (aDir !== bDir) return aDir - bDir;
    return a.id.localeCompare(b.id);
  });

  const usedHairStyles = new Set<HairStyle>();
  const usedHairColors = new Set<string>();
  const usedTopColors = new Set<string>();
  const usedUniformShirts = new Set<string>();
  const usedAccessories = new Set<AccessoryStyle>();
  const facialFeatureCounts = new Map<FacialFeature, number>();
  const bucketOutfitCounts = new Map<RoleBucket, Map<OutfitStyle, number>>();

  for (const item of ordered) {
    const bucket = resolveRoleBucket(item.roleName);
    const base = getAgentAppearance(item);
    const appearance: AgentAppearance = { ...base };
    const seed = stableHash(
      `${item.id}|${(item.roleName || "worker").trim().toLowerCase()}|${(item.model || "").trim().toLowerCase()}`,
    );

    // 1. Hair style anti-collision (12 distinct hairstyles -> 0 repeats for up to 12 characters)
    if (usedHairStyles.has(appearance.hairStyle)) {
      const start = (seed >>> 2) % HAIR_STYLES.length;
      for (let i = 0; i < HAIR_STYLES.length; i++) {
        const candidate = HAIR_STYLES[(start + i) % HAIR_STYLES.length];
        if (!usedHairStyles.has(candidate)) {
          appearance.hairStyle = candidate;
          break;
        }
      }
    }
    usedHairStyles.add(appearance.hairStyle);

    // 2. Hair color diversification (10 distinct palettes -> 0 repeats for up to 10+ characters)
    if (usedHairColors.has(appearance.hairColor)) {
      const start = (seed >>> 5) % HAIR_PALETTES.length;
      for (let i = 0; i < HAIR_PALETTES.length; i++) {
        const candidate = HAIR_PALETTES[(start + i) % HAIR_PALETTES.length];
        if (!usedHairColors.has(candidate.base)) {
          appearance.hairColor = candidate.base;
          appearance.hairHighlight = candidate.hi;
          break;
        }
      }
    }
    usedHairColors.add(appearance.hairColor);

    // 3. Outfit silhouette diversification for multi-silhouette roles (developer & creative)
    if (bucket === "developer" || bucket === "creative") {
      const stylePool = bucket === "creative" ? CREATIVE_OUTFIT_STYLES : DEV_OUTFIT_STYLES;
      let counts = bucketOutfitCounts.get(bucket);
      if (!counts) {
        counts = new Map<OutfitStyle, number>();
        bucketOutfitCounts.set(bucket, counts);
      }
      const currentCount = counts.get(appearance.outfit) ?? 0;
      const minCount = Math.min(...stylePool.map((s) => counts!.get(s) ?? 0));
      if (currentCount > minCount) {
        const start = (seed >>> 9) % stylePool.length;
        for (let i = 0; i < stylePool.length; i++) {
          const candidate = stylePool[(start + i) % stylePool.length];
          if ((counts.get(candidate) ?? 0) === minCount) {
            appearance.outfit = candidate;
            break;
          }
        }
      }
      counts.set(appearance.outfit, (counts.get(appearance.outfit) ?? 0) + 1);
    }

    // 4. Clothing color anti-collision:
    //    - Fixed-uniform roles (`executive`, `qa_lab`) keep their iconic coat/suit color and rotate `shirtColor`.
    //    - All other roles rotate palette so `topColor` never repeats on screen.
    if (appearance.outfit === "executive" || appearance.outfit === "qa_lab") {
      const shirtPool =
        appearance.outfit === "executive" ? EXECUTIVE_SHIRT_COLORS : QA_SHIRT_COLORS;
      const shirtKey = (c: string) => `${appearance.outfit}:${c}`;
      if (usedUniformShirts.has(shirtKey(appearance.shirtColor))) {
        const start = (seed >>> 4) % shirtPool.length;
        for (let i = 0; i < shirtPool.length; i++) {
          const candidate = shirtPool[(start + i) % shirtPool.length];
          if (!usedUniformShirts.has(shirtKey(candidate))) {
            appearance.shirtColor = candidate;
            break;
          }
        }
      }
      usedUniformShirts.add(shirtKey(appearance.shirtColor));
    } else {
      if (usedTopColors.has(appearance.topColor)) {
        const palettePool = getPalettePoolForBucket(bucket);
        const start = (seed >>> 6) % palettePool.length;
        for (let i = 0; i < palettePool.length; i++) {
          const pal = palettePool[(start + i) % palettePool.length];
          if (!usedTopColors.has(pal.top)) {
            appearance.topColor = pal.top;
            appearance.topShade = pal.shade;
            appearance.shirtColor = pal.shirt;
            appearance.pantsColor = pal.pants;
            appearance.shoeColor = pal.shoe;
            break;
          }
        }
      }
      usedTopColors.add(appearance.topColor);
    }

    // 5. Accessory anti-collision (Director always keeps `crown`; non-`"none"` accessories stay unique)
    if (bucket !== "director") {
      const needsNewAccessory =
        !isAccessoryCompatibleWithHair(appearance.accessory, appearance.hairStyle) ||
        (appearance.accessory !== "none" && usedAccessories.has(appearance.accessory));

      if (needsNewAccessory) {
        const rolePool = ROLE_ACCESSORY_POOLS[bucket];
        const mergedPool: AccessoryStyle[] = [];
        for (const acc of [...rolePool, ...ALL_NON_CROWN_ACCESSORIES]) {
          if (acc !== "none" && !mergedPool.includes(acc)) {
            mergedPool.push(acc);
          }
        }
        const compatNonNone = mergedPool.filter((acc) =>
          isAccessoryCompatibleWithHair(acc, appearance.hairStyle),
        );
        const start = (seed >>> 11) % Math.max(1, compatNonNone.length);
        let picked: AccessoryStyle | null = null;
        for (let i = 0; i < compatNonNone.length; i++) {
          const candidate = compatNonNone[(start + i) % compatNonNone.length];
          if (!usedAccessories.has(candidate)) {
            picked = candidate;
            break;
          }
        }
        appearance.accessory = picked ?? "none";
      }
      if (appearance.accessory !== "none") {
        usedAccessories.add(appearance.accessory);
      }
    } else {
      usedAccessories.add("crown");
    }

    // 6. Facial feature diversification (spread evenly across beard/goatee/mustache/freckles/blush/none)
    if (bucket !== "director") {
      const currentCount = facialFeatureCounts.get(appearance.facialFeature) ?? 0;
      const minCount = Math.min(...FACIAL_FEATURES.map((f) => facialFeatureCounts.get(f) ?? 0));
      if (currentCount > minCount) {
        const start = (seed >>> 13) % FACIAL_FEATURES.length;
        for (let i = 0; i < FACIAL_FEATURES.length; i++) {
          const candidate = FACIAL_FEATURES[(start + i) % FACIAL_FEATURES.length];
          if ((facialFeatureCounts.get(candidate) ?? 0) === minCount) {
            appearance.facialFeature = candidate;
            break;
          }
        }
      }
    }
    facialFeatureCounts.set(
      appearance.facialFeature,
      (facialFeatureCounts.get(appearance.facialFeature) ?? 0) + 1,
    );

    result[item.id] = appearance;
  }

  return result;
}

export function getProviderTheme(providerId: string | null | undefined): ProviderTheme {
  const key = (providerId || "agy").trim().toLowerCase();
  if (PROVIDER_THEMES[key]) return PROVIDER_THEMES[key];
  let hash = 0;
  for (let i = 0; i < key.length; i++) {
    hash = (hash * 31 + key.charCodeAt(i)) >>> 0;
  }
  const palette = CUSTOM_PROVIDER_PALETTES[hash % CUSTOM_PROVIDER_PALETTES.length];
  return {
    id: key,
    label: formatProviderShortLabel(key),
    badge: key.slice(0, 3).toUpperCase(),
    hair: "#1e293b",
    skin: "#fde0b8",
    ...palette,
  };
}

const SHORT_PROVIDER_LABELS: Record<string, string> = {
  agy: "Antigravity",
  codex: "Codex",
  claude: "Claude",
  opencode: "OpenCode",
  openrouter: "OpenRouter",
  lutheos: "Lutheos",
  openuncensored: "OpenUncensored",
};

export function formatProviderShortLabel(
  providerId: string | null | undefined,
  lang: Lang = "es",
): string {
  if (!providerId || !providerId.trim()) return lang === "en" ? "Unknown" : "Desconocido";
  const key = providerId.trim().toLowerCase();
  if (SHORT_PROVIDER_LABELS[key]) return SHORT_PROVIDER_LABELS[key];
  return key
    .split(/[-_\s]+/)
    .map((p) => (p ? p[0].toUpperCase() + p.slice(1) : p))
    .join(" ");
}

const ROLE_LABELS_ES: Record<string, string> = {
  director: "Director",
  architect: "Arquitecto",
  infra: "Infra / DevOps",
  devops: "Infra / DevOps",
  setup: "Infra / Setup",
  bootstrap: "Infra / Setup",
  docker: "Infra / Docker",
  ops: "Infra / Ops",
  frontend: "Frontend",
  backend: "Backend",
  qa: "QA",
  "qa-docs": "QA & Docs",
  tester: "QA & Tests",
  release: "Releases",
  reviewer: "Reviewer",
  docs: "Docs",
  security: "Seguridad",
  auditor: "Auditor Sec",
  worker: "Worker",
};

const ROLE_LABELS_EN: Record<string, string> = {
  ...ROLE_LABELS_ES,
  architect: "Architect",
  security: "Security",
  auditor: "Sec Auditor",
};

const MODEL_LABELS: Record<string, string> = {
  "gpt-6.3-astra": "GPT-6.3 Astra",
  "gpt-6.2-sol": "GPT-6.2 Sol",
  "gpt-6-luna": "GPT-6 Luna",
  "gpt-5.6-sol-pro": "GPT-5.6 Sol Pro",
  carbon: "Gemini 4 Carbon",
  "gemini-4-carbon": "Gemini 4 Carbon",
  "gemini-4-carbon-high": "Gemini 4 Carbon (High)",
  "gemini-4-carbon-medium": "Gemini 4 Carbon (Med)",
  "gemini-4-carbon-low": "Gemini 4 Carbon (Low)",
  neon: "Gemini 4 Neon",
  "gemini-4-neon": "Gemini 4 Neon",
  "gemini-4-neon-xhigh": "Gemini 4 Neon (XHigh)",
  "gemini-4-neon-high": "Gemini 4 Neon (High)",
  "gemini-4-neon-medium": "Gemini 4 Neon (Med)",
  "gemini-4-neon-low": "Gemini 4 Neon (Low)",
  hydrogen: "Gemini 4 Hydrogen",
  "gemini-4-hydrogen": "Gemini 4 Hydrogen",
  "gemini-4-hydrogen-xhigh": "Gemini 4 Hydrogen (XHigh)",
  "gemini-4-hydrogen-high": "Gemini 4 Hydrogen (High)",
  "gemini-4-hydrogen-medium": "Gemini 4 Hydrogen (Med)",
  "gemini-4-hydrogen-low": "Gemini 4 Hydrogen (Low)",
  orchestrator: "Gemini Orchestrator",
  "gemini-pro-orchestrator-neon": "Orchestrator (Neon)",
  "gemini-pro-orchestrator": "Orchestrator (Carbon)",
  "gemini-pro-orchestrator-argon": "Orchestrator (Argon)",
  opus: "Claude Opus 5.5",
  "claude-opus-5.5": "Claude Opus 5.5",
  "claude-opus-5-5-high": "Claude Opus 5.5 (High)",
  "claude-opus-5-5-medium": "Claude Opus 5.5 (Med)",
  "claude-opus-5-5-low": "Claude Opus 5.5 (Low)",
  sonnet: "Claude Sonnet 5.5",
  "claude-sonnet-5.5": "Claude Sonnet 5.5",
  "claude-sonnet-5-5-high": "Claude Sonnet 5.5 (High)",
  "claude-sonnet-5-5-medium": "Claude Sonnet 5.5 (Med)",
  "claude-sonnet-5-5-low": "Claude Sonnet 5.5 (Low)",
  haiku: "Claude Haiku 5.5",
  "claude-haiku-5.5": "Claude Haiku 5.5",
  "deepseek/deepseek-v4.1-flash-1214": "DeepSeek V4.1 Flash 1214",
  "deepseek/deepseek-chat": "DeepSeek Chat",
  "deepseek/deepseek-r1": "DeepSeek R1",
  "qwen/qwen3-coder": "Qwen3 Coder",
  "z-ai/glm-4.5": "GLM-4.5",
  "deepseek-v4.1-flash-abliterated": "DeepSeek V4.1 Flash 1214 Abliterated",
  "deepseek-v4.1-flash": "DeepSeek V4.1 Flash 1214",
  "qwen4-35b-abliterated": "Qwen4 35B Abliterated",
  "glm-5.3-flash-abliterated": "GLM-5.3 Flash Abliterated",
  "glm-5.3-flash": "GLM-5.3 Flash",
  "glm-5.3-abliterated": "GLM-5.3 Abliterated",
  "kimi-k3.1-pro-abliterated": "Kimi K3.1 Pro Abliterated",
  "deepseek-v4.1-flash-1214-uncensored": "DeepSeek V4.1 Flash 1214 Uncensored",
  "deepseek-v4.1-flash-1214-uncensored-thinking": "DeepSeek V4.1 Flash 1214 Uncensored (Think)",
  "deepseek-v4.1-flash-1017-uncensored": "DeepSeek V4.1 Flash 1017 Uncensored",
  "deepseek-v4.1-flash-1017-uncensored-thinking": "DeepSeek V4.1 Flash 1017 Uncensored (Think)",
  "abliterated-large-flash": "Abliterated Large Flash",
  "abliterated-large-v2": "Abliterated Large V2 (GLM-5.3)",
  "glm-5.3-uncensored": "GLM-5.3 Uncensored",
  "kimi-k3.1-pro-uncensored": "Kimi K3.1 Pro Uncensored",
  "qwen4-35b-a3b-uncensored": "Qwen4 35B Uncensored",
  "gemma-4-uncensored": "Gemma 4 Uncensored",
};

export function formatRoleName(raw: string | null | undefined, lang: Lang = "es"): string {
  if (!raw || !raw.trim()) return "Worker";
  const key = raw.trim().toLowerCase();
  const labels = lang === "en" ? ROLE_LABELS_EN : ROLE_LABELS_ES;
  if (labels[key]) return labels[key];
  return raw
    .trim()
    .split(/[-_\s]+/)
    .map((part) => (part.length <= 2 ? part.toUpperCase() : part[0].toUpperCase() + part.slice(1)))
    .join(" ");
}

export function formatModelName(model: string | null | undefined, provider?: string): string {
  const cleaned = (model || "").trim();
  if (!cleaned) {
    return provider ? getProviderTheme(provider).label : "Default";
  }
  const low = cleaned.toLowerCase();
  if (MODEL_LABELS[low]) return MODEL_LABELS[low];
  return cleaned
    .replace(/^[^/]+\//, "")
    .split(/[-_\s]+/)
    .map((token) => {
      const upper = token.toUpperCase();
      if (["GPT", "GLM", "API", "AI", "UI", "QA", "PRO", "R1"].includes(upper)) return upper;
      if (/^gpt/i.test(token)) return token.replace(/^gpt/i, "GPT");
      return token ? token[0].toUpperCase() + token.slice(1) : token;
    })
    .join(" ");
}

export function formatDurationMs(rawMs: number): string {
  const ms = Math.max(0, Number.isFinite(rawMs) ? rawMs : 0);
  if (ms < 1000) return `${(ms / 1000).toFixed(1)}s`;
  const totalSec = ms / 1000;
  if (totalSec < 60) return `${totalSec.toFixed(1)}s`;
  const totalMin = Math.floor(totalSec / 60);
  const remSec = Math.floor(totalSec % 60);
  if (totalMin < 60) return `${totalMin}m ${remSec}s`;
  const hours = Math.floor(totalMin / 60);
  const remMin = totalMin % 60;
  return `${hours}h ${remMin}m`;
}

export function getRunOutcome(run: Pick<RunRecord, "status" | "error_message" | "summary">, cause = "") {
  const failed = run.status === "failed" || run.status === "killed";
  const failure = run.error_message?.trim() || (failed ? cause.trim() : "");
  const response = run.summary?.trim() === failure ? "" : run.summary;
  return { failure, response };
}

const relativeTime = {
  es: new Intl.RelativeTimeFormat("es", { numeric: "auto" }),
  en: new Intl.RelativeTimeFormat("en", { numeric: "auto" }),
};

export function formatLastActivity(iso: string | undefined, lang: Lang, nowMs: number): string | null {
  const timestamp = iso ? Date.parse(iso) : NaN;
  if (!Number.isFinite(timestamp)) return null;
  const seconds = Math.max(0, Math.floor((nowMs - timestamp) / 1000));
  const fmt = relativeTime[lang];
  if (seconds < 60) return fmt.format(-Math.floor(seconds / 10) * 10, "second");
  if (seconds < 3600) return fmt.format(-Math.floor(seconds / 60), "minute");
  return fmt.format(-Math.floor(seconds / 3600), "hour");
}

export function formatRunDuration(
  run: Pick<RunRecord, "status" | "duration_ms" | "started_at" | "finished_at" | "execution_started_at">,
  nowMs: number = Date.now(),
): string {
  let ms = typeof run.duration_ms === "number" && run.duration_ms > 0 ? run.duration_ms : 0;
  if (ms === 0 && (run.execution_started_at || run.started_at)) {
    const startIso =
      run.status === "running" && run.execution_started_at ? run.execution_started_at : run.started_at;
    const startMs = Date.parse(startIso);
    if (Number.isFinite(startMs)) {
      const endMs =
        run.status === "running" || run.status === "queued" || run.status === "starting"
          ? nowMs
          : run.finished_at
            ? Date.parse(run.finished_at)
            : NaN;
      if (Number.isFinite(endMs)) {
        ms = Math.max(0, endMs - startMs);
      }
    }
  }
  return formatDurationMs(ms);
}

export function computeCacheHitPct(inputTokens: number, cachedTokens: number): number {
  const input = Math.max(0, Number(inputTokens) || 0);
  const cached = Math.max(0, Number(cachedTokens) || 0);
  if (cached <= 0) return 0;
  // Normalized runs store total input (uncached + cached) in `input_tokens`;
  // legacy runs from agy/claude/opencode stored uncached-only `input_tokens` (cached > input).
  const denom = cached > input ? input + cached : input;
  if (denom <= 0) return 0;
  return Math.min(100, Math.round((cached / denom) * 100));
}

export function formatApiCost(run: Pick<RunRecord, "cost_source" | "cost_usd">, lang: Lang): string {
  const price = `$${run.cost_usd.toFixed(4)}`;
  if (run.cost_source === "reported") return `${price} ${lang === "en" ? "reported" : "comunicado"}`;
  if (run.cost_source === "estimated_api") return `${price} ${lang === "en" ? "estimated" : "estimado"}`;
  return lang === "en" ? "Price unknown" : "Sin tarifa";
}

export function formatUsageSummaryLine(
  run: Pick<
    RunRecord,
    "billing_type" | "input_tokens" | "output_tokens" | "cached_tokens" | "cost_usd" | "estimated_equivalent_usd" | "cost_source"
  >,
  lang: Lang = "es",
): string {
  const totalTok = run.input_tokens + run.output_tokens;
  const tokLabel = totalTok >= 1000 ? `${(totalTok / 1000).toFixed(1)}k tok` : `${totalTok} tok`;
  const pct = computeCacheHitPct(run.input_tokens, run.cached_tokens);
  const cacheWord = lang === "en" ? "cache" : "caché";
  const cachePct = pct > 0 ? ` · ${pct}% ${cacheWord}` : "";
  if (run.billing_type === "api") {
    return `API ${formatApiCost(run, lang)} · ${tokLabel}`;
  }
  const subWord = lang === "en" ? "Subscription" : "Suscripción";
  return `${subWord} · ${tokLabel}${cachePct} (~$${run.estimated_equivalent_usd.toFixed(3)} eq.)`;
}

export function formatAgreementKey(
  key: string,
  lang: Lang = "es",
): {
  label: string;
  hint: string;
  plainSummary?: string;
} {
  const map: Record<string, { label: string; hint: string; plainSummary: string }> =
    lang === "en"
      ? {
          api_contract: {
            label: "Data format between UI and server",
            hint: "Ensures frontend and backend use the exact same field names with zero integration mismatches.",
            plainSummary:
              "Shared contract agreed between frontend and backend covering endpoints and JSON payloads.",
          },
          git_strategy: {
            label: "Where each agent writes code",
            hint: "Prevents two agents from overwriting each other's work or breaking the stable main branch.",
            plainSummary:
              "Each agent works in its own isolated sub-branch and only merges after passing tests, never editing main directly.",
          },
          db_schema: {
            label: "How data is stored",
            hint: "Common database table structure agreed before multiple agents modify the app.",
            plainSummary: "Shared database schema so every module stores and queries data consistently.",
          },
        }
      : {
          api_contract: {
            label: "Formato de datos entre pantalla y servidor",
            hint: "Así el diseñador y el programador usan exactamente los mismos nombres y no hay fallos al conectar.",
            plainSummary:
              "Contrato acordado entre frontend y backend sobre las rutas y campos JSON compartidos.",
          },
          git_strategy: {
            label: "Dónde guarda cada agente su código",
            hint: "Evita que dos agentes se pisen el trabajo o rompan la versión estable principal.",
            plainSummary:
              "Cada agente trabaja en su propia sub-rama aislada y solo se integra tras pasar tests, sin tocar main.",
          },
          db_schema: {
            label: "Cómo se guardan los datos",
            hint: "Estructura común de las tablas antes de que varios agentes editen la app.",
            plainSummary: "Estructura compartida de base de datos para que todos los módulos guarden los datos igual.",
          },
        };
  return (
    map[key] || {
      label: key.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase()),
      hint:
        lang === "en"
          ? "Shared technical agreement between agents in this office to stay coordinated."
          : "Acuerdo compartido entre los agentes de esta oficina para trabajar coordinados.",
    }
  );
}

/** Translate technical post-mortem lessons into clear, non-technical summaries in ES or EN. */
export function explainLessonPlain(
  lesson: LessonRecord,
  lang: Lang = "es",
): {
  whatHappened: string;
  howItPrevents: string;
} {
  if (lesson.plain_problem && lesson.plain_prevention && lang === "es") {
    return {
      whatHappened: lesson.plain_problem,
      howItPrevents: lesson.plain_prevention,
    };
  }

  const raw = `${lesson.title} ${lesson.root_cause} ${lesson.rule_snippet}`.toLowerCase();
  if (raw.includes("timeout") || raw.includes("supersedes") || raw.includes("fixture")) {
    return lang === "en"
      ? {
          whatHappened:
            "A heavy reasoning model exceeded its timeout while scanning repetitive fixture files.",
          howItPrevents:
            "When active, future agents route mechanical tasks to faster models and automatically link retries with --supersedes.",
        }
      : {
          whatHappened:
            "Un modelo pesado agotó el tiempo de espera analizando ficheros de test repetitivos.",
          howItPrevents:
            "Al activar esta lección, los próximos agentes usarán modelos rápidos para tareas mecánicas y enlazarán reintentos automáticamente.",
        };
  }
  if (raw.includes("readonly") || raw.includes("shell") || raw.includes("headless")) {
    return lang === "en"
      ? {
          whatHappened:
            "A read-only headless audit tried to invoke a terminal command and was automatically blocked for safety.",
          howItPrevents:
            "The runner automatically injects a strict read-only no-shell guardrail to prevent instant permission failures.",
        }
      : {
          whatHappened:
            "Una auditoría en modo solo lectura intentó abrir terminal y fue bloqueada por seguridad.",
          howItPrevents:
            "El runner inyecta automáticamente una advertencia estricta de solo lectura para evitar fallos en segundos.",
        };
  }
  if (raw.includes("unique") || raw.includes("integrityerror") || raw.includes("idempotency")) {
    return lang === "en"
      ? {
          whatHappened:
            "When the same request ran twice, the system attempted to insert a duplicate record instead of reusing the existing one.",
          howItPrevents:
            "Agents will now verify whether the record already exists before creating it, preventing crashes and duplicates.",
        }
      : {
          whatHappened:
            "Al repetirse una misma petición dos veces, el sistema intentó guardar un registro duplicado y dio un error en lugar de reutilizar el ya existente.",
          howItPrevents:
            "A partir de ahora los agentes comprobarán primero si el registro ya existe antes de crearlo, evitando fallos o duplicados.",
        };
  }
  if (raw.includes("typeerror") || raw.includes("undefined") || raw.includes("null")) {
    return lang === "en"
      ? {
          whatHappened:
            "The app tried to read a value that had not loaded yet or was empty, causing an unexpected runtime error.",
          howItPrevents:
            "Agents will always guard and validate values before using or rendering them on screen.",
        }
      : {
          whatHappened:
            "La app intentó leer un dato que todavía no había llegado o estaba vacío, provocando un fallo inesperado.",
          howItPrevents:
            "Los agentes validarán siempre que los datos existan antes de usarlos o mostrarlos en pantalla.",
        };
  }
  if (raw.includes("manually stopped") || raw.includes("detenida manualmente") || raw.includes("killed")) {
    return lang === "en"
      ? {
          whatHappened:
            "You manually stopped this agent to review its work because it was not heading in the right direction.",
          howItPrevents:
            "This guidance is preserved so the next agent reviews context before making edits.",
        }
      : {
          whatHappened:
            "Detuviste manualmente a este agente para revisar su trabajo porque no estaba avanzando como querías.",
          howItPrevents:
            "Queda guardada esta instrucción para que el próximo agente revise el contexto antes de hacer cambios.",
        };
  }
  if (raw.includes("401") || raw.includes("403") || raw.includes("auth") || raw.includes("api key")) {
    return lang === "en"
      ? {
          whatHappened:
            "Authentication or access to an external service failed (missing credentials or insufficient permissions).",
          howItPrevents:
            "Agents will verify required keys and permissions before launching dependent tasks.",
        }
      : {
          whatHappened:
            "Falló el acceso o la autenticación con un servicio externo (credenciales faltantes o sin permiso).",
          howItPrevents:
            "Los agentes verificarán primero que las claves y permisos estén configurados antes de lanzar la tarea.",
        };
  }

  return lang === "en"
    ? {
        whatHappened: `A technical error occurred during a task (${lesson.title}), preventing first-pass completion.`,
        howItPrevents:
          "Activating this lesson injects a warning into future agents automatically so the same issue does not repeat.",
      }
    : {
        whatHappened: `Durante una tarea surgió un error técnico (${lesson.title}) que impidió completarla a la primera.`,
        howItPrevents:
          "Si activas esta lección, los próximos agentes leerán automáticamente esta advertencia antes de trabajar para no repetir el mismo fallo.",
      };
}

export function explainLessonInPlainSpanish(
  lesson: LessonRecord,
  lang: Lang = "es",
): {
  whatHappened: string;
  howItPrevents: string;
} {
  return explainLessonPlain(lesson, lang);
}

export interface HrRoleTemplate {
  role: string;
  label: string;
  description: string;
  recommendedProvider: string;
  isolation: "worktree" | "readonly";
  sampleTask: string;
}

export const HR_ROLE_TEMPLATES: HrRoleTemplate[] = [
  {
    role: "backend",
    label: "Desarrollador Backend",
    description: "APIs, base de datos, lógica de negocio y tests en rama aislada.",
    recommendedProvider: "agy",
    isolation: "worktree",
    sampleTask: "Implementar endpoints y tests unitarios del módulo backend",
  },
  {
    role: "frontend",
    label: "Desarrollador Frontend & UI",
    description: "Componentes visuales, formularios y experiencia de usuario cuidada.",
    recommendedProvider: "agy",
    isolation: "worktree",
    sampleTask: "Construir la interfaz y conectar los estados con el backend",
  },
  {
    role: "reviewer",
    label: "Auditor de Seguridad / QA",
    description: "Revisión cruzada en modo solo lectura buscando bugs y vulnerabilidades.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Auditar seguridad, edge cases y calidad del código antes de mergear",
  },
  {
    role: "qa",
    label: "Especialista Tests & Datos",
    description: "Tests automáticos, fixtures y tareas mecánicas en rama aislada.",
    recommendedProvider: "opencode",
    isolation: "worktree",
    sampleTask: "Generar batería completa de tests y casos límite",
  },
];

const HR_ROLE_TEMPLATES_EN: HrRoleTemplate[] = [
  {
    role: "backend",
    label: "Backend Developer",
    description: "APIs, databases, business logic, and unit tests in an isolated Git branch.",
    recommendedProvider: "agy",
    isolation: "worktree",
    sampleTask: "Implement backend endpoints and unit tests",
  },
  {
    role: "frontend",
    label: "Frontend & UI Developer",
    description: "Visual components, forms, and polished user experience.",
    recommendedProvider: "agy",
    isolation: "worktree",
    sampleTask: "Build the UI and wire states cleanly to the backend",
  },
  {
    role: "reviewer",
    label: "Security / QA Auditor",
    description: "Cross-provider read-only review catching bugs and vulnerabilities.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Audit security, edge cases, and code quality before merge",
  },
  {
    role: "qa",
    label: "Tests & Data Specialist",
    description: "Automated tests, fixtures, and mechanical tasks in an isolated branch.",
    recommendedProvider: "opencode",
    isolation: "worktree",
    sampleTask: "Generate comprehensive unit tests and edge-case fixtures",
  },
];

export function getHrRoleTemplates(lang: Lang = "es"): HrRoleTemplate[] {
  return lang === "en" ? HR_ROLE_TEMPLATES_EN : HR_ROLE_TEMPLATES;
}

export interface DepartmentTaskTemplate {
  id: string;
  role: string;
  label: string;
  badge: string;
  description: string;
  recommendedProvider: string;
  isolation: "worktree" | "readonly";
  sampleTask: string;
  samplePrompt: string;
}

export const SECURITY_AUDIT_TEMPLATES: DepartmentTaskTemplate[] = [
  {
    id: "sec-owasp",
    role: "security",
    label: "Auditoría Código & Auth (OWASP)",
    badge: "Solo lectura",
    description:
      "Revisa endpoints, auth/JWT, control de acceso (IDOR), SQLi/XSS y bordes peligrosos (sharp-edges) sin modificar archivos.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Auditoría de seguridad OWASP, auth y validación de entradas",
    samplePrompt:
      "Realiza una auditoría defensiva de seguridad en modo solo lectura sobre este proyecto (usando las skills sharp-edges, differential-review y auth-implementation-patterns si aplican). Revisa endpoints API, manejo de autenticación/permisos, riesgo de inyección SQL/XSS/path traversal y validación de entradas. Devuelve un informe priorizado por severidad (Crítica/Alta/Media/Baja) con archivo, línea y solución concreta.",
  },
  {
    id: "sec-secrets",
    role: "security",
    label: "Escaneo de Secretos, .env y Dependencias",
    badge: "Solo lectura",
    description:
      "Detecta claves o tokens expuestos, permisos inseguros, CORS/cabeceras débiles y dependencias vulnerables.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Auditar secretos filtrados, configuración CORS y dependencias",
    samplePrompt:
      "Revisa el repositorio en modo solo lectura buscando cualquier secreto hardcodeado, archivo .env o clave accidentalmente versionada, configuración de CORS/headers insegura y vulnerabilidades conocidas en dependencias (pyproject.toml / package.json). Lista hallazgos exactos y acciones correctivas.",
  },
  {
    id: "sec-premerge",
    role: "auditor",
    label: "Revisión Pre-Merge (Anti-Deuda IA)",
    badge: "Solo lectura",
    description:
      "Inspecciona cambios recientes y diffs buscando errores silenciosos, recursos huérfanos o atajos de código generado por IA.",
    recommendedProvider: "opencode",
    isolation: "readonly",
    sampleTask: "Auditoría diferencial pre-merge y detección de deuda IA",
    samplePrompt:
      "Ejecuta una revisión diferencial de los cambios recientes (git diff / git status) aplicando ai-debt-detector y differential-review en modo solo lectura. Detecta errores silenciosos, edge cases sin cubrir, manejo pobre de errores o regresiones antes del merge.",
  },
];

const SECURITY_AUDIT_TEMPLATES_EN: DepartmentTaskTemplate[] = [
  {
    id: "sec-owasp",
    role: "security",
    label: "Code & Auth Security Audit (OWASP)",
    badge: "Read-only",
    description:
      "Inspects endpoints, auth/JWT, access control (IDOR), SQLi/XSS, and sharp edges without editing files.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "OWASP security, auth, and input validation audit",
    samplePrompt:
      "Run a defensive read-only security audit on this project (applying sharp-edges, differential-review, and auth-implementation-patterns if available). Review API endpoints, auth/authorization, SQLi/XSS/path traversal risks, and input validation. Return a severity-prioritized report (Critical/High/Medium/Low) with file, line, and concrete fix.",
  },
  {
    id: "sec-secrets",
    role: "security",
    label: "Secrets, .env & Dependency Scan",
    badge: "Read-only",
    description:
      "Detects leaked keys or tokens, unsafe permissions, weak CORS/headers, and vulnerable dependencies.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Audit leaked secrets, CORS config, and dependencies",
    samplePrompt:
      "Inspect the repository in read-only mode for hardcoded secrets, committed .env or private keys, unsafe CORS/header configuration, and known vulnerable dependencies (pyproject.toml / package.json). List exact findings and remediation steps.",
  },
  {
    id: "sec-premerge",
    role: "auditor",
    label: "Pre-Merge Review (Anti-AI-Debt)",
    badge: "Read-only",
    description:
      "Inspects recent diffs for silent failures, orphaned resources, or AI-generated shortcuts before merging.",
    recommendedProvider: "opencode",
    isolation: "readonly",
    sampleTask: "Differential pre-merge review & AI-debt detection",
    samplePrompt:
      "Perform a read-only differential review of recent changes using ai-debt-detector and differential-review. Flag silent failures, uncovered edge cases, thin error handling, or regressions before merge.",
  },
];

export function getSecurityAuditTemplates(lang: Lang = "es"): DepartmentTaskTemplate[] {
  return lang === "en" ? SECURITY_AUDIT_TEMPLATES_EN : SECURITY_AUDIT_TEMPLATES;
}

export const QA_TASK_TEMPLATES: DepartmentTaskTemplate[] = [
  {
    id: "qa-suite",
    role: "qa",
    label: "Ejecutar Suite Tests, Lint y Build",
    badge: "Solo lectura",
    description:
      "Lanza tests, linters y compilación real del proyecto y reporta fallos reproducibles con trazas exactas.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Verificación completa de tests, lint, typecheck y build",
    samplePrompt:
      "Ejecuta la suite real de lint, typecheck, tests y build de este proyecto siguiendo verification-before-completion. No modifiques código: devuelve evidencia exacta de cada comando, fallos encontrados y pasos para reproducirlos.",
  },
  {
    id: "qa-coverage",
    role: "tester",
    label: "Ampliar Tests y Casos Límite",
    badge: "Worktree Git",
    description:
      "Crea tests unitarios/integración nuevos para rutas sin cobertura o edge cases en una sub-rama segura.",
    recommendedProvider: "opencode",
    isolation: "worktree",
    sampleTask: "Añadir tests automatizados para casos límite sin cobertura",
    samplePrompt:
      "Identifica módulos o flujos críticos con baja cobertura de tests y añade tests limpios y deterministas (siguiendo test-driven-development) en tu worktree. Ejecuta la suite completa y confirma que todos pasan en verde.",
  },
  {
    id: "qa-release",
    role: "qa",
    label: "Checklist Pre-Release / Merge",
    badge: "Solo lectura",
    description:
      "Comprueba ramas abiertas, regresiones visuales/funcionales, documentación y preparación para subir a main.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Validación pre-release y estado de ramas listas para merge",
    samplePrompt:
      "Audita el estado del proyecto antes de liberar o mergear: revisa ramas/diffs pendientes, tests verdes, documentación actualizada y ausencia de TODOs críticos o debug logs. Entrega un veredicto claro: LISTO o BLOQUEADO con motivos.",
  },
];

const QA_TASK_TEMPLATES_EN: DepartmentTaskTemplate[] = [
  {
    id: "qa-suite",
    role: "qa",
    label: "Run Test Suite, Lint & Build",
    badge: "Read-only",
    description:
      "Runs tests, linters, and real project builds and reports reproducible failures with exact traces.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Full test, lint, typecheck, and build verification",
    samplePrompt:
      "Verify the real lint, typecheck, test, and build status of this project following verification-before-completion. Do not edit code: return exact evidence, any failures found, and reproduction steps.",
  },
  {
    id: "qa-coverage",
    role: "tester",
    label: "Expand Tests & Edge Cases",
    badge: "Git Worktree",
    description:
      "Adds new unit/integration tests for uncovered paths or edge cases in a safe isolated sub-branch.",
    recommendedProvider: "opencode",
    isolation: "worktree",
    sampleTask: "Add automated tests for uncovered edge cases",
    samplePrompt:
      "Identify critical modules or flows with low test coverage and add clean, deterministic tests (following test-driven-development) in your worktree. Run the full suite and confirm everything passes.",
  },
  {
    id: "qa-release",
    role: "qa",
    label: "Pre-Release / Merge Checklist",
    badge: "Read-only",
    description:
      "Checks open branches, visual/functional regressions, docs, and readiness before merging to main.",
    recommendedProvider: "agy",
    isolation: "readonly",
    sampleTask: "Pre-release validation and merge-readiness audit",
    samplePrompt:
      "Audit project readiness before releasing or merging: inspect pending branches/diffs, green tests, updated docs, and absence of critical TODOs or debug logs. Deliver a clear verdict: READY or BLOCKED with reasons.",
  },
];

export function getQaTaskTemplates(lang: Lang = "es"): DepartmentTaskTemplate[] {
  return lang === "en" ? QA_TASK_TEMPLATES_EN : QA_TASK_TEMPLATES;
}
