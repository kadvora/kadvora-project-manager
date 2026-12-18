import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  deriveSpecificTaskTitle,
  normalizeTitleForCollision,
  pickDefaultProvider,
  triageDirectorPrompt,
} from "../src/directorTriage.ts";
import type { ProviderStatus, RunRecord } from "../src/types.ts";

function makeProvider(overrides: Partial<ProviderStatus> = {}): ProviderStatus {
  return {
    id: "agy",
    display_name: "Antigravity (agy)",
    kind: "cli",
    installed: true,
    available: true,
    enabled_setting: "auto",
    binary_path: "/usr/local/bin/agy",
    version: "1.0.0",
    billing: "subscription",
    subscription_label: "Ultra",
    monthly_subscription_usd: 0,
    default_model: "gemini-4-neon-high",
    default_effort: "high",
    models: ["gemini-4-neon-high"],
    strengths: [],
    note: "",
    ...overrides,
  };
}

function makeActiveRun(overrides: Partial<RunRecord> = {}): RunRecord {
  return {
    id: "run_active_1",
    project_id: "prj_1",
    root_run_id: "run_active_1",
    parent_run_id: null,
    depth: 0,
    call_chain: "agy",
    caller_label: "Director",
    role_name: "frontend",
    provider: "agy",
    model: "gemini-4-neon-high",
    effort: "high",
    mode: "auto",
    isolation: "worktree",
    billing_type: "subscription",
    provider_session_id: null,
    task_title: "Arregla el parpadeo del header",
    prompt: "Arregla el parpadeo del header. Primero limpia el CSS.",
    command_preview: "",
    status: "running",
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
    cost_source: "estimated_subscription",
    duration_ms: 0,
    started_at: "2026-12-17T10:00:00Z",
    finished_at: null,
    summary: "",
    git_diff_stat: "",
    git_diff: "",
    error_message: "",
    ...overrides,
  };
}

describe("Director Quick Bar deterministic local triage", () => {
  const providers: ProviderStatus[] = [
    makeProvider({ id: "openrouter", kind: "api", billing: "api", default_model: "openai/gpt-6.3-astra" }),
    makeProvider({ id: "agy", kind: "cli", default_model: "gemini-4-neon-high" }),
    makeProvider({ id: "codex", kind: "cli", available: false, default_model: "gpt-6.3-astra" }),
  ];

  it("routes Security SOC audits to security + readonly automatically (ES & EN, incl. auth+JWT & secretos)", () => {
    const es = triageDirectorPrompt("Por favor audita seguridad OWASP y posibles fugas de secretos en auth", providers);
    assert.equal(es.roleName, "security");
    assert.equal(es.isolation, "readonly");
    assert.equal(es.providerId, "agy");
    assert.ok(es.taskTitle.toLowerCase().includes("owasp"));

    const en = triageDirectorPrompt("Run a security audit on HMAC webhook verification", providers);
    assert.equal(en.roleName, "security");
    assert.equal(en.isolation, "readonly");

    const authAudit = triageDirectorPrompt("Audita el flujo de auth y JWT en busca de credenciales", providers);
    assert.equal(authAudit.roleName, "security");
    assert.equal(authAudit.isolation, "readonly");
  });

  it("handles Spanish diacritics, clitic imperatives, -ir/-er infinitives, and scoped exclusions accurately", () => {
    // Imperatives with clitics & accents MUST detect write intent -> worktree!
    const clitic = triageDirectorPrompt("Revisa el modal de pagos y arréglalo bien", providers);
    assert.equal(clitic.roleName, "frontend");
    assert.equal(clitic.isolation, "worktree");

    const solve = triageDirectorPrompt("Investiga el bug SSE del servidor y soluciónalo", providers);
    assert.equal(solve.roleName, "backend");
    assert.equal(solve.isolation, "worktree");

    const inf = triageDirectorPrompt("Revisar y corregir el endpoint de webhooks", providers);
    assert.equal(inf.roleName, "backend");
    assert.equal(inf.isolation, "worktree");

    const cfg = triageDirectorPrompt("Revisa el Dockerfile y configura el healthcheck", providers);
    assert.equal(cfg.roleName, "infra");
    assert.equal(cfg.isolation, "worktree");

    // Scoped exclusion ("sin tocar la base de datos") MUST NOT force readonly when write verb is present!
    const scoped = triageDirectorPrompt("Implementa el endpoint de métricas sin tocar la base de datos", providers);
    assert.equal(scoped.roleName, "backend");
    assert.equal(scoped.isolation, "worktree");

    // Strict read-only directive MUST force readonly even with other words
    const strictRo = triageDirectorPrompt("Revisa la cobertura de tests de regresión sin modificar archivos", providers);
    assert.equal(strictRo.roleName, "qa");
    assert.equal(strictRo.isolation, "readonly");

    // Diacritic mid-word boundary: "apiñados" must NEVER match "api" (backend)!
    const apinados = triageDirectorPrompt("Los botones e iconos del header se ven apiñados en móvil", providers);
    assert.equal(apinados.roleName, "frontend");
    assert.equal(apinados.isolation, "readonly", "Symptom-only description without write verb defaults safely to readonly");
  });

  it("defaults ambiguous, empty, or question prompts safely to readonly instead of spawning orphan worktrees", () => {
    const empty = triageDirectorPrompt("", providers);
    assert.equal(empty.isolation, "readonly");
    assert.equal(empty.confidence, "default");

    const question = triageDirectorPrompt("¿Cómo funciona el sistema de cuotas en el backend?", providers);
    assert.equal(question.roleName, "backend");
    assert.equal(question.isolation, "readonly");

    const ambiguous = triageDirectorPrompt("Estado del dashboard de métricas y KPIs", providers);
    assert.equal(ambiguous.isolation, "readonly");

    // Explicit Spanish/English edit verbs still promote cleanly to worktree
    const polish = triageDirectorPrompt("Pule el diseño del selector de proyectos", providers);
    assert.equal(polish.roleName, "frontend");
    assert.equal(polish.isolation, "worktree");

    const cleanup = triageDirectorPrompt("Clean up stale worktree branches in backend", providers);
    assert.equal(cleanup.roleName, "backend");
    assert.equal(cleanup.isolation, "worktree");

    // R4-007 & R5-006: English bare imperative "Implement ..." + Spanish imperatives activate worktree,
    // while noun "implementation" stays safely readonly
    const enImplement = triageDirectorPrompt("Implement a React pagination component", providers, [], {
      roleOverride: "frontend",
    });
    assert.equal(enImplement.roleName, "frontend");
    assert.equal(enImplement.isolation, "worktree");

    for (const esPrompt of [
      "Implementame un endpoint FastAPI",
      "Implementemos un endpoint FastAPI",
      "Implementalo en el backend",
      "Implementa un endpoint FastAPI",
    ]) {
      const esRes = triageDirectorPrompt(esPrompt, providers);
      assert.equal(esRes.isolation, "worktree", `Expected worktree for: ${esPrompt}`);
    }

    const enNoun = triageDirectorPrompt("Review the React pagination implementation", providers);
    assert.equal(enNoun.roleName, "frontend");
    assert.equal(enNoun.isolation, "readonly");

    // R6-011: Informational English nouns ("documentation", "configuration", "migration") stay strictly readonly,
    // while explicit verbs ("Configure ...", "Documenta ...", "Document ...") promote to worktree
    for (const roPrompt of [
      "Explain the documentation.",
      "Review the configuration.",
      "Check the migration status.",
      "Inspect the integration plan.",
    ]) {
      assert.equal(
        triageDirectorPrompt(roPrompt, providers).isolation,
        "readonly",
        `Expected readonly for informational prompt: ${roPrompt}`,
      );
    }
    for (const wtPrompt of [
      "Configure the API client.",
      "Documenta el endpoint.",
      "Document the API endpoint.",
    ]) {
      assert.equal(
        triageDirectorPrompt(wtPrompt, providers).isolation,
        "worktree",
        `Expected worktree for write prompt: ${wtPrompt}`,
      );
    }
  });

  it("recalculates isolation cleanly on roleOverride (Security always readonly; switching away unlocks worktree)", () => {
    const manualSec = triageDirectorPrompt(
      "Implementa cabeceras auth en el backend",
      providers,
      [],
      { roleOverride: "security" },
    );
    assert.equal(manualSec.roleName, "security");
    assert.equal(manualSec.isolation, "readonly");

    const manualBe = triageDirectorPrompt(
      "Implementa hardening de seguridad OWASP en el servidor",
      providers,
      [],
      { roleOverride: "backend" },
    );
    assert.equal(manualBe.roleName, "backend");
    assert.equal(manualBe.isolation, "worktree");
  });

  it("disambiguates active title collisions for distinct prompts sharing the same first sentence", () => {
    const active = [makeActiveRun()];
    const distinct = triageDirectorPrompt(
      "Arregla el parpadeo del header. Ahora también ajusta los tooltips de móvil.",
      providers,
      active,
      { targetProjectId: "prj_1" },
    );
    assert.notEqual(
      normalizeTitleForCollision(distinct.taskTitle),
      normalizeTitleForCollision(active[0].task_title),
    );
    assert.ok(distinct.taskTitle.includes("#"));
  });

  it("routes Frontend, Backend, QA, Infra, Architect, and Docs prompts with accurate isolation", () => {
    const fe = triageDirectorPrompt(
      "Quiero que mejores el estilo del dropdown de proyectos en el header y quites el hover azul",
      providers,
    );
    assert.equal(fe.roleName, "frontend");
    assert.equal(fe.isolation, "worktree");

    const fe2 = triageDirectorPrompt(
      "Anima un poco las pantallas de la oficina de seguridad de forma ligera",
      providers,
    );
    assert.equal(fe2.roleName, "frontend");
    assert.equal(fe2.isolation, "worktree");
    assert.notEqual(
      normalizeTitleForCollision(fe.taskTitle),
      normalizeTitleForCollision(fe2.taskTitle),
    );

    const qaWrite = triageDirectorPrompt("Añade tests pytest y Playwright E2E para el checkout", providers);
    assert.equal(qaWrite.roleName, "qa");
    assert.equal(qaWrite.isolation, "worktree");

    const infra = triageDirectorPrompt("Configura docker-compose con healthcheck de Postgres y Redis", providers);
    assert.equal(infra.roleName, "infra");
    assert.equal(infra.isolation, "worktree");

    const arch = triageDirectorPrompt("Prepara un RFC de diseño técnico y arquitectura para webhooks", providers);
    assert.equal(arch.roleName, "architect");
    assert.equal(arch.isolation, "readonly");

    const be = triageDirectorPrompt("Implementa el endpoint FastAPI para exportar métricas SQLite", providers);
    assert.equal(be.roleName, "backend");
    assert.equal(be.isolation, "worktree");

    // Nouns like "changelog" and "editor" must NOT falsely trigger write intent on a pure review prompt
    const reviewChangelog = triageDirectorPrompt("Revisa el changelog y explica el estado del editor", providers);
    assert.equal(reviewChangelog.isolation, "readonly");
  });

  it("forces readonly when only API providers are available", () => {
    const apiOnly = [
      makeProvider({ id: "openrouter", kind: "api", billing: "api", default_model: "openai/gpt-6.3-astra" }),
    ];
    const plan = triageDirectorPrompt("Implementa un nuevo componente React con Tailwind", apiOnly);
    assert.equal(plan.roleName, "frontend");
    assert.equal(plan.providerId, "openrouter");
    assert.equal(plan.isApiOnly, true);
    assert.equal(plan.isolation, "readonly");

    const pick = pickDefaultProvider(apiOnly);
    assert.equal(pick.isApiOnly, true);
    assert.equal(pick.provider?.id, "openrouter");
  });

  it("strips conversational fillers and keeps specific titles under max length in <5ms", () => {
    const t0 = performance.now();
    const title = deriveSpecificTaskTitle(
      "Hola, por favor quiero que arregles el parpadeo de los avatares en la zona café al pasar el ratón por QA. Luego revisa también el contraste.",
    );
    const elapsedMs = performance.now() - t0;
    assert.ok(elapsedMs < 5, `Triage title derivation took ${elapsedMs.toFixed(2)}ms (expected <5ms)`);
    assert.ok(!/^hola|^por favor|^quiero que/i.test(title));
    assert.ok(title.length <= 72 && title.length >= 18);
    assert.ok(title.toLowerCase().includes("parpadeo"));
  });
});
