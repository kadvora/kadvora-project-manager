# Kadvora Project Manager (`project-manager`)

Orquestador multi-CLI y multi-API local, servidor MCP y panel web reutilizable (Oficina 2D Pixel Art de 8 salas incl. Seguridad SOC y QA & Releases + Tablero Kanban + Gastos/Cuotas en vivo + Proveedores + Lecciones) para delegar tareas entre Antigravity (`agy`), Codex, Claude Code, OpenCode, OpenRouter, Lutheos, OpenUncensored y cualquier API compatible con OpenAI sin perder el potencial nativo de cada herramienta.

## Stack

- **Backend & CLI (`pm`)**: Python 3.14 (`uv`), FastAPI + Uvicorn, SQLite (WAL), Typer, MCP SDK (`stdio`), `httpx`.
- **Frontend**: React 19 + TypeScript + Vite + Tailwind CSS v4 (compilado a `backend/src/kadvora_pm/static/`).
- **Datos globales reutilizables (fuera del repo)**:
  - Config/Roster: `~/.config/kadvora-pm/roster.yaml`
  - Claves API privadas: `~/.config/kadvora-pm/.env` (`chmod 600`)
  - Base de datos y logs: `~/.local/share/kadvora-pm/hub.db` / `hub.log`

## Comandos reales

- **Control del servidor del panel (`http://127.0.0.1:4310`)**: `pm start` | `pm stop` | `pm restart` (`--build` para recompilar frontend) | `pm server status` | `pm server logs` (o `./start.sh` en primer plano)
- **CLI principal**: `pm roster` | `pm sync` | `pm delegate ...` | `pm resume ...` | `pm kanban ...` | `pm usage`
- **Tests backend**: `uv run pytest -v` (o `.venv/bin/pytest -v` sin red)
- **Lint backend**: `uv run ruff check backend tests` (o `.venv/bin/ruff check backend tests`)
- **Frontend dev / check / build**: `cd frontend && npm run typecheck && npm run build`

## Estructura

- `backend/src/kadvora_pm/`: núcleo Python (`config.py`, `db.py`, `pricing.py`, `quotas.py`, `worktree.py`, `drivers/` incl. `openai_compat.py`, `runner.py`, `server_ctl.py`, `sync.py`, `cli.py`, `mcp_server.py`, `api.py`).
- `frontend/`: SPA React + TypeScript ("Kadvora Studio": Oficina 2D animada, Tablero de Tareas Kanban/Árbol, Gastos/Cuotas en vivo, Proveedores multi-API, Lecciones).
- `skills/kadvora-orchestrator/SKILL.md`: skill portátil sincronizada vía `pm sync`.
- `tests/`: suite `pytest` de drivers CLI/API, cuotas/modelos, guardrails anti-bucle, worktrees/ramas Git, API/SSE y MCP.

## Convención de ramas Git y restricciones

- Los workers en modo `worktree` **nunca editan `main` directamente**: nacen desde la rama activa (ej. `feature/auth`) en sub-ramas `agents/<rama-base-slug>/<rol>-<id>` dentro de `.pm-worktrees/<run-id>`.
- **Seguridad**: nunca commitear `.env`, claves API ni `hub.db`. No borrar worktrees ni hacer `git push --force` sin confirmación explícita.
- **Validación frontend**: ejecutar `cd frontend && npm run typecheck && npm test && npm run build && npm run build:demo` y validar visualmente (Playwright si está disponible en el entorno local o smoke tests HTTP/SSE).
