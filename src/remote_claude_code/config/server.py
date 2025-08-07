"""Server configuration management."""

import fnmatch
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..common.constants import (
    CLAUDE_DEFAULT_OUTPUT_FORMAT,
    CLAUDE_DEFAULT_TIMEOUT,
    CLAUDE_MAX_TURNS,
    DEFAULT_COMMAND_TIMEOUT,
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAX_CONCURRENT_EXECUTIONS,
    SESSION_TIMEOUT,
)
from ..common.exceptions import ValidationError
from .base import BaseConfig


@dataclass
class ServerConfig(BaseConfig):
    @classmethod
    def from_env(cls, prefix: str = "") -> "ServerConfig":
        """Load configuration from environment variables."""
        return super().from_env(prefix)  # type: ignore[return-value]

    @classmethod
    def from_file(cls, config_path: Path) -> "ServerConfig":
        """Load configuration from a file."""
        return super().from_file(config_path)  # type: ignore[return-value]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ServerConfig":
        """Create configuration from dictionary."""
        return super().from_dict(data)  # type: ignore[return-value]

    """Configuration for remote claude-code server.

    This class defines all configuration options for the server component,
    including network settings, security policies, and execution constraints.
    """

    # Network settings
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT

    # Authentication settings
    require_authentication: bool = False
    auth_tokens_file: Path | None = None
    token_expiry_time: int = 3600  # 1 hour
    max_auth_attempts: int = 3
    auth_lockout_time: int = 300  # 5 minutes

    # Execution limits
    max_concurrent_executions: int = MAX_CONCURRENT_EXECUTIONS
    default_command_timeout: float = DEFAULT_COMMAND_TIMEOUT
    max_command_timeout: float = 1800.0  # 30 minutes
    max_memory_mb: int = 512
    max_cpu_percent: int = 50

    # File system constraints
    allowed_working_dirs: list[str] | None = None
    forbidden_commands: list[str] | None = None
    max_output_size_mb: int = 10

    # Session management
    session_timeout: float = SESSION_TIMEOUT
    max_sessions_per_client: int = 5
    session_cleanup_interval: float = 300.0

    # Security settings
    enable_sandboxing: bool = True
    sandbox_user: str | None = None
    sandbox_group: str | None = None
    
    # Claude CLI specific settings
    claude_default_output_format: str = CLAUDE_DEFAULT_OUTPUT_FORMAT
    claude_default_timeout: float = CLAUDE_DEFAULT_TIMEOUT
    claude_max_turns: int = CLAUDE_MAX_TURNS
    claude_enable_verbose: bool = False
    claude_auto_add_programmatic_flag: bool = True
    
    # Claude authentication settings
    claude_api_key: str | None = None
    claude_check_auth_on_startup: bool = True
    claude_require_auth: bool = False
    
    # Project management settings
    enable_project_management: bool = True
    project_search_paths: list[str] | None = None
    project_auto_discovery: bool = True
    project_discovery_depth: int = 3  # Max directory depth for project discovery
    project_cache_timeout: float = 600.0  # 10 minutes
    project_require_indicators: bool = True  # Require project indicators for discovery
    project_exclude_system_dirs: bool = True  # Exclude system directories
    project_minimum_depth: int = 2  # Minimum directory depth to be considered a project
    
    # Git configuration settings
    git_provider: str = "github"
    git_username: str | None = None
    git_email: str | None = None
    git_token: str | None = None  # Will be encrypted at rest

    def __post_init__(self) -> None:
        """Initialize default values that require computation."""
        import os
        
        if self.allowed_working_dirs is None:
            self.allowed_working_dirs = [
                "/tmp/*",
                "/tmp",
                "/tmp/projects/*", 
                "/tmp/projects",
                "/home/*",
                "/home",
                "/home/*/projects/*",
                "/opt/projects/*",
                "/opt/projects",
                "/workspace/*",
                "/workspace",
                "/Users/*",  # macOS
                "/Users",  # macOS
                "/Users/*/projects/*",  # macOS projects
                os.getcwd() + "/*" if os.getcwd() else "/tmp/*",  # Current working directory
                os.getcwd() if os.getcwd() else "/tmp",  # Current working directory
            ]

        if self.forbidden_commands is None:
            self.forbidden_commands = [
                "rm",
                "rmdir",
                "dd",
                "mkfs",
                "fdisk",
                "sudo",
                "su",
                "passwd",
                "chown",
                "chmod",
                "mount",
                "umount",
                "systemctl",
                "service",
            ]
        
        # Load Claude API key from environment if not set
        if not self.claude_api_key:
            self.claude_api_key = os.environ.get("ANTHROPIC_API_KEY")
        
        # Load Git configuration from environment if not set
        if not self.git_token:
            self.git_token = os.environ.get("REMOTE_CLAUDE_SERVER_GIT_TOKEN")
        if not self.git_username:
            self.git_username = os.environ.get("REMOTE_CLAUDE_SERVER_GIT_USERNAME")
        if not self.git_email:
            self.git_email = os.environ.get("REMOTE_CLAUDE_SERVER_GIT_EMAIL")
        
        # Set default project search paths if not specified
        if self.project_search_paths is None:
            # More selective default paths that avoid system directories
            preferred_paths = [
                "/tmp/projects",
                "/workspace", 
                "/opt/projects",
                "/home/projects",
                "/Users/" + os.environ.get("USER", "user") + "/projects" if os.environ.get("USER") else None,
                "/Users/" + os.environ.get("USER", "user") + "/Documents" if os.environ.get("USER") else None,
                "/Users/" + os.environ.get("USER", "user") + "/Desktop" if os.environ.get("USER") else None,
                os.getcwd() if os.getcwd() not in ["/", "/app", "/usr", "/var", "/etc"] else None,
            ]
            
            # Filter out None values and ensure paths are safe
            self.project_search_paths = [
                path for path in preferred_paths 
                if path and not self._is_system_path(path)
            ]
            
            # Fallback to /tmp/projects if no safe paths found
            if not self.project_search_paths:
                self.project_search_paths = ["/tmp/projects"]

    def validate(self) -> None:
        """Validate server configuration.

        Raises:
            ValidationError: If configuration is invalid
        """
        super().validate()

        # Validate network settings
        if not self.host:
            raise ValidationError("Server host cannot be empty")

        if not (1 <= self.port <= 65535):
            raise ValidationError(f"Invalid server port: {self.port}")

        # TLS/SSL is not supported - use reverse proxy for HTTPS

        # Validate execution limits
        if self.max_concurrent_executions <= 0:
            raise ValidationError("Max concurrent executions must be positive")

        if self.default_command_timeout <= 0:
            raise ValidationError("Default command timeout must be positive")

        if self.max_command_timeout < self.default_command_timeout:
            raise ValidationError("Max timeout cannot be less than default timeout")

        if self.max_memory_mb <= 0:
            raise ValidationError("Max memory must be positive")

        if not (0 < self.max_cpu_percent <= 100):
            raise ValidationError("Max CPU percent must be between 1 and 100")

        # Validate authentication settings
        if self.require_authentication and not self.auth_tokens_file:
            raise ValidationError(
                "Auth tokens file required when authentication is enabled. "
                "Please set 'auth_tokens_file' in your configuration or create a tokens file. "
                "To disable authentication, set 'require_authentication = false' in your config."
            )

        if self.auth_tokens_file and not self.auth_tokens_file.exists():
            raise ValidationError(
                f"Auth tokens file not found: {self.auth_tokens_file}. "
                "Please create the tokens file or disable authentication by setting "
                "'require_authentication = false' in your configuration."
            )

        if self.token_expiry_time <= 0:
            raise ValidationError("Token expiry time must be positive")

        # Validate session settings
        if self.session_timeout <= 0:
            raise ValidationError("Session timeout must be positive")

        if self.max_sessions_per_client <= 0:
            raise ValidationError("Max sessions per client must be positive")

        if self.session_cleanup_interval <= 0:
            raise ValidationError("Session cleanup interval must be positive")
            
        # Validate claude CLI settings
        from ..common.constants import CLAUDE_OUTPUT_FORMATS
        if self.claude_default_output_format not in CLAUDE_OUTPUT_FORMATS:
            raise ValidationError(
                f"Invalid claude output format: {self.claude_default_output_format}. "
                f"Must be one of: {', '.join(CLAUDE_OUTPUT_FORMATS)}"
            )
            
        if self.claude_default_timeout <= 0:
            raise ValidationError("Claude default timeout must be positive")
            
        if self.claude_max_turns <= 0:
            raise ValidationError("Claude max turns must be positive")
        
        # Validate claude authentication settings
        if self.claude_require_auth and not self.claude_api_key:
            raise ValidationError(
                "Claude API key is required when claude_require_auth is enabled. "
                "Set ANTHROPIC_API_KEY environment variable or configure claude_api_key."
            )
        
        # Validate project management settings
        if self.enable_project_management:
            if self.project_discovery_depth <= 0:
                raise ValidationError("Project discovery depth must be positive")
            
            if self.project_cache_timeout <= 0:
                raise ValidationError("Project cache timeout must be positive")
            
            if self.project_minimum_depth < 0:
                raise ValidationError("Project minimum depth must be non-negative")
            
            # Validate project search paths are within allowed working directories
            if self.project_search_paths:
                for path in self.project_search_paths:
                    if not self.is_working_dir_allowed(path):
                        raise ValidationError(
                            f"Project search path not in allowed working directories: {path}"
                        )
        
        # Validate git configuration settings
        valid_git_providers = ["github", "gitlab", "bitbucket", "custom"]
        if self.git_provider not in valid_git_providers:
            raise ValidationError(
                f"Invalid git provider: {self.git_provider}. "
                f"Must be one of: {', '.join(valid_git_providers)}"
            )

    def get_bind_address(self) -> tuple[str, int]:
        """Get the address to bind the server to.

        Returns:
            Tuple of (host, port) for server binding
        """
        return (self.host, self.port)

    def is_command_allowed(self, command: str) -> bool:
        """Check if a command is allowed to be executed.

        Args:
            command: Command to check

        Returns:
            True if command is allowed, False otherwise
        """
        if not command:
            return False

        # Check against forbidden commands list
        command_name = command.split()[0] if " " in command else command
        return command_name not in (self.forbidden_commands or [])

    def is_working_dir_allowed(self, working_dir: str) -> bool:
        """Check if a working directory is allowed.

        Args:
            working_dir: Working directory path to check

        Returns:
            True if working directory is allowed, False otherwise
        """

        for pattern in self.allowed_working_dirs or []:
            if fnmatch.fnmatch(working_dir, pattern):
                return True

        return False

    def get_git_config(self) -> dict[str, str | None]:
        """Get Git configuration as dictionary.
        
        Returns:
            Dictionary with git configuration values
        """
        return {
            "provider": self.git_provider,
            "username": self.git_username,
            "email": self.git_email,
            "token": self.git_token,
        }

    def has_git_config(self) -> bool:
        """Check if Git configuration is available.
        
        Returns:
            True if username and token are configured
        """
        return bool(self.git_username and self.git_token)
    
    def _is_system_path(self, path: str) -> bool:
        """Check if a path is a system path that should be avoided."""
        system_paths = [
            "/app", "/bin", "/sbin", "/lib", "/lib64", "/usr", "/var", "/etc",
            "/dev", "/proc", "/sys", "/boot", "/media", "/mnt", "/run", "/srv",
            "/snap", "/root", "/opt/miniconda3", "/opt/conda", "/opt/homebrew",
            "/System", "/Library", "/Applications", "/Volumes",
            "/Windows", "/Program Files", "/Program Files (x86)", "/ProgramData"
        ]
        
        # Check if path starts with any system path
        for sys_path in system_paths:
            if path.startswith(sys_path + "/") or path == sys_path:
                return True
        
        # Special case for macOS /private - exclude /private/var, /private/etc but not /private/tmp
        if path.startswith("/private/var/") or path == "/private/var":
            return True
        if path.startswith("/private/etc/") or path == "/private/etc":
            return True
        
        return False


def load_server_config(
    config_file: Path | None = None,
    env_prefix: str = "REMOTE_CLAUDE_SERVER_",
    cli_args: dict[str, Any] | None = None,
    search_paths: list[Path] | None = None,
) -> ServerConfig:
    """Load server configuration from multiple sources.

    Args:
        config_file: Path to configuration file (optional)
        env_prefix: Prefix for environment variables
        cli_args: CLI arguments dictionary (optional)
        search_paths: Custom config file search paths (optional)

    Returns:
        Loaded and validated server configuration
    """
    return ServerConfig.load_config(
        config_name="server",
        config_file=config_file,
        env_prefix=env_prefix,
        cli_args=cli_args,
        search_paths=search_paths,
    )
