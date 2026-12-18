import assert from "node:assert/strict";
import test from "node:test";
import {
  getProjectColorVars,
  inferProjectColor,
  inferProjectIcon,
  isValidProjectColor,
  isValidProjectIcon,
  PROJECT_COLOR_IDS,
  PROJECT_ICON_IDS,
  resolveProjectVisual,
} from "../src/projectIcons.ts";

test("project icon and color catalogs match backend allowlist counts", () => {
  assert.equal(PROJECT_ICON_IDS.length, 18);
  assert.equal(PROJECT_COLOR_IDS.length, 9);
  assert.equal(new Set(PROJECT_ICON_IDS).size, 18);
  assert.equal(new Set(PROJECT_COLOR_IDS).size, 9);
  assert.equal(isValidProjectIcon("shopping-cart"), true);
  assert.equal(isValidProjectIcon("invalid-icon"), false);
  assert.equal(isValidProjectColor("emerald"), true);
  assert.equal(isValidProjectColor("neon-pink"), false);
});

test("inferProjectIcon picks meaningful icons from project names and paths", () => {
  assert.equal(inferProjectIcon({ name: "acme-checkout" }), "shopping-cart");
  assert.equal(inferProjectIcon({ name: "pulse-analytics" }), "bar-chart-3");
  assert.equal(inferProjectIcon({ name: "project-manager", root_path: "/home/u/kadvora/project-manager" }), "cpu");
  assert.equal(inferProjectIcon({ name: "kadvora-lock-sonar" }), "shield");
  assert.equal(inferProjectIcon({ name: "LockSonar", root_path: "/projects/magento/LockSonar" }), "shield");
  assert.equal(inferProjectIcon({ name: "portfolio" }), "globe");
  assert.equal(inferProjectIcon({ name: "untitled-repo" }), "folder-kanban");
});

test("resolveProjectVisual respects explicit overrides and deterministically falls back to auto", () => {
  const autoA = resolveProjectVisual({ id: "prj_1", name: "acme-checkout", icon: "", color: "" });
  const autoB = resolveProjectVisual({ id: "prj_1", name: "acme-checkout", icon: "", color: "" });
  assert.equal(autoA.icon, "shopping-cart");
  assert.equal(autoA.color, autoB.color);
  assert.equal(autoA.isAutoIcon, true);
  assert.equal(autoA.isAutoColor, true);
  assert.equal(isValidProjectColor(inferProjectColor({ id: "prj_1", name: "acme-checkout" })), true);

  const custom = resolveProjectVisual({
    id: "prj_1",
    name: "acme-checkout",
    icon: "rocket",
    color: "violet",
  });
  assert.equal(custom.icon, "rocket");
  assert.equal(custom.color, "violet");
  assert.equal(custom.isAutoIcon, false);
  assert.equal(custom.isAutoColor, false);

  // Invalid stored values fall back cleanly to auto
  const invalid = resolveProjectVisual({
    id: "prj_2",
    name: "pulse-analytics",
    icon: "bogus",
    color: "bogus",
  });
  assert.equal(invalid.icon, "bar-chart-3");
  assert.equal(invalid.isAutoIcon, true);
  assert.equal(invalid.isAutoColor, true);

  const vars = getProjectColorVars("emerald");
  assert.equal(vars.fg, "var(--proj-emerald-fg)");
  assert.equal(vars.bg, "var(--proj-emerald-bg)");
  assert.equal(vars.border, "var(--proj-emerald-border)");
  assert.equal(vars.dot, "var(--proj-emerald-dot)");
});
