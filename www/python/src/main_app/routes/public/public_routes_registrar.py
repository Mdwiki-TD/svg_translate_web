"""Public Blueprints"""

from __future__ import annotations

from typing import Any

from flask import Flask

from ...jobs_workers.workers_lists import jobs_data_public
from ...templates_markups import NavigationBar
from ...templates_markups.navbar_list import main_nav_list
from ..base import RouteModule
from .shared_jobs_registrar import SharedJobRoutesRegistrar
from .views import (
    ApiRoutes,
    AuthView,
    ExplorerView,
    ExtractView,
    InjectView,
    MainView,
    OwidChartsRoutes,
    ProfileView,
    TemplatesView,
    TranslateView,
    UtilsJobsBpRoutes,
)

PUBLIC_ROUTE_MODULES: list[RouteModule] = [
    RouteModule.from_class(MainView),
    RouteModule.from_class(AuthView),
    RouteModule.from_class(ProfileView),
    RouteModule.from_class(ExplorerView),
    RouteModule.from_class(ExtractView),
    RouteModule.from_class(InjectView),
    RouteModule.from_class(TranslateView),
    RouteModule.from_class(ApiRoutes),
    RouteModule.from_class(OwidChartsRoutes),
    RouteModule.from_class(UtilsJobsBpRoutes),
    RouteModule.from_class(TemplatesView),
    RouteModule(
        route_cls=SharedJobRoutesRegistrar,
        name="public_jobs",
        url_prefix="/jobs",
        extra_kwargs={
            "jobs_data_infos": jobs_data_public,
            "bp_name": "public_jobs",
        },
    ),
]


class PublicRouteRegister:
    """Registers all route blueprints on a Flask app."""

    @staticmethod
    def inject_navbar() -> dict[str, Any]:
        main_navbar = NavigationBar(main_nav_list)

        return {
            "main_navbar": main_navbar,
        }

    @classmethod
    def register(cls, app: Flask) -> None:
        app.context_processor(cls.inject_navbar)

        for module in PUBLIC_ROUTE_MODULES:
            bp = module.create_bp()
            app.register_blueprint(bp)


__all__ = [
    "PublicRouteRegister",
]
