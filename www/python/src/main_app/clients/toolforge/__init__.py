"""
Services for external API integration.

Used in both admin and public blueprints.
"""

from __future__ import annotations

from .config import ToolforgeApiConfig
from .toolforge_api_jobs_types import (
    JobListResponse,
    JobResponse,
    JobStatus,
    JobStatusShort,
    JobType,
    NewJob,
    ToolForgeJob,
    ensure_valid_job_type,
)
from .toolforge_api_service import ToolforgeApiService
from .toolforge_jobs_api_service import ToolforgeApiError, ToolforgeJobsService
from .toolforge_jobs_api_service_tests import ToolforgeJobsTestsService

__all__ = [
    "ToolforgeApiConfig",
    "ToolforgeJobsTestsService",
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
