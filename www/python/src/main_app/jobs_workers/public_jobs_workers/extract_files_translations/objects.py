"""
Objects for copy_svg_langs worker.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ....jobs.shared_objects import OneItem, SharedMapToJson, SharedworkerObject, StageDetail, StepResult, Summary


@dataclass
class Stages(SharedMapToJson):
    text: StageDetail = field(
        default_factory=lambda: StageDetail(
            name="text",
            message="Getting text",
        )
    )
    titles: StageDetail = field(
        default_factory=lambda: StageDetail(
            name="titles",
            message="Getting titles",
        )
    )
    processfiles: StageDetail = field(
        default_factory=lambda: StageDetail(
            name="processfiles",
            message="process Files",
        )
    )


@dataclass
class FileSteps:
    download: StepResult = field(default_factory=lambda: StepResult())
    load_mapping: StepResult = field(default_factory=lambda: StepResult())
    languages: StepResult = field(default_factory=lambda: StepResult())


@dataclass
class FilesProcessedItem(OneItem):
    file_path: str | None = None
    error: str | None = None
    steps: FileSteps = field(default_factory=lambda: FileSteps())
    is_mapping_merged: bool = False


@dataclass
class ExtractFilesTranslationsObject(SharedworkerObject):
    summary: Summary = field(default_factory=Summary)
    title: str | None = None

    stages: Stages = field(default_factory=Stages)
    mapping: dict[str, Any] = field(default_factory=dict)
    languages: list[str] = field(default_factory=list)

    files_processed: list[FilesProcessedItem] = field(default_factory=list)
    files_success: list[FilesProcessedItem] = field(default_factory=list)
    files_failed: list[FilesProcessedItem] = field(default_factory=list)

    mapping_mereged: int = 0
    note: str = ""


__all__ = [
    "StepResult",
    "FilesProcessedItem",
    "ExtractFilesTranslationsObject",
]
