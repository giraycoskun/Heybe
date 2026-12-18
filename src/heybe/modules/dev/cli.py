"""CLI definitions for developer utilities."""

from typing import Annotated

import typer

from heybe.core.typer_utils import execute_action, new_group, runtime_from_context
from heybe.modules.dev.service import (
    decode_base64,
    encode_base64,
    format_json,
    generate_secret,
    generate_uuids,
    load_input_text,
    read_text_argument,
    timestamp_payload,
)


def _create_app() -> typer.Typer:
    app = new_group("dev", "Developer utilities: secrets, UUIDs, timestamps, JSON, base64.")

    @app.command("secret")
    def dev_secret(
        ctx: typer.Context,
        bytes_count: Annotated[
            int,
            typer.Option(
                "--bytes", "-b", help="Number of random bytes to generate.", min=1, max=1024
            ),
        ] = 32,
    ) -> None:
        """Generate a cryptographically secure secret as hex."""

        runtime = runtime_from_context(ctx)
        secret = execute_action(runtime, lambda: generate_secret(bytes_count))
        if runtime.json_output:
            runtime.output.emit_json({"secret": secret, "bytes": bytes_count, "encoding": "hex"})
        else:
            runtime.output.line(secret)

    @app.command("uuid")
    def dev_uuid(
        ctx: typer.Context,
        count: Annotated[
            int,
            typer.Option("--count", "-n", help="How many UUIDs to generate.", min=1, max=1000),
        ] = 1,
    ) -> None:
        """Generate random UUIDv4 values."""

        runtime = runtime_from_context(ctx)
        values = execute_action(runtime, lambda: generate_uuids(count))
        if runtime.json_output:
            runtime.output.emit_json({"uuids": values})
        else:
            for value in values:
                runtime.output.line(value)

    @app.command("timestamp")
    def dev_timestamp(ctx: typer.Context) -> None:
        """Show the current UTC timestamp and Unix epoch value."""

        runtime = runtime_from_context(ctx)
        payload = execute_action(runtime, timestamp_payload)
        if runtime.json_output:
            runtime.output.emit_json(payload)
        else:
            runtime.output.line(f"ISO 8601: {payload['iso']}")
            runtime.output.line(f"Unix: {payload['unix']}")

    @app.command("json")
    def dev_json(
        ctx: typer.Context,
        subcommand: Annotated[str, typer.Argument(help="Subcommand to run: format.")],
        source: Annotated[
            str | None,
            typer.Argument(help="JSON file path, or '-' / omitted to read stdin."),
        ] = None,
        indent: Annotated[
            int,
            typer.Option(
                "--indent", help="Spaces per indentation level (0 for compact JSON).", min=0, max=16
            ),
        ] = 2,
        sort_keys: Annotated[
            bool,
            typer.Option("--sort-keys", help="Sort object keys."),
        ] = False,
    ) -> None:
        """Format JSON from a file or stdin."""

        runtime = runtime_from_context(ctx)
        if subcommand != "format":
            runtime.output.error(
                f"Unknown subcommand '{subcommand}' for 'dev json'.",
                hint="Use 'heybe dev json format [FILE]'.",
            )
            raise typer.Exit(2)

        def action() -> str:
            text, _ = load_input_text(source)
            return format_json(text, indent=indent, sort_keys=sort_keys)

        formatted = execute_action(runtime, action)
        runtime.output.raw_stdout(formatted, allow_json=True)

    @app.command("base64")
    def dev_base64(
        ctx: typer.Context,
        action_name: Annotated[str, typer.Argument(help="Action to run: encode or decode.")],
        text: Annotated[
            str | None,
            typer.Argument(help="Text to transform, '-' or omitted to read stdin."),
        ] = None,
    ) -> None:
        """Encode or decode UTF-8 text as base64."""

        runtime = runtime_from_context(ctx)
        if action_name not in {"encode", "decode"}:
            runtime.output.error(
                f"Unknown subcommand '{action_name}' for 'dev base64'.",
                hint="Use 'heybe dev base64 encode TEXT' or 'decode TEXT'.",
            )
            raise typer.Exit(2)

        def action() -> str:
            payload = read_text_argument(text)
            if action_name == "encode":
                return encode_base64(payload)
            return decode_base64(payload)

        value = execute_action(runtime, action)
        if runtime.json_output:
            key = "encoded" if action_name == "encode" else "decoded"
            runtime.output.emit_json({key: value})
        else:
            runtime.output.line(value)

    return app


def create_app() -> typer.Typer:
    return _create_app()
