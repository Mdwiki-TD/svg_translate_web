"""Public JSON API routes exposed as MethodView classes."""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, jsonify

from ....clients.api_services.files_service import FilesService
from ....database import db_session
from ....database.models import TemplateRecord
from ....database.services import (
    ChartAndTemplate,
    ChartsAndTemplatesDbService,
    OwidChartsDbService,
    TemplateDbService,
    ViewsDbService,
)
from ...base import BaseMethodView, BaseViewsRegistrar

logger = logging.getLogger(__name__)


class TemplatesListView(BaseMethodView):
    """View to list templates with an aggregate summary as JSON."""

    def __init__(self) -> None:
        self.templates_service = TemplateDbService(session=db_session)

    def get(self, filter: str = ""):
        """Return templates and summary counts as JSON."""
        try:
            templates: list[TemplateRecord] = self.templates_service.all_templates()
        except Exception as e:
            logger.exception("Failed to fetch templates: %s", str(e))
            templates = []

        data: list[dict[str, Any]] = []
        with_main_file = 0
        with_last_world_file = 0
        with_last_world_year = 0
        with_source = 0

        if filter == "has_file":
            templates = [x for x in templates if x.main_file]

        # Single-pass loop to build data and summary
        for t in templates:
            data.append(t.to_json())

            if t.main_file:
                with_main_file += 1

            if t.last_world_file is not None:
                with_last_world_file += 1

            if t.last_world_year is not None:
                with_last_world_year += 1

            if t.source:
                with_source += 1

        total = len(templates)
        summary = {
            "total": total,
            "with_main_file": with_main_file,
            "with_last_world_file": with_last_world_file,
            "with_last_world_year": with_last_world_year,
            "with_source": with_source,
        }

        return jsonify({"summary": summary, "data": data})


class TemplatesMismatchedYearsView(BaseMethodView):
    """View to list templates whose years mismatch their charts."""

    def __init__(self) -> None:
        self.templates_service = TemplateDbService(session=db_session)

    def get(self):
        """Return mismatched-year templates as JSON."""
        try:
            templates = self.templates_service.list_templates_mismatched_years()
            data = [t.to_json() for t in templates]
        except Exception as e:
            logger.exception(e)
            return jsonify({"error": str(e)}), 500

        return jsonify({"data": data})


class TemplatesNeedUpdateListView(BaseMethodView):
    """View to list templates that need a year update."""

    def __init__(self) -> None:
        self.views_service = ViewsDbService(session=db_session)

    def get(self):
        """Return templates needing an update as JSON."""
        templates = self.views_service.list_templates_need_update()

        data = [t.to_json() for t in templates]

        return jsonify({"data": data})


class FileLanguagesView(BaseMethodView):
    """View to return the languages available for a single file."""

    def get(self, file_name: str):
        """Return the language list for ``file_name`` as JSON."""
        files_service = FilesService()
        result = files_service.get_file_languages(file_name)
        error = result.error
        langs = result.langs or []
        if error or not langs:
            return jsonify({"error": error or "No languages found"}), 404
        return jsonify(langs)


class OwidChartsListView(BaseMethodView):
    """View to list OWID charts, optionally filtered by template."""

    def __init__(self) -> None:
        self.owid_charts_service = OwidChartsDbService(session=db_session)
        self.charts_and_tmps_service = ChartsAndTemplatesDbService(session=db_session)

    def get(self, template_filter: str = ""):
        """Return charts and summary counts as JSON."""
        charts_with_templates = []
        try:
            charts_with_templates: list[ChartAndTemplate] = self.charts_and_tmps_service.list_all_charts()
        except Exception as e:
            logger.error(f"Error while querying charts and templates: {e}")

        charts_data: list[dict[str, Any]] = [x.to_dict_joined(template_filter) for x in charts_with_templates]
        summary = ChartAndTemplate.make_charts_summary(charts_with_templates)
        data = [x for x in charts_data if x]

        results = {
            "summary": summary,
            "selected_template": template_filter,
            "data": data,
        }
        return jsonify(results)


class ApiRoutes(BaseViewsRegistrar):
    """Registrar class to bind public API MethodViews to a Blueprint."""

    NAME = "api"
    URL_PREFIX = "/api"

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register public API URL rules on the provided blueprint."""
        templates_view = TemplatesListView.as_view("templates_list")
        bp.add_url_rule("/templates", view_func=templates_view)
        bp.add_url_rule("/templates/<string:filter>", view_func=templates_view)

        bp.add_url_rule(
            "/templates-mismatched-years",
            view_func=TemplatesMismatchedYearsView.as_view("templates_mismatched_years_list"),
        )
        bp.add_url_rule(
            "/templates-need-update",
            view_func=TemplatesNeedUpdateListView.as_view("templates_need_update_list"),
        )

        owid_view = OwidChartsListView.as_view("owid_charts_list")
        bp.add_url_rule("/owidcharts/", view_func=owid_view)
        bp.add_url_rule("/owidcharts/<string:template_filter>", view_func=owid_view)

        bp.add_url_rule("/languages/<path:file_name>", view_func=FileLanguagesView.as_view("file_languages"))


__all__ = [
    "ApiRoutes",
]
