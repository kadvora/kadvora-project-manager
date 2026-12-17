/**
 * Translation keys for App shell, Office2D, OfficePixelArt, HorizontalScrollRail, and OfficePopupModal.
 */
export const ES_OFFICE = {
  // Navigation
  "nav.ariaLabel": "Navegación principal",
  "nav.office": "Oficina 2D",
  "nav.missions": "Tablero de Tareas",
  "nav.costs": "Gastos y Uso",
  "nav.roster": "Proveedores",
  "nav.lessons": "Lecciones",

  // Header / Global controls
  "header.demoInteractive": "Demo interactiva",
  "header.live": "En vivo",
  "header.reconnecting": "Reconectando",
  "header.providersTitle": "Ver y configurar proveedores disponibles",
  "header.providersCount": "{available}/{total} proveedores",
  "header.filterByProject": "Filtrar por proyecto",
  "header.allProjects": "Todos los proyectos",
  "header.allProjectsCount": "Todos los proyectos ({count})",
  "header.projectCount": "{count} proyectos",
  "header.projectCountOne": "1 proyecto",
  "header.activeRunsCompact": "{count} en curso",
  "header.runsCount": "{count} tareas",
  "header.runsCountOne": "1 tarea",
  "header.searchProjects": "Buscar proyecto…",
  "header.noProjectsYet": "Aún no hay proyectos registrados",
  "header.noProjectsMatch": "Ningún proyecto coincide con la búsqueda",
  "header.languageSwitchLabel": "Idioma de la interfaz",
  "header.switchToEs": "Cambiar idioma a Español",
  "header.switchToEn": "Cambiar idioma a Inglés",
  "header.switchToLight": "Cambiar a modo claro",
  "header.switchToDark": "Cambiar a modo oscuro",
  "header.themeLight": "Claro",
  "header.themeDark": "Oscuro",
  "header.templatesTitle": "Lanzar una plantilla de equipo completa en 1 clic",
  "header.templates": "Plantillas",
  "header.delegateTask": "Delegar tarea",

  // Footer
  "footer.tagline": "Orquestador multi-CLI y multi-API local",

  // HorizontalScrollRail
  "rail.defaultHint": "Desliza con las flechas, rueda del ratón o arrastrando el fondo del tablero",
  "rail.scrollLeftAria": "Desplazar tablero a la izquierda",
  "rail.scrollRightAria": "Desplazar tablero a la derecha",
  "rail.left": "Izquierda",
  "rail.right": "Derecha",

  // Office2D top bar & controls
  "office.label": "Oficina",
  "office.projectOfficeFallback": "Oficina del Proyecto",
  "office.allProjects": "Todos los proyectos",
  "office.mainHq": "Sede Principal",
  "office.clickHint": "Haz clic en agentes, despachos o pizarras para inspeccionar",
  "office.dayCycleTitle":
    "Ciclo de luz de la oficina (haz clic para alternar: Automático según hora real · Día · Atardecer · Noche · Amanecer)",
  "office.phase.day": "Día",
  "office.phase.dawn": "Amanecer",
  "office.phase.dusk": "Atardecer",
  "office.phase.night": "Noche",
  "office.phase.auto": "Auto · {phase}",
  "office.autonomyTitle": "Política de autonomía aplicada al proyecto y a los workers en worktree",
  "office.autonomyLabel": "Autonomía:",
  "office.autonomyAria": "Perfil de autonomía del proyecto",
  "office.autonomy.supervised": "Supervisado",
  "office.autonomy.projectAutonomous": "Autónomo proyecto",
  "office.autonomy.fullAuto": "Full Auto (YOLO)",
  "office.activeCount": "{count} activos",
  "office.meetingChipTitle": "Abrir acuerdos y chat de la reunión",
  "office.meetingCount": "Reunión ({count})",
  "office.restoreArchived": "Mostrar {count} retirados",
  "office.stageAria": "Oficina interactiva pixel art 2D de 8 salas",

  // OfficePixelArt (Cat)
  "office.catAriaLabel": "Mishi, gato de la oficina. Pulsa Enter o Espacio para acariciarlo.",
  "office.catTitle": "Mishi · Gato de la oficina (haz clic para acariciarlo)",
  "office.catMeow": "♥ Miau!",

  // Office2D hotspots & overflow badges
  "office.hotspot.extraDirectorTitle":
    "El Director tiene otras tareas activas agrupadas en el Kanban (sin duplicar avatares)",
  "office.hotspot.extraTaskOne": "+{count} tarea",
  "office.hotspot.extraTasksMany": "+{count} tareas",
  "office.hotspot.viewKanban": "Ver Kanban",
  "office.hotspot.lessons": "Lecciones",
  "office.hotspot.boardAndChat": "Acuerdos y Chat",
  "office.hotspot.extraSecurityTitle":
    "Hay auditorías de seguridad adicionales en este departamento. Haz clic para verlas.",
  "office.hotspot.extraInRoom": "+{count} en sala",
  "office.hotspot.securityAudit": "Seguridad · Auditar",
  "office.hotspot.accountingQuotas": "Contable · Cuotas",
  "office.hotspot.hiddenActiveTitle":
    "Hay más tareas activas que mesas disponibles en planta. Haz clic para ver el Kanban.",
  "office.hotspot.extraQueued": "+{count} en cola",
  "office.hotspot.extraQaTitle":
    "Hay tareas de QA adicionales en este departamento. Haz clic para verlas.",
  "office.hotspot.qaTestsMerge": "QA · Tests y Merge",
  "office.hotspot.hrHire": "RRHH · Contratar",
  "office.hotspot.hiddenLoungeTitle":
    "{count} agentes completados más descansando en Zona Café. Haz clic para ver sus tareas completadas.",
  "office.hotspot.extraHistory": "+{count} descansando",

  // Office2D Director & Agent popovers / cards
  "office.director.popoverTitle": "Director · Chat Principal",
  "office.director.coordinatingOne": "Coordinando {count} agente en planta en este momento.",
  "office.director.coordinatingMany": "Coordinando {count} agentes en planta en este momento.",
  "office.director.idle":
    "En su despacho esperando órdenes desde tu terminal o el panel para orquestar al equipo.",
  "office.director.statusCoordinating": "● Coordinando",
  "office.director.statusAvailable": "● Disponible",
  "office.director.clickKanban": "Clic para ver Kanban →",
  "office.origin.direct": "Directo",
  "office.origin.subagent": "Subagente",
  "office.origin.director": "Director",
  "office.agent.clickInspect": "Clic para inspeccionar →",
  "office.card.meeting": "Reunión",
  "office.card.blockedReview": "Bloqueado · Revisar",

  // Office2D empty office banner
  "office.empty.title": "Oficina lista · Sin agentes en planta todavía",
  "office.empty.prefix": "Haz clic en ",
  "office.empty.roomSecurity": "Seguridad",
  "office.empty.roomQa": "QA & Releases",
  "office.empty.roomHr": "RRHH",
  "office.empty.roomAccounting": "Contabilidad",
  "office.empty.orRun": " o ejecuta ",
  "office.empty.suffix":
    " desde cualquier proyecto para ver a tus agentes trabajar aquí en vivo.",
  "office.empty.launchFirst": "Lanzar primer agente",

  // OfficePopupModal shared
  "popup.closeAria": "Cerrar pop-up",
  "popup.engineLabel": "Motor:",
  "popup.isolation.readonly": "Solo lectura",
  "popup.isolation.worktree": "Worktree Git",
  "popup.resolution.superseded": "superada",
  "popup.resolution.dismissed": "descartada",
  "popup.resolution.retried": "reintentada",
  "popup.hideTechDetail": "Ocultar detalle técnico",
  "popup.showTechDetailKey": "Ver detalle técnico ({key})",

  // Popup 1: Accounting
  "popup.accounting.title": "Despacho de Contabilidad · Cuotas y Gastos",
  "popup.accounting.cta": "Abrir Gastos y Uso completo",
  "popup.accounting.apiSpend30d": "Gasto real APIs (30d)",
  "popup.accounting.subEquiv": "Uso Suscripciones (equiv.)",
  "popup.accounting.promptsTokens": "Prompts / Tokens",

  // Popup 2: HR
  "popup.hr.title": "RRHH · Contratar Agentes para {project}",
  "popup.hr.cta": "Configurar Proveedores y Modelos",
  "popup.hr.bannerLead": "Despacho de RRHH · Contratación:",
  "popup.hr.bannerBeforeProject": "Desde aquí puedes incorporar nuevos especialistas a",
  "popup.hr.bannerBeforeCmd":
    "en un clic (o dejar que el Director los incorpore automáticamente vía",
  "popup.hr.bannerAfterCmd":
    "). Cada agente nuevo entra con su propio escritorio y worktree Git aislado.",
  "popup.hr.providersHeading": "Proveedores / Candidatos disponibles hoy ({active}/{total})",
  "popup.hr.providerInactive": "(inactivo)",
  "popup.hr.noModel": "(sin modelo)",
  "popup.hr.subscription": "Suscripción",
  "popup.hr.quickHireHeading": "Contratar perfil rápido",
  "popup.hr.customProfile": "Perfil personalizado",
  "popup.hr.suggestedLabel": "Sugerido:",
  "popup.hr.hireAction": "Incorporar →",

  // Popup 3: Security
  "popup.security.title": "Despacho de Seguridad · Auditorías ({project})",
  "popup.security.cta": "Ver auditorías en Tablero",
  "popup.security.bannerLead": "Despacho de Seguridad · SOC:",
  "popup.security.bannerPart1": "Lanza auditorías defensivas sobre",
  "popup.security.bannerPart2": "en modo",
  "popup.security.bannerReadonly": "solo lectura",
  "popup.security.bannerPart3": "(sin modificar tu código). Puedes ejecutarlas con",
  "popup.security.bannerOrWith": "o con",
  "popup.security.bannerPart4":
    "(usando tus modelos de Lutheos / OpenUncensored con todas tus skills de auditoría).",
  "popup.security.oneClickHeading": "Auditorías de seguridad en 1 clic",
  "popup.security.customAudit": "Auditoría personalizada",
  "popup.security.launchAction": "Lanzar auditoría →",
  "popup.security.historyHeading": "Historial reciente de Seguridad ({count})",
  "popup.security.emptyHistory":
    "Aún no se han ejecutado auditorías de seguridad en esta oficina. Lanza una arriba y el agente se sentará en el Despacho de Seguridad mientras inspecciona tu código.",

  // Popup 4: QA & Releases
  "popup.qa.title": "QA & Releases · Tests y Ramas ({project})",
  "popup.qa.cta": "Abrir Tablero de Tareas",
  "popup.qa.bannerLead": "Laboratorio de QA & Releases:",
  "popup.qa.bannerPart1": "Verifica tests, lint, compilación y prepara ramas worktree de",
  "popup.qa.bannerPart2": "antes de integrarlas. Los agentes con rol",
  "popup.qa.bannerOr": "o",
  "popup.qa.bannerPart3": "trabajan directamente dentro de esta sala.",
  "popup.qa.oneClickHeading": "Acciones QA & Verificación en 1 clic",
  "popup.qa.customTask": "Tarea QA personalizada",
  "popup.qa.launchAction": "Lanzar QA →",
  "popup.qa.historyHeading": "Actividad reciente de QA & Releases ({count})",
  "popup.qa.emptyHistory":
    "Aún no se han ejecutado tareas de QA en esta oficina. Lanza una arriba y el especialista trabajará dentro del laboratorio de QA.",
  "popup.qa.branchesHeading": "Ramas Worktree listas para revisar / mergear ({count})",
  "popup.qa.emptyBranches":
    "No hay ramas worktree pendientes de merge ahora mismo en esta oficina.",
  "popup.qa.inspectMerge": "Inspeccionar / Merge →",

  // Popup 5: Kanban
  "popup.kanban.title": "Pizarra del Director · Tablero de Tareas ({project})",
  "popup.kanban.cta": "Abrir Tablero de Tareas completo",
  "popup.kanban.railHint":
    "Tamaño fijo sin saltos · Usa flechas, rueda del ratón o arrastra el fondo para moverte a los lados",
  "popup.kanban.createdBy": "Creada por {author}",
  "popup.kanban.emptyColumn": "Sin tareas ahora",

  // Popup 6: Contracts / Board & Chat
  "popup.contracts.title": "Sala de Reuniones · Acuerdos Técnicos y Chat",
  "popup.contracts.cta": "Editar en Tablero de Tareas",
  "popup.contracts.bannerLead": "¿Qué ves aquí?",
  "popup.contracts.bannerBody":
    "Decisiones que el equipo apunta para trabajar en paralelo sin pisarse y su chat interno. Para contratar nuevos agentes tienes el despacho de",
  "popup.contracts.bannerHr": "RRHH",
  "popup.contracts.agreementsHeading": "Acuerdos compartidos ({count})",
  "popup.contracts.emptyAgreements": "Sin acuerdos publicados aún.",
  "popup.contracts.chatHeading": "Chat interno entre agentes ({count})",
  "popup.contracts.emptyMessages": "Sin mensajes recientes.",
  "popup.contracts.wholeTeam": "Todo el equipo",

  // Popup 7: Lessons
  "popup.lessons.title": "Librería de Lecciones · {project} + Globales",
  "popup.lessons.cta": "Gestionar Lecciones completo",
  "popup.lessons.bannerLead": "¿Qué es la librería de lecciones?",
  "popup.lessons.bannerBeforeProject": "Es la memoria anti-errores de",
  "popup.lessons.bannerAfterProject":
    "(más las reglas globales que aplican a todas tus oficinas). Cada ficha resume en lenguaje claro qué falló y cómo lo evita el equipo a partir de ahora.",
  "popup.lessons.empty": "Sin lecciones guardadas todavía para esta oficina.",
  "popup.lessons.scopeGlobal": "Global · Todas las oficinas",
  "popup.lessons.scopeProject": "Solo {project}",
  "popup.lessons.whatFailed": "Qué falló",
  "popup.lessons.howPrevented": "Cómo se evita",
  "popup.lessons.showTechDetail": "Ver detalle técnico para agentes",

  // Popup 8: Café Zone (Completed / Resting agents)
  "popup.cafe.title": "Zona Café · Agentes en descanso ({project})",
  "popup.cafe.cta": "Ver Tablero completo",
  "popup.cafe.bannerLead": "¿Quién descansa aquí?",
  "popup.cafe.bannerBody":
    "Los agentes que ya completaron su tarea vienen a la Zona Café (en planta se muestran hasta 3 avatares para evitar solapamientos). Haz clic en cualquiera para inspeccionar su resultado o diff.",
  "popup.cafe.completedHeading": "Tareas completadas ({count})",
  "popup.cafe.empty": "Aún no hay tareas completadas descansando en la Zona Café.",
  "popup.cafe.showingRange": "Mostrando {start}–{end} de {total}",
  "popup.cafe.perPage": "Por página:",
  "popup.cafe.prevPage": "Anterior",
  "popup.cafe.nextPage": "Siguiente",
  "popup.cafe.paginationAria": "Paginación de tareas completadas",
} as const;

export const EN_OFFICE: Record<keyof typeof ES_OFFICE, string> = {
  // Navigation
  "nav.ariaLabel": "Main navigation",
  "nav.office": "2D Office",
  "nav.missions": "Task Board",
  "nav.costs": "Costs & Usage",
  "nav.roster": "Providers",
  "nav.lessons": "Lessons",

  // Header / Global controls
  "header.demoInteractive": "Interactive Demo",
  "header.live": "Live",
  "header.reconnecting": "Reconnecting",
  "header.providersTitle": "View and configure available providers",
  "header.providersCount": "{available}/{total} providers",
  "header.filterByProject": "Filter by project",
  "header.allProjects": "All projects",
  "header.allProjectsCount": "All projects ({count})",
  "header.projectCount": "{count} projects",
  "header.projectCountOne": "1 project",
  "header.activeRunsCompact": "{count} active",
  "header.runsCount": "{count} runs",
  "header.runsCountOne": "1 run",
  "header.searchProjects": "Search projects…",
  "header.noProjectsYet": "No projects registered yet",
  "header.noProjectsMatch": "No matching projects",
  "header.languageSwitchLabel": "Interface language",
  "header.switchToEs": "Switch language to Spanish",
  "header.switchToEn": "Switch language to English",
  "header.switchToLight": "Switch to light mode",
  "header.switchToDark": "Switch to dark mode",
  "header.themeLight": "Light",
  "header.themeDark": "Dark",
  "header.templatesTitle": "Launch a full team template in 1 click",
  "header.templates": "Templates",
  "header.delegateTask": "Delegate task",

  // Footer
  "footer.tagline": "Local multi-CLI & multi-API orchestrator",

  // HorizontalScrollRail
  "rail.defaultHint": "Scroll with the arrows, mouse wheel, or by dragging the board background",
  "rail.scrollLeftAria": "Scroll board left",
  "rail.scrollRightAria": "Scroll board right",
  "rail.left": "Left",
  "rail.right": "Right",

  // Office2D top bar & controls
  "office.label": "Office",
  "office.projectOfficeFallback": "Project Office",
  "office.allProjects": "All projects",
  "office.mainHq": "Main HQ",
  "office.clickHint": "Click agents, rooms, or whiteboards to inspect",
  "office.dayCycleTitle":
    "Office lighting cycle (click to toggle: Auto by local time · Day · Dusk · Night · Dawn)",
  "office.phase.day": "Day",
  "office.phase.dawn": "Dawn",
  "office.phase.dusk": "Dusk",
  "office.phase.night": "Night",
  "office.phase.auto": "Auto · {phase}",
  "office.autonomyTitle": "Autonomy policy applied to the project and worktree workers",
  "office.autonomyLabel": "Autonomy:",
  "office.autonomyAria": "Project autonomy profile",
  "office.autonomy.supervised": "Supervised",
  "office.autonomy.projectAutonomous": "Project Auto",
  "office.autonomy.fullAuto": "Full Auto (YOLO)",
  "office.activeCount": "{count} active",
  "office.meetingChipTitle": "Open meeting board & chat",
  "office.meetingCount": "Meeting ({count})",
  "office.restoreArchived": "Show {count} hidden",
  "office.stageAria": "Interactive 8-room 2D pixel art office",

  // OfficePixelArt (Cat)
  "office.catAriaLabel": "Mishi, the office cat. Press Enter or Space to pet him.",
  "office.catTitle": "Mishi · Office cat (click to pet)",
  "office.catMeow": "♥ Meow!",

  // Office2D hotspots & overflow badges
  "office.hotspot.extraDirectorTitle":
    "The Director has additional active tasks grouped in the Kanban (without duplicating avatars)",
  "office.hotspot.extraTaskOne": "+{count} task",
  "office.hotspot.extraTasksMany": "+{count} tasks",
  "office.hotspot.viewKanban": "View Kanban",
  "office.hotspot.lessons": "Lessons",
  "office.hotspot.boardAndChat": "Board & Chat",
  "office.hotspot.extraSecurityTitle":
    "There are additional security audits in this department. Click to view them.",
  "office.hotspot.extraInRoom": "+{count} in room",
  "office.hotspot.securityAudit": "Security · Audit",
  "office.hotspot.accountingQuotas": "Finance · Quotas",
  "office.hotspot.hiddenActiveTitle":
    "There are more active tasks than available desks on the floor. Click to view the Kanban.",
  "office.hotspot.extraQueued": "+{count} queued",
  "office.hotspot.extraQaTitle":
    "There are additional QA tasks in this department. Click to view them.",
  "office.hotspot.qaTestsMerge": "QA · Tests & Merge",
  "office.hotspot.hrHire": "HR · Hire",
  "office.hotspot.hiddenLoungeTitle":
    "{count} more completed agents resting in Café Zone. Click to inspect their completed tasks.",
  "office.hotspot.extraHistory": "+{count} resting",

  // Office2D Director & Agent popovers / cards
  "office.director.popoverTitle": "Director · Main Chat",
  "office.director.coordinatingOne": "Coordinating {count} agent on the floor right now.",
  "office.director.coordinatingMany": "Coordinating {count} agents on the floor right now.",
  "office.director.idle":
    "In the office awaiting orders from your terminal or dashboard to orchestrate the team.",
  "office.director.statusCoordinating": "● Coordinating",
  "office.director.statusAvailable": "● Available",
  "office.director.clickKanban": "Click to view Kanban →",
  "office.origin.direct": "Direct",
  "office.origin.subagent": "Subagent",
  "office.origin.director": "Director",
  "office.agent.clickInspect": "Click to inspect →",
  "office.card.meeting": "Meeting",
  "office.card.blockedReview": "Blocked · Review",

  // Office2D empty office banner
  "office.empty.title": "Office ready · No agents on the floor yet",
  "office.empty.prefix": "Click ",
  "office.empty.roomSecurity": "Security",
  "office.empty.roomQa": "QA & Releases",
  "office.empty.roomHr": "HR",
  "office.empty.roomAccounting": "Accounting",
  "office.empty.orRun": ", or run ",
  "office.empty.suffix": " from any project to watch your agents work live here.",
  "office.empty.launchFirst": "Launch first agent",

  // OfficePopupModal shared
  "popup.closeAria": "Close popup",
  "popup.engineLabel": "Engine:",
  "popup.isolation.readonly": "Read-only",
  "popup.isolation.worktree": "Git Worktree",
  "popup.resolution.superseded": "superseded",
  "popup.resolution.dismissed": "dismissed",
  "popup.resolution.retried": "retried",
  "popup.hideTechDetail": "Hide technical detail",
  "popup.showTechDetailKey": "Show technical detail ({key})",

  // Popup 1: Accounting
  "popup.accounting.title": "Accounting Office · Quotas & Costs",
  "popup.accounting.cta": "Open full Costs & Usage",
  "popup.accounting.apiSpend30d": "Actual API spend (30d)",
  "popup.accounting.subEquiv": "Subscription usage (equiv.)",
  "popup.accounting.promptsTokens": "Prompts / Tokens",

  // Popup 2: HR
  "popup.hr.title": "HR · Hire Agents for {project}",
  "popup.hr.cta": "Configure Providers & Models",
  "popup.hr.bannerLead": "HR Office · Hiring:",
  "popup.hr.bannerBeforeProject": "From here you can onboard new specialists into",
  "popup.hr.bannerBeforeCmd":
    "in one click (or let the Director add them automatically via",
  "popup.hr.bannerAfterCmd":
    "). Each new agent gets their own desk and isolated Git worktree.",
  "popup.hr.providersHeading": "Available providers / candidates today ({active}/{total})",
  "popup.hr.providerInactive": "(inactive)",
  "popup.hr.noModel": "(no model)",
  "popup.hr.subscription": "Subscription",
  "popup.hr.quickHireHeading": "Quick-hire role",
  "popup.hr.customProfile": "Custom profile",
  "popup.hr.suggestedLabel": "Suggested:",
  "popup.hr.hireAction": "Onboard →",

  // Popup 3: Security
  "popup.security.title": "Security Office · Audits ({project})",
  "popup.security.cta": "View audits on Task Board",
  "popup.security.bannerLead": "Security Office · SOC:",
  "popup.security.bannerPart1": "Launch defensive security audits on",
  "popup.security.bannerPart2": "in",
  "popup.security.bannerReadonly": "read-only",
  "popup.security.bannerPart3": "mode (without modifying your code). Run them with",
  "popup.security.bannerOrWith": "or with",
  "popup.security.bannerPart4":
    "(using your Lutheos / OpenUncensored models with all your audit skills).",
  "popup.security.oneClickHeading": "1-click security audits",
  "popup.security.customAudit": "Custom audit",
  "popup.security.launchAction": "Launch audit →",
  "popup.security.historyHeading": "Recent Security history ({count})",
  "popup.security.emptyHistory":
    "No security audits have run in this office yet. Launch one above and the agent will sit in the Security Office while inspecting your code.",

  // Popup 4: QA & Releases
  "popup.qa.title": "QA & Releases · Tests & Branches ({project})",
  "popup.qa.cta": "Open Task Board",
  "popup.qa.bannerLead": "QA & Releases Lab:",
  "popup.qa.bannerPart1": "Verify tests, lint, builds, and prepare worktree branches for",
  "popup.qa.bannerPart2": "before merging. Agents with role",
  "popup.qa.bannerOr": "or",
  "popup.qa.bannerPart3": "work directly inside this room.",
  "popup.qa.oneClickHeading": "1-click QA & Verification actions",
  "popup.qa.customTask": "Custom QA task",
  "popup.qa.launchAction": "Launch QA →",
  "popup.qa.historyHeading": "Recent QA & Releases activity ({count})",
  "popup.qa.emptyHistory":
    "No QA tasks have run in this office yet. Launch one above and the specialist will work inside the QA lab.",
  "popup.qa.branchesHeading": "Worktree branches ready to review / merge ({count})",
  "popup.qa.emptyBranches":
    "No worktree branches are pending merge right now in this office.",
  "popup.qa.inspectMerge": "Inspect / Merge →",

  // Popup 5: Kanban
  "popup.kanban.title": "Director's Whiteboard · Task Board ({project})",
  "popup.kanban.cta": "Open full Task Board",
  "popup.kanban.railHint":
    "Fixed layout with no jumps · Use arrows, mouse wheel, or drag the background to scroll horizontally",
  "popup.kanban.createdBy": "Created by {author}",
  "popup.kanban.emptyColumn": "No tasks right now",

  // Popup 6: Contracts / Board & Chat
  "popup.contracts.title": "Meeting Room · Technical Board & Chat",
  "popup.contracts.cta": "Edit on Task Board",
  "popup.contracts.bannerLead": "What is shown here?",
  "popup.contracts.bannerBody":
    "Decisions the team logs so they can work in parallel without stepping on each other, plus their internal chat. To hire new agents, use the",
  "popup.contracts.bannerHr": "HR office",
  "popup.contracts.agreementsHeading": "Shared agreements ({count})",
  "popup.contracts.emptyAgreements": "No agreements published yet.",
  "popup.contracts.chatHeading": "Internal agent chat ({count})",
  "popup.contracts.emptyMessages": "No recent messages.",
  "popup.contracts.wholeTeam": "Whole team",

  // Popup 7: Lessons
  "popup.lessons.title": "Lessons Library · {project} + Global",
  "popup.lessons.cta": "Manage full Lessons",
  "popup.lessons.bannerLead": "What is the lessons library?",
  "popup.lessons.bannerBeforeProject": "It is the anti-error memory for",
  "popup.lessons.bannerAfterProject":
    "(plus global rules that apply across all your offices). Each card summarizes in plain language what failed and how the team prevents it going forward.",
  "popup.lessons.empty": "No lessons saved for this office yet.",
  "popup.lessons.scopeGlobal": "Global · All offices",
  "popup.lessons.scopeProject": "{project} only",
  "popup.lessons.whatFailed": "What failed",
  "popup.lessons.howPrevented": "How it's prevented",
  "popup.lessons.showTechDetail": "Show technical detail for agents",

  // Popup 8: Café Zone (Completed / Resting agents)
  "popup.cafe.title": "Café Zone · Resting Agents ({project})",
  "popup.cafe.cta": "Open full Task Board",
  "popup.cafe.bannerLead": "Who rests here?",
  "popup.cafe.bannerBody":
    "Agents who finished their task unwind in the Café Zone (up to 3 avatars sit on the floor so they never stack). Click any completed task below to inspect its summary or diff.",
  "popup.cafe.completedHeading": "Completed tasks ({count})",
  "popup.cafe.empty": "No completed tasks resting in the Café Zone yet.",
  "popup.cafe.showingRange": "Showing {start}–{end} of {total}",
  "popup.cafe.perPage": "Per page:",
  "popup.cafe.prevPage": "Previous",
  "popup.cafe.nextPage": "Next",
  "popup.cafe.paginationAria": "Completed tasks pagination",
};
