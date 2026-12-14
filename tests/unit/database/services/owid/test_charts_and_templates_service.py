"""Tests for owid_charts_service module."""

from __future__ import annotations

import pytest
from src.main_app.database.models import OwidChartRecord
from src.main_app.database.services import (
    ChartAndTemplate,
    ChartsAndTemplatesDbService,
    OwidChartsDbService,
    TemplateDbService,
)


class TestSetup:
    @pytest.fixture(autouse=True)
    def setup(self, sqlite_db_session) -> None:
        self.service = OwidChartsDbService(session=sqlite_db_session)
        self.charts_and_tmps_service = ChartsAndTemplatesDbService(session=sqlite_db_session)
        self.templates_service = TemplateDbService(session=sqlite_db_session)


class TestListChartsWithTemplates(TestSetup):
    """Tests for list_charts_with_templates function."""

    def test_list_charts_with_templates(self) -> None:
        chart_record = self.service.create(slug="test-chart", title="Test Chart", is_published=True, max_time=2024)

        template = self.templates_service.create(title="Template A", slug=chart_record.slug, source="owid")

        result: list[ChartAndTemplate] = self.charts_and_tmps_service.list_charts_with_templates()

        assert len(result) == 1
        x = result[0]
        assert x.chart.chart_id == chart_record.chart_id
        assert x.template_id == template.id
        assert x.template_title == template.title


class TestListChartsWithoutTemplates(TestSetup):
    """Tests for list_charts_without_templates function."""

    def test_list_charts_without_templates(self) -> None:
        chart_record = self.service.create(slug="test-chart", title="Test Chart", is_published=True, max_time=2024)

        result: list[OwidChartRecord] = self.charts_and_tmps_service.list_charts_without_templates()

        assert len(result) == 1
        x = result[0]
        assert x.chart_id == chart_record.chart_id


class TestListAll(TestSetup):
    """Tests for list_all_charts function."""

    def test_returns_chart_without_template(self) -> None:
        chart_record = self.service.create(slug="test-chart", title="Test Chart", is_published=True, max_time=2024)

        result: list[ChartAndTemplate] = self.charts_and_tmps_service.list_all_charts()

        assert len(result) == 1
        x = result[0]
        assert x.chart.chart_id == chart_record.chart_id
        assert x.template_id is None
        assert x.template_title is None
