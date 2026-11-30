from unittest.mock import MagicMock

from src.main_app.api_services.clients.toolforge.toolforge_jobs_types import (
    Image,
    ImagesResponse,
    JobResponse,
    JobStatus,
    Quota,
    QuotaCategory,
    QuotaItem,
    QuotaResponse,
    ResponseMessages,
    ToolForgeJob,
)
from src.main_app.routes.admin.routes_services.toolforge_jobs_service import CreateJobService
from src.main_app.routes.admin.routes_services.toolforge_jobs_service import JobsPageService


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


def test_build_images_page_returns_api_images():
    toolforge = MagicMock()
    toolforge.images.return_value = ImagesResponse(
        images=[Image(shortname="python3.13", image="python:3.13")],
        messages=ResponseMessages(info=["Loaded"]),
    )

    page = JobsPageService(toolforge=toolforge).build_images_page()

    assert page.error is False
    assert [image.shortname for image in page.images] == ["python3.13"]
    assert page.messages == [("Loaded", "info")]


def test_build_quotas_page_returns_api_quota_categories():
    toolforge = MagicMock()
    toolforge.quotas.return_value = QuotaResponse(
        quota=Quota(
            categories=[
                QuotaCategory(
                    name="Jobs",
                    items=[QuotaItem(name="CPU", used="1", limit="4")],
                )
            ]
        )
    )

    page = JobsPageService(toolforge=toolforge).build_quotas_page()

    assert page.error is False
    assert page.quota is not None
    assert page.quota.categories[0].items[0].used == "1"


def test_create_job_returns_created_job_for_redirect():
    toolforge = MagicMock()
    toolforge.create_job.return_value = JobResponse(
        job=ToolForgeJob(name="my-job", status=JobStatus()),
        messages=ResponseMessages(info=["Created by API"]),
    )

    result = JobsPageService(toolforge=toolforge).create_job(
        {"name": "my-job", "imagename": "python3.13", "job_type": "one-off"}
    )

    assert result.ok is True
    assert result.redirect_endpoint == "job_detail"
    assert result.redirect_job_id == "my-job"
    assert ("Job 'my-job' created.", "success") in result.messages
    assert ("Created by API", "info") in result.messages
    toolforge.create_job.assert_called_once_with({"name": "my-job", "imagename": "python3.13", "job_type": "one-off"})
