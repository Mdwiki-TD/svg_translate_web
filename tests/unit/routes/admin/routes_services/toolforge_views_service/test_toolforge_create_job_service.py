""" """

from __future__ import annotations

from src.main_app.api_services.clients.toolforge.toolforge_api_types import (
    Image,
)
from src.main_app.routes.admin.routes_services.toolforge_views_service.toolforge_create_job_service import (
    CreateJobService,
)


class TestCreateJobService:
    def test_create_job_form_builds_one_off_payload(self):
        images = [Image(shortname="python3.13", image="python:3.13")]
        data, error = CreateJobService.build_payload(
            {
                "job_type": "one-off",
                "name": "daily-import",
                "imagename": "python3.13",
                "cmd": "python import.py",
                "retry": "2",
                "mount": "all",
                "emails": "onfailure",
                "filelog": "on",
                "filelog_stdout": "logs/import.out",
                "filelog_stderr": "logs/import.err",
            },
            images,
        )

        assert error is None
        assert data == {
            "name": "daily-import",
            "imagename": "python3.13",
            "job_type": "one-off",
            "mount": "all",
            "emails": "onfailure",
            "cmd": "python import.py",
            "retry": 2,
            "filelog": True,
            "filelog_stdout": "logs/import.out",
            "filelog_stderr": "logs/import.err",
        }

    def test_create_job_form_requires_schedule_for_scheduled_jobs(self):
        images = [Image(shortname="python3.13", image="python:3.13")]
        data, error = CreateJobService.build_payload(
            {
                "job_type": "scheduled",
                "name": "hourly-import",
                "imagename": "python3.13",
                "cmd": "python import.py",
            },
            images,
        )

        assert data is None
        assert error == "A schedule is required for scheduled jobs."

    def test_create_job_form_builds_continuous_health_check(self):
        images = [Image(shortname="python3.13", image="python:3.13")]
        data, error = CreateJobService.build_payload(
            {
                "job_type": "continuous",
                "name": "api-worker",
                "imagename": "python3.13",
                "cmd": "python worker.py",
                "port": "8080",
                "port_protocol": "tcp",
                "publish": "/",
                "health_check_type": "http",
                "health_check_target": "/health",
            },
            images,
        )

        assert error is None
        assert data is not None
        assert data["health_check"] == {"type": "http", "path": "/health"}
        assert data["port"] == 8080
        assert data["publish"] == "/"

    def test_create_job_form_rejects_an_image_not_returned_by_api(self):
        data, error = CreateJobService.build_payload(
            {
                "job_type": "one-off",
                "name": "my-job",
                "imagename": "unknown-image",
                "cmd": "echo hello",
            },
            [Image(shortname="python3.13", image="python:3.13")],
        )

        assert data is None
        assert error == "Select one of the available container images."
