"""Standalone client for the Toolforge API. Flask-free.

Every method maps to one endpoint of ``/jobs/v1`` and returns what the
OpenAPI spec says it returns (see toolforge_api_types.py): a dataclass for the
JSON endpoints and a plain string for the logs.

The shape of the body depends on the HTTP status code:
- below 400: the success body, e.g. ``{"messages": {...}}`` (MessagesResponse);
- 400, 401, 404 ...: a bare ``{"info": [...], "error": [...]}`` (ResponseMessages),
  raised as ``ToolforgeApiError``, an ``requests.HTTPError`` that carries it.

A non-JSON success body on a JSON endpoint raises ``ValueError``. Use
``api.request()`` directly to get the raw ``requests.Response``.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import requests
from dacite import DaciteError

from ..http_client import HttpClient
from .config import ToolforgeApiConfig
from .toolforge_api_jobs_types import (
    JobListResponse,
    JobResponse,
)
from .toolforge_api_service import ToolforgeApiService
from .toolforge_api_types import (
    ImagesResponse,
    MessagesResponse,
    QuotaResponse,
    ResponseMessages,
    UpdateResponse,
)

logger = logging.getLogger(__name__)


class ToolforgeApiError(requests.HTTPError):
    """The API answered with an error status (>= 400).

    It is a ``requests.HTTPError`` (so ``except requests.HTTPError`` keeps working and
    ``.response`` is set) that also carries the parsed body as ``messages``.
    """

    def __init__(self, response: requests.Response, messages: ResponseMessages) -> None:
        self.messages = messages
        self.status_code = response.status_code
        details = "; ".join(messages.error or [])
        text = f"{response.status_code} error from the Toolforge API"
        super().__init__(f"{text}: {details}" if details else text, response=response)
        logger.error("ToolforgeApiError initialized (status=%d, details=%s)", self.status_code, details or "none")


class ToolforgeJobsService:
    """Thin client for the Toolforge API."""

    def __init__(
        self,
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
        self.api = ToolforgeApiService(
            api_route="jobs",
            tool_name=tool_name,
            home_dir=home_dir,
            verify=verify,
            timeout=timeout,
            http_client=http_client,
            token=token,
            internal=internal,
            config=config,
        )

    @staticmethod
    def _job_path(job_id: str | int) -> str:
        """Return the sub-path of a single job (``job_id`` is the job name)."""
        path = f"/jobs/{quote(str(job_id), safe='')}"
        logger.debug("Resolved job sub-path for job_id=%r -> %s", job_id, path)
        return path

    @staticmethod
    def _error_from(response: requests.Response) -> ToolforgeApiError:
        """Build the error of a response with an error status (the body is a bare ResponseMessages)."""
        redacted_text = response.text[:500]
        try:
            body = response.json()
        except ValueError:
            logger.warning("Error response body is not valid JSON (status=%d): %s", response.status_code, redacted_text)
            body = None

        messages = ResponseMessages()
        if isinstance(body, dict):
            try:
                messages = ResponseMessages.load(body)
            except DaciteError:
                logger.warning("Unexpected error body (status=%d): %s", response.status_code, redacted_text)
        else:
            logger.exception("Error body is not a JSON object (status=%d): %s", response.status_code, redacted_text)

        return ToolforgeApiError(response, messages)

    def _send(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> requests.Response:
        """Send a request; the status code decides: >= 400 raises ToolforgeApiError."""
        logger.debug(
            "Sending %s request to %s (has_params=%s, has_json=%s)", method, path, bool(params), json is not None
        )
        response = self.api.request(method, path, params=params, json=json, check=False)
        if response.status_code >= 400:
            logger.error("Toolforge API returned error status %d for %s %s", response.status_code, method, path)
            raise self._error_from(response)
        logger.debug("Received status %d for %s %s", response.status_code, method, path)
        return response

    def _json(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        """Send a request to a JSON endpoint and return the decoded success body.

        Raises ToolforgeApiError on an error status and ValueError when a
        success body is not JSON.
        """
        response = self._send(
            method,
            path,
            params=params,
            json=json,
        )
        try:
            return response.json()
        except ValueError:
            logger.warning(
                "JSON response not decoded (status=%d, path=%s): %s", response.status_code, path, response.text[:500]
            )
            raise

    # ------------------------------------------------------------------
    # Endpoints (healthcheck() and metrics() are inherited)
    # ------------------------------------------------------------------

    def images(self) -> ImagesResponse:
        """GET /jobs/v1/tool/{tool}/images: ``{"images": [{shortname, image}], "messages"}``."""
        logger.debug("Requesting Toolforge images list")
        data = self._json(
            "GET",
            self.api._tool_path("/images"),
        )
        result = ImagesResponse.load(data)
        logger.info("Fetched %d Toolforge image(s)", len(result.images or []))
        return result

    def quotas(self) -> QuotaResponse:
        """GET /jobs/v1/tool/{tool}/quotas: ``{"quota": {"categories": [...]}, "messages"}``."""
        logger.debug("Requesting Toolforge quotas")
        data = self._json(
            "GET",
            self.api._tool_path("/quotas"),
        )
        result = QuotaResponse.load(data)
        if result.quota is None:
            logger.warning("Quotas response contained no quota object")
        else:
            logger.info("Fetched Toolforge quotas")
        return result

    def list_jobs(self, include_unset: bool | None = None) -> JobListResponse:
        """GET /jobs/v1/tool/{tool}/jobs: ``{"jobs": [Job, ...], "messages"}``.

        ``include_unset``: when unset or True the API includes all the fields,
        also those that were not passed on job creation.
        """
        logger.debug("Listing Toolforge jobs (include_unset=%s)", include_unset)
        data = self._json(
            "GET",
            self.api._tool_path("/jobs"),
            params={"include_unset": include_unset},
        )
        result = JobListResponse.load(data)
        logger.info("Listed %d Toolforge job(s)", len(result.jobs or []))
        return result

    def create_job(self, data: dict[str, Any]) -> JobResponse:
        """POST /jobs/v1/tool/{tool}/jobs: create a job, returns ``{"job": Job, "messages"}``."""
        job_name = data.get("name", "<unnamed>") if isinstance(data, dict) else "<non-dict>"
        logger.info("Creating Toolforge job '%s'", job_name)
        result = self._json(
            "POST",
            self.api._tool_path("/jobs"),
            json=data,
        )
        parsed = JobResponse.load(result)
        logger.info("Created Toolforge job '%s'", getattr(parsed.job, "name", job_name))
        return parsed

    def update_job(self, data: dict[str, Any]) -> UpdateResponse:
        """PATCH /jobs/v1/tool/{tool}/jobs: update or create a job, ``{"messages", "job_changed"}``."""
        job_name = data.get("name", "<unnamed>") if isinstance(data, dict) else "<non-dict>"
        logger.info("Updating Toolforge job '%s'", job_name)
        result = self._json(
            "PATCH",
            self.api._tool_path("/jobs"),
            json=data,
        )
        parsed = UpdateResponse.load(result)
        logger.info("Updated Toolforge job '%s' (job_changed=%s)", job_name, parsed.job_changed)
        return parsed

    def flush_jobs(self) -> MessagesResponse:
        """DELETE /jobs/v1/tool/{tool}/jobs: delete ALL jobs of the tool, ``{"messages"}``."""
        logger.warning("Flushing ALL Toolforge jobs")
        data = self._json(
            "DELETE",
            self.api._tool_path("/jobs"),
        )
        result = MessagesResponse.load(data)
        logger.warning("Completed flush_jobs request")
        return result

    # ------------------------------------------------------------------
    # Per jobs endpoints
    # ------------------------------------------------------------------

    def show_job(self, job_id: str | int) -> JobResponse:
        """GET /jobs/v1/tool/{tool}/jobs/{id}: ``{"job": Job, "messages"}``. 404 if it does not exist."""
        logger.debug("Fetching details for job '%s'", job_id)
        data = self._json(
            "GET",
            self.api._tool_path(self._job_path(job_id)),
        )
        result = JobResponse.load(data)
        if result.job is None:
            logger.warning("show_job('%s') returned no job payload", job_id)
        return result

    def delete_job(self, job_id: str | int) -> MessagesResponse:
        """DELETE /jobs/v1/tool/{tool}/jobs/{id}: ``{"messages"}``. 404 if it does not exist."""
        logger.warning("Deleting Toolforge job '%s'", job_id)
        data = self._json(
            "DELETE",
            self.api._tool_path(self._job_path(job_id)),
        )
        result = MessagesResponse.load(data)
        logger.info("Deleted Toolforge job '%s'", job_id)
        return result

    def get_logs(self, job_id: str | int) -> str:
        """GET /jobs/v1/tool/{tool}/jobs/{id}/logs: the logs as plain text (``text/plain``).

        The endpoint takes no query parameters, so the lines cannot be limited here.
        """
        logger.debug("Fetching logs for job '%s'", job_id)
        response = self._send(
            "GET",
            self.api._tool_path(f"{self._job_path(job_id)}/logs"),
        )
        logger.info("Fetched %d bytes of logs for job '%s'", len(response.text), job_id)
        return response.text

    def restart_job(
        self,
        job_id: str | int,
    ) -> MessagesResponse:
        """POST /jobs/v1/tool/{tool}/jobs/{id}/restart: ``{"messages"}`` (a cronjob runs right now)."""
        logger.info("Restarting Toolforge job '%s'", job_id)
        data = self._json(
            "POST",
            self.api._tool_path(f"{self._job_path(job_id)}/restart"),
        )
        result = MessagesResponse.load(data)
        logger.info("Restarted Toolforge job '%s'", job_id)
        return result

    def healthcheck(self) -> Any:
        logger.debug("Calling Toolforge healthcheck")
        return self.api.healthcheck()

    def metrics(self) -> Any:
        logger.debug("Calling Toolforge metrics")
        return self.api.metrics()

    def redact(self, text: str) -> Any:
        logger.debug("Redacting sensitive text (length=%d)", len(text))
        return self.api.redact(text)


__all__ = [
    "ToolforgeApiError",
    "ToolforgeJobsService",
]
