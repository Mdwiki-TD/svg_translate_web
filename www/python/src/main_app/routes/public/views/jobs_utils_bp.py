"""Public routes for jobs utils."""

from __future__ import annotations

import logging
from pathlib import Path

from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    send_from_directory,
    url_for,
)
from flask.typing import ResponseReturnValue
from flask.wrappers import Response

from ....config import Settings
from ....decorators import admin_required
from ....jobs_workers.admin_jobs_workers.download_main_files import ZipProvider
from ...base import BaseMethodView, BaseViewsRegistrar, RouteResponse

logger = logging.getLogger(__name__)


def get_main_files_path() -> Path:
    app_settings = Settings.load()
    main_files_path = Path(app_settings.paths.flask_data_dir) / "main_files"
    main_files_path.mkdir(parents=True, exist_ok=True)
    return main_files_path


def get_crop_main_files_path() -> Path:
    app_settings = Settings.load()
    crop_main_files_path = app_settings.paths.flask_data_dir / "crop_main_files"
    crop_main_files_path.mkdir(parents=True, exist_ok=True)
    return crop_main_files_path


class ServeDownloadMainFileView(BaseMethodView):
    """View to serve a downloaded main file from the main_files_path directory."""

    decorators = [admin_required]

    def get(self, filename: str) -> Response:
        """Serve a downloaded main file from the main_files_path directory."""
        main_files_path = get_main_files_path()

        response = send_from_directory(main_files_path, filename)
        response.headers["Content-Security-Policy"] = "script-src 'none'; object-src 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


class DownloadAllMainFilesView(BaseMethodView):
    """View to download all main files as a zip archive."""

    decorators = [admin_required]

    def get(self) -> RouteResponse:
        """Download all main files as a zip archive."""
        main_files_path = get_main_files_path()

        response, status_code = ZipProvider(main_files_path=main_files_path).create_main_files_zip()

        # If the response is an error message (not a file), flash it and redirect
        if status_code != 200:
            flash(response, "warning" if status_code == 404 else "danger")
            return redirect(url_for("admin_panel.jobs.jobs_list", job_type="download_main_files"))

        return response


class ServeCropOriginalFileView(BaseMethodView):
    """View to serve an original file from the flask_data_dir/crop_main_files/original directory."""

    decorators = [admin_required]

    def get(self, filename: str) -> Response:
        """Serve an original file from the flask_data_dir/crop_main_files/original directory."""
        crop_main_files_path = get_crop_main_files_path()

        filename = filename.removeprefix("File:")
        response = send_from_directory(crop_main_files_path / "original", filename)
        response.headers["Content-Security-Policy"] = "script-src 'none'; object-src 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


class ServeCropCroppedFileView(BaseMethodView):
    """View to serve a cropped file from the flask_data_dir/crop_main_files/cropped directory."""

    decorators = [admin_required]

    def get(self, filename: str) -> Response:
        """Serve a cropped file from the flask_data_dir/crop_main_files/cropped directory."""
        crop_main_files_path = get_crop_main_files_path()
        filename = filename.removeprefix("File:")

        response = send_from_directory(crop_main_files_path / "cropped", filename)
        response.headers["Content-Security-Policy"] = "script-src 'none'; object-src 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


class CompareCropFilesView(BaseMethodView):
    """View to compare original and cropped files side by side."""

    decorators = [admin_required]

    def get(self, original: str, cropped: str) -> ResponseReturnValue:
        """Compare crop files."""
        original = original.removeprefix("File:")
        cropped = cropped.removeprefix("File:")
        return render_template(
            "admins/compare_crop_files.html",
            file_original=original,
            file_cropped=cropped,
        )


class UtilsJobsBpRoutes(BaseViewsRegistrar):
    """Registrar class to bind jobs utils MethodViews to a Blueprint."""

    NAME = "jobs_utils"
    URL_PREFIX = "/jobs_utils"

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register jobs utils URL rules on the provided blueprint with admin protection."""
        bp.add_url_rule(
            "/download_main_files/file/<string:filename>",
            view_func=ServeDownloadMainFileView.as_view("serve_download_main_file"),
        )
        bp.add_url_rule(
            "/download_main_files/download-all",
            view_func=DownloadAllMainFilesView.as_view("download_all_main_files"),
        )
        bp.add_url_rule(
            "/crop-main-files/original/<string:filename>",
            view_func=ServeCropOriginalFileView.as_view("serve_crop_original_file"),
        )
        bp.add_url_rule(
            "/crop-main-files/cropped/<string:filename>",
            view_func=ServeCropCroppedFileView.as_view("serve_crop_cropped_file"),
        )
        bp.add_url_rule(
            "/crop-main-files/compare/<string:original>/<string:cropped>",
            view_func=CompareCropFilesView.as_view("compare_crop_files"),
        )


__all__ = [
    "UtilsJobsBpRoutes",
]
