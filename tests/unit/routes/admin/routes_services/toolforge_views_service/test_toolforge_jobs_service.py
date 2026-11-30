
from __future__ import annotations

from unittest.mock import MagicMock

from src.main_app.api_services.clients.toolforge.toolforge_api_jobs_types import (
    ToolForgeJob,
    JobResponse,
    JobStatus,
)
from src.main_app.api_services.clients.toolforge.toolforge_api_types import (
    Image,
    ImagesResponse,
    Quota,
    QuotaCategory,
    QuotaItem,
    QuotaResponse,
    ResponseMessages,
)
from src.main_app.routes.admin.routes_services.toolforge_views_service.toolforge_jobs_service import JobsPageService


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
    assert page.quota.categories is not None
    assert page.quota.categories[0].items is not None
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
