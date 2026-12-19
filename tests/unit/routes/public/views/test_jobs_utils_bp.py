"""Unit tests for src/main_app/routes/public/jobs_utils_bp.py."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
from flask import Blueprint
from src.main_app.routes.public.views.jobs_utils_bp import UtilsJobsBpRoutes


class TestUtilsJobsBpRoutes:
    def test_init_creates_blueprint(self):
        bp = Blueprint("test_utils", __name__, url_prefix="/jobs_utils")
        UtilsJobsBpRoutes().register(bp)
        assert bp.name == "test_utils"


@pytest.mark.usefixtures("mock_app")
class TestServeDownloadMainFile:
    def test_serves_file(self, test_client, monkeypatch, tmp_path):
        main_files = tmp_path / "main_files"
        main_files.mkdir()
        (main_files / "test.svg").write_text("<svg/>")
        mock_settings = MagicMock()
        mock_settings.paths.flask_data_dir = str(main_files)
        monkeypatch.setattr(
            "src.main_app.routes.public.views.jobs_utils_bp.Settings.load", Mock(return_value=mock_settings)
        )
        admin_user = MagicMock(is_active_admin=True)
        monkeypatch.setattr(
            "src.main_app.decorators.admin_decorators.CurrentUserResolver.get_current_user", lambda: admin_user
        )
        from werkzeug.wrappers import Response as WerkzeugResponse

        def _fake_send(d, f):
            resp = WerkzeugResponse(f"content:{f}", mimetype="image/svg+xml")
            return resp

        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.send_from_directory", _fake_send)
        resp = test_client.get("/jobs_utils/download_main_files/file/test.svg")
        assert resp.status_code == 200


class TestServeCropFiles:
    """
    TODO: These tests never exercise the routes they name. bp.deferred_functions is only iterated, so serve_crop_original_file and compare_crop_files are never called, and nothing is asserted about the File: stripping or template rendering behavior.
    """

    def test_original_file_strips_file_prefix(self, monkeypatch):

        bp = Blueprint("jobs_utils", __name__, url_prefix="/jobs_utils")
        UtilsJobsBpRoutes().register(bp)
        mock_send = Mock()
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.send_from_directory", mock_send)
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.Path", lambda p: Path(p))

        for _rule in bp.deferred_functions:
            pass

    def test_compare_crop_files_renders(self, monkeypatch):
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.render_template", lambda t, **c: c)

        bp = Blueprint("jobs_utils", __name__, url_prefix="/jobs_utils")
        UtilsJobsBpRoutes().register(bp)
        for _rule in bp.deferred_functions:
            pass


@pytest.mark.usefixtures("mock_app")
class TestDownloadAllMainFiles:
    def test_download_success(self, test_client, monkeypatch):
        admin_user = MagicMock(is_active_admin=True)
        monkeypatch.setattr(
            "src.main_app.decorators.admin_decorators.CurrentUserResolver.get_current_user", lambda: admin_user
        )
        mock_zip = Mock()
        mock_zip.return_value = ("zip_content", 200)
        monkeypatch.setattr(
            "src.main_app.routes.public.views.jobs_utils_bp.ZipProvider.create_main_files_zip", mock_zip
        )
        mock_settings2 = MagicMock()
        mock_settings2.paths.flask_data_dir = "/tmp"
        monkeypatch.setattr(
            "src.main_app.routes.public.views.jobs_utils_bp.Settings.load", Mock(return_value=mock_settings2)
        )

        resp = test_client.get("/jobs_utils/download_main_files/download-all")
        assert resp.status_code == 200

    def test_download_not_found(self, test_client, monkeypatch):
        admin_user = MagicMock(is_active_admin=True)
        monkeypatch.setattr(
            "src.main_app.decorators.admin_decorators.CurrentUserResolver.get_current_user", lambda: admin_user
        )
        mock_zip = Mock()
        mock_zip.return_value = ("Not found", 404)
        monkeypatch.setattr(
            "src.main_app.routes.public.views.jobs_utils_bp.ZipProvider.create_main_files_zip", mock_zip
        )
        mock_flash = Mock()
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.flash", mock_flash)
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.redirect", lambda x: f"redirect:{x}")
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.url_for", lambda x, **kw: f"/{x}")
        resp = test_client.get("/jobs_utils/download_main_files/download-all", follow_redirects=True)
        assert resp.status_code == 200
        mock_flash.assert_called_once_with("Not found", "warning")

    def test_download_error(self, test_client, monkeypatch):
        admin_user = MagicMock(is_active_admin=True)
        monkeypatch.setattr(
            "src.main_app.decorators.admin_decorators.CurrentUserResolver.get_current_user", lambda: admin_user
        )
        mock_zip = Mock()
        mock_zip.return_value = ("Error", 500)
        monkeypatch.setattr(
            "src.main_app.routes.public.views.jobs_utils_bp.ZipProvider.create_main_files_zip", mock_zip
        )
        mock_flash = Mock()
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.flash", mock_flash)
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.redirect", lambda x: f"redirect:{x}")
        monkeypatch.setattr("src.main_app.routes.public.views.jobs_utils_bp.url_for", lambda x, **kw: f"/{x}")
        resp = test_client.get("/jobs_utils/download_main_files/download-all", follow_redirects=True)
        assert resp.status_code == 200
        mock_flash.assert_called_once_with("Error", "danger")
