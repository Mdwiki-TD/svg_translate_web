"""Tests for job cancellation and error handling in workers."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock

import pytest
from src.main_app.database.models import TemplateRecord
from src.main_app.jobs.objects import JobsRunner
from src.main_app.jobs_workers.admin_jobs_workers.collect_templates_data import worker


@pytest.fixture
def mock_template_service():
    """Mock get_template_by_title and update_template_data."""

    _mock = MagicMock()
    _mock.all_templates = MagicMock()
    _mock.add_template_data = MagicMock()
    _mock.update_template_data = MagicMock()
    _mock.get_template_by_title = MagicMock()

    cancel_event = threading.Event()

    def side_effect(*args, **kwargs):
        cancel_event.set()

    # Mock update_template_data to set the cancel event
    _mock.update_template_data.side_effect = side_effect
    _mock.cancel_event = cancel_event

    return _mock


@pytest.fixture(autouse=True)
def mock_collect_services(monkeypatch: pytest.MonkeyPatch):
    """Mock services common to both workers."""

    mocks = {}

    monkeypatch.setattr(
        worker,
        "MwClientPage",
        lambda title, site: MagicMock(get_text=MagicMock(return_value="some wikitext")),
    )
    monkeypatch.setattr(
        worker.MainTitleFinder,
        "find_main_title",
        lambda x, remove_prefix=False: "file.svg",
    )
    monkeypatch.setattr(
        worker.SlidersGalleryReader,
        "find_newest_world_file",
        lambda x, remove_prefix=False: None,
    )
    monkeypatch.setattr(worker.CategoryMembersService, "get_category_members", MagicMock(return_value=[]))

    return mocks


def test_collect_templates_data_worker_cancellation(
    monkeypatch,
    mock_template_service,
) -> None:
    """Test that collect_templates_data_worker stops when cancelled."""
    templates = [
        TemplateRecord(id=1, title="T1", main_file=None, last_world_file=None),
        TemplateRecord(id=2, title="T2", main_file=None, last_world_file=None),
    ]
    mock_template_service.all_templates.return_value = templates

    mock_save_job_result_by_name = MagicMock()
    monkeypatch.setattr("src.main_app.jobs.base_worker.JobFilesService.save_result", mock_save_job_result_by_name)

    category_client = MagicMock()
    category_client.get_category_members = MagicMock(return_value=[])

    mock_jobs_service = MagicMock()
    monkeypatch.setattr("src.main_app.jobs.base_worker.JobsService", MagicMock(return_value=mock_jobs_service))

    monkeypatch.setattr(
        "src.main_app.jobs.base_worker.WikiSiteClient.get_user_site",
        lambda *args: MagicMock(),
    )

    w = worker.CollectMainFilesWorker(
        JobsRunner(
            job_id=1,
            user={"username": "test"},
            cancel_event=mock_template_service.cancel_event,
        ),
        template_service=mock_template_service,
        views_service=None,
        category_client=category_client,
        owid_charts_service=None,
    )
    w.run()

    result = mock_save_job_result_by_name.call_args[0][1]
    assert result.get("status") == "cancelled"
    assert len(result["pages_updated"]) == 1
