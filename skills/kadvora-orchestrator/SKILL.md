---
name: kadvora-orchestrator
description: >-
  Multi-CLI orchestration protocol for Kadvora Agent Hub (`pm`). Activate when
  starting a new project, planning a medium/large feature, delegating subtasks
  to another CLI or isolated API provider (`agy`, `codex`, `claude`, `opencode`,
  `openrouter`, `lutheos`, `openuncensored`, or custom APIs), coordinating
  parallel Git worktrees, or running post-mortems on agent errors.
---

# Kadvora Multi-CLI Orchestrator (`pm`)

Usa este protocolo cuando trabajes como agente principal ("Director") en cualquier proyecto del usuario, independientemente de si estás corriendo en **Antigravity (`agy`)**, **Codex**, **Claude Code** u **OpenCode**.

## 1. Descubrimiento al arrancar (nunca asumas suscripciones)
1. Antes de proponer modelos o delegaciones, ejecuta:
   ```bash
   pm roster --json
   ```
   (o la herramienta MCP `list_available_providers`) para saber exactamente qué CLIs, suscripciones y APIs están activos hoy en esta máquina.
2. Si el usuario pide iniciar un proyecto o feature grande, hazle primero **3–5 preguntas cortas de aclaración** (cada una con tu opción recomendada) antes de escribir código.

## 2. Múltiples claves API y desambiguación de modelos (OpenRouter, Lutheos, OpenUncensored, etc.)
- Cada API externa está configurada como un **proveedor independiente** con su propia API key (`OPENROUTER_API_KEY`, `LUTHEOS_API_KEY`, `OPENUNCENSORED_API_KEY`, etc.), su propio `base_url` y su propio catálogo `models` en `pm roster --json`.
- Cuando el usuario pida delegar usando una API o clave concreta (p. ej. *"lanza un agente con Lutheos"*, *"usa DeepSeek de OpenUncensored"*, *"usa OpenRouter"*):
  1. Consulta `pm roster --json` (o `list_available_providers`) para comprobar `available`, `api_key_env`, `base_url` y los `models` exactos de **ese** proveedor.
  2. Pasa **siempre** ambos parámetros explícitos: `--provider <id_exacto> --model <modelo_de_ese_proveedor>` (o `delegate_task(provider="lutheos", model="deepseek-v4.1-flash-abliterated", ...)`).
  3. **Nunca mezcles** IDs de modelo entre proveedores aunque compartan familia (p. ej. `deepseek/deepseek-v4.1-flash-1214` es de `openrouter`, `deepseek-v4.1-flash-abliterated` es de `lutheos` y `deepseek-v4.1-flash-1214-uncensored` es de `openuncensored`).

## 3. Cuándo delegar y cuándo NO (ahorro real de cuota)
- **NO delegues** tareas pequeñas (< 5–10 min, 1–3 archivos, fixes simples): resuélvelas directamente en tu sesión para evitar pagar overhead de arranque en otro CLI.
- **SÍ delega** con `pm delegate` (o `delegate_task`) cuando aporte retorno claro:
  - Módulos medianos/grandes en paralelo (p. ej. backend y frontend a la vez en worktrees separados).
  - **Director Paralelo (no bloqueante, compatible con `agy`, `codex`, `claude` y `opencode`):** cuando el usuario te envíe varias tareas independientes o quieras lanzar un abanico sin quedar bloqueado en un único turno, usa **`delegate_task(..., wait=False)`** (MCP) o **`pm delegate --async ...`** (CLI). El Hub daemon local (`pm start`) encola las tareas en SQLite respetando `max_concurrent_runs` (por defecto `3`) y `max_concurrent_per_provider` (por defecto `2`), crea cada worktree desde `HEAD` fresco al adquirir turno y te devuelve el `run_id` tras la admisión sin esperar a la ejecución para que puedas recibir nuevos prompts del usuario y consultar progreso con `get_run_status` / `list_project_runs`.
  - Separar razonamiento caro (Director: `gpt-6.3-astra`, `carbon`, `opus`) de ejecución mecánica/rápida (`hydrogen`, `deepseek` en OpenRouter/OpenCode).
  - Auditoría o code review con una **familia de modelo distinta** a la que escribió el código.
  - Continuar un módulo ya abierto por un especialista usando **`pm resume <run_id> "<instrucción>"`** (o `pm resume --async` / `resume_task(..., wait=False)`) para aprovechar el contexto y *prompt caching* de la sesión previa. Nota: una vez que un worktree fue mergeado o descartado, `pm` bloquea su reanudación para evitar ramas huérfanas; lanza una tarea nueva desde la rama base actualizada.

### Mapa obligatorio de roles por despacho (`--role` / `role_name`)
Asigna siempre el rol correcto para que el agente trabaje en su departamento de la Oficina 2D y quede clasificado en su historial (`role_name` decide el despacho; `origin` solo indica si lo ejecutó el Director directamente, un subagente o un worker delegado):
- **`security` o `auditor`** *(siempre con `--isolation readonly`)* → **Despacho Seguridad · SOC** (auditorías OWASP, auth, secretos, dependencias, revisión de vulnerabilidades).
- **`qa`, `tester` o `release`** → **Despacho QA & Releases** (suites de tests, lint, typecheck, build, validación pre-merge y cobertura).
- **`frontend`, `backend`, `architect`, `infra`, `devops`, `setup`, `docker`, `reviewer` o `worker`** → **Zona de Desarrollo · Worktrees** (implementación, arquitectura, revisiones e infraestructura junto al rack de servidores de Desarrollo).
- **`director` u `orchestrator`** → **Despacho del Director** (exclusivamente planificación y orquestación global; nunca pongas `frontend`, `backend`, `architect` ni `infra` como `director`).

### Visibilidad en vivo del Director, Fases de Infraestructura y Subagentes Nativos
Para que el Tablero Kanban y la Oficina 2D nunca queden vacíos durante trabajo directo o subagentes nativos:
1. **Un solo Director activo por proyecto:** si abres un run paraguas de coordinación con `register_external_run(task_title="...", role_name="director", origin="director", project_path=...)`, actualízalo con `update_external_run(run_id, progress_note="...")` y ciérralo con `complete_external_run` al terminar. **NUNCA** registres subtareas técnicas ni subagentes en paralelo con `role_name="director"` (el backend los reclasificará automáticamente a su departamento para evitar clones de Director).
2. **Trabajo directo técnico / Fase 0 de Infraestructura (Docker, CI/CD, migraciones, fixes):** pasa siempre el `role_name` real de su departamento (`"infra"`, `"backend"`, `"frontend"`, `"qa"` o `"security"`) con `origin="director"`.
3. **Subagentes nativos (`invoke_subagent` / `/swarm`):** da de alta cada subagente con `register_external_run(task_title="...", role_name="backend"|"frontend"|"qa"|"security"|"infra", origin="subagent", parent_run_id=<director_run_id>)` al lanzarlo y ciérralo con `complete_external_run` cuando termine.

## 4. Perfiles de Autonomía, ramas Git y aislamiento
- **Perfiles de autonomía por proyecto (`get_project_autonomy` / `set_project_autonomy` / `pm project autonomy`):**
  - `project_autonomous` *(por defecto)*: en `--isolation worktree` habilita comandos acotados dentro del sandbox del worktree (`agy --mode auto --sandbox` + `permissions.allow/deny`, `codex --full-auto`) para ejecutar tests, linters y compilaciones sin bloqueos headless, manteniendo siempre bloqueados `git push --force`, `rm -rf /` y `sudo`.
  - `supervised`: solo ediciones en `worktree` (sin comandos automáticos en headless).
  - `full_auto`: ejecución desatendida sin prompts salvo guardarraíles irreversibles.
- **Auditorías, investigación o planes:** `--isolation readonly` (solo lectura de archivos, sin mutaciones). El runner inyecta automáticamente en los drivers CLI headless (`agy`, `codex`, `claude`, `opencode`) un guardrail de solo lectura sin comandos de terminal; aun así, **nunca** pidas a un worker `readonly` que ejecute comandos shell (`bash`, `pytest`, `npm`, etc.) — usa `worktree` si necesita terminal.
- **Edición de código en paralelo:** `--isolation worktree` (por defecto). `pm` crea automáticamente una sub-rama `agents/<rama-base-slug>/<rol>-<id>` dentro de `.pm-worktrees/<run_id>` a partir de la rama activa (p. ej. `feature/auth`), **sin tocar `main` directamente**.
- Al terminar un worker, inspecciona su `git_diff_stat` y tests; si pasa verificación, integra con `pm merge <run_id>` (o descarta explícitamente con `pm discard <run_id>`).

## 5. Comunicación entre agentes, tablero Kanban y prevención de bucles
- Publica acuerdos técnicos compartidos (esquemas DB, endpoints, tipos, estrategia Git) en la pizarra de misión antes de lanzar workers paralelos:
  ```bash
  pm board set api_contract "<acuerdo técnico breve>"
  ```
- Para avisos o bloqueos entre roles usa `pm msg send --to <parent|all|rol> "<mensaje>"` y consulta `pm msg inbox`.
- Si el proyecto necesita fases adicionales en el tablero Kanban (p. ej. `Revisión / QA`, `Seguridad`, `Listo para Merge`), el Director puede crearlas y mover tareas dinámicamente:
  ```bash
  pm kanban add "Revisión / QA" --subtitle "Validación cruzada antes de merge" --color violet
  pm kanban move <run_id> revision_qa
  ```
  (o usando las herramientas MCP `create_kanban_column` y `move_task_column`).
- Respeta los guardrails automáticos de `pm` (no delegues de vuelta a un proveedor ancestro activo en la cadena ni excedas la profundidad máxima).

## 6. Gestión de fallos, reintentos (`--supersedes`) y Auto-mejora continua
- **Auto-triage, detección de atascos y buzón del Director:** cuando un worker pasa a `failed` (timeout, atasco sin salida `stall_timeout_seconds`, permiso headless denegado, error de red/modelo), `pm` guarda automáticamente un diagnóstico estructurado (`auto_triage`) y envía un aviso al buzón del Director (`read_agent_inbox(to_target="director", project_path=...)` o `pm msg inbox --role director`) con causa raíz y recomendación.
- **Protección anti-doble-ejecución (tareas atascadas / bloqueadas):**
  - `pm` bloquea lanzar dos workers concurrentes para la misma tarea (`proyecto + rol + título`) o dos `inplace` simultáneos.
  - Si un worker sigue `running` pero está **atascado**, **sustitúyelo siempre con `--supersedes <running_run_id>`** (o `supersedes_run_id`): `pm` detiene atómicamente el proceso original **antes** de lanzar el sustituto, impide que pueda terminar tarde sobrescribiendo trabajo, y bloquea `resume` y `merge` sobre cualquier run ya `superseded` o `dismissed`.
- **Obligación del Director — CERO tarjetas huérfanas en «Error / Revisar» (`attention`):**
  1. **Al reintentar un worker fallido:** pasa **siempre** `--supersedes <failed_run_id>` (CLI `pm delegate`) o `supersedes_run_id="<failed_run_id>"` (MCP `delegate_task`), ajustando `--timeout` o modelo si aplica. Al terminar el sustituto en `done`, `pm` marca automáticamente el fallo original como **`superseded`** y lo retira de «Error / Revisar» sin mezclarlo como éxito en «Completado».
  2. **Al cubrir un fallo por otra vía o descartarlo:** ciérralo explícitamente con la herramienta MCP:
     ```text
     resolve_failed_run(run_id="<failed_run_id>", resolution="superseded"|"dismissed", superseded_by_run_id="<done_run_id>", note="<motivo>")
     ```
     o por CLI:
     ```bash
     pm resolve <failed_run_id> --resolution superseded --by <done_run_id> --note "Cubierto tras merge en main"
     pm resolve <failed_run_id> --resolution dismissed --note "Intento obsoleto"
     ```
     **NUNCA** uses `move_task_column(<failed_run_id>, "done")` para limpiar un run fallido (mezclaría fallos con éxitos).
  3. **Política opcional de auto-retry acotado:** si un proyecto lo necesita, se puede activar `auto_retry_on_recoverable_failure` (`pm project autonomy --auto-retry` o `set_project_autonomy(..., auto_retry_on_recoverable_failure=True)`) con tope estricto **`max_retries=1`** (solo ante fallos recuperables como timeout, permiso headless en `readonly` o error transitorio 429/503; nunca en bucle infinito).
- **Post-Mortem y Lecciones duraderas:** si un worker falla por un problema recurrente, ejecuta `pm postmortem <run_id> --save-lesson` (o `postmortem_run(run_id, save_as_lesson=True)`) y propón añadir la regla resultante al `AGENTS.md` del proyecto (o como lección global para todas las oficinas si aplica a cualquier proyecto).
