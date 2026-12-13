"""Base worker infrastructure with standardized lifecycle management."""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, TypeVar

from mwclient.client import Site
from sqlalchemy.orm.exc import StaleDataError

from ..clients.api_services import WikiSiteClient
from ..config import Settings, get_settings
from ..database import db_session
from ..database.services import SESSION_VAR, JobsDbService
from .jobs_files_service import JobFilesService
from .jobs_lifetime.jobs_canceller import JobCanceller
from .objects import JobsRunner
from .shared_objects import OneItem, SharedworkerObject, UpdaterOutcome
from .utils import generate_cancelled_file_name, generate_result_file_name

logger = logging.getLogger(__name__)


# Define a TypeVar bounded by SharedworkerObject
TResult = TypeVar("TResult", bound=SharedworkerObject)


class BaseObjectsJobWorker[TResult: SharedworkerObject](ABC):
    """Abstract base class for job workers with standardized lifecycle.

    This base class provides:
    - Standardized result structure initialization
    - Lifecycle management (start, run, finalize)
    - Exception handling at the worker level
    - Automatic job status updates
    - Result file generation and saving

    Subclasses must define:
    - JOB_TYPE: Class-level string identifier for the job type
    Subclasses must implement:
    - process(): Implement the actual processing logic

    Optional overrides:
    - before_run(): Called before processing starts
    - after_run(): Called after processing completes
    """

    JOB_TYPE: str = ""

    def __init__(
        self,
        data: JobsRunner,
        *,
        wikisite_client: WikiSiteClient | None = None,
        jobs_service: JobsDbService | None = None,
        jobs_files_service: JobFilesService | None = None,
        app_settings: Settings | None = None,
        session: SESSION_VAR | None = None,
    ) -> None:
        self.session = session or db_session
        self.wikisite_client = wikisite_client or WikiSiteClient()
        self.jobs_service = jobs_service or JobsDbService(session=self.session)
        self.app_settings = app_settings or get_settings()

        if data.job_for_admin:
            jobs_dir = self.app_settings.paths.admin_jobs_path
        else:
            jobs_dir = self.app_settings.paths.jobs_path

        self.jobs_files_service = jobs_files_service or JobFilesService(jobs_dir=jobs_dir)
        self.jobs_canceller = JobCanceller(
            jobs_service=self.jobs_service,
            jobs_files_service=self.jobs_files_service,
        )

        self.job_id: int = data.job_id
        self.args: dict[str, Any] = data.args or {}

        self.user: dict[str, Any] = data.user
        self.cancel_event: threading.Event | None = data.cancel_event
        # self._status: str = "pending"

        self.result_file: str = generate_result_file_name(data.job_id, self.JOB_TYPE)
        self.result_file_cancelled: str = generate_cancelled_file_name(result_file=self.result_file)

        self._edit_count: int = 0
        self._site: Site | None = None

        self.wiki_domain = self.app_settings.other.wiki_domain

        self.result: TResult = self.create_result()
        self.job_type = self.JOB_TYPE

    @property
    def site(self) -> Site:
        if self._site is None:
            self._check_site()

        return self._site  # pyright: ignore[reportReturnType]

    @site.setter
    def site(self, value: Site) -> None:
        self._site = value

    @abstractmethod
    def create_result(self) -> TResult:
        """Create and return the specific result object instance."""
        # return SharedworkerObject()

    @abstractmethod
    def process(self) -> TResult:
        """Execute the main processing logic.

        This method should contain the actual work of the job.
        It should check for cancellation via self.cancel_event periodically.

        Returns:
            The populated result SharedworkerObject
        """
        ...

    def before_run(self) -> bool:
        """Called before processing starts.

        Returns:
            True to continue with processing, False to abort
        """
        try:
            self.jobs_service.update_job_status(
                self.job_id,
                "running",
                self.result_file,
                job_type=self.JOB_TYPE,
            )
            self.result.status = "running"
            self.save_progress()
            return True
        except LookupError:
            logger.exception(
                "Job %s: Could not update status to running, job record might have been deleted.",
                self.job_id,
            )
            return False

    def after_run(self) -> None:
        """Called after processing completes (success or failure)."""
        # Finalize timestamps
        self.result.completed_at = datetime.now().isoformat()
        final_status = self.result.status or "completed"

        if final_status in ["pending", "running"]:
            final_status = "completed"

        self.result.status = final_status

        # Update final status
        self.result.final_status_updated = self.update_final_status(final_status)

        # Save final results
        self.save_progress()

        logger.info("Job %s: Finished with status %s", self.job_id, final_status)

    def update_final_status(self, final_status: str) -> bool:
        try:
            self.jobs_service.update_job_status_with_retry(
                self.job_id,
                final_status,
                self.result_file,
                job_type=self.JOB_TYPE,
            )
            return True
        except (StaleDataError, LookupError) as exc:
            logger.error("Job %s: Could not update final status, job record might have been deleted.", self.job_id)
            logger.error("Error: %s", str(exc))
            return False
        except Exception:
            logger.exception("Job %s: Failed to update final status", self.job_id)
            return False

    def save_progress(self, insert_last_update: bool = True) -> None:
        if insert_last_update:
            self.result.last_update = datetime.now().isoformat()

        result = self.result.to_json()
        try:
            self.jobs_files_service.save_result(self.result_file, result)
        except Exception:
            logger.exception("Job %s: Failed to save job result", self.job_id)

    def is_cancelled(self, check_db: bool = False) -> bool:
        """Check if the job has been cancelled.

        Returns:
            True if cancelled, False otherwise
        """
        if self.cancel_event and self.cancel_event.is_set():
            logger.info("Job %s: Local cancellation detected, stopping.", self.job_id)
            self._mark_as_cancelled_in_result()
            return True

        if self.jobs_canceller.is_cancelled(self.job_id, self.result_file_cancelled):
            self._mark_as_cancelled_in_result()
            return True

        # TODO: remove the following check after changing tests
        if self.jobs_files_service.is_cancel_file_exist(self.result_file_cancelled):
            logger.info("Job %s: Cancelled file detected, stopping.", self.job_id)
            self._mark_as_cancelled_in_result()
            return True

        # Optimize is_cancelled DB check frequency, by reducing the check frequency (to occur every N cycles).
        if check_db and self.jobs_service.is_job_cancelled(self.job_id):
            logger.info("Job %s: Global cancellation detected, stopping.", self.job_id)
            self._mark_as_cancelled_in_result()
            return True

        return False

    def check_cancel_db_periodic(self, interval: int = 10) -> bool:
        """
        Increment edit counter and check DB cancellation every `interval` edits.

        Call this after a successful edit (when outcome.newrevid exists)
        to periodically verify if an admin cancelled the job via the DB.

        Args:
            interval: Check DB every N successful edits (default 10).

        Returns:
            True if cancelled, False otherwise.
        """
        self._edit_count += 1
        if self._edit_count % interval == 0:
            return self.is_cancelled(check_db=True)
        return False

    def _mark_as_cancelled_in_result(self) -> None:
        """Standardize the result dictionary for a cancelled job."""

        self.result.status = "cancelled"
        if self.result.cancelled_at is None:
            self.result.cancelled_at = datetime.now().isoformat()
        self.save_progress(insert_last_update=False)

    def _get_priority(self, length: int) -> int:
        if length < 11:
            return 1

        # Calculate the interval for progress updates to aim for about 10 updates.
        return min(10, length // 10)

    def get_priority(self, length: int) -> int:
        if self.app_settings.jobs.priority_per_item is not None:
            return self.app_settings.jobs.priority_per_item

        return self._get_priority(length)

    def handle_error(self, error: Exception, context: str = "") -> None:
        """Handle an error during processing.

        Args:
            error: The exception that occurred
            context: Additional context about where the error occurred
        """
        prefix = f"Job {self.job_id}"
        if context:
            prefix += f": {context}"
        logger.exception(prefix)

        self.result.status = "failed"
        self.result.failed_at = datetime.now().isoformat()

        self.log_errors(str(error), type(error).__name__)

    def log_errors(self, error: str, error_type: str = "") -> None:
        if error:
            self.result.errors.append({"error": error, "error_type": error_type})

    def log_no_site_error(self) -> None:
        self.result.status = "failed"
        self.result.failed_at = datetime.now().isoformat()
        self.log_errors("No authenticated user site available.")

    def _validate_user_permissions(self) -> bool:
        if not self.site:
            logger.error("Job %s: No site authentication available", self.job_id)
            return False

        if "autopatrol" not in self.site.rights:
            logger.error("User does not have autopatrol right")
            self.result.status = "failed"
            self.log_errors(f"User:{self.site.username} does not have autopatrol right", "AutopatrolPermissionError")
            return False

        return True

    def get_site(self, wiki_domain: str) -> Site | None:
        return self.wikisite_client.get_user_site(wiki_domain, self.user)

    def _check_site(self, log_error: bool = True) -> bool:
        if self._site:
            return True

        site = self.wikisite_client.get_user_site(self.wiki_domain, self.user)
        if not site:
            logger.warning(f"Job {self.job_id}: No site authentication available")
            if log_error:
                self.log_no_site_error()
            return False

        self._site = site
        return True

    def run(self) -> dict[str, Any]:
        """Execute the complete job lifecycle.

        This method orchestrates the entire job lifecycle:
        1. Calls before_run() to set up
        2. Calls process() to do the work
        3. Calls after_run() to clean up

        Returns:
            The final result dictionary
        """
        try:
            # Pre-processing setup
            if not self.before_run():
                return self.result.to_json()

            # Main processing
            self.result = self.process()

        except Exception as e:
            self.handle_error(e)

        finally:
            # Post-processing cleanup
            self.after_run()

        return self.result.to_json()

    def update_status(self, info: UpdaterOutcome | OneItem) -> None:
        self.result.summary.processed += 1

        if info.status in ["pending", "running"]:
            info.status = "completed"

        if info.status == "updated":
            self.result.pages_updated.append(info)

        elif info.status == "missing":
            self.result.pages_missing.append(info)

        elif info.status == "skipped":
            self.result.pages_skipped.append(info)

        elif info.status == "failed":
            self.result.pages_failed.append(info)

        else:
            self.result.pages_processed.append(info)

    def _apply_limits(self, titles: list[Any], limit_items: int | None) -> list[Any]:
        _limit = limit_items if isinstance(limit_items, int) else 0
        if _limit > 0 and len(titles) > _limit:
            logger.info("Job %s: limiting from %d to %d item", self.job_id, len(titles), _limit)
            return titles[:_limit]

        return titles


__all__ = [
    "BaseObjectsJobWorker",
]
