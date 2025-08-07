"""Client module for remote claude-code execution.

This module handles the client-side functionality for sending claude-code
commands to remote servers. It provides a clean interface for:

- Connecting to remote claude-code servers
- Sending commands and receiving responses
- Handling authentication and security
- Managing connection state and retries
- Streaming command output back to the local terminal

The client is designed to be simple and reliable, with clear error messages
and robust connection handling.
"""

from .core import RemoteClient
from .transport import HTTPTransport

__all__ = ["RemoteClient", "HTTPTransport"]
