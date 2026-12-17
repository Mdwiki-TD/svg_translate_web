"""
Admin-only routes for browsing and managing the Toolforge jobs of this tool.

Thin HTTP layer: all the work is delegated to JobsPageService.
Endpoint names are relative to the blueprint (``url_for(".jobs")``).
"""

from __future__ import annotations

import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for
from werkzeug.wrappers import Response

from ....app_services.toolforge_views_service import (
    DEFAULT_LOG_LINES,
    JobDetailPage,
    JobsPage,
    JobsPageService,
)
from ....app_services.toolforge_views_service.job.job_form import JobForm
from ....decorators import admin_required
from ...base import BaseMethodView, BaseViewsRegistrar

logger = logging.getLogger(__name__)


class BaseJobsView(BaseMethodView):
    """Base view holding the shared service and HTTP helpers."""

    decorators = [admin_required]

    def __init__(
        self,
        service: JobsPageService | None = None,
        index_template: str | None = None,
    ) -> None:
        self.service = service or JobsPageService()
        self.index_template = index_template or "admins/toolforge_jobs/index.html"

    @staticmethod
    def _flash_all(messages: list[tuple[str, str]]) -> None:
        """Flash every message returned by the service."""
        for text, category in messages:
            flash(text, category)


class JobFormView(BaseJobsView):
    """Shared by the create and edit pages: one WTForms form, one template."""

    template = "admins/toolforge_jobs/job_form.html"

    def _respond(self, page, save) -> Response | str:
        self._flash_all(page.messages)
        form = JobForm(images=page.images, values=page.values, editing=page.editing)

        if request.method == "POST" and not page.error and form.validate_on_submit():
            result = save(form.validated)  # already validated by the form: only calls the API
            self._flash_all(result.messages)
            if result.saved_job:
                return redirect(url_for(".job_detail", job_id=result.saved_job))

        return render_template(self.template, page=page, form=form)


class EditJobView(JobFormView):
    """Form to edit an existing one (``/<job_id>/edit``)."""

    VIEW_NAME = "job_edit"
    VIEW_PATH = "/job/<job_id>/edit"

    def get(self, job_id: str) -> str | Response:
        return self._respond(
            self.service.build_form_page(job_id),
            save=None,
        )

    def post(self, job_id: str) -> str | Response:
        page = self.service.build_form_page(job_id)
        return self._respond(
            page,
            save=lambda validated: self.service.save_edited_job(job_id, validated),
        )


class CreateJobView(JobFormView):
    """Form to create a job (``/new``)."""

    VIEW_NAME = "job_create"
    VIEW_PATH = "/new"

    def get(self) -> str | Response:
        return self._respond(self.service.build_create_job_page(), save=None)

    def post(self) -> str | Response:
        page = self.service.build_create_job_page()
        return self._respond(
            page,
            save=self.service.save_new_job,
        )


class JobsView(BaseJobsView):
    """View to list the Toolforge jobs and their current status."""

    VIEW_NAME = "jobs"
    VIEW_PATH = "/"

    def get(self) -> str:
        """Render the jobs table with a status summary."""
        page: JobsPage = self.service.build_jobs_page()
        self._flash_all(page.messages)
        return render_template(
            self.index_template,
            page=page,
        )


class JobDetailView(BaseJobsView):
    """View to show a single job."""

    VIEW_NAME = "job_detail"
    VIEW_PATH = "/job/<job_id>"

    def get(self, job_id: str) -> str:
        """Render the details of one job."""
        page: JobDetailPage = self.service.build_job_page(job_id)
        self._flash_all(page.messages)

        return render_template(
            "admins/toolforge_jobs/job_details.html",
            page=page,
        )


class JobLogsView(BaseJobsView):
    """View to show the logs of a single job."""

    VIEW_NAME = "job_logs"
    VIEW_PATH = "/job/<job_id>/logs"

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
    """
    View to show the logs of a single job.
    # Endpoint to read error/log files like:
    #   - /data/project/mdwiki/backup.out (filelog_stdout)
    #   - /data/project/mdwiki/backup.err (filelog_stderr)
    """

    VIEW_NAME = "job_logs_file"
    VIEW_PATH = "/job/<job_id>/logs/<any(stdout,stderr):filelog>"

    def get(self, job_id: str, filelog: str) -> str:
        """Render the last lines of the job logs."""
        lines = request.args.get("lines", DEFAULT_LOG_LINES, type=int)
        page = self.service.read_job_log_file(job_id, filelog, lines)

        self._flash_all(page.messages)
        return render_template(
            "admins/toolforge_jobs/job_logs.html",
            **page.to_context(),
        )


class ImagesView(BaseJobsView):
    """Show container images available to Toolforge jobs."""

    VIEW_NAME = "images"
    VIEW_PATH = "/images"

    def get(self) -> str:
        page = self.service.build_images_page()
        self._flash_all(page.messages)
        return render_template("admins/toolforge_jobs/images.html", page=page)


class QuotasView(BaseJobsView):
    """Show current Toolforge resource quotas."""

    VIEW_NAME = "quotas"
    VIEW_PATH = "/quotas"

    def get(self) -> str:
        page = self.service.build_quotas_page()
        self._flash_all(page.messages)
        return render_template("admins/toolforge_jobs/quotas.html", page=page)


class JobRestartView(BaseJobsView):
    """View to restart a job (POST only)."""

    VIEW_NAME = "job_restart"
    VIEW_PATH = "/job/<job_id>/restart"

    def post(self, job_id: str) -> Response:
        """Restart the job, then go back to the jobs table."""
        result = self.service.restart_job(job_id)
        self._flash_all(result.messages)
        return redirect(url_for(f".{result.redirect_endpoint}"))


class JobDeleteView(BaseJobsView):
    """View to delete a job (POST only)."""

    VIEW_NAME = "job_delete"
    VIEW_PATH = "/job/<job_id>/delete"

    def post(self, job_id: str) -> Response:
        """Delete the job, then go back to the jobs table."""
        result = self.service.delete_job(job_id)
        self._flash_all(result.messages)
        return redirect(url_for(f".{result.redirect_endpoint}"))


class ToolforgeJobsView(BaseViewsRegistrar):
    """Registrar class to bind the jobs MethodViews to a Blueprint."""

    NAME = "tfj"
    URL_PREFIX = "/tfj"

    @staticmethod
    def register(
        bp: Blueprint,
        service: JobsPageService | None = None,
        index_template: str | None = None,
    ) -> None:
        """Register jobs URL rules on the provided blueprint."""
        view_args = (service, index_template)
        view_funcs = [
            JobsView,
            JobDetailView,
            JobLogsView,
            JobLogsFileView,
            EditJobView,
            JobRestartView,
            JobDeleteView,
            CreateJobView,
            ImagesView,
            QuotasView,
        ]
        for x in view_funcs:
            bp.add_url_rule(x.VIEW_PATH, view_func=x.as_view(x.VIEW_NAME, *view_args))


__all__ = [
    "ToolforgeJobsView",
]
