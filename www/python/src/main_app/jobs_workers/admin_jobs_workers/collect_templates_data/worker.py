"""
Worker module for collecting main files for templates.

"""

from __future__ import annotations

import logging

from ....clients import CategoryMembersService
from ....database import SESSION_VAR
from ....database.exceptions import DuplicateRecordError
from ....database.models import TemplateRecord
from ....database.services import (
    OwidChartsDbService,
    TemplateDbService,
    ViewsDbService,
)
from ....jobs import BaseObjectsJobWorker, JobsRunner
from .files_processor import OneFileProcessor
from .objects import (
    CollectTemplatesDataMapping,
    TemplateData,
    TemplateInfos,
)

logger = logging.getLogger(__name__)


class CollectMainFilesWorker(BaseObjectsJobWorker[CollectTemplatesDataMapping]):
    """Worker for collecting main files for templates."""

    JOB_TYPE = "collect_templates_data"

    def __init__(
        self,
        data: JobsRunner,
        session: SESSION_VAR | None = None,
        template_service: TemplateDbService | None = None,
        views_service: ViewsDbService | None = None,
        category_client: CategoryMembersService | None = None,
        owid_charts_service: OwidChartsDbService | None = None,
    ) -> None:
        super().__init__(data, session=session)
        self.template_service = template_service or TemplateDbService(session=self.session)
        self.views_service = views_service or ViewsDbService(session=self.session)
        self.owid_charts_service = owid_charts_service or OwidChartsDbService(session=self.session)

        self.update_all = str(self.args.get("update_all", "")).lower() == "true"
        self.files_processor = OneFileProcessor(
            self.job_id,
            self.site,
            self.template_service,
            self.owid_charts_service,
        )
        self.category_client = category_client or CategoryMembersService(self.site)

    def create_result(self) -> CollectTemplatesDataMapping:
        """Create and return the specific result object instance."""
        return CollectTemplatesDataMapping(
            job_id=self.job_id,
            args=self.args,
        )

    # ------------------------------------------------------------------
    # pre process step
    # ------------------------------------------------------------------
    def _fetch_and_add_new_templates(self) -> None:
        """
        Fetch templates from the category and add new ones to the database.

        Returns:
            Number of new templates added
        """
        logger.info(f"Job {self.job_id}: Fetching templates from category")
        try:
            templates: list[TemplateRecord] = self.template_service.all_templates()
        except Exception as e:
            logger.exception(f"Job {self.job_id}: Failed to fetch templates from database: {e}")
            templates = []

        existing_titles = {t.title for t in templates}

        # Get templates from category
        category_templates = self.load_category_members()

        logger.info(f"Job {self.job_id}: Found {len(category_templates)} templates in category")

        if not category_templates:
            return

        # Find new templates
        new_templates = [t for t in category_templates if t not in existing_titles]
        logger.info(f"Job {self.job_id}: Found {len(new_templates)} new templates to add")

        for n, title in enumerate(new_templates, start=1):
            if self.is_cancelled():
                logger.info(f"Job {self.job_id}: Cancellation detected during template addition.")
                break

            tmp_info = TemplateInfos(
                id=n,
                title=title,
                source="",
                status="pending",
            )
            try:
                self.template_service.add_template_data({"title": title})
                self.result.pages_added.append(tmp_info)
                logger.info(f"Job {self.job_id}: Added new template: {title}")

            except (DuplicateRecordError, ValueError) as e:
                # Template already exists (race condition)
                logger.debug(f"Job {self.job_id}: Template {title} already exists: {e}")
                # no need to count this as failed
                continue

            except Exception as e:
                logger.exception(f"Job {self.job_id}: Failed to add template {title}")
                tmp_info.error = str(e)

                self.result.pages_failed.append(tmp_info)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def load_category_members(self) -> list:
        category = "Category:Pages using gadget owidslider"
        result = self.category_client.get_category_members(
            category_title=category,
            namespace=10,
        )

        logger.info(f"Found {len(result)} pages in category {category}")

        EXCLUDED_TEMPLATES = {"template:owid", "template:owidslider"}
        category_templates = [x for x in result if x.startswith("Template:") and x.lower() not in EXCLUDED_TEMPLATES]
        return category_templates

    # ------------------------------------------------------------------
    # Per-template orchestration
    # ------------------------------------------------------------------

    def _process_one_item(self, template: TemplateData) -> bool:

        template_info = TemplateInfos.from_template(template)

        ok = self.files_processor._process_one_item(template_info, template)

        self.update_status(template_info)

        return ok

    def finish(self) -> None:
        # Update summary skipped count
        self.result.summary.skipped = len(self.result.pages_skipped)
        self.result.summary.failed = len(self.result.pages_failed)

        logger.info(
            f"Job {self.job_id} completed: {len(self.result.pages_updated)} updated, "
            f"{self.result.summary.failed} failed, "
            f"{self.result.summary.skipped} skipped"
        )

    # ------------------------------------------------------------------
    # sub public entry-point
    # ------------------------------------------------------------------

    def process_one(self, template_title: str) -> CollectTemplatesDataMapping:
        """Process a single template by title."""

        template = self.template_service.get_template_by_title(template_title)
        if not template:
            logger.error(f"Job {self.job_id}: Template '{template_title}' not found")
            self.result.summary.total = 0
            self.result.status = "failed"
            self.log_errors(f"Template '{template_title}' not found")
            self.finish()
            return self.result

        self.result.summary.total = 1

        self.save_progress()

        logger.debug(f"Job {self.job_id}: Processing single template {template.title}")

        _updated = self._process_one_item(TemplateData.from_template(template))
        if _updated:
            logger.debug(f"Job {self.job_id}: Template {template.title} updated")

        self.finish()

        return self.result

    def process_all(self) -> CollectTemplatesDataMapping:
        """Execute the collection processing logic."""
        # Step 1: Fetch new templates from category and add them
        self._fetch_and_add_new_templates()

        if self.is_cancelled():
            logger.info(f"Job {self.job_id}: Cancelled after adding templates.")
            return self.result

        # Step 2: Re-fetch all templates (including newly added)

        try:
            templates: list[TemplateRecord] = self.template_service.all_templates()
        except Exception as e:
            logger.exception(f"Job {self.job_id}: Failed to fetch templates: {e}")
            templates = []

        self.result.summary.total = len(templates)

        if self.update_all:
            tmps_to_process = templates
            logger.info(f"Job {self.job_id}: Update all mode - processing all {len(tmps_to_process)} templates")
        else:
            tmps_to_process = [t for t in templates if not (t.main_file and t.last_world_file and t.source)]
            logger.info(f"Job {self.job_id}: Found {len(templates)} templates, {len(tmps_to_process)} need processing")

        return self.start_process(tmps_to_process)

    def start_process(self, tmps_to_process: list[TemplateRecord]) -> CollectTemplatesDataMapping:

        # change TemplateRecord to TemplateData
        templates_data = [TemplateData.from_template(x) for x in tmps_to_process]

        # Sort templates by priority
        per_item = self.get_priority(len(templates_data))

        for n, template in enumerate(templates_data, start=1):
            if self.is_cancelled():
                logger.info(f"Job {self.job_id}: Cancellation detected, stopping.")
                break

            # Save progress after check for cancellation
            if n == 1 or n % per_item == 0:
                self.save_progress()

            logger.debug(f"Job {self.job_id}: Processing template {n}/{len(templates_data)}: {template.title}")

            _updated = self._process_one_item(template)

            if _updated and self.check_cancel_db_periodic():
                logger.info(f"Job {self.job_id}: Cancelled due to periodic check")
                break
        self.finish()

        return self.result

    # ------------------------------------------------------------------
    # Public entry-point
    # ------------------------------------------------------------------

    def process(self) -> CollectTemplatesDataMapping:
        """Execute the collection processing logic."""
        if not self._check_site():
            return self.result

        # update site after calling _check_site
        if self.site is None:
            raise ValueError("Site is not set")

        self.files_processor.site = self.site
        self.category_client.site = self.site

        # Single template mode: if a title arg is provided, process only that one
        if self.args.get("title"):
            return self.process_one(self.args["title"])

        if self.args.get("list_titles") == "list_templates_need_update":
            templates_to_update = self.views_service.list_templates_need_update()
            templates_to_update_titles = {x.template_title for x in templates_to_update}

            templates: list[TemplateRecord] = self.template_service.all_templates()

            tmps_to_process = [x for x in templates if x.title in templates_to_update_titles]
            self.result.summary.total = len(tmps_to_process)
            return self.start_process(tmps_to_process)

        # Default mode: process all templates
        return self.process_all()

    def update_status(self, info: TemplateInfos):
        self.result.summary.processed += 1

        if info.status in ["pending", "running"]:
            info.status = "completed"

        if info.status == "updated":
            self.result.pages_updated.append(info)

        elif info.status == "skipped":
            self.result.pages_skipped.append(info)

        elif info.status == "failed":
            self.result.pages_failed.append(info)
        else:
            self.result.pages_processed.append(info)


__all__ = [
    "CollectMainFilesWorker",
]
