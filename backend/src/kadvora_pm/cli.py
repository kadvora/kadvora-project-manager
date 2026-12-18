"""Command-line interface (`pm`) for Kadvora Agent Hub."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from .config import detect_providers, get_roster_path, load_local_env, load_roster
from .db import HubDB, utc_now
from .mcp_server import run_mcp_server
from .runner import (
    DelegateRequest,
    GuardrailError,
    WorktreeError,
    dispatch_async_via_daemon,
    execute_delegation,
    generate_postmortem,
    kill_run,
    resume_async_via_daemon,
)
from .server_ctl import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    read_server_logs,
    server_status,
    start_server,
    stop_server,
)
from .sync import sync_all_clis
from .worktree import discard_worktree, merge_agent_branch

app = typer.Typer(help="Kadvora Agent Hub — Orquestador multi-CLI, MCP y panel local.")
server_app = typer.Typer(help="Control del servidor local del dashboard (start, stop, restart, status, logs).")
msg_app = typer.Typer(help="Mensajería dirigida entre agentes dentro de una misión.")
board_app = typer.Typer(help="Pizarra compartida de acuerdos técnicos y decisiones de la misión.")
kanban_app = typer.Typer(help="Gestión de columnas y tarjetas del tablero Kanban del proyecto.")
activity_app = typer.Typer(help="Registro en vivo de actividad directa del Director, Infraestructura o subagentes nativos.")
project_app = typer.Typer(help="Configuración por proyecto (perfil de autonomía y permisos).")
app.add_typer(server_app, name="server")
app.add_typer(msg_app, name="msg")
app.add_typer(board_app, name="board")
app.add_typer(kanban_app, name="kanban")
app.add_typer(activity_app, name="activity")
app.add_typer(project_app, name="project")

console = Console()


@app.command()
def roster(
    as_json: bool = typer.Option(False, "--json", help="Salida JSON para consumo por agentes."),
    probe_versions: bool = typer.Option(False, "--probe-versions", help="Consultar --version en cada binario."),
) -> None:
    """Muestra qué proveedores/CLIs/APIs están disponibles hoy en esta máquina."""
    cfg = load_roster()
    providers = detect_providers(roster=cfg, probe_versions=probe_versions)
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "roster_path": str(get_roster_path()),
                    "guardrails": cfg.get("guardrails", {}),
                    "providers": [p.to_dict() for p in providers],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    table = Table(title=f"Kadvora Roster ({get_roster_path()})")
    table.add_column("ID", style="bold cyan")
    table.add_column("Estado")
    table.add_column("Tipo / Billing")
    table.add_column("Modelo por defecto")
    table.add_column("Nota / Ruta")
    for p in providers:
        st = "[green]✓ Disponible[/green]" if p.available else "[dim]✗ No disponible[/dim]"
        if p.kind == "api":
            detail = f"{p.api_key_env} · {p.base_url}" if p.base_url else p.note
        else:
            detail = p.binary_path or p.note or p.subscription_label
        table.add_row(p.id, st, f"{p.kind} · {p.billing}", p.default_model or "-", detail)
    console.print(table)


@app.command()
def sync(
    sync_all: bool = typer.Option(False, "--all", help="Sincronizar todos los CLIs aunque aún no estén instalados."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Mostrar cambios sin escribir archivos."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Sincroniza el bloque global compacto y la skill `kadvora-orchestrator` en tus CLIs."""
    actions = sync_all_clis(sync_all=sync_all, dry_run=dry_run)
    if as_json:
        typer.echo(json.dumps([a.to_dict() for a in actions], ensure_ascii=False, indent=2))
        return

    table = Table(title="Sincronización global (pm sync)")
    table.add_column("CLI", style="bold")
    table.add_column("Tipo")
    table.add_column("Estado")
    table.add_column("Ruta")
    table.add_column("Detalle")
    for a in actions:
        color = {
            "created": "green",
            "updated": "yellow",
            "unchanged": "cyan",
            "dry_run": "magenta",
            "skipped": "dim",
        }.get(a.status, "white")
        table.add_row(a.target, a.kind, f"[{color}]{a.status}[/{color}]", a.path, a.detail)
    console.print(table)


@app.command()
def delegate(
    prompt: str = typer.Argument(..., help="Instrucción o tarea concreta para el agente delegado."),
    provider: str = typer.Option("agy", "--provider", "-p", help="ID del proveedor (agy|codex|claude|opencode|openrouter|lutheos|openuncensored|<custom>)."),
    task: str = typer.Option("Tarea delegada", "--task", "-t", help="Título corto visible en el panel."),
    model: str | None = typer.Option(None, "--model", "-m", help="Modelo explícito (ej. neon, carbon, gpt-6.3-astra)."),
    effort: str | None = typer.Option(None, "--effort", "-e", help="Nivel de esfuerzo (low|medium|high|xhigh)."),
    mode: str | None = typer.Option(None, "--mode", help="Modo (plan|accept-edits|auto)."),
    isolation: str = typer.Option("worktree", "--isolation", "-i", help="Aislamiento: worktree|readonly|inplace."),
    role: str = typer.Option("worker", "--role", "-r", help="Rol/despacho: frontend|backend|security|auditor|qa|tester|release|architect|reviewer."),
    caller: str | None = typer.Option(None, "--caller", help="Etiqueta del Director llamador."),
    project: str = typer.Option(".", "--project", help="Ruta del proyecto objetivo."),
    timeout: int | None = typer.Option(None, "--timeout", help="Timeout máximo en segundos."),
    stall_timeout: int | None = typer.Option(
        None,
        "--stall-timeout",
        help="Timeout de inactividad sin salida en segundos (0 para desactivar).",
    ),
    supersedes: str | None = typer.Option(
        None,
        "--supersedes",
        help="ID de un run fallido/detenido que este reintento sustituye (auto-resuelve al terminar en done).",
    ),
    autonomy: str | None = typer.Option(
        None,
        "--autonomy",
        help="Perfil de autonomía: supervised|project_autonomous|full_auto (por defecto usa el del proyecto).",
    ),
    auto_retry: bool | None = typer.Option(
        None,
        "--auto-retry/--no-auto-retry",
        help="Activar reintento automático único (max_retries=1) ante fallos recuperables.",
    ),
    no_sandbox: bool = typer.Option(False, "--no-sandbox", help="Desactivar --sandbox en CLIs que lo soporten."),
    async_mode: bool = typer.Option(
        False,
        "--async",
        help="Encolar en el Hub daemon local y volver inmediatamente sin esperar (modo Director paralelo).",
    ),
    as_json: bool = typer.Option(False, "--json", help="Devolver resultado estructurado en JSON."),
) -> None:
    """Delega una tarea a un CLI o API local, registrando telemetría en vivo para el dashboard."""
    req = DelegateRequest(
        provider=provider,
        task_title=task,
        prompt=prompt,
        project_path=project,
        model=model,
        effort=effort,
        mode=mode,
        isolation=isolation,
        role_name=role,
        caller_label=caller,
        supersedes_run_id=supersedes,
        timeout_seconds=timeout,
        stall_timeout_seconds=stall_timeout,
        sandbox=not no_sandbox,
        autonomy_profile=autonomy,
        auto_retry_on_recoverable_failure=auto_retry,
    )
    if async_mode:
        try:
            queued = dispatch_async_via_daemon(req)
        except (GuardrailError, WorktreeError, ValueError, RuntimeError) as exc:
            if as_json:
                typer.echo(json.dumps({"status": "blocked", "error": str(exc)}, ensure_ascii=False))
            else:
                console.print(f"[bold red]Error:[/bold red] {exc}")
            raise typer.Exit(code=1) from exc
        if as_json:
            typer.echo(json.dumps(queued, ensure_ascii=False, indent=2))
            return
        console.print(
            f"[green]✓ Encolado en Hub daemon:[/green] {queued.get('run_id')} · "
            f"{queued.get('provider')} · {queued.get('task_title')} "
            f"([dim]consulta con `pm status {queued.get('run_id')}`[/dim])"
        )
        return
    try:
        result = asyncio.run(execute_delegation(req))
    except (GuardrailError, WorktreeError, ValueError, RuntimeError) as exc:
        if as_json:
            typer.echo(json.dumps({"status": "blocked", "error": str(exc)}, ensure_ascii=False))
        else:
            console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
        return

    console.print(f"[bold]Run:[/bold] {result['id']} · [bold]Estado:[/bold] {result['status']}")
    console.print(
        f"[bold]Proveedor:[/bold] {result['provider']} ({result['model'] or 'default'}) · "
        f"[bold]Tokens:[/bold] in={result['input_tokens']} out={result['output_tokens']} · "
        f"[bold]Duración:[/bold] {result['duration_ms'] / 1000:.1f}s"
    )
    if result.get("branch_name"):
        console.print(f"[bold]Rama worktree:[/bold] {result['branch_name']} ({result.get('worktree_path')})")
    if result.get("git_diff_stat"):
        console.print(f"\n[bold]Diff:[/bold]\n{result['git_diff_stat']}")
    if result.get("summary"):
        console.print(f"\n[bold]Resumen:[/bold]\n{result['summary']}")
    if result.get("error_message"):
        console.print(f"\n[bold red]Errores:[/bold red]\n{result['error_message']}")
    if result["status"] != "done":
        raise typer.Exit(code=1)


@app.command()
def resume(
    run_id: str = typer.Argument(..., help="ID del run anterior cuya sesión deseas continuar."),
    prompt: str = typer.Argument(..., help="Mensaje de seguimiento o aclaración."),
    caller: str | None = typer.Option(None, "--caller", help="Etiqueta del Director."),
    async_mode: bool = typer.Option(
        False,
        "--async",
        help="Encolar la continuación en el Hub daemon local y volver inmediatamente.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Reanuda la sesión nativa de un run anterior reutilizando su contexto y caché."""
    if async_mode:
        try:
            queued = resume_async_via_daemon(
                run_id,
                prompt,
                caller_label=caller or "CLI Director",
            )
        except Exception as exc:
            if as_json:
                typer.echo(json.dumps({"status": "blocked", "error": str(exc)}, ensure_ascii=False))
            else:
                console.print(f"[red]No se pudo reanudar:[/red] {exc}")
            raise typer.Exit(code=1) from exc
        if as_json:
            typer.echo(json.dumps(queued, ensure_ascii=False, indent=2))
            return
        console.print(f"[green]✓ Continuación encolada:[/green] {queued.get('run_id')} (desde {run_id})")
        return
    db = HubDB()
    prev = db.get_run(run_id)
    if not prev:
        console.print(f"[red]Run no encontrado:[/red] {run_id}")
        raise typer.Exit(code=1)

    prev_title = str(prev.get("task_title") or "")
    follow_title = (
        prev_title
        if prev_title.startswith(("Continuación:", "Follow-up:"))
        else f"Continuación: {prev_title}"
    )
    req = DelegateRequest(
        provider=prev["provider"],
        task_title=follow_title,
        prompt=prompt,
        project_path=prev.get("project_root_path") or ".",
        role_name=prev.get("role_name", "worker"),
        caller_label=caller,
        resume_run_id=run_id,
    )
    try:
        result = asyncio.run(execute_delegation(req, db=db))
    except Exception as exc:
        console.print(f"[red]No se pudo reanudar:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
        return
    console.print(f"[green]Sesión continuada[/green] -> {result['id']} ({result['status']})")
    if result.get("summary"):
        console.print(result["summary"])


@app.command()
def status(
    run_id: str | None = typer.Argument(None, help="ID concreto de un run."),
    limit: int = typer.Option(15, "--limit", "-n", help="Máximo de runs a listar."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Lista runs recientes o muestra el detalle de un run."""
    db = HubDB()
    if run_id:
        run = db.get_run(run_id)
        if not run:
            console.print(f"[red]Run no encontrado:[/red] {run_id}")
            raise typer.Exit(code=1)
        events = db.list_events(run_id, limit=50)
        if as_json:
            typer.echo(json.dumps({"run": run, "events": events}, ensure_ascii=False, indent=2))
            return
        console.print(f"[bold]{run['id']}[/bold] · {run['task_title']} ({run['status']})")
        console.print(f"Proveedor: {run['provider']} / {run['model']} · Rama: {run.get('branch_name') or '-'}")
        for ev in events[-15:]:
            console.print(f"  [{ev['kind']}] {ev['title']}")
        return

    runs = db.list_runs(limit=limit)
    if as_json:
        typer.echo(json.dumps(runs, ensure_ascii=False, indent=2))
        return

    table = Table(title="Runs recientes")
    table.add_column("ID")
    table.add_column("Estado")
    table.add_column("Proveedor / Modelo")
    table.add_column("Rol")
    table.add_column("Tarea")
    table.add_column("Tokens")
    for r in runs:
        res_st = r.get("resolution_status")
        status_label = f"{r['status']} ({res_st})" if res_st else r["status"]
        table.add_row(
            r["id"],
            status_label,
            f"{r['provider']} · {r['model'] or '-'}",
            r["role_name"],
            r["task_title"][:45],
            f"{r['input_tokens'] + r['output_tokens']:,}",
        )
    console.print(table)


@app.command()
def kill(
    run_id: str = typer.Argument(..., help="ID del run a detener."),
    reason: str = typer.Option("Detenido desde CLI", "--reason", help="Motivo de detención."),
) -> None:
    """Detiene un agente en ejecución y preserva su worktree para post-mortem."""
    try:
        res = kill_run(run_id, reason=reason)
        console.print(f"[yellow]Detenido:[/yellow] {res['id']} ({res['status']})")
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc


@app.command()
def postmortem(
    run_id: str = typer.Argument(..., help="ID del run a analizar."),
    save_lesson: bool = typer.Option(False, "--save-lesson", help="Guardar automáticamente como lección."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Genera un informe post-mortem y propuesta de regla para AGENTS.md."""
    try:
        report = generate_postmortem(run_id, save_as_lesson=save_lesson)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
        return
    console.print(f"[bold]Post-mortem de {run_id}[/bold] ({report['provider']} / {report['model']})")
    console.print(f"[bold]Categoría:[/bold] {report.get('failure_category', 'execution_error')}")
    console.print(f"[bold]Causa probable:[/bold] {report['root_cause']}")
    if report.get("recommendation"):
        console.print(f"[bold]Recomendación:[/bold] {report['recommendation']}")
    console.print(f"[bold]Regla sugerida:[/bold]\n{report['suggested_rule_snippet']}")


@app.command()
def resolve(
    run_id: str = typer.Argument(..., help="ID del run fallido o detenido a cerrar."),
    resolution: str = typer.Option(
        "superseded",
        "--resolution",
        "-r",
        help="Resolución final: superseded | dismissed.",
    ),
    by: str | None = typer.Option(
        None,
        "--by",
        help="ID del run sustituto que completó el trabajo (si resolution=superseded).",
    ),
    note: str = typer.Option("", "--note", "-n", help="Motivo de resolución."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Marca una tarjeta fallida obsoleta como superada o descartada sacándola de 'Error / Revisar'."""
    db = HubDB()
    try:
        updated = db.resolve_failed_run(
            run_id,
            resolution=resolution,
            superseded_by_run_id=by,
            note=note,
            actor_label=os.environ.get("PM_CALLER_LABEL") or "CLI Director",
        )
    except (KeyError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if as_json:
        typer.echo(json.dumps(updated, ensure_ascii=False, indent=2))
        return
    sub_hint = f" → {updated['superseded_by_run_id']}" if updated.get("superseded_by_run_id") else ""
    console.print(
        f"[green]✓ Resuelta ({updated['resolution_status']}{sub_hint}):[/green] {updated['id']} · {updated.get('resolution_note', '')}"
    )


@app.command()
def merge(
    run_id: str = typer.Argument(..., help="ID del run cuya sub-rama deseas mergear en la rama base."),
    squash: bool = typer.Option(False, "--squash", help="Hacer merge con --squash."),
    keep_worktree: bool = typer.Option(
        False,
        "--keep-worktree",
        help="Conservar la carpeta .pm-worktrees y la rama temporal tras mergear.",
    ),
) -> None:
    """Integra limpiamente la rama `agents/...` del worker en su rama base."""
    db = HubDB()
    try:
        run = db.validate_run_mergeable(run_id)
    except (KeyError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    try:
        res = merge_agent_branch(
            Path(run["project_root_path"]),
            branch_name=run["branch_name"],
            target_branch=run["base_branch"],
            worktree_path=Path(run["worktree_path"]) if run.get("worktree_path") else None,
            base_commit=run.get("base_commit"),
            run_id=run_id,
            squash=squash,
            cleanup=not keep_worktree,
        )
        db.update_run(run_id, {"merged_at": utc_now()})
        if res.get("worktree_cleaned"):
            db.clear_worktree_path(run.get("worktree_path"), fallback_run_id=run_id)
        db.append_event(run_id, "status", f"Merge completado en {run['base_branch']}", res)
        cleaned_hint = " (worktree y rama temporal limpiados)" if res.get("worktree_cleaned") else ""
        console.print(f"[green]Merge OK:[/green] {res['source_branch']} -> {res['target_branch']}{cleaned_hint}")
    except WorktreeError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc


@app.command()
def discard(
    run_id: str = typer.Argument(..., help="ID del run cuyo worktree temporal deseas eliminar."),
) -> None:
    """Elimina un worktree temporal y su rama `agents/...`."""
    db = HubDB()
    try:
        run = db.validate_run_discardable(run_id)
    except (KeyError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    res = discard_worktree(
        Path(run["project_root_path"]),
        worktree_path=Path(run["worktree_path"]) if run.get("worktree_path") else None,
        branch_name=run.get("branch_name"),
    )
    db.clear_worktree_path(run.get("worktree_path"), fallback_run_id=run_id)
    console.print(f"[yellow]Descartado:[/yellow] {res['branch_name'] or run_id}")


@app.command()
def usage(
    days: int = typer.Option(30, "--days", "-d", help="Ventana en días."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Muestra uso de tokens, gasto real de APIs y equivalente de suscripciones."""
    summary = HubDB().get_usage_summary(days=days)
    if as_json:
        typer.echo(json.dumps(summary, ensure_ascii=False, indent=2))
        return
    totals = summary["totals"]
    console.print(
        f"[bold]Últimos {days} días:[/bold] {totals.get('total_runs', 0)} runs · "
        f"API real: [green]${totals.get('api_spend_usd', 0.0):.4f}[/green] · "
        f"Suscripciones (equiv. est.): [cyan]${totals.get('subscription_equiv_usd', 0.0):.4f}[/cyan]"
    )
    table = Table(title="Uso por proveedor")
    table.add_column("Proveedor")
    table.add_column("Billing")
    table.add_column("Runs")
    table.add_column("Tokens (in/out)")
    table.add_column("Gasto API ($)")
    table.add_column("Equiv. est. ($)")
    for row in summary["by_provider"]:
        table.add_row(
            row["provider"],
            row["billing_type"],
            str(row["run_count"]),
            f"{row['input_tokens']:,} / {row['output_tokens']:,}",
            f"${row['api_spend_usd']:.4f}",
            f"${row['estimated_equivalent_usd']:.4f}",
        )
    console.print(table)


# --- Messages subcommands ---


@msg_app.command("send")
def msg_send(
    body: str = typer.Argument(..., help="Contenido del mensaje."),
    to: str = typer.Option("parent", "--to", help="Destinatario (parent|all|<rol>|<run_id>)."),
    root: str | None = typer.Option(None, "--root", help="root_run_id (auto-detectado de PM_ROOT_RUN_ID)."),
    kind: str = typer.Option("note", "--kind", help="Tipo: note|question|blocker|handoff."),
) -> None:
    """Envía un mensaje dirigido dentro de la misión actual."""
    root_id = root or os.environ.get("PM_ROOT_RUN_ID")
    if not root_id:
        console.print("[red]Indica --root <root_run_id> o ejecuta dentro de una misión delegada.[/red]")
        raise typer.Exit(code=1)
    from_label = os.environ.get("PM_CALLER_LABEL") or os.environ.get("PM_ROLE_NAME") or "Director"
    from_run = os.environ.get("PM_PARENT_RUN_ID")
    msg = HubDB().create_message(
        root_run_id=root_id,
        from_run_id=from_run,
        from_label=from_label,
        to_target=to,
        kind=kind,
        body=body,
    )
    typer.echo(json.dumps(msg, ensure_ascii=False))


@msg_app.command("inbox")
def msg_inbox(
    root: str | None = typer.Option(None, "--root", help="root_run_id."),
    role: str | None = typer.Option(None, "--role", help="Filtrar por destinatario."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Lee mensajes de la misión actual."""
    root_id = root or os.environ.get("PM_ROOT_RUN_ID")
    target = role or os.environ.get("PM_ROLE_NAME")
    msgs = HubDB().list_messages(root_run_id=root_id, to_target=target)
    if as_json:
        typer.echo(json.dumps(msgs, ensure_ascii=False, indent=2))
        return
    for m in msgs:
        console.print(f"[{m['kind']}] {m['from_label']} -> {m['to_target']}: {m['body']}")


# --- Shared Contract Board subcommands ---


@board_app.command("set")
def board_set(
    key: str = typer.Argument(..., help="Clave de contrato (ej. api_contract, db_schema)."),
    value: str = typer.Argument(..., help="Contenido del contrato o decisión."),
    root: str | None = typer.Option(None, "--root", help="root_run_id."),
) -> None:
    """Guarda o actualiza una entrada en la pizarra compartida de la misión."""
    root_id = root or os.environ.get("PM_ROOT_RUN_ID")
    if not root_id:
        console.print("[red]Indica --root <root_run_id> o ejecuta dentro de una misión.[/red]")
        raise typer.Exit(code=1)
    label = os.environ.get("PM_CALLER_LABEL") or "Director"
    entry = HubDB().set_board_entry(
        root_run_id=root_id,
        key=key,
        value=value,
        updated_by_label=label,
        updated_by_run_id=os.environ.get("PM_PARENT_RUN_ID"),
    )
    typer.echo(json.dumps(entry, ensure_ascii=False))


@board_app.command("get")
def board_get(
    root: str | None = typer.Option(None, "--root", help="root_run_id."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Muestra la pizarra compartida de contratos de la misión."""
    root_id = root or os.environ.get("PM_ROOT_RUN_ID")
    if not root_id:
        console.print("[red]Indica --root <root_run_id>.[/red]")
        raise typer.Exit(code=1)
    entries = HubDB().list_board_entries(root_id)
    if as_json:
        typer.echo(json.dumps(entries, ensure_ascii=False, indent=2))
        return
    for e in entries:
        console.print(f"[bold cyan]{e['key']}[/bold cyan] ({e['updated_by_label']}):\n{e['value']}\n")


# --- Dynamic Kanban subcommands (for Directors & autonomous teams) ---


@kanban_app.command("list")
def kanban_list(
    project: str = typer.Option(".", "--project", help="Ruta del proyecto."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Lista las columnas del tablero Kanban del proyecto."""
    db = HubDB()
    proj = db.upsert_project(project)
    cols = db.list_kanban_columns(project_id=proj["id"])
    if as_json:
        typer.echo(json.dumps(cols, ensure_ascii=False, indent=2))
        return
    table = Table(title=f"Columnas Kanban · {proj['name']}")
    table.add_column("Slug", style="bold cyan")
    table.add_column("Título")
    table.add_column("Subtítulo")
    table.add_column("Color")
    table.add_column("Creada por")
    for c in cols:
        table.add_row(c["slug"], c["title"], c["subtitle"], c["color"], c["created_by"])
    console.print(table)


@kanban_app.command("add")
def kanban_add(
    title: str = typer.Argument(..., help="Nombre de la nueva columna (ej. 'Revisión / QA')."),
    subtitle: str = typer.Option("", "--subtitle", help="Descripción breve de la fase."),
    color: str = typer.Option("indigo", "--color", help="Color: indigo|violet|amber|orange|cyan|emerald|rose|sky|slate."),
    slug: str | None = typer.Option(None, "--slug", help="Identificador corto opcional."),
    project: str = typer.Option(".", "--project", help="Ruta del proyecto."),
) -> None:
    """Crea (o actualiza) una columna personalizada en el Kanban del proyecto."""
    db = HubDB()
    proj = db.upsert_project(project)
    creator = os.environ.get("PM_CALLER_LABEL") or os.environ.get("PM_ROLE_NAME") or "Director"
    col = db.create_kanban_column(
        project_id=proj["id"],
        title=title,
        subtitle=subtitle,
        color=color,
        slug=slug,
        created_by=creator,
    )
    typer.echo(json.dumps(col, ensure_ascii=False))


@kanban_app.command("move")
def kanban_move(
    run_id: str = typer.Argument(..., help="ID de la tarea/run a mover."),
    column_slug: str = typer.Argument(..., help="Slug de la columna destino (o 'auto' para estado automático)."),
) -> None:
    """Mueve una tarjeta/agente a otra columna del Kanban."""
    db = HubDB()
    try:
        updated = db.move_run_kanban_column(run_id, column_slug)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if not updated:
        console.print(f"[red]Run no encontrado: {run_id}[/red]")
        raise typer.Exit(code=1)
    typer.echo(json.dumps({"run_id": run_id, "kanban_column": updated.get("kanban_column")}, ensure_ascii=False))


@kanban_app.command("delete")
def kanban_delete(
    column_id: str = typer.Argument(..., help="ID de la columna personalizada a eliminar."),
) -> None:
    """Elimina una columna personalizada (las tarjetas vuelven a su estado automático)."""
    try:
        removed = HubDB().delete_kanban_column(column_id)
    except (KeyError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps({"deleted": removed["slug"]}, ensure_ascii=False))


@app.command("start")
def start_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host", help="Host de escucha."),
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Puerto del dashboard local."),
    build: bool = typer.Option(False, "--build", help="Recompilar el frontend antes de arrancar."),
    reload: bool = typer.Option(False, "--reload", help="Activar autoreload sobre backend/src."),
) -> None:
    """Arranca el panel web local en segundo plano (reinicia limpiamente si ya corría)."""
    try:
        info = start_server(host=host, port=port, build=build, reload=reload)
    except Exception as exc:
        console.print(f"[bold red]Error al arrancar:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc
    state = "[green]saludable[/green]" if info["healthy"] else "[yellow]arrancando[/yellow]"
    console.print(
        f"[bold green]Kadvora Agent Hub activo[/bold green] ({state}) · "
        f"[bold]{info['url']}[/bold] · PID {info['pid']}"
    )
    console.print(f"[dim]Logs: {info['log_path']} · Detener con: pm stop[/dim]")


@app.command("stop")
def stop_cmd(
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Puerto del dashboard local."),
) -> None:
    """Detiene limpiamente el servidor local del panel web."""
    res = stop_server(port=port)
    if res["stopped"]:
        console.print(f"[yellow]{res['message']}[/yellow]")
    else:
        console.print(f"[dim]{res['message']}[/dim]")


@app.command("restart")
def restart_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host", help="Host de escucha."),
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Puerto del dashboard local."),
    build: bool = typer.Option(False, "--build", help="Recompilar el frontend antes de reiniciar."),
) -> None:
    """Reinicia limpiamente el servidor local del panel web."""
    start_cmd(host=host, port=port, build=build, reload=False)


@server_app.command("start")
def server_start_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host"),
    port: int = typer.Option(DEFAULT_PORT, "--port"),
    build: bool = typer.Option(False, "--build"),
    reload: bool = typer.Option(False, "--reload"),
) -> None:
    """Arranca el servidor del panel en segundo plano."""
    start_cmd(host=host, port=port, build=build, reload=reload)


@server_app.command("stop")
def server_stop_cmd(port: int = typer.Option(DEFAULT_PORT, "--port")) -> None:
    """Detiene el servidor del panel."""
    stop_cmd(port=port)


@server_app.command("restart")
def server_restart_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host"),
    port: int = typer.Option(DEFAULT_PORT, "--port"),
    build: bool = typer.Option(False, "--build"),
) -> None:
    """Reinicia el servidor del panel."""
    start_cmd(host=host, port=port, build=build, reload=False)


@server_app.command("status")
def server_status_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host"),
    port: int = typer.Option(DEFAULT_PORT, "--port"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Muestra si el panel local está corriendo y respondiendo."""
    info = server_status(host=host, port=port)
    if as_json:
        typer.echo(json.dumps(info, ensure_ascii=False, indent=2))
        return
    if info["healthy"]:
        console.print(
            f"[bold green]● Activo[/bold green] · {info['url']} · PID {', '.join(map(str, info['pids'])) or '?'}"
        )
    elif info["suspended"]:
        console.print(
            f"[bold yellow]● Pausado (Ctrl+Z)[/bold yellow] · PID {', '.join(map(str, info['pids']))} · Usa [bold]pm restart[/bold]"
        )
    elif info["running"]:
        console.print(f"[yellow]● Proceso vivo sin respuesta HTTP[/yellow] · PID {', '.join(map(str, info['pids']))}")
    else:
        console.print(f"[dim]○ Detenido[/dim] ({info['url']}) · Arranca con [bold]pm start[/bold]")
    console.print(f"[dim]Log: {info['log_path']}[/dim]")


@server_app.command("logs")
def server_logs_cmd(
    port: int = typer.Option(DEFAULT_PORT, "--port"),
    lines: int = typer.Option(50, "--lines", "-n", help="Últimas líneas de log."),
) -> None:
    """Muestra las últimas líneas del log del servidor local."""
    console.print(read_server_logs(port=port, lines=lines))


@app.command()
def ui(
    host: str = typer.Option(DEFAULT_HOST, "--host", help="Host de escucha."),
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Puerto del dashboard local."),
    reload: bool = typer.Option(False, "--reload", help="Activar autoreload sobre backend/src."),
    daemon: bool = typer.Option(False, "--daemon", "-d", help="Arrancar en segundo plano (equivalente a `pm start`)."),
) -> None:
    """Arranca el panel web local (en primer plano o con --daemon / `pm start`)."""
    if daemon:
        start_cmd(host=host, port=port, build=False, reload=reload)
        return
    for key in [k for k in os.environ if k.startswith("PM_")]:
        os.environ.pop(key, None)
    uvicorn.run(
        "kadvora_pm.api:app",
        host=host,
        port=port,
        reload=reload,
        reload_dirs=["backend/src"] if reload else None,
        timeout_graceful_shutdown=2,
    )


@activity_app.command("start")
def activity_start(
    task_title: str = typer.Argument(..., help="Descripción corta visible en el Kanban y la Oficina."),
    role: str = typer.Option("infra", "--role", "-r", help="Rol: director|infra|devops|backend|frontend|qa|security."),
    origin: str = typer.Option("director", "--origin", help="Origen: director|subagent."),
    provider: str = typer.Option("agy", "--provider", "-p", help="Proveedor."),
    model: str = typer.Option("", "--model", "-m", help="Modelo."),
    project: str = typer.Option(".", "--project", help="Ruta del proyecto."),
    root_run_id: str | None = typer.Option(None, "--root", help="root_run_id opcional."),
    as_json: bool = typer.Option(False, "--json", help="Salida JSON."),
) -> None:
    """Registra una fase del Director (p. ej. Infra/Docker) o subagente nativo en el tablero y la Oficina."""
    db = HubDB()
    run = db.register_external_run(
        project_path=project,
        task_title=task_title,
        role_name=role,
        origin=origin,
        provider=provider,
        model=model,
        root_run_id=root_run_id,
    )
    if as_json:
        typer.echo(json.dumps(run, ensure_ascii=False, indent=2))
        return
    console.print(f"[green]✓ Actividad registrada:[/green] {run['id']} · {run['role_name']} · {run['task_title']}")


@activity_app.command("update")
def activity_update(
    run_id: str = typer.Argument(..., help="ID del run registrado."),
    note: str = typer.Argument("", help="Nota de progreso para el stream."),
    title: str | None = typer.Option(None, "--title", "-t", help="Nuevo título opcional."),
    column: str | None = typer.Option(None, "--column", "-c", help="Columna Kanban opcional."),
) -> None:
    """Actualiza el progreso en vivo de una actividad del Director o subagente."""
    db = HubDB()
    try:
        run = db.update_external_run(run_id, progress_note=note, task_title=title, kanban_column=column)
    except KeyError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"[cyan]↻ Actualizado:[/cyan] {run['id']} · {note or run['task_title']}")


@activity_app.command("done")
def activity_done(
    run_id: str = typer.Argument(..., help="ID del run registrado."),
    summary: str = typer.Option("", "--summary", "-s", help="Resumen final."),
    failed: bool = typer.Option(False, "--failed", help="Marcar como fallido en vez de completado."),
    error: str = typer.Option("", "--error", help="Detalle de error si falló."),
) -> None:
    """Cierra una actividad registrada (mueve la tarjeta a Completado y el avatar a Zona Café)."""
    db = HubDB()
    try:
        run = db.complete_external_run(
            run_id,
            status="failed" if failed else "done",
            summary=summary,
            error_message=error,
        )
    except KeyError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"[green]✓ Cerrado ({run['status']}):[/green] {run['id']} · {run['task_title']}")


@project_app.command("autonomy")
def project_autonomy_cmd(
    profile: str | None = typer.Argument(
        None,
        help="Nuevo perfil opcional: supervised | project_autonomous | full_auto.",
    ),
    project: str = typer.Option(".", "--project", help="Ruta del proyecto."),
    auto_retry: bool | None = typer.Option(
        None,
        "--auto-retry/--no-auto-retry",
        help="Activar/desactivar reintento automático único (max_retries=1) ante fallos recuperables.",
    ),
) -> None:
    """Consulta o configura el perfil de autonomía/permisos y política de auto-retry de un proyecto."""
    db = HubDB()
    proj = db.upsert_project(project)
    if profile is not None or auto_retry is not None:
        try:
            proj = db.update_project_policy(
                proj["id"],
                autonomy_profile=profile,
                auto_retry_on_recoverable_failure=auto_retry,
            )
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc
        retry_lbl = "activado (max 1)" if proj.get("auto_retry_on_recoverable_failure") else "desactivado"
        console.print(
            f"[green]✓ Política de '{proj['name']}' actualizada:[/green] "
            f"autonomía=[bold]{proj['autonomy_profile']}[/bold] · auto_retry=[bold]{retry_lbl}[/bold]"
        )
    else:
        retry_lbl = "activado (max 1)" if proj.get("auto_retry_on_recoverable_failure") else "desactivado"
        console.print(
            f"Proyecto [bold]{proj['name']}[/bold] · autonomía: [cyan]{proj.get('autonomy_profile', 'project_autonomous')}[/cyan] "
            f"· auto_retry: [cyan]{retry_lbl}[/cyan]"
        )


@app.command("mcp")
def mcp_cmd() -> None:
    """Arranca el servidor MCP sobre stdio para integrarlo en agy/codex/claude/opencode."""
    run_mcp_server()


def main() -> None:
    load_local_env()
    app()


if __name__ == "__main__":
    main()
