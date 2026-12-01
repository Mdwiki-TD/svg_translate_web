""" """

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import requests
from dacite import DaciteError

from .toolforge_jobs_api_service import ToolforgeApiError

from ..http_client import HttpClient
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


class ToolforgeJobsTestsService:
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
    ) -> None:
        self.api = ToolforgeApiService(
            api_route="jobs",
            tool_name=tool_name,
            home_dir=home_dir,
            verify=verify,
            timeout=timeout,
            http_client=http_client,
            token=token,
            internal=internal,
        )

    @staticmethod
    def _job_path(job_id: str | int) -> str:
        """Return the sub-path of a single job (``job_id`` is the job name)."""
        return f"/jobs/{quote(str(job_id), safe='')}"

    @staticmethod
    def _error_from(response: requests.Response) -> ToolforgeApiError:
        """Build the error of a response with an error status (the body is a bare ResponseMessages)."""
        try:
            body = response.json()
        except ValueError:
            body = None

        messages = ResponseMessages()
        if isinstance(body, dict):
            try:
                messages = ResponseMessages.load(body)
            except DaciteError:
                logger.warning("Unexpected error body: %s", response.text)
        else:
            logger.warning("Error body is not a JSON object: %s", response.text)

        return ToolforgeApiError(response, messages)

    def _send(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> requests.Response:
        """Send a request; the status code decides: >= 400 raises ToolforgeApiError."""
        response = self.api.request(method, path, params=params, json=json, check=False)
        if response.status_code >= 400:
            raise self._error_from(response)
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
            logger.warning("JSON response not decoded: %s", response.text)
            raise

    # ------------------------------------------------------------------
    # Endpoints (healthcheck() and metrics() are inherited)
    # ------------------------------------------------------------------

    def images(self) -> ImagesResponse:
        """GET /jobs/v1/tool/{tool}/images: ``{"images": [{shortname, image}], "messages"}``."""
        data = {
            "images": [
                {
                    "shortname": "bookworm",
                    "image": "docker-registry.tools.wmflabs.org/toolforge-bookworm-web-sssd:latest",
                },
                {"shortname": "jdk21", "image": "docker-registry.svc.toolforge.org/toolforge-jdk21-sssd-web:latest"},
                {
                    "shortname": "mariadb",
                    "image": "docker-registry.tools.wmflabs.org/toolforge-mariadb-sssd-base:latest",
                },
                {
                    "shortname": "mono6.12",
                    "image": "docker-registry.tools.wmflabs.org/toolforge-mono612-sssd-base:latest",
                },
                {
                    "shortname": "mono6.8",
                    "image": "docker-registry.tools.wmflabs.org/toolforge-mono68-sssd-base:latest",
                },
                {"shortname": "node18", "image": "docker-registry.tools.wmflabs.org/toolforge-node18-sssd-web:latest"},
                {"shortname": "node20", "image": "docker-registry.svc.toolforge.org/toolforge-node20-sssd-web:latest"},
                {"shortname": "node22", "image": "docker-registry.svc.toolforge.org/toolforge-node22:latest"},
                {
                    "shortname": "perl5.36",
                    "image": "docker-registry.tools.wmflabs.org/toolforge-perl536-sssd-web:latest",
                },
                {
                    "shortname": "perl5.40",
                    "image": "docker-registry.svc.toolforge.org/toolforge-perl540-sssd-web:latest",
                },
                {"shortname": "php8.2", "image": "docker-registry.tools.wmflabs.org/toolforge-php82-sssd-web:latest"},
                {"shortname": "php8.4", "image": "docker-registry.svc.toolforge.org/toolforge-php84-sssd-web:latest"},
                {
                    "shortname": "python3.11",
                    "image": "docker-registry.tools.wmflabs.org/toolforge-python311-sssd-web:latest",
                },
                {
                    "shortname": "python3.13",
                    "image": "docker-registry.svc.toolforge.org/toolforge-python313-sssd-web:latest",
                },
                {"shortname": "ruby3.1", "image": "docker-registry.tools.wmflabs.org/toolforge-ruby31-sssd-web:latest"},
                {"shortname": "ruby3.3", "image": "docker-registry.svc.toolforge.org/toolforge-ruby33-sssd-web:latest"},
                {"shortname": "tcl8.6", "image": "docker-registry.tools.wmflabs.org/toolforge-tcl86-sssd-web:latest"},
                {
                    "shortname": "tool-copy-svg-langs/tool-copy-svg-langs:latest",
                    "image": "tools-harbor.wmcloud.org/tool-copy-svg-langs/tool-copy-svg-langs:latest@sha256:ff028432a2df0823c4ac082749f5c132ab7d5d8b696bcea595aae07c5defbad1",
                },
                {"shortname": "trixie", "image": "docker-registry.svc.toolforge.org/toolforge-trixie-web-sssd:latest"},
            ],
        }
        return ImagesResponse.load(data)

    def quotas(self) -> QuotaResponse:
        """GET /jobs/v1/tool/{tool}/quotas: ``{"quota": {"categories": [...]}, "messages"}``."""
        data = {
            "quota": {
                "categories": [
                    {
                        "name": "Running jobs",
                        "items": [
                            {"name": "Total running jobs at once (Kubernetes pods)", "used": "2", "limit": "16"},
                            {"name": "Running one-off and cron jobs", "used": "0", "limit": "15"},
                            {"name": "CPU", "used": "6.0", "limit": "16.0"},
                            {"name": "Memory", "used": "4.0Gi", "limit": "8.0Gi"},
                        ],
                    },
                    {
                        "name": "Per-job limits",
                        "items": [
                            {"name": "CPU", "limit": "3.0", "used": "—"},
                            {"name": "Memory", "limit": "6.0Gi", "used": "—"},
                        ],
                    },
                    {
                        "name": "Job definitions",
                        "items": [
                            {"name": "Cron jobs", "limit": "50", "used": "1"},
                            {"name": "Continuous jobs (including web services)", "limit": "16", "used": "1"},
                        ],
                    },
                ]
            },
            "messages": {"info": [], "warning": [], "error": []},
        }
        return QuotaResponse.load(data)

    def list_jobs(self, include_unset: bool | None = None) -> JobListResponse:
        """GET /jobs/v1/tool/{tool}/jobs: ``{"jobs": [Job, ...], "messages"}``.

        ``include_unset``: when unset or True the API includes all the fields,
        also those that were not passed on job creation.
        """
        data = {
            "jobs": [self.simple_job()],
            "messages": {"info": [], "warning": [], "error": []},
        }
        return JobListResponse.load(data)

    def create_job(self, data: dict[str, Any]) -> JobResponse:
        """POST /jobs/v1/tool/{tool}/jobs: create a job, returns ``{"job": Job, "messages"}``."""
        result = self._json(
            "POST",
            self.api._tool_path("/jobs"),
            json=data,
        )
        return JobResponse.load(result)

    def update_job(self, data: dict[str, Any]) -> UpdateResponse:
        """PATCH /jobs/v1/tool/{tool}/jobs: update or create a job, ``{"messages", "job_changed"}``."""
        result = self._json(
            "PATCH",
            self.api._tool_path("/jobs"),
            json=data,
        )
        return UpdateResponse.load(result)

    def flush_jobs(self) -> MessagesResponse:
        """DELETE /jobs/v1/tool/{tool}/jobs: delete ALL jobs of the tool, ``{"messages"}``."""
        data = self._json(
            "DELETE",
            self.api._tool_path("/jobs"),
        )
        return MessagesResponse.load(data)

    # ------------------------------------------------------------------
    # Per jobs endpoints
    # ------------------------------------------------------------------

    def show_job(self, job_id: str | int) -> JobResponse:
        """GET /jobs/v1/tool/{tool}/jobs/{id}: ``{"job": Job, "messages"}``. 404 if it does not exist."""
        data = {
            "job": self.simple_job(job_id),
            "messages": {"info": [], "warning": [], "error": []},
        }
        return JobResponse.load(data)

    def delete_job(self, job_id: str | int) -> MessagesResponse:
        """DELETE /jobs/v1/tool/{tool}/jobs/{id}: ``{"messages"}``. 404 if it does not exist."""
        data = self._json(
            "DELETE",
            self.api._tool_path(self._job_path(job_id)),
        )
        return MessagesResponse.load(data)

    def get_logs(self, job_id: str | int) -> str:
        """GET /jobs/v1/tool/{tool}/jobs/{id}/logs: the logs as plain text (``text/plain``).

        The endpoint takes no query parameters, so the lines cannot be limited here.
        """
        response = self._send(
            "GET",
            self.api._tool_path(f"{self._job_path(job_id)}/logs"),
        )
        return response.text

    def restart_job(
        self,
        job_id: str | int,
    ) -> MessagesResponse:
        """POST /jobs/v1/tool/{tool}/jobs/{id}/restart: ``{"messages"}`` (a cronjob runs right now)."""
        data = self._json(
            "POST",
            self.api._tool_path(f"{self._job_path(job_id)}/restart"),
        )
        return MessagesResponse.load(data)

    def healthcheck(self) -> Any:
        return self.api.healthcheck()

    def metrics(self) -> Any:
        return self.api.metrics()

    def redact(self, text: str) -> Any:
        return self.api.redact(text)

    def simple_job(self, job_id: str | int = "update"):
        return {
            "name": job_id,
            "imagename": "python3.13",
            "mount": "all",
            "memory": "0.5Gi",
            "cpu": "0.1",
            "emails": "none",
            "image": "python3.13",
            "image_state": "stable",
            "status_short": "Failed",
            "status_long": 'Last run at 2026-11-03T22: 46: 26Z. Pod in "Failed" phase. State "terminated". Reason "Error". Started at "2026-11-03T22: 46: 30Z". Finished at "2026-11-03T22: 46: 30Z". Exit code "127".',
            "filelog": True,
            "filelog_stdout": "/data/project/z/update.out",
            "filelog_stderr": "/data/project/z/update.err",
            "cmd": "~/shs/update.shz",
            "job_type": "one-off",
            "retry": 0,
            "status": {
                "short": "failed",
                "duration": "3s",
                "up_to_date": True,
                "messages": ["exitcode 127"],
            },
        }


__all__ = [
    "ToolforgeJobsTestsService",
]
