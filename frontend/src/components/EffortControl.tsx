import { effortLevels, effortMode } from "../dispatch";
import { useI18n } from "../i18n";
import { StyledSelect } from "./StyledSelect";

interface Props {
  provider: string;
  model: string;
  value: string;
  onChange: (value: string) => void;
}

export function EffortControl({ provider, model, value, onChange }: Props) {
  const { lang, t } = useI18n();
  const mode = effortMode(provider, model);
  const levels = effortLevels(provider, model);
  if (mode !== "adjustable" || !levels) {
    return (
      <span className="block text-xs leading-relaxed text-[var(--ui-text-secondary)]">
        {mode === "unavailable" ? t("delegate.noEffort") : t("delegate.fixedEffort", { level: mode })}
      </span>
    );
  }
  const safeVal = levels.includes(value) ? value : levels[0];
  return (
    <StyledSelect value={safeVal} onChange={onChange} className="w-full">
      {levels.map((level) => (
        <option key={level} value={level}>
          {level === "inherit" ? (lang === "es" ? "heredar perfil" : "inherit profile") : level}
        </option>
      ))}
    </StyledSelect>
  );
}

export function RunEffort({ provider, model, effort }: { provider: string; model: string; effort: string }) {
  const { t } = useI18n();
  const mode = effortMode(provider, model);
  if (mode === "unavailable") return null;
  if (mode === "adjustable" && (!effort || effort === "inherit")) return null;
  return (
    <span className="rounded-md tone-neutral px-2 py-0.5 text-xs">
      {mode === "adjustable" ? t("inspector.effortBadge", { effort }) : t("delegate.fixedEffort", { level: mode })}
    </span>
  );
}
