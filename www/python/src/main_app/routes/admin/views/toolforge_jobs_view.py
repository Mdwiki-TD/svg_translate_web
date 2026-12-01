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
from ....app_services.toolforge_views_service.toolforge_jobs_forms import MAX_YAML_BYTES
from ....app_services.toolforge_views_service.toolforge_jobs_mapping import JobsLoadPage
from ....decorators import admin_required

logger = logging.getLogger(__name__)


class BaseJobsView(MethodView):
    """Base view holding the shared service and HTTP helpers."""

    decorators = [admin_required]

    def __init__(
        self,
        service: JobsPageService | None = None,
        index_template: str | None = None,
    ) -> None:
        self.service = service or JobsPageService()
        self.index_template = index_template or "admins/toolforge_jobs/index_new.html"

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
            self.index_template,
            page=page,
        )


class JobDetailView(BaseJobsView):
    """View to show a single job."""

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


class EditJobView(BaseJobsView):
    """Form to edit an existing one (``/<job_id>/edit``)."""

    template = "admins/toolforge_jobs/job_form_edit.html"

    def get(self, job_id: str) -> str:
        page = self.service.build_form_page(job_id)
        self._flash_all(page.messages)
        return render_template(
            self.template,
            page=page,
        )

    def post(self, job_id: str) -> str | Response:
        page = self.service.submit_edit_job_form(request.form, job_id)
        self._flash_all(page.messages)
        if page.saved_job:
            return redirect(url_for(".job_detail", job_id=page.saved_job))
        return render_template(
            self.template,
            page=page,
        )


class CreateJobView(BaseJobsView):
    """Form to create a job (``/new``)."""

    template = "admins/toolforge_jobs/job_form_create.html"

    def get(self) -> str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        return render_template(self.template, page=page)

    def post(self) -> str | Response:
        page = self.service.submit_new_job_form(request.form)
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

    def post(self) -> str | Response:
        page = self.service.submit_new_job_form(request.form)
        self._flash_all(page.messages)
        if page.saved_job:
            return redirect(url_for(".job_detail", job_id=page.saved_job))

        return render_template(self.template, page=page)

    def _post(self) -> Response | str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        if page.error:
            return render_template(self.template, page=page)

        payload = CreateJobService.build_payload(request.form, page.images)
        if payload.errors:
            self._flash_all([(err, "danger") for err in payload.errors])
            return render_template(self.template, page=page)

        result = self.service.create_job(payload.payload or {})
        self._flash_all(result.messages)
        if result.ok:
            if result.saved_job:
                return redirect(url_for(".job_detail", job_id=result.saved_job))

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
    def register(
        bp: Blueprint,
        service: JobsPageService | None = None,
        index_template: str | None = None,
    ) -> None:
        """Register jobs URL rules on the provided blueprint."""
        view_args = (service, index_template)

        bp.add_url_rule("/", view_func=JobsView.as_view("jobs", *view_args))
        bp.add_url_rule("/job/<job_id>", view_func=JobDetailView.as_view("job_detail", *view_args))
        bp.add_url_rule("/job/<job_id>/logs", view_func=JobLogsView.as_view("job_logs", *view_args))

        # Endpoint to read error/log files like:
        #   - /data/project/mdwiki/backup.out (filelog_stdout)
        #   - /data/project/mdwiki/backup.err (filelog_stderr)
        bp.add_url_rule(
            "/job/<job_id>/logs/<any(stdout,stderr):filelog>",
            view_func=JobLogsFileView.as_view("job_logs_file", *view_args),
        )
        bp.add_url_rule("/job/<job_id>/edit", view_func=EditJobView.as_view("job_edit", *view_args))
        bp.add_url_rule("/job/<job_id>/restart", view_func=JobRestartView.as_view("job_restart", *view_args))
        bp.add_url_rule("/job/<job_id>/delete", view_func=JobDeleteView.as_view("job_delete", *view_args))

        bp.add_url_rule("/new_job", view_func=CreateJobView1.as_view("job_create_n", *view_args))
        bp.add_url_rule("/new", view_func=CreateJobView.as_view("job_create", *view_args))

        bp.add_url_rule("/load", view_func=JobsLoadView.as_view("jobs_load", *view_args))
        bp.add_url_rule("/export", view_func=JobsExportView.as_view("jobs_export", *view_args))

        bp.add_url_rule("/images", view_func=ImagesView.as_view("images", *view_args))
        bp.add_url_rule("/quotas", view_func=QuotasView.as_view("quotas", *view_args))


__all__ = [
    "ToolforgeJobsView",
]
