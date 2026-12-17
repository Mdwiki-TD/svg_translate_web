# pyright: reportArgumentType=false
"""Unit tests for ``JobReconciler`` and ``ReconcileScheduleManager``."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from requests import HTTPError
from src.main_app.jobs.jobs_lifetime.reconcile import JobReconciler, ReconcileScheduleManager


@dataclass
class FakeDbService:
    """In-memory fake for ``JobsDbService``."""

    FINAL_STATUSES = ("completed", "failed", "cancelled")
    active_jobs: list[Any] = field(default_factory=list)
    rows: dict[int, Any] = field(default_factory=dict)
    row_queue: list[Any] = field(default_factory=list)
    list_active_calls: list[dict[str, Any]] = field(default_factory=list)
    get_by_calls: list[dict[str, Any]] = field(default_factory=list)
    failed_calls: list[tuple[Any, str]] = field(default_factory=list)
    completed_calls: list[Any] = field(default_factory=list)
    status_updates: list[tuple[Any, str, str | None]] = field(default_factory=list)

    def list_active(self, backend: str) -> list[Any]:
        self.list_active_calls.append({"backend": backend})
        return list(self.active_jobs)

    def get_by(self, id: int) -> Any:
        self.get_by_calls.append({"id": id})
        if self.row_queue:
            return self.row_queue.pop(0)
        return self.rows.get(id)

    def mark_failed(self, job: Any, reason: str) -> None:
        self.failed_calls.append((job, reason))

    def mark_as_completed(self, job: Any) -> None:
        self.completed_calls.append(job)

    def update_job_status(self, job_id: int, status: str, job_type: str | None = None) -> None:
        self.status_updates.append((job_id, status, job_type))


class FakeBackend:
    """Fake status backend."""

    def __init__(self, next_status: Any = None, statuses_by_id: dict[int, Any] | None = None) -> None:
        self.next_status = next_status
        self.statuses_by_id = statuses_by_id or {}
        self.calls: list[Any] = []

    def status(self, job: Any) -> Any:
        self.calls.append(job)
        if job.id in self.statuses_by_id:
            return self.statuses_by_id[job.id]
        return self.next_status


@dataclass
class FakeToolforgeService:
    """Fake Toolforge jobs client."""

    tf_jobs: list[Any] = field(default_factory=list)
    fail_list: bool = False
    fail_delete_count: int = 0
    deleted_jobs: list[str] = field(default_factory=list)
    updated_payloads: list[dict[str, Any]] = field(default_factory=list)

    def list_jobs(self) -> Any:
        if self.fail_list:
            raise RuntimeError("api down")
        return SimpleNamespace(jobs=self.tf_jobs)

    def delete_job(self, name: str) -> None:
        if self.fail_delete_count > 0:
            self.fail_delete_count -= 1
            raise HTTPError("500")
        self.deleted_jobs.append(name)

    def update_job(self, payload: dict[str, Any]) -> None:
        self.updated_payloads.append(payload)


@pytest.fixture
def make_tf_job() -> Callable[..., SimpleNamespace]:
    def _factory(name: str, short: str = "succeeded") -> SimpleNamespace:
        return SimpleNamespace(name=name, status=SimpleNamespace(short=short))

    return _factory


@pytest.fixture
def default_settings() -> SimpleNamespace:
    return SimpleNamespace(
        jobs=SimpleNamespace(toolforge_job_image="img", toolforge_job_script="run.sh"),
    )


class TestSyncJob:
    def test_failed_pod_marks_the_job_failed_with_its_messages(self, make_job_record) -> None:
        job = make_job_record(status="running")
        db = FakeDbService()
        backend = FakeBackend({"short": "failed", "messages": ["oom", "killed"]})
        reconciler = JobReconciler(db_service=db, backend=backend)

        reconciler.sync_job(job, backend)

        assert db.failed_calls == [(job, "oom; killed")]

    @pytest.mark.parametrize(("job_status", "completes"), [("pending", True), ("running", True), ("cancelled", False)])
    def test_succeeded_pod_only_completes_active_jobs(
        self,
        make_job_record,
        job_status: str,
        completes: bool,
    ) -> None:
        job = make_job_record(status=job_status)
        db = FakeDbService()
        backend = FakeBackend({"short": "succeeded", "messages": []})
        reconciler = JobReconciler(db_service=db, backend=backend)

        reconciler.sync_job(job, backend)

        assert bool(db.completed_calls) is completes

    def test_running_pod_promotes_a_pending_job(self, make_job_record) -> None:
        job = make_job_record(status="pending")
        db = FakeDbService()
        backend = FakeBackend({"short": "running", "messages": []})
        reconciler = JobReconciler(db_service=db, backend=backend)

        reconciler.sync_job(job, backend)

        assert db.status_updates == [(7, "running", "demo")]

    def test_running_pod_leaves_a_running_job_alone(self, make_job_record) -> None:
        db = FakeDbService()
        backend = FakeBackend({"short": "running", "messages": []})
        reconciler = JobReconciler(db_service=db, backend=backend)

        reconciler.sync_job(make_job_record(status="running"), backend)

        assert db.status_updates == []

    def test_missing_pod_within_the_grace_period_is_left_alone(self, make_job_record) -> None:
        now = datetime(2026, 12, 17, 3, 0, tzinfo=UTC)
        job = make_job_record(created_at=now)
        db = FakeDbService()
        reconciler = JobReconciler(
            db_service=db,
            backend=FakeBackend(None),
            clock=lambda: now,
        )

        reconciler.sync_job(job)

        assert db.failed_calls == []

    @pytest.mark.parametrize("tzinfo", [UTC, None], ids=["aware", "naive-treated-as-utc"])
    def test_missing_pod_after_the_grace_period_is_failed(
        self,
        make_job_record,
        tzinfo,
    ) -> None:
        now = datetime(2026, 12, 17, 3, 0, tzinfo=UTC)
        created = now - timedelta(minutes=10)
        job = make_job_record(created_at=created if tzinfo else created.replace(tzinfo=None))
        db = FakeDbService()
        reconciler = JobReconciler(
            db_service=db,
            backend=FakeBackend(None),
            clock=lambda: now,
        )

        reconciler.sync_job(job)

        assert db.failed_calls == [(job, "job is missing in Toolforge")]

    def test_uses_default_backend_when_none_is_given(self, make_job_record) -> None:
        default_backend = FakeBackend({"short": "running", "messages": []})
        db = FakeDbService()
        reconciler = JobReconciler(db_service=db, backend=default_backend)
        job = make_job_record(status="running")

        reconciler.sync_job(job)

        assert default_backend.calls == [job]

    def test_propagates_backend_error_when_status_raises(self, make_job_record) -> None:
        class BrokenBackend:
            def status(self, job: Any) -> Any:
                raise ValueError("bad status payload")

        reconciler = JobReconciler(db_service=FakeDbService(), backend=BrokenBackend())

        with pytest.raises(ValueError, match="bad status payload"):
            reconciler.sync_job(make_job_record(id=3))


class TestReconcile:
    def test_syncs_every_active_job_with_one_shared_backend(self, make_job_record) -> None:
        first, second = make_job_record(id=1, status="pending"), make_job_record(id=2, status="pending")
        db = FakeDbService(active_jobs=[first, second])
        backend = FakeBackend({"short": "running", "messages": []})
        reconciler = JobReconciler(db_service=db, toolforge_service=FakeToolforgeService(), backend=backend)

        reconciler.reconcile()

        assert db.list_active_calls == [{"backend": "toolforge"}]
        assert backend.calls == [first, second]
        assert len(db.status_updates) == 2

    def test_one_failing_sync_does_not_stop_the_others(self, make_job_record) -> None:
        class FlakyBackend:
            def __init__(self) -> None:
                self.calls = 0

            def status(self, job: Any) -> Any:
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("api")
                return {"short": "running", "messages": []}

        db = FakeDbService(
            active_jobs=[make_job_record(id=1, status="pending"), make_job_record(id=2, status="pending")]
        )
        backend = FlakyBackend()
        reconciler = JobReconciler(
            db_service=db,
            toolforge_service=FakeToolforgeService(),
            backend=backend,
        )

        reconciler.reconcile()

        assert backend.calls == 2
        assert db.status_updates == [(2, "running", "demo")]

    def test_listing_failure_skips_the_cleanup(self) -> None:
        tf = FakeToolforgeService(fail_list=True)
        reconciler = JobReconciler(
            db_service=FakeDbService(),
            toolforge_service=tf,
            backend=FakeBackend(None),
        )

        reconciler.reconcile()

        assert tf.deleted_jobs == []


class TestCleanup:
    def _run(
        self,
        tf_jobs: list[Any],
        row: Any,
    ) -> tuple[FakeDbService, FakeToolforgeService]:
        db = FakeDbService(rows={7: row} if row is not None else {})
        tf = FakeToolforgeService(tf_jobs=tf_jobs)
        reconciler = JobReconciler(
            db_service=db,
            toolforge_service=tf,
            backend=FakeBackend(None),
            job_name_fn=lambda job_type, job_id: f"{job_type}-{job_id}",
        )
        reconciler.reconcile()
        return db, tf

    def test_deletes_a_finished_pod_whose_row_is_final(self, make_tf_job, make_job_record) -> None:
        _, tf = self._run(
            [make_tf_job("demo-7")],
            make_job_record(id=7, job_type="demo", status="completed"),
        )

        assert tf.deleted_jobs == ["demo-7"]

    def test_never_deletes_a_pod_whose_name_does_not_round_trip(self, make_tf_job, make_job_record) -> None:
        _, tf = self._run(
            [make_tf_job("someone-elses-7")],
            make_job_record(id=7, job_type="demo", status="completed"),
        )

        assert tf.deleted_jobs == []

    @pytest.mark.parametrize("short", ["running", "pending"])
    def test_skips_pods_that_are_not_finished(self, make_tf_job, make_job_record, short: str) -> None:
        _, tf = self._run(
            [make_tf_job("demo-7", short)],
            make_job_record(id=7, job_type="demo", status="completed"),
        )

        assert tf.deleted_jobs == []

    def test_skips_pods_whose_row_is_still_active(self, make_tf_job, make_job_record) -> None:
        _, tf = self._run(
            [make_tf_job("demo-7")],
            make_job_record(id=7, job_type="demo", status="running"),
        )

        assert tf.deleted_jobs == []

    @pytest.mark.parametrize("name", ["reconcile-jobs", "nodash", ""])
    def test_skips_names_without_a_numeric_id(self, make_tf_job, name: str) -> None:
        db, tf = self._run([make_tf_job(name)], None)

        assert tf.deleted_jobs == []
        assert db.get_by_calls == []

    def test_skips_pods_without_a_db_row(self, make_tf_job) -> None:
        _, tf = self._run([make_tf_job("demo-7")], None)

        assert tf.deleted_jobs == []

    def test_delete_error_does_not_stop_the_cleanup(self, make_tf_job, make_job_record) -> None:
        db = FakeDbService(
            row_queue=[
                make_job_record(id=1, job_type="demo", status="completed"),
                make_job_record(id=2, job_type="demo", status="completed"),
            ]
        )
        tf = FakeToolforgeService(
            tf_jobs=[make_tf_job("demo-1"), make_tf_job("demo-2")],
            fail_delete_count=1,
        )
        reconciler = JobReconciler(
            db_service=db,
            toolforge_service=tf,
            backend=FakeBackend(None),
            job_name_fn=lambda job_type, job_id: f"{job_type}-{job_id}",
        )

        reconciler.reconcile()

        assert tf.deleted_jobs == ["demo-2"]


class TestSetupReconcileSchedule:
    def test_creates_a_scheduled_job_running_reconcile(self, default_settings: SimpleNamespace) -> None:
        tf = FakeToolforgeService()
        manager = ReconcileScheduleManager(toolforge_service=tf, settings=default_settings)

        manager.setup_schedule()

        assert tf.updated_payloads == [
            {
                "name": "reconcile-jobs",
                "imagename": "img",
                "job_type": "scheduled",
                "schedule": "*/5 * * * *",
                "cmd": "bash run.sh reconcile-jobs",
                "mount": "all",
                "memory": "512Mi",
                "cpu": "0.2",
            }
        ]
