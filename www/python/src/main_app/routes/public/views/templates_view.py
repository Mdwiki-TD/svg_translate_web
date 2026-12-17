"""Public templates dashboard page."""

from __future__ import annotations

import logging

from flask import (
    Blueprint,
    render_template,
)

from ....database import db_session
from ....database.services import (
    TemplateDbService,
)
from ...base import BaseMethodView

logger = logging.getLogger(__name__)


class TemplatesView(BaseMethodView):
    """View to render the public templates dashboard page."""

    NAME = "templates"
    URL_PREFIX = "/templates"

    def __init__(self) -> None:
        self.service = TemplateDbService(session=db_session)

    def get(self) -> str:
        """Render the templates dashboard page."""
        return render_template(
            "templates.html",
        )

    @classmethod
    def register(cls, bp: Blueprint) -> None:
        """Register the templates dashboard route on the blueprint."""
        bp.add_url_rule("/", view_func=cls.as_view("dashboard"))


__all__ = [
    "TemplatesView",
]
