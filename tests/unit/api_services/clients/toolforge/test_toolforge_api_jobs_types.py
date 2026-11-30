"""Tests for the ``load`` classmethods of toolforge_api_types (they use dacite)."""

from __future__ import annotations

import dataclasses

import pytest
from pydantic import BaseModel, Field
from dacite import DaciteError

from src.main_app.api_services.clients.toolforge.toolforge_api_jobs_types import (
    ensure_valid_job_type,
    ToolForgeJob,
    JobListResponse,
    JobResponse,
    JobStatus,
    JobStatusShort,
    JobType,
    NewJob,
)

# ---------------------------------------------------------------------------
# test literals (JobType, JobStatusShort)
# ---------------------------------------------------------------------------


class ToolforgeJobConfig(BaseModel):
    job_type: JobType
    status: JobStatusShort = "pending"
    command: str = Field(min_length=1)


class TestToolforgeJobConfigModel:
    # Verify default values and explicit valid literal assignments
    def test_defaults(self) -> None:
        config = ToolforgeJobConfig(job_type="one-off", command="python app.py")

        assert config.job_type == "one-off"
        assert config.status == "pending"

    @pytest.mark.parametrize("job_type", ["one-off", "scheduled", "continuous", "webservice"])
    def test_valid_job_types(self, job_type: JobType) -> None:
        config = ToolforgeJobConfig(job_type=job_type, command="run.sh")
        assert config.job_type == job_type

    @pytest.mark.parametrize(
        "status",
        ["pending", "running", "succeeded", "failed", "unknown"],
    )
    def test_valid_statuses(self, status: JobStatusShort) -> None:
        config = ToolforgeJobConfig(
            job_type="continuous",
            status=status,
            command="worker.py",
        )
        assert config.status == status


# ---------------------------------------------------------------------------
# Simple classes
# ---------------------------------------------------------------------------


def test_tool_forge_job_status_defaults_to_an_empty_job_status() -> None:
    job = ToolForgeJob.load({"name": "x"})
    assert job.status == JobStatus()
    assert job.status_key == "unknown"


def test_job_status_scheduled() -> None:
    obj = JobStatus.load(
        {
            "short": "running",
            "duration": "24d24h59m45s",
            "messages": ["exitcode 127"],
            "up_to_date": True,
            "previous_schedule": "2025-08-27T10:07:48Z",
            "next_schedule": "2025-08-28T10:07:48Z",
        }
    )
    assert obj.short == "running"
    assert obj.duration == "24d24h59m45s"
    assert obj.messages == ["exitcode 127"]
    assert obj.up_to_date is True
    assert obj.next_schedule == "2025-08-28T10:07:48Z"


def test_job_status_invalid_literal() -> None:
    with pytest.raises(DaciteError):
        JobStatus.load({"short": "exploded"})


def test_wrong_field_type_raises() -> None:
    with pytest.raises(DaciteError):
        ToolForgeJob.load({"name": 123})


# ---------------------------------------------------------------------------
# ToolForgeJob / NewJob
# ---------------------------------------------------------------------------

SCHEDULED_JOB = {
    "name": "my-job",
    "imagename": "python3.11",
    "image": "docker-registry/python:3.11",
    "image_state": "stable",
    "memory": "1G",
    "cpu": "1",
    "emails": "onfailure",
    "mount": "all",
    "job_type": "scheduled",
    "cmd": "./run.sh",
    "retry": 2,
    "schedule": "@hourly",
    "schedule_actual": "15 * * * *",
    "timeout": 120,
    "filelog": True,
    "filelog_stdout": "logs/my-job.out",
    "filelog_stderr": "logs/my-job.err",
    "status_short": "Running.",
    "status_long": "Running since 30 seconds ago.",
    "status": {
        "short": "running",
        "duration": "30s",
        "next_schedule": "2025-08-28T10:07:48Z",
    },
}


def test_tool_forge_job_scheduled_with_nested_status() -> None:
    job = ToolForgeJob.load(SCHEDULED_JOB)
    assert job.name == "my-job"
    assert job.job_type == "scheduled"
    assert job.retry == 2
    assert job.timeout == 120
    assert job.schedule_actual == "15 * * * *"
    assert isinstance(job.status, JobStatus)
    assert job.status.short == "running"
    assert job.status.next_schedule == "2025-08-28T10:07:48Z"
    # fields that do not apply to this job type stay None
    assert job.replicas is None
    assert job.health_check is None


def test_tool_forge_job_continuous_with_health_check() -> None:
    job = ToolForgeJob.load(
        {
            "name": "web",
            "imagename": "node18",
            "job_type": "continuous",
            "cmd": "node app.js",
            "continuous": True,
            "replicas": 2,
            "port": 8080,
            "port_protocol": "tcp",
            "publish": "/",
            "health_check": {"type": "http", "path": "/healthz"},
        }
    )
    assert job.replicas == 2
    assert job.port == 8080
    assert job.publish == "/"
    assert job.health_check is not None
    assert job.health_check.path == "/healthz"


def test_tool_forge_job_nullable_fields_accept_none() -> None:
    job = ToolForgeJob.load(
        {
            "name": "x",
            "memory": None,
            "cpu": None,
            "timeout": None,
            "replicas": None,
            "port": None,
            "health_check": None,
            "filelog_stdout": None,
            "filelog_stderr": None,
        }
    )
    assert job.name == "x"
    assert job.memory is None
    assert job.health_check is None


def test_tool_forge_job_invalid_enum_values() -> None:
    for field, bad in [("job_type", "cron"), ("emails", "sometimes"), ("mount", "some")]:
        with pytest.raises(DaciteError):
            ToolForgeJob.load({field: bad})


def test_new_job_webservice() -> None:
    job = NewJob.load(
        {
            "imagename": "python3.11",
            "job_type": "webservice",
            "port": 8000,
            "replicas": 1,
            "health_check": {"type": "script", "script": "test -e /tmp/ok"},
        }
    )
    assert job.name is None  # server defaults it to "webservice"
    assert job.job_type == "webservice"
    assert job.health_check is not None
    assert job.health_check.script == "test -e /tmp/ok"


# ---------------------------------------------------------------------------
# Response wrappers
# ---------------------------------------------------------------------------


def test_job_list_response() -> None:
    resp = JobListResponse.load(
        {
            "jobs": [SCHEDULED_JOB, {"name": "other", "job_type": "one-off", "cmd": "ls"}],
            "messages": {"warning": ["deprecated"]},
        }
    )
    assert resp.jobs is not None and len(resp.jobs) == 2
    assert all(isinstance(j, ToolForgeJob) for j in resp.jobs)
    assert resp.jobs[0].status is not None and resp.jobs[0].status.short == "running"
    assert resp.jobs[1].job_type == "one-off"
    assert resp.messages is not None
    assert resp.messages.warning == ["deprecated"]


def test_job_response() -> None:
    resp = JobResponse.load({"job": SCHEDULED_JOB, "messages": {"info": ["ok"]}})
    assert isinstance(resp.job, ToolForgeJob)
    assert resp.job.name == "my-job"
    assert resp.messages is not None and resp.messages.info == ["ok"]


# ---------------------------------------------------------------------------
# Round trip
# ---------------------------------------------------------------------------


def test_round_trip_through_asdict() -> None:
    job = ToolForgeJob.load(SCHEDULED_JOB)
    again = ToolForgeJob.load(dataclasses.asdict(job))
    assert again == job


class TestEnsureValidJobType:
    @pytest.mark.parametrize("value", ["one-off", "scheduled", "continuous", "webservice"])
    def test_accepts_valid_job_type(self, value: str) -> None:
        assert ensure_valid_job_type(value) == value

    def test_rejects_invalid_job_type(self) -> None:
        with pytest.raises(ValueError, match="Unsupported job type"):
            ensure_valid_job_type("invalid-type")
