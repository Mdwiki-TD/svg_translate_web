from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from ...db_base import db_session
from ...models import OwidChartRecord, TemplateRecord
from ...templates_utils import TemplateDataHelper
from ..crud_service import SESSION_VAR

logger = logging.getLogger(__name__)


@dataclass
class ChartAndTemplate:
    chart: OwidChartRecord
    template_id: int | None
    template_title: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "chart": self.chart.to_json(),
            "template_id": self.template_id,
            "template_title": self.template_title,
        }

    def to_dict_joined(self, template_filter: str = "") -> dict[str, Any]:
        data = {
            **self.chart.to_json(),
            "template_id": self.template_id,
            "template_title": self.template_title,
        }
        if not template_filter:
            return data

        if template_filter == "no_template":
            return data if self.template_id is None else {}

        if template_filter == "has_template":
            return data if self.template_id is not None else {}

        logger.error("Invalid template_filter: %s", template_filter)
        return {}

    @staticmethod
    def make_charts_summary(all_charts: list[ChartAndTemplate]) -> dict[str, Any]:

        total = len(all_charts)
        is_published = 0
        has_template = 0
        with_map_tab = 0
        with_timeline = 0
        with_source = 0

        # Single-pass loop to build data and collect summary statistics
        for c in all_charts:
            chart = c.chart
            # Update summary metrics
            if chart.is_published:
                is_published += 1

            if chart.source:
                with_source += 1

            if c.template_title:
                has_template += 1

            if chart.has_map_tab:
                with_map_tab += 1

            if chart.has_timeline:
                with_timeline += 1

        summary = {
            "total": total,
            "published": {"with": is_published, "without": total - is_published},
            "template": {"with": has_template, "without": total - has_template},
            "map_tab": {"with": with_map_tab, "without": total - with_map_tab},
            "timeline": {"with": with_timeline, "without": total - with_timeline},
            "source": {"with": with_source, "without": total - with_source},
        }

        return summary


class ChartsAndTemplatesDbService:
    def __init__(self, session: SESSION_VAR | None = None) -> None:
        self.session = session or db_session

    def list_all_charts(self) -> list[ChartAndTemplate]:
        """
        Retrieve all charts, whether they have a matching template or not (LEFT OUTER JOIN).
        If there is no matching template, template_id and template_title will be None.
        """
        query = (
            self.session.query(
                OwidChartRecord,
                TemplateRecord.id.label("template_id"),
                TemplateRecord.title.label("template_title"),
            )
            .outerjoin(TemplateRecord, TemplateRecord.slug == OwidChartRecord.slug)
            .order_by(OwidChartRecord.chart_id.asc())
        )
        result = query.all()

        return [
            ChartAndTemplate(
                chart=chart,
                template_id=template_id,
                template_title=template_title,
            )
            for chart, template_id, template_title in result
        ]

    def list_charts_with_templates(self) -> list[ChartAndTemplate]:
        """
        Retrieve charts that have a matching template only (INNER JOIN).
        """
        return [x for x in self.list_all_charts() if x.template_id is not None]

    def list_charts_without_templates(self) -> list[OwidChartRecord]:
        """
        Retrieve charts that have no matching template.
        """
        return [x.chart for x in self.list_all_charts() if x.template_id is None]

    def get_author_citation(self, template: TemplateRecord | None) -> str | None:
        """Read the OWID source citation persisted for the template's chart."""
        if template is None:
            return None

        slug = template.slug or TemplateDataHelper.extract_slug(template.source)
        if not slug:
            return None

        chart = self._get_chart_by_slug(slug)
        source = chart.source if chart else None
        if isinstance(source, str) and source.strip():
            return source.strip()

        logger.info("No stored OWID author citation found for chart %s", slug)
        return None

    def _get_chart_by_slug(self, slug: str) -> OwidChartRecord | None:
        """
        Fetch a single chart by slug.
        """
        return self.session.query(OwidChartRecord).filter(OwidChartRecord.slug == slug).first()


__all__ = [
    "ChartsAndTemplatesDbService",
]
