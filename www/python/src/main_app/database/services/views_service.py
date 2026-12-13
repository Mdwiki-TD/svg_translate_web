from __future__ import annotations

import logging

from ..db_base import db_session
from ..models.views import TemplateNeedUpdateView
from .crud_service import SESSION_VAR

logger = logging.getLogger(__name__)


class ViewsDbService:
    def __init__(self, session: SESSION_VAR | None = None) -> None:
        self.session = session or db_session

    def list_templates_need_update(self) -> list[TemplateNeedUpdateView]:
        """Return all templates"""
        query = self.session.query(TemplateNeedUpdateView).order_by(TemplateNeedUpdateView.template_title)
        return query.all()


__all__ = [
    "ViewsDbService",
]
