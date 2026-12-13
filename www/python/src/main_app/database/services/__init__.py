"""
Shared db services, used in both admin and public blueprints
"""

from __future__ import annotations

from .config.settings_service import SettingsDbService
from .crud_service import SESSION_VAR, CRUDService
from .jobs_service import JobsDbService, JobStats, UserJobsStats
from .owid import ChartAndTemplate, ChartsAndTemplatesDbService, OwidChartsDbService, OwidSlugRedirectsDbService
from .template_service import TemplateDbService
from .users import AdminDbService, UsersDbService, UserTokenDbService
from .views_service import ViewsDbService

__all__ = [
    "SESSION_VAR",
    "ChartAndTemplate",
    "ChartsAndTemplatesDbService",
    "AdminDbService",
    "JobStats",
    "JobsDbService",
    "UserJobsStats",
    "OwidChartsDbService",
    "OwidSlugRedirectsDbService",
    "SettingsDbService",
    "TemplateDbService",
    "UsersDbService",
    "UserTokenDbService",
    "ViewsDbService",
    "CRUDService",
]
