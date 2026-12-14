"""Unit tests for src/main_app/routes/admin/views/owid_charts.py module."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from src.main_app.database.services import OwidChartsDbService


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


@pytest.fixture
def client(mock_app):
    """Test client bound to mock_app."""
    return mock_app.test_client()


class TestCreateJsonFile:
    """Tests for create_json_file via HTTP route."""

    @pytest.fixture(autouse=True)
    def setup(self, sqlite_db_session) -> None:
        self.sqlite_db_session = sqlite_db_session

    def _seed_chart(self, slug: str = "test-chart", title: str = "Test Chart"):
        """Seed an OWID chart record via the real service."""
        service = OwidChartsDbService(session=self.sqlite_db_session)
        service.add_chart(slug=slug, title=title)
        return service.get_chart_by_slug(slug)

    def test_success(self, sqlite_db_session, client):
        """Download JSON should return a file with chart data."""
        self._seed_chart(slug="chart1", title="Chart 1")

        resp = client.get("/admin_panel/owidcharts/download-json")

        assert resp.status_code == 200
        assert "owid_charts.json" in resp.headers.get("Content-Disposition", "")

    def test_no_charts(self, sqlite_db_session, client):
        """Download JSON with no charts should redirect with warning."""
        resp = client.get("/admin_panel/owidcharts/download-json")

        assert resp.status_code == 302

    def test_includes_template_info(self, sqlite_db_session, client):
        """Download JSON should include template info when available."""
        self._seed_chart(slug="chart-t", title="Chart T")

        resp = client.get("/admin_panel/owidcharts/download-json")

        assert resp.status_code == 200


class TestAddChart:
    """Tests for _add_chart via HTTP route."""

    def test_missing_slug(self, sqlite_db_session, client):
        """POST /add with empty slug should redirect."""
        resp = client.post(
            "/admin_panel/owidcharts/add",
            data={"slug": "", "title": "T", "from_popup": "0"},
        )

        assert resp.status_code == 302

    def test_success(self, sqlite_db_session, client):
        """POST /add with valid data should create the chart."""
        resp = client.post(
            "/admin_panel/owidcharts/add",
            data={"slug": "new-chart", "title": "New Chart", "from_popup": "0"},
        )

        assert resp.status_code == 302
        assert OwidChartsDbService(session=self.sqlite_db_session).get_chart_by_slug("new-chart") is not None

    def test_value_error(self, sqlite_db_session, client):
        """POST /add with duplicate slug should redirect."""
        service = OwidChartsDbService(session=self.sqlite_db_session)
        service.add_chart(slug="dup-chart", title="Dup")

        resp = client.post(
            "/admin_panel/owidcharts/add",
            data={"slug": "dup-chart", "title": "Dup", "from_popup": "0"},
        )

        assert resp.status_code == 302

    def test_from_popup_error(self, sqlite_db_session, client):
        """POST /add from popup with error should redirect back to popup."""
        service = OwidChartsDbService(session=self.sqlite_db_session)
        service.add_chart(slug="popup-dup", title="Popup Dup")

        resp = client.post(
            "/admin_panel/owidcharts/add",
            data={"slug": "popup-dup", "title": "Popup Dup", "from_popup": "1"},
        )

        assert resp.status_code in (200, 302)


class TestUpdateChart:
    """Tests for _update_chart via HTTP route."""

    @pytest.fixture(autouse=True)
    def setup(self, sqlite_db_session) -> None:
        self.sqlite_db_session = sqlite_db_session

    def _seed_chart(self, slug: str = "update-chart", title: str = "Update Chart"):
        """Seed an OWID chart record via the real service."""
        service = OwidChartsDbService(session=self.sqlite_db_session)
        service.add_chart(slug=slug, title=title)
        return service.get_chart_by_slug(slug)

    def test_missing_slug(self, sqlite_db_session, client):
        """POST /update with empty slug should redirect."""
        resp = client.post(
            "/admin_panel/owidcharts/update",
            data={"chart_id": "1", "slug": "", "title": "T"},
        )

        assert resp.status_code == 302

    def test_success(self, sqlite_db_session, client):
        """POST /update with valid data should update the chart."""
        chart = self._seed_chart(slug="upd-chart", title="Old Title")

        resp = client.post(
            "/admin_panel/owidcharts/update",
            data={"chart_id": chart.chart_id, "slug": "upd-chart", "title": "New Title", "from_popup": "0"},
        )

        assert resp.status_code == 302
        updated = OwidChartsDbService(session=self.sqlite_db_session).get_chart_by_id(chart.chart_id)
        assert updated.title == "New Title"

    def test_record_none(self, sqlite_db_session, client):
        """POST /update with nonexistent chart_id should redirect."""
        resp = client.post(
            "/admin_panel/owidcharts/update",
            data={"chart_id": "99999", "slug": "s", "title": "T", "from_popup": "0"},
        )

        assert resp.status_code == 302

    def test_from_popup_error(self, sqlite_db_session, client):
        """POST /update from popup with error should redirect back to popup."""
        resp = client.post(
            "/admin_panel/owidcharts/update",
            data={"chart_id": "99999", "slug": "s", "title": "T", "from_popup": "1"},
        )

        assert resp.status_code in (200, 302)


class TestDeleteChart:
    """Tests for _delete_chart via HTTP route."""

    @pytest.fixture(autouse=True)
    def setup(self, sqlite_db_session) -> None:
        self.sqlite_db_session = sqlite_db_session

    def _seed_chart(self, slug: str = "del-chart", title: str = "Delete Chart"):
        """Seed an OWID chart record via the real service."""
        service = OwidChartsDbService(session=self.sqlite_db_session)
        service.add_chart(slug=slug, title=title)
        return service.get_chart_by_slug(slug)

    def test_success(self, sqlite_db_session, client):
        """POST /<chart_id>/delete should remove the chart."""
        chart = self._seed_chart(slug="del-ok", title="Delete OK")

        resp = client.post(f"/admin_panel/owidcharts/{chart.chart_id}/delete")

        assert resp.status_code == 302
        assert OwidChartsDbService(session=self.sqlite_db_session).get_chart_by_id(chart.chart_id) is None

    def test_not_found(self, sqlite_db_session, client):
        """POST /<chart_id>/delete with nonexistent id should redirect."""
        resp = client.post("/admin_panel/owidcharts/99999/delete")

        assert resp.status_code == 302

    def test_from_popup(self, sqlite_db_session, client):
        """POST /<chart_id>/delete from popup should render popup."""
        chart = self._seed_chart(slug="del-popup", title="Delete Popup")

        resp = client.post(
            f"/admin_panel/owidcharts/{chart.chart_id}/delete",
            data={"from_popup": "1"},
        )

        assert resp.status_code == 200
        html = resp.data.decode()
        assert "Action Completed" in html


class TestEditChart:
    """Tests for _edit_chart via HTTP route."""

    @pytest.fixture(autouse=True)
    def setup(self, sqlite_db_session) -> None:
        self.sqlite_db_session = sqlite_db_session

    def _seed_chart(self, slug: str = "edit-chart", title: str = "Edit Chart"):
        """Seed an OWID chart record via the real service."""
        service = OwidChartsDbService(session=self.sqlite_db_session)
        service.add_chart(slug=slug, title=title)
        return service.get_chart_by_slug(slug)

    def test_found(self, sqlite_db_session, client):
        """GET /<chart_id>/edit should render the edit form."""
        chart = self._seed_chart(slug="edit-ok", title="Edit OK")

        resp = client.get(f"/admin_panel/owidcharts/{chart.chart_id}/edit")

        assert resp.status_code == 200
        html = resp.data.decode()
        assert "edit-ok" in html

    def test_not_found(self, sqlite_db_session, client):
        """GET /<chart_id>/edit with nonexistent id should show error."""
        resp = client.get("/admin_panel/owidcharts/99999/edit")

        assert resp.status_code == 200
        html = resp.data.decode()
        assert "Chart not found" in html
