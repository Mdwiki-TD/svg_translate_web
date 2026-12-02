"""
Objects for fix_nested_jobs worker.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ....jobs.shared_objects import STATUS_LITERAL, SharedworkerObject, StageDetail


@dataclass
class Stages:
    download: StageDetail = field(
        default_factory=lambda: StageDetail(
            name="download",
            message="Downloading files",
        )
    )
    analyze: StageDetail = field(
        default_factory=lambda: StageDetail(
            name="analyze",
            message="Analyzing nested tags",
        )
    )
    fix: StageDetail = field(
        default_factory=lambda: StageDetail(
            name="fix",
            message="Fixing nested tags",
        )
    )
    verify: StageDetail = field(
        default_factory=lambda: StageDetail(
            name="verify",
            message="Verifying fixes",
        )
    )
    upload: StageDetail = field(
        default_factory=lambda: StageDetail(
            name="upload",
            message="Uploading fixed files",
        )
    )


@dataclass
class FileResult:
    status: STATUS_LITERAL = "pending"
    path: str | Path | None = None
    error: str | None = None
    success: bool | None = None
    nested_tags_before: int = 0
    nested_tags_after: int = 0
    nested_tags_fixed: int = 0


@dataclass
class FixNestedJobsWorkerObject(SharedworkerObject):
    job_id: int | None = None
    note: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    filename: str | None = None
    file_result: FileResult = field(default_factory=FileResult)
    stages: Stages = field(default_factory=Stages)


__all__ = [
    "FixNestedJobsWorkerObject",
    "StageDetail",
    "Stages",
    "FileResult",
]
