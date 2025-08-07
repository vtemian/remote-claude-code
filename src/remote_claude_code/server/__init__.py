"""Server module for remote claude-code execution.

This module handles the server-side functionality for receiving and executing
claude-code commands from remote clients. It provides:

- HTTP/WebSocket server for handling client connections
- Secure execution of claude-code commands
- Process management and isolation
- Authentication and authorization
- Real-time streaming of command output
- Resource management and cleanup

The server is designed with security as a primary concern, ensuring that
remote commands are executed safely with proper isolation and permissions.
"""

from .core import RemoteServer
from .executor import CommandExecutor
from .handlers import create_app

__all__ = ["RemoteServer", "CommandExecutor", "create_app"]
