""" """

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ...api_services.clients.toolforge.toolforge_api_jobs_types import ToolForgeJob
from ...api_services.clients.toolforge.toolforge_api_types import Image
from .job.validated_job import ALL_FIELDS
from .toolforge_mapping import (
    Message,
)

logger = logging.getLogger(__name__)

DEFAULT_LOG_LINES = 200
MAX_LOG_LINES = 2000

# Problems first: used to sort the jobs table and the status summary.
STATUS_ORDER = ("failed", "pending", "unknown", "running", "succeeded")
STATUS_RANK = {status: rank for rank, status in enumerate(STATUS_ORDER)}


@dataclass
class JobsPage:
    """Everything the jobs table template needs, plus messages to flash."""

    jobs: list[ToolForgeJob] = field(default_factory=list)
    status_summary: dict[str, int] = field(default_factory=dict)
    messages: list[Message] = field(default_factory=list)
    error: bool = False

    @property
    def total_jobs(self) -> int:
        """Return the total number of jobs."""
        return len(self.jobs)

    @property
    def job_types(self) -> list[str]:
        """Return the job types present in the list (for the type filter)."""
        return sorted({j.job_type for j in self.jobs if j.job_type})

    def to_context(self) -> dict[str, Any]:
        """Return the template context."""
        return {
            # "jobs": [j.rows() for j in self.jobs],
            "jobs": self.jobs,
            "status_summary": self.status_summary,
            "total_jobs": self.total_jobs,
            "error": self.error,
        }


@dataclass
class JobDetailPage:
    """Everything the single job template needs, plus messages to flash."""

    job_id: str
    job: ToolForgeJob | None = None
    messages: list[Message] = field(default_factory=list)
    error: bool = False

    def to_context(self) -> dict[str, Any]:
        """Return the template context."""

        return {
            "job_id": self.job_id,
            "job": self.job,
            "error": self.error,
        }


@dataclass
class JobLogsPage:
    """Everything the job logs template needs, plus messages to flash."""

    job_id: str
    logs: list[str] = field(default_factory=list)
    lines: int = DEFAULT_LOG_LINES
    total_lines: int = 0
    filelog: str = ""  # "stdout" / "stderr" / "" for the API logs
    messages: list[Message] = field(default_factory=list)
    error: bool = False

    @classmethod
    def read(cls, job_id: str, text: str, lines: int, filelog: str = "") -> JobLogsPage:
        """Keep the last ``lines`` lines of ``text``."""
        all_lines = text.splitlines()
        return cls(
            job_id=job_id,
            logs=all_lines[-lines:],
            lines=lines,
            total_lines=len(all_lines),
            filelog=filelog,
        )

    def to_context(self) -> dict[str, Any]:
        """Return the template context."""
        return {
            "job_id": self.job_id,
            "logs": self.logs,
            "lines": self.lines,
            "total_lines": self.total_lines,
            "filelog": self.filelog,
            "max_lines": MAX_LOG_LINES,
            "error": self.error,
        }


@dataclass
class JobActionResult:
    """Outcome of a job action (restart, delete)."""

    messages: list[Message] = field(default_factory=list)
    ok: bool = True
    redirect_endpoint: str = "jobs"
    saved_job: str | None = None


@dataclass
class JobFormPage:
    """Data of the new/edit job form."""

    job_id: str | None = None  # set when editing an existing job
    values: dict[str, str] = field(default_factory=lambda: {"job_type": "one-off"})
    images: list[Image] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)
    saved_job: str | None = None  # set after a successful save: the view redirects to it
    error: bool = False  # the form cannot be shown (the job to edit could not be loaded)

    @property
    def editing(self) -> bool:
        return self.job_id is not None

    @classmethod
    def form_page(
        cls,
        job_id: str | None,
        images: list[Image],
        messages: list[Message],
        invalid: Message | None,
        job: ToolForgeJob | None,
    ) -> JobFormPage:
        """Build the empty form, or the form prefilled with an existing job when ``job_id`` is given."""
        page = JobFormPage(job_id=job_id, images=images, messages=messages)
        if job_id is None:
            return page

        page.error = True  # until the job is loaded
        if invalid:
            page.messages.append(invalid)
            return page

        if job is None:
            page.messages.append((f"Job '{job_id}' was not found.", "danger"))
            return page

        page.values = cls.job_to_form_values(job)
        page.error = False
        return page

    @classmethod
    def job_to_form_values(cls, job: ToolForgeJob) -> dict[str, str]:
        """Values to prefill the edit form with (everything is a string)."""
        values: dict[str, str] = {}
        for key in ALL_FIELDS:
            if key in ("health_check", "filelog", "imagename"):
                continue
            value = getattr(job, key, None)
            if value is not None:
                values[key] = str(value)

        values["imagename"] = job.imagename or job.image or ""
        if job.filelog:
            values["filelog"] = "on"
        if job.health_check and job.health_check.type:
            values["health_check_type"] = job.health_check.type
            values["health_check_value"] = job.health_check.script or job.health_check.path or ""
        return values


__all__ = [
    "DEFAULT_LOG_LINES",
    "MAX_LOG_LINES",
    "STATUS_ORDER",
    "STATUS_RANK",
    "JobActionResult",
    "JobDetailPage",
    "JobLogsPage",
    "JobsPage",
    "JobFormPage",
    "Message",
]
