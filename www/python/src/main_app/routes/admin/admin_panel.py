"""Admin-only routes for the admin dashboard, built on MethodView."""

from __future__ import annotations

import logging
from typing import Any

from flask import (
    Blueprint,
    flash,
    render_template,
    url_for,
)
from flask.views import MethodView

from ...database import db_session
from ...database.services import JobsDbService
from ...decorators import admin_required
from ...jobs_workers.workers_lists import jobs_data_admins

logger = logging.getLogger(__name__)


def _get_display_name(job_type: str) -> str:
    """Return the human-friendly name registered for a job type."""
    job_data = jobs_data_admins.get(job_type)
    return job_data.job_name if job_data else job_type


class AdminDashboardView(MethodView):
    """View rendering the main admin dashboard."""

    decorators = [admin_required]
    VIEW_NAME = "dashboard"
    VIEW_PATH = "/"

    def get(self) -> str:
        """List the most recent jobs with display names and detail URLs."""
        try:
            jobs = JobsDbService(session=db_session).list_jobs(limit=100)
        except Exception as e:
            logger.error("Failed to list jobs: %s", str(e))
            flash("Failed to list jobs", "error")
            jobs = []

        # Enhance jobs with display names and detail URLs
        enhanced_jobs: list[Any] = []
        for job in jobs:
            endpoint = "admin_panel.jobs.job_detail" if job.job_type in jobs_data_admins else "public_jobs.job_detail"
            detail_url = url_for(endpoint, job_type=job.job_type, job_id=job.id)

            enhanced_jobs.append(
                {
                    "id": job.id,
                    "status": job.status,
                    "job_type": job.job_type,
                    "display_name": _get_display_name(job.job_type),
                    "detail_url": detail_url,
                    "username": job.username,
                    "created_at": job.created_at,
                    "started_at": job.started_at,
                    "completed_at": job.completed_at,
                }
            )

        return render_template(
            "admins/index.html",
            jobs=enhanced_jobs,
        )


class AdminPanel:
    """Admin Panel routes registrar using class-based views."""

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register the dashboard view and the sidebar context processor."""
        view_funcs = [
            AdminDashboardView,
        ]
        for x in view_funcs:
            bp.add_url_rule(x.VIEW_PATH, view_func=x.as_view(x.VIEW_NAME))


__all__ = [
    "AdminPanel",
]
