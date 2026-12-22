import assert from "node:assert/strict";
import { test } from "node:test";
import { demoApi } from "../src/demoBackend.ts";
import { formatUsageSummaryLine } from "../src/officeData.ts";

test("demo missions start at zero and only inherit an explicit lineage", async (t) => {
  Object.defineProperty(globalThis, "window", { value: { setTimeout: () => 1 }, configurable: true });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));
  const prior = (await demoApi.getRuns()).find(r => r.status === "failed" && !r.resolution_status)!;
  const task = { project_path: prior.project_root_path, provider: "agy", prompt: "mock", task_title: "New mission", max_budget_usd: 1 };
  const created = await demoApi.createRun(task);
  const { run } = await demoApi.getRunDetail(created.run_id);
  assert.equal(run.root_run_id, run.id);
  assert.equal(run.parent_run_id, null);
  assert.equal((await demoApi.getMission(run.id)).budget?.spent_usd, 0);
  const retry = await demoApi.createRun({ ...task, task_title: "Retry old", supersedes_run_id: prior.id });
  const result = await demoApi.getRunDetail(retry.run_id);
  assert.equal(result.run.root_run_id, prior.root_run_id);
  assert.equal(result.run.parent_run_id, prior.parent_run_id);
});

test("unknown API cost is distinct from a confirmed zero and an estimate", () => {
  const line = (cost_source: string) => formatUsageSummaryLine({ billing_type: "api", cost_source,
    cost_usd: 0, input_tokens: 0, output_tokens: 0, cached_tokens: 0, estimated_equivalent_usd: 0 }, "en");
  assert.doesNotMatch(line("unknown"), /\$0/);
  assert.match(line("reported"), /\$0\.0000/);
  assert.match(line("estimated_api"), /est/i);
});

test("demo guardrails match backend defaults and exclude retired models from demo catalog", async () => {
  const roster = await demoApi.getRoster();
  assert.equal(roster.guardrails.max_depth, 1);
  assert.equal(roster.guardrails.allow_worker_subdelegation, false);
  assert.equal(roster.guardrails.allow_paid_api_delegation, false);
  assert.equal(roster.guardrails.max_daily_paid_api_usd, 2.0);
  assert.deepEqual(roster.retired_models, ["gpt-6.2-sol"]);
  assert.equal(roster.paid_api_protection?.effective_allowed, false);
  for (const provider of roster.providers) {
    assert.ok(!provider.models.includes("gpt-6.2-sol"), `${provider.id} must not list retired gpt-6.2-sol`);
  }
  for (const run of await demoApi.getRuns()) {
    assert.notEqual(run.model, "gpt-6.2-sol");
  }
  await assert.rejects(
    () =>
      demoApi.createRun({
        project_path: "/workspace/acme-checkout",
        provider: "openrouter",
        prompt: "audit",
        task_title: "Blocked paid API run in demo",
      }),
    /disabled by default/i,
  );
  await assert.rejects(
    () =>
      demoApi.createRun({
        project_path: "/workspace/acme-checkout",
        provider: "codex",
        model: "gpt-6.2-sol",
        prompt: "retired",
        task_title: "Blocked retired model in demo",
      }),
    /retired/i,
  );
});
