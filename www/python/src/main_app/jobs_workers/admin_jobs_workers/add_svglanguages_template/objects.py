"""
Objects for add_svglanguages_template worker.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ....jobs.shared_objects import STATUS_LITERAL, OneStep, OneItem, SharedworkerObject


@dataclass
class InfoSteps:
    load_template_text: OneStep = field(default_factory=OneStep)
    generate_template_text: OneStep = field(default_factory=OneStep)
    add_template_text: OneStep = field(default_factory=OneStep)
    save_new_text: OneStep = field(default_factory=OneStep)


@dataclass
class TemplateInfo(OneItem):
    """Holds all state for a single template being processed."""

    template_id: int = field(default_factory=int)
    template_title: str = field(default_factory=str)
    status: STATUS_LITERAL = "pending"
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    steps: InfoSteps = field(default_factory=InfoSteps)

    # Internal temporary state
    _template_text: str = field(default_factory=str)
    _new_text: str = field(default_factory=str)
    _text: str = field(default_factory=str)

    error: str | None = None


@dataclass
class AddSvgLanguagesWorkerObject(SharedworkerObject):
    pages_processed: list[TemplateInfo] = field(default_factory=list)
    pages_success: list[TemplateInfo] = field(default_factory=list)
    pages_skipped: list[TemplateInfo] = field(default_factory=list)
    pages_failed: list[TemplateInfo] = field(default_factory=list)

    def update_status(self, info: TemplateInfo) -> None:
        """ """
        self.summary.processed += 1
        if info.status in ["pending", "running"]:
            info.status = "completed"

        if info.status == "skipped":
            self.pages_skipped.append(info)

        elif info.status == "success":
            self.pages_success.append(info)

        elif info.status == "failed":
            self.pages_failed.append(info)

        else:
            self.pages_processed.append(info)


__all__ = [
    "AddSvgLanguagesWorkerObject",
]
