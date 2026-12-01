"""Service layer for the Toolforge jobs pages. Flask-free.

The HTTP calls live in ToolforgeJobsService; this module only shapes the
results for the pages and the job actions (show, logs, restart, delete).
Response shapes follow the Toolforge OpenAPI spec (see toolforge_api_types.py).
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

import requests
from dacite import DaciteError

from ...api_services.clients import ToolforgeJobsService
from ...api_services.clients.toolforge.toolforge_jobs_api_service import JobListResponse
from ...api_services.clients.toolforge.toolforge_jobs_api_service import ToolforgeApiError
from .toolforge_jobs_forms import (
    JOB_NAME_MAX_LENGTH,
    JOB_NAME_PATTERN,
    build_job_payload,
    jobs_to_yaml,
    parse_jobs_yaml,
    raw_from_form,
)
from ...api_services.clients.toolforge.toolforge_api_types import Image
from .toolforge_jobs_mapping import (
    DEFAULT_LOG_LINES,
    MAX_LOG_LINES,
    JobFormPage,
    STATUS_RANK,
    JobActionResult,
    JobDetailPage,
    JobFormPage,
    JobLogsPage,
    JobsLoadPage,
    JobsPage,
    LoadEntry,
)
from .toolforge_mapping import (
    ImagesPage,
    Message,
    QuotasPage,
)

logger = logging.getLogger(__name__)

# Failures a page turns into flash messages instead of raising. DaciteError is raised when
# the API answers with a shape that toolforge_api_types does not expect.
_API_ERRORS = (requests.RequestException, ValueError, OSError, DaciteError)

# Toolforge API message levels mapped to flash categories.
_LEVEL_TO_CATEGORY = {
    "info": "info",
    "warning": "warning",
    "error": "danger",
}

LOG_FILE_STREAMS = ("stdout", "stderr")
ALLOWED_LOG_SUFFIXES = {".out", ".err", ".log"}
MAX_LOG_BYTES = 1_000_000  # only the end of a log file is read


class JobsPageServiceHelpers:
    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _convert_messages(raw: Any) -> list[Message]:
        """Convert the API ``messages`` object (info/warning/error lists) to (text, category) pairs."""
        if not isinstance(raw, dict):
            return []
        messages: list[Message] = []
        for level, texts in raw.items():
            category = _LEVEL_TO_CATEGORY.get(level, "info")
            messages.extend((str(text), category) for text in texts or [])
        return messages

    @staticmethod
    def invalid_name_message(job_id: str) -> Message | None:
        """Return an error message when ``job_id`` cannot be a job name, else None."""
        if len(job_id) <= JOB_NAME_MAX_LENGTH and JOB_NAME_PATTERN.match(job_id):
            return None
        return (f"Invalid job name: {job_id[:60]!r}", "danger")

    @staticmethod
    def _message_by_code(action: str, code: int) -> Message:
        if code == 400:
            logger.warning("Failed to %s: bad request", action)
            return (f"Failed to {action}: bad request (400).", "danger")

        if code == 404:
            logger.warning("Failed to %s: not found", action)
            return (f"Failed to {action}: not found (404).", "danger")

        if code == 401:
            logger.warning("Failed to %s: unauthorized", action)
            return (
                f"Failed to {action}: unauthorized (401), check the client certificate or deploy token.",
                "danger",
            )
        return ("", "")


class JobsPageService(JobsPageServiceHelpers):
    """Build the data of the jobs pages from the Toolforge API."""

    def __init__(self, toolforge: ToolforgeJobsService | None = None) -> None:
        self.toolforge = toolforge or ToolforgeJobsService()

    def _failure_messages(self, action: str, exc: Exception) -> list[Message]:
        """Log an API failure and return the flash messages for it."""
        messages: list[Message] = []

        # Initialize empty list for messages
        if isinstance(exc, requests.HTTPError) and exc.response is not None:
            if isinstance(exc, ToolforgeApiError):
                # Handle HTTP errors and API errors specifically
                # The client already parsed the bare error body (ResponseMessages).
                messages = self._convert_messages(self._extract_messages(exc.messages))
            else:
                messages = self._convert_messages(self._extract_messages(self._body_of(exc.response)))

            msg = self._message_by_code(action, exc.response.status_code)
            if msg[0]:  # ("", "") means no specific text for this status code
                messages.insert(0, msg)
                return messages

        # No traceback here: the exception text can contain the token URL.
        reason = self.toolforge.api.redact(str(exc))
        logger.error("Failed to %s: %s", action, reason)
        messages.insert(0, (f"Failed to {action}: {reason}", "danger"))
        return messages

    # ------------------------------------------------------------------
    # Pages
    # ------------------------------------------------------------------

    def build_jobs_page(self) -> JobsPage:
        """Fetch the jobs and build the page data, never raising."""
        action = "load Toolforge jobs"

        try:
            payload = self.toolforge.list_jobs()
        except _API_ERRORS as exc:
            return JobsPage(
                messages=self._failure_messages(action, exc),
                error=True,
            )

        return self.render_jobs_page(payload)

    def render_jobs_page(self, payload: JobListResponse) -> JobsPage:
        # Problems first (failed, pending...), then by name.
        jobs = sorted(payload.jobs or [], key=lambda j: (STATUS_RANK.get(j.status_key, len(STATUS_RANK)), j.name or ""))
        summary = Counter(j.status_key for j in jobs)  # keeps the order of the sorted jobs

        return JobsPage(
            jobs=jobs,
            status_summary=dict(summary),
            messages=self._convert_messages(self._extract_messages(payload)),
        )

    def build_images_page(self) -> ImagesPage:
        """Fetch the container images available for new Toolforge jobs."""

        images, messages = self._list_images()

        return ImagesPage(
            images=images or [],
            messages=messages,
        )

    def build_quotas_page(self) -> QuotasPage:
        """Fetch the current Toolforge resource quotas."""
        try:
            payload = self.toolforge.quotas()
        except _API_ERRORS as exc:
            return QuotasPage(messages=self._failure_messages("load Toolforge quotas", exc), error=True)

        return QuotasPage(
            quota=payload.quota,
            messages=self._convert_messages(self._extract_messages(payload)),
        )

    def create_job(self, data: dict[str, Any]) -> JobActionResult:
        """Create a job and retain its name for the post-creation redirect."""
        action = f"create job '{data.get('name', 'webservice')}'"
        try:
            payload = self.toolforge.create_job(data)
        except _API_ERRORS as exc:
            return JobActionResult(messages=self._failure_messages(action, exc), ok=False)

        messages_data = self._extract_messages(payload)
        messages = self._convert_messages(messages_data)
        if messages_data.get("error"):
            return JobActionResult(messages=messages, ok=False)

        job = getattr(payload, "job", None)
        if job is None and isinstance(payload, dict):
            job = payload.get("job")
        job_id = getattr(job, "name", None) if job is not None else None
        if job_id is None and isinstance(job, dict):
            job_id = job.get("name")

        messages.insert(0, (f"Job '{job_id or data.get('name', 'webservice')}' created.", "success"))
        return JobActionResult(
            messages=messages,
            ok=True,
            redirect_endpoint="job_detail" if job_id else "jobs",
            saved_job=str(job_id) if job_id else None,
        )

    def build_job_page(self, job_id: str) -> JobDetailPage:
        """Fetch one job and build the page data, never raising."""
        invalid = self.invalid_name_message(job_id)
        if invalid:
            return JobDetailPage(job_id=job_id, messages=[invalid], error=True)

        action = f"load job '{job_id}'"
        try:
            payload = self.toolforge.show_job(job_id)
            job = payload.job

        except _API_ERRORS as exc:
            return JobDetailPage(
                job_id=job_id,
                messages=self._failure_messages(action, exc),
                error=True,
            )

        return JobDetailPage(
            job_id=job_id,
            job=job,
            messages=self._convert_messages(self._extract_messages(payload)),
        )

    def build_logs_page(self, job_id: str, lines: int = DEFAULT_LOG_LINES) -> JobLogsPage:
        """Fetch the logs (plain text) of one job and keep the last ``lines`` lines, never raising."""
        lines = min(max(lines, 1), MAX_LOG_LINES)
        invalid = self.invalid_name_message(job_id)
        if invalid:
            return JobLogsPage(job_id=job_id, lines=lines, messages=[invalid], error=True)

        action = f"load logs of job '{job_id}'"
        try:
            text = self.toolforge.get_logs(job_id)
        except _API_ERRORS as exc:
            return JobLogsPage(
                job_id=job_id,
                lines=lines,
                messages=self._failure_messages(action, exc),
                error=True,
            )

        return JobLogsPage.read(job_id, text, lines)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _run_action(
        self,
        action: str,
        call: Callable[[], Any],
        success_text: str,
    ) -> JobActionResult:
        """Run a mutating API call and turn the outcome into flash messages."""
        try:
            payload = call()
        except Exception as exc:
            return JobActionResult(
                messages=self._failure_messages(action, exc),
                ok=False,
            )

        # Check if the API returned a structured error body despite a 200/400 JSON response
        messages_data = self._extract_messages(payload)
        messages_ready = self._convert_messages(messages_data)

        messages: list[Message] = []
        success = not messages_data.get("error")
        if success:
            messages.append((success_text, "success"))

        messages.extend(messages_ready)

        return JobActionResult(
            messages=messages,
            ok=success,
        )

    def restart_job(self, job_id: str) -> JobActionResult:
        """Restart one job (a cronjob runs right now)."""
        invalid = self.invalid_name_message(job_id)
        if invalid:
            return JobActionResult(messages=[invalid], ok=False)

        # self.toolforge.restart_job(job_id)

        return self._run_action(
            action=f"restart job '{job_id}'",
            call=lambda: self.toolforge.restart_job(job_id),
            success_text=f"Job '{job_id}' restarted.",
        )

    def delete_job(self, job_id: str) -> JobActionResult:
        """Delete one job."""
        invalid = self.invalid_name_message(job_id)
        if invalid:
            return JobActionResult(messages=[invalid], ok=False)

        return self._run_action(
            action=f"delete job '{job_id}'",
            call=lambda: self.toolforge.delete_job(job_id),
            success_text=f"Job '{job_id}' deleted.",
        )

    # ------------------------------------------------------------------
    # New / edit job form
    # ------------------------------------------------------------------

    def _list_images(self) -> tuple[list[Image], list[Message]]:
        """Return the image short names for the form suggestions; a failure is only a warning."""
        try:
            payload = self.toolforge.images()
        except _API_ERRORS as exc:
            messages = self._failure_messages("load the image list", exc)
            return [], [(text, "warning") for text, _ in messages]

        images = payload.images or []
        return images, []

    def build_create_job_page(self) -> JobFormPage:
        """Fetch the images needed by the create-job form."""
        images, messages = self._list_images()
        return JobFormPage(images=images, messages=messages)

    def build_form_page(self, job_id: str | None = None) -> JobFormPage:
        """Build prefilled from with an existing job."""
        images, messages = self._list_images()

        invalid = self.invalid_name_message(job_id) if job_id else None
        job = None

        if not invalid and job_id:
            try:
                job = self.toolforge.show_job(job_id).job
            except _API_ERRORS as exc:
                messages.extend(self._failure_messages(f"load job '{job_id}'", exc))

        page = JobFormPage.form_page(
            job_id=job_id,
            images=images,
            messages=messages,
            invalid=invalid,
            job=job,
        )
        return page

    def post(self) -> Response | str:
        page = self.service.build_create_job_page()
        self._flash_all(page.messages)
        if page.error:
            return render_template(self.template, page=page)

        data, error = CreateJobService.build_payload(request.form, page.images)
    def submit_new_job_form(self, form: Mapping[str, str]) -> JobFormPage:
        """Validate the submitted form and create the job.

        On success ``saved_job`` is set; otherwise the page holds the submitted values
        and the messages, ready to be shown again.
        """
        values = {key: value for key, value in form.items() if key != "csrf_token"}
        validated = build_job_payload(raw_from_form(values), warn_dropped=False)
        if not validated.ok:
            return self._form_again(
                values,
                None,
                [(text, "danger") for text in validated.errors],
            )

        name = validated.name
        result = self._run_action(
            action=f"create job '{name}'",
            call=lambda: self.toolforge.create_job(validated.payload),
            success_text=f"Job '{name}' created.",
        )
        if not result.ok:
            return self._form_again(
                values,
                None,
                result.messages,
            )

        return JobFormPage(
            values=values,
            messages=result.messages,
            saved_job=name,
        )

    def submit_edit_job_form(self, form: Mapping[str, str], job_id: str) -> JobFormPage:
        """Validate the submitted form and update the job.

        On success ``saved_job`` is set; otherwise the page holds the submitted values
        and the messages, ready to be shown again.
        """
        values = {key: value for key, value in form.items() if key != "csrf_token"}
        invalid = self.invalid_name_message(job_id)

        if invalid:
            return JobFormPage(job_id=job_id, values=values, messages=[invalid], error=True)
        values["name"] = job_id  # the name of an existing job cannot change

        validated = build_job_payload(raw_from_form(values), warn_dropped=False)
        if not validated.ok:
            return self._form_again(
                values,
                job_id,
                [(text, "danger") for text in validated.errors],
            )

        name = validated.name

        result = self._run_action(
            action=f"update job '{name}'",
            call=lambda: self.toolforge.update_job(validated.payload),
            success_text=f"Job '{name}' saved.",
        )

        if not result.ok:
            return self._form_again(
                values,
                job_id,
                result.messages,
            )

        return JobFormPage(job_id=job_id, values=values, messages=result.messages, saved_job=name)

    def _form_again(
        self,
        values: dict[str, str],
        job_id: str | None,
        messages: list[Message],
    ) -> JobFormPage:
        images, image_messages = self._list_images()
        return JobFormPage(
            job_id=job_id,
            values=values,
            images=images,
            messages=[*messages, *image_messages],
        )

    # ------------------------------------------------------------------
    # Load / export YAML
    # ------------------------------------------------------------------

    def build_load_page(self, text: str = "", delete_missing: bool = False, *, preview: bool = True) -> JobsLoadPage:
        """Validate the YAML and compare it with the current jobs, without changing anything."""
        page = JobsLoadPage(text=text, delete_missing=delete_missing)
        if not preview:
            return page  # the empty page of the first visit
        if not text.strip():
            page.messages.append(("Paste a YAML definition or choose a file first.", "warning"))
            return page

        page.previewed = True
        parsed = parse_jobs_yaml(text)
        page.errors = parsed.errors

        try:
            current = {job.name: job for job in self.toolforge.list_jobs().jobs or []}
        except _API_ERRORS as exc:
            page.messages.extend(self._failure_messages("load Toolforge jobs", exc))
            return page

        for job in parsed.jobs:
            page.entries.append(
                LoadEntry(
                    label=job.label,
                    job_type=job.payload.get("job_type", ""),
                    action="update" if job.name in current else "create",
                    errors=job.errors,
                    warnings=job.warnings,
                    payload=job.payload,
                )
            )

        if delete_missing and parsed.ok:
            in_file = {job.name for job in parsed.jobs}
            for name, job in sorted(current.items()):
                # Webservice jobs are managed with the `webservice` command, not with jobs.yaml.
                if name in in_file:
                    continue
                if job.job_type == "webservice":
                    continue
                entry = LoadEntry(
                    label=name or "",
                    job_type=job.job_type or "",
                    action="delete",
                )
                page.deletions.append(entry)

        page.ok = parsed.ok
        return page

    def apply_yaml(self, text: str, delete_missing: bool = False) -> JobsLoadPage:
        """Create or update every job of the YAML (PATCH), then optionally delete the others.

        Nothing is sent when anything in the file is invalid. Deletions only run when
        every create/update succeeded.
        """
        page = self.build_load_page(text, delete_missing)
        if not page.can_apply:
            if page.previewed:
                page.messages.append(("Nothing was applied: fix the problems first.", "danger"))
            return page

        failed = 0
        for entry in page.entries:
            try:
                response = self.toolforge.update_job(entry.payload)
            except _API_ERRORS as exc:
                failed += 1
                entry.result = "failed"
                entry.messages = self._failure_messages(f"apply job '{entry.label}'", exc)
                continue
            entry.messages = self._convert_messages(self._extract_messages(response))
            if any(category == "danger" for _, category in entry.messages):
                failed += 1
                entry.result = "failed"
            elif response.job_changed is False:
                entry.result = "unchanged"
            else:
                entry.result = "created" if entry.action == "create" else "updated"

        for entry in page.deletions:
            if failed:
                entry.result = "skipped"
                continue
            outcome = self.delete_job(entry.label)
            entry.messages = [m for m in outcome.messages if m[1] != "success"]
            entry.result = "deleted" if outcome.ok else "failed"
            failed += 0 if outcome.ok else 1

        page.applied = True
        if failed:
            page.messages.append((f"{failed} operation(s) failed, see the table.", "danger"))
        else:
            page.messages.append(("All the jobs of the file were applied.", "success"))
        return page

    def export_yaml(self) -> tuple[str, list[Message]]:
        """Return the current jobs as ``jobs.yaml`` text, or ``("", messages)`` on failure."""
        try:
            jobs = self.toolforge.list_jobs().jobs or []
        except _API_ERRORS as exc:
            return "", self._failure_messages("export Toolforge jobs", exc)
        return jobs_to_yaml(jobs), []

    @staticmethod
    def _body_of(response: requests.Response) -> Any:
        """Return the JSON body of a response, or {} when it has none."""
        try:
            return response.json()
        except Exception:
            return {}

    @staticmethod
    def _extract_messages(payload: Any) -> dict[str, list[str]]:
        """Return the non-empty ``info``/``warning``/``error`` lists of an API result.

        ``payload`` is a ResponseMessages, a response dataclass (``payload.messages``)
        or, for legacy callers, a raw dict (``{"messages": {...}}`` or a bare body).
        """
        raw: Any = {}
        if is_dataclass(payload) and not isinstance(payload, type):
            inner = getattr(payload, "messages", payload)  # ResponseMessages has no `messages`
            raw = asdict(inner) if is_dataclass(inner) and not isinstance(inner, type) else {}

        elif isinstance(payload, dict):
            raw = payload.get("messages") or {}
            if not isinstance(raw, dict) or not raw:
                raw = {level: payload[level] for level in _LEVEL_TO_CATEGORY.keys() if payload.get(level)}

        return {level: texts for level, texts in raw.items() if texts}

    def read_job_log_file(self, job_id: str, filelog: str, lines: int = DEFAULT_LOG_LINES) -> JobLogsPage:
        """Read the end of the stdout/stderr file of a job, never raising."""
        lines = min(max(lines, 1), MAX_LOG_LINES)

        if filelog not in LOG_FILE_STREAMS:
            return JobLogsPage(
                job_id=job_id,
                lines=lines,
                error=True,
                messages=[(f"Unknown log file: {filelog[:20]!r}", "danger")],
            )
        invalid = self.invalid_name_message(job_id)
        if invalid:
            return JobLogsPage(job_id=job_id, lines=lines, messages=[invalid], error=True)

        action = f"read the {filelog} file of job '{job_id}'"
        try:
            job = self.toolforge.show_job(job_id).job
            file_name = None
            if job:
                file_name = job.filelog_stdout if filelog == "stdout" else job.filelog_stderr

            if not file_name:
                return JobLogsPage(
                    job_id=job_id,
                    lines=lines,
                    filelog=filelog,
                    messages=[(f"Job '{job_id}' has no {filelog} file (filelog is disabled).", "warning")],
                )
            text = self.read_file(self._log_file_path(file_name))
        except _API_ERRORS as exc:  # includes OSError (missing file, permissions) and PermissionError below
            return JobLogsPage(
                job_id=job_id,
                lines=lines,
                filelog=filelog,
                error=True,
                messages=self._failure_messages(action, exc),
            )

        return JobLogsPage.read(job_id, text, lines, filelog)

    def _log_file_path(self, file_name: str) -> Path:
        """Resolve a log path from the job definition; it must stay a log file inside the tool home.

        The path comes from the job definition (anyone who can create jobs controls it),
        so it is never trusted: otherwise ``/etc/passwd`` or ``~/.toolskube/client.key`` could be shown.
        """
        home = Path(self.toolforge.api.home_dir).resolve()
        path = Path(file_name)
        if not path.is_absolute():
            path = home / path  # "logs/my-job.out" is relative to the tool home
        path = path.resolve()  # follows symlinks and removes ".."

        if not path.is_relative_to(home):
            raise PermissionError("the log file is outside the tool directory")
        if path.suffix not in ALLOWED_LOG_SUFFIXES:
            raise PermissionError(f"only {', '.join(sorted(ALLOWED_LOG_SUFFIXES))} files can be read")
        if any(part.startswith(".") for part in path.relative_to(home).parts):
            raise PermissionError("hidden files and directories cannot be read")
        return path

    @staticmethod
    def read_file(path: Path, max_bytes: int = MAX_LOG_BYTES) -> str:
        """Return the end of a file (at most ``max_bytes``), without loading it all."""
        if not path.is_file():
            raise FileNotFoundError(f"{path.name} does not exist")

        with path.open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(size - max_bytes, 0))
            data = handle.read()

        text = data.decode("utf-8", errors="replace")
        if size > max_bytes:
            text = text.split("\n", 1)[-1]  # drop the partial first line

        return text


__all__ = [
    "JobsPageService",
    "JOB_NAME_MAX_LENGTH",
]
