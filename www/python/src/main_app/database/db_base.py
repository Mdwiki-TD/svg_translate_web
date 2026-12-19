"""
Flask data base initialization.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import TYPE_CHECKING

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import Session

from .base import BaseModel

logger = logging.getLogger(__name__)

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
