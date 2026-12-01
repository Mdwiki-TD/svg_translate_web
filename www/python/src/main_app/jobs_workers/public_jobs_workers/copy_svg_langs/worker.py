"""
Worker module for copy_svg_langs.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ....api_services.files_service import FilesService
from ....app_services.copysvg_wrapper import (
    ExtractResult,
    SvgTranslationExtractor,
)
from ....jobs.base_worker import BaseObjectsJobWorker
from ....jobs.objects import JobsRunner
from .files_worker import OneFileProcessor
from .objects import (
    CopySvgLangsWorkerObject,
    FilesProcessedItem,
    SvgLangsConfig,
)
from .steps import ExtractSteps

logger = logging.getLogger(__name__)


class CopySvgLangsWorker(BaseObjectsJobWorker[CopySvgLangsWorkerObject]):
    """
    Worker for copying SVG translations from a main file to its versions.
    """

    JOB_TYPE = "copy_svg_langs"

    def __init__(
        self,
        data: JobsRunner,
        *,
        files_service: FilesService | None = None,
    ) -> None:
        super().__init__(data)
        self.title = self.args["title"].strip() if self.args.get("title") else ""
        self.manual_main_title = self.args["manual_main_title"].strip() if self.args.get("manual_main_title") else None

        self.config = self._load_config(self.args)
        self.text: str = ""
        self.main_title: str = ""
        self.main_title_info: FilesProcessedItem | None = None
        self.titles: list[str] = []

        self.files_service = files_service or FilesService()
        self.files_processor = OneFileProcessor(
            self.config,
            self.files_service,
            self._site,  # pyright: ignore[reportArgumentType]
        )

    def create_result(self) -> CopySvgLangsWorkerObject:
        """Create and return the specific result object instance."""
        return CopySvgLangsWorkerObject(
            job_id=self.job_id,
            args=self.args,
        )

    def _load_config(self, args: dict[str, Any]) -> SvgLangsConfig:
        return SvgLangsConfig.load(
            title=self.title,
            args=args,
            svg_data_path=self.app_settings.paths.flask_data_dir / "svg_data",
        )

    def _extract_titles_step(self) -> bool:
        stage = self.result.stages.titles

        if self.is_cancelled():
            stage.status = "cancelled"
            return False

        stage.status = "running"
        self.save_progress()

        try:
            step_result = ExtractSteps.extract_titles(
                self.text,
                manual_main_title=self.manual_main_title,
            )

        except Exception as e:
            logger.exception("Error in stage titles")
            stage.status = "failed"
            stage.message = str(e)
            self.result.status = "failed"

            return False

        if step_result.message:
            stage.message = step_result.message

        if step_result.success and step_result.main_title:
            stage.status = "completed"

            self.main_title = step_result.main_title
            self.result.main_title = self.main_title
            self.titles = list(step_result.titles)

            self.titles.sort()

            return True

        stage.status = "failed"
        stage.message = step_result.error or "Unknown error"
        self.result.status = "failed"
        return False

    def _extract_translations_step(self) -> bool | None:
        stage = self.result.stages.translations
        stage.status = "running"
        main_title_path = self.main_title_info.file_path if self.main_title_info else None

        if not main_title_path:
            output_dir_main = self.config.output_dir_files
            main_file_download = self.files_service.download_and_save(
                title=self.main_title,
                out_dir=output_dir_main,  # pyright: ignore[reportArgumentType]
                overwrite_download=self.config.overwrite_download,
            )

            if main_file_download.result != "success" or not main_file_download.path:
                error = f"Error when downloading main file: {self.main_title}, error: {main_file_download.error}"
                logger.error(error)
                stage.status = "failed"
                stage.message = error
                self.result.status = "failed"
                return False

            main_title_path = str(main_file_download.path)

        try:
            step_result: ExtractResult = SvgTranslationExtractor().extract(
                Path(main_title_path),
            )
        except Exception as e:
            logger.exception("Error in stage translations")
            stage.status = "failed"
            stage.message = str(e)
            self.result.status = "failed"
            return False

        mapping = step_result.mapping

        new_translations = mapping.new if mapping else {}

        languages = sorted(mapping.all_languages()) if mapping else []

        self.result.translations = self._render_new_translations(new_translations, languages)
        self.result.languages = languages

        if step_result.success and mapping:
            stage.status = "completed"
            stage.message = step_result.message or f"Loaded translations from (File:{self.main_title})"
            self.files_processor.update_translations(mapping)
            return True

        stage.status = "failed"
        stage.message = step_result.error or "Unknown error"
        self.result.status = "failed"

        return False

    def _extract_text_step(self) -> bool | None:
        stage = self.result.stages.text
        stage.status = "running"

        if self.is_cancelled():
            stage.status = "cancelled"
            return False

        try:
            step_result = ExtractSteps.extract_text_step(
                self.title,  # pyright: ignore[reportArgumentType]
                self.site,
            )
        except Exception as e:
            logger.exception("Error in stage text")
            stage.status = "failed"
            stage.message = str(e)
            self.result.status = "failed"
            return False

        if step_result.success and step_result.text:
            stage.status = "completed"
            stage.message = "Text extracted successfully"
            self.text = step_result.text
            return True

        stage.status = "failed"
        stage.message = step_result.error or "Unknown error"
        self.result.status = "failed"

        return False

    def _process_main_title_step(self) -> bool:
        """Download the main SVG and update its description-page Svg lang template only."""
        title_info = FilesProcessedItem(title=self.main_title)
        self.main_title_info = title_info

        title_info.steps.nested._update(result=None, msg="skipped")
        title_info.steps.translations._update(result=None, msg="skipped")
        title_info.steps.inject._update(result=None, msg="skipped")
        title_info.steps.upload._update(result=None, msg="skipped")

        downloaded_path = self.files_processor._step_download(title_info)
        if downloaded_path:
            title_info.file_path = downloaded_path
            self.files_processor._step_update_langs(title_info)
        else:
            title_info.steps.update_langs._update(result=None, msg="skipped - download failed")

        self.update_status(title_info)
        return bool(downloaded_path)

    def _process_one_item(self, title_info: FilesProcessedItem, main_title: str) -> bool:
        return self.files_processor.process_one_item(title_info, main_title)

    def _render_new_translations(self, translations: dict[str, Any], languages: list[str]) -> list[dict[str, str]]:
        data = []

        for en, row in translations.items():
            # empty data
            if not row:
                continue
            item = {"en": en}
            for lang in languages:
                item[lang] = row.get(lang, "")
            data.append(item)

        return data

    # ------------------

    def process_titles(self, title_to_work: list[str]) -> None:
        processfiles_stage = self.result.stages.processfiles
        processfiles_stage.status = "running"

        per_item = self.get_priority(len(title_to_work))

        for n, title in enumerate(title_to_work, start=1):
            processfiles_stage.message = f"Processing files {n}/{len(title_to_work)}"
            logger.info("Job %s: Processing title %d/%d: %s", self.job_id, n, len(title_to_work), title)

            if self.is_cancelled():
                logger.info("Job %s: Cancellation detected, stopping.", self.job_id)
                processfiles_stage.status = "cancelled"
                break

            title_info = FilesProcessedItem(title=title)

            ok = self._process_one_item(title_info, self.main_title)

            if title_info.is_mapping_merged:
                self.result.mapping_mereged += 1

            self.update_status(title_info)

            if ok and self.check_cancel_db_periodic():
                logger.info("Job %s: Cancelled due to periodic check", self.job_id)
                break

            # Save progress after check for cancellation
            if n == 1 or n % per_item == 0:
                self.save_progress()

        if processfiles_stage.status in ["pending", "running"]:
            processfiles_stage.status = "completed"

    # ------------------
    # Public API
    # ------------------

    def process(self) -> CopySvgLangsWorkerObject:
        """Execute the full pipeline."""
        if not self._check_site():
            return self.result

        # update site after calling _check_site
        if self.site is None:
            raise ValueError("Site is not set")

        if not self._validate_user_permissions():
            # check if user has autopatrol right
            return self.result

        self.files_processor.site = self.site
        self.files_processor.upload_service.site = self.site

        if not self.title:
            logger.error("No title found")
            self.result.status = "failed"
            return self.result

        self.result.title = self.title
        # ----------------------------------------------
        # Stage 1: Extract Text

        self.save_progress()

        if not self._extract_text_step():
            return self.result

        # ----------------------------------------------
        # Stage 2: Extract Titles
        # extract titles runs before extract_translations because it returns self.main_title
        # which is used in extract_translations

        if not self._extract_titles_step():
            return self.result

        # ----------------------------------------------
        # Process the main file: download and update Svg lang only.

        title_to_work = [
            title for title in self.titles
            if title.removeprefix("File:") != self.main_title.removeprefix("File:")
        ]
        title_to_work = self._apply_limits(title_to_work, self.config.limit_items)
        self.result.summary.total = len(title_to_work) + 1

        if not self._process_main_title_step():
            return self.result

        # ----------------------------------------------
        # Stage 3: Extract Translations

        if not self._extract_translations_step():
            return self.result

        self.process_titles(title_to_work)

        return self.result

    def after_run(self) -> None:

        if self.config.merge_mapping_all_files:
            # save mapping to file
            self.files_processor.save_mapping(self.job_id)

        super().after_run()

    def update_status(self, info: FilesProcessedItem) -> None:
        self.result.summary.processed += 1

        if info.status in ["pending", "running"]:
            info.status = "completed"

        if info.status == "success":
            self.result.files_success.append(info)

        elif info.status == "skipped":
            self.result.files_skipped.append(info)

        elif info.status == "failed":
            self.result.files_failed.append(info)
        else:
            self.result.files_processed.append(info)


__all__ = [
    "CopySvgLangsWorker",
]
