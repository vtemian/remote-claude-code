"""Unified entry point for remote-claude-code CLI.

This provides a single entry point that handles both server and client
commands, making it compatible with uvx execution patterns.
"""

import sys

try:
    import typer
except ImportError:
    print("typer is required but not installed. Run: uv add typer", file=sys.stderr)
    sys.exit(1)

from .cli.client import app as client_app
from .cli.server import app as server_app

# Create the main application
app = typer.Typer(
    name="remote-claude-code",
    help="Execute claude-code commands on remote servers",
    add_completion=False,
    no_args_is_help=True,
)

# Add client commands as a subcommand group
app.add_typer(client_app, name="client", help="Client commands for executing remote operations")

# Add server commands as a subcommand group  
app.add_typer(server_app, name="server", help="Server commands for hosting remote execution")


def main() -> None:
    """Main entry point for the unified CLI."""
    app()


if __name__ == "__main__":
    main()