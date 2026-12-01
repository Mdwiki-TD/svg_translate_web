""" """

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .toolforge_jobs_service import JobsPageService

logger = logging.getLogger(__name__)

JOB_TYPES = ("one-off", "scheduled", "continuous", "webservice")
EMAIL_OPTIONS = ("none", "all", "onfinish", "onfailure")
MOUNT_OPTIONS = ("all", "none")
PORT_PROTOCOLS = ("tcp", "udp")
HEALTH_CHECK_TYPES = ("script", "http")

COMMON_FIELDS = frozenset({"name", "imagename", "job_type", "memory", "cpu", "emails", "mount"})


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


@dataclass
class CreateJobService:
    payload: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    index: int = 0  # position in the YAML file, starting at 1

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def name(self) -> str:
        return str(self.payload.get("name") or "")

    @property
    def label(self) -> str:
        return self.name or f"#{self.index}"

    @staticmethod
    def optional_integer(
        form,
        field: str,
        minimum: int,
        maximum: int | None = None,
    ) -> tuple[int | None, str | None]:
        raw = (form.get(field) or "").strip()
        if not raw:
            return None, None
        try:
            value = int(raw)
        except ValueError:
            return None, f"{field.replace('_', ' ').capitalize()} must be a whole number."
        if value < minimum or (maximum is not None and value > maximum):
            return (
                None,
                f"{field.replace('_', ' ').capitalize()} must be between {minimum} and {maximum or 'the supported limit'}.",
            )
        return value, None

    @classmethod
    def build_payload(cls, raw: Mapping[str, Any], images: list[Any]) -> CreateJobService:
        """ """
        result = CreateJobService()
        data = {str(k): v for k, v in raw.items() if not _is_blank(v)}

        job_type = str(data.get("job_type", "")).strip()
        if job_type not in JOB_TYPES:
            result.errors.append(f"job_type must be one of: {', '.join(JOB_TYPES)}")
            return result

        name = (data.get("name") or ("webservice" if job_type == "webservice" else "")).strip()

        invalid = JobsPageService.invalid_name_message(name)
        if invalid:
            result.errors.append(
                "Enter a valid job name (lowercase letters, digits, dots and hyphens; up to 52 characters)."
            )
            return result

        imagename = (data.get("imagename") or "").strip()
        if not imagename or not any(image.shortname == imagename for image in images):
            result.errors.append("Select one of the available container images.")
            return result

        mount = data.get("mount", "all")
        if mount not in MOUNT_OPTIONS:
            result.errors.append("Select a valid NFS mount option.")
            return result

        emails = data.get("emails", "none")
        if emails not in EMAIL_OPTIONS:
            result.errors.append("Select a valid email notification option.")
            return result

        payload: dict[str, Any] = {
            "name": name,
            "imagename": imagename,
            "job_type": job_type,
            "mount": mount,
            "emails": emails,
        }

        for _field in ("memory", "cpu"):
            value = (data.get(_field) or "").strip()
            if value:
                payload[_field] = value

        command = (data.get("cmd") or "").strip()
        if job_type != "webservice":
            if not command:
                result.errors.append("A command is required for this job type.")
                return result
            payload["cmd"] = command
        elif command:
            payload["cmd"] = command

        if job_type in {"one-off", "scheduled"}:
            retry, error = cls.optional_integer(data, "retry", 0, 5)
            if error:
                result.errors.append(error)
                return result
            payload["retry"] = retry if retry is not None else 0

        if job_type == "scheduled":
            schedule = (data.get("schedule") or "").strip()
            if not schedule:
                result.errors.append("A schedule is required for scheduled jobs.")
                return result

            payload["schedule"] = schedule
            timeout, error = cls.optional_integer(data, "timeout", 0)
            if error:
                result.errors.append(error)
                return result
            if timeout is not None:
                payload["timeout"] = timeout

        if job_type in {"continuous", "webservice"}:
            replicas, error = cls.optional_integer(data, "replicas", 1)
            if error:
                result.errors.append(error)
                return result

            if replicas is not None:
                payload["replicas"] = replicas

            port, error = cls.optional_integer(data, "port", 1, 65535)
            if error:
                result.errors.append(error)
                return result

            if port is not None:
                payload["port"] = port
            elif job_type == "webservice":
                payload["port"] = 8000

            health_type = data.get("health_check_type")
            if health_type in HEALTH_CHECK_TYPES:
                field = "script" if health_type == "script" else "path"
                target = (data.get("health_check_target") or "").strip()
                if not target:
                    result.errors.append("Enter a target for the selected health check.")
                    return result
                payload["health_check"] = {"type": health_type, field: target}

        if job_type == "continuous":
            protocol = data.get("port_protocol", "tcp")
            if protocol not in PORT_PROTOCOLS:
                result.errors.append("Select a valid port protocol.")
                return result
            payload["port_protocol"] = protocol
            publish = (data.get("publish") or "").strip()
            if publish:
                if publish != "/":
                    result.errors.append("The Toolforge API currently supports only the root publish path (/).")
                    return result

                payload["publish"] = publish

        if job_type in JOB_TYPES:
            filelog = data.get("filelog") == "on"
            payload["filelog"] = filelog
            if filelog:
                for field in ("filelog_stdout", "filelog_stderr"):
                    value = (data.get(field) or "").strip()
                    if value:
                        payload[field] = value

        result.payload = payload
        return result


__all__ = [
    "CreateJobService",
]
