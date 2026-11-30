"""Shared job route handlers and MethodViews used by both admin and public job blueprints."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from flask import (
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask.typing import ResponseReturnValue
from flask.views import MethodView
from flask.wrappers import Response
from flask_wtf import FlaskForm

from ...config import get_settings
from ...database.exceptions import DuplicateRecordError
from ...database.models import JobRecord
from ...database.services import JobsService, SettingsService
from ...decorators import admin_required, oauth_required
from ...io.jobs_files_service import JobFilesService
from ...jobs.jobs_lifetime.jobs_canceller import JobCanceller
from ...jobs.jobs_lifetime.jobs_starter import JobStarter
from ...jobs.objects import JobData
from ...services.auth.current_user_resolver import CurrentUserResolver
from .routes_utils import RequestContextHelper

logger = logging.getLogger(__name__)


class SharedJobRoutes:
    """Helper service for core job logic across view classes."""

    def __init__(
        self,
        bp_name: str,
        jobs_dir: Path,
        details_layout: str = "",
        jobs_service: JobsService | None = None,
        settings_service: SettingsService | None = None,
    ) -> None:
        self.bp_name = bp_name
        self.details_layout = details_layout
        self.job_service = jobs_service or JobsService()
        self.settings_service = settings_service or SettingsService()
        self.jobs_files_service = JobFilesService(jobs_dir=jobs_dir)
        self.jobs_canceller = JobCanceller(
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
            job = self.job_service.get_job(job_id, job_type)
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
            job = self.job_service.get_job(job_id, job_type)
        except LookupError:
            flash("Job not found.", "warning")
            return "jobs_list"

        if not self.can_manage_job(job, user):
            flash("You don't have permission to delete this job.", "danger")
            return "job_detail"

        try:
            if self.jobs_canceller.cancel(job_id, job_type, job):
                logger.info("Cancelled running job %s before deletion", job_id)

            if self.job_service.delete_job_by_id_and_type(job_id, job_type):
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
            job = self.job_service.get_job(job_id, job_type)
        except LookupError:
            flash("Job not found.", "warning")
            return

        if not self.can_manage_job(job, user):
            flash("You don't have permission to change job stats.", "danger")
            return

        try:
            self.job_service.mark_as_completed(job)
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
            jobs = self.job_service.list_jobs(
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
            job = self.job_service.get_job(job_id, job_type)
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


class BaseJobView(MethodView):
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


class JobsListView(BaseJobView):
    """View to list background jobs for a given type."""

    def get(self, job_type: str) -> str:
        template_data: JobData | None = self.jobs_data_infos.get(job_type)
        if not template_data:
            abort(404)

        form = self.load_form(template_data)
        return self.shared_service.jobs_list_handler(template_data, form)


class JobDetailView(BaseJobView):
    """View to show details of a specific job."""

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

    def post(self, job_type: str, job_id: int) -> Response:
        if job_type not in self.jobs_data_infos:
            abort(404)

        self.shared_service.mark_as_completed_handler(job_id, job_type)

        return self._redirect_to_job_detail(job_type, job_id)


class ReadJobResultFileView(BaseJobView):
    """View to retrieve raw job result JSON data."""

    decorators = [oauth_required]

    def get(self, result_file: str, job_type: str) -> ResponseReturnValue:
        if job_type not in self.jobs_data_infos:
            abort(404)

        result_data = self.jobs_files_service.load_result(result_file)
        if result_data is None:
            result_data = {"errors": [{"error": "Job file not found"}]}

        return jsonify(result_data)


class DrawResultFileView(BaseJobView):
    """View to fetch paginated/filtered result entries for DataTables."""

    def get(
        self,
        file_number: int,
        job_type: str,
        list_name: str = "files_failed",
    ) -> Response:
        if job_type not in self.jobs_data_infos:
            abort(404)

        # DataTables' default GET param names
        draw = request.args.get("draw", 1, type=int)
        start = request.args.get("start", 0, type=int)
        length = request.args.get("length", 10, type=int)
        search_value = request.args.get("search[value]", "", type=str).strip().lower()

        data = self.read_result_file(
            file_number=file_number,
            job_type=job_type,
            list_name=list_name,
            draw=draw,
            start=start,
            length=length,
            search_value=search_value,
        )

        return jsonify(data)

    def _load_list(
        self,
        result_data: dict[str, Any],
        result_file: str,
        list_name: str = "files_failed",
    ):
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
        file_number: int,
        job_type: str,
        list_name: str = "files_failed",
        draw: int = 1,
        start: int = 0,
        length: int = 10,
        search_value: str = "",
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

        records_total = len(list_data)

        # --- search/filter ---
        if search_value:
            filtered = [item for item in list_data if self._row_matches_search(item, search_value)]
        else:
            filtered = list_data

        records_filtered = len(filtered)

        # --- pagination ---
        if length == -1:
            # DataTables sends length=-1 for "show all"
            page = filtered[start:]
        else:
            page = filtered[start : start + length]

        return {
            "draw": draw,
            "recordsTotal": records_total,
            "recordsFiltered": records_filtered,
            "data": page,
        }

    @staticmethod
    def _row_matches_search(item: dict | Any, search_value: str) -> bool:
        """
        Basic substring search across the fields that matter for this table.
        Extend this list if you want status/step messages searchable too.
        """
        title = str(item.get("title", "")).lower()
        from_title = str(item.get("from_title", "")).lower()
        redirect_to = str(item.get("redirect_to", "")).lower()
        final_target = str(item.get("final_target", "")).lower()
        status = str(item.get("status", "")).lower()
        return (
            search_value in title
            or search_value in from_title
            or search_value in redirect_to
            or search_value in final_target
            or search_value in status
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
    def get(self) -> str:
        try:
            jobs = self.shared_service.job_service.list_jobs(limit=100)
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
    "DrawResultFileView",
    "JobDetailView",
    "JobsListView",
    "MarkJobCompletedView",
    "ReadJobResultFileView",
    "SharedJobRoutes",
    "StartJobView",
    "AllJobsListView",
]
