"""
Admin-only routes for browsing and managing the Toolforge jobs of this tool.

Thin HTTP layer: all the work is delegated to JobsPageService.
Endpoint names are relative to the blueprint (``url_for(".jobs")``).
"""

from __future__ import annotations

import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask.views import MethodView
from werkzeug.wrappers import Response

from ....app_services.toolforge_views_service import (
    DEFAULT_LOG_LINES,
    CreateJobService,
    JobDetailPage,
    JobsPage,
    JobsPageService,
)
from ....decorators import admin_required

logger = logging.getLogger(__name__)


class BaseJobsView(MethodView):
    """Base view holding the shared service and HTTP helpers."""

    decorators = [admin_required]

    def __init__(self, service: JobsPageService | None = None) -> None:
        self.service = service or JobsPageService()

    @staticmethod
    def _flash_all(messages: list[tuple[str, str]]) -> None:
        """Flash every message returned by the service."""
        for text, category in messages:
            flash(text, category)


class JobsView(BaseJobsView):
    """View to list the Toolforge jobs and their current status."""

    def get(self) -> str:
        """Render the jobs table with a status summary."""
        page: JobsPage = self.service.build_jobs_page()
        self._flash_all(page.messages)
        return render_template(
            "admins/toolforge_jobs/index.html",
            page=page,
            job_detail_endpoint=".job_detail",
        )


class JobsTestView(BaseJobsView):
    """View to list the Toolforge jobs and their current status."""

    def get(self) -> str:
        """Render the jobs table with a status summary."""
        page: JobsPage = self.service.build_jobs_page(test_page=True)
        self._flash_all(page.messages)
        return render_template(
            "admins/toolforge_jobs/index.html",
            page=page,
            job_detail_endpoint=".testjobs_detail",
        )


class CreateJobView(BaseJobsView):
    """Render and submit a new Toolforge job."""

    def get(self) -> str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        return render_template("admins/toolforge_jobs/create_job.html", page=page)

    def post(self) -> Response | str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        if page.error:
            return render_template("admins/toolforge_jobs/create_job.html", page=page)

        data, error = CreateJobService.build_payload(request.form, page.images)
        if error:
            flash(error, "danger")
            return render_template("admins/toolforge_jobs/create_job.html", page=page)

        result = self.service.create_job(data or {})
        self._flash_all(result.messages)
        if result.ok:
            if result.redirect_job_id:
                return redirect(url_for(".job_detail", job_id=result.redirect_job_id))
            return redirect(url_for(".jobs"))
        return render_template("admins/toolforge_jobs/create_job.html", page=page)


class ImagesView(BaseJobsView):
    """Show container images available to Toolforge jobs."""

    def get(self) -> str:
        page = self.service.build_images_page()
        self._flash_all(page.messages)
        return render_template("admins/toolforge_jobs/images.html", page=page)


class QuotasView(BaseJobsView):
    """Show current Toolforge resource quotas."""

    def get(self) -> str:
        page = self.service.build_quotas_page()
        self._flash_all(page.messages)
        return render_template("admins/toolforge_jobs/quotas.html", page=page)


class JobDetailView(BaseJobsView):
    """View to show a single job."""

    def get(self, job_id: str) -> str:
        """Render the details of one job."""
        page: JobDetailPage = self.service.build_job_page(job_id)
        self._flash_all(page.messages)

        return render_template(
            "admins/toolforge_jobs/job_details.html",
            jobs_list_endpoint=".jobs",
            page=page,
        )


class JobTestDetailView(BaseJobsView):
    """View to show a single job."""

    def get(self, job_id: str) -> str:
        """Render the details of one job."""
        # page: JobDetailPage = self.service.build_job_page(job_id)
        _page: JobsPage = self.service.build_jobs_page(test_page=True)
        self._flash_all(_page.messages)

        page = JobDetailPage(
            job_id=job_id,
            job=_page.jobs[0],
        )

        return render_template(
            "admins/toolforge_jobs/job_details.html",
            jobs_list_endpoint=".testjobs",
            page=page,
        )


class JobLogsView(BaseJobsView):
    """View to show the logs of a single job."""

    def get(self, job_id: str) -> str:
        """Render the last lines of the job logs."""
        lines = request.args.get("lines", DEFAULT_LOG_LINES, type=int)
        page = self.service.build_logs_page(job_id, lines)
        self._flash_all(page.messages)
        return render_template(
            "admins/toolforge_jobs/job_logs.html",
            **page.to_context(),
        )


class JobLogsFileView(BaseJobsView):
    """View to show the logs of a single job."""

    def get(self, job_id: str, filelog: str) -> str:
        """Render the last lines of the job logs."""
        lines = request.args.get("lines", DEFAULT_LOG_LINES, type=int)
        page = self.service.read_job_log_file(job_id, filelog, lines)

        self._flash_all(page.messages)
        return render_template(
            "admins/toolforge_jobs/job_logs.html",
            **page.to_context(),
        )


class JobRestartView(BaseJobsView):
    """View to restart a job (POST only)."""

    def post(self, job_id: str) -> Response:
        """Restart the job, then go back to the jobs table."""
        result = self.service.restart_job(job_id)
        self._flash_all(result.messages)
        return redirect(url_for(f".{result.redirect_endpoint}"))


class JobDeleteView(BaseJobsView):
    """View to delete a job (POST only)."""

    def post(self, job_id: str) -> Response:
        """Delete the job, then go back to the jobs table."""
        result = self.service.delete_job(job_id)
        self._flash_all(result.messages)
        return redirect(url_for(f".{result.redirect_endpoint}"))


class ToolforgeJobsView:
    """Registrar class to bind the jobs MethodViews to a Blueprint."""

    @staticmethod
    def register(bp: Blueprint) -> None:
        """Register jobs URL rules on the provided blueprint."""
        bp.add_url_rule("/", view_func=JobsView.as_view("jobs"))
        bp.add_url_rule("/create", view_func=CreateJobView.as_view("job_create"), methods=["GET", "POST"])
        bp.add_url_rule("/images", view_func=ImagesView.as_view("images"))
        bp.add_url_rule("/quotas", view_func=QuotasView.as_view("quotas"))
        bp.add_url_rule("/<job_id>", view_func=JobDetailView.as_view("job_detail"))
        bp.add_url_rule("/<job_id>/logs", view_func=JobLogsView.as_view("job_logs"))

        # Endpoint to read error/log files like:
        #   - /data/project/mdwiki/backup.out (filelog_stdout)
        #   - /data/project/mdwiki/backup.err (filelog_stderr)
        bp.add_url_rule(
            "/<job_id>/logs/<any(stdout,stderr):filelog>",
            view_func=JobLogsFileView.as_view("job_logs_file"),
        )

        bp.add_url_rule("/<job_id>/restart", view_func=JobRestartView.as_view("job_restart"))
        bp.add_url_rule("/<job_id>/delete", view_func=JobDeleteView.as_view("job_delete"))

        # "_test" is not a valid job name, so it cannot shadow a real job (unlike "/test")
        bp.add_url_rule("/_test", view_func=JobsTestView.as_view("testjobs"))
        bp.add_url_rule("/_test/<job_id>", view_func=JobTestDetailView.as_view("testjobs_detail"))


__all__ = [
    "ToolforgeJobsView",
]
