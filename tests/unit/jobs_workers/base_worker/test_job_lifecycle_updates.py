from __future__ import annotations

import pytest
from flask.app import Flask
from sqlalchemy import text
from src.main_app.database.models.jobs import JobRecord
from src.main_app.database.services.jobs_service import JobsDbService
from src.main_app.jobs.base_worker import BaseObjectsJobWorker
from src.main_app.jobs.objects import JobsRunner
from src.main_app.jobs.shared_objects import SharedworkerObject


class MockWorker(BaseObjectsJobWorker[SharedworkerObject]):
    JOB_TYPE = "mock_job"

    def __init__(self, job_id: int, job_type_name: str = "mock_job") -> None:
        self.args = {}
        self.site = None  # pyright: ignore[reportAttributeAccessIssue]
        self.JOB_TYPE = job_type_name

        super().__init__(JobsRunner(job_id=job_id, user={}))

    def create_result(self):
        return SharedworkerObject()

    def process(self) -> SharedworkerObject:
        return self.result


class TestSetup:
    @pytest.fixture(autouse=True)
    def setup(self, sqlite_db_session) -> None:
        self.sqlite_db_session = sqlite_db_session
        self.jobs_service = JobsDbService(session=sqlite_db_session)


class TestJob(TestSetup):
    def test_before_run_updates_status(self, mock_app: Flask) -> None:
        with mock_app.app_context():
            job = self.jobs_service.create_job("mock_job_before_run", "test_user")
            worker = MockWorker(job.id, "mock_job_before_run")

            assert worker.result.status == "pending"
            worker.before_run()
            # This is expected to fail currently based on the issue description
            assert worker.result.status == "running"

    def test_is_job_cancelled_detects_external_change(self, mock_app: Flask, sqlite_db_session) -> None:
        with mock_app.app_context():
            job = self.jobs_service.create_job("mock_job_cancel_detect", "test_user")

            # Load the job record into the session's identity map
            _ = self.sqlite_db_session.get(JobRecord, job.id)

            assert self.jobs_service.is_job_cancelled(job.id) is False

            # Update status externally via a raw connection (bypassing ORM)
            # with db.engine.connect() as conn:
            sqlite_db_session.execute(text("UPDATE jobs SET status = 'cancelled' WHERE id = :id"), {"id": job.id})
            sqlite_db_session.commit()

            # Expire all ORM objects so they re-read from DB on next access
            self.sqlite_db_session.expire_all()

            # Now self.jobs_service.is_job_cancelled should return True.
            assert self.jobs_service.is_job_cancelled(job.id) is True

    def test_is_cancelled_sets_cancelled_at(self, mock_app: Flask, sqlite_db_session) -> None:
        with mock_app.app_context():
            job = self.jobs_service.create_job("mock_job_cancelled_at", "test_user")
            worker = MockWorker(job.id, "mock_job_cancelled_at")

            # Manually cancel in DB via raw connection (bypassing ORM)
            # with db.engine.connect() as conn:
            sqlite_db_session.execute(text("UPDATE jobs SET status = 'cancelled' WHERE id = :id"), {"id": job.id})
            sqlite_db_session.commit()

            # Expire all ORM objects so they re-read from DB on next access
            self.sqlite_db_session.expire_all()

            assert worker.result.cancelled_at is None
            assert worker.is_cancelled() is False
            assert worker.is_cancelled(check_db=True) is True
            assert worker.result.status == "cancelled"
            assert worker.result.cancelled_at is not None
