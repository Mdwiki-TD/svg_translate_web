"""Tests for job cancellation and error handling in workers."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock

import pytest
from src.main_app.database.models import TemplateRecord
from src.main_app.jobs.objects import JobsRunner
from src.main_app.jobs_workers.admin_jobs_workers.collect_templates_data import worker


@pytest.fixture(autouse=True)
def mock_collect_services(monkeypatch: pytest.MonkeyPatch):
    """Mock services common to both workers."""

    cancel_event = threading.Event()
    mocks = {
        "cancel_event": cancel_event,
        "list_all": MagicMock(),
    }

    # Mock update_template_data to set the cancel event
    mock_update_template = MagicMock()

    def side_effect(*args, **kwargs):
        cancel_event.set()

    mock_update_template.side_effect = side_effect

    mock_template_service = MagicMock()
    mock_template_service.all_templates = mocks["list_all"]
    mock_template_service.list_items = mocks["list_all"]
    mock_template_service.add_template_data = MagicMock()
    mock_template_service.update_template_data = mock_update_template
    mock_template_service.get_template_by_title = MagicMock()

    monkeypatch.setattr(
        worker,
        "TemplateService",
        MagicMock(return_value=mock_template_service),
    )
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


def test_collect_templates_data_worker_cancellation(monkeypatch, mock_collect_services):
    """Test that collect_templates_data_worker stops when cancelled."""
    templates = [
        TemplateRecord(id=1, title="T1", main_file=None, last_world_file=None),
        TemplateRecord(id=2, title="T2", main_file=None, last_world_file=None),
    ]
    mock_collect_services["list_all"].return_value = templates

    mock_save_job_result_by_name = MagicMock()
    monkeypatch.setattr("src.main_app.jobs.base_worker.JobFilesService.save_result", mock_save_job_result_by_name)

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
            cancel_event=mock_collect_services["cancel_event"],
        )
    )
    w.run()

    result = mock_save_job_result_by_name.call_args[0][1]
    assert result.get("status") == "cancelled"
    assert len(result["pages_updated"]) == 1
