"""Unit tests for JobsManagements service."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from src.main_app.database.exceptions import DuplicateRecordError
from src.main_app.database.models import JobRecord
from src.main_app.database.services import JobsDbService
from src.main_app.routes.public.jobs_managements import JobsManagements, JobsManagementsResult


@dataclass
class MockJobsManagementsDeps:
    can_manage_job: MagicMock = field(default_factory=MagicMock)
    cancel_job_worker: MagicMock = field(default_factory=MagicMock)
    get_current_user: MagicMock = field(default_factory=MagicMock)
    load_auth_payload: MagicMock = field(default_factory=MagicMock)
    load_job_result: MagicMock = field(default_factory=MagicMock)
    start_job: MagicMock = field(default_factory=MagicMock)


@pytest.fixture
def mock_user() -> MagicMock:
    user = MagicMock()
    user.username = "testuser"
    user.is_active_admin = False
    return user


@pytest.fixture
def jobs_service(sqlite_db_session) -> JobsDbService:
    return JobsDbService(session=sqlite_db_session)


@pytest.fixture
def seeded_job(jobs_service: JobsDbService) -> JobRecord:
    return jobs_service.create_job("test_job", "testuser")


@pytest.fixture
def seeded_job_with_result(seeded_job: JobRecord, jobs_service: JobsDbService) -> JobRecord:
    return jobs_service.update_job_status(
        seeded_job.id,
        "completed",
        result_file="result.json",
        job_type="test_job",
    )


@pytest.fixture
def service_deps(monkeypatch: pytest.MonkeyPatch, mock_user: MagicMock) -> MockJobsManagementsDeps:
    deps = MockJobsManagementsDeps()
    monkeypatch.setattr(
        "src.main_app.routes.public.jobs_managements.CurrentUserResolver.get_current_user",
        deps.get_current_user,
    )
    monkeypatch.setattr(
        "src.main_app.routes.public.jobs_managements.JobsManagements.can_manage_job",
        deps.can_manage_job,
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

    deps.get_current_user.return_value = mock_user
    deps.can_manage_job.return_value = True
    deps.cancel_job_worker.return_value = False
    deps.load_auth_payload.return_value = {"token": "abc"}
    deps.start_job.return_value = 42
    return deps


class TestJobsManagementsSetup:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, service_deps: MockJobsManagementsDeps, jobs_service: JobsDbService) -> None:
        self.service = JobsManagements(
            bp_name="public_jobs",
            jobs_dir=tmp_path,
            jobs_service=jobs_service,
        )


class TestCancelJobHandler(TestJobsManagementsSetup):
    def test_not_logged_in(self) -> None:
        self.service.user = None
        result = self.service.cancel_job_handler(1, "test_job")
        assert isinstance(result, JobsManagementsResult)
        assert result.redirect_endpoint == "job_detail"
        assert result.job_id == 1
        assert result.messages == [("You must be logged in to manage jobs.", "danger")]

    def test_job_not_found(self) -> None:
        result = self.service.cancel_job_handler(999, "test_job")
        assert result.redirect_endpoint == "jobs_list"
        assert result.messages == [("Job not found.", "warning")]

    def test_no_permission(self, service_deps: MockJobsManagementsDeps, seeded_job: JobRecord) -> None:
        service_deps.can_manage_job.return_value = False
        result = self.service.cancel_job_handler(seeded_job.id, "test_job")
        assert result.redirect_endpoint == "job_detail"
        assert result.messages == [("You don't have permission to cancel this job.", "danger")]

    def test_cancel_successful(self, service_deps: MockJobsManagementsDeps, seeded_job: JobRecord) -> None:
        service_deps.cancel_job_worker.return_value = True
        result = self.service.cancel_job_handler(seeded_job.id, "test_job")
        assert result.redirect_endpoint == "job_detail"
        assert result.messages == [(f"Job {seeded_job.id} cancellation requested.", "success")]

    def test_cancel_fails(self, seeded_job: JobRecord) -> None:
        result = self.service.cancel_job_handler(seeded_job.id, "test_job")
        assert result.redirect_endpoint == "job_detail"
        assert result.messages == [(f"Job {seeded_job.id} is not running or already cancelled.", "warning")]


class TestDeleteJobHandler(TestJobsManagementsSetup):
    def test_delete_successful(self, seeded_job: JobRecord) -> None:
        result = self.service.delete_job_handler(seeded_job.id, "test_job")
        assert result.redirect_endpoint == "jobs_list"
        assert result.messages == [(f"Job {seeded_job.id} deleted successfully.", "success")]

    def test_cancel_then_delete(self, service_deps: MockJobsManagementsDeps, seeded_job: JobRecord) -> None:
        service_deps.cancel_job_worker.return_value = True
        result = self.service.delete_job_handler(seeded_job.id, "test_job")
        assert result.redirect_endpoint == "jobs_list"
        assert result.messages == [(f"Job {seeded_job.id} deleted successfully.", "success")]


class TestStartJobHandler(TestJobsManagementsSetup):
    def test_not_logged_in(self) -> None:
        self.service.user = None
        result = self.service.start_job_handler("test_job", {})
        assert result.job_id is None
        assert result.redirect_endpoint == "jobs_list"
        assert result.messages == [("You must be logged in to manage jobs.", "danger")]

    def test_auth_payload_failure(self, service_deps: MockJobsManagementsDeps) -> None:
        service_deps.load_auth_payload.side_effect = RuntimeError("OAuth error")
        result = self.service.start_job_handler("test_job", {})
        assert result.job_id is None
        assert result.messages == [("Failed to load auth payload. Please try again.", "danger")]

    def test_duplicate_job_error(self, service_deps: MockJobsManagementsDeps) -> None:
        service_deps.start_job.side_effect = DuplicateRecordError()
        result = self.service.start_job_handler("test_job", {})
        assert result.job_id is None
        assert result.messages == [
            ("A job of this type is already running. Please wait for it to complete.", "warning")
        ]

    def test_generic_exception(self, service_deps: MockJobsManagementsDeps) -> None:
        service_deps.start_job.side_effect = ValueError("unexpected")
        result = self.service.start_job_handler("test_job", {})
        assert result.job_id is None
        assert result.messages == [("Failed to start job. Please try again.", "danger")]

    def test_successful_start(self) -> None:
        result = self.service.start_job_handler("test_job", {})
        assert result.job_id == 42
        assert result.redirect_endpoint == "job_detail"
        assert result.messages == [("Job 42 started to test_job.", "success")]


class TestMarkAsCompletedHandler(TestJobsManagementsSetup):
    def test_not_logged_in(self) -> None:
        self.service.user = None
        result = self.service.mark_as_completed_handler(1, "test_job")
        assert result.messages == [("You must be logged in to manage jobs.", "danger")]

    def test_job_not_found(self) -> None:
        result = self.service.mark_as_completed_handler(999, "test_job")
        assert result.messages == [("Job not found.", "warning")]

    def test_no_permission(self, service_deps: MockJobsManagementsDeps, seeded_job: JobRecord) -> None:
        service_deps.can_manage_job.return_value = False
        result = self.service.mark_as_completed_handler(seeded_job.id, "test_job")
        assert result.messages == [("You don't have permission to change job stats.", "danger")]


class TestJobsListAndDetailsHandlers(TestJobsManagementsSetup):
    def test_jobs_list_normal(self, seeded_job: JobRecord) -> None:
        assert self.service.jobs_list_handler("test_job") == [seeded_job]

    def test_jobs_list_empty(self) -> None:
        assert self.service.jobs_list_handler("test_job") == []

    def test_jobs_list_exception_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(self.service.jobs_service, "list_jobs", MagicMock(side_effect=RuntimeError("db error")))
        assert self.service.jobs_list_handler("test_job") == []

    def test_job_details_without_result(self, service_deps: MockJobsManagementsDeps, seeded_job: JobRecord) -> None:
        service_deps.load_job_result.return_value = None
        assert self.service.job_details_handler(seeded_job) == {"errors": [], "summary": {}}

    def test_job_details_with_result(
        self,
        service_deps: MockJobsManagementsDeps,
        seeded_job_with_result: JobRecord,
    ) -> None:
        service_deps.load_job_result.return_value = {"key": "value"}
        assert self.service.job_details_handler(seeded_job_with_result) == {
            "key": "value",
            "errors": [],
            "summary": {},
        }
