"""Flask error handlers plus no-cache headers for form-related routes.

Provides :class:`ErrorHandler` for credential-safe error logging and response
generation, plus :func:`register_error_handlers` and :func:`_register_cache_headers`
for Flask app initialization.

Every logged error updates a per-day counter (error_log_daily, kept long-term)
and writes a detailed row (error_logs, purged weekly with
``flask error-logs purge``).
"""

from __future__ import annotations

import logging
from urllib.parse import parse_qsl, urlencode

from flask import Flask, Response, flash, jsonify, render_template, request
from flask_wtf.csrf import CSRFError

from ..database import db_session
from ..database.services.error_log_service import ErrorLogDbService

_logger = logging.getLogger("request_debug")
_logger.propagate = False  # not linked to root handlers
_logger.addHandler(logging.StreamHandler())  # console only

# Paths that browsers/crawlers hit routinely; logging them is just noise
SKIP_ROUTES = (
    "/robots.txt",
    "/.well-known",
)

# Headers that may carry credentials or session data; never write them to logs
SENSITIVE_HEADERS = frozenset(
    {
        "cookie",
        "set-cookie",
        "authorization",
        "proxy-authorization",
        "x-csrf-token",
        "x-api-key",
    }
)

# Query parameters that may carry secrets (OAuth codes, tokens, ...)
SENSITIVE_QUERY_KEYS = frozenset(
    {
        "token",
        "access_token",
        "oauth_token",
        "oauth_verifier",
        "code",
        "state",
        "key",
        "password",
        "csrf_token",
    }
)

# Only headers useful for telling bots from real browsers are logged
USEFUL_HEADERS = (
    "User-Agent",
    "Accept",
    "Accept-Language",
    "Accept-Encoding",
    "Referer",
    "Sec-Fetch-Mode",
    "Sec-Fetch-Dest",
    "Sec-Ch-Ua",
    "X-Request-Id",
)

# Endpoint prefixes (blueprints) whose responses must never be cached
NO_CACHE_ENDPOINTS = ("auth.", "publish.", "fixrefs.", "cxtoken.")


class ErrorHandler:
    """Credential-safe error logging and response generation for Flask.

    Provides static methods for redacting sensitive data from headers and
    query strings, and for building JSON or HTML error responses.
    """

    @staticmethod
    def safe_headers(headers) -> dict[str, str]:
        """Return headers with sensitive values redacted."""
        return {k: ("[REDACTED]" if k.lower() in SENSITIVE_HEADERS else v) for k, v in headers.items()}

    @staticmethod
    def safe_query() -> str:
        """Return the query string with secret-looking values redacted."""
        raw = request.query_string.decode("utf-8", errors="replace")
        pairs = parse_qsl(raw, keep_blank_values=True)
        return urlencode([(k, "[REDACTED]" if k.lower() in SENSITIVE_QUERY_KEYS else v) for k, v in pairs])

    @staticmethod
    def client_ip() -> str:
        """Return the first X-Forwarded-For hop, falling back to the socket address."""
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return request.remote_addr or "-"

    @classmethod
    def log_error(
        cls,
        label: str,
        e: Exception,
        level: int = logging.ERROR,
    ) -> None:
        """Write a single-line, credential-free log entry for an HTTP error."""
        headers = cls.safe_headers(request.headers)
        picked = {name: headers[name] for name in USEFUL_HEADERS if name in headers}

        # %r escapes newlines, so user-controlled values cannot forge extra log lines
        _logger.log(
            level,
            "%s | path=%r | query=%r | method=%s | ip=%s | route=%s | has_cookie=%s | headers=%r | error=%s",
            label,
            request.path,
            cls.safe_query(),
            request.method,
            cls.client_ip(),
            list(request.access_route),
            "cookie" in request.headers,
            picked,
            e,
        )
        # Also persist to the database (detailed row + daily counter); the service never raises
        ErrorLogDbService(session=db_session).log_request(
            status_code=getattr(e, "code", None) or 500,
            error=e,
            query=cls.safe_query(),
            ip=cls.client_ip(),
        )

    @staticmethod
    def wants_json() -> bool:
        """True when the client expects a JSON error body."""
        return request.is_json or request.path.startswith("/api/")

    @classmethod
    def respond(
        cls,
        *,
        status: int,
        title: str,
        error_str: str,
        flash_message: str,
        json_message: str | None = None,
        category: str = "warning",
        error: Exception | None = None,
    ) -> tuple[str | Response, int]:
        """Build the JSON or HTML error response."""
        json_message = json_message or (str(error) if error else None)
        if cls.wants_json():
            body = {"error": error_str}
            if json_message is not None:
                body["message"] = json_message
            return jsonify(body), status

        # Extract the exact description passed via abort()
        error_message = getattr(error, "description", None) if error else None
        flash_message = error_message if error_message is not None else flash_message

        flash(f"{title}: {flash_message}", category)
        return render_template("error.html", title=title), status


def _register_cache_headers(app: Flask) -> None:
    """Prevent CSRF token caching on form-related routes."""

    @app.after_request
    def add_cache_headers(response):
        if request.endpoint and request.endpoint.startswith(NO_CACHE_ENDPOINTS):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response


def _register_error_pages(app: Flask) -> None:
    """Register Flask error handlers for common HTTP errors."""

    @app.errorhandler(413)
    def large_request(e: Exception) -> tuple[str | Response, int]:
        """Handle 413 errors"""
        ErrorHandler.log_error("413 Request too large", e)
        return ErrorHandler.respond(
            error=e,
            status=413,
            title="Request too large",
            error_str="Request too large",
            flash_message="Uploaded data exceeds the allowed size limit",
        )

    @app.errorhandler(400)
    def bad_request(e: Exception) -> tuple[str | Response, int]:
        """Handle 400 errors"""
        ErrorHandler.log_error("400 Bad request", e)
        return ErrorHandler.respond(
            error=e,
            status=400,
            title="Bad Request",
            error_str="Bad request",
            flash_message="Bad request",
        )

    @app.errorhandler(401)
    def unauthorized(e: Exception) -> tuple[str | Response, int]:
        """Handle 401 errors"""
        ErrorHandler.log_error("401 Unauthorized", e, logging.WARNING)
        return ErrorHandler.respond(
            error=e,
            status=401,
            title="Unauthorized",
            error_str="Unauthorized",
            flash_message="Please log in to access this page",
            json_message="Authentication required",
        )

    @app.errorhandler(403)
    def forbidden(e: Exception) -> tuple[str | Response, int]:
        """Handle 403 errors"""
        ErrorHandler.log_error("403 Forbidden", e)
        return ErrorHandler.respond(
            error=e,
            status=403,
            title="Access Denied",
            error_str="Forbidden",
            flash_message="Access denied",
            json_message="Access denied",
            category="danger",
        )

    @app.errorhandler(404)
    def page_not_found(e: Exception) -> tuple[str | Response, int]:
        """Handle 404 errors"""
        if not request.path.startswith(SKIP_ROUTES):
            ErrorHandler.log_error("404 Not found", e)
        return ErrorHandler.respond(
            error=e,
            status=404,
            title="Page Not Found",
            error_str="Not found",
            flash_message="Page not found",
        )

    @app.errorhandler(405)
    def method_not_allowed(e: Exception) -> tuple[str | Response, int]:
        """Handle 405 errors"""
        ErrorHandler.log_error("405 Method not allowed", e)
        return ErrorHandler.respond(
            error=e,
            status=405,
            title="Method Not Allowed",
            error_str="Method not allowed",
            flash_message="Method not allowed",
        )

    @app.errorhandler(429)
    def too_many_requests(e: Exception) -> tuple[str | Response, int]:
        """Handle 429 rate limit errors"""
        ErrorHandler.log_error("429 Rate limit exceeded", e, logging.WARNING)
        return ErrorHandler.respond(
            error=e,
            status=429,
            title="Rate Limit Exceeded",
            error_str="Too many requests",
            flash_message="Too many requests. Please try again later.",
            json_message="Rate limit exceeded",
        )

    @app.errorhandler(500)
    def internal_server_error(e: Exception) -> tuple[str | Response, int]:
        """Handle 500 errors"""
        ErrorHandler.log_error("500 Internal Server Error", e)
        return ErrorHandler.respond(
            error=e,
            status=500,
            title="Internal Server Error",
            error_str="Internal server error",
            flash_message="Internal Server Error",
            json_message=None,
            category="danger",
        )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e: CSRFError) -> tuple[str | Response, int]:
        """Handle CSRF token errors"""
        ErrorHandler.log_error("400 CSRF error", e)
        return ErrorHandler.respond(
            error=e,
            status=400,
            title="Session Expired",
            error_str="CSRF error",
            flash_message="Session expired or invalid. Please try again.",
            json_message="Session expired or invalid",
        )


def register_error_handlers(app: Flask) -> None:
    """Register Flask error handlers for common HTTP errors."""
    _register_error_pages(app)
    _register_cache_headers(app)


__all__ = [
    "ErrorHandler",
    "register_error_handlers",
]
