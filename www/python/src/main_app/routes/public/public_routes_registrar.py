"""Public Blueprints"""

from __future__ import annotations

from typing import Any

from flask import Flask

from ...templates_markups import NavigationBar
from ...templates_markups.navbar_list import main_nav_list
from .views import PUBLIC_ROUTE_MODULES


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
            app.register_blueprint(module.create_bp())


__all__ = [
    "PublicRouteRegister",
]
