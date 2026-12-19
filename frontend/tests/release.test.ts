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
