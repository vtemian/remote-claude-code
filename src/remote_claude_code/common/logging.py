"""Structured logging system for remote claude-code."""

import logging
import logging.handlers
import sys
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import structlog
    STRUCTLOG_AVAILABLE = True
except ImportError:
    STRUCTLOG_AVAILABLE = False


class RemoteClaudeLogger:
    """Centralized logging configuration for remote claude-code."""

    def __init__(
        self,
        name: str,
        level: str = "INFO",
        log_file: Optional[Path] = None,
        structured: bool = True,
        max_file_size: int = 10 * 1024 * 1024,  # 10MB
        backup_count: int = 5,
    ) -> None:
        """Initialize logger configuration.

        Args:
            name: Logger name
            level: Logging level
            log_file: Optional log file path
            structured: Use structured logging if available
            max_file_size: Maximum log file size in bytes
            backup_count: Number of backup log files to keep
        """
        self.name = name
        self.level = level.upper()
        self.log_file = log_file
        self.structured = structured and STRUCTLOG_AVAILABLE
        self.max_file_size = max_file_size
        self.backup_count = backup_count
        
        self._logger = None
        self._configure_logging()

    def _configure_logging(self) -> None:
        """Configure the logging system."""
        if self.structured:
            self._configure_structlog()
        else:
            self._configure_stdlib_logging()

    def _configure_structlog(self) -> None:
        """Configure structured logging with structlog."""
        import structlog

        # Configure structured logging processors
        processors = [
            structlog.contextvars.merge_contextvars,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
        ]

        # Add console processor for development
        if not self.log_file:
            processors.extend([
                structlog.dev.ConsoleRenderer(colors=True),
            ])
        else:
            processors.extend([
                structlog.processors.JSONRenderer(),
            ])

        # Configure structlog
        structlog.configure(
            processors=processors,
            wrapper_class=structlog.make_filtering_bound_logger(
                getattr(logging, self.level)
            ),
            logger_factory=structlog.WriteLoggerFactory(),
            cache_logger_on_first_use=True,
        )

        # Setup file handler if specified
        if self.log_file:
            self._setup_file_handler()

        self._logger = structlog.get_logger(self.name)

    def _configure_stdlib_logging(self) -> None:
        """Configure standard library logging."""
        logger = logging.getLogger(self.name)
        logger.setLevel(getattr(logging, self.level))
        
        # Remove existing handlers to avoid duplicates
        logger.handlers.clear()

        # Create formatter
        formatter = logging.Formatter(
            fmt="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )

        # Console handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(getattr(logging, self.level))
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

        # File handler if specified
        if self.log_file:
            file_handler = logging.handlers.RotatingFileHandler(
                self.log_file,
                maxBytes=self.max_file_size,
                backupCount=self.backup_count,
            )
            file_handler.setLevel(getattr(logging, self.level))
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)

        self._logger = logger

    def _setup_file_handler(self) -> None:
        """Setup file handler for structured logging."""
        if not self.log_file:
            return

        # Ensure log directory exists
        self.log_file.parent.mkdir(parents=True, exist_ok=True)

        # Configure standard library logger for file output
        stdlib_logger = logging.getLogger(self.name + "_file")
        stdlib_logger.setLevel(getattr(logging, self.level))
        
        file_handler = logging.handlers.RotatingFileHandler(
            self.log_file,
            maxBytes=self.max_file_size,
            backupCount=self.backup_count,
        )
        file_handler.setLevel(getattr(logging, self.level))
        
        formatter = logging.Formatter("%(message)s")  # structlog handles formatting
        file_handler.setFormatter(formatter)
        stdlib_logger.addHandler(file_handler)

    def get_logger(self):
        """Get the configured logger instance."""
        return self._logger

    def debug(self, msg: str, **kwargs: Any) -> None:
        """Log debug message."""
        if self.structured:
            self._logger.debug(msg, **kwargs)
        else:
            self._logger.debug(msg, extra=kwargs)

    def info(self, msg: str, **kwargs: Any) -> None:
        """Log info message."""
        if self.structured:
            self._logger.info(msg, **kwargs)
        else:
            self._logger.info(msg, extra=kwargs)

    def warning(self, msg: str, **kwargs: Any) -> None:
        """Log warning message."""
        if self.structured:
            self._logger.warning(msg, **kwargs)
        else:
            self._logger.warning(msg, extra=kwargs)

    def error(self, msg: str, **kwargs: Any) -> None:
        """Log error message."""
        if self.structured:
            self._logger.error(msg, **kwargs)
        else:
            self._logger.error(msg, extra=kwargs)

    def critical(self, msg: str, **kwargs: Any) -> None:
        """Log critical message."""
        if self.structured:
            self._logger.critical(msg, **kwargs)
        else:
            self._logger.critical(msg, extra=kwargs)

    def exception(self, msg: str, **kwargs: Any) -> None:
        """Log exception with traceback."""
        if self.structured:
            self._logger.exception(msg, **kwargs)
        else:
            self._logger.exception(msg, extra=kwargs)


# Global logger instances
_loggers: Dict[str, RemoteClaudeLogger] = {}


def get_logger(
    name: str,
    level: str = "INFO",
    log_file: Optional[Path] = None,
    structured: bool = True,
) -> RemoteClaudeLogger:
    """Get or create a logger instance.

    Args:
        name: Logger name
        level: Logging level
        log_file: Optional log file path
        structured: Use structured logging if available

    Returns:
        Logger instance
    """
    key = f"{name}:{level}:{log_file}:{structured}"
    
    if key not in _loggers:
        _loggers[key] = RemoteClaudeLogger(
            name=name,
            level=level,
            log_file=log_file,
            structured=structured,
        )
    
    return _loggers[key]


def configure_logging_from_config(config) -> RemoteClaudeLogger:
    """Configure logging from configuration object.

    Args:
        config: Configuration object with logging settings

    Returns:
        Configured logger instance
    """
    return get_logger(
        name="remote-claude-code",
        level=config.log_level,
        log_file=config.log_file,
        structured=True,
    )


def log_function_call(logger: RemoteClaudeLogger):
    """Decorator to log function calls with arguments and results."""
    def decorator(func):
        def wrapper(*args, **kwargs):
            func_name = f"{func.__module__}.{func.__name__}"
            logger.debug(
                "Function called",
                function=func_name,
                args_count=len(args),
                kwargs=list(kwargs.keys()),
            )
            
            try:
                result = func(*args, **kwargs)
                logger.debug(
                    "Function completed",
                    function=func_name,
                    success=True,
                )
                return result
            except Exception as e:
                logger.error(
                    "Function failed",
                    function=func_name,
                    error=str(e),
                    error_type=e.__class__.__name__,
                )
                raise
        
        return wrapper
    return decorator


def log_async_function_call(logger: RemoteClaudeLogger):
    """Decorator to log async function calls with arguments and results."""
    def decorator(func):
        async def wrapper(*args, **kwargs):
            func_name = f"{func.__module__}.{func.__name__}"
            logger.debug(
                "Async function called",
                function=func_name,
                args_count=len(args),
                kwargs=list(kwargs.keys()),
            )
            
            try:
                result = await func(*args, **kwargs)
                logger.debug(
                    "Async function completed",
                    function=func_name,
                    success=True,
                )
                return result
            except Exception as e:
                logger.error(
                    "Async function failed",
                    function=func_name,
                    error=str(e),
                    error_type=e.__class__.__name__,
                )
                raise
        
        return wrapper
    return decorator