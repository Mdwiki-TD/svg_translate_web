"""Base client for the Toolforge API. Flask-free.

Handles the parts shared by every API route (jobs, builds, components,
envvars, logs): internal/external mode, authentication, URL building and
token redaction. Route-specific clients subclass ToolforgeApiService.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, quote_plus, urlencode

import requests

from ..http_client import HttpClient
from .config import ToolforgeApiConfig

logger = logging.getLogger(__name__)

API_ROUTES = Literal["builds", "components", "envvars", "jobs", "logs"]

# These routes expose their metrics without the version segment (/<route>/metrics).
_UNVERSIONED_METRICS = {"components", "logs"}


class ToolforgeApiService:
    """Thin client for the Toolforge API.

    Two modes are supported:
    - internal: inside Toolforge, authenticated with the client certificate.
    - external: from anywhere else, authenticated with ``?token=$TOOLS_DEPLOY_TOKEN``.

    Note: in external mode the token is part of the request URL, so do not log
    ``response.url``; use ``redact()`` on any text that may contain it.
    """

    def __init__(
        self,
        api_route: API_ROUTES,
        tool_name: str | None = None,
        home_dir: str | None = None,
        verify: bool | None = None,
        timeout: int | None = None,
        http_client: HttpClient | None = None,
        token: str | None = None,
        internal: bool | None = None,
        config: ToolforgeApiConfig | None = None,
    ) -> None:
        self.config = config or ToolforgeApiConfig.load()

        self.http_client = http_client or HttpClient()
        self.tool_name = tool_name or self.config.TOOL_NAME
        self.home_dir = home_dir or str(Path.home())
        self.token = token or self.config.TOOLS_DEPLOY_TOKEN
        # Without a deploy token we assume we run inside Toolforge.
        self.internal = internal if internal is not None else not self.token
        self.api_url = self.config.API_URL if self.internal else self.config.EXTERNAL_API_URL
        # The internal cert is self-signed (internal to k8s); the external one is valid.
        self.verify = verify if verify is not None else not self.internal

        self.timeout = timeout or self.config.REQUEST_TIMEOUT
        self.api_route: API_ROUTES = api_route

        if not self.internal and not self.token:
            logger.warning("External mode selected for route '%s' without TOOLS_DEPLOY_TOKEN", self.api_route)

    # ------------------------------------------------------------------
    # URL / auth helpers
    # ------------------------------------------------------------------

    @property
    def client_cert(self) -> tuple[str, str]:
        """Return the (cert, key) paths used for client authentication."""
        base = f"{self.home_dir}/.toolskube"
        logger.debug("Resolved client cert paths under '%s'", base)
        return f"{base}/client.crt", f"{base}/client.key"

    def build_url(self, path: str, params: dict[str, Any] | None = None) -> str:
        """Build the full URL, appending the deploy token in external mode."""
        query: dict[str, Any] = {}
        for key, value in (params or {}).items():
            if value is None:
                continue
            query[key] = str(value).lower() if isinstance(value, bool) else value

        if not self.internal:
            query["token"] = self.token

        url = f"{self.api_url}{path}"
        full_url = f"{url}?{urlencode(query)}" if query else url
        logger.debug("Built URL for route '%s': %s", self.api_route, self.redact(full_url))
        return full_url

    def redact(self, text: str) -> str:
        """Hide the deploy token, which requests puts in error messages (it is in the URL)."""
        if not self.token:
            return text

        variants = {self.token, quote(self.token), quote(self.token, safe=""), quote_plus(self.token)}
        for variant in sorted(variants, key=len, reverse=True):
            text = text.replace(variant, "***")

        return text

    # ------------------------------------------------------------------
    # Low-level request
    # ------------------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
        check: bool = True,
    ) -> requests.Response:
        """Send a request and return the raw response.

        With ``check=True`` (default) HTTP error statuses raise
        ``requests.HTTPError``; pass ``check=False`` to inspect them yourself.
        """
        if not self.internal and not self.token:
            logger.error("Cannot send %s %s: TOOLS_DEPLOY_TOKEN is not set", method, path)
            raise ValueError("TOOLS_DEPLOY_TOKEN is not set")

        # The cert is currently self-signed, internal to k8s as we use the internal endpoint
        # https://wikitech.wikimedia.org/wiki/Help:Toolforge/API
        verify = False  # verify = self.verify

        kwargs: dict[str, Any] = {"verify": verify, "timeout": self.timeout}

        if self.internal:
            # The client certificate is only used by the internal endpoint.
            kwargs["cert"] = self.client_cert

        if json is not None:
            kwargs["json"] = json

        headers = {
            "Accept": "application/json",
        }

        # Relies on HttpClient exposing get/post/put/patch/delete.
        url = self.build_url(path, params)
        logger.debug("Sending %s request to %s (check=%s)", method, self.redact(url), check)

        try:
            response = self.http_client.request(
                method=method,
                url=url,
                headers=headers,
                **kwargs,
            )
        except Exception as exc:
            logger.error("HTTP request failed (%s %s): %s", method, path, self.redact(str(exc)))
            raise

        logger.debug("response url:[%s], status: %s", self.redact(url), response.status_code)

        if response.status_code >= 400:
            logger.warning("Non-2xx response from %s %s: status=%d", method, path, response.status_code)

        if check:
            try:
                response.raise_for_status()
            except requests.HTTPError as exc:
                logger.error("HTTP error on %s %s: %s", method, path, self.redact(str(exc)))
                raise

        return response

    @staticmethod
    def _payload(response: requests.Response) -> Any:
        """Return the JSON body, falling back to text (or {} for an empty body)."""
        if not response.content:
            logger.debug("Empty response body (status=%d)", response.status_code)
            return {}
        try:
            return response.json()
        except ValueError:
            logger.warning("Response body is not valid JSON (status=%d); returning raw text", response.status_code)
            return response.text

    def _tool_path(self, path: str = "") -> str:
        """Return the path of a tool-scoped endpoint (``path`` starts with '/')."""
        resolved = f"/{self.api_route}/v1/tool/{quote(self.tool_name, safe='')}{path}"
        logger.debug("Resolved tool path: %s", resolved)
        return resolved

    # ------------------------------------------------------------------
    # Endpoints shared by every route (not tool-scoped)
    # ------------------------------------------------------------------

    def healthcheck(self) -> Any:
        """GET /<route>/v1/healthz: service health check."""
        logger.debug("Running healthcheck for route '%s'", self.api_route)
        payload = self._payload(self.request("GET", f"/{self.api_route}/v1/healthz"))
        logger.info("Healthcheck completed for route '%s'", self.api_route)
        return payload

    def metrics(self) -> str:
        """GET /<route>/v1/metrics: Prometheus metrics as plain text."""
        if self.api_route in _UNVERSIONED_METRICS:
            path = f"/{self.api_route}/metrics"
        else:
            path = f"/{self.api_route}/v1/metrics"
        logger.debug("Fetching metrics from %s", path)
        text = self.request("GET", path).text
        logger.info("Fetched %d bytes of metrics from %s", len(text), path)
        return text


__all__ = [
    "ToolforgeApiService",
]
