"""Admin blueprint package."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, Flask
from flask_sqlalchemy import SQLAlchemy

from ...decorators.admin_decorators import admin_guard
from ...jobs_workers.workers_lists import jobs_data_admins
from ..base import RouteModule
from ..public.shared_jobs_registrar import SharedJobRoutesRegistrar
from .admin_panel import AdminPanel
from .admin_sidebar import create_admin_sidebar
from .flask_admin_panel import add_admin_dashboard
from .views import (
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
)

ADMIN_ROUTE_MODULES: list[RouteModule] = [
    RouteModule.from_class(AdminView),
    RouteModule.from_class(UsersRoutes),
    RouteModule.from_class(SettingsRoutes),
    RouteModule.from_class(TemplatesRoutes),
    RouteModule.from_class(OwidChartsRoutes),
    RouteModule.from_class(SlugRedirectsRoutes),
    RouteModule.from_class(CheckErrorsView),
    RouteModule.from_class(ToolforgeJobsView),
    RouteModule.from_class(CheckErrorLogsView),
    RouteModule.from_class(ToolforgeTestJobsView),
    RouteModule(
        route_cls=SharedJobRoutesRegistrar,
        name="jobs",
        url_prefix="/jobs",
        extra_kwargs={
            "jobs_data_infos": jobs_data_admins,
            "bp_name": "admin_panel.jobs",
        },
    ),
]


class AdminSubRoutesRegister:
    @staticmethod
    def register(bp_admin: Blueprint) -> None:

        for module in ADMIN_ROUTE_MODULES:
            bp = module.create_bp()
            bp_admin.register_blueprint(bp)


class AdminsRouteRegister:
    """Registers all route blueprints on a Flask app."""

    @staticmethod
    def inject_sidebar() -> dict[str, Any]:
        """Provide the admin sidebar markup as a template global."""
        return {
            "create_admin_sidebar": create_admin_sidebar,
        }

    @staticmethod
    def register_guard(bp: Blueprint) -> None:
        # Reject every request to /admin_panel unless it comes from an active admin.
        # Flask propagates a parent blueprint's before_request to nested child
        # blueprints, so this single guard covers every admin sub-blueprint too.
        bp.before_request(admin_guard)

    @classmethod
    def register(cls, app: Flask, _db: SQLAlchemy) -> None:
        bp = Blueprint(AdminPanel.NAME, import_name=__name__, url_prefix=AdminPanel.URL_PREFIX)

        cls.register_guard(bp)

        bp.app_context_processor(cls.inject_sidebar)

        AdminPanel.register(bp)
        AdminSubRoutesRegister.register(bp)
        add_admin_dashboard(app, _db)
        app.register_blueprint(bp)


__all__ = [
    "AdminsRouteRegister",
]
