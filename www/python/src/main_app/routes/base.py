"""Base classes for class-based views and blueprint registration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar

from flask import Blueprint, Response, flash
from flask.views import MethodView
from werkzeug.wrappers import Response as WerkzeugResponse

# Type alias for view return values
RouteResponse = str | Response | WerkzeugResponse


@dataclass(frozen=True)
class ViewUrlRuleData:
    """A single URL rule of a view."""

    VIEW_NAME: str
    VIEW_PATH: str
    defaults: dict[str, Any] = field(default_factory=dict)
    methods: tuple[str, ...] | None = None  # None: all methods of the view


class BaseMethodView(MethodView):
    """Base view: set VIEW_NAME and VIEW_PATH, or VIEW_PATHS."""

    VIEW_NAME: ClassVar[str]
    VIEW_PATH: ClassVar[str]
    VIEW_PATHS: ClassVar[Sequence[ViewUrlRuleData]] = ()

    @staticmethod
    def url_rule(
        view_name: str,
        view_path: str,
        defaults: dict[str, Any] | None = None,
        methods: Sequence[str] | None = None,
    ) -> ViewUrlRuleData:
        """Build a URL rule entry for VIEW_PATHS."""
        return ViewUrlRuleData(
            VIEW_NAME=view_name,
            VIEW_PATH=view_path,
            defaults=dict(defaults or {}),
            methods=None if methods is None else tuple(methods),
        )

    @classmethod
    def url_rules(cls) -> Sequence[ViewUrlRuleData]:
        """Return all URL rules of this view."""
        if cls.VIEW_PATHS:
            return cls.VIEW_PATHS
        if not (hasattr(cls, "VIEW_NAME") and hasattr(cls, "VIEW_PATH")):
            raise TypeError(f"{cls.__name__} must define VIEW_PATHS or VIEW_NAME and VIEW_PATH")
        return (cls.url_rule(cls.VIEW_NAME, cls.VIEW_PATH),)

    @staticmethod
    def _flash_all(messages: list[tuple[str, str]]) -> None:
        """Flash every message returned by the service."""
        for text, category in messages:
            flash(text, category)

    @staticmethod
    def safe_int(value: str | None, default: int) -> int:
        """Convert value to int, or return default."""
        try:
            return int(value) if value is not None else default
        except ValueError:
            return default


class BaseViewsRegistrar:
    """Register class-based views on a blueprint."""

    NAME: ClassVar[str] = ""
    URL_PREFIX: ClassVar[str] = ""
    register_extra_kwargs: ClassVar[Mapping[str, Any]] = MappingProxyType({})
    view_funcs: ClassVar[Sequence[type[BaseMethodView]]] = ()

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Add the URL rules of every view in view_funcs."""
        for view_cls in cls.view_funcs:
            endpoints: dict[str, Any] = {}
            for rule in view_cls.url_rules():
                name = rule.VIEW_NAME
                if name not in endpoints:
                    endpoints[name] = view_cls.as_view(name, **cls.register_extra_kwargs)
                bp.add_url_rule(
                    rule.VIEW_PATH,
                    view_func=endpoints[name],
                    defaults=rule.defaults,
                    methods=rule.methods,
                )

    @classmethod
    def create_bp(cls, import_name: str | None = None) -> Blueprint:
        """Create the blueprint and register its views."""
        bp = Blueprint(
            cls.NAME,
            import_name or cls.__module__,
            url_prefix=cls.URL_PREFIX,
        )
        cls.register(bp)
        return bp


__all__ = [
    "RouteResponse",
    "ViewUrlRuleData",
    "BaseMethodView",
    "BaseViewsRegistrar",
]
