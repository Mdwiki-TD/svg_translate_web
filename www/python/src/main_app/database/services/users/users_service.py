"""
SQLAlchemy-based service for managing users.
"""

from __future__ import annotations

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...db_base import db
from ...exceptions import DuplicateRecordError
from ...models import UserRecord
from ..crud_service import CRUDService

logger = logging.getLogger(__name__)


class UsersService(CRUDService[UserRecord]):
    """CRUD + domain-specific queries for user records."""

    model = UserRecord

    def __init__(self, session: Session | None = None) -> None:
        super().__init__(session=session or db.session)

    def list_users(self) -> list[UserRecord]:
        """Return all user identity records."""
        return self.list_items()

    def get_user(self, user_id: int) -> UserRecord | None:
        """Fetch a user by user_id."""
        if not user_id:
            return None
        return self.get_record_by_id(user_id)

    def get_user_by_username(self, username: str) -> UserRecord | None:
        """Fetch a user by username."""
        username = (username or "").strip()
        if not username:
            return None
        return self.get_by(username=username)

    def create_user(self, username: str, **data) -> UserRecord:
        """Add a new user record."""
        username = username.strip()
        self.validate_or_raise(username=username)

        if self.get_by(username=username):
            raise DuplicateRecordError(f"User {username} already exists")

        return self.create(username=username, **data)

    def upsert_user(self, username: str) -> UserRecord:
        """Create a UserRecord if one doesn't exist. Returns the record.

        Handles concurrent-create races (IntegrityError) by retrying
        as a fetch, following the pattern from mdwiki.org_scripts.
        """
        record = self.get_user_by_username(username)
        if record is not None:
            return record
        try:
            return self.create(username=username)
        except IntegrityError:
            # Race condition: another request created the same record
            self.session.rollback()
            record = self.get_user_by_username(username)
            if record is not None:
                return record
            raise

    def users_search(self, userlike: str | None) -> list[str]:
        """Return all user records where there username start with userlike."""
        if not userlike:
            return []
        safe_prefix = userlike.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = (
            self.session.query(UserRecord.username)
            .filter(UserRecord.username.like(f"{safe_prefix}%", escape="\\"))
            .order_by(UserRecord.username.asc())
            .limit(20)
            .all()
        )
        return [x.username for x in rows]

    def update_can_run_jobs(self, user_id: int, desired: bool) -> UserRecord:
        """Toggle the can_run_jobs column for a user."""
        return self.update_by_id(user_id, {"can_run_jobs": desired})

    def update_can_run_bg_jobs(self, user_id: int, desired: bool) -> UserRecord:
        """Toggle the can_run_bg_jobs column for a user."""
        return self.update_by_id(user_id, {"can_run_bg_jobs": desired})


__all__ = [
    "UsersService",
]
