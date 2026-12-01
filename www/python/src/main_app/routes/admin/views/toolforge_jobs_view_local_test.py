""" """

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
from ....app_services.toolforge_views_service.toolforge_jobs_forms import MAX_YAML_BYTES
from ....app_services.toolforge_views_service.toolforge_jobs_mapping import JobsLoadPage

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


class JobTestView(BaseJobsView):
    """View to list the Toolforge jobs and their current status."""

    def get(self) -> str:
        """Render the jobs table with a status summary."""
        page: JobsPage = self.service.build_jobs_page(test_page=True)
        self._flash_all(page.messages)
        return render_template(
            "admins/toolforge_jobs/index.html",
            page=page,
            job_detail_endpoint="admin_panel.tfj_test.jobs_detail",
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
            jobs_list_endpoint="admin_panel.tfj_test.jobs",
            page=page,
        )


class EditJobView(BaseJobsView):
    """Form to edit an existing one (``/<job_id>/edit``)."""

    template = "admins/toolforge_jobs/job_form_edit.html"

    def get(self, job_id: str | None = None) -> str:
        page = self.service.build_form_page(job_id)
        self._flash_all(page.messages)
        return render_template(self.template, page=page)

    def post(self, job_id: str | None = None) -> str | Response:
        page = self.service.submit_job_form(request.form, job_id)
        self._flash_all(page.messages)
        if page.saved_job:
            return redirect(url_for(".job_detail", job_id=page.saved_job))
        return render_template(self.template, page=page)


class ToolforgeTestJobsView:
    """Registrar class to bind the jobs MethodViews to a Blueprint."""

    @staticmethod
    def register(bp: Blueprint) -> None:
        """Register jobs URL rules on the provided blueprint."""

        # "_test" is not a valid job name, so it cannot shadow a real job (unlike "/test")
        bp.add_url_rule("/_test", view_func=JobTestView.as_view("jobs"))
        bp.add_url_rule("/_test/<job_id>", view_func=JobTestDetailView.as_view("jobs_detail"))
        bp.add_url_rule("/_test/<job_id>/edit", view_func=EditJobView.as_view("job_edit"))


__all__ = [
    "ToolforgeTestJobsView",
]
