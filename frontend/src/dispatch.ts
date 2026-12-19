import type { MissionTemplateStep, ProjectRecord, ProviderStatus } from "./types";

export function validBudget(amount: number | null): boolean {
  return amount === null || (Number.isFinite(amount) && amount > 0 && amount <= 10000);
}

export function inheritedAutonomy(
  projects: readonly Pick<ProjectRecord, "root_path" | "autonomy_profile">[],
  path: string,
) {
  const target = path.trim().replace(/\/+$/, "");
  return projects.find((project) => project.root_path === target)?.autonomy_profile;
}

export function resolveStep(
  step: Pick<MissionTemplateStep, "provider" | "isolation" | "model">,
  override: string,
  providers: readonly Pick<ProviderStatus, "id" | "kind" | "default_model" | "available">[],
) {
  const original = (step.provider || "agy").trim().toLowerCase();
  const id = override || original;
  const provider = providers.find((p) => p.id === id);
  const model = (id === original && step.model?.trim()) || provider?.default_model || "";
  const issue = !provider?.available
    ? "unavailable"
    : provider.kind === "api" && step.isolation !== "readonly" ? "readonly" : null;
  return { id, model, issue };
}

// Match the agy driver's build_command. A model suffix fixes the level.
export function effortMode(provider: string, model: string) {
  if (provider !== "agy") return "unavailable";
  const name = model.trim().toLowerCase();
  const suffix = name.match(/-(none|low|medium|high|xhigh|max)$/)?.[1];
  if (suffix) return suffix;
  if (name.includes("orchestrator") || ["neon", "carbon", "hydrogen", "argon", "opus", "sonnet"].includes(name)) {
    return "unavailable";
  }
  return "adjustable";
}
