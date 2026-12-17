"""Reconciliation: sync DB state with Toolforge and clean up finished jobs."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from requests import HTTPError

from ...clients.toolforge import ToolforgeJobsService
from ...config import get_settings
from ...database import db_session
from ...database.models import JobRecord
from ...database.services import JobsDbService
from ..backends.toolforge_backend import ToolforgeBackend, tf_job_name

logger = logging.getLogger(__name__)

GRACE = timedelta(seconds=90)  # Time before considering a missing job as lost


class JobReconciler:
    """Synchronizes active job states and cleans up finished Toolforge jobs."""

    def __init__(
        self,
        db_service: JobsDbService | None = None,
        toolforge_service: ToolforgeJobsService | None = None,
        backend: ToolforgeBackend | None = None,
        grace_period: timedelta = GRACE,
        clock: Callable[[], datetime] | None = None,
        job_name_fn: Callable[[str, int], str] | None = None,
    ) -> None:
        # Resolve collaborators lazily so importing or constructing with defaults has no heavy side effects.
        self.db_service = db_service or JobsDbService(session=db_session)
        self.toolforge_service = toolforge_service or ToolforgeJobsService()
        # Propagate the resolved Toolforge client down when creating the default backend.
        self.backend = backend or ToolforgeBackend(svc=self.toolforge_service)
        self.grace_period = grace_period
        self._now = clock or (lambda: datetime.now(UTC))
        self._job_name_fn = job_name_fn or tf_job_name

    def sync_job(self, job: JobRecord, backend: ToolforgeBackend | None = None) -> None:
        """Synchronize a single DB row with its Toolforge state."""
        active_backend = backend or self.backend
        live = active_backend.status(job)

        if live is None:
            created = job.created_at
            if created and created.tzinfo is None:
                created = created.replace(tzinfo=UTC)

            if created and self._now() - created > self.grace_period:
                self.db_service.mark_failed(job, "job is missing in Toolforge")

        elif live["short"] == "failed":
            self.db_service.mark_failed(job, "; ".join(live["messages"]))

        elif live["short"] == "succeeded" and job.status in ("pending", "running"):
            self.db_service.mark_as_completed(job)

        elif live["short"] == "running" and job.status == "pending":
            self.db_service.update_job_status(job.id, "running", job_type=job.job_type)

    def reconcile(self) -> None:
        """Main reconciliation loop: sync active jobs and clean up finished ones."""
        # Sync active Toolforge jobs.
        for job in self.db_service.list_active(backend="toolforge"):
            try:
                self.sync_job(job, backend=self.backend)
            except Exception:
                logger.exception("Failed to sync job %s", job.id)

        # Clean up finished Toolforge jobs.
        try:
            all_tf_jobs = self.toolforge_service.list_jobs().jobs or []
        except Exception:
            logger.exception("Failed to list Toolforge jobs for cleanup")
            return

        for tf_job in all_tf_jobs:
            if tf_job.status.short not in ("succeeded", "failed"):
                continue
            name = tf_job.name or ""
            # Extract job_id from name (format: <type-slug>-<id>)
            try:
                job_id = int(name.rsplit("-", 1)[-1])
            except (ValueError, IndexError):
                continue
            row = self.db_service.get_by(id=job_id)
            # Only delete pods that really belong to this row (the name must round-trip).
            if row and row.status in self.db_service.FINAL_STATUSES and self._job_name_fn(row.job_type, row.id) == name:
                try:
                    self.toolforge_service.delete_job(name)
                    logger.info("Cleaned up finished Toolforge job '%s'", name)
                except HTTPError:
                    logger.exception("Cleanup failed for %s", name)


class ReconcileScheduleManager:
    """Manages the scheduled reconciliation job definition on Toolforge."""

    def __init__(
        self,
        toolforge_service: ToolforgeJobsService | None = None,
        settings: Any | None = None,
    ) -> None:
        self.toolforge_service = toolforge_service or ToolforgeJobsService()
        self._settings = settings

    def setup_schedule(self) -> None:
        """Create or update the scheduled reconcile job on Toolforge."""
        app_settings = self._settings if self._settings is not None else get_settings()
        jobs_cfg = app_settings.jobs

        self.toolforge_service.update_job(
            {
                "name": "reconcile-jobs",
                "imagename": jobs_cfg.toolforge_job_image,
                "job_type": "scheduled",
                "schedule": "*/5 * * * *",
                "cmd": f"bash {jobs_cfg.toolforge_job_script} reconcile-jobs",
                "mount": "all",
                "memory": "512Mi",
                "cpu": "0.2",
            }
        )
        logger.info("Scheduled reconcile-jobs on Toolforge")


__all__ = [
    "JobReconciler",
    "ReconcileScheduleManager",
]
