import type { KanbanColumnRecord, Lang } from "../types.ts";

export const LANG_STORAGE_KEY = "kadvora-pm-lang";

export type RoomPlaqueId =
  | "director"
  | "meetings"
  | "security"
  | "accounting"
  | "dev"
  | "qa"
  | "hr"
  | "cafe";

export interface RoomPlaqueSpec {
  id: RoomPlaqueId;
  x: number;
  y: number;
  width: number;
  height: number;
  cx: number;
  /** Safe right boundary before next wall obstacle (window / door / monitor / chart). */
  maxRight: number;
  label: string;
}

export const OFFICE_ROOM_PLAQUES: Record<Lang, Record<RoomPlaqueId, RoomPlaqueSpec>> = {
  es: {
    director: { id: "director", x: 28, y: 29, width: 128, height: 17, cx: 92, maxRight: 162, label: "DESPACHO DIRECTOR" },
    meetings: { id: "meetings", x: 436, y: 29, width: 80, height: 17, cx: 476, maxRight: 534, label: "REUNIONES" },
    security: { id: "security", x: 824, y: 29, width: 118, height: 17, cx: 883, maxRight: 948, label: "SEGURIDAD · SOC" },
    accounting: { id: "accounting", x: 1178, y: 29, width: 102, height: 17, cx: 1229, maxRight: 1312, label: "CONTABILIDAD" },
    dev: { id: "dev", x: 28, y: 350, width: 164, height: 17, cx: 110, maxRight: 194, label: "DESARROLLO · 6 PUESTOS" },
    qa: { id: "qa", x: 678, y: 381, width: 92, height: 17, cx: 724, maxRight: 772, label: "QA & RELEASES" },
    hr: { id: "hr", x: 978, y: 350, width: 48, height: 17, cx: 1002, maxRight: 1052, label: "RRHH" },
    cafe: { id: "cafe", x: 1240, y: 350, width: 78, height: 17, cx: 1279, maxRight: 1340, label: "ZONA CAFÉ" },
  },
  en: {
    director: { id: "director", x: 28, y: 29, width: 128, height: 17, cx: 92, maxRight: 162, label: "DIRECTOR OFFICE" },
    meetings: { id: "meetings", x: 436, y: 29, width: 80, height: 17, cx: 476, maxRight: 534, label: "MEETINGS" },
    security: { id: "security", x: 824, y: 29, width: 118, height: 17, cx: 883, maxRight: 948, label: "SECURITY · SOC" },
    accounting: { id: "accounting", x: 1178, y: 29, width: 102, height: 17, cx: 1229, maxRight: 1312, label: "ACCOUNTING" },
    dev: { id: "dev", x: 28, y: 350, width: 164, height: 17, cx: 110, maxRight: 194, label: "DEVELOPMENT · 6 DESKS" },
    qa: { id: "qa", x: 678, y: 381, width: 92, height: 17, cx: 724, maxRight: 772, label: "QA & RELEASES" },
    hr: { id: "hr", x: 978, y: 350, width: 48, height: 17, cx: 1002, maxRight: 1052, label: "HR" },
    cafe: { id: "cafe", x: 1240, y: 350, width: 78, height: 17, cx: 1279, maxRight: 1340, label: "CAFÉ ZONE" },
  },
};

const SYSTEM_KANBAN_LABELS: Record<Lang, Record<string, { title: string; subtitle: string }>> = {
  es: {
    queued: { title: "En cola / Plan", subtitle: "Esperando turno o planificación" },
    running: { title: "Trabajando", subtitle: "Agentes activos ahora mismo" },
    attention: { title: "Error / Revisar", subtitle: "Fallos o tareas detenidas" },
    done: { title: "Completado", subtitle: "Listas para revisar o mergear" },
    resolved: { title: "Historial resuelto", subtitle: "Fallos superados o descartados" },
  },
  en: {
    queued: { title: "Queued / Plan", subtitle: "Waiting in queue or planning" },
    running: { title: "Running", subtitle: "Agents actively working now" },
    attention: { title: "Error / Review", subtitle: "Failed or stopped runs" },
    done: { title: "Done", subtitle: "Ready to review or merge" },
    resolved: { title: "Resolved History", subtitle: "Superseded or dismissed failures" },
  },
};

export function localizeKanbanColumn(
  col: Pick<KanbanColumnRecord, "slug" | "title" | "subtitle" | "is_system">,
  lang: Lang,
): { title: string; subtitle: string } {
  if (col.is_system) {
    const localized = SYSTEM_KANBAN_LABELS[lang][col.slug];
    if (localized) return localized;
  }
  return { title: col.title, subtitle: col.subtitle };
}

function detectDemoMode(): boolean {
  const viteEnv = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;
  if (viteEnv?.VITE_DEMO_MODE === "true") return true;
  if (typeof window !== "undefined") {
    try {
      return new URLSearchParams(window.location.search).get("demo") === "1";
    } catch {
      return false;
    }
  }
  return false;
}

export function resolveInitialLang(isDemoOverride?: boolean): Lang {
  if (typeof window !== "undefined") {
    try {
      const q = new URLSearchParams(window.location.search).get("lang")?.toLowerCase();
      if (q === "es" || q === "en") return q;
    } catch {
      // ignore invalid URLSearchParams
    }
    try {
      const saved = window.localStorage.getItem(LANG_STORAGE_KEY);
      if (saved === "es" || saved === "en") return saved;
    } catch {
      // ignore storage restrictions
    }
  }

  const demo = isDemoOverride ?? detectDemoMode();
  if (demo) return "en";

  if (typeof navigator !== "undefined" && typeof navigator.language === "string") {
    return navigator.language.toLowerCase().startsWith("es") ? "es" : "en";
  }
  return "es";
}

let activeLang: Lang = resolveInitialLang();

export function getCurrentLang(): Lang {
  return activeLang;
}

export function setCurrentLang(lang: Lang): void {
  activeLang = lang;
  if (typeof document !== "undefined") {
    document.documentElement.lang = lang;
  }
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(LANG_STORAGE_KEY, lang);
    } catch {
      // ignore storage errors
    }
  }
}

export const ES_COMMON = {
  "api.serverUnreachable":
    "El servidor local (127.0.0.1:4310) no responde. Comprueba su estado con `pm server status` o reinícialo con `pm restart`.",
  "api.requestCancelled": "Solicitud cancelada.",
  "api.webPanelCaller": "Panel Web",
  "common.close": "Cerrar",
  "common.cancel": "Cancelar",
  "common.save": "Guardar",
  "common.loading": "Cargando…",
  "common.all": "Todos",
  "common.system": "Sistema",
  "status.running": "Activo",
  "status.starting": "Iniciando",
  "status.done": "Listo",
  "status.failed": "Error",
  "status.killed": "Detenido",
  "status.queued": "En cola",
  "resolution.superseded": "Superada",
  "resolution.dismissed": "Descartada",
  "resolution.retried": "Reintentando",
} as const;

export const EN_COMMON: Record<keyof typeof ES_COMMON, string> = {
  "api.serverUnreachable":
    "Local server (127.0.0.1:4310) is not responding. Check its status with `pm server status` or restart with `pm restart`.",
  "api.requestCancelled": "Request cancelled.",
  "api.webPanelCaller": "Web Dashboard",
  "common.close": "Close",
  "common.cancel": "Cancel",
  "common.save": "Save",
  "common.loading": "Loading…",
  "common.all": "All",
  "common.system": "System",
  "status.running": "Running",
  "status.starting": "Starting",
  "status.done": "Done",
  "status.failed": "Failed",
  "status.killed": "Stopped",
  "status.queued": "Queued",
  "resolution.superseded": "Superseded",
  "resolution.dismissed": "Dismissed",
  "resolution.retried": "Retrying",
};
