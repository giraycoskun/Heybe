"""CLI definitions for scheduled jobs, scheduler sync, history, and logs."""

from typing import Annotated, Any

import typer

from heybe.core.redaction import format_command
from heybe.core.typer_utils import (
    execute_action,
    new_group,
    runtime_from_context,
    task_notification,
)
from heybe.modules.jobs.models import to_scheduled_job
from heybe.modules.jobs.runner import execute_job, job_run_exit_code
from heybe.modules.jobs.service import (
    history_records,
    list_jobs,
    load_jobs,
    read_job_log,
    set_job_enabled,
    show_job,
    sync_jobs,
    validate_jobs,
)
from heybe.scheduler.backend import select_backend
from heybe.ui.format import format_duration, format_utc_display


def _render_job_list(jobs: list[dict[str, Any]]) -> Any:
    from rich.table import Table
    from rich.text import Text

    if not jobs:
        return Text(
            "No jobs defined. Add jobs to jobs.toml or run 'heybe jobs validate'.", style="yellow"
        )
    table = Table(title="Scheduled jobs")
    table.add_column("Name", style="cyan")
    table.add_column("Enabled")
    table.add_column("Schedule")
    table.add_column("Timeout", justify="right")
    table.add_column("Description")
    table.add_column("Command")
    for job in jobs:
        table.add_row(
            str(job["name"]),
            "yes" if job["enabled"] else "no",
            f"{job['schedule_description']} ({job['schedule']})",
            f"{job['timeout']}s",
            str(job.get("description") or "-"),
            format_command(job["command"]),
        )
    return table


def _render_job_detail(job: dict[str, Any]) -> Any:
    from rich.table import Table

    table = Table(title=f"Job: {job['name']}")
    table.add_column("Field", style="bold cyan", no_wrap=True)
    table.add_column("Value")
    table.add_row("Description", str(job.get("description") or "-"))
    table.add_row("Enabled", "yes" if job["enabled"] else "no")
    table.add_row("Schedule", f"{job['schedule']} ({job['schedule_description']})")
    table.add_row("Command", format_command(job["command"]))
    table.add_row("Timeout", f"{job['timeout']}s")
    table.add_row("Prevent overlap", "yes" if job["prevent_overlap"] else "no")
    return table


def _render_history(records: list[dict[str, Any]]) -> Any:
    from rich.table import Table
    from rich.text import Text

    if not records:
        return Text("No execution history.", style="yellow")
    table = Table(title="Job execution history")
    table.add_column("Execution", style="dim")
    table.add_column("Job", style="cyan")
    table.add_column("Started (UTC)")
    table.add_column("Duration", justify="right")
    table.add_column("Exit", justify="right")
    table.add_column("Status")
    table.add_column("Error")
    for record in records:
        duration = record.get("duration_seconds")
        duration_text = format_duration(float(duration)) if duration is not None else "-"
        exit_code = record.get("exit_code")
        table.add_row(
            str(record["execution_id"])[:8],
            str(record["job_name"]),
            format_utc_display(record["started_at"]),
            duration_text,
            str(exit_code) if exit_code is not None else "-",
            str(record["status"]),
            str(record.get("error") or "-"),
        )
    return table


def _create_app() -> typer.Typer:
    app = new_group("jobs", "Scheduled jobs, native timers, execution history, and logs.")

    @app.command("list")
    def jobs_list(ctx: typer.Context) -> None:
        """List jobs defined in jobs.toml."""

        runtime = runtime_from_context(ctx)

        def action() -> list[dict[str, Any]]:
            return list_jobs(
                runtime.paths.jobs_file,
                default_timeout=runtime.config.jobs.default_timeout,
            )

        jobs = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json({"jobs": jobs})
        else:
            runtime.output.render(_render_job_list(jobs))

    @app.command("show")
    def jobs_show(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Job name.")],
    ) -> None:
        """Show one job definition."""

        runtime = runtime_from_context(ctx)

        def action() -> dict[str, Any]:
            return show_job(
                runtime.paths.jobs_file,
                name,
                default_timeout=runtime.config.jobs.default_timeout,
            )

        job = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json({"job": job})
        else:
            runtime.output.render(_render_job_detail(job))

    @app.command("run")
    def jobs_run(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Job name.")],
        notify: Annotated[
            bool,
            typer.Option("--notify", help="Send an ntfy notification when this task finishes."),
        ] = False,
    ) -> None:
        """Run a job immediately using the common job runner."""

        runtime = runtime_from_context(ctx)
        with task_notification(runtime, enabled=notify, task="jobs run"):

            def action() -> Any:
                jobs = load_jobs(runtime.paths.jobs_file)
                definition = jobs.get(name)
                if definition is None:
                    from heybe.core.errors import NotFoundError

                    raise NotFoundError(f"Job '{name}' is not defined.")
                scheduled = to_scheduled_job(
                    name,
                    definition,
                    default_timeout=runtime.config.jobs.default_timeout,
                )
                stream = not runtime.json_output and not runtime.dry_run

                def _on_output(stream_name: str, line: str) -> None:
                    if stream_name == "stderr":
                        runtime.output.raw_stderr(line)
                    else:
                        runtime.output.raw_stdout(line)

                with runtime.output.progress(f"Running job '{name}'", total=None, transient=True):
                    return execute_job(
                        scheduled,
                        paths=runtime.paths,
                        settings=runtime.config.jobs,
                        heybe_command=runtime.heybe_command(),
                        runner=runtime.processes,
                        dry_run=runtime.dry_run,
                        on_output=_on_output if stream else None,
                    )

            result = execute_action(runtime, action)
            exit_code = job_run_exit_code(result)
            if runtime.json_output:
                runtime.output.emit_json({"execution": result.to_dict()})
                if exit_code != 0:
                    runtime.output.error(
                        result.error or f"Job '{name}' failed with status '{result.status}'."
                    )
            else:
                if result.dry_run:
                    runtime.output.line(
                        f"[dry-run] Would run job '{name}': {format_command(result.command)}"
                    )
                elif result.skipped:
                    runtime.output.line(f"Skipped job '{name}': {result.error}")
                elif result.status == "success":
                    runtime.output.success(
                        f"Job '{name}' completed successfully in {format_duration(result.duration_seconds)}."
                    )
                elif result.status == "timeout":
                    runtime.output.error(
                        f"Job '{name}' timed out after {result.duration_seconds:.2f}s."
                    )
                else:
                    runtime.output.error(
                        f"Job '{name}' failed with exit code {result.exit_code}: {result.error}"
                    )
            if exit_code != 0:
                raise typer.Exit(exit_code)

    @app.command("enable")
    def jobs_enable(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Job name.")],
    ) -> None:
        """Mark a job as enabled in jobs.toml."""

        runtime = runtime_from_context(ctx)

        def action() -> tuple[bool, bool]:
            _definition, changed = set_job_enabled(
                runtime.paths.jobs_file, name, True, dry_run=runtime.dry_run
            )
            return changed, runtime.dry_run

        changed, dry_run = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(
                {"job": name, "enabled": True, "changed": changed, "dry_run": dry_run}
            )
        else:
            if dry_run:
                runtime.output.line(
                    f"[dry-run] Would enable job '{name}'."
                    if changed
                    else f"Job '{name}' is already enabled."
                )
            elif changed:
                runtime.output.success(
                    f"Enabled job '{name}'. Run 'heybe jobs sync' to update the scheduler."
                )
            else:
                runtime.output.line(f"Job '{name}' is already enabled.")

    @app.command("disable")
    def jobs_disable(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Job name.")],
    ) -> None:
        """Mark a job as disabled in jobs.toml."""

        runtime = runtime_from_context(ctx)

        def action() -> tuple[bool, bool]:
            _definition, changed = set_job_enabled(
                runtime.paths.jobs_file, name, False, dry_run=runtime.dry_run
            )
            return changed, runtime.dry_run

        changed, dry_run = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(
                {"job": name, "enabled": False, "changed": changed, "dry_run": dry_run}
            )
        else:
            if dry_run:
                runtime.output.line(
                    f"[dry-run] Would disable job '{name}'."
                    if changed
                    else f"Job '{name}' is already disabled."
                )
            elif changed:
                runtime.output.success(
                    f"Disabled job '{name}'. Run 'heybe jobs sync' to update the scheduler."
                )
            else:
                runtime.output.line(f"Job '{name}' is already disabled.")

    @app.command("validate")
    def jobs_validate(ctx: typer.Context) -> None:
        """Validate jobs.toml and backend compatibility."""

        runtime = runtime_from_context(ctx)

        def action() -> dict[str, Any]:
            backend = select_backend(env=runtime.env)
            return validate_jobs(
                runtime.paths.jobs_file,
                default_timeout=runtime.config.jobs.default_timeout,
                backend=backend,
            )

        report = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(report)
        elif report["valid"]:
            runtime.output.success(
                f"Jobs configuration is valid ({report['job_count']} jobs, backend: {report['backend']})."
            )
        else:
            for error in report["errors"]:
                label = error["job"] or "jobs.toml"
                runtime.output.error(f"{label}: {error['message']}")
        if not report["valid"]:
            raise typer.Exit(2)

    @app.command("sync")
    def jobs_sync(ctx: typer.Context) -> None:
        """Synchronize enabled jobs with the native scheduler backend."""

        runtime = runtime_from_context(ctx)

        def action() -> Any:
            return sync_jobs(
                runtime.paths,
                default_timeout=runtime.config.jobs.default_timeout,
                env=runtime.env,
                runner=runtime.processes,
                heybe_command=runtime.heybe_command(),
                dry_run=runtime.dry_run,
            )

        report = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(report.to_dict())
        else:
            if not report.changed:
                runtime.output.success(f"Already in sync with {report.backend}.")
            else:
                if report.dry_run:
                    runtime.output.line("Dry run: no changes applied.")
                for file_action in report.actions:
                    runtime.output.line(f"{file_action.action}: {file_action.path}")
                for command in report.commands:
                    runtime.output.line(f"command: {format_command(command.args)}")
                if not report.dry_run:
                    runtime.output.success(f"Synchronized jobs with {report.backend}.")

    @app.command("history")
    def jobs_history(
        ctx: typer.Context,
        limit: Annotated[
            int,
            typer.Option("--limit", "-n", min=1, max=1000, help="Maximum records to show."),
        ] = 20,
        job: Annotated[
            str | None,
            typer.Option("--job", help="Filter history to one job name."),
        ] = None,
    ) -> None:
        """Show scheduled job execution history from SQLite."""

        runtime = runtime_from_context(ctx)
        records = execute_action(
            runtime,
            lambda: history_records(runtime.paths, limit=limit, job_name=job),
        )
        if runtime.json_output:
            runtime.output.emit_json({"executions": records, "limit": limit, "job": job})
        else:
            runtime.output.render(_render_history(records))

    @app.command("logs")
    def jobs_logs(
        ctx: typer.Context,
        name: Annotated[str, typer.Argument(help="Job name.")],
        execution: Annotated[
            str | None,
            typer.Option("--execution", help="Specific execution ID to read. Defaults to latest."),
        ] = None,
    ) -> None:
        """Show the log for a job's latest (or selected) execution."""

        runtime = runtime_from_context(ctx)
        payload = execute_action(
            runtime,
            lambda: read_job_log(runtime.paths, name, execution_id=execution),
        )
        if runtime.json_output:
            runtime.output.emit_json(payload)
        else:
            runtime.output.raw_stdout(payload["content"])

    return app


def create_app() -> typer.Typer:
    return _create_app()
