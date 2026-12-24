"""Shared job route handlers and MethodViews used by both admin and public job blueprints."""

from __future__ import annotations

import logging
from typing import Any, NoReturn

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
from flask_wtf import FlaskForm

from ...app_services.toolforge_views_service.toolforge_jobs_mapping import DEFAULT_LOG_LINES, JobLogsPage
from ...config import Settings
from ...decorators import admin_required, oauth_required
from ...jobs.backends.toolforge_backend import tf_job_name
from ...jobs.objects import JobData
from ..base import BaseMethodView, RouteResponse
from .datatable_ajax_helper import DataTableAjaxHelper
from .jobs_managements import JobsManagements

LOG_FILE_STREAMS = ("stdout", "stderr")
logger = logging.getLogger(__name__)


class BaseJobView(BaseMethodView):
    """Base MethodView providing access to job data configuration and helper methods."""

    def __init__(
        self,
        jobs_data_infos: dict[str, JobData],
        bp_name: str,
    ) -> None:
        self.jobs_data_infos = jobs_data_infos
        self.bp_name = bp_name
        self.app_settings = Settings.load()
        self.details_layout = "admins/base1.html" if self.bp_name == "admin_panel.jobs" else "base.html"

        if self.bp_name == "admin_panel.jobs":
            jobs_dir = self.app_settings.paths.admin_jobs_path
        else:
            jobs_dir = self.app_settings.paths.jobs_path

        self.shared_service = JobsManagements(
            bp_name=bp_name,
            jobs_dir=jobs_dir,
            details_layout=self.details_layout,
        )
        self.settings_service = self.shared_service.settings_service
        self.jobs_files_service = self.shared_service.jobs_files_service

    def _redirect_to_job_list(self, job_type: str) -> RouteResponse:
        url = f"{self.bp_name}.jobs_list"
        return redirect(url_for(url, job_type=job_type))

    def _redirect_to_job_detail(self, job_type: str, job_id: int) -> RouteResponse:
        url = f"{self.bp_name}.job_detail"
        return redirect(url_for(url, job_type=job_type, job_id=job_id))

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

    def load_job_information(self, job_type) -> JobData | None:
        data: JobData | None = self.jobs_data_infos.get(job_type)
        return data

    def abort_bad_job_type(self) -> NoReturn:
        abort(404, description="Job type not valid.")


class JobsListView(BaseJobView):
    """View to list background jobs for a given type."""

    VIEW_NAME = "jobs_list"
    VIEW_PATH = "/<string:job_type>"

    def get(self, job_type: str) -> RouteResponse:
        template_data = self.load_job_information(job_type)
        if not template_data:
            self.abort_bad_job_type()

        form = self.load_form(template_data)
        jobs = self.shared_service.jobs_list_handler(template_data.job_type, limit=100)

        if not jobs:
            flash("Unable to load jobs list.", "danger")

        return render_template(
            template_data.job_list_template,
            template_data=template_data,
            form=form,
            jobs=jobs,
            bp_name=self.bp_name,
            details_layout=self.details_layout,
        )


class JobDetailView(BaseJobView):
    """View to show details of a specific job."""

    VIEW_NAME = "job_detail"
    VIEW_PATH = "/<string:job_type>/<int:job_id>"

    def get(self, job_type: str, job_id: int) -> RouteResponse:
        # Load template data
        template_data = self.load_job_information(job_type)
        if not template_data:
            self.abort_bad_job_type()

        job = self.shared_service.get_job_record(job_id, job_type)

        if not job:
            flash(f"Job id {job_id} with {job_type=} was not found", "warning")
            return redirect(url_for(f"{self.bp_name}.jobs_list", job_type=job_type))

        result_data = self.shared_service.job_details_handler(job)

        return render_template(
            template_data.job_details_template,
            template_data=template_data,
            job=job,
            result_data=result_data,
            bp_name=self.bp_name,
            details_layout=self.details_layout,
        )


class StartJobView(BaseJobView):
    """View to trigger and start a new job."""

    decorators = [oauth_required]
    VIEW_NAME = "start_job"
    VIEW_PATH = "/<string:job_type>/start"

    def post(self, job_type: str) -> RouteResponse:
        template_data = self.load_job_information(job_type)
        if not template_data:
            self.abort_bad_job_type()

        form_data = {}

        form = self.load_form(template_data)
        if form and template_data.form_class is not None:
            if not form.validate_on_submit():
                return render_template(
                    template_data.job_list_template,
                    template_data=template_data,
                    form=form,
                    jobs=[],
                    bp_name=self.bp_name,
                    details_layout=self.details_layout,
                )
            form_data = form.data

        if template_data.request_form_handler:
            args = template_data.request_form_handler(request.form)
        else:
            args = request.form.to_dict()

        result = self.shared_service.start_job_handler(
            job_type,
            args,
            form_data=form_data,
        )
        self._flash_all(result.messages)

        if not result.job_id:
            return self._redirect_to_job_list(job_type)

        return self._redirect_to_job_detail(job_type, result.job_id)


class CancelJobView(BaseJobView):
    """View to cancel a running job."""

    decorators = [oauth_required]
    VIEW_NAME = "cancel_job"
    VIEW_PATH = "/<string:job_type>/<int:job_id>/cancel"

    def post(self, job_type: str, job_id: int) -> RouteResponse:
        if not self.load_job_information(job_type):
            flash("Job type not found.", "warning")
            self.abort_bad_job_type()

        result = self.shared_service.cancel_job_handler(job_id, job_type)
        self._flash_all(result.messages)

        if not result.job_id:
            return self._redirect_to_job_list(job_type)

        return self._redirect_to_job_detail(job_type, result.job_id)


class DeleteJobView(BaseJobView):
    """View to delete a job."""

    decorators = [admin_required]
    VIEW_NAME = "delete_job"
    VIEW_PATH = "/<string:job_type>/<int:job_id>/delete"

    def post(self, job_type: str, job_id: int) -> RouteResponse:
        if not self.load_job_information(job_type):
            self.abort_bad_job_type()

        result = self.shared_service.delete_job_handler(job_id, job_type)
        self._flash_all(result.messages)

        if result.redirect_endpoint == "job_detail":
            return self._redirect_to_job_detail(job_type, job_id)

        return self._redirect_to_job_list(job_type)


class MarkJobCompletedView(BaseJobView):
    """View to mark a job as completed."""

    decorators = [admin_required]
    VIEW_NAME = "mark_as_completed"
    VIEW_PATH = "/<string:job_type>/<int:job_id>/mark_as_completed"

    def post(self, job_type: str, job_id: int) -> RouteResponse:
        if not self.load_job_information(job_type):
            self.abort_bad_job_type()

        result = self.shared_service.mark_as_completed_handler(job_id, job_type)
        self._flash_all(result.messages)

        return self._redirect_to_job_detail(job_type, job_id)


class ReadJobResultFileView(BaseJobView):
    """View to retrieve raw job result JSON data."""

    decorators = [oauth_required]
    VIEW_NAME = "read_job_result_file"
    VIEW_PATH = "/job-file/<string:result_file>/<string:job_type>"

    def get(self, result_file: str, job_type: str) -> RouteResponse:
        if not self.load_job_information(job_type):
            self.abort_bad_job_type()

        result_data = self.jobs_files_service.load_result(result_file)
        if result_data is None:
            result_data = {"errors": [{"error": "Job file not found"}]}

        return jsonify(result_data)


class ReadJobLogFileView(BaseJobView):
    decorators = [oauth_required]
    # {{ url_for(bp_name ~ 'job_logs_file', job_id=job.id, job_type=job.job_type, filelog='stderr') }}
    VIEW_NAME = "job_logs_file"
    VIEW_PATH = "/job-log-file/<string:job_id>/<string:job_type>/<string:filelog>"

    def get(self, job_id: str, job_type: str, filelog: str) -> RouteResponse:
        if not self.load_job_information(job_type):
            self.abort_bad_job_type()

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
    ) -> RouteResponse:
        if not self.load_job_information(job_type):
            self.abort_bad_job_type()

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
    ) -> dict[str, Any]:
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

    def get(self) -> RouteResponse:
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
    "AllJobsListView",
    "BaseJobView",
    "CancelJobView",
    "DeleteJobView",
    "DrawResultFileView",
    "JobDetailView",
    "JobsListView",
    "JobsManagements",
    "MarkJobCompletedView",
    "ReadJobLogFileView",
    "ReadJobResultFileView",
    "StartJobView",
]
