import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  assignDistinctAppearances,
  computeCacheHitPct,
  explainLessonPlain,
  formatDurationMs,
  formatLastActivity,
  formatRoleName,
  formatRunDuration,
  formatUsageSummaryLine,
  getRunOutcome,
  getAgentAppearance,
  resolveDayPhase,
} from "../src/officeData.ts";
import { localizeKanbanColumn, OFFICE_ROOM_PLAQUES } from "../src/i18n/core.ts";
import {
  DESK_BAYS,
  DIRECTOR_SLOT,
  LOUNGE_SLOTS,
  MEETING_CHAIRS,
  MIN_PERSONAL_SPACE_X,
  MIN_PERSONAL_SPACE_Y,
  NAMEPLATE_HALF_W,
  QA_NPC_POS,
  QA_SLOTS,
  ROOM_BOUNDS,
  SECURITY_NPC_POS,
  SECURITY_SLOTS,
  buildResumeThread,
  buildWalkPath,
  classifyRunDepartment,
  collapseRunsByThread,
  createEmptySeatMemory,
  dedupeWorktreeBranchRuns,
  getPendingMergeRuns,
  getMergeFilter,
  getRunStatusTone,
  getThreadDiscardTip,
  getThreadRootId,
  isActiveRunStatus,
  isHiddenFromOfficeFloor,
  isResolvedFailedRun,
  isRunPendingMerge,
  planOfficeFloor,
  type Point,
  type ZoneId,
} from "../src/officeLayout.ts";
import type { AgentMessage, RunRecord } from "../src/types.ts";

function makeRun(overrides: Partial<RunRecord> = {}): RunRecord {
  const id = overrides.id || `run_${Math.random().toString(36).slice(2, 10)}`;
  return {
    id,
    project_id: "prj_acme",
    project_name: "AcmeApp",
    root_run_id: id,
    parent_run_id: null,
    depth: 0,
    call_chain: ["agy"],
    caller_label: "Director",
    role_name: "backend",
    provider: "agy",
    model: "gemini-4-neon-xhigh",
    effort: null,
    mode: "auto",
    isolation: "worktree",
    origin: "delegated",
    autonomy_profile: "project_autonomous",
    billing_type: "subscription",
    provider_session_id: null,
    task_title: "Tarea de prueba",
    prompt: "",
    command_preview: "",
    status: "running",
    kanban_column: null,
    archived_from_office: 0,
    base_branch: "main",
    base_commit: null,
    worktree_path: null,
    branch_name: null,
    pid: null,
    exit_code: null,
    input_tokens: 0,
    output_tokens: 0,
    cached_tokens: 0,
    cost_usd: 0,
    estimated_equivalent_usd: 0,
    cost_source: "estimated_equivalent",
    duration_ms: 1000,
    started_at: "2026-12-16T09:00:00.000Z",
    finished_at: null,
    summary: "",
    git_diff_stat: "",
    git_diff: "",
    error_message: "",
    ...overrides,
  };
}

function assertNameplateInsideRoom(pt: Point, zone: ZoneId, label: string) {
  const room = ROOM_BOUNDS[zone];
  const left = pt.x - NAMEPLATE_HALF_W;
  const right = pt.x + NAMEPLATE_HALF_W;
  const bottom = pt.y + 62; // accounts for wrapped 2-line long model name
  assert.ok(
    left >= room.x,
    `${label}: nameplate left (${left}) overflows left wall of ${zone} (${room.x})`,
  );
  assert.ok(
    right <= room.x + room.width,
    `${label}: nameplate right (${right}) overflows right wall of ${zone} (${room.x + room.width})`,
  );
  assert.ok(
    bottom <= room.y + room.height,
    `${label}: nameplate bottom (${bottom}) overflows bottom wall of ${zone} (${room.y + room.height})`,
  );
}

function assertNoPairwiseOverlap(points: Point[], context: string) {
  for (let i = 0; i < points.length; i++) {
    for (let j = i + 1; j < points.length; j++) {
      const dx = Math.abs(points[i].x - points[j].x);
      const dy = Math.abs(points[i].y - points[j].y);
      assert.ok(
        dx >= MIN_PERSONAL_SPACE_X || dy >= MIN_PERSONAL_SPACE_Y,
        `${context}: slot ${i} (${points[i].x},${points[i].y}) overlaps slot ${j} (${points[j].x},${points[j].y}) — Δx=${dx}, Δy=${dy}`,
      );
    }
  }
}

describe("Department-first office routing", () => {
  it("routes AcmeApp direct frontend run (origin='director') to Development, NEVER Director's office", () => {
    const run = makeRun({
      id: "run_075f7b3721",
      role_name: "frontend",
      origin: "director",
      isolation: "external",
      task_title: "Rediseño tabla/controles Dashboard + cache-busting CSS Admin",
      status: "running",
    });

    const cls = classifyRunDepartment(run);
    assert.equal(cls.preferredZone, "desk");

    const plan = planOfficeFloor([run], [], createEmptySeatMemory("prj_acme"));
    assert.equal(plan.hasActiveDirectorRun, false);
    assert.equal(plan.targetActors.length, 1);
    assert.equal(plan.targetActors[0].zone, "desk");
  });

  it("routes architect, backend, frontend, reviewer, and infra to Development (never stealing Director chair)", () => {
    for (const role_name of ["architect", "backend", "frontend", "reviewer", "infra", "devops", "docker"]) {
      for (const origin of ["delegated", "director", "subagent"] as const) {
        const run = makeRun({ role_name, origin, status: "running" });
        const cls = classifyRunDepartment(run);
        assert.equal(
          cls.preferredZone,
          "desk",
          `role=${role_name} origin=${origin} must route to Development (desk), got ${cls.preferredZone}`,
        );
      }
    }
  });

  it("seats Infra/DevOps at DESK 03 beside the Development Server Rack and lights infraActive", () => {
    const run = makeRun({
      id: "run_infra",
      role_name: "infra",
      origin: "director",
      task_title: "Docker Compose Postgres + Redis + Web API",
      status: "running",
    });
    const plan = planOfficeFloor([run], [], createEmptySeatMemory("prj_acme"));
    assert.equal(plan.hasActiveDirectorRun, false);
    assert.equal(plan.infraActive, true);
    assert.equal(plan.targetActors[0].zone, "desk");
    assert.deepEqual(plan.targetActors[0].target, DESK_BAYS[2].seat);
  });

  it("routes only true executive director runs to Director Office (replacing resident Director)", () => {
    const dirRun = makeRun({
      id: "run_dir",
      role_name: "director",
      origin: "director",
      status: "running",
    });
    const plan = planOfficeFloor([dirRun], [], createEmptySeatMemory("prj_acme"));
    assert.equal(plan.hasActiveDirectorRun, true);
    assert.equal(plan.targetActors[0].zone, "director");
    assert.deepEqual(plan.targetActors[0].target, DIRECTOR_SLOT);
  });

  it("routes security and qa to their own departments even when origin='director'", () => {
    const secRun = makeRun({ id: "r_sec", role_name: "security", origin: "director", status: "running" });
    const qaRun = makeRun({ id: "r_qa", role_name: "qa", origin: "director", status: "running" });
    const plan = planOfficeFloor([secRun, qaRun], [], createEmptySeatMemory("prj_acme"));
    assert.equal(plan.hasActiveDirectorRun, false);
    assert.equal(plan.targetActors.find((a) => a.id === "r_sec")?.zone, "security");
    assert.equal(plan.targetActors.find((a) => a.id === "r_qa")?.zone, "qa");
  });

  it("NEVER clones multiple Director runs into Development desks or Café Zone", () => {
    const runs: RunRecord[] = [
      makeRun({
        id: "dir_umbrella",
        role_name: "director",
        origin: "director",
        status: "running",
        started_at: "2026-12-16T14:33:20Z",
      }),
      makeRun({
        id: "dir_extra_1",
        role_name: "director",
        origin: "director",
        status: "running",
        started_at: "2026-12-16T14:34:01Z",
      }),
      makeRun({
        id: "dir_done_1",
        role_name: "director",
        origin: "director",
        status: "done",
        kanban_column: "done",
        started_at: "2026-12-16T14:30:00Z",
      }),
      makeRun({
        id: "dir_done_2",
        role_name: "director",
        origin: "director",
        status: "done",
        kanban_column: "done",
        started_at: "2026-12-16T14:25:00Z",
      }),
      makeRun({
        id: "qa_done",
        role_name: "qa",
        origin: "subagent",
        status: "done",
        kanban_column: "done",
        started_at: "2026-12-16T14:20:00Z",
      }),
    ];

    const plan = planOfficeFloor(runs, [], createEmptySeatMemory("prj_acme"));
    assert.equal(plan.hasActiveDirectorRun, true);
    assert.equal(plan.extraDirectorRunsCount, 1);

    // Zero Director clones in Development or Café Zone
    assert.equal(plan.targetActors.filter((a) => a.zone === "desk").length, 0);
    assert.equal(plan.targetActors.filter((a) => a.zone === "director").length, 1);
    const loungeActors = plan.targetActors.filter((a) => a.zone === "lounge");
    assert.equal(loungeActors.length, 1);
    assert.equal(loungeActors[0].id, "qa_done");
    // Completed director runs are still counted in history badge & visible in bottom cards
    assert.equal(plan.hiddenLoungeCount, 2);
    assert.equal(plan.cardRuns.length, 5);
  });

  it("computes live elapsed duration for running external runs with duration_ms=0", () => {
    const now = Date.parse("2026-12-16T14:36:25.000Z");
    const runningExternal = makeRun({
      id: "ext_run",
      status: "running",
      duration_ms: 0,
      started_at: "2026-12-16T14:33:20.000Z",
    });
    assert.equal(formatRunDuration(runningExternal, now), "3m 5s");

    const finishedRun = makeRun({
      id: "fin_run",
      status: "done",
      duration_ms: 14_500,
      started_at: "2026-12-16T14:33:20.000Z",
    });
    assert.equal(formatRunDuration(finishedRun, now), "14.5s");

    // Running task that waited 2m in queue uses execution_started_at for live execution clock
    const queuedThenRunning = makeRun({
      id: "q_run",
      status: "running",
      duration_ms: 0,
      started_at: "2026-12-16T14:33:20.000Z",
      execution_started_at: "2026-12-16T14:35:20.000Z",
    });
    assert.equal(formatRunDuration(queuedThenRunning, now), "1m 5s");
    assert.equal(formatDurationMs(162_000), "2m 42s");
  });
});

describe("Spatial & personal space invariants across all rooms", () => {
  it("keeps all nameplates inside their room bounds and enforces personal space pairwise", () => {
    assertNameplateInsideRoom(DIRECTOR_SLOT, "director", "DIRECTOR_SLOT");

    MEETING_CHAIRS.forEach((pt, i) => assertNameplateInsideRoom(pt, "meeting", `MEETING_CHAIRS[${i}]`));
    assertNoPairwiseOverlap(MEETING_CHAIRS, "MEETING_CHAIRS");

    SECURITY_SLOTS.forEach((pt, i) => assertNameplateInsideRoom(pt, "security", `SECURITY_SLOTS[${i}]`));
    assertNoPairwiseOverlap(SECURITY_SLOTS, "SECURITY_SLOTS");

    DESK_BAYS.forEach((b, i) => assertNameplateInsideRoom(b.seat, "desk", `DESK_BAYS[${i}]`));
    assertNoPairwiseOverlap(
      DESK_BAYS.map((b) => b.seat),
      "DESK_BAYS",
    );

    QA_SLOTS.forEach((pt, i) => assertNameplateInsideRoom(pt, "qa", `QA_SLOTS[${i}]`));
    assertNoPairwiseOverlap(QA_SLOTS, "QA_SLOTS");

    LOUNGE_SLOTS.forEach((pt, i) => assertNameplateInsideRoom(pt, "lounge", `LOUNGE_SLOTS[${i}]`));
    assertNoPairwiseOverlap(LOUNGE_SLOTS, "LOUNGE_SLOTS");
  });

  it("keeps active Security and QA seats clearly separated from resident NPCs", () => {
    const secSeat = SECURITY_SLOTS[0];
    assert.ok(secSeat.x - SECURITY_NPC_POS.x >= 120, "Security agent too close to Security NPC");
    assert.ok(
      secSeat.x - NAMEPLATE_HALF_W > SECURITY_NPC_POS.x + 15,
      "Security agent nameplate overlaps Security NPC body",
    );

    const qaSeat = QA_SLOTS[0];
    assert.ok(QA_NPC_POS.x - qaSeat.x >= 108, "QA agent too close to QA NPC");
    assert.ok(
      qaSeat.x + NAMEPLATE_HALF_W < QA_NPC_POS.x - 15,
      "QA agent nameplate overlaps QA NPC body",
    );
  });

  it("caps AcmeApp's 7 completed runs in Café Zone to 3 spaced avatars + 4 history badge with ZERO stacking", () => {
    const runs: RunRecord[] = [
      makeRun({
        id: "run_active_fe",
        role_name: "frontend",
        origin: "director",
        status: "running",
        started_at: "2026-12-16T09:24:53Z",
      }),
      ...Array.from({ length: 7 }, (_, i) =>
        makeRun({
          id: `run_done_${i}`,
          role_name: i % 2 === 0 ? "backend" : "security",
          status: "done",
          kanban_column: "done",
          started_at: `2026-12-16T0${8 - i}:00:00Z`,
        }),
      ),
    ];

    const plan = planOfficeFloor(runs, [], createEmptySeatMemory("prj_acme"));
    assert.equal(plan.hasActiveDirectorRun, false);
    assert.equal(plan.hiddenLoungeCount, 4);
    assert.equal(plan.cardRuns.length, 8);

    const loungeActors = plan.targetActors.filter((a) => a.zone === "lounge");
    assert.equal(loungeActors.length, LOUNGE_SLOTS.length);
    assertNoPairwiseOverlap(
      plan.targetActors.map((a) => a.target),
      "AcmeApp floor",
    );
  });

  it("NEVER stacks two avatars onto the same coordinates even under extreme overload", () => {
    const runs: RunRecord[] = [
      makeRun({ id: "dir1", role_name: "director", status: "running", started_at: "2026-12-16T10:20:00Z" }),
      makeRun({ id: "dir2", role_name: "director", status: "running", started_at: "2026-12-16T10:19:00Z" }),
      makeRun({ id: "sec1", role_name: "security", status: "running", started_at: "2026-12-16T10:18:00Z" }),
      makeRun({ id: "sec2", role_name: "security", status: "running", started_at: "2026-12-16T10:17:00Z" }),
      makeRun({ id: "qa1", role_name: "qa", status: "running", started_at: "2026-12-16T10:16:00Z" }),
      makeRun({ id: "qa2", role_name: "qa", status: "running", started_at: "2026-12-16T10:15:00Z" }),
      ...Array.from({ length: 8 }, (_, i) =>
        makeRun({
          id: `dev_${i}`,
          role_name: i % 2 === 0 ? "frontend" : "backend",
          status: "running",
          started_at: `2026-12-16T10:${String(14 - i).padStart(2, "0")}:00Z`,
        }),
      ),
      ...Array.from({ length: 10 }, (_, i) =>
        makeRun({
          id: `done_${i}`,
          role_name: "worker",
          status: "done",
          kanban_column: "done",
          started_at: `2026-12-16T09:${String(50 - i).padStart(2, "0")}:00Z`,
        }),
      ),
    ];

    const plan = planOfficeFloor(runs, [], createEmptySeatMemory("overload"));
    assert.equal(plan.hiddenLoungeCount, 7);
    assert.equal(plan.extraDirectorRunsCount, 1);
    assert.equal(plan.extraSecurityRunsCount, 1);
    assert.equal(plan.extraQaRunsCount, 1);
    assert.ok(plan.hiddenActiveCount > 0, "Overflow active runs must be counted rather than stacked");

    // Strictly at most 1 Director, 1 Security, and 1 QA avatar across the ENTIRE office (NEVER spilled to Development!)
    const directorActors = plan.targetActors.filter((a) => a.run.role_name === "director");
    assert.equal(directorActors.length, 1);
    assert.equal(directorActors[0].zone, "director");

    const securityActors = plan.targetActors.filter((a) => a.run.role_name === "security");
    assert.equal(securityActors.length, 1);
    assert.equal(securityActors[0].zone, "security");

    const qaActors = plan.targetActors.filter((a) => a.run.role_name === "qa");
    assert.equal(qaActors.length, 1);
    assert.equal(qaActors[0].zone, "qa");

    // Development desks only host development roles (never security/qa/director)
    const deskActors = plan.targetActors.filter((a) => a.zone === "desk");
    assert.ok(
      deskActors.every((a) => a.run.role_name === "frontend" || a.run.role_name === "backend"),
      "Security/QA/Director must NEVER spill into Development desks",
    );

    // Verify 100% unique (x, y) coordinates & personal space within every room
    const coordKeys = new Set(plan.targetActors.map((a) => `${a.target.x},${a.target.y}`));
    assert.equal(coordKeys.size, plan.targetActors.length, "Duplicate coordinates detected!");

    const byZone = new Map<ZoneId, Point[]>();
    for (const actor of plan.targetActors) {
      const arr = byZone.get(actor.zone) || [];
      arr.push(actor.target);
      byZone.set(actor.zone, arr);
    }
    for (const [zone, pts] of byZone.entries()) {
      assertNoPairwiseOverlap(pts, `overload/${zone}`);
    }
  });

  it("seats 2-agent meetings diagonally across the conference table and walks around the table", () => {
    const now = new Date("2026-12-16T10:30:00.000Z");
    const runs = [
      makeRun({ id: "fe", role_name: "frontend", status: "running", started_at: "2026-12-16T10:25:00Z" }),
      makeRun({ id: "be", role_name: "backend", status: "running", started_at: "2026-12-16T10:26:00Z" }),
    ];
    const messages: AgentMessage[] = [
      {
        id: "msg_1",
        root_run_id: "fe",
        from_run_id: "fe",
        from_label: "Frontend",
        to_target: "backend",
        kind: "note",
        body: "Confirmando esquema JSON",
        created_at: new Date(now.getTime() - 10_000).toISOString(),
      },
    ];

    const plan = planOfficeFloor(runs, messages, createEmptySeatMemory("meeting"), now.getTime());
    const meetingActors = plan.targetActors.filter((a) => a.zone === "meeting");
    assert.equal(meetingActors.length, 2);
    assert.ok(
      Math.abs(meetingActors[0].target.x - meetingActors[1].target.x) >= 190 &&
        Math.abs(meetingActors[0].target.y - meetingActors[1].target.y) >= 95,
      "2-agent meeting must sit diagonally across the table",
    );

    // Path from top-left chair to Development must walk around the conference table (x: 508..724, y: 150..196)
    const path = buildWalkPath(MEETING_CHAIRS[0], "meeting", DESK_BAYS[0].seat, "desk");
    const full = [MEETING_CHAIRS[0], ...path];
    for (let i = 0; i < full.length - 1; i++) {
      const a = full[i];
      const b = full[i + 1];
      const midX = (a.x + b.x) / 2;
      const midY = (a.y + b.y) / 2;
      const cutsTable = midX > 508 && midX < 724 && midY > 150 && midY < 196;
      assert.equal(
        cutsTable,
        false,
        `Segment (${a.x},${a.y})->(${b.x},${b.y}) cuts straight through the conference table!`,
      );
    }
  });

  it("removes superseded and dismissed failed runs from active office desks while keeping unresolved failures visible", () => {
    const failedSuperseded = makeRun({
      id: "run_fail_sup",
      role_name: "security",
      status: "failed",
      resolution_status: "superseded",
      superseded_by_run_id: "run_retry_ok",
    });
    const failedDismissed = makeRun({
      id: "run_fail_dis",
      role_name: "backend",
      status: "failed",
      resolution_status: "dismissed",
    });
    const failedActive = makeRun({
      id: "run_fail_open",
      role_name: "frontend",
      status: "failed",
      kanban_column: "done", // Legacy failed run previously moved to 'done' must NOT be treated as completed!
      resolution_status: null,
    });
    const retryDone = makeRun({
      id: "run_retry_ok",
      role_name: "security",
      status: "done",
    });

    assert.equal(isResolvedFailedRun(failedSuperseded), true);
    assert.equal(isResolvedFailedRun(failedDismissed), true);
    assert.equal(isResolvedFailedRun(failedActive), false);
    assert.equal(isResolvedFailedRun(retryDone), false);

    const plan = planOfficeFloor(
      [failedSuperseded, failedDismissed, failedActive, retryDone],
      [],
      createEmptySeatMemory("resolved_failures"),
    );
    const actorIds = new Set(plan.targetActors.map((a) => a.id));
    assert.equal(actorIds.has("run_fail_sup"), false);
    assert.equal(actorIds.has("run_fail_dis"), false);
    assert.equal(actorIds.has("run_fail_open"), true);
    assert.equal(actorIds.has("run_retry_ok"), true);
    const failActor = plan.targetActors.find((a) => a.id === "run_fail_open");
    assert.equal(failActor?.status, "failed");
    assert.equal(failActor?.zone, "desk");

    // A running task with stale `kanban_column: "done"` MUST stay on an active desk, never Café Zone!
    const runningStaleCol = makeRun({
      id: "run_running_stale",
      role_name: "backend",
      status: "running",
      kanban_column: "done",
    });
    const plan2 = planOfficeFloor([runningStaleCol], [], createEmptySeatMemory("running_stale"));
    const runningActor = plan2.targetActors.find((a) => a.id === "run_running_stale");
    assert.equal(runningActor?.status, "running");
    assert.equal(runningActor?.zone, "desk");
  });

  it("hides retried QA/Security failures from the office floor and NEVER spills QA or Security into Development", () => {
    // Exact reproduction of observed bug: failed QA run_d436958588 with active substitute run_dadeb41c09
    const failedQaRetried = makeRun({
      id: "run_d436958588",
      role_name: "qa",
      task_title: "Auditoría QA: tareas atascadas, duplicadas y UI Kanban",
      status: "failed",
      resolution_status: "retried",
      started_at: "2026-12-17T12:34:57Z",
    });
    const activeQaSub = makeRun({
      id: "run_dadeb41c09",
      role_name: "qa",
      task_title: "Auditoría QA UI: Kanban, Inspector y estados resueltos",
      status: "running",
      supersedes_run_id: "run_d436958588",
      started_at: "2026-12-17T12:40:11Z",
    });
    // Also test a failed run whose resolution_status is still null while a live substitute points to it
    const failedSecWithLiveSub = makeRun({
      id: "run_sec_old",
      role_name: "security",
      status: "failed",
      resolution_status: null,
      started_at: "2026-12-17T12:30:00Z",
    });
    const activeSecSub = makeRun({
      id: "run_sec_new",
      role_name: "security",
      status: "running",
      supersedes_run_id: "run_sec_old",
      started_at: "2026-12-17T12:35:00Z",
    });

    assert.equal(isHiddenFromOfficeFloor(failedQaRetried), true);

    const plan = planOfficeFloor(
      [failedQaRetried, activeQaSub, failedSecWithLiveSub, activeSecSub],
      [],
      createEmptySeatMemory("qa_retry_repro"),
    );

    // Only the live substitutes occupy QA & Security; zero failed ghosts; zero avatars in Development
    assert.equal(plan.targetActors.length, 2);
    assert.equal(plan.targetActors.find((a) => a.id === "run_dadeb41c09")?.zone, "qa");
    assert.equal(plan.targetActors.find((a) => a.id === "run_sec_new")?.zone, "security");
    assert.equal(plan.targetActors.filter((a) => a.zone === "desk").length, 0);
    assert.equal(plan.extraQaRunsCount, 0);
    assert.equal(plan.extraSecurityRunsCount, 0);
    assert.equal(plan.activeRunningCount, 2);

    // When 2 genuine QA runs and 2 genuine Security runs are active simultaneously, extras stay in their room counters
    const planParallel = planOfficeFloor(
      [
        makeRun({ id: "qa_a", role_name: "qa", status: "running", started_at: "2026-12-17T13:01:00Z" }),
        makeRun({ id: "qa_b", role_name: "qa", status: "running", started_at: "2026-12-17T13:00:00Z" }),
        makeRun({ id: "sec_a", role_name: "security", status: "running", started_at: "2026-12-17T13:01:00Z" }),
        makeRun({ id: "sec_b", role_name: "security", status: "failed", started_at: "2026-12-17T13:00:00Z" }),
      ],
      [],
      createEmptySeatMemory("qa_sec_parallel"),
    );
    assert.equal(planParallel.targetActors.filter((a) => a.zone === "desk").length, 0);
    assert.equal(planParallel.targetActors.filter((a) => a.zone === "qa").length, 1);
    assert.equal(planParallel.targetActors.filter((a) => a.zone === "security").length, 1);
    assert.equal(planParallel.extraQaRunsCount, 1);
    assert.equal(planParallel.extraSecurityRunsCount, 1);
    // activeRunningCount counts only truly running runs (3 running, excludes failed sec_b)
    assert.equal(planParallel.activeRunningCount, 3);
  });

  it("computes cache hit percentage cleanly in [0..100] for both normalized and legacy unnormalized runs", () => {
    // Legacy agy run where cached_tokens > input_tokens (46171 uncached, 255324 cached -> 85%, NEVER 553%)
    assert.equal(computeCacheHitPct(46171, 255324), 85);
    // Normalized run where input_tokens includes cached_tokens (301495 total input, 255324 cached -> 85%)
    assert.equal(computeCacheHitPct(301495, 255324), 85);
    // Zero cache or zero tokens
    assert.equal(computeCacheHitPct(10000, 0), 0);
    assert.equal(computeCacheHitPct(0, 0), 0);

    const legacyLine = formatUsageSummaryLine({
      billing_type: "subscription",
      input_tokens: 46171,
      output_tokens: 1277,
      cached_tokens: 255324,
      cost_usd: 0,
      estimated_equivalent_usd: 0.054,
    });
    assert.ok(legacyLine.includes("85% caché"), `Expected 85% caché, got: ${legacyLine}`);
    assert.ok(!legacyLine.includes("553%"), `Must never show >100% cache ratio: ${legacyLine}`);
  });

  it("assigns distinct outfits by role and diversifies characters sharing the same provider/role", () => {
    const director = getAgentAppearance({ id: "run_dir", roleName: "director", provider: "agy", model: "gemini-4-neon-xhigh" });
    const architect = getAgentAppearance({ id: "run_d61b50dc9c", roleName: "architect", provider: "agy", model: "claude-sonnet-5-5-high" });
    const qa1 = getAgentAppearance({ id: "run_dadeb41c09", roleName: "qa", provider: "agy", model: "gemini-4-neon-high" });
    const qa2 = getAgentAppearance({ id: "run_25aaa65575", roleName: "qa", provider: "agy", model: "gemini-4-neon-high" });
    const sec = getAgentAppearance({ id: "run_e1731a8a41", roleName: "security", provider: "agy", model: "claude-opus-5-5-high" });

    assert.equal(director.outfit, "executive");
    assert.equal(director.accessory, "crown");
    assert.equal(architect.outfit, "architect");
    assert.equal(qa1.outfit, "qa_lab");
    assert.equal(sec.outfit, "security_soc");

    // Same provider (`agy`) & same role (`qa`) still produce distinct character appearance
    assert.notDeepEqual(qa1, qa2, "Two QA runs on the same provider must not look identical");
    // Deterministic across repeated calls
    assert.deepEqual(
      qa1,
      getAgentAppearance({ id: "run_dadeb41c09", roleName: "qa", provider: "agy", model: "gemini-4-neon-high" }),
    );
  });

  it("assignDistinctAppearances eliminates hair, clothing color, and accessory collisions across a 10-agent office scene", () => {
    const scene = [
      { id: "__resident_director__", roleName: "director", provider: "agy", model: "gemini-4-neon-high" },
      { id: "run_dev_1", roleName: "backend", provider: "agy", model: "gemini-4-neon-high" },
      { id: "run_dev_2", roleName: "backend", provider: "agy", model: "gemini-4-neon-high" },
      { id: "run_dev_3", roleName: "frontend", provider: "codex", model: "gpt-6.3-astra" },
      { id: "run_dev_4", roleName: "worker", provider: "agy", model: "gemini-4-neon-high" },
      { id: "run_reviewer", roleName: "reviewer", provider: "claude", model: "claude-sonnet-5.5" },
      { id: "run_arch", roleName: "architect", provider: "agy", model: "claude-opus-5.5" },
      { id: "run_sec", roleName: "security", provider: "codex", model: "gpt-6.3-astra" },
      { id: "run_qa_1", roleName: "qa", provider: "agy", model: "gemini-4-neon-high" },
      { id: "run_qa_2", roleName: "qa", provider: "agy", model: "gemini-4-neon-high" },
    ];

    const first = assignDistinctAppearances(scene);
    const second = assignDistinctAppearances(scene);
    const shuffled = assignDistinctAppearances([...scene].reverse());

    // Exact determinism regardless of call count or input order (walking/re-sorting never mutates looks)
    assert.deepEqual(first, second);
    assert.deepEqual(first, shuffled);

    const list = scene.map((item) => first[item.id]);
    assert.equal(list.length, 10);

    // Role archetypes remain intact
    assert.equal(first.__resident_director__.outfit, "executive");
    assert.equal(first.__resident_director__.accessory, "crown");
    assert.equal(first.run_arch.outfit, "architect");
    assert.equal(first.run_sec.outfit, "security_soc");
    assert.equal(first.run_qa_1.outfit, "qa_lab");
    assert.equal(first.run_qa_2.outfit, "qa_lab");

    // 10/10 unique combinations
    const uniqueCombos = new Set(list.map((a) => JSON.stringify(a)));
    assert.equal(uniqueCombos.size, 10, "All 10 characters must have unique combined appearances");

    // 0 repeated hairStyle across all 10 characters
    const uniqueHairStyles = new Set(list.map((a) => a.hairStyle));
    assert.equal(uniqueHairStyles.size, 10, "Zero repeated hair styles across 10 characters");

    // 0 repeated topColor among non-uniform characters (excluding executive & qa_lab)
    const nonUniform = list.filter((a) => a.outfit !== "executive" && a.outfit !== "qa_lab");
    assert.equal(nonUniform.length, 7);
    const uniqueTopColors = new Set(nonUniform.map((a) => a.topColor));
    assert.equal(
      uniqueTopColors.size,
      nonUniform.length,
      "Zero repeated topColor among non-uniform roles",
    );

    // Fixed-uniform QA characters rotate inner shirtColor so they still look distinct
    assert.notEqual(
      first.run_qa_1.shirtColor,
      first.run_qa_2.shirtColor,
      "Two QA lab-coat characters must wear distinct inner shirt colors",
    );

    // 0 repeated non-"none" accessories across the 10 characters
    const nonNoneAccessories = list.map((a) => a.accessory).filter((acc) => acc !== "none");
    assert.equal(
      new Set(nonNoneAccessories).size,
      nonNoneAccessories.length,
      "Zero repeated non-'none' accessories across the scene",
    );

    // Rich diversity of hair colors and facial features
    assert.equal(new Set(list.map((a) => a.hairColor)).size, 10, "10 distinct hair colors across 10 characters");
    assert.ok(
      new Set(list.map((a) => a.facialFeature)).size >= 5,
      "Expected broad variety of facial features across 10 characters",
    );
  });

  it("resolves dawn/day/dusk/night phases accurately from local time and respects manual overrides", () => {
    assert.equal(resolveDayPhase("auto", new Date(2026, 11, 17, 7, 30)), "dawn");
    assert.equal(resolveDayPhase("auto", new Date(2026, 11, 17, 14, 30)), "day");
    assert.equal(resolveDayPhase("auto", new Date(2026, 11, 17, 19, 15)), "dusk");
    assert.equal(resolveDayPhase("auto", new Date(2026, 11, 17, 23, 0)), "night");
    assert.equal(resolveDayPhase("auto", new Date(2026, 11, 17, 3, 45)), "night");
    assert.equal(resolveDayPhase("night", new Date(2026, 11, 17, 14, 30)), "night");
    assert.equal(resolveDayPhase("day", new Date(2026, 11, 17, 23, 0)), "day");
  });

  it("localizes roles, usage summary, lessons, system Kanban columns, and keeps all 8 SVG plaques inside safe wall bounds in ES and EN", () => {
    assert.equal(formatRoleName("architect", "es"), "Arquitecto");
    assert.equal(formatRoleName("architect", "en"), "Architect");
    assert.equal(formatRoleName("security", "es"), "Seguridad");
    assert.equal(formatRoleName("security", "en"), "Security");

    const enUsage = formatUsageSummaryLine(
      {
        billing_type: "subscription",
        input_tokens: 46171,
        output_tokens: 1277,
        cached_tokens: 255324,
        cost_usd: 0,
        estimated_equivalent_usd: 0.054,
      },
      "en",
    );
    assert.ok(enUsage.includes("Subscription") && enUsage.includes("85% cache"), `Unexpected EN usage: ${enUsage}`);

    const plainEn = explainLessonPlain(
      {
        id: "les_1",
        project_id: "prj_acme",
        run_id: null,
        title: "Use fast models with --supersedes for large fixture sweeps",
        root_cause: "Timeout exceeded",
        rule_snippet: "Use --supersedes",
        scope: "project",
        applied_to_agents_md: true,
        created_at: "2026-12-17T00:00:00Z",
      },
      "en",
    );
    assert.ok(plainEn.whatHappened.toLowerCase().includes("timeout"));

    // System Kanban columns localize by slug; custom user columns stay untouched
    const sysAttentionEn = localizeKanbanColumn(
      { slug: "attention", title: "Error / Revisar", subtitle: "Fallos", is_system: true },
      "en",
    );
    assert.equal(sysAttentionEn.title, "Error / Review");
    const customColEn = localizeKanbanColumn(
      { slug: "visto_bueno", title: "Visto Bueno", subtitle: "Pendiente CEO", is_system: false },
      "en",
    );
    assert.equal(customColEn.title, "Visto Bueno");
    assert.equal(customColEn.subtitle, "Pendiente CEO");

    // All 8 SVG room plaques fit inside their rect AND never cross their right-hand wall obstacle
    const CHAR_PX_UPPER_BOUND = 6.15;
    for (const lang of ["es", "en"] as const) {
      const plaques = Object.values(OFFICE_ROOM_PLAQUES[lang]);
      assert.equal(plaques.length, 8);
      for (const p of plaques) {
        assert.ok(
          p.x + p.width <= p.maxRight,
          `Plaque ${p.id} (${lang}) right edge ${p.x + p.width} exceeds obstacle bound ${p.maxRight}`,
        );
        const estimatedTextW = p.label.length * CHAR_PX_UPPER_BOUND;
        assert.ok(
          estimatedTextW + 10 <= p.width,
          `Plaque ${p.id} (${lang}) label "${p.label}" (~${estimatedTextW.toFixed(0)}px) overflows plaque width ${p.width}px`,
        );
      }
    }
  });

  it("keeps queued runs from displacing Resident Director or dark coding desks and tones queued cleanly", () => {
    const runs = [
      makeRun({
        id: "run_q_dir",
        role_name: "director",
        origin: "director",
        status: "queued",
        task_title: "Queued Director plan",
        started_at: "2026-12-17T11:00:00Z",
      }),
      makeRun({
        id: "run_q_fe",
        role_name: "frontend",
        status: "queued",
        task_title: "Queued Frontend job",
        started_at: "2026-12-17T11:01:00Z",
      }),
      makeRun({
        id: "run_s_be",
        role_name: "backend",
        status: "starting",
        task_title: "Starting Backend job",
        started_at: "2026-12-17T11:02:00Z",
      }),
    ];

    const plan = planOfficeFloor(runs, [], createEmptySeatMemory("queued_test"));
    assert.equal(plan.hasActiveDirectorRun, false, "Queued director must NOT displace Resident Director");
    assert.equal(plan.queuedRunsCount, 2);
    assert.equal(plan.activeRunningCount, 1);
    assert.equal(plan.occupiedDeskIndices.length, 1, "Only starting/running run lights a Development desk");
    assert.equal(plan.targetActors.length, 1);
    assert.equal(plan.targetActors[0].id, "run_s_be");
    assert.equal(plan.cardRuns.length, 3, "Queued runs remain visible in bottom office cards");

    // Status tone & active helpers
    assert.equal(isActiveRunStatus("queued"), true);
    assert.equal(isActiveRunStatus("starting"), true);
    assert.equal(isActiveRunStatus("running"), true);
    assert.equal(isActiveRunStatus("done"), false);
    assert.equal(getRunStatusTone({ status: "queued", resolution_status: null }), "tone-neutral");
    assert.equal(getRunStatusTone({ status: "starting", resolution_status: null }), "tone-info");
    assert.equal(getRunStatusTone({ status: "running", resolution_status: null }), "tone-info");
    assert.equal(getRunStatusTone({ status: "done", resolution_status: null }), "tone-ok");
    assert.equal(getRunStatusTone({ status: "failed", resolution_status: null }), "tone-danger");
    assert.equal(getRunStatusTone({ status: "failed", resolution_status: "superseded" }), "tone-neutral");
  });

  it("collapses multi-turn resumed threads to 1 avatar in 2D Office, keeps sticky desk continuity, and handles rho-cycles & QA tips", () => {
    // 1. Active Turn 2 collapses completed Turn 1 (no duplicate avatar in Café Zone!)
    //    AND keeps `actor.id === threadRootId` so appearance, motionRef & sticky seat persist across turns!
    const t1 = makeRun({
      id: "run_thread_t1",
      role_name: "frontend",
      status: "done",
      worktree_path: "/repo/.pm-worktrees/run_thread_t1",
      branch_name: "agents/main/frontend-t1",
      started_at: "2026-12-17T10:00:00Z",
    });
    const t2 = makeRun({
      id: "run_thread_t2",
      root_run_id: "run_thread_t1",
      resumed_from_run_id: "run_thread_t1",
      role_name: "frontend",
      status: "running",
      worktree_path: "/repo/.pm-worktrees/run_thread_t1",
      branch_name: "agents/main/frontend-t1",
      started_at: "2026-12-17T10:05:00Z",
    });
    const sharedSeats = createEmptySeatMemory("thread_test_1");
    // Seat peerDev at DESK 01 first, then add t1 -> takes DESK 02
    const peerDev = makeRun({
      id: "run_peer_dev",
      role_name: "backend",
      status: "running",
      started_at: "2026-12-17T09:55:00Z",
    });
    planOfficeFloor([peerDev], [], sharedSeats);
    const t1Running = { ...t1, status: "running" as const };
    const planT1 = planOfficeFloor([peerDev, t1Running], [], sharedSeats);
    const t1DeskPos = planT1.targetActors.find((a) => a.id === "run_thread_t1")?.target;
    assert.deepEqual(t1DeskPos, DESK_BAYS[1].seat);

    // Even if peerDev frees DESK 01 when transitioning to T2 running, T2 keeps SAME actor.id ("run_thread_t1")
    // AND SAME sticky DESK 02 (never hops to DESK 01 or changes appearance!)
    const planActive = planOfficeFloor([t1, t2], [], sharedSeats);
    assert.equal(planActive.targetActors.length, 1, "1 multi-turn thread must render strictly 1 avatar");
    const threadActor = planActive.targetActors.find((a) => a.id === "run_thread_t1");
    assert.ok(threadActor);
    assert.equal(threadActor.run.id, "run_thread_t2");
    assert.equal(threadActor.zone, "desk");
    assert.deepEqual(threadActor.target, DESK_BAYS[1].seat, "Multi-turn thread keeps its exact sticky desk!");
    assert.equal(planActive.hiddenLoungeCount, 0);

    // 2. When T1 is `done` and T2 is `queued`, T1 keeps resting in Café Zone while queuedRunsCount === 1
    const t2Queued = { ...t2, status: "queued" as const };
    const planQueued = planOfficeFloor([t1, t2Queued], [], createEmptySeatMemory("thread_test_q"));
    assert.equal(planQueued.targetActors.length, 1);
    assert.equal(planQueued.targetActors[0].id, "run_thread_t1");
    assert.equal(planQueued.targetActors[0].zone, "lounge");
    assert.equal(planQueued.queuedRunsCount, 1);

    // 3. When Turn 2 finishes `done`, only Turn 2 sits in Café Zone (Turn 1 does NOT take a 2nd lounge spot)
    const t2Done = { ...t2, status: "done" as const };
    const planDone = planOfficeFloor([t1, t2Done], [], createEmptySeatMemory("thread_test_2"));
    assert.equal(planDone.targetActors.length, 1);
    assert.equal(planDone.targetActors[0].id, "run_thread_t1");
    assert.equal(planDone.targetActors[0].run.id, "run_thread_t2");
    assert.equal(planDone.targetActors[0].zone, "lounge");
    assert.equal(planDone.hiddenLoungeCount, 0);

    // 4. When Turn 2 fails & is superseded by another worktree, `getThreadDiscardTip` returns T1 so cleanup isn't deadlocked
    const t2Superseded = { ...t2, status: "failed" as const, resolution_status: "superseded" as const };
    const planSup = planOfficeFloor([t1, t2Superseded], [], createEmptySeatMemory("thread_test_3"));
    assert.equal(planSup.targetActors.length, 1);
    assert.equal(planSup.targetActors[0].run.id, "run_thread_t1");
    assert.equal(getThreadDiscardTip(t1, [t1, t2Superseded]).id, "run_thread_t1");

    // 5. `buildResumeThread` orders T1 -> T2 -> T3 chronologically and handles rho-shaped cycles + missing root
    const t3 = makeRun({
      id: "run_thread_t3",
      root_run_id: "run_thread_t1",
      resumed_from_run_id: "run_thread_t2",
      role_name: "frontend",
      status: "done",
      worktree_path: "/repo/.pm-worktrees/run_thread_t1",
      branch_name: "agents/main/frontend-t1",
      started_at: "2026-12-17T10:10:00Z",
    });
    const ordered = buildResumeThread(t2Done, [t3, t1, t2Done]);
    assert.deepEqual(
      ordered.map((r) => r.id),
      ["run_thread_t1", "run_thread_t2", "run_thread_t3"],
    );

    // Even when T1 scrolled out of window, T2 and T3 share root key "run_thread_t1"
    const partialMap = new Map([
      [t2Done.id, t2Done],
      [t3.id, t3],
    ]);
    assert.equal(getThreadRootId(t2Done, partialMap), "run_thread_t1");
    assert.equal(getThreadRootId(t3, partialMap), "run_thread_t1");
    assert.equal(collapseRunsByThread([t2Done, t3], [t2Done, t3]).length, 1);

    // Rho-shaped cycle safety: tail ("aaa_tail" < "cyc_a") -> cyc_a -> cyc_b -> cyc_a ALL map to canonical "cyc_a"!
    const cycTail = makeRun({ id: "aaa_tail", resumed_from_run_id: "cyc_a" });
    const cycA = makeRun({ id: "cyc_a", resumed_from_run_id: "cyc_b" });
    const cycB = makeRun({ id: "cyc_b", resumed_from_run_id: "cyc_a" });
    const cycMap = new Map([
      [cycTail.id, cycTail],
      [cycA.id, cycA],
      [cycB.id, cycB],
    ]);
    assert.equal(getThreadRootId(cycTail, cycMap), "cyc_a");
    assert.equal(getThreadRootId(cycA, cycMap), "cyc_a");
    assert.equal(getThreadRootId(cycB, cycMap), "cyc_a");
    assert.equal(buildResumeThread(cycTail, [cycTail, cycA, cycB]).length, 3);

    // 6. `dedupeWorktreeBranchRuns` picks T3 (tip) over T1/T2, and NEVER hides an unresolved failed tip T2 behind T1 done!
    const otherWt = makeRun({
      id: "run_other_wt",
      role_name: "backend",
      status: "done",
      worktree_path: "/repo/.pm-worktrees/run_other_wt",
      branch_name: "agents/main/backend-other",
      started_at: "2026-12-17T10:02:00Z",
    });
    const dedupedBranches = dedupeWorktreeBranchRuns([t1, t2Done, t3, otherWt]);
    assert.equal(dedupedBranches.length, 2);
    assert.deepEqual(
      dedupedBranches.map((r) => r.id),
      ["run_thread_t3", "run_other_wt"],
    );

    const t2FailedOpen = { ...t2, status: "failed" as const, resolution_status: null };
    const dedupedFailedTip = dedupeWorktreeBranchRuns([t1, t2FailedOpen]);
    assert.equal(dedupedFailedTip.length, 1);
    assert.equal(dedupedFailedTip[0].id, "run_thread_t2", "Failed tip turn must NOT be hidden behind older done T1");
  });

  it("limits both views to pending work and counts only hidden live and unresolved tasks", () => {
    const pending = makeRun({
      status: "done", branch_name: "agents/test", worktree_path: "/tmp/branch", git_diff_stat: "1 file",
    });
    const runs = [
      pending, makeRun(), makeRun({ status: "starting" }), makeRun({ status: "queued" }),
      makeRun({ status: "failed" }), makeRun({ status: "killed" }),
      makeRun({ status: "failed", resolution_status: "dismissed" }),
      makeRun({ status: "failed", resolution_status: "superseded" }), makeRun({ status: "done" }),
    ];
    const view = getMergeFilter(runs, "", "");
    assert.deepEqual(view.visibleRuns, [pending]);
    assert.equal(view.hiddenActive, 3);
    assert.equal(view.hiddenAttention, 2);
    assert.equal(view.active, true);
    assert.equal(getMergeFilter(runs, "", null).visibleRuns, runs);
    assert.equal(getMergeFilter(runs, "prj_acme", "").active, false);
    assert.equal(getMergeFilter(runs.slice(1), "", "").active, false);
  });

  it("formats activity using real timestamps and handles missing data and clock skew", () => {
    const now = Date.parse("2026-12-19T14:00:00Z");
    assert.equal(formatLastActivity(undefined, "en", now), null);
    assert.equal(formatLastActivity("invalid", "es", now), null);
    assert.equal(formatLastActivity("2026-12-19T14:00:02Z", "en", now), "now");
    assert.equal(formatLastActivity("2026-12-19T13:59:58Z", "es", now), "ahora");
    assert.equal(formatLastActivity("2026-12-19T13:56:30Z", "en", now), "3 minutes ago");
    assert.equal(formatLastActivity("2026-12-19T12:15:00Z", "es", now), "hace 1 hora");
  });

  it("keeps partial replies alongside failures and avoids repeating the same diagnostic", () => {
    const failed = makeRun({ status: "failed", error_message: "Timed out", summary: "Partial result" });
    assert.deepEqual(getRunOutcome(failed), { failure: "Timed out", response: "Partial result" });
    assert.equal(getRunOutcome({ ...failed, summary: " Timed out\n" }).response, "");
    assert.equal(getRunOutcome({ ...failed, error_message: "" }, "Connection lost").failure, "Connection lost");
    assert.equal(getRunOutcome(makeRun({ status: "done" }), "Old analysis").failure, "");
  });

  it("identifies deduplicated pending-merge worktree runs cleanly across threads, empty diffs, and merged states", () => {
    const wtDoneWithDiff = makeRun({
      id: "run_pm_1",
      project_id: "prj_alpha",
      status: "done",
      isolation: "worktree",
      worktree_path: "/repo/.pm-worktrees/run_pm_1",
      branch_name: "agents/main/backend-pm1",
      base_branch: "main",
      git_diff_stat: " api.py | 12 +++++++++---\n 1 file changed",
      merged_at: null,
      resolution_status: null,
      started_at: "2026-12-18T10:00:00Z",
    });
    const wtTurn2Done = makeRun({
      ...wtDoneWithDiff,
      id: "run_pm_1_t2",
      resumed_from_run_id: "run_pm_1",
      started_at: "2026-12-18T10:05:00Z",
    });
    const wtEmptyDiff = makeRun({
      id: "run_pm_empty",
      project_id: "prj_alpha",
      status: "done",
      isolation: "worktree",
      worktree_path: "/repo/.pm-worktrees/run_pm_empty",
      branch_name: "agents/main/backend-empty",
      git_diff_stat: "   ",
      merged_at: null,
    });
    const wtAlreadyMerged = makeRun({
      id: "run_pm_merged",
      project_id: "prj_alpha",
      status: "done",
      isolation: "worktree",
      worktree_path: "/repo/.pm-worktrees/run_pm_merged",
      branch_name: "agents/main/backend-merged",
      git_diff_stat: "a.py | 1 +",
      merged_at: "2026-12-18T10:10:00Z",
    });
    const wtActiveSiblingT1 = makeRun({
      id: "run_pm_act_t1",
      project_id: "prj_alpha",
      status: "done",
      isolation: "worktree",
      worktree_path: "/repo/.pm-worktrees/run_pm_act",
      branch_name: "agents/main/frontend-act",
      git_diff_stat: "ui.tsx | 4 ++++",
      started_at: "2026-12-18T09:00:00Z",
    });
    const wtActiveSiblingT2 = makeRun({
      ...wtActiveSiblingT1,
      id: "run_pm_act_t2",
      resumed_from_run_id: "run_pm_act_t1",
      status: "running",
      started_at: "2026-12-18T10:20:00Z",
    });
    const wtOtherProject = makeRun({
      id: "run_pm_beta",
      project_id: "prj_beta",
      status: "done",
      isolation: "worktree",
      worktree_path: "/beta/.pm-worktrees/run_pm_beta",
      branch_name: "agents/main/frontend-beta",
      git_diff_stat: "index.css | 2 ++",
      started_at: "2026-12-18T10:15:00Z",
    });

    assert.equal(isRunPendingMerge(wtDoneWithDiff), true);
    assert.equal(isRunPendingMerge(wtEmptyDiff), false);
    assert.equal(isRunPendingMerge(wtAlreadyMerged), false);

    const allPending = getPendingMergeRuns([
      wtDoneWithDiff,
      wtTurn2Done,
      wtEmptyDiff,
      wtAlreadyMerged,
      wtActiveSiblingT1,
      wtActiveSiblingT2,
      wtOtherProject,
    ]);
    assert.deepEqual(
      allPending.map((r) => r.id),
      ["run_pm_beta", "run_pm_1_t2"],
      "Must dedupe multi-turn thread to tip, exclude empty diffs, merged runs, and worktrees with active turns",
    );

    const alphaOnly = getPendingMergeRuns(
      [wtDoneWithDiff, wtTurn2Done, wtOtherProject],
      "prj_alpha",
    );
    assert.deepEqual(alphaOnly.map((r) => r.id), ["run_pm_1_t2"]);
  });
});
