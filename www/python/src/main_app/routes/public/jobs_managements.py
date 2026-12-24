"""Shared job route handlers and MethodViews used by both admin and public job blueprints."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...core.auth.current_user_resolver import CurrentUserResolver
from ...database import db_session
from ...database.exceptions import DuplicateRecordError
from ...database.models import JobRecord
from ...database.services import JobsDbService, SettingsDbService
from ...jobs.jobs_files_service import JobFilesService
from ...jobs.jobs_lifetime.jobs_canceller import JobCanceller
from ...jobs.jobs_lifetime.jobs_starter import JobStarter
from .routes_utils import RequestContextHelper

logger = logging.getLogger(__name__)


# (text, category) pair, ready to be passed to flask.flash by the view.
Message = tuple[str, str]


@dataclass
class JobsManagementsResult:
    """Result of a job management operation."""

    messages: list[Message] = field(default_factory=list)
    redirect_endpoint: str = ""
    job_id: int | None = None


class JobsManagements:
    """Helper service for core job logic across view classes."""

    def __init__(
        self,
        bp_name: str,
        jobs_dir: Path,
        details_layout: str = "",
        jobs_service: JobsDbService | None = None,
        settings_service: SettingsDbService | None = None,
    ) -> None:
        self.bp_name = bp_name
        self.details_layout = details_layout
        self.jobs_service = jobs_service or JobsDbService(session=db_session)
        self.settings_service = settings_service or SettingsDbService(session=db_session)
        self.jobs_files_service = JobFilesService(jobs_dir=jobs_dir)
        self.jobs_canceller = JobCanceller(
            jobs_service=self.jobs_service,
            jobs_files_service=self.jobs_files_service,
        )
        self.user = CurrentUserResolver.get_current_user()

    def can_manage_job(self, job_username: str, user: Any) -> bool:
        """Check if the current user can manage (cancel/delete) a job."""
        if not user:
            return False

        if getattr(user, "is_active_admin", False):
            return True

        if job_username and job_username == user.username:
            return True
        return False

    def start_job_handler(
        self,
        job_type: str,
        args: dict[str, Any],
        check_can_run_bg_jobs: bool = False,
        form_data: dict[str, Any] | None = None,
    ) -> JobsManagementsResult:
        """Start a job and return a structured result."""
        if not self.user:
            return JobsManagementsResult(
                messages=[("You must be logged in to manage jobs.", "danger")],
            )

        if check_can_run_bg_jobs and not RequestContextHelper.can_run_bg_jobs(self.user):
            return JobsManagementsResult(
                messages=[("You do not have permission to run background jobs.", "danger")],
            )

        try:
            auth_payload = RequestContextHelper.load_auth_payload(self.user)
        except Exception:
            logger.exception("Failed to load auth payload")
            return JobsManagementsResult(
                messages=[("Failed to load auth payload. Please try again.", "danger")],
            )

        try:
            job_id = JobStarter().start(auth_payload, job_type, args, form_data)
        except DuplicateRecordError:  # pragma: no cover - kept for safety
            logger.warning(
                "User '%s' attempted to start duplicate job type '%s'",
                getattr(self.user, "username", "N/A"),
                job_type,
            )
            return JobsManagementsResult(
                messages=[("A job of this type is already running. Please wait for it to complete.", "warning")],
            )
        except Exception:
            logger.exception("Failed to start job")
            return JobsManagementsResult(
                messages=[("Failed to start job. Please try again.", "danger")],
            )

        return JobsManagementsResult(
            messages=[(f"Job {job_id} started to {job_type}.", "success")],
            job_id=job_id,
        )

    def cancel_job_handler(self, job_id: int, job_type: str) -> JobsManagementsResult:
        """Cancel a running job and return a structured result."""

        if not self.user:
            return JobsManagementsResult(
                messages=[("You must be logged in to manage jobs.", "danger")],
                redirect_endpoint="job_detail",
                job_id=job_id,
            )

        try:
            job = self.jobs_service.get_job(job_id, job_type)
        except LookupError:
            return JobsManagementsResult(
                messages=[("Job not found.", "warning")],
                redirect_endpoint="jobs_list",
            )

        if not self.can_manage_job(job.username, self.user):
            return JobsManagementsResult(
                messages=[("You don't have permission to cancel this job.", "danger")],
                redirect_endpoint="job_detail",
                job_id=job_id,
            )

        messages: list[Message] = []
        try:
            if self.jobs_canceller.cancel(job_id, job_type, job):
                messages.append((f"Job {job_id} cancellation requested.", "success"))
            else:
                messages.append((f"Job {job_id} is not running or already cancelled.", "warning"))
        except Exception:
            logger.exception("Failed to cancel job")
            messages.append((f"Failed to cancel job {job_id}", "danger"))

        return JobsManagementsResult(
            messages=messages,
            redirect_endpoint="job_detail",
            job_id=job_id,
        )

    def delete_job_handler(self, job_id: int, job_type: str) -> JobsManagementsResult:
        """Delete a job by ID and job type and return a structured result."""
        if not self.user:
            return JobsManagementsResult(
                messages=[("You must be logged in to manage jobs.", "danger")],
                redirect_endpoint="job_detail",
                job_id=job_id,
            )

        try:
            job = self.jobs_service.get_job(job_id, job_type)
        except LookupError:
            return JobsManagementsResult(
                messages=[("Job not found.", "warning")],
                redirect_endpoint="jobs_list",
            )

        if not self.can_manage_job(job.username, self.user):
            return JobsManagementsResult(
                messages=[("You don't have permission to delete this job.", "danger")],
                redirect_endpoint="job_detail",
                job_id=job_id,
            )

        messages: list[Message] = []
        try:
            if self.jobs_canceller.cancel(job_id, job_type, job):
                logger.info("Cancelled running job %s before deletion", job_id)

            if self.jobs_service.delete_job_by_id_and_type(job_id, job_type):
                messages.append((f"Job {job_id} deleted successfully.", "success"))
            else:
                messages.append((f"Failed to delete job {job_id}", "danger"))
        except Exception:
            logger.exception("Failed to delete job")
            messages.append((f"Failed to delete job {job_id}", "danger"))

        return JobsManagementsResult(
            messages=messages,
            redirect_endpoint="jobs_list",
        )

    def mark_as_completed_handler(self, job_id: int, job_type: str) -> JobsManagementsResult:
        """Mark job as completed and return a structured result."""
        if not self.user:
            return JobsManagementsResult(
                messages=[("You must be logged in to manage jobs.", "danger")],
                job_id=job_id,
            )

        try:
            job = self.jobs_service.get_job(job_id, job_type)
        except LookupError:
            return JobsManagementsResult(
                messages=[("Job not found.", "warning")],
                redirect_endpoint="job_detail",
                job_id=job_id,
            )

        if not self.can_manage_job(job.username, self.user):
            return JobsManagementsResult(
                messages=[("You don't have permission to change job stats.", "danger")],
                redirect_endpoint="job_detail",
                job_id=job_id,
            )

        messages: list[Message] = []
        try:
            self.jobs_service.mark_as_completed(job)
        except Exception:
            messages.append((f"Can't mark job {job_id} as completed.", "danger"))

        return JobsManagementsResult(
            messages=messages,
            redirect_endpoint="job_detail",
            job_id=job_id,
        )

    # ================================
    # Jobs handlers
    # ================================

    def jobs_list_handler(self, job_type: str, limit: int = 100) -> list[JobRecord]:
        """return jobs list for job type."""
        try:
            jobs = self.jobs_service.list_jobs(
                limit=limit,
                job_type=job_type,
            )
        except Exception:  # pragma: no cover - defensive guard
            logger.exception("Unable to load jobs list.")
            jobs = []

        return jobs

    def job_details_handler(self, job: JobRecord) -> dict[str, Any]:
        """
        Render the job detail page for any job type.
        """
        # Load job result if available
        result_data = {}

        if job.result_file:
            result_data = self.jobs_files_service.load_result(job.result_file) or {}

        result_data.setdefault("summary", {})
        result_data.setdefault("errors", [])

        if not isinstance(result_data["errors"], list):
            result_data["errors"] = []

        if job.error_message:
            result_data["errors"].append({"error": job.error_message, "error_type": "DB error"})

        if result_data.get("error"):
            result_data["errors"].append(
                {
                    "error": result_data["error"],
                    "error_type": result_data.get("error_type") or "Error",
                }
            )

        return result_data

    def get_job_record(self, job_id: int, job_type: str) -> JobRecord | None:
        try:
            job = self.jobs_service.get_job(job_id, job_type)
        except LookupError:
            logger.error("Job not found: id=%s, type=%s", job_id, job_type)
            job = None
        return job


__all__ = [
    "JobsManagementsResult",
    "JobsManagements",
]
