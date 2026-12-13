"""Tests for job cancellation and error handling in workers."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock

import pytest
from src.main_app.database.models import TemplateRecord
from src.main_app.jobs.objects import JobsRunner
from src.main_app.jobs_workers.admin_jobs_workers.collect_templates_data.worker import CollectMainFilesWorker

WIKI_TEXT = """
{{owidslidersrcs|id=gallery|widths=240|heights=240
|gallery-World=
File:youth mortality rate, World, 1950.svg!year=1950
File:youth mortality rate, World, 1951.svg!year=1951
File:youth mortality rate, World, 1952.svg!year=1952
File:youth mortality rate, World, Apr 15, 1953.svg!year=Apr 15, 1953
}}

{{SVGLanguages|file.svg}}
"""


@pytest.fixture
def mock_template_service():
    """Mock get_template_by_title and update_template_data."""

    _mock = MagicMock()
    _mock.all_templates = MagicMock()
    _mock.add_template_data = MagicMock()
    _mock.update_template_data = MagicMock()
    _mock.get_template_by_title = MagicMock()

    return _mock


@pytest.fixture(autouse=True)
def mock_collect_services(monkeypatch: pytest.MonkeyPatch):
    """Mock services common to both workers."""

    monkeypatch.setattr(
        "src.main_app.jobs_workers.admin_jobs_workers.collect_templates_data.files_processor.MwClientPage.get_text",
        MagicMock(return_value=WIKI_TEXT),
    )

    monkeypatch.setattr("src.main_app.jobs.base_worker.JobsDbService", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr("src.main_app.jobs.base_worker.WikiSiteClient.get_user_site", MagicMock())
    monkeypatch.setattr("src.main_app.jobs.base_worker.JobFilesService.save_result", MagicMock())


def test_collect_templates_data_worker_cancellation(
    mock_template_service,
) -> None:
    """Test that collect_templates_data_worker stops when cancelled."""
    templates = [
        TemplateRecord(id=1, title="T1", main_file=None, last_world_file=None),
        TemplateRecord(id=2, title="T2", main_file=None, last_world_file=None),
    ]
    mock_template_service.all_templates.return_value = templates

    cancel_event = threading.Event()

    def side_effect(*args, **kwargs):
        cancel_event.set()

    # Mock update_template_data to set the cancel event
    mock_template_service.update_template_data.side_effect = side_effect

    category_client = MagicMock()
    category_client.get_category_members = MagicMock(return_value=[])

    w = CollectMainFilesWorker(
        JobsRunner(
            job_id=1,
            user={"username": "test"},
            cancel_event=cancel_event,
        ),
        template_service=mock_template_service,
        views_service=None,
        category_client=category_client,
        owid_charts_service=None,
    )
    result = w.run()

    # result = mock_save_job_result_by_name.call_args[0][1]
    assert result.get("status") == "cancelled"
    assert len(result["pages_updated"]) == 1
