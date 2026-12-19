""" """

from __future__ import annotations

import logging

from flask import Blueprint

from ....app_services.toolforge_views_service.toolforge_jobs_service import JobsPageService
from ....clients.toolforge.toolforge_jobs_api_service_tests import ToolforgeJobsTestsService
from .toolforge_jobs_view import ToolforgeJobsView

logger = logging.getLogger(__name__)


class ToolforgeTestJobsView:
    """Registrar class to bind the jobs MethodViews to a Blueprint."""

    NAME = "tfj_test"
    URL_PREFIX = "/tfj/_test"

    view_funcs = []

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register jobs URL rules on the provided blueprint."""
        ToolforgeJobsView.register(
            bp=bp,
            service=JobsPageService(
                toolforge=ToolforgeJobsTestsService(),  # pyright: ignore[reportArgumentType]
            ),
            index_template="admins/toolforge_jobs/index.html",
        )


__all__ = [
    "ToolforgeTestJobsView",
]
