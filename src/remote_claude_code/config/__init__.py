"""Configuration management for remote claude-code.

This module handles configuration for both client and server components,
providing:

- Configuration file loading and validation
- Environment variable support
- Command-line argument integration
- Type-safe configuration objects
- Configuration file generation and templates

The configuration system supports multiple sources with clear precedence:
1. Command-line arguments (highest priority)
2. Environment variables
3. Configuration files
4. Default values (lowest priority)
"""

from .base import BaseConfig
from .client import ClientConfig, load_client_config
from .server import ServerConfig, load_server_config

__all__ = [
    "ClientConfig",
    "ServerConfig",
    "BaseConfig",
    "load_client_config",
    "load_server_config",
]
