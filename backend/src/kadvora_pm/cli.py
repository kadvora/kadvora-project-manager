"""Command-line interface (`pm`) for Kadvora Project Manager."""

from __future__ import annotations

import asyncio
import json
import os

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from .config import detect_providers, get_roster_path, load_local_env, load_roster
from .db import HubDB
from .mcp_server import run_mcp_server
from .routing import build_routing_snapshot
from .runner import (
    DelegateRequest,
    GuardrailError,
    WorktreeError,
    discard_run_with_lock,
    dispatch_async_via_daemon,
    execute_delegation,
    generate_postmortem,
    kill_run,
    merge_run_with_lock,
    resume_async_via_daemon,
)
from .server_ctl import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    read_server_logs,
    run_foreground_daemon,
    server_status,
    start_server,
    stop_server,
)
from .sync import sync_all_clis

app = typer.Typer(help="Kadvora Project Manager — Multi-CLI orchestrator, MCP server, and local dashboard.")
server_app = typer.Typer(help="Local dashboard server lifecycle (start, stop, restart, status, logs, daemon).")
msg_app = typer.Typer(help="Targeted inter-agent messaging within a mission.")
board_app = typer.Typer(help="Shared mission board for technical agreements and decisions.")
kanban_app = typer.Typer(help="Manage project Kanban board columns and cards.")
activity_app = typer.Typer(help="Live tracking for direct Director work, Infrastructure phases, or native subagents.")
project_app = typer.Typer(help="Per-project settings (autonomy profile and permissions).")
lessons_app = typer.Typer(help="Search and inspect durable project/global lessons (SQLite FTS5).")
catalog_app = typer.Typer(help="Inspect and refresh the 24h live model pricing & Artificial Analysis v2 catalog.")
app.add_typer(server_app, name="server")
app.add_typer(msg_app, name="msg")
app.add_typer(board_app, name="board")
app.add_typer(kanban_app, name="kanban")
app.add_typer(activity_app, name="activity")
app.add_typer(project_app, name="project")
app.add_typer(lessons_app, name="lessons")
app.add_typer(catalog_app, name="catalog")

console = Console()


@app.command()
def roster(
    as_json: bool = typer.Option(False, "--json", help="JSON output for agent consumption."),
    probe_versions: bool = typer.Option(False, "--probe-versions", help="Query --version on each CLI binary."),
) -> None:
    """List which providers, CLIs, and APIs are available on this machine today."""
    cfg = load_roster()
    providers = detect_providers(roster=cfg, probe_versions=probe_versions)
    routing = build_routing_snapshot(roster=cfg, providers=providers)
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "roster_path": str(get_roster_path()),
                    "guardrails": cfg.get("guardrails", {}),
                    "recommended_by_role": routing["recommended_by_role"],
                    "recommended_by_tier": routing["recommended_by_tier"],
                    "model_intelligence": routing["model_intelligence"],
                    "catalog_status": routing["catalog_status"],
                    "paid_api_protection": routing["paid_api_protection"],
                    "affinity_policy": routing["affinity_policy"],
                    "retired_models": routing["retired_models"],
                    "providers": routing["providers"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    table = Table(title=f"Kadvora Roster ({get_roster_path()})")
    table.add_column("ID", style="bold cyan")
    table.add_column("Status")
    table.add_column("Kind / Billing")
    table.add_column("Default model")
    table.add_column("Note / Path")
    for p in providers:
        st = "[green]✓ Available[/green]" if p.available else "[dim]✗ Unavailable[/dim]"
        if p.kind == "api":
            detail = f"{p.api_key_env} · {p.base_url}" if p.base_url else p.note
        else:
            detail = p.binary_path or p.note or p.subscription_label
        table.add_row(p.id, st, f"{p.kind} · {p.billing}", p.default_model or "-", detail)
    console.print(table)


@app.command()
def sync(
    sync_all: bool = typer.Option(False, "--all", help="Sync all CLIs even if not installed yet."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview changes without writing files."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Sync the compact global instruction block and `kadvora-orchestrator` skill across CLIs."""
    actions = sync_all_clis(sync_all=sync_all, dry_run=dry_run)
    if as_json:
        typer.echo(json.dumps([a.to_dict() for a in actions], ensure_ascii=False, indent=2))
        return

    table = Table(title="Global sync (pm sync)")
    table.add_column("CLI", style="bold")
    table.add_column("Kind")
    table.add_column("Status")
    table.add_column("Path")
    table.add_column("Detail")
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
    prompt: str = typer.Argument(..., help="Task for the agent. PM can also send shared agreements, unread role notices and custom Kanban columns to the provider."),
    provider: str = typer.Option("agy", "--provider", "-p", help="Provider ID (agy|codex|claude|opencode|openrouter|lutheos|openuncensored|<custom>)."),
    task: str = typer.Option("Delegated task", "--task", "-t", help="Short title displayed in the dashboard."),
    model: str | None = typer.Option(None, "--model", "-m", help="Explicit model (e.g. neon, carbon, gpt-6.3-astra)."),
    effort: str | None = typer.Option(
        None,
        "--effort",
        "-e",
        help="Requested reasoning effort (agy adjustable models and codex: low|medium|high|xhigh|inherit).",
    ),
    mode: str | None = typer.Option(None, "--mode", help="Execution mode (plan|accept-edits|auto)."),
    isolation: str = typer.Option("worktree", "--isolation", "-i", help="Isolation mode: worktree|readonly|inplace."),
    role: str = typer.Option("worker", "--role", "-r", help="Role/department: frontend|backend|security|auditor|qa|tester|release|architect|reviewer."),
    caller: str | None = typer.Option(None, "--caller", help="Calling Director label."),
    project: str = typer.Option(".", "--project", help="Target project path."),
    timeout: int | None = typer.Option(None, "--timeout", help="Maximum timeout in seconds."),
    stall_timeout: int | None = typer.Option(
        None,
        "--stall-timeout",
        help="Inactivity timeout with no output in seconds (0 to disable).",
    ),
    supersedes: str | None = typer.Option(
        None,
        "--supersedes",
        help="ID of a failed/stuck run replaced by this retry (auto-resolves when completing in done).",
    ),
    autonomy: str | None = typer.Option(
        None,
        "--autonomy",
        help="Autonomy profile: supervised|project_autonomous|full_auto (defaults to project policy).",
    ),
    auto_retry: bool | None = typer.Option(
        None,
        "--auto-retry/--no-auto-retry",
        help="Enable single automatic retry (max_retries=1) on recoverable failures.",
    ),
    no_sandbox: bool = typer.Option(False, "--no-sandbox", help="Disable --sandbox on CLIs that support it."),
    allow_paid_api: bool = typer.Option(
        False,
        "--allow-paid-api",
        help="Explicitly authorize a pay-per-token API provider when paid APIs are disabled by default.",
    ),
    async_mode: bool = typer.Option(
        False,
        "--async",
        help="Enqueue on the local Hub daemon and return immediately without waiting (Parallel Director mode).",
    ),
    as_json: bool = typer.Option(False, "--json", help="Return structured JSON result."),
) -> None:
    """Delegate a task to a local CLI or API provider while streaming live telemetry to the dashboard."""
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
        allow_paid_api=allow_paid_api,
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
            f"[green]✓ Queued on Hub daemon:[/green] {queued.get('run_id')} · "
            f"{queued.get('provider')} · {queued.get('task_title')} "
            f"([dim]check with `pm status {queued.get('run_id')}`[/dim])"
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

    console.print(f"[bold]Run:[/bold] {result['id']} · [bold]Status:[/bold] {result['status']}")
    console.print(
        f"[bold]Provider:[/bold] {result['provider']} ({result['model'] or 'default'}) · "
        f"[bold]Tokens:[/bold] in={result['input_tokens']} out={result['output_tokens']} · "
        f"[bold]Duration:[/bold] {result['duration_ms'] / 1000:.1f}s"
    )
    if result.get("branch_name"):
        console.print(f"[bold]Worktree branch:[/bold] {result['branch_name']} ({result.get('worktree_path')})")
    if result.get("git_diff_stat"):
        console.print(f"\n[bold]Diff:[/bold]\n{result['git_diff_stat']}")
    if result.get("summary"):
        console.print(f"\n[bold]Summary:[/bold]\n{result['summary']}")
    if result.get("error_message"):
        console.print(f"\n[bold red]Errors:[/bold red]\n{result['error_message']}")
    if result["status"] != "done":
        raise typer.Exit(code=1)


@app.command()
def resume(
    run_id: str = typer.Argument(..., help="ID of the previous run whose session you want to continue."),
    prompt: str = typer.Argument(..., help="Follow-up message or clarification."),
    caller: str | None = typer.Option(None, "--caller", help="Director label."),
    async_mode: bool = typer.Option(
        False,
        "--async",
        help="Enqueue the follow-up on the local Hub daemon and return immediately.",
    ),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Resume a previous run's native session, reusing its context and prompt cache."""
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
                console.print(f"[red]Could not resume:[/red] {exc}")
            raise typer.Exit(code=1) from exc
        if as_json:
            typer.echo(json.dumps(queued, ensure_ascii=False, indent=2))
            return
        console.print(f"[green]✓ Follow-up queued:[/green] {queued.get('run_id')} (from {run_id})")
        return
    db = HubDB()
    prev = db.get_run(run_id)
    if not prev:
        console.print(f"[red]Run not found:[/red] {run_id}")
        raise typer.Exit(code=1)

    prev_title = str(prev.get("task_title") or "")
    follow_title = (
        prev_title
        if prev_title.startswith(("Continuación:", "Follow-up:"))
        else f"Follow-up: {prev_title}"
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
        console.print(f"[red]Could not resume:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
        return
    console.print(f"[green]Session resumed[/green] -> {result['id']} ({result['status']})")
    if result.get("summary"):
        console.print(result["summary"])


@app.command()
def status(
    run_id: str | None = typer.Argument(None, help="Specific run ID to inspect."),
    limit: int = typer.Option(15, "--limit", "-n", help="Maximum number of runs to list."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """List recent runs or display details for a single run."""
    db = HubDB()
    if run_id:
        run = db.get_run(run_id)
        if not run:
            console.print(f"[red]Run not found:[/red] {run_id}")
            raise typer.Exit(code=1)
        events = db.list_events(run_id, limit=50)
        if as_json:
            typer.echo(json.dumps({"run": run, "events": events}, ensure_ascii=False, indent=2))
            return
        console.print(f"[bold]{run['id']}[/bold] · {run['task_title']} ({run['status']})")
        console.print(f"Provider: {run['provider']} / {run['model']} · Branch: {run.get('branch_name') or '-'}")
        for ev in events[-15:]:
            console.print(f"  [{ev['kind']}] {ev['title']}")
        return

    runs = db.list_runs(limit=limit)
    if as_json:
        typer.echo(json.dumps(runs, ensure_ascii=False, indent=2))
        return

    table = Table(title="Recent runs")
    table.add_column("ID")
    table.add_column("Status")
    table.add_column("Provider / Model")
    table.add_column("Role")
    table.add_column("Task")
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
    run_id: str = typer.Argument(..., help="ID of the run to stop."),
    reason: str = typer.Option("Stopped from CLI", "--reason", help="Stop reason."),
) -> None:
    """Stop a running agent and preserve its worktree for post-mortem."""
    try:
        res = kill_run(run_id, reason=reason)
        console.print(f"[yellow]Stopped:[/yellow] {res['id']} ({res['status']})")
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc


@app.command()
def postmortem(
    run_id: str = typer.Argument(..., help="ID of the run to analyze."),
    save_lesson: bool = typer.Option(False, "--save-lesson", help="Automatically save as a reusable lesson."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Generate a post-mortem report and suggested AGENTS.md rule."""
    try:
        report = generate_postmortem(run_id, save_as_lesson=save_lesson)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(report, ensure_ascii=False, indent=2))
        return
    console.print(f"[bold]Post-mortem for {run_id}[/bold] ({report['provider']} / {report['model']})")
    console.print(f"[bold]Category:[/bold] {report.get('failure_category', 'execution_error')}")
    console.print(f"[bold]Root cause:[/bold] {report['root_cause']}")
    if report.get("recommendation"):
        console.print(f"[bold]Recommendation:[/bold] {report['recommendation']}")
    console.print(f"[bold]Suggested rule:[/bold]\n{report['suggested_rule_snippet']}")


@app.command()
def resolve(
    run_id: str = typer.Argument(..., help="ID of the failed or stopped run to resolve."),
    resolution: str = typer.Option(
        "superseded",
        "--resolution",
        "-r",
        help="Final resolution: superseded | dismissed.",
    ),
    by: str | None = typer.Option(
        None,
        "--by",
        help="ID of the substitute run that completed the work (when resolution=superseded).",
    ),
    note: str = typer.Option("", "--note", "-n", help="Resolution reason."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Mark an obsolete failed card as superseded or dismissed, moving it out of 'Attention / Review'."""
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
        f"[green]✓ Resolved ({updated['resolution_status']}{sub_hint}):[/green] {updated['id']} · {updated.get('resolution_note', '')}"
    )


@app.command()
def merge(
    run_id: str = typer.Argument(..., help="ID of the run whose sub-branch you want to merge into its base branch."),
    squash: bool = typer.Option(False, "--squash", help="Merge with --squash."),
    keep_worktree: bool = typer.Option(
        False,
        "--keep-worktree",
        help="Keep the .pm-worktrees directory and temporary branch after merging.",
    ),
) -> None:
    """Cleanly integrate a worker's `agents/...` branch into its base branch."""
    db = HubDB()
    try:
        res = merge_run_with_lock(
            run_id,
            squash=squash,
            cleanup=not keep_worktree,
            db=db,
        )
    except (KeyError, ValueError, WorktreeError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if res.get("worktree_cleaned") and res.get("branch_deleted"):
        cleaned_hint = " (worktree and temporary branch cleaned up)"
    elif res.get("worktree_cleaned"):
        cleaned_hint = " (worktree cleaned up; temporary branch kept)"
    else:
        cleaned_hint = ""
    console.print(f"[green]Merge OK:[/green] {res['source_branch']} -> {res['target_branch']}{cleaned_hint}")
    for key, label in (
        ("pre_merge_backup_ref", "Pre-merge backup"),
        ("source_backup_ref", "Source branch backup"),
    ):
        if res.get(key):
            console.print(f"[cyan]{label}:[/cyan] {res[key]}")
    if res.get("cleanup_error"):
        console.print(f"[yellow]Cleanup warning:[/yellow] {res['cleanup_error']}")
    if res.get("restore_error"):
        console.print(f"[yellow]Original branch warning:[/yellow] {res['restore_error']}")


@app.command()
def discard(
    run_id: str = typer.Argument(..., help="ID of the run whose temporary worktree you want to discard."),
) -> None:
    """Remove a temporary worktree and its `agents/...` branch."""
    db = HubDB()
    try:
        res = discard_run_with_lock(run_id, db=db)
    except (KeyError, ValueError, WorktreeError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"[yellow]Discarded:[/yellow] {res['branch_name'] or run_id}")
    if res.get("backup_ref"):
        snap_note = " (uncommitted changes included)" if res.get("snapshotted_uncommitted") else ""
        console.print(
            f"[cyan]Recoverable backup:[/cyan] {res['backup_ref']}{snap_note} "
            f"(git branch rescue {res['backup_ref']})"
        )


@app.command()
def usage(
    days: int | None = typer.Option(None, "--days", "-d", help="Lookback window in days (defaults to 7 with --compare, else 30)."),
    compare: bool = typer.Option(False, "--compare", "-c", help="Compare current N days against previous N days (5-metric scorecard)."),
    normalize_prices: bool = typer.Option(
        True,
        "--normalize-prices/--historical-prices",
        help="Evaluate both windows at current catalog rates so price updates do not distort efficiency comparisons.",
    ),
    project: str | None = typer.Option(None, "--project", help="Optional project path to scope the summary/comparison."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Show token usage, API/subscription-equivalent costs, or run a week-over-week efficiency scorecard (--compare)."""
    db = HubDB()
    proj_id: str | None = None
    if project:
        found = db.find_project_by_path(project)
        proj_id = found["id"] if found else "__unregistered__"

    if compare:
        win_days = days if days is not None else 7
        comp = db.get_usage_comparison(days=win_days, project_id=proj_id, normalize_prices=normalize_prices)
        if as_json:
            typer.echo(json.dumps(comp, ensure_ascii=False, indent=2))
            return
        verdict = comp["verdict"]
        v_badge = {
            "improved": "[bold green]IMPROVED (MEJORA)[/bold green]",
            "regressed": "[bold red]REGRESSED (REGRESIÓN)[/bold red]",
            "inconclusive": "[bold yellow]INCONCLUSIVE (INCONCLUSO)[/bold yellow]",
        }.get(verdict, verdict.upper())
        curr = comp["current"]
        prev = comp["previous"]
        deltas = comp["deltas"]
        console.print(
            f"Window: [bold]Last {win_days}d vs Previous {win_days}d[/bold] · "
            f"Verdict: {v_badge} ({comp['reason_code']}) · "
            f"Resolved sample: {curr['resolved_tasks']} current / {prev['resolved_tasks']} prev (min {comp['min_required_resolved']})"
        )
        sc_table = Table(title=f"Efficiency & Quality Scorecard ({win_days}d vs {win_days}d)")
        sc_table.add_column("Metric", style="bold")
        sc_table.add_column(f"Previous {win_days}d", justify="right")
        sc_table.add_column(f"Current {win_days}d", justify="right")
        sc_table.add_column("Delta", justify="right")

        def _fmt_usd(v: float | None) -> str:
            return f"~${v:.4f}" if v is not None else "—"

        def _fmt_pct(v: float | None) -> str:
            return f"{v:.1f}%" if v is not None else "—"

        def _fmt_delta_pct(v: float | None) -> str:
            return f"{v:+.1f}%" if v is not None else "—"

        def _fmt_delta_pp(v: float | None) -> str:
            return f"{v:+.1f} pp" if v is not None else "—"

        sc_table.add_row(
            "1. Equiv. cost / resolved task",
            _fmt_usd(prev["cost_per_resolved_task_usd"]),
            _fmt_usd(curr["cost_per_resolved_task_usd"]),
            _fmt_delta_pct(deltas["cost_per_resolved_pct"]),
        )
        sc_table.add_row(
            "2. First-pass success rate",
            _fmt_pct(prev["first_pass_rate_pct"]),
            _fmt_pct(curr["first_pass_rate_pct"]),
            _fmt_delta_pp(deltas["first_pass_pp"]),
        )
        sc_table.add_row(
            "3. Rework rate (--supersedes)",
            _fmt_pct(prev["rework_rate_pct"]),
            _fmt_pct(curr["rework_rate_pct"]),
            _fmt_delta_pp(deltas["rework_pp"]),
        )
        prev_t = f"{prev['median_duration_s'] or '—'}s / P90 {prev['p90_duration_s'] or '—'}s"
        curr_t = f"{curr['median_duration_s'] or '—'}s / P90 {curr['p90_duration_s'] or '—'}s"
        sc_table.add_row(
            "4. Time to resolution (Med / P90)",
            prev_t,
            curr_t,
            f"Med {_fmt_delta_pct(deltas['median_duration_pct'])} · P90 {_fmt_delta_pct(deltas['p90_duration_pct'])}",
        )
        sc_table.add_row(
            "5. Actual paid API spend ($)",
            f"${prev['api_spend_usd']:.4f}",
            f"${curr['api_spend_usd']:.4f}",
            f"{deltas['api_spend_delta_usd']:+.4f}",
        )
        console.print(sc_table)
        console.print(
            f"[dim]Light-tier share: {curr['light_tier_share_pct']:.1f}% · "
            f"Cache hit: {curr['cache_hit_pct']:.1f}% · "
            f"Delegated telemetry coverage: {curr['telemetry_coverage_pct']:.1f}%[/dim]"
        )
        return

    eff_days = days if days is not None else 30
    summary = db.get_usage_summary(days=eff_days, project_id=proj_id)
    if as_json:
        typer.echo(json.dumps(summary, ensure_ascii=False, indent=2))
        return
    totals = summary["totals"]
    console.print(
        f"[bold]Last {eff_days} days:[/bold] {totals.get('total_runs', 0)} runs · "
        f"API reported ${totals['api_reported_usd']:.4f} · estimated ${totals['api_estimated_usd']:.4f} · "
        f"unknown {totals['api_unknown_runs']} runs · "
        f"Subscriptions (est. equiv.): [cyan]${totals.get('subscription_equiv_usd', 0.0):.4f}[/cyan]"
    )
    table = Table(title="Usage by provider")
    table.add_column("Provider")
    table.add_column("Billing")
    table.add_column("Runs")
    table.add_column("Tokens (in/out)")
    table.add_column("API Spend ($)")
    table.add_column("Est. Equiv. ($)")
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
    body: str = typer.Argument(..., help="Message content."),
    to: str = typer.Option("parent", "--to", help="Recipient (parent|all|<role>|<run_id>)."),
    root: str | None = typer.Option(None, "--root", help="root_run_id (auto-detected from PM_ROOT_RUN_ID)."),
    kind: str = typer.Option("note", "--kind", help="Message kind: note|question|blocker|handoff."),
) -> None:
    """Send a targeted message within the current mission."""
    root_id = root or os.environ.get("PM_ROOT_RUN_ID")
    if not root_id:
        console.print("[red]Specify --root <root_run_id> or run inside a delegated mission.[/red]")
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
    role: str | None = typer.Option(None, "--role", help="Filter by recipient."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Read messages for the current mission."""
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
    key: str = typer.Argument(..., help="Agreement key (e.g. api_contract, db_schema)."),
    value: str = typer.Argument(..., help="Agreement or decision content."),
    root: str | None = typer.Option(None, "--root", help="root_run_id."),
) -> None:
    """Create or update an entry on the shared mission board."""
    root_id = root or os.environ.get("PM_ROOT_RUN_ID")
    if not root_id:
        console.print("[red]Specify --root <root_run_id> or run inside a mission.[/red]")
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
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Display the shared contract board for a mission."""
    root_id = root or os.environ.get("PM_ROOT_RUN_ID")
    if not root_id:
        console.print("[red]Specify --root <root_run_id>.[/red]")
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
    project: str = typer.Option(".", "--project", help="Project path."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """List Kanban board columns for a project."""
    db = HubDB()
    proj = db.upsert_project(project)
    cols = db.list_kanban_columns(project_id=proj["id"])
    if as_json:
        typer.echo(json.dumps(cols, ensure_ascii=False, indent=2))
        return
    table = Table(title=f"Kanban Columns · {proj['name']}")
    table.add_column("Slug", style="bold cyan")
    table.add_column("Title")
    table.add_column("Subtitle")
    table.add_column("Color")
    table.add_column("Created by")
    for c in cols:
        table.add_row(c["slug"], c["title"], c["subtitle"], c["color"], c["created_by"])
    console.print(table)


@kanban_app.command("add")
def kanban_add(
    title: str = typer.Argument(..., help="New column name (e.g. 'Review / QA')."),
    subtitle: str = typer.Option("", "--subtitle", help="Short stage description."),
    color: str = typer.Option("indigo", "--color", help="Color: indigo|violet|amber|orange|cyan|emerald|rose|sky|slate."),
    slug: str | None = typer.Option(None, "--slug", help="Optional short slug."),
    project: str = typer.Option(".", "--project", help="Project path."),
) -> None:
    """Create (or update) a custom Kanban column for a project."""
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
    run_id: str = typer.Argument(..., help="ID of the task/run to move."),
    column_slug: str = typer.Argument(..., help="Target column slug (or 'auto' for automatic status placement)."),
) -> None:
    """Move a task/agent card to another Kanban column."""
    db = HubDB()
    try:
        updated = db.move_run_kanban_column(run_id, column_slug)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if not updated:
        console.print(f"[red]Run not found: {run_id}[/red]")
        raise typer.Exit(code=1)
    typer.echo(json.dumps({"run_id": run_id, "kanban_column": updated.get("kanban_column")}, ensure_ascii=False))


@kanban_app.command("delete")
def kanban_delete(
    column_id: str = typer.Argument(..., help="ID of the custom column to delete."),
) -> None:
    """Delete a custom column (cards return to automatic status placement)."""
    try:
        removed = HubDB().delete_kanban_column(column_id)
    except (KeyError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps({"deleted": removed["slug"]}, ensure_ascii=False))


@app.command("start")
def start_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host", help="Bind host."),
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Local dashboard port."),
    build: bool = typer.Option(False, "--build", help="Rebuild the frontend before starting."),
    reload: bool = typer.Option(False, "--reload", help="Enable autoreload on backend/src."),
) -> None:
    """Start the local web dashboard in the background (cleanly restarts if already running)."""
    try:
        info = start_server(host=host, port=port, build=build, reload=reload)
    except Exception as exc:
        console.print(f"[bold red]Startup error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc
    state = "[green]healthy[/green]" if info["healthy"] else "[yellow]starting[/yellow]"
    console.print(
        f"[bold green]Kadvora Project Manager running[/bold green] ({state}) · "
        f"[bold]{info['url']}[/bold] · PID {info['pid']}"
    )
    console.print(f"[dim]Logs: {info['log_path']} · Stop with: pm stop[/dim]")


@app.command("stop")
def stop_cmd(
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Local dashboard port."),
) -> None:
    """Cleanly stop the local web dashboard server."""
    res = stop_server(port=port)
    if res["stopped"]:
        console.print(f"[yellow]{res['message']}[/yellow]")
    else:
        console.print(f"[dim]{res['message']}[/dim]")


@app.command("restart")
def restart_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host", help="Bind host."),
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Local dashboard port."),
    build: bool = typer.Option(False, "--build", help="Rebuild the frontend before restarting."),
) -> None:
    """Cleanly restart the local web dashboard server."""
    start_cmd(host=host, port=port, build=build, reload=False)


@server_app.command("start")
def server_start_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host"),
    port: int = typer.Option(DEFAULT_PORT, "--port"),
    build: bool = typer.Option(False, "--build"),
    reload: bool = typer.Option(False, "--reload"),
) -> None:
    """Start the dashboard server in the background."""
    start_cmd(host=host, port=port, build=build, reload=reload)


@server_app.command("stop")
def server_stop_cmd(port: int = typer.Option(DEFAULT_PORT, "--port")) -> None:
    """Stop the dashboard server."""
    stop_cmd(port=port)


@server_app.command("restart")
def server_restart_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host"),
    port: int = typer.Option(DEFAULT_PORT, "--port"),
    build: bool = typer.Option(False, "--build"),
) -> None:
    """Restart the dashboard server."""
    start_cmd(host=host, port=port, build=build, reload=False)


@server_app.command("status")
def server_status_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host"),
    port: int = typer.Option(DEFAULT_PORT, "--port"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Check whether the local dashboard server is running and healthy."""
    info = server_status(host=host, port=port)
    if as_json:
        typer.echo(json.dumps(info, ensure_ascii=False, indent=2))
        return
    if info["healthy"]:
        console.print(
            f"[bold green]● Active[/bold green] · {info['url']} · PID {', '.join(map(str, info['pids'])) or '?'}"
        )
    elif info["suspended"]:
        console.print(
            f"[bold yellow]● Suspended (Ctrl+Z)[/bold yellow] · PID {', '.join(map(str, info['pids']))} · Run [bold]pm restart[/bold]"
        )
    elif info["running"]:
        console.print(f"[yellow]● Process alive without HTTP response[/yellow] · PID {', '.join(map(str, info['pids']))}")
    else:
        console.print(f"[dim]○ Stopped[/dim] ({info['url']}) · Start with [bold]pm start[/bold]")
    console.print(f"[dim]Log: {info['log_path']}[/dim]")


@server_app.command("logs")
def server_logs_cmd(
    port: int = typer.Option(DEFAULT_PORT, "--port"),
    lines: int = typer.Option(50, "--lines", "-n", help="Trailing log lines to display."),
) -> None:
    """Show trailing lines from the local server log."""
    console.print(read_server_logs(port=port, lines=lines))


@server_app.command("daemon")
def server_daemon_cmd(
    host: str = typer.Option(DEFAULT_HOST, "--host", help="Bind host."),
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Local dashboard port."),
) -> None:
    """Run the dashboard server in the foreground (entrypoint for systemd --user)."""
    run_foreground_daemon(host=host, port=port)


@app.command()
def ui(
    host: str = typer.Option(DEFAULT_HOST, "--host", help="Bind host."),
    port: int = typer.Option(DEFAULT_PORT, "--port", help="Local dashboard port."),
    reload: bool = typer.Option(False, "--reload", help="Enable autoreload on backend/src."),
    daemon: bool = typer.Option(False, "--daemon", "-d", help="Start in the background (equivalent to `pm start`)."),
) -> None:
    """Start the local web dashboard (foreground or with --daemon / `pm start`)."""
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
    task_title: str = typer.Argument(..., help="Short description displayed in Kanban and the 2D Office."),
    role: str = typer.Option("infra", "--role", "-r", help="Role: director|infra|devops|backend|frontend|qa|security."),
    origin: str = typer.Option("director", "--origin", help="Origin: director|subagent."),
    provider: str = typer.Option("agy", "--provider", "-p", help="Provider."),
    model: str = typer.Option("", "--model", "-m", help="Model."),
    project: str = typer.Option(".", "--project", help="Project path."),
    root_run_id: str | None = typer.Option(None, "--root", help="Optional root_run_id."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Register a Director phase (e.g. Infra/Docker) or native subagent on the Kanban board and 2D Office."""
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
    console.print(f"[green]✓ Activity registered:[/green] {run['id']} · {run['role_name']} · {run['task_title']}")


@activity_app.command("update")
def activity_update(
    run_id: str = typer.Argument(..., help="ID of the registered run."),
    note: str = typer.Argument("", help="Progress note for the live stream."),
    title: str | None = typer.Option(None, "--title", "-t", help="Optional new title."),
    column: str | None = typer.Option(None, "--column", "-c", help="Optional Kanban column."),
) -> None:
    """Append live progress to a tracked Director or subagent activity."""
    db = HubDB()
    try:
        run = db.update_external_run(run_id, progress_note=note, task_title=title, kanban_column=column)
    except KeyError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"[cyan]↻ Updated:[/cyan] {run['id']} · {note or run['task_title']}")


@activity_app.command("done")
def activity_done(
    run_id: str = typer.Argument(..., help="ID of the registered run."),
    summary: str = typer.Option("", "--summary", "-s", help="Final summary."),
    failed: bool = typer.Option(False, "--failed", help="Mark as failed instead of done."),
    error: str = typer.Option("", "--error", help="Error detail if failed."),
) -> None:
    """Close a tracked activity (moves card to Done and walks avatar to Café)."""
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
    console.print(f"[green]✓ Closed ({run['status']}):[/green] {run['id']} · {run['task_title']}")


@project_app.command("autonomy")
def project_autonomy_cmd(
    profile: str | None = typer.Argument(
        None,
        help="Optional new profile: supervised | project_autonomous | full_auto.",
    ),
    project: str = typer.Option(".", "--project", help="Project path."),
    auto_retry: bool | None = typer.Option(
        None,
        "--auto-retry/--no-auto-retry",
        help="Enable/disable single automatic retry (max_retries=1) on recoverable failures.",
    ),
) -> None:
    """Inspect or configure a project's autonomy profile and auto-retry policy."""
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
        retry_lbl = "enabled (max 1)" if proj.get("auto_retry_on_recoverable_failure") else "disabled"
        console.print(
            f"[green]✓ Policy updated for '{proj['name']}':[/green] "
            f"autonomy=[bold]{proj['autonomy_profile']}[/bold] · auto_retry=[bold]{retry_lbl}[/bold]"
        )
    else:
        retry_lbl = "enabled (max 1)" if proj.get("auto_retry_on_recoverable_failure") else "disabled"
        console.print(
            f"Project [bold]{proj['name']}[/bold] · autonomy: [cyan]{proj.get('autonomy_profile', 'project_autonomous')}[/cyan] "
            f"· auto_retry: [cyan]{retry_lbl}[/cyan]"
        )


@lessons_app.command("search")
def lessons_search_cmd(
    query: str = typer.Argument("", help="Keywords to search across global and project lessons."),
    project: str = typer.Option(".", "--project", help="Project path (isolates private lessons of other projects)."),
    limit: int = typer.Option(5, "--limit", min=1, max=25, help="Maximum lessons to return."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Search relevant past errors and durable lessons via SQLite FTS5."""
    db = HubDB()
    proj = db.upsert_project(project)
    matches = db.search_lessons(query, project_id=proj["id"], include_global=True, limit=limit)
    if as_json:
        typer.echo(json.dumps(matches, ensure_ascii=False, indent=2))
        return
    if not matches:
        console.print("[dim]No matching lessons found.[/dim]")
        return
    for item in matches:
        badge = "[magenta]global[/magenta]" if item.get("scope") == "global" else f"[cyan]{proj['name']}[/cyan]"
        console.print(f"• ({badge}) [bold]{item['title']}[/bold]: {item['rule_snippet']}")


def _collect_roster_model_pairs() -> list[tuple[str, str]]:
    from .routing import is_retired_model

    cfg = load_roster()
    pairs: list[tuple[str, str]] = []
    for p in detect_providers(roster=cfg):
        for m in ([p.default_model] if p.default_model else []) + list(p.models or []):
            if m and not is_retired_model(m, roster=cfg):
                pairs.append((p.id, m))
    return pairs


@catalog_app.command("status")
def catalog_status_cmd(
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Show live 24h model catalog sync status, pricing, and Artificial Analysis v2 indexes."""
    from .catalog import get_catalog_status_summary

    summary = get_catalog_status_summary(roster_models=_collect_roster_model_pairs())
    if as_json:
        typer.echo(json.dumps(summary, ensure_ascii=False, indent=2))
        return
    console.print(
        f"Catalog updated: [bold]{summary['updated_at'] or 'never'}[/bold] · "
        f"stale: {'yes' if summary['stale'] else 'no'}"
    )
    src_table = Table(title="Catalog Sources")
    src_table.add_column("Source", style="bold cyan")
    src_table.add_column("Status")
    src_table.add_column("Records", justify="right")
    src_table.add_column("Updated At")
    for sname, sdata in (summary.get("sources") or {}).items():
        src_table.add_row(
            sname,
            str(sdata.get("status", "?")),
            str(sdata.get("item_count", 0)),
            str(sdata.get("updated_at") or "—"),
        )
    console.print(src_table)


@catalog_app.command("refresh")
def catalog_refresh_cmd(
    force: bool = typer.Option(True, "--force/--if-stale", help="Force immediate sync even if within 24h TTL."),
    as_json: bool = typer.Option(False, "--json", help="JSON output."),
) -> None:
    """Fetch fresh pricing & Artificial Analysis v2 Free indexes into the local 24h cache."""
    from .catalog import get_catalog_status_summary, refresh_model_catalog

    refresh_model_catalog(force=force)
    summary = get_catalog_status_summary(roster_models=_collect_roster_model_pairs())
    if as_json:
        typer.echo(json.dumps(summary, ensure_ascii=False, indent=2))
        return
    catalog_status_cmd(as_json=False)


@app.command("mcp")
def mcp_cmd() -> None:
    """Start the MCP server over stdio for integration with agy/codex/claude/opencode."""
    run_mcp_server()


def main() -> None:
    load_local_env()
    app()


if __name__ == "__main__":
    main()
