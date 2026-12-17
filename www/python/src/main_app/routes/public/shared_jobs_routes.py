"""Shared job route handlers and MethodViews used by both admin and public job blueprints."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from flask import (
    Request,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask.typing import ResponseReturnValue
from flask.wrappers import Response
from flask_wtf import FlaskForm

from ...app_services.toolforge_views_service.toolforge_jobs_mapping import DEFAULT_LOG_LINES, JobLogsPage
from ...config import get_settings
from ...core.auth.current_user_resolver import CurrentUserResolver
from ...database import db_session
from ...database.exceptions import DuplicateRecordError
from ...database.models import JobRecord
from ...database.services import JobsDbService, SettingsDbService
from ...decorators import admin_required, oauth_required
from ...jobs.backends.toolforge_backend import tf_job_name
from ...jobs.jobs_files_service import JobFilesService
from ...jobs.jobs_lifetime.jobs_canceller import JobCanceller
from ...jobs.jobs_lifetime.jobs_starter import JobStarter
from ...jobs.objects import JobData
from ..base import BaseMethodView
from .datatable_ajax_helper import DataTableAjaxHelper
from .routes_utils import RequestContextHelper

LOG_FILE_STREAMS = ("stdout", "stderr")
logger = logging.getLogger(__name__)


class SharedJobRoutes:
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

    def can_manage_job(self, job: JobRecord, user: Any) -> bool:
        """Check if the current user can manage (cancel/delete) a job."""
        if not user:
            return False
        if getattr(user, "is_active_admin", False):
            return True
        job_username = job.username
        if job_username and job_username == user.username:
            return True
        return False

    def start_job_handler(
        self,
        job_type: str,
        args: dict[str, Any],
        check_can_run_bg_jobs: bool = False,
        form_data: dict[str, Any] | None = None,
    ) -> int | None:
        """Start a job."""
        user = CurrentUserResolver.get_current_user()

        if not user:
            flash("You must be logged in to start this job.", "danger")
            return None

        if check_can_run_bg_jobs and not RequestContextHelper.can_run_bg_jobs(user):
            flash("You do not have permission to run background jobs.", "danger")
            return None

        try:
            auth_payload = RequestContextHelper.load_auth_payload(user)
        except Exception:
            logger.exception("Failed to load auth payload")
            flash("Failed to load auth payload. Please try again.", "danger")
            return None

        try:
            job_id = JobStarter().start(auth_payload, job_type, args, form_data)
        except DuplicateRecordError:  # pragma: no cover - kept for safety
            logger.warning(
                "User '%s' attempted to start duplicate job type '%s'",
                getattr(user, "username", "N/A"),
                job_type,
            )
            flash(
                "A job of this type is already running. Please wait for it to complete.",
                "warning",
            )
            return None
        except Exception:
            logger.exception("Failed to start job")
            flash("Failed to start job. Please try again.", "danger")
            return None

        flash(f"Job {job_id} started to {job_type}.", "success")

        return job_id

    def cancel_job_handler(self, job_id: int, job_type: str) -> str:
        """Cancel a running job."""
        user = CurrentUserResolver.get_current_user()
        if not user:
            flash("You must be logged in to cancel jobs.", "danger")
            return "job_detail"

        try:
            job = self.jobs_service.get_job(job_id, job_type)
        except LookupError:
            flash("Job not found.", "warning")
            return "jobs_list"

        if not self.can_manage_job(job, user):
            flash("You don't have permission to cancel this job.", "danger")
            return "job_detail"

        try:
            if self.jobs_canceller.cancel(job_id, job_type, job):
                flash(f"Job {job_id} cancellation requested.", "success")
            else:
                flash(f"Job {job_id} is not running or already cancelled.", "warning")
        except Exception:
            logger.exception("Failed to cancel job")
            flash(f"Failed to cancel job {job_id}", "danger")

        return "job_detail"

    def delete_job_handler(self, job_id: int, job_type: str) -> str:
        """Delete a job by ID and job type."""
        user = CurrentUserResolver.get_current_user()
        if not user:
            flash("You must be logged in to delete jobs.", "danger")
            return "job_detail"

        try:
            job = self.jobs_service.get_job(job_id, job_type)
        except LookupError:
            flash("Job not found.", "warning")
            return "jobs_list"

        if not self.can_manage_job(job, user):
            flash("You don't have permission to delete this job.", "danger")
            return "job_detail"

        try:
            if self.jobs_canceller.cancel(job_id, job_type, job):
                logger.info("Cancelled running job %s before deletion", job_id)

            if self.jobs_service.delete_job_by_id_and_type(job_id, job_type):
                flash(f"Job {job_id} deleted successfully.", "success")
            else:
                flash(f"Failed to delete job {job_id}", "danger")
        except Exception:
            logger.exception("Failed to delete job")
            flash(f"Failed to delete job {job_id}", "danger")

        return "jobs_list"

    def mark_as_completed_handler(self, job_id: int, job_type: str) -> None:
        """Mark job as completed."""
        user = CurrentUserResolver.get_current_user()
        if not user:
            flash("You must be logged in to change job stats.", "danger")
            return

        try:
            job = self.jobs_service.get_job(job_id, job_type)
        except LookupError:
            flash("Job not found.", "warning")
            return

        if not self.can_manage_job(job, user):
            flash("You don't have permission to change job stats.", "danger")
            return

        try:
            self.jobs_service.mark_as_completed(job)
        except Exception:
            flash(f"Can't mark job {job_id} as completed.", "danger")
            return

        return

    # ================================
    # Jobs handlers
    # ================================

    def jobs_list_handler(self, template_data: JobData, form: Any | None = None) -> str:
        """Render the jobs list dashboard for any job type."""
        try:
            jobs = self.jobs_service.list_jobs(
                limit=100,
                job_type=template_data.job_type,
            )
        except Exception:  # pragma: no cover - defensive guard
            logger.exception("Unable to load jobs list.")
            flash("Unable to load jobs list.", "danger")
            jobs: list[Any] = []

        return render_template(
            template_data.job_list_template,
            template_data=template_data,
            form=form,
            jobs=jobs,
            bp_name=self.bp_name,
            details_layout=self.details_layout,
        )

    def job_detail_handler(
        self,
        job_id: int,
        template_data: JobData,
    ) -> Response | str:
        """Render the job detail page for any job type."""
        job_type = template_data.job_type

        try:
            job = self.jobs_service.get_job(job_id, job_type)
        except LookupError:
            logger.error("Job not found: id=%s, type=%s", job_id, job_type)
            flash(f"Job id {job_id} with {job_type=} was not found", "warning")
            return redirect(
                url_for(f"{self.bp_name}.jobs_list", job_type=job_type),
            )  # pyright: ignore[reportReturnType]

        # Load job result if available
        result_data = (self.jobs_files_service.load_result(job.result_file) or {}) if job.result_file else {}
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

        return render_template(
            template_data.job_details_template,
            template_data=template_data,
            job=job,
            result_data=result_data,
            bp_name=self.bp_name,
            details_layout=self.details_layout,
        )


class BaseJobView(BaseMethodView):
    """Base MethodView providing access to job data configuration and helper methods."""

    def __init__(
        self,
        jobs_data_infos: dict[str, JobData],
        bp_name: str,
    ) -> None:
        self.jobs_data_infos = jobs_data_infos
        self.bp_name = bp_name
        self.app_settings = get_settings()
        self.details_layout = "admins/base1.html" if self.bp_name == "admin_panel.jobs" else "base.html"

        if self.bp_name == "admin_panel.jobs":
            jobs_dir = self.app_settings.paths.admin_jobs_path
        else:
            jobs_dir = self.app_settings.paths.jobs_path

        self.shared_service = SharedJobRoutes(
            bp_name=bp_name,
            jobs_dir=jobs_dir,
            details_layout=self.details_layout,
        )
        self.settings_service = self.shared_service.settings_service
        self.jobs_files_service = self.shared_service.jobs_files_service

    def _redirect_to_job_list(self, job_type: str) -> Response:
        url = f"{self.bp_name}.jobs_list"
        return redirect(url_for(url, job_type=job_type))  # pyright: ignore[reportReturnType]

    def _redirect_to_job_detail(self, job_type: str, job_id: int) -> Response:
        url = f"{self.bp_name}.job_detail"
        return redirect(url_for(url, job_type=job_type, job_id=job_id))  # pyright: ignore[reportReturnType]

    def load_form(self, template_data: JobData) -> FlaskForm | None:
        if template_data.form_class is None:
            return None

        all_settings = {}
        if template_data.load_settings:
            try:
                all_settings = self.settings_service.get_all_settings_ready()
            except Exception:  # pragma: no cover - defensive guard
                logger.exception("Unable to load settings.")
                all_settings = {}

        return template_data.form_class(
            all_settings=all_settings,
            request_args=request.args,
        )

    @staticmethod
    def _flash_all(messages: list[tuple[str, str]]) -> None:
        """Flash every message returned by the service."""
        for text, category in messages:
            flash(text, category)


class JobsListView(BaseJobView):
    """View to list background jobs for a given type."""

    VIEW_NAME = "jobs_list"
    VIEW_PATH = "/<string:job_type>"

    def get(self, job_type: str) -> str:
        template_data: JobData | None = self.jobs_data_infos.get(job_type)
        if not template_data:
            abort(404)

        form = self.load_form(template_data)
        return self.shared_service.jobs_list_handler(template_data, form)


class JobDetailView(BaseJobView):
    """View to show details of a specific job."""

    VIEW_NAME = "job_detail"
    VIEW_PATH = "/<string:job_type>/<int:job_id>"

    def get(self, job_type: str, job_id: int) -> Response | str:
        # Load template data
        template_data: JobData | None = self.jobs_data_infos.get(job_type)
        if not template_data:
            abort(404)

        # return self.job_details(template_data, job_id)
        return self.shared_service.job_detail_handler(job_id, template_data)


class StartJobView(BaseJobView):
    """View to trigger and start a new job."""

    decorators = [oauth_required]
    VIEW_NAME = "start_job"
    VIEW_PATH = "/<string:job_type>/start"

    def post(self, job_type: str) -> ResponseReturnValue:
        template_data: JobData | None = self.jobs_data_infos.get(job_type)
        if not template_data:
            abort(404)

        form_data = {}
        form = self.load_form(template_data)
        if form and template_data.form_class is not None:
            if not form.validate_on_submit():
                # return jsonify(form.errors)
                # target = request.referrer or url_for(f"{self.bp_name}.jobs_list", job_type=job_type)
                # return redirect(target)
                return self.shared_service.jobs_list_handler(template_data, form)
            form_data = form.data

        if template_data.request_form_handler:
            args = template_data.request_form_handler(request.form)
        else:
            args = request.form.to_dict()

        job_id = self.shared_service.start_job_handler(
            job_type,
            args,
            form_data=form_data,
        )

        if not job_id:
            return self._redirect_to_job_list(job_type)

        return self._redirect_to_job_detail(job_type, job_id)


class CancelJobView(BaseJobView):
    """View to cancel a running job."""

    decorators = [oauth_required]
    VIEW_NAME = "cancel_job"
    VIEW_PATH = "/<string:job_type>/<int:job_id>/cancel"

    def post(self, job_type: str, job_id: int) -> Response:
        if job_type not in self.jobs_data_infos:
            flash("Job type not found.", "warning")
            abort(404)

        result = self.shared_service.cancel_job_handler(job_id, job_type)

        if result == "job_detail":
            return self._redirect_to_job_detail(job_type, job_id)

        return self._redirect_to_job_list(job_type)


class DeleteJobView(BaseJobView):
    """View to delete a job."""

    decorators = [admin_required]
    VIEW_NAME = "delete_job"
    VIEW_PATH = "/<string:job_type>/<int:job_id>/delete"

    def post(self, job_type: str, job_id: int) -> Response:
        if job_type not in self.jobs_data_infos:
            abort(404)

        result = self.shared_service.delete_job_handler(job_id, job_type)

        if result == "job_detail":
            return self._redirect_to_job_detail(job_type, job_id)

        return self._redirect_to_job_list(job_type)


class MarkJobCompletedView(BaseJobView):
    """View to mark a job as completed."""

    decorators = [admin_required]
    VIEW_NAME = "mark_as_completed"
    VIEW_PATH = "/<string:job_type>/<int:job_id>/mark_as_completed"

    def post(self, job_type: str, job_id: int) -> Response:
        if job_type not in self.jobs_data_infos:
            abort(404)

        self.shared_service.mark_as_completed_handler(job_id, job_type)

        return self._redirect_to_job_detail(job_type, job_id)


class ReadJobResultFileView(BaseJobView):
    """View to retrieve raw job result JSON data."""

    decorators = [oauth_required]
    VIEW_NAME = "read_job_result_file"
    VIEW_PATH = "/job-file/<string:result_file>/<string:job_type>"

    def get(self, result_file: str, job_type: str) -> ResponseReturnValue:
        if job_type not in self.jobs_data_infos:
            abort(404)

        result_data = self.jobs_files_service.load_result(result_file)
        if result_data is None:
            result_data = {"errors": [{"error": "Job file not found"}]}

        return jsonify(result_data)


class ReadJobLogFileView(BaseJobView):
    decorators = [oauth_required]
    # {{ url_for(bp_name ~ 'job_logs_file', job_id=job.id, job_type=job.job_type, filelog='stderr') }}
    VIEW_NAME = "job_logs_file"
    VIEW_PATH = "/job-log-file/<string:job_id>/<string:job_type>/<string:filelog>"

    def get(self, job_id: str, job_type: str, filelog: str):
        if job_type not in self.jobs_data_infos:
            abort(404)

        if filelog not in LOG_FILE_STREAMS:
            abort(404)

        name = tf_job_name(job_type, int(job_id))
        suffix = "err" if filelog == "stderr" else "out"

        tfj_jobs_path = self.app_settings.paths.log_dir / "tfj_jobs"
        file_path = tfj_jobs_path / f"{name}.{suffix}"

        text = ""

        try:
            text = file_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            flash("Log file not found.", "warning")
        except Exception as e:
            logger.exception("Error reading log file")
            flash(f"Error reading log file: {e}", "warning")

        lines = request.args.get("lines", DEFAULT_LOG_LINES, type=int)

        page = JobLogsPage.read(job_id, text, lines)

        self._flash_all(page.messages)
        return render_template(
            "jobs_templates/job_logs.html",
            **page.to_context(),
        )


class DrawResultFileView(BaseJobView):
    """View to fetch paginated/filtered result entries for DataTables."""

    VIEW_NAME = "draw_result_file"
    VIEW_PATH = "/<string:job_type>/file/<int:file_number>/<string:list_name>"

    def get(
        self,
        file_number: int,
        job_type: str,
        list_name: str = "files_failed",
    ) -> Response:
        if job_type not in self.jobs_data_infos:
            abort(404)

        data = self.read_result_file(
            request=request,
            file_number=file_number,
            job_type=job_type,
            list_name=list_name,
        )

        return jsonify(data)

    def _load_list(
        self,
        result_data: dict[str, Any],
        result_file: str,
        list_name: str = "files_failed",
    ) -> list[Any]:
        list_data = result_data.get(list_name) or []
        if list_data and not isinstance(list_data, list):
            logger.warning(
                "Expected list for '%s' in result file '%s', got %s",
                list_name,
                result_file,
                type(list_data),
            )
            list_data = []

        if list_data and isinstance(list_data[0], str):
            list_data = self.convert_str_list_to_dict(list_data, list_name)

        return list_data

    def read_result_file(
        self,
        request: Request,
        file_number: int,
        job_type: str,
        list_name: str = "files_failed",
    ) -> ResponseReturnValue:
        """
        http://127.0.0.1:5000/jobs/copy_svg_langs/file/439/files_failed
        """
        # copy_svg_langs_job_439.json
        result_file = f"{job_type}_job_{file_number}.json"

        result_data = self.jobs_files_service.load_result(result_file)

        list_data = []
        if result_data:
            list_data = self._load_list(result_data, result_file, list_name)

        return DataTableAjaxHelper.ajax_result(
            raw=dict(request.args),
            list_data=list_data,
            row_keys=[],
            add_index=True,
        )

    @staticmethod
    def convert_str_list_to_dict(
        list_data: list[str],
        list_name: str,
    ) -> list[dict[str, str]] | list[str]:
        """
        Convert a list of strings into a list of dictionaries with a single key
        """
        list_with_titles = {
            "pages_missing",
        }

        if list_name in list_with_titles:
            return [{"title": item, "msg": "", "status": "skipped"} for item in list_data]
        return list_data


class AllJobsListView(BaseJobView):
    """List all jobs across every job type."""

    VIEW_NAME = "all_jobs_list"
    VIEW_PATH = "/list"

    def get(self) -> str:
        try:
            jobs = self.shared_service.jobs_service.list_jobs(limit=100)
        except Exception:  # pragma: no cover - defensive guard
            logger.exception("Unable to load jobs list.")
            flash("Unable to load jobs list.", "danger")
            jobs = []

        return render_template(
            "jobs_templates/all_jobs_list.html",
            jobs=jobs,
            bp_name=self.bp_name,
            details_layout=self.details_layout,
        )


__all__ = [
    "BaseJobView",
    "CancelJobView",
    "DeleteJobView",
    "ReadJobLogFileView",
    "DrawResultFileView",
    "JobDetailView",
    "JobsListView",
    "MarkJobCompletedView",
    "ReadJobResultFileView",
    "SharedJobRoutes",
    "StartJobView",
    "AllJobsListView",
]
