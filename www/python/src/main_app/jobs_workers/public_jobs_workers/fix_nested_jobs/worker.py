"""
Worker module for fix_nested_jobs.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from ....api_services import FilesService
from ....api_services.files_service import UploadService
from ....jobs.base_worker import BaseObjectsJobWorker
from ....jobs.objects import JobsRunner
from ....services.copysvg_wrapper import NestedStructureService
from .objects import FileResult, FixNestedJobsWorkerObject, StageDetail

logger = logging.getLogger(__name__)


class FixNestedJobsProcessor(BaseObjectsJobWorker[FixNestedJobsWorkerObject]):
    """
    Orchestrates the pipeline for fixing nested tags in SVG files.
    """

    JOB_TYPE = "fix_nested_jobs"

    def __init__(
        self,
        data: JobsRunner,
        files_service: FilesService | None = None,
        upload_service: UploadService | None = None,
        fix_nested_processer: NestedStructureService | None = None,
    ) -> None:
        super().__init__(data)
        self.upload_limit = self.args.get("upload_limit") or 0

        self.filename = self.args.get("filename") or ""
        self.file_path: Path | None = None
        self.files_service = files_service if files_service is not None else FilesService()
        self.upload_service = upload_service if upload_service is not None else UploadService(self._site)  # pyright: ignore[reportArgumentType]
        self.fix_nested_processer = fix_nested_processer if fix_nested_processer is not None else NestedStructureService(
            strategy="flatten",
        )

    def create_result(self) -> FixNestedJobsWorkerObject:
        """Create and return the specific result object instance."""
        return FixNestedJobsWorkerObject(
            job_id=self.job_id,
            args=self.args,
        )

    # ------------------------------------------------------------------
    # BaseObjectsJobWorker hooks
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Per-step
    # ------------------------------------------------------------------

    def _download_step(self, download_stage: StageDetail) -> bool | None:
        """Download SVG files from Commons."""

        if self.is_cancelled():
            download_stage.status = "cancelled"
            return False

        download_stage.status = "running"
        self.save_progress()

        temp_dir = Path(tempfile.gettempdir())

        download_result = self.files_service.download_and_save(
            title=self.filename,
            out_dir=temp_dir,
        )

        if download_result.result == "success":
            download_path = str(download_result.path)
            download_stage._update(status="success", message="Downloaded success")
            self.result.file_result = FileResult(
                success=True,
                status="success",
                path=download_path,
                error=None,
            )
            self.file_path = Path(download_path)
            return True

        download_stage.failed("Downloaded Failed")

        # Update stage message
        self.result.file_result = FileResult(
            success=False,
            status="failed",
            path=None,
            error=download_result.error or "download_failed",
        )

        self.result.status = "failed"
        return False

    def _analyze_step(self, analyze_stage: StageDetail) -> bool | None:
        """Analyze nested tags in downloaded files."""

        if self.is_cancelled():
            analyze_stage.status = "cancelled"
            return False

        analyze_stage.status = "running"
        self.save_progress()

        if not self.file_path:
            analyze_stage.skipped(message="download step Failed")
            return None

        if not self.file_path or not self.file_path.is_file():
            analyze_stage.failed("File not found")
            return False

        detect_result = self.fix_nested_processer.analyze_file(self.file_path)
        count_detect = len(detect_result)

        self.result.file_result.nested_tags_before = count_detect

        if count_detect == 0:
            analyze_stage.skipped(message="No nested tags found")
            return None

        analyze_message = f"Found {count_detect} nested tags"
        analyze_stage._update(status="success", message=analyze_message)

        return True

    def _fix_step(self, fix_stage: StageDetail) -> bool | None:
        """Fix nested tags in files."""

        if self.is_cancelled():
            fix_stage.status = "cancelled"
            return False

        fix_stage.status = "running"
        self.save_progress()

        if self.file_path is None:
            fix_stage.failed("File not found")
            return False

        fixed = self.fix_nested_processer.repair_file(self.file_path)

        self.result.file_result.nested_tags_after = fixed.len_tags_after_fix
        self.result.file_result.nested_tags_fixed = fixed.len_tags_fixed

        if fixed.success:
            fix_stage._update(status="success", message="Nested tags fixed successfully")
            return True

        fix_stage.failed("Failed to fix nested tags")

        self.result.status = "failed"
        return False

    def _verify_step(self, verify_stage: StageDetail) -> bool | None:
        """Verify that nested tags were fixed."""

        if self.is_cancelled():
            verify_stage.status = "cancelled"
            return False

        verify_stage.status = "running"
        self.save_progress()

        # self.result.file_result.nested_tags_after = verify_result.after
        # self.result.file_result.nested_tags_fixed = verify_result.fixed

        tags_fixed = self.result.file_result.nested_tags_fixed
        tags_after = self.result.file_result.nested_tags_after

        if tags_fixed == 0:
            message = "No tags were fixed"
            verify_stage.failed(message)
            self.result.status = "failed"
            return False

        if tags_after != 0:
            message = f"Fixed {tags_fixed} tag(s), but {tags_after} nested tag(s) remain"
            verify_stage.failed(message)
            self.result.status = "failed"
            return False

        message = f"Verified: {tags_fixed} tags fixed, no nested tags remain"
        verify_stage._update(status="success", message=message)
        return True

    def _upload_step(self, upload_stage: StageDetail) -> bool | None:
        """Upload fixed files to Commons."""

        if self.is_cancelled():
            upload_stage.status = "cancelled"
            return False

        upload_stage.status = "running"
        self.save_progress()

        # Check if settings upload_files option is disabled
        if self.args.get("upload_files") is False:
            upload_stage.skipped(message="Upload disabled from settings")
            return None

        # Check if form upload input is enabled
        if not bool(self.args.get("upload")):
            upload_stage.skipped(message="Upload disabled")
            return None

        if not self.site:
            upload_stage.failed("Authentication failed")
            return None

        tags_fixed = self.result.file_result.nested_tags_fixed

        summary = f"Fixed {tags_fixed} nested tag(s)"

        if self.file_path is None:
            upload_stage.failed("File not found")
            return False

        upload_result = self.upload_service.upload_svg(
            self.filename,
            self.file_path,
            summary,
        )

        if upload_result.ok:
            upload_stage._update(status="success", message="Uploaded successfully")
            return True

        message = upload_result.error or "Upload failed"

        upload_stage.failed(message)

        self.result.status = "failed"
        return False

    # ------------------------------------------------------------------
    # Public entry-point
    # ------------------------------------------------------------------

    def process(self) -> FixNestedJobsWorkerObject:
        """Execute the full pipeline."""
        if not self._check_site():
            return self.result

        # update site after calling _check_site
        if self.site is None:
            raise ValueError("Site is not set")

        self.upload_service.site = self.site

        if not self.filename:
            logger.error("No filename found")
            self.result.status = "failed"
            self.log_errors("No filename found")
            return self.result

        self.result.filename = self.filename

        # ----------------------------------------------
        result_stages = self.result.stages
        # ----------------------------------------------
        # Stage 1: Download SVG files
        self.result.file_result = FileResult()

        if not self._download_step(result_stages.download):
            result_stages.analyze._update("skipped", "download step Failed")
            result_stages.fix._update("skipped", "download step Failed")
            result_stages.verify._update("skipped", "download step Failed")
            result_stages.upload._update("skipped", "download step Failed")
            return self.result

        # ----------------------------------------------
        # Stage 2: Analyze nested tags
        if not self._analyze_step(result_stages.analyze):
            result_stages.fix._update("skipped", result_stages.analyze.message or "skipped")
            result_stages.verify._update("skipped", result_stages.analyze.message or "skipped")
            result_stages.upload._update("skipped", result_stages.analyze.message or "skipped")
            return self.result

        # ----------------------------------------------
        # Stage 3: Fix nested tags
        if not self._fix_step(result_stages.fix):
            result_stages.verify.skipped(message="fix failed")
            result_stages.upload.skipped(message="fix failed")
            return self.result

        # ----------------------------------------------
        # Stage 4: Verify fixes
        if not self._verify_step(result_stages.verify):
            result_stages.upload.skipped(message="Skipped (not fixed)")
            return self.result

        # ----------------------------------------------
        # Stage 5: Upload fixed files

        if not self._upload_step(result_stages.upload):
            return self.result

        return self.result


__all__ = [
    "FixNestedJobsProcessor",
]
