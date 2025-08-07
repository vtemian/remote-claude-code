"""Command-line interface for remote claude-code client."""

import asyncio
import json
import re
import sys
import traceback
from pathlib import Path
from typing import Any

try:
    import typer
    from rich.console import Console
    from rich.table import Table
except ImportError:
    print("typer and rich are required but not installed. Run: uv add typer rich", file=sys.stderr)
    sys.exit(1)

from ..client.core import RemoteClient
from ..common.constants import DEFAULT_HOST, DEFAULT_PORT
from ..common.exceptions import RemoteClaudeError, ValidationError
from ..common.logging import configure_logging_from_config, get_logger
from ..config.client import ClientConfig, load_client_config

app = typer.Typer(
    name="remote-claude-client",
    help="Ultra-simple CLI for remote claude-code servers with 4 essential commands: list, create, info, execute",
    add_completion=False,
)


def _extract_repo_name_from_url(git_url: str) -> str | None:
    """Extract repository name from Git URL.
    
    Args:
        git_url: Git repository URL
        
    Returns:
        Repository name or None if cannot be determined
    """
    if not git_url:
        return None
    
    # Handle GitHub shorthand (user/repo)
    if "/" in git_url and not git_url.startswith(("http", "git@")):
        return git_url.split("/")[-1]
    
    # Handle full URLs
    # Remove .git suffix if present
    if git_url.endswith('.git'):
        git_url = git_url[:-4]
    
    # Extract repository name from URL path
    if "/" in git_url:
        return git_url.split("/")[-1]
    
    return None


def validate_port(port: str) -> bool:
    """Validate port number is within valid range."""
    try:
        port_num = int(port)
        return 1 <= port_num <= 65535
    except ValueError:
        return False


def validate_hostname(hostname: str) -> bool:
    """Validate hostname or IP address format."""
    if not hostname:
        return False
    
    # Check for IP address pattern
    ip_pattern = r"^(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)$"
    if re.match(ip_pattern, hostname):
        return True
    
    # Check for hostname pattern (simplified)
    hostname_pattern = r"^[a-zA-Z0-9]([a-zA-Z0-9\-\.]*[a-zA-Z0-9])?$"
    if re.match(hostname_pattern, hostname) and len(hostname) <= 253:
        return True
    
    return False


def validate_timeout(timeout: str) -> bool:
    """Validate timeout is a positive number."""
    try:
        timeout_val = float(timeout)
        return timeout_val > 0
    except ValueError:
        return False


def prompt_with_validation(prompt: str, default: str | None = None, validator=None) -> str:
    """Prompt for input with validation."""
    while True:
        if default:
            value = typer.prompt(prompt, default=default)
        else:
            value = typer.prompt(prompt)
        
        if not validator or validator(value):
            return value
        
        typer.echo("Invalid input. Please try again.", err=True)


def create_interactive_client_config() -> ClientConfig:
    """Create client configuration through interactive prompts."""
    console = Console()
    console.print("\n[bold blue]Interactive Client Configuration[/bold blue]")
    console.print("Configure your remote claude-code client settings.\n")
    
    # Server connection settings
    console.print("[bold]Server Connection Settings[/bold]")
    server_host = prompt_with_validation(
        "Server hostname or IP address", 
        default=DEFAULT_HOST,
        validator=validate_hostname
    )
    
    server_port = int(prompt_with_validation(
        "Server port",
        default=str(DEFAULT_PORT),
        validator=validate_port
    ))
    
    # Authentication settings
    console.print("\n[bold]Authentication Settings[/bold]")
    use_auth = typer.confirm("Enable authentication?", default=False)
    
    auth_token = None
    if use_auth:
        auth_token = typer.prompt("Authentication token (or press Enter to skip)", default="", hide_input=True)
        if not auth_token.strip():
            auth_token = None
            typer.echo("No authentication token provided - authentication will be disabled.")
    
    # Timeout settings
    console.print("\n[bold]Connection Settings[/bold]")
    connection_timeout = float(prompt_with_validation(
        "Connection timeout (seconds)",
        default="30.0",
        validator=validate_timeout
    ))
    
    read_timeout = float(prompt_with_validation(
        "Read timeout (seconds)",
        default="60.0", 
        validator=validate_timeout
    ))
    
    # Advanced settings with defaults
    console.print("\n[bold]Advanced Settings[/bold]")
    max_retries = int(typer.prompt("Max connection retries", default=3))
    auto_reconnect = typer.confirm("Enable auto-reconnect?", default=True)
    
    # Create configuration
    config = ClientConfig(
        server_host=server_host,
        server_port=server_port,
        auth_token=auth_token,
        connection_timeout=connection_timeout,
        read_timeout=read_timeout,
        max_retries=max_retries,
        auto_reconnect=auto_reconnect,
    )
    
    return config


def display_config_summary(config: ClientConfig) -> None:
    """Display configuration summary."""
    console = Console()
    console.print("\n[bold green]Configuration Summary[/bold green]")
    console.print(f"Server: {config.server_host}:{config.server_port}")
    console.print(f"Authentication: {'Enabled' if config.auth_token else 'Disabled'}")
    console.print(f"Connection timeout: {config.connection_timeout}s")
    console.print(f"Read timeout: {config.read_timeout}s")
    console.print(f"Max retries: {config.max_retries}")
    console.print(f"Auto-reconnect: {config.auto_reconnect}")
    console.print()


def config_init(config_file: Path | None) -> None:
    """Initialize client configuration with interactive prompts."""
    if not config_file:
        config_file = Path.home() / ".config" / "remote-claude-code" / "client.toml"
    
    # Create directory if it doesn't exist
    config_file.parent.mkdir(parents=True, exist_ok=True)
    
    # Check if config file exists and prompt for overwrite
    if config_file.exists():
        typer.echo(f"Configuration file already exists: {config_file}")
        if not typer.confirm("Overwrite existing configuration?"):
            raise typer.Exit(0)
    
    # Create configuration interactively
    config = create_interactive_client_config()
    
    # Display summary and confirm
    display_config_summary(config)
    if not typer.confirm("Save this configuration?", default=True):
        typer.echo("Configuration not saved.")
        raise typer.Exit(0)
    
    # Save configuration
    config.save_to_file(config_file)
    
    typer.echo(f"Configuration saved to: {config_file}")
    typer.echo("You can edit the file directly to customize additional settings.")






@app.command()
def config(
    show: bool = typer.Option(
        False, "--show", help="Show current configuration"
    ),
    init: bool = typer.Option(
        False, "--init", help="Initialize configuration file interactively"
    ),
    config_file: Path = typer.Option(
        None, "--file", "-f", help="Configuration file path"
    ),
) -> None:
    """Manage client configuration.
    
    Use --init for interactive configuration setup with prompts for
    server address, port, authentication, and timeout settings.
    """
    try:
        if init:
            config_init(config_file)
        
        elif show:
            # Load and show current configuration
            config = load_client_config(config_file=config_file)
            
            typer.echo("Current client configuration:")
            config_dict = config.to_dict()
            for key, value in config_dict.items():
                if "token" in key.lower() and value:
                    value = "***" + str(value)[-4:] if len(str(value)) > 4 else "***"
                typer.echo(f"  {key}: {value}")
            
            if config.config_file:
                typer.echo(f"\nConfiguration loaded from: {config.config_file}")
        
        else:
            typer.echo("Use --show to display configuration or --init to create a config file")
    
    except ValidationError as e:
        typer.echo(f"Configuration error: {e}", err=True)
        raise typer.Exit(1)
    except Exception as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(1)


@app.command("list")
def list_projects(
    host: str = typer.Option(None, "--host", "-h", help="Remote server hostname"),
    port: int = typer.Option(None, "--port", "-p", help="Remote server port"),
    config_file: Path = typer.Option(None, "--config", "-c", help="Configuration file path"),
    auth_token: str = typer.Option(None, "--token", help="Authentication token"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
) -> None:
    """List all available projects on the remote server."""
    
    async def list_projects_async():
        try:
            cli_args = {k: v for k, v in {
                "server_host": host,
                "server_port": port,
                "auth_token": auth_token,
            }.items() if v is not None}
            
            config = load_client_config(config_file=config_file, cli_args=cli_args)
            client = RemoteClient(config=config)
            
            await client.connect()
            
            # Make API call to list projects
            response = await client.transport.make_request(
                method="GET",
                endpoint="/api/v1/projects"
            )
            
            await client.disconnect()
            
            if verbose:
                typer.echo(json.dumps(response, indent=2))
                return
            
            # Pretty print projects table
            console = Console()
            
            projects = response.get("projects", [])
            current_project_id = response.get("current_project_id")
            
            if not projects:
                console.print("No projects found.")
                return
            
            table = Table(title="Available Projects")
            table.add_column("ID", style="cyan")
            table.add_column("Name", style="bold")
            table.add_column("Path", style="dim")
            table.add_column("Status", style="yellow")
            
            for project in projects:
                status = "Current" if project["project_id"] == current_project_id else "Available"
                table.add_row(
                    project["project_id"][:8] + "...",
                    project["name"],
                    project["path"],
                    status
                )
            
            console.print(table)
            
        except Exception as e:
            typer.echo(f"Error listing projects: {e}", err=True)
            raise typer.Exit(1)
    
    try:
        asyncio.run(list_projects_async())
    except KeyboardInterrupt:
        typer.echo("\nOperation cancelled")
        raise typer.Exit(1)








@app.command("info")
def project_info(
    project_name: str = typer.Argument(..., help="Project name or ID to get info for"),
    host: str = typer.Option(None, "--host", "-h", help="Remote server hostname"),
    port: int = typer.Option(None, "--port", "-p", help="Remote server port"),
    config_file: Path = typer.Option(None, "--config", "-c", help="Configuration file path"),
    auth_token: str = typer.Option(None, "--token", help="Authentication token"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
) -> None:
    """Get detailed information about a project by name or ID."""
    
    async def project_info_async():
        try:
            cli_args = {k: v for k, v in {
                "server_host": host,
                "server_port": port,
                "auth_token": auth_token,
            }.items() if v is not None}
            
            config = load_client_config(config_file=config_file, cli_args=cli_args)
            client = RemoteClient(config=config)
            
            await client.connect()
            
            # First get list of projects to resolve name to ID
            projects_response = await client.transport.make_request(
                method="GET",
                endpoint="/api/v1/projects"
            )
            
            projects = projects_response.get("projects", [])
            
            # Try to find project by ID or name
            project_found = None
            for project in projects:
                if project["project_id"] == project_name or project["name"].lower() == project_name.lower():
                    project_found = project
                    break
            
            # Try partial name match if exact match not found
            if not project_found:
                for project in projects:
                    if project_name.lower() in project["name"].lower():
                        project_found = project
                        break
            
            if not project_found:
                raise Exception(f"Project '{project_name}' not found")
            
            # Get detailed project info
            response = await client.transport.make_request(
                method="GET",
                endpoint=f"/api/v1/projects/{project_found['project_id']}"
            )
            
            await client.disconnect()
            
            if verbose:
                typer.echo(json.dumps(response, indent=2))
            else:
                console = Console()
                console.print(f"Project: [bold]{response['name']}[/bold]")
                console.print(f"ID: {response['project_id']}")
                console.print(f"Path: {response['path']}")
                
                if response.get('metadata'):
                    console.print("\nMetadata:")
                    for key, value in response['metadata'].items():
                        console.print(f"  {key}: {value}")
            
        except Exception as e:
            typer.echo(f"Error getting project info: {e}", err=True)
            raise typer.Exit(1)
    
    try:
        asyncio.run(project_info_async())
    except KeyboardInterrupt:
        typer.echo("\nOperation cancelled")
        raise typer.Exit(1)


@app.command()
def execute(
    project_name: str = typer.Argument(help="Project name or ID to execute in"),
    command_input: str = typer.Option(None, "--command", "-c", help="Single command to execute (enables one-shot mode)"),
    host: str = typer.Option(None, "--host", "-h", help="Remote server hostname"),
    port: int = typer.Option(None, "--port", help="Remote server port"),
    config_file: Path = typer.Option(None, "--config", help="Configuration file path"),
    auth_token: str = typer.Option(None, "--token", help="Authentication token"),
    timeout: int = typer.Option(300, "--timeout", "-t", help="Command timeout in seconds"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
    no_repl: bool = typer.Option(False, "--no-repl", help="Disable REPL mode (for backward compatibility)"),
) -> None:
    """Execute commands on the remote server with Claude in a project context.
    
    By default, this starts an interactive REPL (Read-Eval-Print-Loop) for continuous 
    conversation with Claude within the specified project. Use --command for one-shot execution.
    
    SEAMLESS SESSION CONTINUITY:
    - Automatically attaches to the latest active session for a project
    - If no session exists, creates a new one
    - If session is detached, automatically reattaches
    - Maintains full conversation history across execute calls
    - No explicit session management needed
    
    REPL Mode (default):
    - Interactive conversation with Claude in project context
    - Maintains context across multiple prompts and session reconnects
    - Special commands: /exit, /clear, /help, /project, /switch, /save, /load, /detach
    - Command history with arrow keys
    
    One-shot Mode (--command):
    - Execute a single command and exit
    - Direct Claude prompts with project context
    - Inherits conversation history from previous sessions
    
    Examples:
        remote-claude-code client execute my-project                    # Start/resume REPL session
        remote-claude-code client execute my-project --command "help"   # One-shot with history
        # After detaching and running again - automatically resumes with full context
    """
    
    async def execute_async():
        nonlocal command_input  # Allow modification of outer scope variable
        import sys
        import time
        from rich.console import Console
        from rich.progress import Progress, SpinnerColumn, TextColumn
        
        console = Console()
        
        try:
            # Check if we should use REPL mode
            if command_input is None and not no_repl:
                # Start REPL mode
                from ..client.repl import start_repl
                
                # Setup client configuration
                cli_args = {k: v for k, v in {
                    "server_host": host,
                    "server_port": port,
                    "auth_token": auth_token,
                }.items() if v is not None}
                
                config = load_client_config(config_file=config_file, cli_args=cli_args)
                
                # Resolve project name to ID first
                resolved_project_id = await _resolve_project_name_to_id(config, project_name)
                
                # Start the REPL
                await start_repl(config, resolved_project_id)
                return
            
            # One-shot mode - handle stdin input
            stdin_input = None
            if not sys.stdin.isatty():
                stdin_input = sys.stdin.read().strip()
            
            # Determine the command to execute
            if not command_input and not stdin_input:
                console.print("[red]Error: No command provided and no stdin input[/red]")
                console.print("[dim]Tip: Run without --command to start interactive REPL mode[/dim]")
                raise typer.Exit(1)
            
            # Build the actual command
            if stdin_input and command_input:
                # Piped input with command - combine them
                if not command_input.startswith("claude"):
                    # Auto-wrap with claude -p for non-claude commands
                    command_input = f'claude -p "{command_input}"'
                final_command = f'echo "{stdin_input}" | {command_input}'
            elif stdin_input and not command_input:
                # Only stdin - treat as claude prompt
                final_command = f'claude -p "{stdin_input}"'
            elif command_input:
                # Direct command
                if not any(cmd_part in command_input for cmd_part in ["claude", "git", "ls", "cat", "echo", "pwd"]):
                    # Looks like a prompt, wrap with claude -p
                    final_command = f'claude -p "{command_input}"'
                else:
                    final_command = command_input
            
            # Resolve project name to ID
            cli_args = {k: v for k, v in {
                "server_host": host,
                "server_port": port,
                "auth_token": auth_token,
            }.items() if v is not None}
            
            config = load_client_config(config_file=config_file, cli_args=cli_args)
            resolved_project_id = await _resolve_project_name_to_id(config, project_name)
            
            # Execute one-shot command
            await _execute_one_shot_command(final_command, console, config_file, host, port, auth_token, resolved_project_id, timeout, verbose)
            
        except KeyboardInterrupt:
            console.print("\n[yellow]Operation cancelled[/yellow]")
            raise typer.Exit(1)
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")
            if verbose:
                import traceback
                console.print(traceback.format_exc())
            raise typer.Exit(1)
    
    try:
        asyncio.run(execute_async())
    except KeyboardInterrupt:
        typer.echo("\nOperation cancelled")
        raise typer.Exit(1)


async def _resolve_project_name_to_id(config: ClientConfig, project_name: str) -> str:
    """Resolve project name to actual project ID."""
    client = RemoteClient(config=config)
    await client.connect()
    
    try:
        # Get list of projects
        response = await client.transport.make_request(
            method="GET",
            endpoint="/api/v1/projects"
        )
        
        projects = response.get("projects", [])
        
        # First try exact ID match
        for project in projects:
            if project["project_id"] == project_name:
                return project_name  # Already an ID
        
        # Then try exact name match (case-insensitive)
        for project in projects:
            if project["name"].lower() == project_name.lower():
                return project["project_id"]
        
        # Finally try partial name match
        for project in projects:
            if project_name.lower() in project["name"].lower():
                return project["project_id"]
        
        # If no matches found, raise error
        raise Exception(f"Project '{project_name}' not found")
    
    finally:
        await client.disconnect()


async def _execute_one_shot_command(
    final_command: str, 
    console, 
    config_file, 
    host, 
    port, 
    auth_token, 
    resolved_project_id, 
    timeout, 
    verbose
) -> None:
    """Execute a single command (one-shot mode)."""
    import time
    import shlex
    import json
    from rich.progress import Progress, SpinnerColumn, TextColumn
    
    # Parse the command
    try:
        cmd_parts = shlex.split(final_command)
        if not cmd_parts:
            console.print("[red]Error: Empty command after parsing[/red]")
            raise typer.Exit(1)
        
        main_command = cmd_parts[0]
        args = cmd_parts[1:]
    except ValueError as e:
        console.print(f"[red]Error parsing command: {e}[/red]")
        raise typer.Exit(1)
    
    # Setup client configuration
    cli_args = {k: v for k, v in {
        "server_host": host,
        "server_port": port,
        "auth_token": auth_token,
    }.items() if v is not None}
    
    config = load_client_config(config_file=config_file, cli_args=cli_args)
    client = RemoteClient(config=config)
    
    console.print(f"[dim]Executing: {final_command}[/dim]")
    
    await client.connect()
    
    # Project ID already resolved - get project info for display
    if resolved_project_id:
        try:
            # Get project info for display
            response = await client.transport.make_request(
                method="GET",
                endpoint="/api/v1/projects"
            )
            
            projects = response.get("projects", [])
            
            # Find project by ID for display
            project_found = None
            for project in projects:
                if project["project_id"] == resolved_project_id:
                    project_found = project
                    break
            
            if project_found:
                console.print(f"[dim]Project: {project_found['name']} ({resolved_project_id[:8]}...)[/dim]")
            else:
                console.print(f"[dim]Project: {resolved_project_id[:8]}...[/dim]")
                
        except Exception as e:
            console.print(f"[dim]Project: {resolved_project_id[:8]}...[/dim]")
    
    # Create request data
    request_data = {
        "command": main_command,
        "args": args,
        "timeout": timeout,
    }
    
    if resolved_project_id:
        request_data["project_id"] = resolved_project_id
    
    # Show progress while executing
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
        transient=True,
    ) as progress:
        
        task = progress.add_task("Executing command...", total=None)
        
        start_time = time.time()
        
        try:
            # Make the request
            response = await client.transport.make_request(
                method="POST",
                endpoint="/api/v1/execute",
                data=request_data
            )
            
            execution_time = time.time() - start_time
            
            progress.update(task, description="Processing response...")
            
            # Show session resume info if available (one-shot mode)
            if response.get("session_resumed"):
                _display_session_resume_info_oneshot(console, response.get("session_stats", {}))
            
            # Simulate progressive display of output
            if "result" in response:
                result = response["result"]
                await _display_output_progressively(console, result, execution_time)
            elif "stdout" in response:
                # Direct response format
                await _display_output_progressively(console, response, execution_time)
            else:
                console.print(f"[yellow]Unexpected response format[/yellow]")
                if verbose:
                    console.print(json.dumps(response, indent=2))
        
        except Exception as e:
            progress.update(task, description="Command failed")
            console.print(f"[red]Execution failed: {e}[/red]")
            raise typer.Exit(1)
    
    await client.disconnect()


def _display_session_resume_info_oneshot(console: Console, session_stats: dict) -> None:
    """Display session resume information for one-shot execution."""
    attachments_count = session_stats.get("attachments_count", 1)
    conversation_messages = session_stats.get("conversation_messages", 0)
    last_activity = session_stats.get("last_activity")
    
    if attachments_count > 1:
        console.print(f"[green]Resumed session (attachment #{attachments_count})[/green]")
        if conversation_messages > 0:
            console.print(f"[dim]{conversation_messages} messages in conversation history[/dim]")
        if last_activity:
            try:
                from datetime import datetime
                activity_time = datetime.fromisoformat(last_activity.replace('Z', '+00:00'))
                console.print(f"[dim]Last activity: {activity_time.strftime('%Y-%m-%d %H:%M:%S UTC')}[/dim]")
            except:
                pass


async def _display_output_progressively(console: Console, result: dict, execution_time: float) -> None:
    """Display command output progressively to simulate streaming."""
    import time
    from rich.text import Text
    from rich.syntax import Syntax
    
    # Extract output
    stdout = result.get("stdout", "")
    stderr = result.get("stderr", "")
    exit_code = result.get("exit_code", 0)
    
    console.print()  # Add spacing
    
    if stdout:
        console.print("[bold blue]Output:[/bold blue]")
        
        # Split into lines for progressive display
        lines = stdout.split('\n')
        
        # Display lines progressively
        for i, line in enumerate(lines):
            if line.strip():  # Skip empty lines for cleaner display
                # Add slight delay for streaming effect
                if i > 0 and i % 5 == 0:
                    await asyncio.sleep(0.1)
                
                # Try to detect and syntax highlight code
                if line.strip().startswith(('```', 'def ', 'class ', 'import ', 'from ')):
                    try:
                        syntax = Syntax(line, "python", theme="monokai", line_numbers=False)
                        console.print(syntax)
                    except:
                        console.print(line)
                else:
                    console.print(line)
            elif i < len(lines) - 1:  # Print empty lines except the last one
                console.print()
    
    if stderr:
        console.print("\n[bold red]Errors:[/bold red]")
        console.print(f"[red]{stderr}[/red]")
    
    # Display execution info
    console.print()
    status_color = "green" if exit_code == 0 else "red"
    console.print(f"[dim]Completed in {execution_time:.2f}s with exit code [/dim][{status_color}]{exit_code}[/{status_color}]")


@app.command("create")
def create_project(
    name: str = typer.Option(None, "--name", "-n", help="Project name"),
    git_url: str = typer.Option(None, "--git", help="Git repository URL to clone (if not provided, creates new project with git init)"),
    auth_token: str = typer.Option(None, "--token", help="Authentication token"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
    non_interactive: bool = typer.Option(False, "--non-interactive", help="Run without prompts"),
) -> None:
    """Create a new project on the remote server.
    
    This command creates a new project entry on the remote server using
    the server's configured Git provider automatically.
    
    By default, all new projects are initialized as Git repositories with:
    - git init automatically run
    - Server-wide Git configuration applied (user.name, user.email) 
    - Default branch set to 'main'
    
    When --git is provided, the repository will be cloned instead. Supports various Git URL formats:
    - HTTPS: https://github.com/user/repo.git
    - SSH: git@github.com:user/repo.git  
    - GitHub shorthand: user/repo
    
    Examples:
        remote-claude-code client create --name "my-project" --git user/repo
        remote-claude-code client create --name "my-project"
    
    Interactive mode will prompt for all required information if not provided
    via command-line options.
    """
    
    async def create_project_async():
        nonlocal git_url, name  # Allow modification of function parameters
        try:
            # Load client configuration using defaults
            cli_args = {}
            if auth_token is not None:
                cli_args["auth_token"] = auth_token
            
            config = load_client_config(cli_args=cli_args)
            
            # Interactive prompts if not provided and not in non-interactive mode
            if not non_interactive:
                console = Console()
                console.print("\n[bold blue]Create New Project[/bold blue]")
                console.print("Create a new project on the remote server.\n")
                
                if not git_url:
                    use_git = typer.confirm("Clone from existing Git repository? (if no, creates new project with git init)", default=False)
                    if use_git:
                        git_url = typer.prompt("Git repository URL")
                        console.print("Supported formats: https://github.com/user/repo.git, git@github.com:user/repo.git, user/repo")
                
                if not name:
                    # If git_url is provided, suggest deriving name from repository
                    if git_url:
                        suggested_name = _extract_repo_name_from_url(git_url)
                        if suggested_name:
                            name = typer.prompt("Project name", default=suggested_name)
                        else:
                            name = typer.prompt("Project name")
                    else:
                        name = typer.prompt("Project name")
            else:
                # Validate required parameters in non-interactive mode
                if not name:
                    # If git_url provided, try to derive name from repository
                    if git_url:
                        name = _extract_repo_name_from_url(git_url)
                        if not name:
                            typer.echo("Error: Could not derive project name from Git URL. Please provide --name", err=True)
                            raise typer.Exit(1)
                    else:
                        typer.echo("Error: --name is required in non-interactive mode", err=True)
                        raise typer.Exit(1)
            
            # Prepare project data
            project_data = {
                "name": name,
            }
            
            # Add git_url to project data if provided
            if git_url:
                project_data["git_url"] = git_url
            
            # Connect and create project
            client = RemoteClient(config=config)
            await client.connect()
            
            if not non_interactive:
                if git_url:
                    console.print(f"\nCloning repository and creating project '[bold]{name}[/bold]'...")
                else:
                    console.print(f"\nCreating project '[bold]{name}[/bold]' with git init...")
            
            response = await client.transport.make_request(
                method="POST",
                endpoint="/api/v1/projects",
                data=project_data
            )
            
            await client.disconnect()
            
            if verbose:
                typer.echo(json.dumps(response, indent=2))
            else:
                console = Console()
                if git_url:
                    console.print(f"\n[bold green]✓ Repository cloned and project created successfully![/bold green]")
                    console.print(f"Repository: {git_url}")
                else:
                    console.print(f"\n[bold green]✓ Project created successfully with git init![/bold green]")
                console.print(f"Name: [bold]{response['name']}[/bold]")
                console.print(f"ID: {response['project_id']}")
                console.print(f"Path: {response['path']}")
                
                console.print(f"\nProject is ready for use in REPL mode.")
                console.print(f"Use: remote-claude-code client execute {response['name']}")
            
        except ValidationError as e:
            typer.echo(f"Validation error: {e}", err=True)
            raise typer.Exit(1)
        except Exception as e:
            typer.echo(f"Error creating project: {e}", err=True)
            raise typer.Exit(1)
    
    try:
        asyncio.run(create_project_async())
    except KeyboardInterrupt:
        typer.echo("\nOperation cancelled")
        raise typer.Exit(1)


def main() -> None:
    """Entry point for remote-claude-client CLI."""
    app()


if __name__ == "__main__":
    main()
