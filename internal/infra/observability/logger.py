"""Logging configuration for MCP Server.

Uses structlog for structured logging.
"""

import logging
import sys

import structlog

# Paths to exclude from uvicorn access logging (e.g. health checks)
UVICORN_ACCESS_LOG_SUPPRESS_PATHS = ("/health", "/metrics")


class EndpointFilter(logging.Filter):
    """Filter that suppresses uvicorn access log records for specific paths."""

    def __init__(self, excluded_paths: tuple[str, ...] = UVICORN_ACCESS_LOG_SUPPRESS_PATHS):
        super().__init__()
        self.excluded_paths = excluded_paths

    def filter(self, record: logging.LogRecord) -> bool:
        path = getattr(record, "full_path", None)
        if path is None and getattr(record, "args", None) and len(record.args) >= 3:
            path = record.args[2]
        if path is not None and path in self.excluded_paths:
            return False
        return True


def _rename_event_to_message(
    logger: logging.Logger, method_name: str, event_dict: dict
) -> dict:
    """Rename structlog's ``event`` key to ``message`` for JSON output."""
    event_dict["message"] = event_dict.pop("event", "")
    return event_dict


def _add_service_name(
    logger: logging.Logger, method_name: str, event_dict: dict
) -> dict:
    """Inject a fixed ``service`` field into every log entry."""
    event_dict["service"] = "aries-public-mcp-server"
    return event_dict


def _format_caller(
    logger: logging.Logger, method_name: str, event_dict: dict
) -> dict:
    """Collapse callsite keys into a single ``caller`` field (file:line)."""
    filename = event_dict.pop("filename", None)
    lineno = event_dict.pop("lineno", None)
    # Remove other callsite keys we don't need in the output
    event_dict.pop("func_name", None)
    event_dict.pop("module", None)
    event_dict.pop("pathname", None)
    event_dict.pop("process", None)
    event_dict.pop("process_name", None)
    event_dict.pop("thread", None)
    event_dict.pop("thread_name", None)
    if filename and lineno:
        event_dict["caller"] = f"{filename}:{lineno}"
    return event_dict


def setup_logging(log_level: str = "INFO") -> None:
    """
    Configure structured logging for the application.

    Args:
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR)
    """
    # Set up standard library logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, log_level.upper(), logging.INFO),
    )

    # Configure structlog
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.CallsiteParameterAdder(
                [
                    structlog.processors.CallsiteParameter.FILENAME,
                    structlog.processors.CallsiteParameter.LINENO,
                ],
            ),
            _format_caller,
            _add_service_name,
            _rename_event_to_message,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, log_level.upper(), logging.INFO)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Suppress uvicorn access logs for health and other noisy endpoints
    logging.getLogger("uvicorn.access").addFilter(EndpointFilter())


def get_logger(name: str) -> structlog.BoundLogger:
    """
    Get a logger instance.

    Args:
        name: Logger name (usually __name__)

    Returns:
        Configured structlog logger
    """
    return structlog.get_logger(name)


# Fallback logger for when structlog isn't configured
def get_fallback_logger(name: str) -> logging.Logger:
    """
    Get a fallback standard library logger.

    Args:
        name: Logger name

    Returns:
        Standard library logger
    """
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("[%(levelname)s] %(name)s: %(message)s")
        )
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger
