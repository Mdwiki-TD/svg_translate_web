from __future__ import annotations

import logging

from flask import Blueprint

from ...jobs.objects import JobData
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


class SharedJobRoutesRegistrar:
    NAME = ""
    URL_PREFIX = ""

    @staticmethod
    def register(
        bp: Blueprint,
        jobs_data_infos: dict[str, JobData],
        bp_name: str,
        register_all_jobs_list: bool = False,
    ) -> None:
        """Register job rules on the provided blueprint."""
        view_args = (jobs_data_infos, bp_name)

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

        if register_all_jobs_list:
            view_funcs.append(AllJobsListView)

        for x in view_funcs:
            bp.add_url_rule(x.VIEW_PATH, view_func=x.as_view(x.VIEW_NAME, *view_args))


__all__ = [
    "SharedJobRoutesRegistrar",
]
