"""
Unit tests for src/main_app/routes/admin/views/admins.py module.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from src.main_app.database.services import AdminDbService, UsersDbService


@pytest.fixture(autouse=True)
def _fake_admin_user(monkeypatch):
    """Fake an authenticated admin user for all tests in this module."""
    admin_user = SimpleNamespace(username="test_admin", is_active_admin=True)
    monkeypatch.setattr(
        "src.main_app.decorators.admin_decorators.CurrentUserResolver.get_current_user", lambda: admin_user
    )
    monkeypatch.setattr(
        "src.main_app.decorators.auth_decorators.CurrentUserResolver.get_current_user", lambda: admin_user
    )
    monkeypatch.setattr(
        "src.main_app.routes.public.routes_utils.CurrentUserResolver.get_current_user", lambda: admin_user
    )


class TestSetup:
    @pytest.fixture(autouse=True)
    def setup(self, sqlite_db_session) -> None:
        self.sqlite_db_session = sqlite_db_session


class TestAdminDashboard(TestSetup):
    """Tests for the admin dashboard."""

    def _seed_admin(self, username: str = "coord1", is_active: bool = True):
        """Seed an admin via real services."""
        UsersDbService(session=self.sqlite_db_session).create_user(username)
        admin_service = AdminDbService(session=self.sqlite_db_session)
        admin_service.add_admin(username)
        if not is_active:
            record = admin_service.get_record_by_id(
                admin_service.session.query(admin_service.model)
                .filter(admin_service.model.username == username)
                .first()
                .id
            )
            admin_service.set_admin_active(record.id, False)
        return admin_service.session.query(admin_service.model).filter(admin_service.model.username == username).first()

    def test_dashboard_requires_auth(self, test_client, mock_app):
        """Dashboard should return 200 for authenticated admin."""
        resp = test_client.get("/admin_panel/admins/")

        assert resp.status_code == 200

    def test_renders_with_admins(self, test_client):
        """Dashboard should list admins."""
        self._seed_admin("coord_active", is_active=True)

        resp = test_client.get("/admin_panel/admins/")

        assert resp.status_code == 200
        html = resp.data.decode()
        assert "coord_active" in html

    def test_renders_with_empty_list(self, test_client):
        """Dashboard should render with no admins."""
        resp = test_client.get("/admin_panel/admins/")

        assert resp.status_code == 200


class TestAddAdmin(TestSetup):
    """Tests for adding an admin."""

    def _seed_user(self, username: str = "new_user"):
        """Seed a user record for foreign key."""
        UsersDbService(session=self.sqlite_db_session).create_user(username)

    def test_missing_username(self, test_client):
        """POST /add with empty username should redirect."""
        resp = test_client.post(
            "/admin_panel/admins/add",
            data={"username": ""},
        )

        assert resp.status_code == 302

    def test_user_not_found(self, test_client):
        """POST /add with non-existent user should redirect."""
        resp = test_client.post(
            "/admin_panel/admins/add",
            data={"username": "unknown_user"},
        )

        assert resp.status_code == 302

    def test_duplicate_user(self, test_client):
        """POST /add with existing admin should redirect."""
        self._seed_user("existing_user")
        admin_service = AdminDbService(session=self.sqlite_db_session)
        admin_service.add_admin("existing_user")

        resp = test_client.post(
            "/admin_panel/admins/add",
            data={"username": "existing_user"},
        )

        assert resp.status_code == 302

    def test_success(self, test_client):
        """POST /add with valid new user should create admin."""
        self._seed_user("new_coord")

        resp = test_client.post(
            "/admin_panel/admins/add",
            data={"username": "new_coord"},
        )

        assert resp.status_code == 302
        admin_service = AdminDbService(session=self.sqlite_db_session)
        admins = admin_service.list_admins()
        assert any(c.username == "new_coord" for c in admins)


class TestSetRecordActiveStatus(TestSetup):
    """Tests for activating/deactivating admins."""

    def _seed_admin(self, username: str = "toggle_coord"):
        """Seed an admin via real services."""
        UsersDbService(session=self.sqlite_db_session).create_user(username)
        return AdminDbService(session=self.sqlite_db_session).add_admin(username)

    def test_activate_success(self, test_client):
        """POST /<id>/activate should set is_active=True."""
        coord = self._seed_admin("activate_coord")
        AdminDbService(session=self.sqlite_db_session).set_admin_active(coord.id, False)

        resp = test_client.post(f"/admin_panel/admins/{coord.id}/activate")

        assert resp.status_code == 302
        updated = AdminDbService(session=self.sqlite_db_session).get_record_by_id(coord.id)
        assert updated.is_active is True

    def test_deactivate_success(self, test_client):
        """POST /<id>/deactivate should set is_active=False."""
        coord = self._seed_admin("deactivate_coord")

        resp = test_client.post(f"/admin_panel/admins/{coord.id}/deactivate")

        assert resp.status_code == 302
        updated = AdminDbService(session=self.sqlite_db_session).get_record_by_id(coord.id)
        assert updated.is_active is False

    def test_not_found(self, test_client):
        """POST /<id>/activate with nonexistent id should redirect."""
        resp = test_client.post("/admin_panel/admins/99999/activate")

        assert resp.status_code == 302


class TestDeleteAdmin(TestSetup):
    """Tests for deleting an admin."""

    def _seed_admin(self, username: str = "del_coord"):
        """Seed an admin via real services."""
        UsersDbService(session=self.sqlite_db_session).create_user(username)
        return AdminDbService(session=self.sqlite_db_session).add_admin(username)

    def test_success(self, test_client):
        """POST /<id>/delete should remove the admin."""
        coord = self._seed_admin("del_coord_ok")

        resp = test_client.post(f"/admin_panel/admins/{coord.id}/delete")

        assert resp.status_code == 302
        assert AdminDbService(session=self.sqlite_db_session).get_record_by_id(coord.id) is None

    def test_not_found(self, test_client):
        """POST /<id>/delete with nonexistent id should redirect."""
        resp = test_client.post("/admin_panel/admins/99999/delete")

        assert resp.status_code == 302
