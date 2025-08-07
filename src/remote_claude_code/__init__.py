"""Remote Claude Code - A wrapper for executing claude-code commands remotely.

This package provides a client-server architecture for executing claude-code
commands on remote machines. It consists of:

- Client: Sends commands to remote claude-code servers
- Server: Receives and executes claude-code commands
- Common: Shared utilities and data structures
- Config: Configuration management for both client and server
- CLI: Command-line interfaces for client and server components

The design emphasizes simplicity, clear separation of concerns, and
robust error handling for network operations.
"""

__version__ = "0.5.0"
