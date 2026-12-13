"""
Worker module for cropping main files and uploading them with (cropped) suffix.
"""

from __future__ import annotations

import logging
from typing import Any

from ....clients.api_services import MediaWikiQueryService
from ....database import SESSION_VAR
from ....database.models import TemplateRecord
from ....database.services import ChartsAndTemplatesDbService, TemplateDbService
from ....jobs import BaseObjectsJobWorker, JobsRunner
from .files_processor import OneFileProcessor
from .objects import CropFileProcessingInfo, CropMainFilesWorkerObject
from .steps import CropMainFilesSteps

logger = logging.getLogger(__name__)


class CropMainFilesWorker(BaseObjectsJobWorker[CropMainFilesWorkerObject]):
    """
    Orchestrates the full pipeline for cropping SVG files and uploading them to Commons.

    Pipeline steps per file:
        1. Download  - fetch the original file from Commons
        2. Crop      - crop the SVG to its bounding-box
        3. Upload    - upload the cropped version under a new filename
        4. Update original  - add a link to the cropped file in the original file's wikitext
        5. Update template  - point the template page at the cropped file
        6. Update page      - point the content page at the cropped file
    """

    JOB_TYPE = "crop_main_files"

    def __init__(
        self,
        data: JobsRunner,
        session: SESSION_VAR | None = None,
        template_service: TemplateDbService | None = None,
        charts_and_tmps_service: ChartsAndTemplatesDbService | None = None,
    ) -> None:
        super().__init__(data, session=session)
        self.upload_limit = self.args.get("upload_limit") or 0

        self.template_service = template_service or TemplateDbService(session=self.session)

        self.exists: dict[str, Any] = {}

        self.files_processor = OneFileProcessor(
            self.job_id,
            self._site,  # pyright: ignore[reportArgumentType]
            self.args,
            charts_and_tmps_service=charts_and_tmps_service,
        )

    def create_result(self) -> CropMainFilesWorkerObject:
        """Create and return the specific result object instance."""
        return CropMainFilesWorkerObject(
            job_id=self.job_id,
            args=self.args,
        )

    # ------------------------------------------------------------------
    # Public entry-point
    # ------------------------------------------------------------------

    def process(self) -> CropMainFilesWorkerObject:
        """Execute the full pipeline."""

        if not self._check_site():
            return self.result

        templates = self._load_templates()

        self.result.summary.total = len(templates)
        logger.info("Job %s: Found %d templates with main files", self.job_id, len(templates))

        self._check_exists(templates)

        per_item = self.get_priority(len(templates))

        for n, template in enumerate(templates, start=1):
            if self.is_cancelled():
                break

            logger.info("Job %s: Processing %d/%d: %s", self.job_id, n, len(templates), template.title)

            ok = self._process_one_item(template)

            if ok and self.check_cancel_db_periodic():
                logger.info("Job %s: Cancelled due to periodic check", self.job_id)
                break

            if n == 1 or n % per_item == 0:
                self.save_progress()

        return self.result

    # ------------------------------------------------------------------
    # Initialisation helpers
    # ------------------------------------------------------------------

    def _check_exists(self, templates: list[TemplateRecord]) -> None:
        cropped_filenames = [
            CropMainFilesSteps.generate_cropped_filename(
                filename=template.last_world_file,  # pyright: ignore[reportArgumentType]
            )
            for template in templates
        ]

        exists_files = MediaWikiQueryService(self.site).is_pages_exists(cropped_filenames)

        for file in exists_files:
            self.exists[file.removeprefix("File:")] = exists_files[file]

        logger.info("self.exists: %d", len(self.exists))

        self.files_processor.exists = self.exists

    def _load_templates(self) -> list[TemplateRecord]:
        try:
            templates = self.template_service.all_templates()
        except Exception as e:
            logger.exception("Failed to fetch templates: %s", str(e))
            templates = []

        _templates = [t for t in templates if t.last_world_file]
        return self._apply_limits(_templates, self.upload_limit)

    # ------------------------------------------------------------------
    # Per-template orchestration
    # ------------------------------------------------------------------
    def _process_one_item(self, template: TemplateRecord) -> bool:
        file_info = CropFileProcessingInfo.from_template(template)
        ok = self.files_processor.process_one_item(file_info, template)

        self.update_status(file_info)
        return ok

    def update_status(self, info: CropFileProcessingInfo) -> None:
        self.result.summary.processed += 1

        if info.status in ["pending", "running"]:
            info.status = "completed"

        if info.status == "updated":
            self.result.pages_updated.append(info)

        elif info.status == "uploaded":
            self.result.pages_uploaded.append(info)

        elif info.status == "skipped":
            self.result.pages_skipped.append(info)

        elif info.status == "failed":
            self.result.pages_failed.append(info)
        else:
            self.result.pages_processed.append(info)

        if info.steps.crop.result is True:
            self.result.summary.cropped += 1


__all__ = [
    "CropMainFilesWorker",
]
