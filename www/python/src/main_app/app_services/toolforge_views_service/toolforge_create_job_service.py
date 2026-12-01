""" """

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .toolforge_jobs_forms import invalid_name_message

logger = logging.getLogger(__name__)
# Job name rules from the OpenAPI spec.
JOB_NAME_PATTERN = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?([.][a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
JOB_NAME_MAX_LENGTH = 52

MAX_YAML_BYTES = 200_000
MAX_YAML_JOBS = 100

JOB_TYPES = ("one-off", "scheduled", "continuous", "webservice")
EMAIL_OPTIONS = ("none", "all", "onfinish", "onfailure")
MOUNT_OPTIONS = ("all", "none")
PORT_PROTOCOLS = ("tcp", "udp")
HEALTH_CHECK_TYPES = ("script", "http")

_FILELOG_FIELDS = {"filelog", "filelog_stdout", "filelog_stderr"}

COMMON_FIELDS = frozenset({"name", "imagename", "job_type", "memory", "cpu", "emails", "mount"})

# Fields accepted by each job type, besides COMMON_FIELDS.
TYPE_FIELDS: dict[str, frozenset[str]] = {
    "one-off": frozenset({"cmd", "retry"} | _FILELOG_FIELDS),
    "scheduled": frozenset({"cmd", "retry", "schedule", "timeout"} | _FILELOG_FIELDS),
    "continuous": frozenset({"cmd", "replicas", "port", "port_protocol", "publish", "health_check"} | _FILELOG_FIELDS),
    "webservice": frozenset({"cmd", "replicas", "port", "health_check"}),
}
ALL_FIELDS = COMMON_FIELDS.union(*TYPE_FIELDS.values())

_INT_RANGES: dict[str, tuple[int, int | None]] = {
    "retry": (0, 5),
    "timeout": (0, None),
    "replicas": (1, None),
    "port": (1, 65535),
}
_ENUMS: dict[str, tuple[str, ...]] = {
    "emails": EMAIL_OPTIONS,
    "mount": MOUNT_OPTIONS,
    "port_protocol": PORT_PROTOCOLS,
}
_BOOL_FIELDS = {"filelog"}

_TRUE_VALUES = {"true", "yes", "on", "1"}


# ----------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE_VALUES


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _coerce_int(key: str, value: Any) -> int:
    low, high = _INT_RANGES[key]
    if isinstance(value, bool):
        raise ValueError(f"{key} must be a number")
    try:
        number = int(str(value).strip())
    except ValueError:
        raise ValueError(f"{key} must be a whole number") from None
    if number < low or (high is not None and number > high):
        bound = f"between {low} and {high}" if high is not None else f"at least {low}"
        raise ValueError(f"{key} must be {bound}")
    return number


def _coerce_enum(key: str, value: Any) -> str:
    text = str(value).strip().lower()
    if text not in _ENUMS[key]:
        raise ValueError(f"{key} must be one of: {', '.join(_ENUMS[key])}")
    return text


def _coerce_health_check(value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("health_check must have a type and a script or path")
    kind = str(value.get("type", "")).strip().lower()
    if kind not in HEALTH_CHECK_TYPES:
        raise ValueError(f"health_check type must be one of: {', '.join(HEALTH_CHECK_TYPES)}")
    target_key = "script" if kind == "script" else "path"
    target = str(value.get(target_key) or "").strip()
    if not target:
        raise ValueError(f"health_check of type {kind} needs a {target_key}")
    return {"type": kind, target_key: target}


@dataclass
class CreateJobService:
    """A job definition checked against the spec. ``payload`` is ready for create/update."""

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

        # 1. job_type
        if job_type not in JOB_TYPES:
            result.errors.append(f"job_type must be one of: {', '.join(JOB_TYPES)}")
            return result

        # 2. name
        name = (data.get("name") or ("webservice" if job_type == "webservice" else "")).strip()
        invalid = invalid_name_message(name)
        if not name:
            result.errors.append("name is required")
        elif invalid:
            result.errors.append(
                f"Enter a valid job name (lowercase letters, digits, dots and hyphens; up to {JOB_NAME_MAX_LENGTH} characters)."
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
            "job_type": job_type,
            "name": name,
            "imagename": imagename,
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

        filelog = data.get("filelog") == "on"
        payload["filelog"] = filelog
        if filelog:
            for field in _FILELOG_FIELDS:
                value = (data.get(field) or "").strip()
                if value:
                    payload[field] = value

        result.payload = payload
        return result


__all__ = [
    "CreateJobService",
]
