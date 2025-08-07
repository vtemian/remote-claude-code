"""Common utilities and shared components.

This module contains shared functionality used by both client and server
components, including:

- Data models and schemas
- Exception classes
- Utility functions
- Constants and enums
- Serialization/deserialization helpers

The common module ensures consistency between client and server
implementations and provides a single source of truth for shared
data structures and behaviors.
"""

from .constants import DEFAULT_PORT, MAX_MESSAGE_SIZE, PROTOCOL_VERSION
from .exceptions import (
    AuthenticationError,
    ConnectionError,
    ExecutionError,
    RemoteClaudeError,
    TransportError,
    ValidationError,
)
from .models import (
    CommandRequest,
    CommandResponse,
    ExecutionResult,
    Message,
    OutputChunk,
    SessionInfo,
)
from .utils import deserialize_message, serialize_message

__all__ = [
    # Models
    "CommandRequest",
    "CommandResponse",
    "ExecutionResult",
    "OutputChunk",
    "SessionInfo",
    "Message",
    # Exceptions
    "RemoteClaudeError",
    "ConnectionError",
    "AuthenticationError",
    "ValidationError",
    "ExecutionError",
    "TransportError",
    # Utils
    "serialize_message",
    "deserialize_message",
    # Constants
    "DEFAULT_PORT",
    "MAX_MESSAGE_SIZE",
    "PROTOCOL_VERSION",
]
