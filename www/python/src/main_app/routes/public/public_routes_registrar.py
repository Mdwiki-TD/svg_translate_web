"""Public Blueprints"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, Flask

from ...jobs_workers.workers_lists import jobs_data_public
from ...templates_markups import NavigationBar
from ...templates_markups.navbar_list import main_nav_list
from ..objects import RouteModule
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
    RouteModule(route_cls=MainView, name=MainView.NAME, url_prefix=MainView.URL_PREFIX),
    RouteModule(route_cls=AuthView, name=AuthView.NAME, url_prefix=AuthView.URL_PREFIX),
    RouteModule(route_cls=ProfileView, name=ProfileView.NAME, url_prefix=ProfileView.URL_PREFIX),
    RouteModule(route_cls=ExplorerView, name="explorer", url_prefix="/explorer"),
    RouteModule(route_cls=ExtractView, name="extract", url_prefix="/extract"),
    RouteModule(route_cls=InjectView, name="inject", url_prefix="/inject"),
    RouteModule(route_cls=TranslateView, name="translate", url_prefix="/translate"),
    RouteModule(route_cls=ApiRoutes, name="api", url_prefix="/api"),
    RouteModule(route_cls=OwidChartsRoutes, name="owid_charts", url_prefix="/owidcharts"),
    RouteModule(route_cls=UtilsJobsBpRoutes, name="jobs_utils", url_prefix="/jobs_utils"),
    RouteModule(route_cls=TemplatesView, name="templates", url_prefix="/templates"),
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
            bp = Blueprint(module.name, __name__, url_prefix=module.url_prefix)

            instance = module.route_cls()
            instance.register(bp, **module.extra_kwargs)

            app.register_blueprint(bp)


__all__ = [
    "PublicRouteRegister",
]
