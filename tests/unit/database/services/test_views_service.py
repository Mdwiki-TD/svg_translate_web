from __future__ import annotations

import pytest
from src.main_app.database.models.owid_charts import OwidChartRecord
from src.main_app.database.models.templates import TemplateRecord
from src.main_app.database.services import OwidChartsDbService, TemplateDbService
from src.main_app.database.services.views_service import ViewsDbService


@pytest.fixture
def chart_template_records(sqlite_db_session) -> tuple[OwidChartRecord, TemplateRecord]:
    chart_record = OwidChartsDbService(session=sqlite_db_session).create(
        slug="chart-a",
        title="Chart A",
        max_time=2024,
        owid_variable_id=123,
    )
    template_record = TemplateDbService(session=sqlite_db_session).create(
        title="Template A",
        slug="chart-a",
        last_world_year=2023,
        source="owid",
    )
    return chart_record, template_record


class TestViewsService:
    @pytest.fixture(autouse=True)
    def setup(self, sqlite_db_session) -> None:
        self.service = ViewsDbService(session=sqlite_db_session)

    def test_list_templates_need_update_returns_records(
        self, chart_template_records: tuple[OwidChartRecord, TemplateRecord]
    ) -> None:
        chart_record, template_record = chart_template_records

        result = self.service.list_templates_need_update()

        assert len(result) == 1
        assert result[0].template_id == template_record.id
        assert result[0].template_title == template_record.title
        assert result[0].slug == chart_record.slug

    def test_list_templates_need_update_returns_empty_list(self) -> None:
        assert self.service.list_templates_need_update() == []
