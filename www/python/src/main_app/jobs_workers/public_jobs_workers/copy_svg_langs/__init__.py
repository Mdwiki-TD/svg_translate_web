from __future__ import annotations

from .files_worker import OneFileProcessor
from .forms import CopySvgLangsForm
from .objects import FilesProcessedItem, SvgLangsConfig
from .steps import ExtractText, ExtractTitles
from .worker import CopySvgLangsWorker

__all__ = [
    "CopySvgLangsWorker",
    "OneFileProcessor",
    "FilesProcessedItem",
    "SvgLangsConfig",
    "ExtractText",
    "ExtractTitles",
    "CopySvgLangsForm",
]
