""" """

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from flask import Blueprint, Response, flash
from flask.views import MethodView
from werkzeug.wrappers import Response as WerkzeugResponse

# Type alias for view return values
RouteResponse = str | Response | WerkzeugResponse

logger = logging.getLogger(__name__)


@dataclass
class ViewUrlRuleData:
    VIEW_NAME: str
    VIEW_PATH: str
    defaults: dict[str, Any] = field(default_factory=dict)


class BaseMethodView(MethodView):
    VIEW_NAME: str
    VIEW_PATH: str

    decorators: list

    # (view_name, view_path), (view_name, view_path, defaults)
    VIEW_PATHS: list[ViewUrlRuleData] = []

    @staticmethod
    def _flash_all(messages: list[tuple[str, str]]) -> None:
        """Flash every message returned by the service."""
        for text, category in messages:
            flash(text, category)

    @staticmethod
    def url_rule(
        view_name: str,
        view_path: str,
        defaults: dict[str, Any] | None = None,
    ) -> ViewUrlRuleData:
        """register a ViewUrlRuleData object"""
        return ViewUrlRuleData(
            VIEW_NAME=view_name,
            VIEW_PATH=view_path,
            defaults=defaults or {},
        )


@dataclass(frozen=True)
class RegistrarRouteModule:
    route_cls: type[BaseViewsRegistrar]

    def create_bp(self, import_name: str | None = None) -> Blueprint:
        return self.route_cls().create_bp(import_name=import_name)


class BaseViewsRegistrar:
    """base routes registrar using class-based views."""

    NAME: str = ""
    URL_PREFIX: str = ""
    register_extra_kwargs: dict[str, Any] = {}

    view_funcs: list[type[BaseMethodView]] = []

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register the dashboard view and the sidebar context processor."""
        for x in cls.view_funcs:
            if x.VIEW_PATHS:
                for view in x.VIEW_PATHS:
                    defaults = view.defaults or {}
                    bp.add_url_rule(
                        view.VIEW_PATH,
                        defaults=defaults,
                        view_func=x.as_view(view.VIEW_NAME, **cls.register_extra_kwargs),
                    )
            else:
                bp.add_url_rule(
                    x.VIEW_PATH,
                    view_func=x.as_view(x.VIEW_NAME, **cls.register_extra_kwargs),
                )

    @classmethod
    def create_bp(cls, import_name: str | None = None) -> Blueprint:
        bp = Blueprint(
            cls.NAME,
            import_name=import_name or __name__,
            url_prefix=cls.URL_PREFIX,
        )

        cls.register(bp)

        return bp


__all__ = [
    "RouteResponse",
    "RegistrarRouteModule",
    "BaseMethodView",
    "BaseViewsRegistrar",
]
