"""Optional local runtime inspection, separate from the existing ``pilon`` CLI.

Opening an existing database initializes/migrates the local runtime schema when
needed (including its migration backup). Inspection never runs tasks, retries
calls, recovers expired leases, or changes decisions. It is not an immutable
SQLite connection; use a copy when the original database must remain untouched.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import typer


def create_cli() -> typer.Typer:
    """Build the inspector only when the CLI extra is requested."""
    try:
        import typer
        from rich.console import Console
    except ImportError:
        raise ImportError(
            'CLI inspection requires: pip install "pilon-discovery[cli]"'
        ) from None

    from pilon.runtime import LocalRuntime

    app = typer.Typer(
        help=("Inspect a trusted local PILON runtime database (JSON output). "
              "Opening the database may initialize or migrate the runtime schema."),
        add_completion=False,
        no_args_is_help=True,
        pretty_exceptions_enable=False,
    )

    def inspect(db: Path, method: str) -> None:
        try:
            with LocalRuntime(db) as runtime:
                options = {"recover_expired": False} if method == "list_tasks" else {}
                result = getattr(runtime, method)(**options)
                output = json.dumps(result, ensure_ascii=False, indent=2)
        except Exception:
            Console(stderr=True).print("Runtime inspection unavailable.", markup=False)
            raise typer.Exit(1) from None
        typer.echo(output)

    @app.command()
    def tasks(
        db: Path = typer.Option(..., "--db", exists=True, dir_okay=False, readable=True),
    ) -> None:
        """List durable extraction tasks without running or retrying them."""
        inspect(db, "list_tasks")

    @app.command()
    def decisions(
        db: Path = typer.Option(..., "--db", exists=True, dir_okay=False, readable=True),
    ) -> None:
        """List current decisions and their invalidation state."""
        inspect(db, "list_decisions")

    return app


def main() -> None:
    """Console entry point with an actionable error when extras are absent."""
    try:
        app = create_cli()
    except ImportError as exc:
        raise SystemExit(str(exc)) from None
    app()


if __name__ == "__main__":
    main()
