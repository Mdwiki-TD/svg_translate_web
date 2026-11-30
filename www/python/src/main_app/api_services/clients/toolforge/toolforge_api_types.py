"""Response and request shapes of the Toolforge API.

Taken from the OpenAPI spec (Toolforge API 8.37.3). They are dataclasses; each one
has a ``load`` classmethod that builds it (and nested ones) from a plain dict
using ``dacite``.
Every field is optional and defaults to ``None`` (meaning "not present in the
payload"), which mirrors the former ``TypedDict(total=False)`` behaviour.
Endpoints that are not JSON return ``str`` instead:
- GET .../jobs/{id}/logs  -> text/plain
- GET /jobs/v1/metrics    -> text/plain
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from typing import get_args
from typing import Any, Literal, TypeVar

from dacite import Config, from_dict

EmailOption = Literal["none", "all", "onfinish", "onfailure"]
MountOption = Literal["all", "none"]

_CONFIG = Config(check_types=True, strict=False)  # unknown API fields are ignored

HelperType = TypeVar("HelperType", bound="Helper")

@dataclass(kw_only=True)
class Helper:
    @classmethod
    def load(cls: type[HelperType], data: dict[str, Any]) -> HelperType:
        return from_dict(data_class=cls, data=data, config=_CONFIG)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(kw_only=True)
class ResponseMessages(Helper):
    """Messages by priority, present in almost every response.

    Note: on success the API wraps it (``{"messages": {...}}``), but the 400/401/404
    error bodies ARE this object (``{"error": [...]}``). Which one to load is decided
    by the HTTP status code, see ToolforgeJobsService.
    """

    info: list[str] | None = None
    warning: list[str] | None = None
    error: list[str] | None = None


@dataclass(kw_only=True)
class HealthCheck(Helper):
    """``job.health_check``: ``script`` for type "script", ``path`` for type "http"."""

    type: Literal["script", "http"] | None = None
    script: str | None = None
    path: str | None = None

@dataclass(kw_only=True)
class MessagesResponse(Helper):
    """DELETE /jobs, DELETE /jobs/{id} and POST /jobs/{id}/restart."""

    messages: ResponseMessages | None = None


@dataclass(kw_only=True)
class UpdateResponse(Helper):
    """PATCH /jobs."""

    messages: ResponseMessages | None = None
    job_changed: bool | None = None


@dataclass(kw_only=True)
class Image(Helper):
    """One entry of the images list."""

    shortname: str | None = None
    image: str | None = None


@dataclass(kw_only=True)
class ImagesResponse(Helper):
    """GET /images."""

    images: list[Image] | None = None
    messages: ResponseMessages | None = None


@dataclass(kw_only=True)
class QuotaItem(Helper):
    """One quota line; ``limit`` and ``used`` are strings (e.g. "1G")."""

    name: str | None = None
    limit: str | None = None
    used: str | None = None


@dataclass(kw_only=True)
class QuotaCategory(Helper):
    """A group of quota lines."""

    name: str | None = None
    items: list[QuotaItem] | None = None


@dataclass(kw_only=True)
class Quota(Helper):
    """The quotas of the tool."""

    categories: list[QuotaCategory] | None = None


@dataclass(kw_only=True)
class QuotaResponse(Helper):
    """GET /quotas."""

    quota: Quota | None = None
    messages: ResponseMessages | None = None


@dataclass(kw_only=True)
class Health(Helper):
    """Health of the API itself."""

    status: Literal["OK", "ERROR"] | None = None
    message: str | None = None


@dataclass(kw_only=True)
class HealthResponse(Helper):
    """GET /jobs/v1/healthz."""

    health: Health | None = None
    messages: ResponseMessages | None = None


__all__ = [
    "EmailOption",
    "Health",
    "HealthCheck",
    "HealthResponse",
    "Helper",
    "Image",
    "ImagesResponse",
    "MessagesResponse",
    "MountOption",
    "Quota",
    "QuotaCategory",
    "QuotaItem",
    "QuotaResponse",
    "ResponseMessages",
    "UpdateResponse",
]
