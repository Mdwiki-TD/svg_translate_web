""" """

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Job name rules from the OpenAPI spec.
JOB_NAME_PATTERN = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?([.][a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
JOB_NAME_MAX_LENGTH = 52


class CreateJobService:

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
    def build_payload(cls, form: Any, images: list[Any]) -> tuple[dict[str, Any] | None, str | None]:
        """Validate submitted fields and build the API request body."""
        job_type = form.get("job_type", "one-off")
        allowed_types = {"one-off", "scheduled", "continuous", "webservice"}
        if job_type not in allowed_types:
            return None, "Select a valid job type."

        name = (form.get("name") or ("webservice" if job_type == "webservice" else "")).strip()
        if not name or len(name) > JOB_NAME_MAX_LENGTH or not JOB_NAME_PATTERN.fullmatch(name):
            return None, "Enter a valid job name (lowercase letters, digits, dots and hyphens; up to 52 characters)."

        imagename = (form.get("imagename") or "").strip()
        if not imagename or not any(image.shortname == imagename for image in images):
            return None, "Select one of the available container images."

        mount = form.get("mount", "all")
        if mount not in {"all", "none"}:
            return None, "Select a valid NFS mount option."
        emails = form.get("emails", "none")
        if emails not in {"none", "all", "onfinish", "onfailure"}:
            return None, "Select a valid email notification option."

        data: dict[str, Any] = {
            "name": name,
            "imagename": imagename,
            "job_type": job_type,
            "mount": mount,
            "emails": emails,
        }

        for field in ("memory", "cpu"):
            value = (form.get(field) or "").strip()
            if value:
                data[field] = value

        command = (form.get("cmd") or "").strip()
        if job_type != "webservice":
            if not command:
                return None, "A command is required for this job type."
            data["cmd"] = command
        elif command:
            data["cmd"] = command

        if job_type in {"one-off", "scheduled"}:
            retry, error = cls.optional_integer(form, "retry", 0, 5)
            if error:
                return None, error
            data["retry"] = retry if retry is not None else 0

        if job_type == "scheduled":
            schedule = (form.get("schedule") or "").strip()
            if not schedule:
                return None, "A schedule is required for scheduled jobs."
            data["schedule"] = schedule
            timeout, error = cls.optional_integer(form, "timeout", 0)
            if error:
                return None, error
            if timeout is not None:
                data["timeout"] = timeout

        if job_type in {"continuous", "webservice"}:
            replicas, error = cls.optional_integer(form, "replicas", 1)
            if error:
                return None, error
            if replicas is not None:
                data["replicas"] = replicas

            port, error = cls.optional_integer(form, "port", 1, 65535)
            if error:
                return None, error
            if port is not None:
                data["port"] = port
            elif job_type == "webservice":
                data["port"] = 8000

            health_type = form.get("health_check_type")
            if health_type in {"script", "http"}:
                field = "script" if health_type == "script" else "path"
                target = (form.get("health_check_target") or "").strip()
                if not target:
                    return None, "Enter a target for the selected health check."
                data["health_check"] = {"type": health_type, field: target}

        if job_type == "continuous":
            protocol = form.get("port_protocol", "tcp")
            if protocol not in {"tcp", "udp"}:
                return None, "Select a valid port protocol."
            data["port_protocol"] = protocol
            publish = (form.get("publish") or "").strip()
            if publish:
                if publish != "/":
                    return None, "The Toolforge API currently supports only the root publish path (/)."
                data["publish"] = publish

        if job_type in {"one-off", "scheduled", "continuous"}:
            filelog = form.get("filelog") == "on"
            data["filelog"] = filelog
            if filelog:
                for field in ("filelog_stdout", "filelog_stderr"):
                    value = (form.get(field) or "").strip()
                    if value:
                        data[field] = value

        return data, None


__all__ = [
    "CreateJobService",
]
