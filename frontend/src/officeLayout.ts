import { formatModelName, formatRoleName } from "./officeData.ts";
import type { AgentMessage, RunRecord } from "./types.ts";

export interface Point {
  x: number;
  y: number;
}

export type ZoneId = "director" | "meeting" | "security" | "desk" | "qa" | "lounge";

export interface RoomBounds {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface TargetActor {
  id: string;
  run: RunRecord;
  provider: string;
  roleLabel: string;
  modelLabel: string;
  taskTitle: string;
  status: "running" | "starting" | "meeting" | "done" | "failed" | "killed" | "queued";
  zone: ZoneId;
  target: Point;
  isInfra: boolean;
}

export interface StickySeatMemory {
  officeKey: string;
  desk: Record<string, number>;
  security: Record<string, number>;
  qa: Record<string, number>;
  lounge: Record<string, number>;
  meeting: Record<string, number>;
}

export interface OfficeFloorPlan {
  targetActors: TargetActor[];
  cardRuns: RunRecord[];
  occupiedDeskIndices: number[];
  hasActiveDirectorRun: boolean;
  extraDirectorRunsCount: number;
  extraSecurityRunsCount: number;
  extraQaRunsCount: number;
  infraActive: boolean;
  hiddenLoungeCount: number;
  hiddenActiveCount: number;
  activeRunningCount: number;
  queuedRunsCount: number;
}

export function isActiveRunStatus(status: RunRecord["status"]): boolean {
  return status === "running" || status === "starting" || status === "queued";
}

export function isExecutingRunStatus(status: RunRecord["status"]): boolean {
  return status === "running" || status === "starting";
}

export function getRunStatusTone(
  run: Pick<RunRecord, "status" | "resolution_status">,
): "tone-ok" | "tone-info" | "tone-warn" | "tone-neutral" | "tone-danger" {
  if (run.status === "done") return "tone-ok";
  if (run.status === "running" || run.status === "starting") return "tone-info";
  if (run.status === "queued") return "tone-neutral";
  if (run.resolution_status === "superseded" || run.resolution_status === "dismissed") {
    return "tone-neutral";
  }
  if (run.status === "killed") return "tone-warn";
  return "tone-danger";
}

// Organic 8-room studio layout (4 top + 4 bottom, asymmetric real-company sizing, ZERO blocked doorways):
// Top row (y: 22..294):
//   [Director 22..414]  [Meetings 430..802]  [Security SOC 818..1156]  [Accounting 1172..1498]
// Central Corridor (y = 319, clear 42px walkway connecting all 8 doorways)
// Bottom row (y: 344..678):
//   [Development 6 desks 22..656]  [QA & Releases 672..954]  [HR 970..1216]  [Café Zone 1232..1498]
export const OFFICE_W = 1520;
export const OFFICE_H = 700;
export const CORRIDOR_Y = 319;

// Nameplate spatial envelope used to guarantee zero overlap and clean personal space
export const NAMEPLATE_MAX_W = 172;
export const NAMEPLATE_HALF_W = NAMEPLATE_MAX_W / 2;
export const MIN_PERSONAL_SPACE_X = 172;
export const MIN_PERSONAL_SPACE_Y = 88;

export const ROOM_BOUNDS: Record<ZoneId, RoomBounds> = {
  director: { x: 22, y: 22, width: 392, height: 272 },
  meeting: { x: 430, y: 22, width: 372, height: 272 },
  security: { x: 818, y: 22, width: 338, height: 272 },
  desk: { x: 22, y: 344, width: 634, height: 334 },
  qa: { x: 672, y: 344, width: 282, height: 334 },
  lounge: { x: 1232, y: 344, width: 266, height: 334 },
};

// Resident NPC anchor positions (kept clear of active agent slots & nameplates)
export const SECURITY_NPC_POS: Point = { x: 924, y: 178 };
export const QA_NPC_POS: Point = { x: 908, y: 482 };
export const ACCOUNTANT_NPC_POS: Point = { x: 1342, y: 184 };
export const RECRUITER_NPC_POS: Point = { x: 1093, y: 538 };

// Room 1: Director Office (exclusively for the Director; 0 intruders!)
export const DIRECTOR_SLOT: Point = { x: 224, y: 188 };

// Room 2: Meeting Room — widened to Δx=192px, Δy=100px and ordered DIAGONALLY first
// so 2-agent meetings sit across from each other with huge breathing room!
export const MEETING_CHAIRS: Point[] = [
  { x: 520, y: 122 }, // Top-left
  { x: 712, y: 222 }, // Bottom-right (diagonal partner for 2-agent meetings)
  { x: 712, y: 122 }, // Top-right
  { x: 520, y: 222 }, // Bottom-left
];

// Room 3: Security · SOC — 1 spacious active audit chair (matches physical chair, Δx=130px from NPC)
export const SECURITY_SLOTS: Point[] = [{ x: 1054, y: 178 }];

// Room 5: Development Zone — 6 developer bays with wide vertical entry aisle (x: 178..294)
// Bays 2 & 5 sit right next to the right-wall Server Rack (preferred by Infra/DevOps agents!)
export const DESK_BAYS: Array<{ desk: Point; seat: Point; label: string }> = [
  { desk: { x: 116, y: 434 }, seat: { x: 116, y: 468 }, label: "DESK 01" },
  { desk: { x: 356, y: 434 }, seat: { x: 356, y: 468 }, label: "DESK 02" },
  { desk: { x: 532, y: 434 }, seat: { x: 532, y: 468 }, label: "DESK 03" },
  { desk: { x: 116, y: 566 }, seat: { x: 116, y: 600 }, label: "DESK 04" },
  { desk: { x: 356, y: 566 }, seat: { x: 356, y: 600 }, label: "DESK 05" },
  { desk: { x: 532, y: 566 }, seat: { x: 532, y: 600 }, label: "DESK 06" },
];

export const INFRA_PREFERRED_DESK_ORDER = [2, 5, 1, 4, 0, 3];
export const DEFAULT_DESK_ORDER = [0, 1, 2, 3, 4, 5];

// Room 6: QA & Releases — 1 spacious active QA workbench chair (matches physical chair, Δx=114px from NPC)
export const QA_SLOTS: Point[] = [{ x: 794, y: 482 }];

// Room 8: Café Zone — 3 generously staggered lounge spots (Δy>=92px each, zero wall/furniture/nameplate collisions)
export const LOUNGE_SLOTS: Point[] = [
  { x: 1322, y: 416 }, // Upper-left by bistro rug & water cooler
  { x: 1388, y: 508 }, // Mid-right near espresso bar
  { x: 1322, y: 602 }, // Lower-center relaxing on plush sofa
];

export function createEmptySeatMemory(officeKey = ""): StickySeatMemory {
  return {
    officeKey,
    desk: {},
    security: {},
    qa: {},
    lounge: {},
    meeting: {},
  };
}

export function doorXForZone(zone: ZoneId): number {
  switch (zone) {
    case "director":
      return 218;
    case "meeting":
      return 616;
    case "security":
      return 988;
    case "desk":
      return 234;
    case "qa":
      return 736;
    case "lounge":
      return 1298;
  }
}

export function isTopZone(zone: ZoneId): boolean {
  return zone === "director" || zone === "meeting" || zone === "security";
}

/**
 * Compute clean corridor-and-aisle waypoints between any two positions/rooms.
 * Never cuts through developer desks, QA workbench, café counter, or the conference table!
 */
export function buildWalkPath(from: Point, fromZone: ZoneId, to: Point, toZone: ZoneId): Point[] {
  if (Math.hypot(from.x - to.x, from.y - to.y) < 4) return [];

  const points: Point[] = [];
  const pushUnique = (pt: Point) => {
    const prev = points.length > 0 ? points[points.length - 1] : from;
    if (Math.hypot(prev.x - pt.x, prev.y - pt.y) > 4) {
      points.push(pt);
    }
  };

  if (fromZone === toZone) {
    if (fromZone === "desk") {
      const fromAisleY = from.y < 530 ? 492 : 624;
      const toAisleY = to.y < 530 ? 492 : 624;
      pushUnique({ x: from.x, y: fromAisleY });
      if (Math.abs(fromAisleY - toAisleY) > 10) {
        pushUnique({ x: 234, y: fromAisleY });
        pushUnique({ x: 234, y: toAisleY });
      }
      pushUnique({ x: to.x, y: toAisleY });
    } else if (fromZone === "meeting") {
      // Walk around conference table (x: 508..724, y: 150..196) if crossing top <-> bottom
      const crossesTable = (from.y < 160 && to.y > 190) || (from.y > 190 && to.y < 160);
      if (crossesTable) {
        const sideX = from.x < 616 ? 466 : 766;
        pushUnique({ x: sideX, y: from.y });
        pushUnique({ x: sideX, y: to.y });
      }
    }
    pushUnique(to);
    return points;
  }

  const exitX = doorXForZone(fromZone);
  const enterX = doorXForZone(toZone);

  // Leave current room cleanly along open aisles (never crossing furniture!)
  if (fromZone === "desk") {
    const fromAisleY = from.y < 530 ? 492 : 624;
    pushUnique({ x: from.x, y: fromAisleY });
    pushUnique({ x: exitX, y: fromAisleY });
  } else if (fromZone === "meeting" && from.y < 160) {
    const sideX = from.x < 616 ? 466 : 766;
    pushUnique({ x: sideX, y: from.y });
    pushUnique({ x: sideX, y: 266 });
  } else if (fromZone === "qa") {
    pushUnique({ x: exitX, y: Math.max(from.y, 492) });
  } else if (fromZone === "lounge") {
    pushUnique({ x: exitX, y: Math.min(from.y, 460) });
  }

  const exitInsideY = isTopZone(fromZone) ? 270 : 386;
  pushUnique({ x: exitX, y: exitInsideY });
  pushUnique({ x: exitX, y: CORRIDOR_Y });

  pushUnique({ x: enterX, y: CORRIDOR_Y });

  const enterInsideY = isTopZone(toZone) ? 270 : 386;
  pushUnique({ x: enterX, y: enterInsideY });

  // Enter destination room cleanly along its open aisle before turning to seat
  if (toZone === "desk") {
    const toAisleY = to.y < 530 ? 492 : 624;
    pushUnique({ x: enterX, y: toAisleY });
    pushUnique({ x: to.x, y: toAisleY });
  } else if (toZone === "meeting" && to.y < 160) {
    const sideX = to.x < 616 ? 466 : 766;
    pushUnique({ x: sideX, y: 266 });
    pushUnique({ x: sideX, y: to.y });
  } else if (toZone === "qa") {
    pushUnique({ x: enterX, y: to.y });
  } else if (toZone === "lounge") {
    pushUnique({ x: enterX, y: Math.min(to.y, 460) });
  }

  pushUnique(to);
  return points;
}

export interface RoleClassification {
  preferredZone: Exclude<ZoneId, "meeting" | "lounge">;
  isInfra: boolean;
}

const DIRECTOR_ROLE_KEYS = new Set(["director", "orchestrator", "pm", "lead", "manager"]);
const DEV_ROLE_KEYS = new Set([
  "frontend",
  "backend",
  "fullstack",
  "full-stack",
  "mobile",
  "architect",
  "arquitecto",
  "developer",
  "dev",
  "engineer",
  "reviewer",
  "docs",
  "designer",
  "ui",
  "ux",
]);

/**
 * Department-first classification: `role_name` ALWAYS decides which department room
 * an agent belongs to (NEVER `origin`!).
 * - Only explicit executive roles (director/orchestrator/pm/lead) or generic direct-director
 *   work without a specialist role belong in Director Office.
 * - Frontend, Backend, Architect, Reviewer, Infra/DevOps all belong in Development Zone.
 * - Security/Auditor belong in Security · SOC.
 * - QA/Tester/Release belong in QA & Releases.
 */
export function classifyRunDepartment(run: RunRecord): RoleClassification {
  const roleKey = (run.role_name || "").trim().toLowerCase();
  const titleLow = (run.task_title || "").toLowerCase();
  const isGenericRole = !roleKey || roleKey === "worker" || roleKey === "reviewer";

  const isInfraRole =
    roleKey.includes("infra") ||
    roleKey.includes("devops") ||
    roleKey.includes("setup") ||
    roleKey.includes("bootstrap") ||
    roleKey.includes("docker") ||
    roleKey === "ops" ||
    (isGenericRole &&
      run.origin === "director" &&
      /(docker|infra|setup|bootstrap|mariadb|postgres|opensearch|valkey|nginx|deploy)/.test(
        titleLow,
      ));

  if (isInfraRole) {
    // Infra / DevOps works in Development right beside the blinking Server Rack
    return { preferredZone: "desk", isInfra: true };
  }

  const isSecurityRole =
    roleKey.includes("security") ||
    roleKey.includes("seguridad") ||
    roleKey.includes("auditor") ||
    roleKey === "sec" ||
    (isGenericRole &&
      /(seguridad|security|owasp|vulnerab|pentest|secretos|auditor[ií]a)/.test(titleLow));

  if (isSecurityRole) {
    return { preferredZone: "security", isInfra: false };
  }

  const isQaRole =
    roleKey === "qa" ||
    roleKey === "qa-docs" ||
    roleKey.includes("test") ||
    roleKey === "release" ||
    (isGenericRole &&
      /(^|\b)(qa|test|tests|pytest|vitest|playwright|e2e|lint|release|pre-release)(\b|$)/.test(
        titleLow,
      ));

  if (isQaRole) {
    return { preferredZone: "qa", isInfra: false };
  }

  // Explicit development / architecture / design roles ALWAYS go to Development, even if origin==="director"
  if (DEV_ROLE_KEYS.has(roleKey)) {
    return { preferredZone: "desk", isInfra: false };
  }

  // Only true executive/orchestration tasks belong in Director Office
  const isExecutiveRole =
    DIRECTOR_ROLE_KEYS.has(roleKey) ||
    (run.origin === "director" && (!roleKey || roleKey === "worker"));

  if (isExecutiveRole) {
    return { preferredZone: "director", isInfra: false };
  }

  return { preferredZone: "desk", isInfra: false };
}

/**
 * Strict sticky seat allocator: NEVER stacks two IDs onto the same slot!
 * Returns null for any ID that cannot fit cleanly without colliding.
 */
function allocateStickyStrict(
  entries: Array<{ id: string; preferredOrder?: number[] }>,
  store: Record<string, number>,
  capacity: number,
  reservedIndices: Set<number> = new Set(),
): Record<string, number> {
  const assigned: Record<string, number> = {};
  const used = new Set<number>();

  // Pass 1: preserve existing seats so working agents never hop between desks
  for (const { id } of entries) {
    const prev = store[id];
    if (typeof prev === "number" && prev >= 0 && prev < capacity && !used.has(prev)) {
      assigned[id] = prev;
      used.add(prev);
    }
  }

  // Pass 2: assign free non-reserved seats in preferred order, then free reserved seats; NEVER collide
  for (const { id, preferredOrder } of entries) {
    if (id in assigned) continue;
    const order =
      preferredOrder && preferredOrder.length === capacity
        ? preferredOrder
        : Array.from({ length: capacity }, (_, i) => i);

    let pick = -1;
    for (const idx of order) {
      if (idx >= 0 && idx < capacity && !used.has(idx) && !reservedIndices.has(idx)) {
        pick = idx;
        break;
      }
    }
    if (pick === -1) {
      for (const idx of order) {
        if (idx >= 0 && idx < capacity && !used.has(idx)) {
          pick = idx;
          break;
        }
      }
    }
    if (pick !== -1) {
      assigned[id] = pick;
      store[id] = pick;
      used.add(pick);
    }
  }

  return assigned;
}

export function isResolvedFailedRun(run: RunRecord): boolean {
  return run.resolution_status === "superseded" || run.resolution_status === "dismissed";
}

export function isHiddenFromOfficeFloor(
  run: RunRecord,
  activelyRetriedIds?: ReadonlySet<string>,
): boolean {
  if (run.archived_from_office || isResolvedFailedRun(run)) return true;
  if (run.status === "failed" || run.status === "killed") {
    if (run.resolution_status === "retried") return true;
    if (activelyRetriedIds && activelyRetriedIds.has(run.id)) return true;
  }
  return false;
}

/**
 * Resolve the stable root ID of a multi-turn `resumed_from_run_id` thread (cycle-safe, including rho-shaped cycles).
 * Even if the earliest turn scrolled out of the active run slice, returns its ID so sibling
 * turns (`T2 -> T3`) still group under the exact same thread root.
 */
export function getThreadRootId(
  run: RunRecord,
  byId: ReadonlyMap<string, RunRecord>,
): string {
  const path: string[] = [run.id];
  const seen = new Set<string>([run.id]);
  let currId = run.id;
  let parentId = run.resumed_from_run_id || null;
  while (parentId) {
    if (seen.has(parentId)) {
      // Canonical tie-breaker restricted strictly to the cycle loop so tail nodes & cycle nodes match
      const cycleStart = path.indexOf(parentId);
      const cycleNodes = cycleStart >= 0 ? path.slice(cycleStart) : path;
      return [...cycleNodes].sort()[0];
    }
    seen.add(parentId);
    path.push(parentId);
    const parent = byId.get(parentId);
    if (!parent) {
      return parentId;
    }
    currId = parent.id;
    parentId = parent.resumed_from_run_id || null;
  }
  return currId;
}

function buildThreadDepthMap(byId: ReadonlyMap<string, RunRecord>): Map<string, number> {
  const memo = new Map<string, number>();
  for (const [id, run] of byId) {
    if (memo.has(id)) continue;
    const seen = new Set<string>([id]);
    let depth = 0;
    let parentId = run.resumed_from_run_id || null;
    while (parentId && !seen.has(parentId)) {
      seen.add(parentId);
      depth += 1;
      const parent = byId.get(parentId);
      parentId = parent?.resumed_from_run_id || null;
    }
    memo.set(id, depth);
  }
  return memo;
}

/**
 * Return all runs belonging to `targetRun`'s `resumed_from_run_id` conversation thread,
 * ordered chronologically from Turn 1 (root) to the latest turn (tip).
 */
export function buildResumeThread(targetRun: RunRecord, allRuns: RunRecord[]): RunRecord[] {
  const byId = new Map<string, RunRecord>();
  for (const r of allRuns) {
    byId.set(r.id, r);
  }
  if (!byId.has(targetRun.id)) {
    byId.set(targetRun.id, targetRun);
  }
  const depthMap = buildThreadDepthMap(byId);
  const rootKey = getThreadRootId(targetRun, byId);
  const members: RunRecord[] = [];
  for (const r of byId.values()) {
    if (getThreadRootId(r, byId) === rootKey) {
      members.push(r);
    }
  }
  return members.sort((a, b) => {
    const depthDiff = (depthMap.get(a.id) ?? 0) - (depthMap.get(b.id) ?? 0);
    if (depthDiff !== 0) return depthDiff;
    return a.started_at.localeCompare(b.started_at) || a.id.localeCompare(b.id);
  });
}

/**
 * Return the latest non-closed turn in a thread suitable for discarding an abandoned shared worktree
 * (allows cleaning up an orphaned worktree from T1 if T2 failed and was superseded/dismissed).
 */
export function getThreadDiscardTip(targetRun: RunRecord, allRuns: RunRecord[]): RunRecord {
  const thread = buildResumeThread(targetRun, allRuns);
  for (let i = thread.length - 1; i >= 0; i--) {
    const tr = thread[i];
    const isClosedFail = (tr.status === "failed" || tr.status === "killed") && isResolvedFailedRun(tr);
    if (!isClosedFail) return tr;
  }
  return thread[thread.length - 1] ?? targetRun;
}

function threadRepRank(r: RunRecord): number {
  if (isExecutingRunStatus(r.status)) return 0;
  if (r.status === "failed" || r.status === "killed") return 1;
  if (r.status === "done") return 2;
  return 3; // queued: keep prior done avatar resting in Café Zone until queued turn acquires a slot!
}

/**
 * Collapse multi-turn `resumed_from_run_id` chains so each conversation thread renders
 * as strictly ONE representative avatar on the 2D Office floor (1 thread = 1 avatar).
 */
export function collapseRunsByThread(
  visibleRuns: RunRecord[],
  allRuns: RunRecord[] = visibleRuns,
): RunRecord[] {
  if (visibleRuns.length <= 1) return visibleRuns;
  const byId = new Map<string, RunRecord>();
  for (const r of allRuns) byId.set(r.id, r);
  for (const r of visibleRuns) byId.set(r.id, r);
  const depthMap = buildThreadDepthMap(byId);

  const grouped = new Map<string, RunRecord[]>();
  for (const r of visibleRuns) {
    const rootKey = getThreadRootId(r, byId);
    const list = grouped.get(rootKey);
    if (list) list.push(r);
    else grouped.set(rootKey, [r]);
  }

  const representatives: RunRecord[] = [];
  for (const members of grouped.values()) {
    if (members.length === 1) {
      representatives.push(members[0]);
      continue;
    }
    const sorted = [...members].sort((a, b) => {
      const rDiff = threadRepRank(a) - threadRepRank(b);
      if (rDiff !== 0) return rDiff;
      const dDiff = (depthMap.get(b.id) ?? 0) - (depthMap.get(a.id) ?? 0);
      if (dDiff !== 0) return dDiff;
      return b.started_at.localeCompare(a.started_at);
    });
    representatives.push(sorted[0]);
  }
  return representatives;
}

/**
 * Deduplicate QA & Releases branch review entries sharing the same `worktree_path`,
 * always selecting the latest non-closed tip turn for each isolated worktree
 * (never hiding a newer failed tip turn behind an older completed turn).
 */
export function dedupeWorktreeBranchRuns(runs: RunRecord[]): RunRecord[] {
  const withBranch = runs.filter((r) => Boolean(r.branch_name && r.worktree_path));
  if (withBranch.length <= 1) return withBranch;

  const byId = new Map<string, RunRecord>();
  for (const r of runs) byId.set(r.id, r);
  const depthMap = buildThreadDepthMap(byId);

  const byWorktree = new Map<string, RunRecord[]>();
  for (const r of withBranch) {
    const key = String(r.worktree_path || "").trim();
    const list = byWorktree.get(key);
    if (list) list.push(r);
    else byWorktree.set(key, [r]);
  }

  const deduped: RunRecord[] = [];
  for (const group of byWorktree.values()) {
    const sorted = [...group].sort((a, b) => {
      const aClosed = isResolvedFailedRun(a) ? 1 : 0;
      const bClosed = isResolvedFailedRun(b) ? 1 : 0;
      if (aClosed !== bClosed) return aClosed - bClosed;
      const dDiff = (depthMap.get(b.id) ?? 0) - (depthMap.get(a.id) ?? 0);
      if (dDiff !== 0) return dDiff;
      return b.started_at.localeCompare(a.started_at);
    });
    deduped.push(sorted[0]);
  }

  return deduped.sort((a, b) => b.started_at.localeCompare(a.started_at));
}

export const PENDING_MERGE_WARN_THRESHOLD = 5;

/**
 * Determine whether a single run represents a completed, unmerged worktree branch with actual file changes.
 */
export function isRunPendingMerge(run: RunRecord): boolean {
  return (
    run.status === "done" &&
    Boolean(run.worktree_path && run.worktree_path.trim() && run.branch_name && run.branch_name.trim()) &&
    Boolean(run.git_diff_stat && run.git_diff_stat.trim().length > 0) &&
    !run.merged_at &&
    !run.resolution_status
  );
}

/**
 * Return deduplicated worktree tip runs ready for review/merge (excludes active, merged, or failed-tip worktrees).
 */
export function getPendingMergeRuns(runs: RunRecord[], projectId?: string): RunRecord[] {
  const scoped = projectId ? runs.filter((r) => r.project_id === projectId) : runs;
  const mergedWorktrees = new Set<string>();
  const activeWorktrees = new Set<string>();
  for (const r of scoped) {
    const wt = (r.worktree_path || "").trim();
    if (!wt) continue;
    if (r.merged_at) mergedWorktrees.add(wt);
    if (isActiveRunStatus(r.status)) activeWorktrees.add(wt);
  }
  return dedupeWorktreeBranchRuns(scoped).filter((tip) => {
    const wt = (tip.worktree_path || "").trim();
    return Boolean(wt) && isRunPendingMerge(tip) && !mergedWorktrees.has(wt) && !activeWorktrees.has(wt);
  });
}

// The caller supplies runs already scoped to the current project. "" means all projects.
export function getMergeFilter(runs: RunRecord[], projectId: string, filterProjectId: string | null) {
  const pendingIds = new Set(getPendingMergeRuns(runs).map((run) => run.id));
  const active = filterProjectId === projectId && pendingIds.size > 0;
  let hiddenActive = 0;
  let hiddenAttention = 0;
  const visibleRuns = active ? runs.filter((run) => {
    if (pendingIds.has(run.id)) return true;
    if (isActiveRunStatus(run.status)) hiddenActive++;
    if ((run.status === "failed" || run.status === "killed") && !isResolvedFailedRun(run)) {
      hiddenAttention++;
    }
    return false;
  }) : runs;
  return { active, pendingIds, visibleRuns, hiddenActive, hiddenAttention };
}

/**
 * Compute the complete, collision-free office floor plan from runs + recent messages.
 * Guarantees:
 * - Zero coordinate stacking across ALL rooms.
 * - Strict department routing (`role_name` drives the room; `director`, `security`, and `qa` NEVER invade Development desks!).
 * - Resolved or actively-retried failed runs (`superseded`, `dismissed`, `retried`) vacate active seats immediately.
 * - Café Zone shows at most `LOUNGE_SLOTS.length` (3) cozy recent completed runs + `hiddenLoungeCount` overflow badge.
 */
export function planOfficeFloor(
  runs: RunRecord[],
  messages: AgentMessage[],
  seats: StickySeatMemory,
  nowMs: number = Date.now(),
): OfficeFloorPlan {
  const activelyRetriedIds = new Set<string>();
  for (const r of runs) {
    if (isActiveRunStatus(r.status) && r.supersedes_run_id) {
      activelyRetriedIds.add(r.supersedes_run_id);
    }
  }

  const allById = new Map<string, RunRecord>();
  for (const r of runs) allById.set(r.id, r);
  const threadKeyOf = (run: RunRecord) => getThreadRootId(run, allById);

  const rawVisibleRuns = runs.filter((r) => !isHiddenFromOfficeFloor(r, activelyRetriedIds));
  const visibleSourceRuns = collapseRunsByThread(rawVisibleRuns, runs);

  const isClosedDone = (r: RunRecord) => r.status === "done";

  const sortedAll = [...visibleSourceRuns].sort((a, b) => {
    const doneA = isClosedDone(a);
    const doneB = isClosedDone(b);
    const rank = (r: RunRecord, doneFlag: boolean) =>
      doneFlag
        ? 3
        : isExecutingRunStatus(r.status)
          ? 0
          : r.status === "failed" || r.status === "killed"
            ? 1
            : 2;
    const diff = rank(a, doneA) - rank(b, doneB);
    return diff !== 0 ? diff : b.started_at.localeCompare(a.started_at);
  });

  // Bottom cards show up to 8 recent runs (including queued runs and completed runs grouped in Café Zone)
  const cardRuns = sortedAll.slice(0, 8);

  const queuedRuns = rawVisibleRuns.filter((r) => r.status === "queued");
  // Queued runs wait for a concurrency slot without displacing the Resident Director or occupying unlit coding desks.
  const activeRuns = sortedAll.filter((r) => !isClosedDone(r) && r.status !== "queued");
  const completedRuns = sortedAll.filter((r) => isClosedDone(r));

  // Cap completed avatars on the Café Zone floor to LOUNGE_SLOTS.length (3) so they NEVER crowd or stack.
  // Executive ('director') runs never spawn clone avatars in Café Zone because the Resident/Active Director
  // is already seated in Director Office; they stay accessible in the resting overflow badge and bottom cards.
  const loungeCandidates = completedRuns.filter(
    (r) => classifyRunDepartment(r).preferredZone !== "director",
  );
  const loungeRuns = loungeCandidates.slice(0, LOUNGE_SLOTS.length);
  const hiddenLoungeCount = Math.max(0, completedRuns.length - loungeRuns.length);

  // Only route agents to Meeting Room when 2+ RUNNING agents are actively communicating
  const meetingRunIds = new Set<string>();
  const latest = messages[messages.length - 1];
  if (latest) {
    const ageMs = nowMs - new Date(latest.created_at).getTime();
    const maxWindowMs = latest.kind === "handoff" ? 12_000 : 180_000;
    if (ageMs >= 0 && ageMs < maxWindowMs) {
      const latestFromLabel = (latest.from_label || "").toLowerCase();
      const targetToken =
        latest.to_target && latest.to_target !== "all" ? latest.to_target.toLowerCase() : "";
      const matchedRunning = activeRuns.filter((run) => {
        if (run.status !== "running") return false;
        const rk = (run.role_name || "worker").toLowerCase();
        return (
          (latest.from_run_id && latest.from_run_id === run.id) ||
          (targetToken.length > 0 && (targetToken === rk || targetToken === run.id.toLowerCase())) ||
          (latestFromLabel.length > 0 && latestFromLabel.includes(rk))
        );
      });
      if (matchedRunning.length >= 2) {
        for (const r of matchedRunning.slice(0, MEETING_CHAIRS.length)) {
          meetingRunIds.add(r.id);
        }
      }
    }
  }

  let hasActiveDirectorRun = false;
  let extraDirectorRunsCount = 0;
  let extraSecurityRunsCount = 0;
  let extraQaRunsCount = 0;
  let securityUsed = 0;
  let qaUsed = 0;
  let deskBudgetRemaining = DESK_BAYS.length;
  let hiddenActiveCount = 0;

  interface PlannedItem {
    actorId: string;
    run: RunRecord;
    roleLabel: string;
    modelLabel: string;
    zone: ZoneId;
    status: TargetActor["status"];
    isInfra: boolean;
  }

  const planned: PlannedItem[] = [];

  for (const run of activeRuns) {
    const actorId = threadKeyOf(run);
    const roleLabel = formatRoleName(run.role_name);
    const modelLabel = formatModelName(run.model, run.provider);
    const cls = classifyRunDepartment(run);
    const matchesMeeting = run.status === "running" && meetingRunIds.has(run.id);

    // Strictly at most 1 Director avatar across the entire office — NEVER clone a 2nd Director into Development!
    if (cls.preferredZone === "director") {
      if (!hasActiveDirectorRun) {
        hasActiveDirectorRun = true;
        planned.push({
          actorId,
          run,
          roleLabel,
          modelLabel,
          zone: matchesMeeting ? "meeting" : "director",
          status: matchesMeeting ? "meeting" : run.status,
          isInfra: false,
        });
      } else {
        extraDirectorRunsCount++;
      }
      continue;
    }

    if (matchesMeeting) {
      planned.push({
        actorId,
        run,
        roleLabel,
        modelLabel,
        zone: "meeting",
        status: "meeting",
        isInfra: cls.isInfra,
      });
      continue;
    }

    // Strictly keep Security & QA inside their own department rooms — NEVER spill them into Development desks!
    if (cls.preferredZone === "security") {
      if (securityUsed < SECURITY_SLOTS.length) {
        securityUsed++;
        planned.push({
          actorId,
          run,
          roleLabel,
          modelLabel,
          zone: "security",
          status: run.status,
          isInfra: false,
        });
      } else {
        extraSecurityRunsCount++;
      }
      continue;
    }

    if (cls.preferredZone === "qa") {
      if (qaUsed < QA_SLOTS.length) {
        qaUsed++;
        planned.push({
          actorId,
          run,
          roleLabel,
          modelLabel,
          zone: "qa",
          status: run.status,
          isInfra: false,
        });
      } else {
        extraQaRunsCount++;
      }
      continue;
    }

    // Development (frontend, backend, architect, infra, reviewer, worker)
    if (deskBudgetRemaining > 0) {
      deskBudgetRemaining--;
      planned.push({
        actorId,
        run,
        roleLabel,
        modelLabel,
        zone: "desk",
        status: run.status,
        isInfra: cls.isInfra,
      });
    } else {
      hiddenActiveCount++;
    }
  }

  for (const run of loungeRuns) {
    const cls = classifyRunDepartment(run);
    planned.push({
      actorId: threadKeyOf(run),
      run,
      roleLabel: formatRoleName(run.role_name),
      modelLabel: formatModelName(run.model, run.provider),
      zone: "lounge",
      status: "done",
      isInfra: cls.isInfra,
    });
  }

  // Prune stale sticky seat memories (keyed by stable thread root ID so agents keep their desk & identity across turns!)
  for (const id of Object.keys(seats.desk)) {
    const p = planned.find((x) => x.actorId === id);
    if (!p || (p.zone !== "desk" && p.zone !== "meeting")) delete seats.desk[id];
  }
  for (const id of Object.keys(seats.security)) {
    const p = planned.find((x) => x.actorId === id);
    if (!p || p.zone !== "security") delete seats.security[id];
  }
  for (const id of Object.keys(seats.qa)) {
    const p = planned.find((x) => x.actorId === id);
    if (!p || p.zone !== "qa") delete seats.qa[id];
  }
  for (const id of Object.keys(seats.lounge)) {
    const p = planned.find((x) => x.actorId === id);
    if (!p || p.zone !== "lounge") delete seats.lounge[id];
  }
  for (const id of Object.keys(seats.meeting)) {
    const p = planned.find((x) => x.actorId === id);
    if (!p || p.zone !== "meeting") delete seats.meeting[id];
  }

  // Keep a developer's desk reserved while they briefly visit the Meeting Room
  const activeIdSet = new Set(planned.map((p) => p.actorId));
  const reservedDeskIndices = new Set<number>();
  for (const p of planned) {
    if (
      p.zone === "meeting" &&
      typeof seats.desk[p.actorId] === "number" &&
      activeIdSet.has(p.actorId)
    ) {
      reservedDeskIndices.add(seats.desk[p.actorId]);
    }
  }

  const deskMap = allocateStickyStrict(
    planned
      .filter((p) => p.zone === "desk")
      .map((p) => ({
        id: p.actorId,
        preferredOrder: p.isInfra ? INFRA_PREFERRED_DESK_ORDER : DEFAULT_DESK_ORDER,
      })),
    seats.desk,
    DESK_BAYS.length,
    reservedDeskIndices,
  );
  const securityMap = allocateStickyStrict(
    planned.filter((p) => p.zone === "security").map((p) => ({ id: p.actorId })),
    seats.security,
    SECURITY_SLOTS.length,
  );
  const qaMap = allocateStickyStrict(
    planned.filter((p) => p.zone === "qa").map((p) => ({ id: p.actorId })),
    seats.qa,
    QA_SLOTS.length,
  );
  const meetingMap = allocateStickyStrict(
    planned.filter((p) => p.zone === "meeting").map((p) => ({ id: p.actorId })),
    seats.meeting,
    MEETING_CHAIRS.length,
  );
  const loungeMap = allocateStickyStrict(
    planned.filter((p) => p.zone === "lounge").map((p) => ({ id: p.actorId })),
    seats.lounge,
    LOUNGE_SLOTS.length,
  );

  const occDesks = new Set<number>();
  const targetActors: TargetActor[] = [];

  for (const item of planned) {
    const { actorId, run, roleLabel, modelLabel, zone, status, isInfra } = item;
    if (zone === "meeting") {
      const idx = meetingMap[actorId];
      if (idx === undefined) continue;
      targetActors.push({
        id: actorId,
        run,
        provider: run.provider,
        roleLabel,
        modelLabel,
        taskTitle: run.task_title,
        status,
        zone,
        target: MEETING_CHAIRS[idx],
        isInfra,
      });
    } else if (zone === "director") {
      targetActors.push({
        id: actorId,
        run,
        provider: run.provider,
        roleLabel,
        modelLabel,
        taskTitle: run.task_title,
        status,
        zone,
        target: DIRECTOR_SLOT,
        isInfra: false,
      });
    } else if (zone === "security") {
      const idx = securityMap[actorId];
      if (idx === undefined) continue;
      targetActors.push({
        id: actorId,
        run,
        provider: run.provider,
        roleLabel,
        modelLabel,
        taskTitle: run.task_title,
        status,
        zone,
        target: SECURITY_SLOTS[idx],
        isInfra: false,
      });
    } else if (zone === "qa") {
      const idx = qaMap[actorId];
      if (idx === undefined) continue;
      targetActors.push({
        id: actorId,
        run,
        provider: run.provider,
        roleLabel,
        modelLabel,
        taskTitle: run.task_title,
        status,
        zone,
        target: QA_SLOTS[idx],
        isInfra: false,
      });
    } else if (zone === "lounge") {
      const idx = loungeMap[actorId];
      if (idx === undefined) continue;
      targetActors.push({
        id: actorId,
        run,
        provider: run.provider,
        roleLabel,
        modelLabel,
        taskTitle: run.task_title,
        status,
        zone,
        target: LOUNGE_SLOTS[idx],
        isInfra,
      });
    } else {
      const bayIndex = deskMap[actorId];
      if (bayIndex === undefined) continue;
      if (status === "running" || status === "starting") {
        occDesks.add(bayIndex);
      }
      targetActors.push({
        id: actorId,
        run,
        provider: run.provider,
        roleLabel,
        modelLabel,
        taskTitle: run.task_title,
        status,
        zone,
        target: DESK_BAYS[bayIndex].seat,
        isInfra,
      });
    }
  }

  const infraActive = targetActors.some(
    (a) => a.isInfra && (a.status === "running" || a.status === "starting" || a.status === "meeting"),
  );
  const activeRunningCount = activeRuns.filter((r) => isExecutingRunStatus(r.status)).length;

  return {
    targetActors,
    cardRuns,
    occupiedDeskIndices: Array.from(occDesks).sort((a, b) => a - b),
    hasActiveDirectorRun,
    extraDirectorRunsCount,
    extraSecurityRunsCount,
    extraQaRunsCount,
    infraActive,
    hiddenLoungeCount,
    hiddenActiveCount,
    activeRunningCount,
    queuedRunsCount: queuedRuns.length,
  };
}
