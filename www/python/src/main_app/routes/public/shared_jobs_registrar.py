from __future__ import annotations

import logging

from flask import Blueprint

from ..base import BaseViewsRegistrar
from .shared_jobs_routes import (
    AllJobsListView,
    CancelJobView,
    DeleteJobView,
    DrawResultFileView,
    JobDetailView,
    JobsListView,
    MarkJobCompletedView,
    ReadJobLogFileView,
    ReadJobResultFileView,
    StartJobView,
)

logger = logging.getLogger(__name__)


class SharedJobRoutesRegistrar(BaseViewsRegistrar):
    NAME: str
    URL_PREFIX: str
    register_all_jobs_list: bool = False

    register_extra_kwargs = {
        "jobs_data_infos": {},
        "bp_name": "",
    }

    view_funcs = [
        JobsListView,
        JobDetailView,
        ReadJobResultFileView,
        CancelJobView,
        StartJobView,
        DeleteJobView,
        MarkJobCompletedView,
        ReadJobLogFileView,
        DrawResultFileView,
    ]

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register job rules on the provided blueprint."""
        super().register(bp)

        if cls.register_all_jobs_list and AllJobsListView not in cls.view_funcs:
            bp.add_url_rule(
                AllJobsListView.VIEW_PATH,
                view_func=AllJobsListView.as_view(AllJobsListView.VIEW_NAME, **cls.register_extra_kwargs),
                methods=AllJobsListView.methods,
            )


__all__ = [
    "SharedJobRoutesRegistrar",
]
