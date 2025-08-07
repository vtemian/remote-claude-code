"""Command-line interface for remote claude-code server."""

import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

try:
    import httpx
    import typer
    from rich.console import Console
    from rich.table import Table
except ImportError:
    print("typer, httpx and rich are required but not installed. Run: uv add typer httpx rich", file=sys.stderr)
    sys.exit(1)

from ..common.constants import DEFAULT_HOST, DEFAULT_PORT
from ..common.exceptions import RemoteClaudeError, ValidationError
from ..common.logging import configure_logging_from_config, get_logger
from ..common.utils import check_claude_authentication_sync, get_claude_auth_setup_instructions
from ..config.server import ServerConfig, load_server_config
from ..server.core import RemoteServer

app = typer.Typer(
    name="remote-claude-server",
    help="Run remote claude-code execution server",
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


def _normalize_git_url(git_url: str) -> str:
    """Normalize Git URL to a standard format.
    
    Args:
        git_url: Raw Git URL input
        
    Returns:
        Normalized Git URL
    """
    if not git_url:
        return git_url
    
    # Handle GitHub shorthand (user/repo -> https://github.com/user/repo.git)
    if "/" in git_url and not git_url.startswith(("http", "git@")):
        return f"https://github.com/{git_url}.git"
    
    # Ensure HTTPS URLs end with .git
    if git_url.startswith("https://") and not git_url.endswith(".git"):
        return f"{git_url}.git"
    
    return git_url


def validate_port(port: str) -> bool:
    """Validate port number is within valid range."""
    try:
        port_num = int(port)
        return 1 <= port_num <= 65535
    except ValueError:
        return False


def validate_api_key(api_key: str) -> bool:
    """Validate Claude API key format."""
    if not api_key:
        return False
    # Basic validation - API keys should be non-empty and reasonable length
    # Anthropic API keys typically start with "sk-ant-"
    api_key = api_key.strip()
    return len(api_key) >= 20 and (api_key.startswith("sk-ant-") or api_key.startswith("sk-") or len(api_key) >= 50)


def validate_path(path: str) -> bool:
    """Validate that a path exists."""
    try:
        return Path(path).exists()
    except Exception:
        return False


def prompt_with_validation(prompt: str, default: str | None = None, validator=None, hide_input: bool = False) -> str:
    """Prompt for input with validation."""
    while True:
        if default:
            value = typer.prompt(prompt, default=default, hide_input=hide_input)
        else:
            value = typer.prompt(prompt, hide_input=hide_input)
        
        if not validator or validator(value):
            return value
        
        typer.echo("Invalid input. Please try again.", err=True)


def create_interactive_server_config() -> ServerConfig:
    """Create server configuration through interactive prompts."""
    console = Console()
    console.print("\n[bold blue]Interactive Server Configuration[/bold blue]")
    console.print("Configure your remote claude-code server settings.\n")
    
    # Network settings
    console.print("[bold]Network Settings[/bold]")
    host = typer.prompt("Interface to bind to (0.0.0.0 for all interfaces)", default=DEFAULT_HOST)
    
    port = int(prompt_with_validation(
        "Port to listen on",
        default=str(DEFAULT_PORT),
        validator=validate_port
    ))
    
    # Authentication settings
    console.print("\n[bold]Authentication Settings[/bold]")
    require_auth = typer.confirm("Enable server authentication?", default=False)
    
    auth_tokens_file = None
    if require_auth:
        console.print("Authentication requires a tokens file.")
        auth_tokens_file = Path(typer.prompt(
            "Path to authentication tokens file",
            default=str(Path.home() / ".config" / "remote-claude-code" / "tokens.txt")
        ))
        
        if not auth_tokens_file.exists():
            console.print(f"[yellow]Warning: Tokens file does not exist: {auth_tokens_file}[/yellow]")
            console.print("You will need to create this file with authentication tokens.")
    
    # Claude API settings
    console.print("\n[bold]Claude API Configuration[/bold]")
    
    # Check if API key exists in environment
    import os
    existing_api_key = os.environ.get("ANTHROPIC_API_KEY")
    if existing_api_key:
        use_existing_key = typer.confirm(
            f"Use existing API key from environment (ends with ...{existing_api_key[-4:]})?", 
            default=True
        )
        claude_api_key = existing_api_key if use_existing_key else None
    else:
        claude_api_key = None
    
    if not claude_api_key:
        console.print("Claude API key is required for server operation.")
        console.print("You can also set the ANTHROPIC_API_KEY environment variable.")
        
        skip_api_key = typer.confirm("Skip API key configuration for now?", default=False)
        if not skip_api_key:
            claude_api_key = prompt_with_validation(
                "Claude API key",
                validator=validate_api_key,
                hide_input=True
            )
    
    claude_require_auth = typer.confirm("Require Claude authentication on startup?", default=True)
    
    # Project management settings
    console.print("\n[bold]Project Management Settings[/bold]")
    enable_project_management = typer.confirm("Enable project management features?", default=True)
    
    project_search_paths = None
    if enable_project_management:
        add_custom_paths = typer.confirm("Add custom project search paths?", default=False)
        if add_custom_paths:
            console.print("Enter project search paths (one per line, empty line to finish):")
            custom_paths = []
            while True:
                path = typer.prompt("Project search path (or press Enter to finish)", default="")
                if not path:
                    break
                custom_paths.append(path)
            if custom_paths:
                project_search_paths = custom_paths
    
    # Execution limits
    console.print("\n[bold]Execution Limits[/bold]")
    max_concurrent = int(typer.prompt("Max concurrent executions", default=5))
    default_timeout = float(typer.prompt("Default command timeout (seconds)", default=300.0))
    max_timeout = float(typer.prompt("Maximum command timeout (seconds)", default=1800.0))
    
    # Create configuration
    config = ServerConfig(
        host=host,
        port=port,
        require_authentication=require_auth,
        auth_tokens_file=auth_tokens_file,
        claude_api_key=claude_api_key,
        claude_require_auth=claude_require_auth,
        enable_project_management=enable_project_management,
        project_search_paths=project_search_paths,
        max_concurrent_executions=max_concurrent,
        default_command_timeout=default_timeout,
        max_command_timeout=max_timeout,
    )
    
    return config


def display_server_config_summary(config: ServerConfig) -> None:
    """Display server configuration summary."""
    console = Console()
    console.print("\n[bold green]Server Configuration Summary[/bold green]")
    console.print(f"Server: {config.host}:{config.port}")
    console.print(f"Authentication: {'Enabled' if config.require_authentication else 'Disabled'}")
    if config.auth_tokens_file:
        console.print(f"Tokens file: {config.auth_tokens_file}")
    
    console.print(f"Claude API: {'Configured' if config.claude_api_key else 'Not configured'}")
    console.print(f"Claude auth required: {config.claude_require_auth}")
    console.print(f"Project management: {'Enabled' if config.enable_project_management else 'Disabled'}")
    
    if config.project_search_paths:
        console.print("Project search paths:")
        for path in config.project_search_paths:
            console.print(f"  - {path}")
    
    console.print(f"Max concurrent executions: {config.max_concurrent_executions}")
    console.print(f"Default timeout: {config.default_command_timeout}s")
    console.print(f"Max timeout: {config.max_command_timeout}s")
    console.print()


def server_config_init(config_file: Path | None) -> None:
    """Initialize server configuration with interactive prompts."""
    if not config_file:
        config_file = Path.home() / ".config" / "remote-claude-code" / "server.toml"
    
    # Create directory if it doesn't exist
    config_file.parent.mkdir(parents=True, exist_ok=True)
    
    # Check if config file exists and prompt for overwrite
    if config_file.exists():
        typer.echo(f"Configuration file already exists: {config_file}")
        if not typer.confirm("Overwrite existing configuration?"):
            raise typer.Exit(0)
    
    # Create configuration interactively
    config = create_interactive_server_config()
    
    # Display summary and confirm
    display_server_config_summary(config)
    if not typer.confirm("Save this configuration?", default=True):
        typer.echo("Configuration not saved.")
        raise typer.Exit(0)
    
    # Save configuration
    config.save_to_file(config_file)
    
    typer.echo(f"Configuration saved to: {config_file}")
    
    # Additional setup instructions
    console = Console()
    console.print("\n[bold yellow]Important Setup Notes:[/bold yellow]")
    
    if config.require_authentication and config.auth_tokens_file:
        if not config.auth_tokens_file.exists():
            console.print(f"• Create authentication tokens file: {config.auth_tokens_file}")
            console.print("  Add one token per line in the file.")
    
    console.print("• For production use, consider:")
    console.print("  - Running behind a reverse proxy (nginx, traefik) for HTTPS")
    console.print("  - Setting up proper firewall rules")
    console.print("  - Using a dedicated service user")
    
    console.print("\n• You can edit the configuration file directly for advanced settings.")
    
    if config.claude_api_key:
        console.print("\n• Claude API key has been configured.")
        console.print("  Make sure to keep it secure and don't commit it to version control.")


@app.command()
def start(
    host: str = typer.Option(
        None, "--host", "-h", help="Interface to bind to"
    ),
    port: int = typer.Option(
        None, "--port", "-p", help="Port number to listen on"
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable verbose logging"
    ),
    config_file: Path = typer.Option(
        None, "--config", "-c", help="Path to configuration file"
    ),
    require_auth: bool = typer.Option(
        None, "--require-auth", help="Require authentication"
    ),
    auth_tokens_file: Path = typer.Option(
        None, "--auth-tokens", help="Path to authentication tokens file"
    ),
) -> None:
    """Start the remote claude-code server.

    The server listens for client connections and executes claude-code
    commands securely.

    Examples:
        remote-claude-server start
        remote-claude-server start --host 0.0.0.0 --port 8080
    """
    try:
        # Load configuration from multiple sources
        cli_args = {
            "host": host,
            "port": port,
            "require_authentication": require_auth,
            "auth_tokens_file": auth_tokens_file,
        }
        # Remove None values
        cli_args = {k: v for k, v in cli_args.items() if v is not None}
        
        config = load_server_config(
            config_file=config_file,
            cli_args=cli_args
        )
        
        # Configure logging
        logger = configure_logging_from_config(config)
        if verbose:
            logger.info("Starting server with configuration", config=config.to_dict())
        
        # Initialize server with configuration
        server = RemoteServer(config=config)

        # Start server
        bind_addr = config.get_bind_address()
        typer.echo(f"Starting server on {bind_addr[0]}:{bind_addr[1]}")
        if config.require_authentication:
            typer.echo("Authentication required")
        typer.echo("Note: For HTTPS, use a reverse proxy (nginx, traefik, etc.)")
        
        logger.info("Starting server", bind_address=bind_addr)

        # Run the server
        server.run()

    except RemoteClaudeError as e:
        if 'logger' in locals():
            logger.error("Server error occurred", error=e.message, details=e.details)
        typer.echo(f"Server error: {e.message}", err=True)
        if verbose and e.details:
            typer.echo(f"Details: {e.details}", err=True)
        raise typer.Exit(1)
    except ValidationError as e:
        if 'logger' in locals():
            logger.error("Configuration validation error", error=str(e))
        typer.echo(f"Configuration error: {e}", err=True)
        raise typer.Exit(1)
    except KeyboardInterrupt:
        if 'logger' in locals():
            logger.info("Server stopped by user")
        typer.echo("\nServer stopped by user")
    except Exception as e:
        if 'logger' in locals():
            logger.exception("Unexpected error occurred", error=str(e))
        typer.echo(f"Unexpected error: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def status(
    host: str = typer.Option(
        None, "--host", "-h", help="Server hostname or IP address"
    ),
    port: int = typer.Option(None, "--port", "-p", help="Server port number"),
    config_file: Path = typer.Option(
        None, "--config", "-c", help="Path to configuration file"
    ),
) -> None:
    """Check status of remote claude-code server."""
    try:
        # Load configuration to determine connection parameters
        cli_args = {
            "host": host,
            "port": port,
        }
        # Remove None values
        cli_args = {k: v for k, v in cli_args.items() if v is not None}
        
        config = load_server_config(
            config_file=config_file,
            cli_args=cli_args
        )
        
        url = f"http://{config.host}:{config.port}/health"
        
        # Configure client
        client_kwargs = {"timeout": 5}
        
        with httpx.Client(**client_kwargs) as client:
            response = client.get(url)
            if response.status_code == 200:
                typer.echo(f"✓ Server at {config.host}:{config.port} is running")
                data = response.json()
                typer.echo(f"  Status: {data.get('status', 'unknown')}")
                typer.echo(f"  Version: {data.get('version', 'unknown')}")
            else:
                typer.echo(f"✗ Server returned status {response.status_code}")
                
    except ValidationError as e:
        typer.echo(f"Configuration error: {e}", err=True)
        raise typer.Exit(1)
    except Exception as e:
        typer.echo(f"✗ Server at {config.host if 'config' in locals() else host}:{config.port if 'config' in locals() else port} is not accessible: {e}", err=True)
        raise typer.Exit(1)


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
    """Manage server configuration.
    
    Use --init for interactive configuration setup with prompts for
    network settings, authentication, Claude API key, and project management.
    """
    try:
        if init:
            server_config_init(config_file)
        
        elif show:
            # Load and show current configuration
            config = load_server_config(config_file=config_file)
            
            typer.echo("Current server configuration:")
            config_dict = config.to_dict()
            for key, value in config_dict.items():
                # Hide sensitive information
                if any(word in key.lower() for word in ["token", "key", "secret"]) and value:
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


@app.command("config-git")
def config_git(
    token: str = typer.Option(None, "--token", "-t", help="Git personal access token", hide_input=True),
    username: str = typer.Option(None, "--username", "-u", help="Git username"),
    email: str = typer.Option(None, "--email", "-e", help="Git email address"),
    provider: str = typer.Option(None, "--provider", help="Git provider (github, gitlab, bitbucket, custom)"),
    show: bool = typer.Option(False, "--show", help="Show current Git configuration"),
    config_file: Path = typer.Option(None, "--config", "-c", help="Configuration file path"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
) -> None:
    """Configure Git settings for the server."""
    try:
        config = load_server_config(config_file=config_file)
        
        if show:
            # Show current Git configuration
            console = Console()
            console.print("\n[bold blue]Server Git Configuration[/bold blue]")
            if config.has_git_config():
                git_config = config.get_git_config()
                console.print(f"Provider: {git_config.get('provider', 'Not set')}")
                console.print(f"Username: {git_config.get('username', 'Not set')}")
                console.print(f"Email: {git_config.get('email', 'Not set')}")
                console.print(f"Token configured: {'Yes' if git_config.get('token') else 'No'}")
            else:
                console.print("No Git configuration found.")
                console.print("Use 'remote-claude-server config-git --username <user> --token <token>' to configure.")
            return
        
        # Update configuration if parameters provided
        updated = False
        if provider:
            valid_providers = ["github", "gitlab", "bitbucket", "custom"]
            if provider not in valid_providers:
                typer.echo(f"Invalid provider. Must be one of: {', '.join(valid_providers)}", err=True)
                raise typer.Exit(1)
            config.git_provider = provider
            updated = True
            
        if username:
            config.git_username = username
            updated = True
            
        if email:
            config.git_email = email
            updated = True
            
        if token:
            from ..common.security import encrypt_token
            config.git_token = encrypt_token(token)
            updated = True
        
        if updated:
            typer.echo("✅ Git configuration updated successfully!")
            if verbose:
                typer.echo(f"Provider: {config.git_provider}")
                typer.echo(f"Username: {config.git_username}")
                typer.echo(f"Email: {config.git_email or 'Not set'}")
                typer.echo(f"Token configured: {'Yes' if config.git_token else 'No'}")
        else:
            typer.echo("No configuration changes specified.")
            typer.echo("Use --show to display current configuration or provide --username/--token to configure.")
    
    except Exception as e:
        typer.echo(f"Error configuring git: {e}", err=True)
        raise typer.Exit(1)


@app.command()
def check_auth(
    api_key: str = typer.Option(
        None, "--api-key", help="API key to test (optional, uses environment if not provided)"
    ),
    config_file: Path = typer.Option(
        None, "--config", "-c", help="Path to configuration file"
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable verbose output"
    ),
) -> None:
    """Check Claude CLI authentication status.
    
    This command tests whether Claude CLI is properly authenticated
    and can execute commands successfully.
    """
    try:
        # Load configuration to get API key if not provided via CLI
        if not api_key:
            config = load_server_config(config_file=config_file)
            api_key = config.claude_api_key
        
        typer.echo("Checking Claude CLI authentication...")
        
        # Perform authentication check
        is_authenticated, message = check_claude_authentication_sync(api_key)
        
        if is_authenticated:
            typer.echo(f"✓ {message}")
            if verbose:
                typer.echo("Claude CLI is properly configured and authenticated.")
        else:
            typer.echo(f"✗ {message}", err=True)
            if verbose:
                typer.echo("\nSetup Instructions:")
                typer.echo(get_claude_auth_setup_instructions())
            raise typer.Exit(1)
            
    except Exception as e:
        typer.echo(f"Error checking authentication: {e}", err=True)
        if verbose:
            typer.echo("\nSetup Instructions:")
            typer.echo(get_claude_auth_setup_instructions())
        raise typer.Exit(1)


@app.command()
def test_server_auth(
    host: str = typer.Option(
        None, "--host", "-h", help="Server hostname or IP address"
    ),
    port: int = typer.Option(None, "--port", "-p", help="Server port number"),
    config_file: Path = typer.Option(
        None, "--config", "-c", help="Path to configuration file"
    ),
) -> None:
    """Check Claude authentication status on remote server.
    
    This command queries the remote server to check its Claude authentication status.
    """
    try:
        # Load configuration to determine connection parameters
        cli_args = {
            "host": host,
            "port": port,
        }
        # Remove None values
        cli_args = {k: v for k, v in cli_args.items() if v is not None}
        
        config = load_server_config(
            config_file=config_file,
            cli_args=cli_args
        )
        
        protocol = "http"
        url = f"{protocol}://{config.host}:{config.port}/health"
        
        # Configure client for TLS if needed
        client_kwargs = {"timeout": 10}
        
        typer.echo(f"Checking server Claude authentication at {config.host}:{config.port}...")
        
        with httpx.Client(**client_kwargs) as client:
            response = client.get(url)
            if response.status_code == 200:
                data = response.json()
                claude_auth = data.get('claude_authentication', {})
                
                if claude_auth.get('authenticated'):
                    typer.echo(f"✓ Server Claude authentication: {claude_auth.get('message', 'OK')}")
                else:
                    typer.echo(f"✗ Server Claude authentication: {claude_auth.get('message', 'Failed')}", err=True)
                    typer.echo("\nThe server needs Claude authentication setup.")
                    raise typer.Exit(1)
            else:
                typer.echo(f"✗ Server returned status {response.status_code}", err=True)
                raise typer.Exit(1)
                
    except ValidationError as e:
        typer.echo(f"Configuration error: {e}", err=True)
        raise typer.Exit(1)
    except Exception as e:
        typer.echo(f"✗ Failed to check server authentication: {e}", err=True)
        raise typer.Exit(1)


# Create project subcommand group for server management
project_app = typer.Typer(
    name="projects",
    help="Manage projects on the server with essential commands: list, create, info, stats",
    add_completion=False,
)

app.add_typer(project_app, name="projects")


@project_app.command("list")
def list_projects_cmd(
    host: str = typer.Option(None, "--host", "-h", help="Server hostname"),
    port: int = typer.Option(None, "--port", "-p", help="Server port"),
    config_file: Path = typer.Option(None, "--config", "-c", help="Configuration file path"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
) -> None:
    """List all projects managed by the server."""
    
    try:
        cli_args = {k: v for k, v in {
            "host": host,
            "port": port,
        }.items() if v is not None}
        
        config = load_server_config(config_file=config_file, cli_args=cli_args)
        
        protocol = "http"
        url = f"{protocol}://{config.host}:{config.port}/api/v1/projects"
        
        client_kwargs = {"timeout": 10}
        
        with httpx.Client(**client_kwargs) as client:
            response = client.get(url)
            
            if response.status_code == 200:
                data = response.json()
                
                if verbose:
                    typer.echo(json.dumps(data, indent=2))
                    return
                
                projects = data.get("projects", [])
                current_project_id = data.get("current_project_id")
                
                if not projects:
                    typer.echo("No projects found.")
                    return
                
                console = Console()
                table = Table(title="Server Projects")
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
            else:
                typer.echo(f"Error: Server returned status {response.status_code}", err=True)
                raise typer.Exit(1)
                
    except Exception as e:
        typer.echo(f"Error listing projects: {e}", err=True)
        raise typer.Exit(1)




@project_app.command("info")
def project_info_cmd(
    project_id: str = typer.Argument(..., help="Project ID to get info for"),
    host: str = typer.Option(None, "--host", "-h", help="Server hostname"),
    port: int = typer.Option(None, "--port", "-p", help="Server port"),
    config_file: Path = typer.Option(None, "--config", "-c", help="Configuration file path"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
) -> None:
    """Get detailed information about a project."""
    
    try:
        cli_args = {k: v for k, v in {
            "host": host,
            "port": port,
        }.items() if v is not None}
        
        config = load_server_config(config_file=config_file, cli_args=cli_args)
        
        protocol = "http"
        url = f"{protocol}://{config.host}:{config.port}/api/v1/projects/{project_id}"
        
        client_kwargs = {"timeout": 10}
        
        with httpx.Client(**client_kwargs) as client:
            response = client.get(url)
            
            if response.status_code == 200:
                data = response.json()
                
                if verbose:
                    typer.echo(json.dumps(data, indent=2))
                else:
                    console = Console()
                    console.print(f"Project: [bold]{data['name']}[/bold]")
                    console.print(f"ID: {data['project_id']}")
                    console.print(f"Path: {data['path']}")
                    
                    if data.get('metadata'):
                        console.print("\nMetadata:")
                        for key, value in data['metadata'].items():
                            console.print(f"  {key}: {value}")
            elif response.status_code == 404:
                typer.echo(f"Project not found: {project_id}", err=True)
                raise typer.Exit(1)
            else:
                typer.echo(f"Error: Server returned status {response.status_code}", err=True)
                raise typer.Exit(1)
                
    except Exception as e:
        typer.echo(f"Error getting project info: {e}", err=True)
        raise typer.Exit(1)




@project_app.command("stats")
def project_stats_cmd(
    host: str = typer.Option(None, "--host", "-h", help="Server hostname"),
    port: int = typer.Option(None, "--port", "-p", help="Server port"),
    config_file: Path = typer.Option(None, "--config", "-c", help="Configuration file path"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
) -> None:
    """Get project statistics from the server."""
    
    try:
        cli_args = {k: v for k, v in {
            "host": host,
            "port": port,
        }.items() if v is not None}
        
        config = load_server_config(config_file=config_file, cli_args=cli_args)
        
        protocol = "http"
        url = f"{protocol}://{config.host}:{config.port}/api/v1/projects/stats"
        
        client_kwargs = {"timeout": 10}
        
        with httpx.Client(**client_kwargs) as client:
            response = client.get(url)
            
            if response.status_code == 200:
                data = response.json()
                
                if verbose:
                    typer.echo(json.dumps(data, indent=2))
                else:
                    console = Console()
                    console.print("Project Statistics")
                    console.print(f"Total projects: {data.get('total_projects', 0)}")
                    console.print(f"Active projects: {data.get('active_projects', 0)}")
                    
                    current_id = data.get('current_project_id')
                    if current_id:
                        console.print(f"Current project: {current_id}")
                    else:
                        console.print("No current project set")
                    
                    projects_by_type = data.get('projects_by_type', {})
            else:
                typer.echo(f"Error: Server returned status {response.status_code}", err=True)
                raise typer.Exit(1)
                
    except Exception as e:
        typer.echo(f"Error getting project stats: {e}", err=True)
        raise typer.Exit(1)


@project_app.command("create")
def create_project_cmd(
    name: str = typer.Option(None, "--name", "-n", help="Project name"),
    git_url: str = typer.Option(None, "--git", help="Git repository URL to clone (if not provided, creates new project with git init)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable verbose output"),
    non_interactive: bool = typer.Option(False, "--non-interactive", help="Run without prompts"),
) -> None:
    """Create a new project locally on the server.
    
    This command creates a new project directly using the server's ProjectManager.
    
    By default, all new projects are initialized as Git repositories with:
    - git init automatically run  
    - Server-wide Git configuration applied (user.name, user.email)
    - Default branch set to 'main'
    
    When --git is provided, the repository will be cloned instead into the current directory
    and the project will be created from the cloned repository.
    
    Supports various Git URL formats:
    - HTTPS: https://github.com/user/repo.git
    - SSH: git@github.com:user/repo.git  
    - GitHub shorthand: user/repo
    
    Examples:
        remote-claude-code server projects create --name "my-project" --git user/repo
        remote-claude-code server projects create --name "my-project"
    
    Interactive mode will prompt for all required information if not provided
    via command-line options.
    """
    
    try:
        # Load server configuration using defaults
        config = load_server_config()
        
        # Import required modules
        from ..server.projects import ProjectManager
        
        # Initialize project manager
        project_manager = ProjectManager(config)
        
        # Interactive prompts if not provided and not in non-interactive mode
        if not non_interactive:
            console = Console()
            console.print("\n[bold blue]Create New Project[/bold blue]")
            console.print("Create a new project locally on the server.\n")
            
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
        
        # Determine project path
        import os
        if git_url:
            # Normalize the Git URL
            normalized_git_url = _normalize_git_url(git_url)
            # Project path will be current directory + repo name
            repo_name = _extract_repo_name_from_url(git_url)
            project_path = Path(os.getcwd()) / repo_name
        else:
            # Use current working directory as project path
            project_path = Path(os.getcwd())
        
        # Create the project using async function
        async def create_project_async():
            try:
                if git_url:
                    # Clone the repository first
                    if not non_interactive:
                        console.print(f"\nCloning repository '[bold]{normalized_git_url}[/bold]'...")
                    
                    clone_result = await project_manager.git_clone(
                        repository_url=normalized_git_url,
                        project_name=name,
                        destination_path=str(project_path.resolve())
                    )
                    
                    if clone_result.exit_code != 0:
                        typer.echo(f"Git clone failed: {clone_result.error_message or clone_result.stderr}", err=True)
                        raise typer.Exit(1)
                    
                    # Project was created by git_clone, get it
                    project = await project_manager.get_project_by_path(str(project_path.resolve()))
                    if not project:
                        typer.echo("Error: Project was not created after successful clone", err=True)
                        raise typer.Exit(1)
                    
                    if not non_interactive:
                        console.print(f"✓ Repository cloned successfully")
                        
                else:
                    # Regular project creation without git clone but with git init
                    if not non_interactive:
                        console.print(f"\nCreating project '[bold]{name}[/bold]' with git init in current directory '[dim]{project_path}[/dim]'...")
                    
                    project = await project_manager.create_project(
                        name=name,
                        path=str(project_path.resolve()),
                        init_git=True  # Always initialize git for new projects
                    )
                
                if verbose:
                    from ..common.models import serialize_dataclass
                    typer.echo(json.dumps(serialize_dataclass(project), indent=2))
                else:
                    console = Console()
                    if git_url:
                        console.print(f"\n[bold green]✓ Repository cloned and project created successfully![/bold green]")
                        console.print(f"Repository: {normalized_git_url}")
                    else:
                        console.print(f"\n[bold green]✓ Project created successfully with git init![/bold green]")
                    console.print(f"Name: [bold]{project.name}[/bold]")
                    console.print(f"ID: {project.project_id}")
                    console.print(f"Path: {project.path}")
                    
                    console.print(f"\nProject is now available for use.")
                    console.print(f"To switch to this project via API, use:")
                    console.print(f"  POST /api/v1/projects/{project.project_id}/switch")
                
            except ValidationError as e:
                typer.echo(f"Validation error: {e}", err=True)
                raise typer.Exit(1)
            except Exception as e:
                typer.echo(f"Error creating project: {e}", err=True)
                raise typer.Exit(1)
        
        # Run the async function
        asyncio.run(create_project_async())
        
    except KeyboardInterrupt:
        typer.echo("\nOperation cancelled")
        raise typer.Exit(1)
    except ValidationError as e:
        typer.echo(f"Configuration error: {e}", err=True)
        raise typer.Exit(1)
    except Exception as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(1)


# Git subcommands removed - use regular command execution system for git operations


















def main() -> None:
    """Entry point for remote-claude-server CLI."""
    app()


if __name__ == "__main__":
    main()
