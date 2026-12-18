import type { ProviderStatus, RunRecord } from "./types.ts";

export type TriageRole =
  | "frontend"
  | "backend"
  | "qa"
  | "security"
  | "infra"
  | "architect"
  | "docs"
  | "worker";

export type TriageIsolation = "worktree" | "readonly";

export interface DirectorTriageOptions {
  roleOverride?: TriageRole | null;
  targetProjectId?: string;
}

export interface DirectorTriagePlan {
  roleName: TriageRole;
  isolation: TriageIsolation;
  providerId: string;
  model: string;
  taskTitle: string;
  isApiOnly: boolean;
  confidence: "high" | "medium" | "default";
}

export const QUICK_BAR_ROLES: TriageRole[] = [
  "frontend",
  "backend",
  "qa",
  "security",
  "infra",
  "architect",
  "docs",
  "worker",
];

const PREFERRED_CLI_ORDER = ["agy", "codex", "claude", "opencode"];

/**
 * Strip diacritics/accents cleanly (`arréglalo` -> `arreglalo`, `apiñados` -> `apinados`)
 * so ASCII word boundaries (`\b`) work reliably on Spanish & English without splitting mid-word.
 */
function foldText(input: string): string {
  return input.normalize("NFD").replace(/\p{M}+/gu, "").toLowerCase();
}

const SECURITY_STRONG_RE =
  /\b(owasp|pentest\w*|vulnerab\w*|secret\w*|credencial\w*|credential\w*|contrasena\w*|password\w*|inyeccion\w*|injection\w*|xss|csrf|ssrf|idor|sqli|cve|hmac|rbac|csp|cors|auditoria\s+de\s+seguridad|security\s+audit|audit\s+auth|token\s+leak|fuga\w*\s+de\s+secret\w*)\b/gi;
const SECURITY_SOFT_RE = /\b(security|seguridad|auditoria\w*|audit(?:a|ar|o|ing|ed|s)?)\b/gi;
const OFFICE_ROOM_REF_RE =
  /\b(oficina\s+de\s+seguridad|zona\s+de\s+seguridad|sala\s+de\s+seguridad|security\s+room|security\s+office)\b/gi;
const QA_RE =
  /\b(qa|pytest|vitest|playwright|e2e|unit\s+test\w*|integration\s+test\w*|smoke\s+test\w*|test\s+suite|tests?|cobertura|coverage|lint(?:er)?|ruff|typecheck|tsc|regresion(?:es)?|regression\w*|release\s+check|verificar?\s+tests?)\b/gi;
const INFRA_RE =
  /\b(docker(?:-?compose)?|kubernetes|k8s|nginx|systemd|ci\/?cd|github\s+actions?|pipeline\w*|workflow\w*|deploy\w*|desplieg\w*|infra(?:estructura|structure)?|devops|valkey|redis|postgres(?:ql)?|mariadb|caddy|wsl2?|start\.sh|makefile|dockerfile|healthcheck\w*)\b/gi;
const ARCHITECT_RE =
  /\b(architect\w*|arquitect\w*|rfc|blueprint|plan\s+de\s+refactor|refactor\s+plan|diseno\s+tecnico|system\s+design|schema\s+design|propuesta\s+tecnica)\b/gi;
const DOCS_RE =
  /\b(readme|changelog|contributing|license|documentacion|documentation|docs|guia\s+de\s+uso|user\s+guide|openapi\s+docs|manual)\b/gi;
const FRONTEND_RE =
  /\b(frontend|ui|ux|interfaz|css|tailwind|react|tsx|jsx|svg|componentes?|modal(?:es)?|drawers?|dropdowns?|desplegables?|selector(?:es)?|headers?|footers?|boton(?:es)?|buttons?|pantallas?|animacion(?:es)?|animate|iluminacion|lighting|dark\s*mode|light\s*mode|tema\s+oscuro|tema\s+claro|responsive|movil(?:es)?|mobile|layout|estilos?|paleta|tipografia|hover|focus|i18n|traduccion(?:es)?|kanban\s+ui|oficina\s+2d|pixel\s+art|avatar(?:es)?|paginador|pagination|iconos?)\b/gi;
const BACKEND_RE =
  /\b(backend|api|endpoints?|fastapi|uvicorn|sqlite|sql|database|base\s+de\s+datos|migracion(?:es)?|migration\w*|webhooks?|python|runner|drivers?|mcp|cli|cola\s+fifo|queue|concurrencia|concurrency|workers?|worktrees?|daemon|sse|stream(?:ing)?|auth|jwt|oauth|routes?|db\.py)\b/gi;

// Strict read-only directives (always force `readonly` even if a write verb appears elsewhere)
const STRICT_READONLY_RE =
  /\b(solo\s+lectura|read-?only|sin\s+(?:modificar|editar|tocar)\s+(?:nada|ningun\s+archivo|archivos|el\s+codigo)|without\s+modifying\s+(?:anything|any\s+files?|files?|code)|do\s+not\s+modify\s+(?:anything|any\s+files?|files?)|don't\s+modify\s+(?:anything|any\s+files?|files?)|no\s+modifiques\s+(?:nada|archivos))\b/i;

// Scoped exclusions like "sin tocar la base de datos" (only imply readonly when NO write verb is present)
const SCOPED_EXCLUSION_RE =
  /\b(sin\s+(?:modificar|editar|tocar)\w*|without\s+modifying|do\s+not\s+modify|don't\s+modify|no\s+modifiques)\b/gi;

// Scoped verb patterns (avoids matching nouns/participles like "editor", "changelog", "fixtures", "el build")
const WRITE_INTENT_RE =
  /\b(implement(?:ar|alo|ala|alos|alas|ame|anos|emos|en|es|ando|a|e|o|s|ed|ing)?\b|cre(?:ar|alo|ala|alos|alas|ame|ando|a|e|es|en|emos)\b|create(?:s|d)?\b|creating\b|anad(?:e|ir|a|as|an|amos|elo|ela|elos|elas|eme|iendo)\b|agreg(?:a|ar|ue|ues|uen|uemos|alo|ala|ame|ando)\b|add(?:s|ed|ing)?\b|arregl(?:a|ar|e|es|en|emos|alo|ala|alos|alas|ame|ando)\b|corrig(?:e|elo|ela|elos|elas|eme|iendo)\b|corrij(?:a|as|an|amos)\b|corregir\b|fix(?:es|ed|ing)?\b|patch(?:es|ed|ing)?\b|parche(?:a|ar|e|es|en|alo|ala|ame|ando)\b|modific(?:a|ar|alo|ala|ame|ando)\b|modifiqu(?:e|es|en|emos)\b|modify(?:ing)?\b|modified\b|cambi(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|change(?:s|d)?\b(?!log)|actualiz(?:a|ar|e|alo|ala|ame|ando)\b|actualic(?:e|es|en|emos)\b|update(?:s|d)?\b|updating\b|edit(?:a|ar|e|es|en|emos|alo|ala|ame|ando|s|ed|ing)?\b|escrib(?:e|ir|a|as|an|amos|elo|ela|eme|iendo)\b|write(?:s)?\b|writing\b|construy(?:e|a|as|an|amos|endo)\b|construir\b|desarroll(?:a|ar|e|es|en|emos|o|alo|ala|ame|ando)\b|develop(?:s|ed|ing)?\b|redisen(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|redesign(?:s|ed|ing)?\b|pul(?:e|ir|a|as|an|amos|elo|ela)\b|polish(?:es|ed|ing)?\b|limpi(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|clean\s*up\b|refactor(?:iz(?:a|ar|alo|ala|ame|ando)|ic(?:e|es|en|emos)|ing|ed|s)?\b|elimin(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|quit(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|remuev(?:e|a|as|an|elo|ela|eme)\b|remove(?:s|d)?\b|delete(?:s|d)?\b|migr(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|migrat(?:e|es|ed|ing)\b|mejor(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|improv(?:e|es|ed|ing)\b|optimiz(?:a|ar|alo|ala|ame|ando|e|es|ed|ing)\b|optimic(?:e|es|en|emos)\b|integr(?:a|ar|e|es|en|emos|alo|ala|ame|ando|at(?:e|es|ed|ing))\b|configur(?:a|ar|e|es|en|emos|alo|ala|ame|ando|ed|ing)\b|document(?:a|ar|e|es|en|emos|alo|ala|ame|ando|s|ed|ing)?\b|gener(?:a|ar|e|es|en|emos|alo|ala|ame|ando|ate|ates|ated|ating)\b|ajust(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|solucion(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|resuelv(?:e|a|as|an|elo|ela|eme)\b|resolver\b|traduc(?:e|ir|elo|ela|eme|iendo)\b|traduzc(?:a|as|an|amos)\b|renombr(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|rename(?:s|d)?\b|instal(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|install(?:s|ed|ing)?\b|muev(?:e|a|as|an|elo|ela|eme)\b|mover\b|reemplaz(?:a|ar|alo|ala|ame|ando)\b|reemplac(?:e|es|en|emos)\b|replace(?:s|d|ing)?\b|conect(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|habilit(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|anim(?:a|ar|e|es|en|emos|alo|ala|ame|ando)\b|haz\b|hazlo\b|pon\b|ponlo\b|mete\b|make\b|set\s+up\b)\b/i;

const LEADING_FILLER_RE =
  /^(?:(?:hola|hey|oye|vale|bueno|por\s+favor|please|plz|can\s+you|could\s+you|would\s+you|i\s+want\s+(?:you\s+)?to|need\s+(?:you\s+)?to|quiero\s+que|necesito\s+que|puedes|podr[ií]as|hazme\s+el\s+favor\s+de|me\s+gustar[ií]a\s+que|vamos\s+a|let's|lets)\b[\s,:-]*)+/i;

function countMatches(re: RegExp, text: string): number {
  const matches = text.match(re);
  return matches ? matches.length : 0;
}

function shortPromptHash(input: string): string {
  let h = 2166136261;
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(16).padStart(4, "0").slice(0, 4);
}

/**
 * Normalize a task title identically to backend `db.py` `normalize_task_title_for_matching`
 * so local triage & demo backend match active duplicate detection 1:1.
 */
export function normalizeTitleForCollision(title: string): string {
  let clean = (title || "").trim().toLowerCase();
  while (true) {
    const updated = clean
      .replace(/^(?:reintento|retry|continuaci[oó]n|follow-?up|re-?lanzamiento|relaunch)\s*[:\-–—]\s*/i, "")
      .trim();
    if (updated === clean) break;
    clean = updated;
  }
  return clean.replace(/\s+/g, " ");
}

/**
 * Extract a concise, specific, non-generic Kanban task title directly from the user's prompt.
 * Never returns a generic placeholder like "Quick task" that would collide in `find_active_duplicate_runs`.
 */
export function deriveSpecificTaskTitle(prompt: string, maxLen = 72): string {
  const firstMeaningfulLine =
    prompt
      .split(/\r?\n/)
      .map((line) => line.replace(/^[-*#>\s]+/, "").trim())
      .find((line) => line.length > 0) || "";

  if (!firstMeaningfulLine) return "";

  // Strip polite / conversational lead-in phrases while keeping the technical substance
  let cleaned = firstMeaningfulLine.replace(LEADING_FILLER_RE, "").trim();
  if (cleaned.length < 8) {
    cleaned = firstMeaningfulLine;
  }

  // Prefer the first sentence if it already carries enough specific detail (>= 18 chars)
  const sentenceBreak = cleaned.search(/[.!?](?:\s|$)/);
  if (sentenceBreak >= 18 && sentenceBreak <= maxLen) {
    cleaned = cleaned.slice(0, sentenceBreak).trim();
  }

  // Collapse internal whitespace
  cleaned = cleaned.replace(/\s+/g, " ").trim();

  // Truncate cleanly on a word boundary when longer than maxLen
  if (cleaned.length > maxLen) {
    const slice = cleaned.slice(0, maxLen - 1);
    const lastSpace = slice.lastIndexOf(" ");
    cleaned = (lastSpace >= Math.floor(maxLen * 0.55) ? slice.slice(0, lastSpace) : slice).trim() + "…";
  }

  // Capitalize first letter cleanly
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

/**
 * Select the best available provider (prefers CLI providers `agy -> codex -> claude -> opencode`
 * for worktree/code execution, falling back to available API providers forced to `readonly`).
 */
export function pickDefaultProvider(
  providers: ProviderStatus[],
): { provider: ProviderStatus | null; isApiOnly: boolean } {
  const available = providers.filter((p) => p.available);
  const pool = available.length > 0 ? available : providers;
  if (pool.length === 0) {
    return { provider: null, isApiOnly: false };
  }

  const cliPool = pool.filter((p) => p.kind === "cli");
  if (cliPool.length > 0) {
    for (const prefId of PREFERRED_CLI_ORDER) {
      const hit = cliPool.find((p) => p.id === prefId);
      if (hit) return { provider: hit, isApiOnly: false };
    }
    return { provider: cliPool[0], isApiOnly: false };
  }

  return { provider: pool[0], isApiOnly: pool[0].kind === "api" };
}

/**
 * Deterministic, zero-cost (<5ms, $0) local triage for the Director Quick Dispatch Bar.
 * Infers department role, safe isolation mode (`readonly` vs `worktree`), provider/model,
 * and a specific task title from the user's natural-language prompt.
 */
export function triageDirectorPrompt(
  prompt: string,
  providers: ProviderStatus[],
  activeRuns?: RunRecord[],
  options?: DirectorTriageOptions,
): DirectorTriagePlan {
  const rawText = prompt.trim();
  const folded = foldText(rawText);

  const hasStrictReadonly = STRICT_READONLY_RE.test(folded);
  // Strip scoped exclusions (e.g. "sin tocar la base de datos") before scanning write verbs
  const nonNegated = folded.replace(STRICT_READONLY_RE, " ").replace(SCOPED_EXCLUSION_RE, " ");
  const hasWriteIntent = WRITE_INTENT_RE.test(nonNegated);

  // Strip literal 2D office room references like "oficina de seguridad" before scoring Security SOC
  const secText = folded.replace(OFFICE_ROOM_REF_RE, " ");
  const scores: Array<{ role: TriageRole; score: number }> = [
    {
      role: "security",
      score:
        countMatches(SECURITY_STRONG_RE, secText) * 3 +
        countMatches(SECURITY_SOFT_RE, secText) * 1.8,
    },
    { role: "qa", score: countMatches(QA_RE, folded) * 2.2 },
    { role: "infra", score: countMatches(INFRA_RE, folded) * 2.2 },
    {
      role: "architect",
      score: countMatches(ARCHITECT_RE, folded) * (hasWriteIntent ? 1.0 : 2.5),
    },
    { role: "frontend", score: countMatches(FRONTEND_RE, folded) * 2.0 },
    { role: "docs", score: countMatches(DOCS_RE, folded) * 1.8 },
    { role: "backend", score: countMatches(BACKEND_RE, folded) * 2.0 },
  ];

  let inferredRole: TriageRole = "worker";
  let bestScore = 0;
  for (const entry of scores) {
    if (entry.score > bestScore) {
      bestScore = entry.score;
      inferredRole = entry.role;
    }
  }
  const confidence: DirectorTriagePlan["confidence"] =
    bestScore >= 2 ? "high" : bestScore > 0 ? "medium" : "default";

  const finalRole: TriageRole = options?.roleOverride ?? inferredRole;

  // Safe-by-default isolation decision (evaluated on `finalRole`, so switching role to/from `security` updates cleanly!):
  // - Default is ALWAYS `readonly` when no clear write intent is present (prevents accidental orphan worktrees).
  // - Security SOC is ALWAYS `readonly` by Kadvora Hub policy (safe audit room).
  // - Explicit strict read-only directives ALWAYS force `readonly`.
  // - Clear write verbs (outside Security / strict readonly) promote to an isolated `worktree` branch.
  let isolation: TriageIsolation = "readonly";
  if (finalRole !== "security" && !hasStrictReadonly && hasWriteIntent) {
    isolation = "worktree";
  }

  const { provider, isApiOnly } = pickDefaultProvider(providers);
  if (isApiOnly) {
    isolation = "readonly";
  }

  // Disambiguate title when two DISTINCT prompts share the exact same opening sentence as an active run
  let taskTitle = deriveSpecificTaskTitle(rawText);
  if (taskTitle && activeRuns && activeRuns.length > 0) {
    const normCand = normalizeTitleForCollision(taskTitle);
    const colliding = activeRuns.find(
      (r) =>
        (r.status === "queued" || r.status === "starting" || r.status === "running") &&
        (!options?.targetProjectId || r.project_id === options.targetProjectId) &&
        (r.role_name || "").trim().toLowerCase() === finalRole &&
        normalizeTitleForCollision(r.task_title) === normCand,
    );
    if (colliding && colliding.prompt.trim() !== rawText) {
      const suffix = ` · #${shortPromptHash(rawText)}`;
      const base = taskTitle.length + suffix.length > 72 ? `${taskTitle.slice(0, 72 - suffix.length - 1).trim()}…` : taskTitle;
      taskTitle = `${base}${suffix}`;
    }
  }

  return {
    roleName: finalRole,
    isolation,
    providerId: provider?.id || "agy",
    model: provider?.default_model || "",
    taskTitle,
    isApiOnly,
    confidence,
  };
}
