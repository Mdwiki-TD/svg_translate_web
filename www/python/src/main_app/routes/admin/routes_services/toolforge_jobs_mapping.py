""" """

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ....api_services.clients.toolforge.toolforge_jobs_types import Image, Quota, ToolForgeJob

logger = logging.getLogger(__name__)

# (text, category) pair, ready to be passed to flask.flash by the view.
Message = tuple[str, str]

DEFAULT_LOG_LINES = 200
MAX_LOG_LINES = 2000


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
class ImagesPage:
    """Available container images returned by the Toolforge Jobs API."""

    images: list[Image] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)
    error: bool = False


@dataclass
class QuotasPage:
    """Quota categories returned by the Toolforge Jobs API."""

    quota: Quota | None = None
    messages: list[Message] = field(default_factory=list)
    error: bool = False


@dataclass
class CreateJobPage:
    """Data required to render the create-job form."""

    images: list[Image] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)
    error: bool = False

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
    redirect_job_id: str | None = None


__all__ = [
    "CreateJobPage",
    "DEFAULT_LOG_LINES",
    "ImagesPage",
    "MAX_LOG_LINES",
    "QuotasPage",
    "JobActionResult",
    "JobDetailPage",
    "JobLogsPage",
    "JobsPage",
]
