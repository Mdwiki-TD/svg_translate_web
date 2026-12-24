"""OWID Charts public routes."""

from __future__ import annotations

import logging

from flask import (
    Blueprint,
    render_template,
)

from ....database import db_session
from ....database.services import ChartsAndTemplatesDbService  # , OwidChartsDbService
from ....database.services.owid.charts_and_templates_service import ChartAndTemplate
from ...base import BaseMethodView, BaseViewsRegistrar, RouteResponse

logger = logging.getLogger(__name__)


class OwidChartsIndexView(BaseMethodView):
    """View to display a list of all published OWID charts."""

    def __init__(self) -> None:
        # self.owid_charts_service = OwidChartsDbService(session=db_session)
        self.charts_and_tmps_service = ChartsAndTemplatesDbService(session=db_session)

    def get(self) -> RouteResponse:
        """Render the published charts page."""
        # charts = self.owid_charts_service.list_published_charts()
        charts = []
        try:
            charts_with_templates: list[ChartAndTemplate] = self.charts_and_tmps_service.list_all_charts()
            charts = [x.to_dict_joined() for x in charts_with_templates if x.chart.is_published]

            logger.info(f"Public charts page: {len(charts)} published")

        except Exception as e:
            logger.error(f"Error while querying charts and templates: {e}")

        return render_template(
            "owid_charts/index.html",
            charts=charts,
        )


class OwidChartsAllView(BaseMethodView):
    """View to display ALL charts (including unpublished) for debugging."""

    def __init__(self) -> None:
        # self.owid_charts_service = OwidChartsDbService(session=db_session)
        self.charts_and_tmps_service = ChartsAndTemplatesDbService(session=db_session)

    def get(self) -> RouteResponse:
        """Render the all charts page."""
        # charts = self.owid_charts_service.list_charts()
        charts_with_templates = []
        try:
            charts_with_templates: list[ChartAndTemplate] = self.charts_and_tmps_service.list_all_charts()
        except Exception as e:
            logger.error(f"Error while querying charts and templates: {e}")

        charts = [x.to_dict_joined() for x in charts_with_templates]
        logger.info(f"All charts page: {len(charts)} total charts")
        return render_template(
            "owid_charts/all_charts.html",
            charts=charts,
        )


class OwidChartsRoutes(BaseViewsRegistrar):
    """Registrar class to bind public OWID charts MethodViews to a Blueprint."""

    NAME = "owid_charts"
    URL_PREFIX = "/owidcharts"

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register public OWID charts URL rules on the provided blueprint."""
        bp.add_url_rule("/", view_func=OwidChartsIndexView.as_view("index"))
        bp.add_url_rule("/all", view_func=OwidChartsAllView.as_view("all_charts"))


__all__ = [
    "OwidChartsRoutes",
]
