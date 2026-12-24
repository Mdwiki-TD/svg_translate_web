"""
"""

from __future__ import annotations


from flask import flash

from ..core.auth.current_user_resolver import CurrentUserResolver


class BaseMethodViewHelper:
    def __init__(self) -> None:
        # super().__init__()
        self.user = CurrentUserResolver.get_current_user()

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


__all__ = [
    "BaseMethodViewHelper",
]
