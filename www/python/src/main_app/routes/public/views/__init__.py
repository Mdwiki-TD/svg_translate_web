"""
Defines the main routes for the application, such as the homepage.
"""

from __future__ import annotations

from .api_routes import ApiRoutes
from .auth_route import AuthView
from .explorer_routes import ExplorerView
from .extract_routes import ExtractView
from .inject_routes import InjectView
from .jobs_utils_bp import UtilsJobsBpRoutes
from .main_view import MainView
from .owid_charts_routes import OwidChartsRoutes
from .profile_view import ProfileView
from .templates_view import TemplatesView
from .translate_routes import TranslateView

from ...base import BaseViewsRegistrar
from .public_jobs_view import PublicJobsRoutesRegistrar


PUBLIC_ROUTE_MODULES: list[type[BaseViewsRegistrar]] = [
    MainView,
    AuthView,
    ProfileView,
    ExplorerView,
    ExtractView,
    InjectView,
    TranslateView,
    ApiRoutes,
    OwidChartsRoutes,
    UtilsJobsBpRoutes,
    TemplatesView,
    PublicJobsRoutesRegistrar,
]


__all__ = [
    "PUBLIC_ROUTE_MODULES",
]
