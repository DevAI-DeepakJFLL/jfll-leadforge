import json
import logging
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


class CloudWatchJSONFormatter(logging.Formatter):
    """
    JSON Formatter conforming to AWS CloudWatch Logs Insights indexing standards.
    Outputs single-line valid JSON objects for seamless aggregation.
    """

    def format(self, record: logging.LogRecord) -> str:
        log_payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Include custom metadata passed via extra={"key": "val"}
        for key, val in record.__dict__.items():
            if key not in {
                "args", "asctime", "created", "exc_info", "exc_text", "filename",
                "funcName", "levelname", "levelno", "lineno", "module", "msecs",
                "message", "msg", "name", "pathname", "process", "processName",
                "relativeCreated", "stack_info", "thread", "threadName",
            }:
                log_payload[key] = val

        if record.exc_info:
            log_payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_payload, default=str)


def setup_logger(name: str = "jfll.backend") -> logging.Logger:
    """Configures structured stdout logging for AWS Lambda/CloudWatch and optional size-rotated file logging."""
    formatter = CloudWatchJSONFormatter()

    # Configure root and src loggers so all modules (src.api.*) log to CloudWatch stdout
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        root_logger.setLevel(logging.INFO)
        root_stdout = logging.StreamHandler(sys.stdout)
        root_stdout.setFormatter(formatter)
        root_logger.addHandler(root_stdout)

    src_logger = logging.getLogger("src")
    src_logger.setLevel(logging.INFO)

    app_logger = logging.getLogger(name)
    app_logger.setLevel(logging.INFO)

    # Avoid duplicate handlers on warm Lambda containers
    if not app_logger.handlers:
        # 1. AWS CloudWatch stdout handler
        stdout_handler = logging.StreamHandler(sys.stdout)
        stdout_handler.setFormatter(formatter)
        app_logger.addHandler(stdout_handler)

        # 2. Optional local size-rotating file handler (max 10MB, keep 3 backups)
        log_file = os.getenv("LOG_FILE_PATH")
        if log_file:
            try:
                os.makedirs(os.path.dirname(os.path.abspath(log_file)), exist_ok=True)
                file_handler = RotatingFileHandler(
                    log_file,
                    maxBytes=10 * 1024 * 1024,  # 10 MB limit
                    backupCount=3,  # keep up to 3 older files before auto-deleting
                    encoding="utf-8",
                )
                file_handler.setFormatter(formatter)
                app_logger.addHandler(file_handler)
            except Exception as err:
                sys.stderr.write(f"Failed to initialize rotating file logger at {log_file}: {err}\n")

        app_logger.propagate = False

    return app_logger


logger = setup_logger()

_verify_token_fn = None


def _get_verify_token():
    global _verify_token_fn
    if _verify_token_fn is None:
        from src.api.auth import verify_token
        _verify_token_fn = verify_token
    return _verify_token_fn


class CloudWatchLoggingMiddleware(BaseHTTPMiddleware):
    """
    HTTP Request Telemetry Middleware designed for AWS CloudFront and API Gateway.
    Captures request correlation ID, viewer client IP, authenticated user identity, HTTP latency, and status code.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        start_time = time.perf_counter()

        # Capture CloudFront edge viewer IP or X-Forwarded-For
        client_ip = (
            request.headers.get("cloudfront-viewer-address")
            or request.headers.get("x-forwarded-for")
            or (request.client.host if request.client else "unknown")
        ).split(",")[0].strip()

        # Capture AWS X-Ray Trace ID or generate unique correlation ID
        trace_id = (
            request.headers.get("x-amzn-trace-id")
            or request.headers.get("x-request-id")
            or str(uuid.uuid4())
        )

        # Extract authenticated user identity from Bearer session token
        auth_header = request.headers.get("authorization")
        user_email: str | None = None
        if auth_header and auth_header.startswith("Bearer "):
            try:
                verify_token = _get_verify_token()
                token = auth_header.split("Bearer ", 1)[1].strip()
                payload = verify_token(token)
                if payload:
                    user_email = payload.get("sub")
            except Exception as err:
                logger.debug("Non-critical notice resolving token in logging middleware: %s", err)

        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

            # Echo correlation ID to response headers for distributed tracing
            response.headers["x-request-id"] = trace_id

            extra_meta = {
                "trace_id": trace_id,
                "client_ip": client_ip,
                "user_email": user_email,
                "method": request.method,
                "path": request.url.path,
                "query_params": str(request.query_params) if request.query_params else None,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                "user_agent": request.headers.get("user-agent", "unknown"),
            }

            if response.status_code >= 500:
                logger.error(
                    f"HTTP Server Error: {request.method} {request.url.path} -> {response.status_code}",
                    extra=extra_meta,
                )
            elif response.status_code >= 400:
                logger.warning(
                    f"HTTP Client Warning: {request.method} {request.url.path} -> {response.status_code}",
                    extra=extra_meta,
                )
            else:
                logger.info(
                    f"HTTP Request: {request.method} {request.url.path} -> {response.status_code}",
                    extra=extra_meta,
                )

            return response
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
            logger.exception(
                f"Unhandled Exception: {request.method} {request.url.path}",
                extra={
                    "trace_id": trace_id,
                    "client_ip": client_ip,
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": duration_ms,
                    "error": str(exc),
                },
            )
            raise
