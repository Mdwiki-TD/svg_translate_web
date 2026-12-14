"""Unit tests for src/main_app/routes/public/views/profile_view.py."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from flask.testing import FlaskClient
from src.main_app.database.services import JobsDbService, JobStats, UserJobsStats


class MockUser:
    def __init__(self, username: str = "testuser", is_active_admin: bool = False) -> None:
        self.username = username
        self.is_active_admin = is_active_admin


MOCK_JOBS_DATA_PUBLIC: dict[str, MagicMock] = {
    "job_type_1": MagicMock(),
    "job_type_2": MagicMock(),
}


@pytest.fixture(autouse=True)
def _mock_jobs_data_public(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.main_app.routes.public.views.profile_view.jobs_data_public",
        MOCK_JOBS_DATA_PUBLIC,
    )


@pytest.fixture
def seeded_jobs(sqlite_db_session) -> None:
    svc = JobsDbService(session=sqlite_db_session)
    svc.create_job("job_type_1", "alice")
    svc.create_job("job_type_2", "alice")
    svc.create_job("job_type_3", "other_user")


class TestDashboard:
    def test_dashboard_without_username_and_logged_in(
        self,
        test_client: FlaskClient,
        monkeypatch: pytest.MonkeyPatch,
        seeded_jobs: None,
    ) -> None:
        monkeypatch.setattr(
            "src.main_app.routes.public.views.profile_view.CurrentUserResolver.get_current_user",
            lambda: MockUser(username="alice"),
        )
        resp = test_client.get("/profile/")
        assert resp.status_code == 200
        assert b"alice" in resp.data

    def test_dashboard_without_username_and_not_logged_in(
        self,
        test_client: FlaskClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            "src.main_app.routes.public.views.profile_view.CurrentUserResolver.get_current_user",
            lambda: None,
        )
        resp = test_client.get("/profile/")
        assert resp.status_code == 200

    def test_dashboard_with_username_and_admin(
        self,
        test_client: FlaskClient,
        monkeypatch: pytest.MonkeyPatch,
        seeded_jobs: None,
    ) -> None:
        monkeypatch.setattr(
            "src.main_app.routes.public.views.profile_view.CurrentUserResolver.get_current_user",
            lambda: MockUser(username="admin", is_active_admin=True),
        )
        resp = test_client.get("/profile/other_user")
        assert resp.status_code == 200
        assert b"other_user" in resp.data

    def test_dashboard_with_username_and_non_admin(
        self,
        test_client: FlaskClient,
        monkeypatch: pytest.MonkeyPatch,
        seeded_jobs: None,
    ) -> None:
        monkeypatch.setattr(
            "src.main_app.routes.public.views.profile_view.CurrentUserResolver.get_current_user",
            lambda: MockUser(username="regular_user"),
        )
        resp = test_client.get("/profile/other_user")
        assert resp.status_code == 200
        assert b"other_user" in resp.data

    def test_dashboard_renders_correct_template_variables(
        self,
        test_client: FlaskClient,
        monkeypatch: pytest.MonkeyPatch,
        seeded_jobs: None,
    ) -> None:
        monkeypatch.setattr(
            "src.main_app.routes.public.views.profile_view.CurrentUserResolver.get_current_user",
            lambda: MockUser(username="alice"),
        )
        resp = test_client.get("/profile/")
        assert resp.status_code == 200
        assert b"alice" in resp.data

    def test_dashboard_passes_dataclass_attributes_to_template(
        self,
        test_client: FlaskClient,
        monkeypatch: pytest.MonkeyPatch,
        seeded_jobs: None,
    ) -> None:
        captured: dict[str, object] = {}

        def capture_template(template: str, **context: object) -> str:
            captured["template"] = template
            captured.update(context)
            return "profile response"

        monkeypatch.setattr(
            "src.main_app.routes.public.views.profile_view.CurrentUserResolver.get_current_user",
            lambda: MockUser(username="alice"),
        )
        monkeypatch.setattr("src.main_app.routes.public.views.profile_view.render_template", capture_template)

        response = test_client.get("/profile/")

        assert response.status_code == 200
        assert captured["template"] == "profile.html"
        assert isinstance(captured["stats"], JobStats)
        assert captured["stats"].total == 2  # type: ignore[union-attr]
        assert len(captured["recent_jobs"]) == 2  # type: ignore[arg-type]

    def test_dashboard_uses_empty_dataclass_fallback_when_loading_fails(
        self,
        test_client: FlaskClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        captured: dict[str, object] = {}

        def capture_template(template: str, **context: object) -> str:
            captured["template"] = template
            captured.update(context)
            return "profile fallback"

        def raise_loading_error(*_args: object, **_kwargs: object) -> UserJobsStats:
            raise RuntimeError("database unavailable")

        monkeypatch.setattr(
            "src.main_app.routes.public.views.profile_view.CurrentUserResolver.get_current_user",
            lambda: MockUser(username="admin", is_active_admin=True),
        )
        monkeypatch.setattr(JobsDbService, "get_all_user_jobs_stats", raise_loading_error)
        monkeypatch.setattr("src.main_app.routes.public.views.profile_view.render_template", capture_template)

        response = test_client.get("/profile/other_user")

        assert response.status_code == 200
        assert captured["template"] == "profile.html"
        assert captured["stats"] == JobStats()
        assert captured["recent_jobs"] == []
