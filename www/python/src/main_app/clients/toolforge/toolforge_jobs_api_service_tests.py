""" """

from __future__ import annotations

import copy
import logging
import re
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
from .toolforge_api_types import (
    ImagesResponse,
    MessagesResponse,
    QuotaResponse,
    ResponseMessages,
    UpdateResponse,
)
from .toolforge_jobs_api_service import ToolforgeApiError

logger = logging.getLogger(__name__)

NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?([.][a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
JOB_TYPES = {"one-off", "scheduled", "continuous", "webservice"}


class MockJobs:
    TOOL = "z"

    def _base(self, name: str, job_type: str, image: str = "python3.13", **extra) -> dict:
        """Build the fields shared by every job type."""
        job = {
            "name": name,
            "imagename": image,
            "image": image,
            "image_state": "stable",
            "mount": "all",
            "memory": "0.5Gi",
            "cpu": "0.1",
            "emails": "none",
            "job_type": job_type,
            "filelog": False,
            "filelog_stdout": None,
            "filelog_stderr": None,
        }
        job.update(extra)
        return job

    def _status(self, short: str, long: str, duration: str, messages=None, up_to_date=True, **extra) -> dict:
        """Build the status block; `status_short`/`status_long` are derived by the caller."""
        return {
            "short": short,
            "duration": duration,
            "up_to_date": up_to_date,
            "messages": messages or [],
            **extra,
        }

    def _with_logs(self, name: str) -> dict:
        return {
            "filelog": True,
            "filelog_stdout": f"/data/project/{self.TOOL}/{name}.out",
            "filelog_stderr": f"/data/project/{self.TOOL}/{name}.err",
        }

    # ------------------------------------------------------------------
    # One-off jobs
    # ------------------------------------------------------------------
    def one_off_jobs(self) -> list[dict]:
        jobs = []

        # Failed (same as the original "update" job)
        jobs.append(
            self._base(
                "update",
                "one-off",
                cmd="~/shs/update.shz",
                retry=0,
                status_short="Failed",
                status_long='Last run at 2026-11-03T22:46:26Z. Pod in "Failed" phase. State "terminated". Reason "Error". Exit code "127".',
                status=self._status("failed", "", "3s", ["exitcode 127"]),
                **self._with_logs("update"),
            )
        )

        # Succeeded
        jobs.append(
            self._base(
                "import-data",
                "one-off",
                image="python3.13",
                cmd="python3 import.py --full",
                retry=0,
                status_short="Completed",
                status_long='Last run at 2026-11-03T20:10:00Z. Pod in "Succeeded" phase. Exit code "0".',
                status=self._status("succeeded", "", "4m12s"),
                **self._with_logs("import-data"),
            )
        )

        # Running
        jobs.append(
            self._base(
                "rebuild-index",
                "one-off",
                image="python3.13",
                memory="2Gi",
                cpu="1",
                cmd="python3 rebuild.py",
                retry=2,
                status_short="Running",
                status_long="Running since 2 minutes ago.",
                status=self._status("running", "", "2m3s"),
                **self._with_logs("rebuild-index"),
            )
        )

        # Pending (waiting for scheduling)
        jobs.append(
            self._base(
                "pending-job",
                "one-off",
                image="node22",
                cmd="node build.js",
                status_short="Pending",
                status_long="Waiting to be scheduled.",
                status=self._status("pending", "", "15s", ["scheduling", "initializing"]),
            )
        )

        # Unknown status
        jobs.append(
            self._base(
                "ghost-job",
                "one-off",
                image="php8.4",
                cmd="php run.php",
                status_short="Unknown",
                status_long="Unable to determine job status.",
                status=self._status("unknown", "", "0s"),
            )
        )

        # Failed: out of memory, with retries
        jobs.append(
            self._base(
                "oom-killed",
                "one-off",
                memory="256Mi",
                cpu="0.2",
                cmd="python3 heavy.py",
                retry=3,
                status_short="Failed",
                status_long='Pod in "Failed" phase. Reason "OOMKilled". Exit code "137".',
                status=self._status("failed", "", "41s", ["OOMKilled", "exitcode 137"]),
                **self._with_logs("oom-killed"),
            )
        )

        # Deprecated image + out-of-date definition
        jobs.append(
            self._base(
                "legacy-job",
                "one-off",
                image="python3.9",
                image_state="deprecated",
                cmd="python3 old.py",
                status_short="Completed",
                status_long='Pod in "Succeeded" phase. Exit code "0".',
                status=self._status("succeeded", "", "9s", up_to_date=False),
            )
        )

        # Edge case: null resources, no mount, all emails
        jobs.append(
            self._base(
                "no-resources",
                "one-off",
                image="bookworm",
                memory=None,
                cpu=None,
                mount="none",
                emails="all",
                cmd="bash -c 'echo hello'",
                status_short="Completed",
                status_long='Pod in "Succeeded" phase.',
                status=self._status("succeeded", "", "1s"),
            )
        )

        return jobs

    # ------------------------------------------------------------------
    # Scheduled jobs
    # ------------------------------------------------------------------
    def scheduled_jobs(self) -> list[dict]:
        jobs = []

        # Healthy scheduled job
        jobs.append(
            self._base(
                "hourly-sync",
                "scheduled",
                cmd="python3 sync.py",
                schedule="@hourly",
                schedule_actual="15 * * * *",
                retry=1,
                timeout=120,
                emails="onfailure",
                status_short="Running",
                status_long="Last schedule time: 2026-12-02T10:15:00Z. Next run in 40 minutes.",
                status=self._status(
                    "running",
                    "",
                    "2h10m",
                    previous_schedule="2026-12-02T10:15:00Z",
                    next_schedule="2026-12-02T11:15:00Z",
                ),
                **self._with_logs("hourly-sync"),
            )
        )

        # Last run failed
        jobs.append(
            self._base(
                "nightly-report",
                "scheduled",
                cmd="./report.sh",
                schedule="0 3 * * *",
                schedule_actual="0 3 * * *",
                retry=0,
                timeout=600,
                status_short="Failed",
                status_long='Last run at 2026-12-02T03:00:00Z. Reason "Error". Exit code "1".',
                status=self._status(
                    "failed",
                    "",
                    "9h",
                    ["exitcode 1"],
                    previous_schedule="2026-12-02T03:00:00Z",
                    next_schedule="2026-12-03T03:00:00Z",
                ),
                **self._with_logs("nightly-report"),
            )
        )

        # Last run succeeded
        jobs.append(
            self._base(
                "weekly-cleanup",
                "scheduled",
                image="python3.13",
                cmd="python3 cleanup.py",
                schedule="@weekly",
                schedule_actual="42 1 * * 3",
                timeout=None,
                status_short="Completed",
                status_long='Last run at 2026-12-02T01:42:00Z. Pod in "Succeeded" phase.',
                status=self._status(
                    "succeeded",
                    "",
                    "5d",
                    previous_schedule="2026-12-02T01:42:00Z",
                    next_schedule="2026-12-09T01:42:00Z",
                ),
            )
        )

        # Never ran yet
        jobs.append(
            self._base(
                "never-ran",
                "scheduled",
                image="node22",
                cmd="node task.js",
                schedule="*/15 * * * *",
                schedule_actual="*/15 * * * *",
                retry=5,
                timeout=30,
                status_short="Pending",
                status_long="Waiting for the first schedule.",
                status=self._status(
                    "pending",
                    "",
                    "0s",
                    next_schedule="2026-12-02T10:30:00Z",
                ),
            )
        )

        # Timed out, deprecated image
        jobs.append(
            self._base(
                "timeout-job",
                "scheduled",
                image="python3.9",
                image_state="deprecated",
                cmd="python3 slow.py",
                schedule="@daily",
                schedule_actual="7 0 * * *",
                timeout=5,
                status_short="Failed",
                status_long='Reason "DeadlineExceeded".',
                status=self._status(
                    "failed",
                    "",
                    "1d",
                    ["DeadlineExceeded"],
                    up_to_date=False,
                    previous_schedule="2026-12-02T00:07:00Z",
                    next_schedule="2026-12-03T00:07:00Z",
                ),
            )
        )

        return jobs

    # ------------------------------------------------------------------
    # Continuous jobs
    # ------------------------------------------------------------------
    def continuous_jobs(self) -> list[dict]:
        jobs = []

        # Running bot
        jobs.append(
            self._base(
                "bot-runner",
                "continuous",
                cmd="python3 bot.py",
                continuous=True,
                replicas=1,
                port=None,
                port_protocol="tcp",
                publish=None,
                health_check=None,
                status_short="Running",
                status_long="Running for 14 days.",
                status=self._status("running", "", "14d3h"),
                **self._with_logs("bot-runner"),
            )
        )

        # Published API with HTTP health check, multiple replicas
        jobs.append(
            self._base(
                "api-server",
                "continuous",
                image="python3.13",
                cmd="gunicorn app:app",
                continuous=True,
                replicas=3,
                port=8080,
                port_protocol="tcp",
                publish="/",
                memory="1Gi",
                cpu="0.5",
                health_check={"type": "http", "path": "/healthz"},
                status_short="Running",
                status_long="Running for 2 days.",
                status=self._status("running", "", "2d1h"),
            )
        )

        # Crash looping with script health check
        jobs.append(
            self._base(
                "crash-loop",
                "continuous",
                image="node22",
                cmd="node server.js",
                continuous=True,
                replicas=1,
                port=3000,
                port_protocol="tcp",
                publish="/",
                health_check={"type": "script", "script": "test -e /tmp/everything_is_ok"},
                status_short="Failed",
                status_long='Pod in "CrashLoopBackOff". Restarted 12 times.',
                status=self._status("failed", "", "7m", ["CrashLoopBackOff", "exitcode 1"]),
                **self._with_logs("crash-loop"),
            )
        )

        # UDP port, starting up
        jobs.append(
            self._base(
                "udp-listener",
                "continuous",
                image="bookworm",
                cmd="./listen.sh",
                continuous=True,
                replicas=2,
                port=5353,
                port_protocol="udp",
                publish=None,
                health_check=None,
                status_short="Pending",
                status_long="Waiting for the pod to start.",
                status=self._status("pending", "", "8s", ["initializing"]),
            )
        )

        # Unknown, out-of-date
        jobs.append(
            self._base(
                "drifted-job",
                "continuous",
                image="php8.4",
                cmd="php worker.php",
                continuous=True,
                replicas=1,
                port=None,
                port_protocol="tcp",
                status_short="Unknown",
                status_long="Job definition differs from the running resource.",
                status=self._status("unknown", "", "1h", up_to_date=False),
            )
        )

        return jobs

    # ------------------------------------------------------------------
    # Webservice jobs
    # ------------------------------------------------------------------
    def webservice_jobs(self) -> list[dict]:
        jobs = []

        # Default webservice (name defaults to "webservice", empty cmd)
        jobs.append(
            self._base(
                "webservice",
                "webservice",
                image="python3.13",
                cmd="/usr/bin/webservice-runner --type uwsgi-python --port $PORT",
                port=8000,
                replicas=1,
                health_check=None,
                status_short="Running",
                status_long="Last run at 2026-12-20T06:12:37Z. Pod in 'Running' phase. State 'running'. Started at '2026-12-20T06:12:43Z'.",
                status=self._status("running", "", "30d"),
                **self._with_logs("webservice"),
            )
        )

        # Custom webservice with health check, down
        jobs.append(
            self._base(
                "webservice-v2",
                "webservice",
                image="node22",
                cmd="npm start",
                port=3000,
                replicas=2,
                memory="1Gi",
                cpu="1",
                health_check={"type": "http", "path": "/healthz"},
                status_short="Failed",
                status_long="Health check failed: HTTP 503.",
                status=self._status("failed", "", "5m", ["health check failed"]),
            )
        )

        return jobs

    # ------------------------------------------------------------------
    def all_jobs(self) -> list[dict]:
        """Return every mock job, with `update` first."""
        return self.one_off_jobs() + self.scheduled_jobs() + self.continuous_jobs() + self.webservice_jobs()


class MockApiError(Exception):
    """Mimics an HTTP error from the API (400/401/404) with the standard messages body."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.body = {"info": [], "warning": [], "error": [message]}


def _messages(info=None, warning=None, error=None) -> dict[str, list[str]]:
    return {"info": info or [], "warning": warning or [], "error": error or []}


class MockJobsApi:
    def __init__(self) -> None:
        # Keyed by job name so lookups/deletes are O(1) and names stay unique
        self._jobs: dict[str, dict[str, Any]] = {j["name"]: j for j in MockJobs().all_jobs()}

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @property
    def all_jobs(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(j) for j in self._jobs.values()]

    @staticmethod
    def _infer_job_type(data: dict[str, Any]) -> str:
        if data.get("job_type"):
            return data["job_type"]
        if data.get("schedule"):
            return "scheduled"
        if data.get("continuous"):
            return "continuous"
        return "one-off"

    def _validate(self, data: dict[str, Any]) -> str:
        """Return the job type or raise a 400 like the real API would."""
        name = data.get("name") or ("webservice" if data.get("job_type") == "webservice" else None)
        if not name:
            raise MockApiError(400, "Missing required field: name")
        if len(name) > 52 or not NAME_RE.match(name):
            raise MockApiError(400, f"Invalid job name: {name!r}")
        if not data.get("imagename"):
            raise MockApiError(400, "Missing required field: imagename")
        job_type = self._infer_job_type(data)
        if job_type not in JOB_TYPES:
            raise MockApiError(400, f"Invalid job_type: {job_type!r}")
        if job_type != "webservice" and not data.get("cmd"):
            raise MockApiError(400, "Missing required field: cmd")
        if job_type == "scheduled" and not data.get("schedule"):
            raise MockApiError(400, "Missing required field: schedule")
        return job_type

    def _build_defined_job(self, data: dict[str, Any], job_type: str) -> dict[str, Any]:
        """Turn a New*Job payload into a Defined*Job as the API would return it."""
        name = data.get("name") or "webservice"
        image = data["imagename"]
        job: dict[str, Any] = {
            "name": name,
            "imagename": image,
            "image": image,
            "image_state": "stable",
            "mount": data.get("mount", "all"),
            "memory": data.get("memory"),
            "cpu": data.get("cpu"),
            "emails": data.get("emails", "none"),
            "job_type": job_type,
            "cmd": data.get("cmd", ""),
            "status_short": "Pending",
            "status_long": "Waiting to be scheduled.",
            "status": {
                "short": "pending",
                "duration": "0s",
                "up_to_date": True,
                "messages": ["scheduling"],
            },
        }
        if job_type != "webservice":
            job["filelog"] = data.get("filelog", False)
            job["filelog_stdout"] = data.get("filelog_stdout")
            job["filelog_stderr"] = data.get("filelog_stderr")
        if job_type in ("one-off", "scheduled"):
            job["retry"] = data.get("retry", 0)
        if job_type == "scheduled":
            job["schedule"] = data["schedule"]
            job["schedule_actual"] = data["schedule"]  # a real API normalizes aliases like @hourly
            job["timeout"] = data.get("timeout")
            job["status"].update({"previous_schedule": None, "next_schedule": None})
        if job_type == "continuous":
            job.update(
                continuous=True,
                replicas=data.get("replicas", 1),
                port=data.get("port"),
                port_protocol=data.get("port_protocol", "tcp"),
                publish=data.get("publish"),
                health_check=data.get("health_check"),
            )
        if job_type == "webservice":
            job.update(
                port=data.get("port", 8000),
                replicas=data.get("replicas", 1),
                health_check=data.get("health_check"),
            )
        return job


class ToolforgeJobsTestsService(MockJobsApi):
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
        super().__init__()
        self.all_jobs_by_name = {x["name"]: x for x in self.all_jobs}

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
                    "shortname": "python3.13",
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
        """GET /jobs/v1/tool/{tool}/jobs: ``{"jobs": [Job, ...], "messages"}``."""
        jobs = self.all_jobs
        if include_unset is False:
            # Drop fields that were never set (None values), as the real API does
            jobs = [{k: v for k, v in j.items() if v is not None} for j in jobs]
        data = {"jobs": jobs, "messages": _messages()}
        return JobListResponse.load(data)

    def create_job(self, data: dict[str, Any]) -> JobResponse:
        """POST /jobs/v1/tool/{tool}/jobs: create a job, returns ``{"job": Job, "messages"}``."""
        job_type = self._validate(data)
        name = data.get("name") or "webservice"
        if name in self._jobs:
            raise MockApiError(400, f"A job with the name '{name}' already exists")
        job = self._build_defined_job(data, job_type)
        self._jobs[name] = job
        result = {"job": copy.deepcopy(job), "messages": _messages(info=[f"Job '{name}' created"])}
        return JobResponse.load(result)

    def update_job(self, data: dict[str, Any]) -> UpdateResponse:
        """PATCH /jobs/v1/tool/{tool}/jobs: update or create a job, ``{"messages", "job_changed"}``."""
        job_type = self._validate(data)
        name = data.get("name") or "webservice"
        new_job = self._build_defined_job(data, job_type)
        old_job = self._jobs.get(name)
        # Only compare the user-settable fields, ignoring runtime status
        ignore = {"status", "status_short", "status_long", "image_state"}
        changed = old_job is None or any(old_job.get(k) != v for k, v in new_job.items() if k not in ignore)
        if changed:
            self._jobs[name] = new_job
        result = {
            "messages": _messages(info=[f"Job '{name}' {'updated' if changed else 'unchanged'}"]),
            "job_changed": changed,
        }
        return UpdateResponse.load(result)

    def flush_jobs(self) -> MessagesResponse:
        """DELETE /jobs/v1/tool/{tool}/jobs: delete ALL jobs of the tool, ``{"messages"}``."""
        count = len(self._jobs)
        self._jobs.clear()
        data = {"messages": _messages(info=[f"Flushed {count} jobs"])}
        return MessagesResponse.load(data)

    def delete_job(self, job_id: str | int) -> MessagesResponse:
        """DELETE /jobs/v1/tool/{tool}/jobs/{id}: ``{"messages"}``. 404 if it does not exist."""
        if str(job_id) not in self._jobs:
            raise MockApiError(404, f"Job '{job_id}' does not exist")
        del self._jobs[str(job_id)]
        data = {"messages": _messages(info=[f"Job '{job_id}' deleted"])}
        return MessagesResponse.load(data)

    def restart_job(self, job_id: str | int) -> MessagesResponse:
        """POST /jobs/v1/tool/{tool}/jobs/{id}/restart: ``{"messages"}`` (a cronjob runs right now)."""
        job = self._jobs.get(str(job_id))
        if job is None:
            raise MockApiError(404, f"Job '{job_id}' does not exist")
        # Reset the runtime status to a freshly started one
        job["status_short"] = "Running"
        job["status_long"] = "Running since a few seconds ago."
        job["status"] = {**job["status"], "short": "running", "duration": "1s", "messages": []}
        data = {"messages": _messages(info=[f"Job '{job_id}' restarted"])}
        return MessagesResponse.load(data)

    def healthcheck(self) -> dict[str, Any]:
        """GET /jobs/v1/healthz."""
        return {"health": {"status": "OK", "message": "Service is healthy"}, "messages": _messages()}

    def metrics(self) -> str:
        """GET /jobs/v1/metrics: Prometheus text format."""
        return (
            "# HELP jobs_api_jobs_total Number of jobs defined.\n"
            "# TYPE jobs_api_jobs_total gauge\n"
            f"jobs_api_jobs_total {len(self._jobs)}\n"
        )

    def show_job(self, job_id: str | int) -> JobResponse:
        """GET /jobs/v1/tool/{tool}/jobs/{id}: ``{"job": Job, "messages"}``. 404 if it does not exist."""
        job = self.all_jobs_by_name.get(job_id)
        data = {
            "job": job,
            "messages": {"info": [], "warning": [], "error": []},
        }
        return JobResponse.load(data)

    def get_logs(self, job_id: str | int) -> str:
        """GET /jobs/v1/tool/{tool}/jobs/{id}/logs: the logs as plain text (``text/plain``).

        The endpoint takes no query parameters, so the lines cannot be limited here.
        """
        return "response.text"

    def redact(self, text: str) -> Any:
        return text


__all__ = [
    "ToolforgeJobsTestsService",
]
