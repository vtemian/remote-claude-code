"""Client configuration management."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..common.constants import DEFAULT_CONNECTION_TIMEOUT, DEFAULT_HOST, DEFAULT_PORT
from ..common.exceptions import ValidationError
from .base import BaseConfig


@dataclass
class ClientConfig(BaseConfig):
    @classmethod
    def from_env(cls, prefix: str = "") -> "ClientConfig | None":
        """Load configuration from environment variables."""
        return super().from_env(prefix)  # type: ignore[return-value]

    @classmethod
    def from_file(cls, config_path: Path) -> "ClientConfig":
        """Load configuration from a file."""
        return super().from_file(config_path)  # type: ignore[return-value]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ClientConfig":
        """Create configuration from dictionary."""
        return super().from_dict(data)  # type: ignore[return-value]

    """Configuration for remote claude-code client.

    This class defines all configuration options for the client component,
    including connection settings, authentication, and behavior options.
    """

    # Server connection settings
    server_host: str = DEFAULT_HOST
    server_port: int = DEFAULT_PORT

    # Authentication settings
    auth_token: str | None = None
    auth_token_file: Path | None = None

    # Connection behavior
    connection_timeout: float = DEFAULT_CONNECTION_TIMEOUT
    read_timeout: float = 60.0
    max_retries: int = 3
    retry_delay: float = 1.0

    # Client behavior
    auto_reconnect: bool = True
    stream_output: bool = True
    output_buffer_size: int = 8192

    # Local settings
    working_directory: Path | None = None
    environment_file: Path | None = None

    def validate(self) -> None:
        """Validate client configuration.

        Raises:
            ValidationError: If configuration is invalid
        """
        super().validate()

        # Validate server settings
        if not self.server_host:
            raise ValidationError("Server host cannot be empty")

        if not (1 <= self.server_port <= 65535):
            raise ValidationError(f"Invalid server port: {self.server_port}")

        # Validate timeouts
        if self.connection_timeout <= 0:
            raise ValidationError("Connection timeout must be positive")

        if self.read_timeout <= 0:
            raise ValidationError("Read timeout must be positive")

        # Validate retry settings
        if self.max_retries < 0:
            raise ValidationError("Max retries cannot be negative")

        if self.retry_delay < 0:
            raise ValidationError("Retry delay cannot be negative")

        # Validate auth token file if specified
        if self.auth_token_file and not self.auth_token_file.exists():
            raise ValidationError(f"Auth token file not found: {self.auth_token_file}")

        # Validate working directory if specified
        if self.working_directory and not self.working_directory.exists():
            raise ValidationError(
                f"Working directory not found: {self.working_directory}"
            )

        # Validate environment file if specified
        if self.environment_file and not self.environment_file.exists():
            raise ValidationError(
                f"Environment file not found: {self.environment_file}"
            )

    def get_server_url(self) -> str:
        """Get the full server URL.

        Returns:
            Complete server URL with HTTP protocol, host, and port
        """
        return f"http://{self.server_host}:{self.server_port}"

    def load_auth_token(self) -> str | None:
        """Load authentication token from file if specified.

        Returns:
            Authentication token or None if not configured
        """
        if self.auth_token:
            return self.auth_token

        if self.auth_token_file and self.auth_token_file.exists():
            return self.auth_token_file.read_text().strip()

        return None


def load_client_config(
    config_file: Path | None = None,
    env_prefix: str = "REMOTE_CLAUDE_CLIENT_",
    cli_args: dict[str, Any] | None = None,
    search_paths: list[Path] | None = None,
) -> ClientConfig:
    """Load client configuration from multiple sources.

    Args:
        config_file: Path to configuration file (optional)
        env_prefix: Prefix for environment variables
        cli_args: CLI arguments dictionary (optional)
        search_paths: Custom config file search paths (optional)

    Returns:
        Loaded and validated client configuration
    """
    return ClientConfig.load_config(
        config_name="client",
        config_file=config_file,
        env_prefix=env_prefix,
        cli_args=cli_args,
        search_paths=search_paths,
    )
