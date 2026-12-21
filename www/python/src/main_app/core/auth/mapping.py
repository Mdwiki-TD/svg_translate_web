""" """

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from werkzeug.wrappers import Response as WerkzeugResponse

logger = logging.getLogger(__name__)


# (text, category) pair, ready to be passed to flask.flash by the view.
Message = tuple[str, str]


@dataclass(frozen=True)
class AuthResultHelper:
    """Outcome of starting the OAuth login flow."""

    success: bool
    response: WerkzeugResponse | None = None
    messages: list[Message] = field(default_factory=list)

    @classmethod
    def failed(cls, msg: str) -> Any:
        return cls(
            success=False,
            messages=[(msg, "danger")],
        )


@dataclass(frozen=True)
class LoginStartResult(AuthResultHelper):
    """Outcome of starting the OAuth login flow."""

    redirect_url: str | None = None


@dataclass(frozen=True)
class CallbackResult(AuthResultHelper):
    """Outcome of completing the OAuth callback."""


@dataclass(frozen=True)
class LogoutResult(AuthResultHelper):
    """Outcome of logout."""


__all__ = [
    "CallbackResult",
    "LoginStartResult",
    "LogoutResult",
]
