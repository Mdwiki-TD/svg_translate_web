from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..database.models import JobRecord


@dataclass
class JobsRunner:
    job_id: int
    user: dict[str, Any]
    cancel_event: threading.Event | None = None
    args: dict[str, Any] | None = None
    form_data: dict[str, Any] | None = None
    # Job type of the running job; used to advance its queue when it finishes.
    job_type: str = ""
    job_for_admin: bool = False

    @classmethod
    def from_job_data(
        cls,
        job: JobRecord,
        job_data: JobData,
        user: dict[str, Any],
        cancel_event: threading.Event,
    ) -> JobsRunner:
        """Single construction point for ``JobsRunner`` (previously duplicated per backend)."""
        payload: dict[str, Any] = json.loads(job.payload) if job.payload else {}
        return cls(
            job_id=job.id,
            user=user,
            cancel_event=cancel_event,
            args=payload.get("args") or {},
            form_data=payload.get("form_data"),
            job_type=job.job_type,
            job_for_admin=job_data.job_for_admin,
        )


@dataclass
class JobData:
    job_type: str
    job_name: str
    job_class: Callable

    job_list_template: str = "jobs_templates/base_list.html"
    job_details_template: str = "jobs_templates/base_details.html"

    job_args: list[dict[str, str]] = field(default_factory=list)
    load_settings: bool = False
    form_class: Callable | None = None
    used_ajax_table: bool = False
    description: str = ""
    start_confirm_message: str = "Run the task?"

    ready: bool = False
    job_for_admin: bool = False

    # Toolforge resource overrides (None = use global defaults from config)
    image: str | None = None
    memory: str | None = None
    cpu: str | None = None
    request_form_handler: Callable | None = None


__all__ = [
    "JobsRunner",
    "JobData",
]
