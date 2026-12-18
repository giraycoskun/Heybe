"""CLI definitions for notification providers."""

from typing import Annotated, Any

import typer

from heybe.core.typer_utils import execute_action, new_group, runtime_from_context
from heybe.modules.notify.service import (
    build_provider,
    provider_status,
    send_notification,
    validate_discord_dry_run,
)


def _render_providers(providers: list[dict[str, Any]]) -> Any:
    from rich.table import Table

    table = Table(title="Notification providers")
    table.add_column("Provider", style="cyan")
    table.add_column("Configured")
    table.add_column("Credential environment variable(s)")
    for provider in providers:
        table.add_row(
            str(provider["name"]),
            "yes" if provider["configured"] else "no",
            ", ".join(provider["credential_env"]),
        )
    return table


def _create_app() -> typer.Typer:
    app = new_group("notify", "Send notifications through configured providers.")

    @app.command("providers")
    def notify_providers(ctx: typer.Context) -> None:
        """List notification providers and whether credentials are configured."""

        runtime = runtime_from_context(ctx)
        providers = execute_action(runtime, lambda: provider_status(runtime.env))
        if runtime.json_output:
            runtime.output.emit_json({"providers": providers})
        else:
            runtime.output.render(_render_providers(providers))

    @app.command("discord")
    def notify_discord(
        ctx: typer.Context,
        message: Annotated[str, typer.Argument(help="Message to send to Discord.")],
    ) -> None:
        """Send a message through a Discord webhook."""

        runtime = runtime_from_context(ctx)
        if runtime.dry_run:
            execute_action(runtime, lambda: validate_discord_dry_run(message))
            if runtime.json_output:
                runtime.output.emit_json(
                    {
                        "provider": "discord",
                        "dry_run": True,
                        "delivered": False,
                        "message": message,
                    }
                )
            else:
                runtime.output.line(f"[dry-run] Would send Discord notification: {message}")
            return

        def action() -> dict[str, Any]:
            timeout = runtime.config.notify.discord_timeout
            provider = build_provider("discord", runtime.env, timeout=timeout)
            result = send_notification(provider, message)
            return {
                "provider": result.provider,
                "delivered": result.success,
                "status_code": result.status_code,
                "dry_run": False,
            }

        payload = execute_action(runtime, action)
        if runtime.json_output:
            runtime.output.emit_json(payload)
        else:
            runtime.output.success("Discord notification sent.")

    return app


def create_app() -> typer.Typer:
    return _create_app()
