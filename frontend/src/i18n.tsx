import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Lang } from "./types";
import {
  EN_COMMON,
  ES_COMMON,
  getCurrentLang,
  localizeKanbanColumn,
  OFFICE_ROOM_PLAQUES,
  resolveInitialLang,
  setCurrentLang,
  type RoomPlaqueId,
  type RoomPlaqueSpec,
} from "./i18n/core";
import { EN_OFFICE, ES_OFFICE } from "./i18n/office";
import { EN_VIEWS, ES_VIEWS } from "./i18n/views";

export { getCurrentLang, localizeKanbanColumn, OFFICE_ROOM_PLAQUES, resolveInitialLang };
export type { Lang, RoomPlaqueId, RoomPlaqueSpec };

const ES_MESSAGES = {
  ...ES_COMMON,
  ...ES_OFFICE,
  ...ES_VIEWS,
} as const;

export type MessageKey = keyof typeof ES_MESSAGES;

const EN_MESSAGES: Record<MessageKey, string> = {
  ...EN_COMMON,
  ...EN_OFFICE,
  ...EN_VIEWS,
};

const DICTIONARIES: Record<Lang, Record<MessageKey, string>> = {
  es: ES_MESSAGES,
  en: EN_MESSAGES,
};

export function translate(
  lang: Lang,
  key: MessageKey,
  vars?: Record<string, string | number>,
): string {
  const template = DICTIONARIES[lang][key] ?? ES_MESSAGES[key];
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (_, k: string) =>
    vars[k] !== undefined ? String(vars[k]) : `{${k}}`,
  );
}

interface I18nContextValue {
  lang: Lang;
  locale: string;
  setLang: (next: Lang) => void;
  t: (key: MessageKey, vars?: Record<string, string | number>) => string;
}

const I18nContext = createContext<I18nContextValue>({
  lang: getCurrentLang(),
  locale: getCurrentLang() === "en" ? "en-US" : "es-ES",
  setLang: () => undefined,
  t: (key, vars) => translate(getCurrentLang(), key, vars),
});

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => getCurrentLang());

  useEffect(() => {
    setCurrentLang(lang);
  }, [lang]);

  const setLang = useCallback((next: Lang) => {
    setCurrentLang(next);
    setLangState(next);
  }, []);

  const t = useCallback(
    (key: MessageKey, vars?: Record<string, string | number>) => translate(lang, key, vars),
    [lang],
  );

  const value = useMemo<I18nContextValue>(
    () => ({
      lang,
      locale: lang === "en" ? "en-US" : "es-ES",
      setLang,
      t,
    }),
    [lang, setLang, t],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  return useContext(I18nContext);
}
