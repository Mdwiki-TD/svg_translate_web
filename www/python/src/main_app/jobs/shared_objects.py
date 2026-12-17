"""Shared objects for job workers."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Literal

logger = logging.getLogger(__name__)

STATUS_LITERAL = Literal[
    "cancelled",
    "completed",
    "created",
    "failed",
    "pending",
    "running",
    "skipped",
    "success",
    "updated",
    "uploaded",
]

OUTCOME_STATUS = Literal[
    "changed",
    "completed",
    "created",
    "error",
    "failed",
    "missing",
    "pending",
    "running",
    "skipped",
    "updated",
]


@dataclass
class SharedMapToJson:
    def to_json(self) -> dict[str, Any]:
        """
        Converts the dataclass instance back to its original dictionary format.
        """
        return asdict(self)


@dataclass
class Summary(SharedMapToJson):
    changed: int = 0
    errors: int = 0
    failed: int = 0
    processed: int = 0
    skipped: int = 0
    success: int = 0
    total: int = 0


# ===============================
# Stages
# ===============================


@dataclass
class MsgStatusDetail(SharedMapToJson):
    status: str = "pending"
    msg: str = ""

    def _update(self, status: str, msg: str | None = None) -> None:
        self.status = status
        if msg:
            self.msg = msg

    def failed(self, msg: str | None = None) -> None:
        self._update("failed", msg)

    def skipped(self, msg: str | None = None) -> None:
        self._update("skipped", msg)

    def completed(self, msg: str | None = None) -> None:
        self._update("completed", msg)

    def success(self, msg: str | None = None) -> None:
        self._update("success", msg)


@dataclass
class StageDetail(MsgStatusDetail):
    name: str = ""
    status: STATUS_LITERAL = "pending"
    message: str = ""
    data: Any = None

    def failed(self, message: str) -> None:
        self.status = "failed"
        self.message = message

    def skipped(self, message: str) -> None:
        self.status = "skipped"
        self.message = message

    def _update(self, status: STATUS_LITERAL, message: str) -> None:
        if status:
            self.status = status
        if message:
            self.message = message


# ===============================
# Steps
# ===============================


@dataclass
class OneStep:
    result: bool | None = None
    msg: str | None = None
    newrevid: int = 0


@dataclass
class StepInfo:
    success: bool | None = None
    before: str | int | None = None
    after: str | int | None = None

    def _update_if_diff(self, after: str | int | None) -> None:
        if after and self.before != after:
            self.after = after


@dataclass
class StepResult:
    result: bool | None = None
    msg: str = ""
    details: dict[str, Any] | None = None

    def _update(
        self,
        result: bool | None = None,
        msg: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        self.result = result

        if msg:
            self.msg = msg

        if details:
            self.details = details

    def skipped(self, details: dict[str, Any] | None = None) -> None:
        self.result = None
        self.msg = "skipped"
        if details:
            self.details = details

    def failed(self) -> None:
        self.result = False
        self.msg = "failed"

    def success(self) -> None:
        self.result = True
        self.msg = "success"


# ===============================
# Items / Files / Titles
# ===============================


@dataclass
class OneItem(MsgStatusDetail):
    title: str = ""
    msg: str = ""
    status: STATUS_LITERAL = "pending"

    @property
    def prefixed_file_title(self) -> str:
        # titles are stored without the namespace prefix, the description page needs `File:`
        file_name = self.title.strip()
        if not file_name:
            return file_name

        if not file_name.startswith("File:"):
            file_name = "File:" + file_name

        return file_name


@dataclass
class UpdaterOutcome(SharedMapToJson):
    """Result of running the updater on one page."""

    title: str = ""
    status: OUTCOME_STATUS = "pending"
    msg: str = ""
    newrevid: int = 0
    error_data: dict[str, Any] = field(default_factory=dict)


# ===============================
# Workers
# ===============================


@dataclass
class WorkerMapping(SharedMapToJson):
    note: str | None = None
    status: STATUS_LITERAL = "pending"
    job_id: int = 0

    started_at: str = field(default_factory=lambda: datetime.now().isoformat())
    completed_at: str | None = None
    cancelled_at: str | None = None
    last_update: str | None = ""
    failed_at: str | None = None
    final_status_updated: bool | None = None

    errors: list[dict[str, Any]] = field(default_factory=list)
    args: dict[str, Any] = field(default_factory=dict)

    error: str | None = None
    error_type: str | None = None

    def failed(self, error: str = "", error_type: str = "error") -> None:
        self.status = "failed"
        self.failed_at = datetime.now().isoformat()
        if error:
            self.errors.append({"error": error, "error_type": error_type})


@dataclass
class SharedworkerObject(WorkerMapping):
    summary: Summary = field(default_factory=Summary)

    pages_processed: list[UpdaterOutcome | Any] = field(default_factory=list)
    pages_missing: list[UpdaterOutcome | Any] = field(default_factory=list)
    pages_skipped: list[UpdaterOutcome | Any] = field(default_factory=list)
    pages_updated: list[UpdaterOutcome | Any] = field(default_factory=list)
    pages_failed: list[UpdaterOutcome | Any] = field(default_factory=list)
    pages_success: list[UpdaterOutcome | Any] = field(default_factory=list)
    args: dict[str, Any] = field(default_factory=dict)

    def update_status(self, info: UpdaterOutcome | OneItem) -> None:
        self.summary.processed += 1

        if info.status in ["pending", "running"]:
            info.status = "completed"

        if info.status == "updated":
            self.pages_updated.append(info)

        elif info.status == "missing":
            self.pages_missing.append(info)

        elif info.status == "skipped":
            self.pages_skipped.append(info)

        elif info.status == "failed":
            self.pages_failed.append(info)

        else:
            self.pages_processed.append(info)


__all__ = [
    "OneItem",
    "OneStep",
    "OUTCOME_STATUS",
    "SharedMapToJson",
    "SharedworkerObject",
    "StageDetail",
    "STATUS_LITERAL",
    "StepInfo",
    "StepResult",
    "Summary",
    "UpdaterOutcome",
    "WorkerMapping",
]
