""" """

from __future__ import annotations

from ....jobs_workers.workers_lists import jobs_data_public
from ..shared_jobs_registrar import SharedJobRoutesRegistrar


class PublicJobsRoutesRegistrar(SharedJobRoutesRegistrar):
    NAME = "public_jobs"
    URL_PREFIX = "/jobs"

    register_extra_kwargs = {
        "jobs_data_infos": jobs_data_public,
        "bp_name": "public_jobs",
    }


__all__ = [
    "PublicJobsRoutesRegistrar",
]
