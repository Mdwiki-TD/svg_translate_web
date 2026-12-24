from __future__ import annotations

from ....jobs_workers.workers_lists import jobs_data_admins
from ...public.shared_jobs_registrar import JobsManagementsRegistrar


class AdminJobsRoutesRegistrar(JobsManagementsRegistrar):
    NAME = "jobs"
    URL_PREFIX = "/jobs"

    register_extra_kwargs = {
        "jobs_data_infos": jobs_data_admins,
        "bp_name": "admin_panel.jobs",
    }


__all__ = [
    "AdminJobsRoutesRegistrar",
]
