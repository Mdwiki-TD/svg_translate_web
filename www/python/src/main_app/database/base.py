"""
Flask BaseModel.
"""

from __future__ import annotations

import logging
from typing import Any, ClassVar

from sqlalchemy.orm import DeclarativeBase

logger = logging.getLogger(__name__)


class BaseModel(DeclarativeBase):
    """Base model providing a generic to_json() for all records."""

    # Column names that must never be serialized. Override in subclasses.
    __json_exclude__: ClassVar[frozenset[str]] = frozenset()

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for column in self.__table__.columns:  # type: ignore
            if column.name in self.__json_exclude__:
                continue
            value = getattr(self, column.name)  # type: ignore
            if hasattr(value, "isoformat"):
                value = value.isoformat()
            data[column.name] = value  # type: ignore
        return data

    @classmethod
    def load(cls, **kwargs: Any):
        args = {key: value for key, value in kwargs.items() if hasattr(cls, key)}
        return cls(**args)


__all__ = [
    "BaseModel",
]
