""" """

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .....api_services.clients.toolforge.toolforge_api_types import Image, Quota

logger = logging.getLogger(__name__)

# (text, category) pair, ready to be passed to flask.flash by the view.
Message = tuple[str, str]


@dataclass
class ImagesPage:
    """Available container images returned by the Toolforge API."""

    images: list[Image] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)
    error: bool = False


@dataclass
class QuotasPage:
    """Quota categories returned by the Toolforge API."""

    quota: Quota | None = None
    messages: list[Message] = field(default_factory=list)
    error: bool = False


__all__ = [
    "ImagesPage",
    "QuotasPage",
]
