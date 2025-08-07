"""Base configuration functionality shared by client and server."""

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import tomli
import tomli_w

from ..common.exceptions import ValidationError


@dataclass
class BaseConfig:
    """Base configuration class with common functionality.

    This class provides shared configuration functionality including:
    - Loading from multiple sources (files, env vars, CLI args)
    - Validation of configuration values
    - Environment variable expansion
    - Configuration file discovery
    """

    config_file: Path | None = None
    log_level: str = "INFO"
    log_file: Path | None = None

    @classmethod
    def from_file(cls, config_path: Path) -> "BaseConfig":
        """Load configuration from a file.

        Supports JSON and TOML formats based on file extension.

        Args:
            config_path: Path to configuration file

        Returns:
            Configuration instance

        Raises:
            ValidationError: If file cannot be loaded or parsed
        """
        if not config_path.exists():
            raise ValidationError(f"Configuration file not found: {config_path}")

        try:
            if config_path.suffix.lower() == ".json":
                with open(config_path) as f:
                    data = json.load(f)
            elif config_path.suffix.lower() in [".toml", ".tml"]:
                with open(config_path, "rb") as f:
                    data = tomli.load(f)
            else:
                raise ValidationError(
                    f"Unsupported config file format: {config_path.suffix}"
                )

            return cls.from_dict(data)
        except (json.JSONDecodeError, tomli.TOMLDecodeError) as e:
            raise ValidationError(f"Failed to parse configuration file: {e}") from e

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BaseConfig":
        """Create configuration from dictionary.

        Args:
            data: Configuration data

        Returns:
            Configuration instance
        """
        # Filter data to only include fields that exist in the dataclass
        field_names = {f.name for f in cls.__dataclass_fields__.values()}
        filtered_data = {k: v for k, v in data.items() if k in field_names}
        
        return cls(**filtered_data)

    @classmethod
    def from_env(cls, prefix: str = "") -> "BaseConfig | None":
        """Load configuration from environment variables.

        Args:
            prefix: Prefix for environment variable names

        Returns:
            Configuration instance with values from environment, or None if no env vars found
        """
        env_data = {}

        for field_name in cls.__dataclass_fields__:
            env_name = f"{prefix}{field_name.upper()}" if prefix else field_name.upper()
            env_value = os.getenv(env_name)

            if env_value is not None:
                # Convert string values to appropriate types
                field_type = cls.__dataclass_fields__[field_name].type
                # For simplicity, try to convert and fall back to string if conversion fails
                try:
                    env_data[field_name] = cls._convert_env_value(env_value, field_type)  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    # Fall back to string value if type conversion fails
                    env_data[field_name] = env_value

        # Only return a config instance if we found environment variables
        if env_data:
            return cls.from_dict(env_data)
        else:
            return None

    @staticmethod
    def _convert_env_value(value: str, target_type: type) -> Any:
        """Convert environment variable string to target type.

        Args:
            value: String value from environment
            target_type: Target type to convert to

        Returns:
            Converted value
        """
        if target_type is bool:
            return value.lower() in ("true", "1", "yes", "on")
        elif target_type is int:
            return int(value)
        elif target_type is float:
            return float(value)
        elif target_type is Path:
            return Path(value)
        else:
            return value

    def validate(self) -> None:
        """Validate configuration values.

        Raises:
            ValidationError: If configuration is invalid
        """
        # Validate log level
        valid_log_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if self.log_level.upper() not in valid_log_levels:
            raise ValidationError(f"Invalid log level: {self.log_level}")

        # Validate log file path if specified
        if self.log_file and not self.log_file.parent.exists():
            raise ValidationError(
                f"Log file directory does not exist: {self.log_file.parent}"
            )

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary.

        Returns:
            Configuration as dictionary
        """
        result = {}
        for field_name, _field_info in self.__dataclass_fields__.items():
            value = getattr(self, field_name)
            if value is None:
                # Skip None values to avoid TOML serialization issues
                continue
            elif isinstance(value, Path):
                result[field_name] = str(value)
            else:
                result[field_name] = value
        return result

    def save_to_file(self, config_path: Path) -> None:
        """Save configuration to file.

        Args:
            config_path: Path where to save configuration
        """
        data = self.to_dict()

        if config_path.suffix.lower() == ".json":
            with open(config_path, "w") as f:
                json.dump(data, f, indent=2)
        elif config_path.suffix.lower() in [".toml", ".tml"]:
            with open(config_path, "wb") as f:
                tomli_w.dump(data, f)
        else:
            raise ValidationError(
                f"Unsupported config file format: {config_path.suffix}"
            )

    @staticmethod
    def discover_config_file(
        config_name: str, search_paths: list[Path] | None = None
    ) -> Path | None:
        """Discover configuration file in standard locations.

        Args:
            config_name: Base name for config file (without extension)
            search_paths: Custom search paths (optional)

        Returns:
            Path to discovered config file or None if not found
        """
        if search_paths is None:
            search_paths = [
                Path.cwd(),  # Current directory
                Path.home() / ".config" / "remote-claude-code",  # User config
                Path("/etc/remote-claude-code"),  # System config
            ]

        # Common config file extensions in order of preference
        extensions = [".toml", ".json", ".tml"]

        for search_path in search_paths:
            for ext in extensions:
                config_path = search_path / f"{config_name}{ext}"
                if config_path.exists() and config_path.is_file():
                    return config_path

        return None

    @classmethod
    def from_cli_args(cls, args_dict: dict[str, Any]) -> tuple["BaseConfig", set[str]] | None:
        """Create configuration from CLI arguments.

        Args:
            args_dict: Dictionary of CLI arguments

        Returns:
            Tuple of (Configuration instance, set of provided field names) or None if no args to apply
        """
        # Filter args to only include fields that exist in the dataclass
        field_names = {f.name for f in fields(cls)}
        filtered_args = {}

        for key, value in args_dict.items():
            if value is not None:
                # Convert snake_case CLI args to field names
                field_name = key.replace("-", "_")
                if field_name in field_names:
                    filtered_args[field_name] = value

        # Only return a config if there are actual CLI args to apply
        if filtered_args:
            return cls.from_dict(filtered_args), set(filtered_args.keys())
        else:
            return None

    @classmethod
    def load_config(
        cls,
        config_name: str,
        config_file: Path | None = None,
        env_prefix: str = "",
        cli_args: dict[str, Any] | None = None,
        search_paths: list[Path] | None = None,
    ) -> "BaseConfig":
        """Load configuration from multiple sources with proper precedence.

        Precedence order (highest to lowest):
        1. CLI arguments
        2. Environment variables  
        3. Configuration file
        4. Defaults

        Args:
            config_name: Base name for config file discovery
            config_file: Explicit config file path (optional)
            env_prefix: Prefix for environment variables
            cli_args: CLI arguments dictionary (optional)
            search_paths: Custom config file search paths (optional)

        Returns:
            Loaded and validated configuration
        """
        # Start with defaults
        config = cls()

        # Try to find config file if not explicitly provided
        if not config_file:
            config_file = cls.discover_config_file(config_name, search_paths)

        # Load from config file
        if config_file and config_file.exists():
            try:
                file_config = cls.from_file(config_file)
                config = cls._merge_configs(config, file_config)
                # Store the config file path that was actually used
                config.config_file = config_file
            except ValidationError as e:
                # Log warning but continue with other sources
                # Import here to avoid circular dependency
                from ..common.logging import get_logger
                logger = get_logger("config")
                logger.warning(f"Failed to load config file {config_file}: {e}")

        # Load from environment variables
        if env_prefix:
            try:
                env_config = cls.from_env(env_prefix)
                # Only merge if environment variables were actually found
                if env_config is not None:
                    config = cls._merge_configs(config, env_config)
            except Exception as e:
                from ..common.logging import get_logger
                logger = get_logger("config")
                logger.warning(f"Failed to load environment config: {e}")

        # Load from CLI arguments (highest priority)
        if cli_args:
            try:
                cli_result = cls.from_cli_args(cli_args)
                # Only merge if CLI args had actual values
                if cli_result is not None:
                    cli_config, provided_fields = cli_result
                    config = cls._merge_configs(config, cli_config, provided_fields)
            except Exception as e:
                from ..common.logging import get_logger
                logger = get_logger("config")
                logger.warning(f"Failed to load CLI config: {e}")

        # Validate final configuration
        config.validate()

        return config

    @classmethod
    def _merge_configs(cls, base: "BaseConfig", override: "BaseConfig", provided_fields: set[str] | None = None) -> "BaseConfig":
        """Merge two configurations, with override taking precedence.

        Args:
            base: Base configuration
            override: Configuration to merge (takes precedence)
            provided_fields: Set of field names that were explicitly provided in override (optional)

        Returns:
            Merged configuration
        """
        merged_data = base.to_dict()
        override_data = override.to_dict()

        # If provided_fields is given, only override those specific fields
        if provided_fields is not None:
            for key in provided_fields:
                if key in override_data and override_data[key] is not None:
                    merged_data[key] = override_data[key]
        else:
            # Only override non-None values (legacy behavior)
            for key, value in override_data.items():
                if value is not None:
                    merged_data[key] = value

        return cls.from_dict(merged_data)
