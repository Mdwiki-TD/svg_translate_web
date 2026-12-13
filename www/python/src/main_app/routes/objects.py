""" """

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RouteModule:
    route_cls: type
    name: str
    url_prefix: str = ""
    extra_kwargs: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_class(cls, cls_obj) -> RouteModule:
        return cls(route_cls=cls_obj, name=cls_obj.NAME, url_prefix=cls_obj.URL_PREFIX)


__all__ = [
    "RouteModule",
]
