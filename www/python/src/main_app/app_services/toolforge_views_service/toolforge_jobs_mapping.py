""" """

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ...api_services.clients.toolforge.toolforge_api_jobs_types import ToolForgeJob
from ...api_services.clients.toolforge.toolforge_api_types import Image
from .toolforge_mapping import (
    Message,
)

from .toolforge_jobs_forms import job_to_form_values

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


@dataclass
class JobFormPage:
    """Data of the new/edit job form."""

    job_id: str | None = None  # set when editing an existing job
    values: dict[str, str] = field(default_factory=lambda: {"job_type": "one-off"})
    images: list[str] = field(default_factory=list)  # short names for the image suggestions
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
        images: list[str],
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

        page.values = job_to_form_values(job)
        page.error = False
        return page


@dataclass
class LoadEntry:
    """One row of the load-YAML page: a job of the file, or a job that would be deleted."""

    label: str
    job_type: str = ""
    action: str = "update"  # create / update / delete
    result: str = ""  # after Apply: created / updated / unchanged / deleted / failed / skipped
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)  # messages of the API, after Apply
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def invalid(self) -> bool:
        return bool(self.errors)


@dataclass
class JobsLoadPage:
    """Data of the load-YAML page (preview and result of Apply)."""

    text: str = ""
    delete_missing: bool = False
    entries: list[LoadEntry] = field(default_factory=list)
    deletions: list[LoadEntry] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # problems of the file itself
    messages: list[Message] = field(default_factory=list)
    previewed: bool = False
    applied: bool = False
    ok: bool = False  # the file is valid and the current jobs could be read

    @property
    def can_apply(self) -> bool:
        return self.previewed and self.ok and not self.applied and bool(self.entries)

    @property
    def rows(self) -> list[LoadEntry]:
        return [*self.entries, *self.deletions]


__all__ = [
    "DEFAULT_LOG_LINES",
    "MAX_LOG_LINES",
    "STATUS_ORDER",
    "STATUS_RANK",
    "CreateJobPage",
    "JobActionResult",
    "JobDetailPage",
    "JobLogsPage",
    "JobsPage",
    "JobsLoadPage",
    "JobFormPage",
    "LoadEntry",
    "Message",
]
