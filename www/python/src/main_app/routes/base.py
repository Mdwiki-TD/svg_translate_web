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


@dataclass(frozen=True)
class RouteModule:
    route_cls: type
    name: str
    url_prefix: str = ""
    extra_kwargs: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_class(cls, cls_obj) -> RouteModule:
        return cls(route_cls=cls_obj, name=cls_obj.NAME, url_prefix=cls_obj.URL_PREFIX)

    def create_bp(self, import_name: str | None = None) -> Blueprint:
        bp = Blueprint(
            self.name,
            import_name=import_name or __name__,
            url_prefix=self.url_prefix,
        )

        instance = self.route_cls()
        instance.register(bp, **self.extra_kwargs)

        return bp


class BaseMethodView(MethodView):
    VIEW_NAME: str
    VIEW_PATH: str

    # (VIEW_NAME, VIEW_PATH)
    VIEW_PATHS: list[tuple[str, str] | tuple[str, str, dict]] = []

    @staticmethod
    def _flash_all(messages: list[tuple[str, str]]) -> None:
        """Flash every message returned by the service."""
        for text, category in messages:
            flash(text, category)


class BaseViewsRegistrar:
    """base routes registrar using class-based views."""

    NAME: str = ""
    URL_PREFIX: str = ""
    view_funcs: list[type[BaseMethodView]] = []

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register the dashboard view and the sidebar context processor."""
        for x in cls.view_funcs:
            if x.VIEW_PATHS:
                for view_path in x.VIEW_PATHS:
                    defaults = view_path[2] if len(view_path) == 3 else {}
                    bp.add_url_rule(
                        view_path[1],
                        defaults=defaults,
                        view_func=x.as_view(view_path[0]),
                    )
            else:
                bp.add_url_rule(x.VIEW_PATH, view_func=x.as_view(x.VIEW_NAME))


__all__ = [
    "RouteResponse",
    "RouteModule",
    "BaseMethodView",
    "BaseViewsRegistrar",
]
