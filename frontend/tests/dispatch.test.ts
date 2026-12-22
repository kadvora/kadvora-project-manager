import assert from "node:assert/strict";
import { test } from "node:test";
import { resolveStep, validBudget, inheritedAutonomy } from "../src/dispatch.ts";

const providers = [
  { id: "local", kind: "cli", default_model: "current", available: true },
  { id: "cloud", kind: "api", default_model: "remote", available: true },
  { id: "missing", kind: "cli", default_model: "unknown", available: false },
] as const;
const step = { provider: "local", isolation: "worktree", model: "custom" };

test("only explicit overrides switch providers and reset incompatible models", () => {
  assert.equal(resolveStep(step, "", providers).model, "custom");
  assert.equal(resolveStep(step, "local", providers).model, "custom");
  assert.equal(resolveStep(step, "missing", providers).issue, "unavailable");
  assert.equal(resolveStep(step, "cloud", providers).issue, "readonly");
  const read = resolveStep({ ...step, isolation: "readonly" }, "cloud", providers);
  assert.equal(read.model, "remote");
  assert.equal(read.issue, null);
});

test("budgets accept API amounts without a shifted step and reject invalid limits", () => {
  for (const n of [null, 0.001, 1, 1.5, 2, 3, 10000]) assert.ok(validBudget(n));
  for (const n of [0, -1, NaN, Infinity, 10001]) assert.ok(!validBudget(n));
});

test("destination path determines inherited autonomy", () => {
  const projects = [
    {root_path: "/a", autonomy_profile: "project_autonomous"},
    {root_path: "/b", autonomy_profile: "supervised"},
  ] as const;
  assert.equal(inheritedAutonomy(projects, "/a"), "project_autonomous");
  assert.equal(inheritedAutonomy(projects, "/b/"), "supervised");
  assert.equal(inheritedAutonomy(projects, "/c"), undefined);
});

test("effort controls mirror CLI support and fixed model suffixes", async () => {
  const { effortMode, effortLevels } = await import("../src/dispatch.ts");
  for (const id of ["claude", "opencode", "openrouter"]) {
    assert.equal(effortMode(id, "custom-high"), "unavailable");
    assert.equal(effortLevels(id, "custom-high"), null);
  }
  assert.equal(effortMode("codex", "gpt-6.3-astra"), "adjustable");
  assert.deepEqual(effortLevels("codex", "gpt-6.3-astra"), [
    "inherit",
    "low",
    "medium",
    "high",
    "xhigh",
  ]);
  for (const id of ["carbon", "neon", "gemini-pro-orchestrator"]) {
    assert.equal(effortMode("agy", id), "unavailable");
  }
  assert.equal(effortMode("agy", "gemini-4-neon-high"), "high");
  assert.equal(effortMode("agy", "custom"), "adjustable");
  assert.deepEqual(effortLevels("agy", "custom"), [
    "none",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
  ]);
});
