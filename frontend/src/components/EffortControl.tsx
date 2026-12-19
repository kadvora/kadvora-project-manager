import { effortMode } from "../dispatch";
import { useI18n } from "../i18n";
import { StyledSelect } from "./StyledSelect";

interface Props {
  provider: string;
  model: string;
  value: string;
  onChange: (value: string) => void;
}

export function EffortControl({ provider, model, value, onChange }: Props) {
  const { t } = useI18n();
  const mode = effortMode(provider, model);
  if (mode !== "adjustable") {
    return (
      <span className="block text-xs leading-relaxed text-[var(--ui-text-secondary)]">
        {mode === "unavailable" ? t("delegate.noEffort") : t("delegate.fixedEffort", { level: mode })}
      </span>
    );
  }
  return (
    <StyledSelect value={value} onChange={onChange} className="w-full">
      {["none", "low", "medium", "high", "xhigh", "max"].map(level => (
        <option key={level} value={level}>{level}</option>
      ))}
    </StyledSelect>
  );
}

export function RunEffort({ provider, model, effort }: { provider: string; model: string; effort: string }) {
  const { t } = useI18n();
  const mode = effortMode(provider, model);
  if (mode === "unavailable") return null;
  return (
    <span className="rounded-md tone-neutral px-2 py-0.5 text-xs">
      {mode === "adjustable" ? t("inspector.effortBadge", { effort }) : t("delegate.fixedEffort", { level: mode })}
    </span>
  );
}
