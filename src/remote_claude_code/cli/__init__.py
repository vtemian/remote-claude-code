"""Command-line interfaces for remote claude-code client and server.

This module provides clean, user-friendly CLI interfaces for both the
client and server components. The CLIs are built with:

- Clear, intuitive command structure
- Comprehensive help text and examples
- Proper error handling and user feedback
- Configuration file support
- Environment variable integration
- Consistent output formatting

The CLIs follow common Unix conventions and provide both simple
usage patterns for beginners and advanced options for power users.
"""

# Import main functions for entry points
from .client import main as client_main
from .server import main as server_main

__all__ = ["client_main", "server_main"]
