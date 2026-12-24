"""Client integration tests for shared_jobs_view routes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from unittest.mock import MagicMock

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from src.main_app.database.exceptions import DuplicateRecordError
from src.main_app.routes.public.shared_jobs_registrar import JobsManagementsRegistrar


@dataclass
class MockRouteDeps:
    admin_load_user: MagicMock = field(default_factory=MagicMock)
    cancel_job_worker: MagicMock = field(default_factory=MagicMock)
    delete_job: MagicMock = field(default_factory=MagicMock)
    delete_job_by_id_and_type: MagicMock = field(default_factory=MagicMock)
    get_all_settings_ready: MagicMock = field(default_factory=MagicMock)
    get_current_user: MagicMock = field(default_factory=MagicMock)
    get_job: MagicMock = field(default_factory=MagicMock)
    list_jobs: MagicMock = field(default_factory=MagicMock)
    load_auth_payload: MagicMock = field(default_factory=MagicMock)
    load_job_result: MagicMock = field(default_factory=MagicMock)
    start_job: MagicMock = field(default_factory=MagicMock)


@pytest.fixture
def mock_job() -> MagicMock:
    job = MagicMock()
    job.id = 1
    job.job_type = "test_job"
    job.username = "testuser"
    job.status = "running"
    job.result_file = None
    job.error_message = None
    return job


@pytest.fixture
def mock_user() -> MagicMock:
    user = MagicMock()
    user.username = "testuser"
    user.is_active_admin = False
    return user


@pytest.fixture
def mock_jobs_data() -> dict[str, MagicMock]:
    return {
        "test_job": MagicMock(
            job_type="test_job",
            job_list_template="test_list.html",
            job_details_template="test_detail.html",
            job_name="Test Job",
            start_confirm_message="Start?",
            load_settings=False,
            form_class=None,
            request_form_handler=None,
        ),
    }


@pytest.fixture
def route_deps(monkeypatch: pytest.MonkeyPatch, mock_user: MagicMock, mock_job: MagicMock) -> MockRouteDeps:
    from src.main_app.core.auth.current_user_resolver import CurrentUserResolver

    deps = MockRouteDeps()
    deps.get_current_user.return_value = mock_user
    deps.admin_load_user.return_value = MagicMock(username="admin", is_active_admin=True)
    deps.get_job.return_value = mock_job
    deps.list_jobs.return_value = [mock_job]
    deps.delete_job_by_id_and_type.return_value = True
    deps.delete_job.return_value = True
    deps.cancel_job_worker.return_value = True
    deps.load_auth_payload.return_value = {"token": "abc"}
    deps.load_job_result.return_value = {"result": "ok"}
    deps.start_job.return_value = 42

    # Patch the class directly — a single setattr covers all modules that
    # import CurrentUserResolver (jobs_managements, auth_decorators, admin_decorators)
    # because they all share the same class object.
    monkeypatch.setattr(CurrentUserResolver, "get_current_user", deps.get_current_user)
    monkeypatch.setattr("src.main_app.routes.public.jobs_managements.JobsDbService.get_job", deps.get_job)
    monkeypatch.setattr("src.main_app.routes.public.jobs_managements.JobsDbService.list_jobs", deps.list_jobs)
    monkeypatch.setattr(
        "src.main_app.routes.public.jobs_managements.JobsDbService.delete_job_by_id_and_type",
        deps.delete_job_by_id_and_type,
    )
    monkeypatch.setattr(
        "src.main_app.routes.public.jobs_managements.JobsDbService.delete_by_id",
        deps.delete_job,
    )
    monkeypatch.setattr(
        "src.main_app.routes.public.jobs_managements.SettingsDbService.get_all_settings_ready",
        deps.get_all_settings_ready,
    )
    monkeypatch.setattr("src.main_app.routes.public.jobs_managements.JobCanceller.cancel", deps.cancel_job_worker)
    monkeypatch.setattr(
        "src.main_app.routes.public.jobs_managements.RequestContextHelper.load_auth_payload",
        deps.load_auth_payload,
    )
    monkeypatch.setattr("src.main_app.routes.public.jobs_managements.JobStarter.start", deps.start_job)
    monkeypatch.setattr(
        "src.main_app.routes.public.jobs_managements.JobFilesService.load_result",
        deps.load_job_result,
    )
    return deps


@pytest.fixture
def jobs_app(mock_jobs_data: dict[str, MagicMock], tmp_path: Any, route_deps: MockRouteDeps) -> Flask:
    templates_dir = tmp_path / "templates"
    templates_dir.mkdir()
    (templates_dir / "test_list.html").write_text("list_{{ template_data.job_type }}_{{ template_data.job_name }}")
    (templates_dir / "test_detail.html").write_text("detail_{{ job.id }}")

    app = Flask(__name__, template_folder=str(templates_dir))
    app.secret_key = "test"

    # Minimal auth blueprint so url_for("auth.login") succeeds
    auth_bp = Blueprint("auth", __name__, url_prefix="/auth")

    @auth_bp.route("/login")
    def login():
        return "login page", 200

    app.register_blueprint(auth_bp)

    bp = Blueprint("public_jobs", __name__, url_prefix="/jobs")
    original_kwargs = JobsManagementsRegistrar.register_extra_kwargs
    JobsManagementsRegistrar.register_extra_kwargs = {
        "jobs_data_infos": mock_jobs_data,
        "bp_name": "public_jobs",
    }
    try:
        JobsManagementsRegistrar.register(bp)
    finally:
        JobsManagementsRegistrar.register_extra_kwargs = original_kwargs

    app.register_blueprint(bp)
    return app


@pytest.fixture
def client(jobs_app: Flask) -> FlaskClient:
    return jobs_app.test_client()


class TestSharedJobsViewRoutes:
    def test_jobs_list_200(self, client: FlaskClient) -> None:
        resp = client.get("/jobs/test_job")
        assert resp.status_code == 200
        assert b"test_job" in resp.data

    def test_jobs_list_unknown_job_type_404(self, client: FlaskClient) -> None:
        resp = client.get("/jobs/nonexistent_type")
        assert resp.status_code == 404

    def test_job_detail_unknown_type_404(self, client: FlaskClient) -> None:
        resp = client.get("/jobs/nonexistent_type/1")
        assert resp.status_code == 404

    def test_cancel_job_redirects_to_detail_with_flash(self, client: FlaskClient) -> None:
        resp = client.post("/jobs/test_job/1/cancel")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/jobs/test_job/1")

        with client.session_transaction() as sess:
            flashes = sess.get("_flashes", [])
        assert ("success", "Job 1 cancellation requested.") in flashes

    def test_cancel_job_unknown_type_404(self, client: FlaskClient) -> None:
        resp = client.post("/jobs/nonexistent_type/1/cancel")
        assert resp.status_code == 404

    def test_cancel_job_not_logged_in_redirects_with_flash(
        self, client: FlaskClient, route_deps: MockRouteDeps
    ) -> None:
        route_deps.get_current_user.return_value = None
        route_deps.load_auth_payload.return_value = None
        resp = client.post("/jobs/test_job/1/cancel")
        assert resp.status_code == 302
        # oauth_required redirects to auth.login before the handler runs
        assert resp.headers["Location"].endswith("/auth/login")

    def test_start_job_redirects_to_detail_with_flash(self, client: FlaskClient) -> None:
        resp = client.post("/jobs/test_job/start", data={"key": "value"})
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/jobs/test_job/42")
        with client.session_transaction() as sess:
            flashes = sess.get("_flashes", [])
        assert ("success", "Job 42 started to test_job.") in flashes

    def test_start_job_unknown_type_404(self, client: FlaskClient) -> None:
        resp = client.post("/jobs/nonexistent_type/start", data={"key": "value"})
        assert resp.status_code == 404

    def test_start_job_failure_redirects_to_list_with_flash(
        self, client: FlaskClient, route_deps: MockRouteDeps
    ) -> None:
        route_deps.start_job.side_effect = DuplicateRecordError()
        resp = client.post("/jobs/test_job/start", data={"key": "value"})
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/jobs/test_job")
        with client.session_transaction() as sess:
            flashes = sess.get("_flashes", [])
        assert ("warning", "A job of this type is already running. Please wait for it to complete.") in flashes

    def test_delete_job_redirects_to_list_with_flash(self, client: FlaskClient, mock_user) -> None:
        mock_user.is_active_admin = True
        resp = client.post("/jobs/test_job/1/delete")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/jobs/test_job")
        with client.session_transaction() as sess:
            flashes = sess.get("_flashes", [])
        assert ("success", "Job 1 deleted successfully.") in flashes

    def test_delete_job_unknown_type_404(self, client: FlaskClient, mock_user) -> None:
        mock_user.is_active_admin = True
        resp = client.post("/jobs/nonexistent_type/1/delete")
        assert resp.status_code == 404

    def test_delete_job_not_admin_403(self, client: FlaskClient, route_deps: MockRouteDeps) -> None:
        route_deps.get_current_user.return_value = MagicMock(username="regular", is_active_admin=False)
        resp = client.post("/jobs/test_job/1/delete")
        assert resp.status_code == 403

    def test_delete_job_not_logged_in_302(
        self,
        client: FlaskClient,
        route_deps: MockRouteDeps,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        route_deps.admin_load_user.return_value = None
        route_deps.get_current_user.return_value = None
        monkeypatch.setattr(
            "src.main_app.decorators.admin_decorators.url_for",
            lambda endpoint, **values: f"/{endpoint}",
        )
        resp = client.post("/jobs/test_job/1/delete")
        assert resp.status_code == 302
