""" """

from __future__ import annotations

import logging

from flask import Blueprint

from ....app_services.toolforge_views_service.toolforge_jobs_service import JobsPageService
from ....clients.toolforge.toolforge_jobs_api_service_tests import ToolforgeJobsTestsService
from ...base import BaseViewsRegistrar
from .toolforge_jobs_view import (
    CreateJobView,
    EditJobView,
    ImagesView,
    JobDeleteView,
    JobDetailView,
    JobLogsFileView,
    JobLogsView,
    JobRestartView,
    JobsView,
    QuotasView,
)

logger = logging.getLogger(__name__)


class ToolforgeTestJobsView(BaseViewsRegistrar):
    """Registrar class to bind the jobs MethodViews to a Blueprint."""

    NAME = "tfj_test"
    URL_PREFIX = "/tfj/_test"

    view_funcs = [
        JobsView,
        JobDetailView,
        JobLogsView,
        JobLogsFileView,
        EditJobView,
        JobRestartView,
        JobDeleteView,
        CreateJobView,
        ImagesView,
        QuotasView,
    ]

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register jobs URL rules on the provided blueprint."""
        cls.register_extra_kwargs = {
            "service": JobsPageService(
                toolforge=ToolforgeJobsTestsService(),  # pyright: ignore[reportArgumentType]
            ),
        }
        super().register(bp=bp)


__all__ = [
    "ToolforgeTestJobsView",
]
