"""
Services for external API integration.

Used in both admin and public blueprints.
"""

from __future__ import annotations

from .toolforge_api_jobs_types import (
    ToolForgeJob,
    ensure_valid_job_type,
    JobListResponse,
    JobResponse,
    JobStatus,
    JobStatusShort,
    JobType,
    NewJob,
)
from .toolforge_api_service import ToolforgeApiService
from .toolforge_jobs_api_service import ToolforgeJobsService, ToolforgeApiError

__all__ = [
    "ToolforgeApiService",
    "ToolforgeJobsService",
    "ToolforgeApiError",
    "ensure_valid_job_type",
    "ToolForgeJob",
    "JobListResponse",
    "JobResponse",
    "JobStatus",
    "JobStatusShort",
    "JobType",
    "NewJob",
]
