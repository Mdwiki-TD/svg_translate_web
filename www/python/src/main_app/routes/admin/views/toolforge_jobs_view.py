"""
Admin-only routes for browsing and managing the Toolforge jobs of this tool.

Thin HTTP layer: all the work is delegated to JobsPageService.
Endpoint names are relative to the blueprint (``url_for(".jobs")``).
"""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask.views import MethodView
from werkzeug.wrappers import Response

from ....decorators import admin_required
from ..routes_services.toolforge_jobs_mapping import DEFAULT_LOG_LINES, JobDetailPage, JobsPage
from ..routes_services.toolforge_jobs_service import JOB_NAME_MAX_LENGTH, JOB_NAME_PATTERN, JobsPageService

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
            "admins/tf_jobs/index.html",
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
            "admins/tf_jobs/index.html",
            page=page,
            job_detail_endpoint=".testjobs_detail",
        )



class CreateJobView(BaseJobsView):
    """Render and submit a new Toolforge job."""

    @staticmethod
    def _build_payload(form: Any, images: list[Any]) -> tuple[dict[str, Any] | None, str | None]:
        """Validate submitted fields and build the API request body."""
        job_type = form.get("job_type", "one-off")
        allowed_types = {"one-off", "scheduled", "continuous", "webservice"}
        if job_type not in allowed_types:
            return None, "Select a valid job type."

        name = (form.get("name") or ("webservice" if job_type == "webservice" else "")).strip()
        if not name or len(name) > JOB_NAME_MAX_LENGTH or not JOB_NAME_PATTERN.fullmatch(name):
            return None, "Enter a valid job name (lowercase letters, digits, dots and hyphens; up to 52 characters)."

        imagename = (form.get("imagename") or "").strip()
        if not imagename or not any(image.shortname == imagename for image in images):
            return None, "Select one of the available container images."

        mount = form.get("mount", "all")
        if mount not in {"all", "none"}:
            return None, "Select a valid NFS mount option."
        emails = form.get("emails", "none")
        if emails not in {"none", "all", "onfinish", "onfailure"}:
            return None, "Select a valid email notification option."

        data: dict[str, Any] = {
            "name": name,
            "imagename": imagename,
            "job_type": job_type,
            "mount": mount,
            "emails": emails,
        }

        for field in ("memory", "cpu"):
            value = (form.get(field) or "").strip()
            if value:
                data[field] = value

        command = (form.get("cmd") or "").strip()
        if job_type != "webservice":
            if not command:
                return None, "A command is required for this job type."
            data["cmd"] = command
        elif command:
            data["cmd"] = command

        def optional_integer(field: str, minimum: int, maximum: int | None = None) -> tuple[int | None, str | None]:
            raw = (form.get(field) or "").strip()
            if not raw:
                return None, None
            try:
                value = int(raw)
            except ValueError:
                return None, f"{field.replace('_', ' ').capitalize()} must be a whole number."
            if value < minimum or (maximum is not None and value > maximum):
                return None, f"{field.replace('_', ' ').capitalize()} must be between {minimum} and {maximum or 'the supported limit'}."
            return value, None

        if job_type in {"one-off", "scheduled"}:
            retry, error = optional_integer("retry", 0, 5)
            if error:
                return None, error
            data["retry"] = retry if retry is not None else 0

        if job_type == "scheduled":
            schedule = (form.get("schedule") or "").strip()
            if not schedule:
                return None, "A schedule is required for scheduled jobs."
            data["schedule"] = schedule
            timeout, error = optional_integer("timeout", 0)
            if error:
                return None, error
            if timeout is not None:
                data["timeout"] = timeout

        if job_type in {"continuous", "webservice"}:
            replicas, error = optional_integer("replicas", 1)
            if error:
                return None, error
            if replicas is not None:
                data["replicas"] = replicas

            port, error = optional_integer("port", 1, 65535)
            if error:
                return None, error
            if port is not None:
                data["port"] = port
            elif job_type == "webservice":
                data["port"] = 8000

            health_type = form.get("health_check_type")
            if health_type in {"script", "http"}:
                field = "script" if health_type == "script" else "path"
                target = (form.get("health_check_target") or "").strip()
                if not target:
                    return None, "Enter a target for the selected health check."
                data["health_check"] = {"type": health_type, field: target}

        if job_type == "continuous":
            protocol = form.get("port_protocol", "tcp")
            if protocol not in {"tcp", "udp"}:
                return None, "Select a valid port protocol."
            data["port_protocol"] = protocol
            publish = (form.get("publish") or "").strip()
            if publish:
                if publish != "/":
                    return None, "The Toolforge Jobs API currently supports only the root publish path (/)."
                data["publish"] = publish

        if job_type in {"one-off", "scheduled", "continuous"}:
            filelog = form.get("filelog") == "on"
            data["filelog"] = filelog
            if filelog:
                for field in ("filelog_stdout", "filelog_stderr"):
                    value = (form.get(field) or "").strip()
                    if value:
                        data[field] = value

        return data, None

    def get(self) -> str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        return render_template("admins/tf_jobs/create_job.html", page=page)

    def post(self) -> Response | str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        if page.error:
            return render_template("admins/tf_jobs/create_job.html", page=page)

        data, error = self._build_payload(request.form, page.images)
        if error:
            flash(error, "danger")
            return render_template("admins/tf_jobs/create_job.html", page=page)

        result = self.service.create_job(data or {})
        self._flash_all(result.messages)
        if result.ok:
            if result.redirect_job_id:
                return redirect(url_for(".job_detail", job_id=result.redirect_job_id))
            return redirect(url_for(".jobs"))
        return render_template("admins/tf_jobs/create_job.html", page=page)


class ImagesView(BaseJobsView):
    """Show container images available to Toolforge jobs."""

    def get(self) -> str:
        page = self.service.build_images_page()
        self._flash_all(page.messages)
        return render_template("admins/tf_jobs/images.html", page=page)


class QuotasView(BaseJobsView):
    """Show current Toolforge resource quotas."""

    def get(self) -> str:
        page = self.service.build_quotas_page()
        self._flash_all(page.messages)
        return render_template("admins/tf_jobs/quotas.html", page=page)


class JobDetailView(BaseJobsView):
    """View to show a single job."""

    def get(self, job_id: str) -> str:
        """Render the details of one job."""
        page: JobDetailPage = self.service.build_job_page(job_id)
        self._flash_all(page.messages)

        return render_template(
            "admins/tf_jobs/job_details.html",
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
            "admins/tf_jobs/job_details.html",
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
            "admins/tf_jobs/job_logs.html",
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
            "admins/tf_jobs/job_logs.html",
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
