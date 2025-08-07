"""Custom exception classes for remote claude-code operations."""

import time
import traceback
from datetime import datetime
from typing import Any


class RemoteClaudeError(Exception):
    """Base exception for all remote claude-code errors."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str | None = None,
        recoverable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.error_code = error_code or self.__class__.__name__
        self.recoverable = recoverable
        self.timestamp = datetime.utcnow()
        self.traceback_info = traceback.format_stack()[:-1]  # Exclude this frame

    def to_dict(self) -> dict[str, Any]:
        """Serialize exception to dictionary."""
        return {
            "error_type": self.__class__.__name__,
            "error_code": self.error_code,
            "message": self.message,
            "details": self.details,
            "recoverable": self.recoverable,
            "timestamp": self.timestamp.isoformat(),
            "traceback": self.traceback_info if hasattr(self, "traceback_info") else [],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RemoteClaudeError":
        """Deserialize exception from dictionary."""
        error_type = data.get("error_type", "RemoteClaudeError")
        
        # Try to find the specific exception class
        exception_class = cls
        for subclass in cls.__subclasses__():
            if subclass.__name__ == error_type:
                exception_class = subclass
                break
        
        instance = exception_class(
            message=data.get("message", "Unknown error"),
            details=data.get("details", {}),
            error_code=data.get("error_code"),
            recoverable=data.get("recoverable", False),
        )
        
        # Restore timestamp if available
        if "timestamp" in data:
            try:
                instance.timestamp = datetime.fromisoformat(data["timestamp"])
            except (ValueError, TypeError):
                pass
        
        return instance

    def __str__(self) -> str:
        """String representation of the error."""
        base_msg = f"{self.error_code}: {self.message}"
        if self.details:
            details_str = ", ".join(f"{k}={v}" for k, v in self.details.items())
            base_msg += f" ({details_str})"
        return base_msg


class ConnectionError(RemoteClaudeError):
    """Raised when connection to remote server fails."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "CONNECTION_FAILED",
        recoverable: bool = True,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


class AuthenticationError(RemoteClaudeError):
    """Raised when authentication with remote server fails."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "AUTH_FAILED",
        recoverable: bool = False,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


class ValidationError(RemoteClaudeError):
    """Raised when request validation fails."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "VALIDATION_ERROR",
        recoverable: bool = False,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


class ExecutionError(RemoteClaudeError):
    """Raised when command execution fails on remote server."""

    def __init__(
        self,
        message: str,
        exit_code: int | None = None,
        output: str | None = None,
        details: dict[str, Any] | None = None,
        error_code: str = "EXECUTION_FAILED",
        recoverable: bool = False,
    ) -> None:
        if details is None:
            details = {}
        if exit_code is not None:
            details["exit_code"] = exit_code
        if output is not None:
            details["output"] = output

        super().__init__(message, details, error_code, recoverable)
        self.exit_code = exit_code
        self.output = output


class TransportError(RemoteClaudeError):
    """Raised when transport layer communication fails."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "TRANSPORT_ERROR",
        recoverable: bool = True,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


class SecurityError(RemoteClaudeError):
    """Raised when security constraints are violated."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "SECURITY_VIOLATION",
        recoverable: bool = False,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


class ServerStartError(RemoteClaudeError):
    """Raised when server fails to start."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "SERVER_START_FAILED",
        recoverable: bool = False,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


class TimeoutError(RemoteClaudeError):
    """Raised when operations exceed timeout limits."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "TIMEOUT",
        recoverable: bool = True,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


class ResourceLimitError(RemoteClaudeError):
    """Raised when resource limits are exceeded."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "RESOURCE_LIMIT_EXCEEDED",
        recoverable: bool = False,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


class SessionError(RemoteClaudeError):
    """Raised when session operations fail."""

    def __init__(
        self,
        message: str,
        details: dict[str, Any] | None = None,
        error_code: str = "SESSION_ERROR",
        recoverable: bool = True,
    ) -> None:
        super().__init__(message, details, error_code, recoverable)


def create_error_response(error: Exception) -> dict[str, Any]:
    """Create a standardized error response from any exception.

    Args:
        error: Exception to convert

    Returns:
        Dictionary representation of the error
    """
    if isinstance(error, RemoteClaudeError):
        return error.to_dict()
    else:
        # Convert regular exceptions to RemoteClaudeError format
        return RemoteClaudeError(
            message=str(error),
            details={"original_type": error.__class__.__name__},
            error_code="INTERNAL_ERROR",
            recoverable=False,
        ).to_dict()


def handle_error_with_retry(
    func, max_retries: int = 3, backoff_factor: float = 1.0
) -> Any:
    """Handle function execution with automatic retry for recoverable errors.

    Args:
        func: Function to execute
        max_retries: Maximum number of retry attempts
        backoff_factor: Exponential backoff multiplier

    Returns:
        Function result

    Raises:
        RemoteClaudeError: If all retry attempts fail
    """

    last_error = None
    
    for attempt in range(max_retries + 1):
        try:
            return func()
        except RemoteClaudeError as e:
            last_error = e
            if not e.recoverable or attempt >= max_retries:
                raise
            
            # Wait before retry with exponential backoff
            if attempt > 0:
                wait_time = backoff_factor * (2 ** (attempt - 1))
                time.sleep(wait_time)
        except Exception as e:
            # Convert non-RemoteClaudeError to RemoteClaudeError
            wrapped_error = RemoteClaudeError(
                message=f"Unexpected error: {str(e)}",
                details={"original_type": e.__class__.__name__},
                error_code="INTERNAL_ERROR",
                recoverable=False,
            )
            raise wrapped_error from e
    
    # Should not reach here, but just in case
    if last_error:
        raise last_error
    else:
        raise RemoteClaudeError("Maximum retries exceeded with no error recorded")
