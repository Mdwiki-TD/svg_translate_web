"""
Worker module for update_wikitext.
"""

from __future__ import annotations

import logging

from ....app_services.new_wikitext import SvgFilesCollector
from ....clients.api_services import MwClientPage
from ....database import SESSION_VAR
from ....database.services import ChartsAndTemplatesDbService, TemplateDbService
from ....jobs import BaseObjectsJobWorker, JobsRunner
from .files_processor import UpdateWikiTextProcessor
from .objects import ProcessingFileInfo, UpdateFilesWikiTextObject

logger = logging.getLogger(__name__)


class UpdateFilesWikiTextWorker(BaseObjectsJobWorker[UpdateFilesWikiTextObject]):
    """
    Worker for update_wikitext.
    Steps:
        1. extract_text: load template wikitext using ExtractText.extract_text_step()
        2. extract_titles: get all files names from wikitext into self.titles using SvgFilesCollector.get_titles(text)
        3. get template `author_citation` using `self.files_processor.author_citation = self._get_author_citation(template)`
        4. run process_titles with self.titles.
    """

    JOB_TYPE = "update_wikitext"

    def __init__(
        self,
        data: JobsRunner,
        session: SESSION_VAR | None = None,
        template_service: TemplateDbService | None = None,
        charts_and_tmps_service: ChartsAndTemplatesDbService | None = None,
        files_processor: UpdateWikiTextProcessor | None = None,
    ) -> None:
        super().__init__(data, session=session)
        self.title = self.args.get("template_name") or ""
        self.titles: list[str] = []

        self.files_processor = files_processor or UpdateWikiTextProcessor(
            site=self._site,  # pyright: ignore[reportArgumentType]
        )

        self.template_service = template_service or TemplateDbService(session=self.session)
        self.charts_and_tmps_service = charts_and_tmps_service or ChartsAndTemplatesDbService(session=self.session)

    def create_result(self) -> UpdateFilesWikiTextObject:
        """Create and return the specific result object instance."""
        return UpdateFilesWikiTextObject(
            job_id=self.job_id,
            args=self.args,
        )

    def _extract_titles_step(self) -> bool:
        self.titles = SvgFilesCollector.get_titles(self.text, with_prefix=True)

        if not self.titles:
            self.result.status = "failed"
            return False

        return True

    def _extract_text_step(self) -> bool | None:
        # {"success": False | True, "text": "", "error": None | "error"}
        logger.info(f"Extracting wikitext for: {self.title}")
        if not self.title:
            logger.error("No title found")
            self.log_errors("No title found")
            return False

        try:
            text = MwClientPage(self.title, self.site).get_text()
        except Exception:
            logger.exception(f"Failed to fetch wikitext for title: {self.title}")
            self.log_errors("Failed to fetch wikitext")
            return False

        if not text:
            logger.error(f"No wikitext found for title: {self.title}")
            self.log_errors("No wikitext found")
            return False

        self.text = text
        return True

    def process_titles(self, titles: list[str]) -> None:
        per_item = self.get_priority(len(titles))

        for n, file in enumerate(titles, start=1):
            if self.is_cancelled():
                break

            logger.info("Job %s: Processing %d/%d: %s", self.job_id, n, len(titles), file)

            file_info = ProcessingFileInfo(title=file)

            ok = self.files_processor.process_one_item(file_info)
            self.result.update_status(file_info)

            if ok and self.check_cancel_db_periodic():
                logger.info("Job %s: Cancelled due to periodic check", self.job_id)
                break

            if n == 1 or n % per_item == 0:
                self.save_progress()

    def process(self) -> UpdateFilesWikiTextObject:
        """Execute the full pipeline."""
        if not self._check_site():
            return self.result

        # update site after calling _check_site
        if self.site is None:
            raise ValueError("Site is not set")

        self.files_processor.site = self.site
        if not self.title:
            logger.error("No title found")
            self.result.status = "failed"
            return self.result

        self.result.title = self.title

        # ----------------------------------------------
        # Stage 1: Extract Text
        self.save_progress()

        if not self._extract_text_step():
            self.result.status = "failed"
            return self.result

        # ----------------------------------------------
        # Stage 2: Extract Titles
        if not self._extract_titles_step():
            self.result.status = "failed"
            return self.result

        self.result.summary.total = len(self.titles)
        self.save_progress()

        logger.info("Job %s: Found %d File.", self.job_id, self.result.summary.total)

        # ----------------------------------------------
        # Stage 3: Get template and template author_citation
        template = self.template_service.get_template_by_title(self.title)

        self.files_processor.author_citation = self.charts_and_tmps_service.get_author_citation(template) or ""
        # ----------------------------------------------
        # Stage 4: Extract Titles
        self.process_titles(self.titles)

        return self.result


__all__ = [
    "UpdateFilesWikiTextWorker",
]
