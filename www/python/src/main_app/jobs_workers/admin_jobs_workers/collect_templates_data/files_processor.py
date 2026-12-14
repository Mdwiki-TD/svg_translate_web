"""
Worker module for collecting main files for templates.

"""

from __future__ import annotations

import logging
from typing import Any

from mwclient.client import Site

from ....app_services.new_wikitext import MainTitleFinder, OwidSourceFinder, SlidersGalleryReader, SvgFilesCollector
from ....clients.owid_client import OwidClient
from ....clients.api_services import MwClientPage
from ....database import db_session
from ....database.services import (
    OwidChartsDbService,
    TemplateDbService,
)
from ....database.templates_utils import TemplateDataHelper
from ..slugs_helpers import check_slugs
from .objects import (
    CollectStepResult,
    TemplateData,
    TemplateInfos,
)

logger = logging.getLogger(__name__)


def slugify_title(title: str) -> str:
    """Derive a slug from a template title."""
    # Remove 'Template:OWID/' or 'Template:' prefix
    if title.startswith("Template:OWID/"):
        name = title[len("Template:OWID/") :]
    elif title.startswith("Template:"):
        name = title[len("Template:") :]
    else:
        name = title

    # Lowercase, replace spaces and underscores with hyphens
    slug = name.lower().replace(" ", "-").replace("_", "-")
    # Remove any other non-alphanumeric characters (except hyphens)
    slug = "".join(c for c in slug if c.isalnum() or c == "-")
    # Remove multiple hyphens
    while "--" in slug:
        slug = slug.replace("--", "-")
    slug = slug.strip("-")

    return slug


class OneFileProcessor:
    def __init__(
        self,
        job_id: int,
        site: Site,
        template_service: TemplateDbService,
        owid_charts_service: OwidChartsDbService | None = None,
    ) -> None:
        self.job_id = job_id
        self.site = site
        self.template_service = template_service
        self.owid_charts_service = owid_charts_service or OwidChartsDbService(session=db_session)

    # ------------------------------------------------------------------
    # Per-template orchestration
    # ------------------------------------------------------------------

    def _process_one_item(self, template_info: TemplateInfos, template: TemplateData) -> bool:

        logger.info(f"Job {self.job_id}: Fetching wikitext for {template.title}")
        # Fetch wikitext from Commons
        page = MwClientPage(template.title, self.site)
        wikitext = page.get_text()

        if not wikitext:
            template_info.status = "failed"
            template_info.error = "Could not fetch wikitext from Commons"
            logger.warning(f"Job {self.job_id}: Could not fetch wikitext for {template.title}")
            return False

        db_data: dict[str, Any] = {
            "main_file": None,
            "last_world_file": None,
            "last_world_year": None,
            "slug": None,
            "source": None,
            "files": None,
        }

        # ------------------
        # template_info step # 1 main_file
        try:
            # Extract main file using find_main_title
            main_file = MainTitleFinder.find_main_title(wikitext, remove_prefix=True)
            if not main_file:
                raise Exception("Could not find main file")
        except Exception as e:
            logger.error(f"Job {self.job_id}: Error while extracting main file: {e}")
            main_file = None
            template_info.steps.main_file._update(result="failed", msg=str(e))

        if main_file:
            template_info.steps.main_file._update_if_diff(new_value=main_file)

            if main_file != template.main_file:
                db_data["main_file"] = main_file

        # ------------------
        # template_info step # 2 last_world_file
        try:
            last_file = SlidersGalleryReader.find_newest_world_file(wikitext, remove_prefix=True)
            if not last_file:
                raise Exception("Could not find newest world file")
        except Exception as e:
            logger.error(f"Job {self.job_id}: Error while extracting newest world file: {e}")
            last_file = None
            template_info.steps.last_world_file._update(result="failed", msg=str(e))

        if last_file:
            template_info.steps.last_world_file._update_if_diff(new_value=last_file)

            if last_file != template.last_world_file:
                db_data["last_world_file"] = last_file

        # ------------------
        # template_info step # 2 newest_year
        try:
            newest_y = SlidersGalleryReader.find_newest_year(wikitext)
            if not newest_y:
                raise Exception("Could not find newest year")
        except Exception as e:
            logger.error(f"Job {self.job_id}: Error while extracting newest year: {e}")
            newest_y = None
            template_info.steps.newest_year._update(result="failed", msg=str(e))

        if newest_y:
            template_info.steps.newest_year._update_if_diff(new_value=str(newest_y))

            if newest_y != template.last_world_year:
                db_data["last_world_year"] = newest_y

        # ------------------
        # template_info step # 4 source
        source_step: CollectStepResult = template_info.steps.source
        try:
            source = OwidSourceFinder.find_template_source(wikitext, check_grapher=False)
            if not source:
                raise Exception("Could not find source")
        except Exception as e:
            logger.error(f"Job {self.job_id}: Error while extracting source: {e}")
            source = None
            source_step._update(result="failed", msg=str(e))

        if source:
            source_step._update_if_diff(new_value=source)
            if source != template.source:
                db_data["source"] = source

        # ------------------
        # template_info step # 5 slug
        try:
            _slug = self._load_slug(template.title, template.slug, db_data.get("source"))
            if not _slug:
                raise Exception("Could not find slug")
        except Exception as e:
            logger.error(f"Job {self.job_id}: Error while extracting slug: {e}")
            _slug = None
            template_info.steps.slug._update(result="failed", msg=str(e))

        if _slug:
            template_info.steps.slug._update_if_diff(new_value=_slug)
            if _slug != template.slug:
                db_data["slug"] = _slug

        # ------------------
        files_len = SvgFilesCollector().count_svg_files(wikitext)
        if files_len:
            template_info.steps.files._update_if_diff(new_value=str(files_len))
            if files_len != template.files:
                db_data["files"] = files_len

        # ------------------
        # update status
        if not main_file and not last_file and not newest_y and not source and not files_len:
            template_info.status = "failed"
            template_info.error = "Could not find (main file or newest world file or source) in wikitext"
            logger.warning(
                f"Job {self.job_id}: Could not find main file or newest world file or source for {template.title}"
            )
            return False

        db_data = {x: v for x, v in db_data.items() if v and v is not None}
        if not db_data:
            template_info.status = "skipped"
            template_info.error = "No changes"
            logger.info(f"Job {self.job_id}: No changes for {template.title}")
            return False

        # Update template with main file
        logger.info(
            f"Job {self.job_id}: Updating {template.title} with main_file: {main_file} "
            f"and last world file: {last_file} "
            f"and source: {source}"
        )

        return self._update_db(template, db_data, template_info)

    def _update_db(
        self,
        template: TemplateData,
        data: dict[str, Any],
        template_info: TemplateInfos,
    ) -> bool:
        try:
            self.template_service.update_template_data(template.id, data)
            template_info.status = "updated"
            return True

        except Exception as e:
            template_info.status = "failed"
            template_info.error = f"Exception: {str(e)}"
            template_info.error_type = type(e).__name__  # pyright: ignore[reportCallIssue]

            logger.exception(f"Job {self.job_id}: Error processing template {template.title}")

        return False

    def _load_slug(self, template_title: str, template_slug: str, template_source: str | None) -> str | None:
        if template_source is None:
            template_source = ""

        _slug = TemplateDataHelper.extract_slug(template_source)

        if not _slug:
            _slug = self._slugify_title(template_title)

        _slug_to_check = _slug or template_slug

        if _slug_to_check:
            # Find slug redirect
            metadata = OwidClient().fetch_grapher_metadata_raw(_slug_to_check)
            if metadata and metadata.data:
                check_slugs(_slug_to_check, metadata.data)

        if not _slug and "/grapher/" not in template_source:
            raise Exception("source url does not have /grapher/")

        return _slug

    def _slugify_title(self, template_title: str) -> str | None:
        slug = slugify_title(template_title)
        # Only assign slug if it exists in the owid_charts table
        if slug:
            try:
                if self.owid_charts_service.get_chart_by_slug(slug):
                    return slug
                return None
            except (LookupError, RuntimeError):
                return None
        return None


__all__ = [
    "OneFileProcessor",
]
