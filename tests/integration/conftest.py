"""
conftest for integration tests
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from src.main_app import AppFactory
from src.main_app.config import TestingConfig
from src.main_app.database import db as _db
from src.main_app.database import db_session


@pytest.fixture
def admin_jobs_client(monkeypatch: pytest.MonkeyPatch):
    """Return a configured Flask test client paired with a fake jobs mock_jobs_db."""

    monkeypatch.setenv("FLASK_SECRET_KEY", "testing-secret")
    admin_user = SimpleNamespace(
        user_id=0,
        username="admin_user",
        is_active_admin=True,
        access_token="access_token",
        access_secret="access_secret",
    )

    def fake_current_user() -> SimpleNamespace:
        return admin_user

    monkeypatch.setattr(
        "src.main_app.decorators.auth_decorators.CurrentUserResolver.get_current_user", fake_current_user
    )
    monkeypatch.setattr(
        "src.main_app.routes.public.shared_jobs_routes.CurrentUserResolver.get_current_user", fake_current_user
    )
    monkeypatch.setattr(
        "src.main_app.decorators.admin_decorators.CurrentUserResolver.get_current_user", fake_current_user
    )
    monkeypatch.setattr(
        "src.main_app.routes.public.routes_utils.RequestContextHelper._is_admin",
        lambda user: bool(getattr(user, "is_active_admin", False)),
    )

    app = AppFactory.create(TestingConfig)
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False

    with app.app_context():
        real_tables = [t for t in _db.metadata.tables.values() if not t.info.get("is_view")]
        _db.metadata.create_all(_db.engine, tables=real_tables)
        yield app.test_client()
        db_session.remove()
        _db.metadata.drop_all(_db.engine, tables=real_tables)
