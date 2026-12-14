"""
Flask data base initialization.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, ClassVar

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import DeclarativeBase, Session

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


# expire_on_commit=False preserves current behavior where objects
# remain accessible after commit without triggering new queries.
# (The existing engine.py uses sessionmaker(expire_on_commit=False))

# Flask-SQLAlchemy instance
# Uses existing BaseDb (DeclarativeBase) as model_class so all existing
# models continue to work unchanged.
db = SQLAlchemy(
    model_class=BaseModel,
    session_options={"expire_on_commit": False},
)

db_session = db.session


@contextmanager
def safe_session():
    """Dedicated session on the app's engine, closed on exit."""
    session = Session(db.engine, expire_on_commit=False)
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if TYPE_CHECKING:
    Model = BaseModel
else:
    Model = db.Model

__all__ = [
    "Model",
    "BaseModel",
    "db",
    "db_session",
    "safe_session",
]
