"""
Tests that reproduce the side effect flagged in review: calling
db_session.remove() inside retry_on_db_disconnect's retry loop discards
the scoped session, which detaches *any* other ORM object the caller
was holding in that same thread/request -- not just the one the
decorated function itself was working on.

These use a real in-memory SQLite database and a real scoped_session,
because DetachedInstanceError is a genuine SQLAlchemy object-state error
-- a MagicMock `db` can't reproduce it, it can only record that
.remove() was called.
"""

from unittest.mock import MagicMock

import pytest
import src.main_app.database.services.utils.retry_on_disconnect as decorators_module
from sqlalchemy.exc import OperationalError
from src.main_app.database.models import SettingRecord
from src.main_app.database.services.utils.retry_on_disconnect import retry_on_db_disconnect


def make_operational_error(message="some error", connection_invalidated=False):
    """Build an OperationalError with a controllable message and
    connection_invalidated flag, mirroring what SQLAlchemy raises."""
    err = OperationalError(message, {}, Exception(message))
    err.connection_invalidated = connection_invalidated
    return err


class TestRetryOnDbDisconnectRemove:
    @pytest.fixture(autouse=True)
    def setup(self, monkeypatch):
        """Replace the module-level `db` with a mock so we can assert on
        rollback()/remove() calls without touching a real database."""
        mock_db = MagicMock()
        # monkeypatch.setattr(decorators_module, "db_session", mock_db)
        self.db_session = mock_db

    def test_raises_after_exhausting_retries(self, mock_db):
        err = make_operational_error(connection_invalidated=True)
        func = MagicMock(side_effect=err)
        func.__name__ = "fake_job_function"
        wrapped = retry_on_db_disconnect(session=mock_db, max_retries=2, remove_session=True)(func)

        with pytest.raises(OperationalError):
            wrapped()

        # initial attempt + 2 retries = 3 calls total
        assert func.call_count == 3
        assert self.db_session.rollback.call_count == 2
        assert self.db_session.remove.call_count == 2

    def test_rollback_exception_is_swallowed_and_retry_continues(self, mock_db):
        self.db_session.rollback.side_effect = Exception("connection completely dead")
        err = make_operational_error(connection_invalidated=True)
        func = MagicMock(side_effect=[err, "ok"])
        func.__name__ = "fake_job_function"
        wrapped = retry_on_db_disconnect(session=mock_db, remove_session=True)(func)

        result = wrapped()

        assert result == "ok"
        self.db_session.rollback.assert_called_once()
        self.db_session.remove.assert_called_once()

    def test_retries_on_connection_invalidated_then_succeeds(self, mock_db):
        err = make_operational_error(connection_invalidated=True)
        func = MagicMock(side_effect=[err, "ok"])
        func.__name__ = "fake_job_function"
        wrapped = retry_on_db_disconnect(session=mock_db, remove_session=True)(func)

        result = wrapped()

        assert result == "ok"
        assert func.call_count == 2
        self.db_session.rollback.assert_called_once()
        self.db_session.remove.assert_called_once()


class TestRetryOnDbDisconnectDetachedInstance:
    """Tests demonstrating that retry_on_db_disconnect causes session removal
    which discards all ORM objects the caller was holding in that same thread/request.
    This is because db_session.remove() clears the scoped session, detaching all objects."""

    def test_session_removed_after_retries_exhausted(self, sqlite_db_session):
        """After retries exhaust, db_session.remove() discards the session and detaches objects."""
        record = SettingRecord(key="k", title="T", value="v", value_type="string")
        sqlite_db_session.add(record)
        sqlite_db_session.commit()

        loaded = SettingRecord.query.first()  # pyright: ignore[reportAttributeAccessIssue]
        assert loaded is not None
        assert loaded.value == "v"

        @retry_on_db_disconnect(session=sqlite_db_session, max_retries=1, remove_session=True)
        def fail():
            exc = OperationalError("stmt", "params", Exception("MySQL server has gone away"))
            exc.connection_invalidated = True
            raise exc

        with pytest.raises(OperationalError):
            fail()

        # After session.remove(), the identity map is cleared — the old object
        # is no longer tracked by the current session.
        session = sqlite_db_session()
        assert loaded not in session.identity_map.values()

    def test_session_removed_after_retry_succeeds(self, sqlite_db_session):
        """Even when the retry succeeds, previously loaded objects get detached.
        This is the most insidious case — the decorated function appears to work,
        but the caller's objects are silently broken."""
        record = SettingRecord(key="k", title="T", value="v", value_type="string")
        sqlite_db_session.add(record)
        sqlite_db_session.commit()

        loaded = SettingRecord.query.first()  # pyright: ignore[reportAttributeAccessIssue]
        assert loaded is not None
        assert loaded.value == "v"

        call_count = 0

        @retry_on_db_disconnect(session=sqlite_db_session, max_retries=1, remove_session=True)
        def may_fail():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                exc = OperationalError("stmt", "params", Exception("MySQL server has gone away"))
                exc.connection_invalidated = True
                raise exc
            return "recovered"

        assert may_fail() == "recovered"
        assert call_count == 2

        # After session.remove(), the identity map is cleared — the old object
        # is no longer tracked by the current session.
        session = sqlite_db_session()
        assert loaded not in session.identity_map.values()
