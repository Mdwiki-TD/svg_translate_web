"""Admin/Coordinator blueprint package."""

from __future__ import annotations

from ...base import BaseViewsRegistrar
from .admin_jobs_view import AdminJobsRoutesRegistrar
from .admins import AdminView
from .errors_route import CheckErrorsView
from .owid_charts import OwidChartsRoutes
from .request_error_logs import CheckErrorLogsView
from .settings import SettingsRoutes
from .slug_redirects import SlugRedirectsRoutes
from .templates import TemplatesRoutes
from .toolforge_jobs_view import ToolforgeJobsView
from .toolforge_jobs_view_local_test import ToolforgeTestJobsView
from .users import UsersRoutes

ADMIN_ROUTE_MODULES: list[type[BaseViewsRegistrar]] = [
    AdminJobsRoutesRegistrar,
    AdminView,
    CheckErrorLogsView,
    CheckErrorsView,
    OwidChartsRoutes,
    SettingsRoutes,
    SlugRedirectsRoutes,
    TemplatesRoutes,
    ToolforgeJobsView,
    ToolforgeTestJobsView,
    UsersRoutes,
]


__all__ = [
    "ADMIN_ROUTE_MODULES",
]
