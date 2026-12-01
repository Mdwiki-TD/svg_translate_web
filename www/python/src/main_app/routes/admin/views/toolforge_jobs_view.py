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


class JobsView(BaseJobsView):
    """View to list the Toolforge jobs and their current status."""

    def get(self) -> str:
        """Render the jobs table with a status summary."""
        page: JobsPage = self.service.build_jobs_page()
        self._flash_all(page.messages)
        return render_template(
            "admins/toolforge_jobs/index_new.html",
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
            "admins/toolforge_jobs/index_new.html",
            page=page,
            job_detail_endpoint=".testjobs_detail",
        )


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

class CreateJobView(BaseJobsView):
    """Form to create a job (``/_new``) or to edit an existing one (``/<job_id>/edit``)."""

    template = "admins/toolforge_jobs/job_form.html"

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


class CreateJobView1(BaseJobsView):
    """Render and submit a new Toolforge job."""

    template = "admins/toolforge_jobs/create_job.html"

    def get(self) -> str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        return render_template(self.template, page=page)

    def post(self) -> Response | str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        if page.error:
            return render_template(self.template, page=page)

        data, error = CreateJobService.build_payload(request.form, page.images)
        if error:
            flash(error, "danger")
            return render_template(self.template, page=page)

        result = self.service.create_job(data or {})
        self._flash_all(result.messages)
        if result.ok:
            if result.redirect_job_id:
                return redirect(url_for(".job_detail", job_id=result.redirect_job_id))
            return redirect(url_for(".jobs"))
        return render_template(self.template, page=page)


class JobsLoadView(BaseJobsView):
    """Page to load a ``jobs.yaml`` definition: preview first, then apply."""

    template = "admins/toolforge_jobs/jobs_load.html"

    def get(self) -> str:
        page = self.service.build_load_page(preview=False)
        return render_template(self.template, page=page, max_kb=MAX_YAML_BYTES // 1000)

    def post(self) -> str:
        text = self._read_text()
        delete_missing = request.form.get("delete_missing") == "on"

        if text is None:
            page = JobsLoadPage(delete_missing=delete_missing)
            page.messages.append(("The file is not valid UTF-8 text.", "danger"))
        elif request.form.get("action") == "apply":
            page = self.service.apply_yaml(text, delete_missing)
        else:
            page = self.service.build_load_page(text, delete_missing)

        self._flash_all(page.messages)
        return render_template(self.template, page=page, max_kb=MAX_YAML_BYTES // 1000)

    @staticmethod
    def _read_text() -> str | None:
        """Return the YAML of the uploaded file, else of the text area; None if the file is not text."""
        uploaded = request.files.get("file")
        if uploaded and uploaded.filename:
            data = uploaded.read(MAX_YAML_BYTES + 1)  # one byte more than allowed, to detect big files
            try:
                return data.decode("utf-8-sig")
            except UnicodeDecodeError:
                return None
        return request.form.get("text", "")


class JobsExportView(BaseJobsView):
    """Download the current jobs as a ``jobs.yaml`` file."""

    def get(self) -> Response:
        text, messages = self.service.export_yaml()
        if not text:
            self._flash_all(messages)
            return redirect(url_for(".jobs"))
        return Response(
            text,
            mimetype="text/yaml",
            headers={"Content-Disposition": "attachment; filename=jobs.yaml"},
        )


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
        bp.add_url_rule("/<job_id>", view_func=JobDetailView.as_view("job_detail"))
        bp.add_url_rule("/<job_id>/logs", view_func=JobLogsView.as_view("job_logs"))

        # Endpoint to read error/log files like:
        #   - /data/project/mdwiki/backup.out (filelog_stdout)
        #   - /data/project/mdwiki/backup.err (filelog_stderr)
        bp.add_url_rule(
            "/<job_id>/logs/<any(stdout,stderr):filelog>",
            view_func=JobLogsFileView.as_view("job_logs_file"),
        )

        # Like "_test", these names start with "_" so they cannot shadow a real job name
        # ("new" or "load" would be valid job names).
        bp.add_url_rule("/_new", view_func=CreateJobView.as_view("job_create"))
        bp.add_url_rule("/_load", view_func=JobsLoadView.as_view("jobs_load"))
        bp.add_url_rule("/_export", view_func=JobsExportView.as_view("jobs_export"))
        bp.add_url_rule("/<job_id>/edit", view_func=CreateJobView.as_view("job_edit"))

        bp.add_url_rule("/images", view_func=ImagesView.as_view("images"))
        bp.add_url_rule("/quotas", view_func=QuotasView.as_view("quotas"))

        bp.add_url_rule("/<job_id>/restart", view_func=JobRestartView.as_view("job_restart"))
        bp.add_url_rule("/<job_id>/delete", view_func=JobDeleteView.as_view("job_delete"))

        # "_test" is not a valid job name, so it cannot shadow a real job (unlike "/test")
        bp.add_url_rule("/_test", view_func=JobsTestView.as_view("testjobs"))
        bp.add_url_rule("/_test/<job_id>", view_func=JobTestDetailView.as_view("testjobs_detail"))


__all__ = [
    "ToolforgeJobsView",
]
