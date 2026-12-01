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
class ValidatedJob:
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

    @classmethod
    def build_payload(cls, raw: Mapping[str, Any], images: list[Any], *, warn_dropped: bool = True) -> ValidatedJob:
        """Validate ``raw`` (API field names) and return the request body of create/update job.

        Fields that do not apply to the job type are dropped, with a warning when
        ``warn_dropped`` is true (the HTML form passes false: the browser may send them).
        Unknown fields are errors, so a typo does not silently change the kind of job.
        """
        result = ValidatedJob()
        data = {str(k): v for k, v in raw.items() if not _is_blank(v)}

        job_type = str(data.get("job_type", "")).strip()

        # 1. job_type
        if job_type not in JOB_TYPES:
            result.errors.append(f"job_type must be one of: {', '.join(JOB_TYPES)}")
            return result

        allowed = COMMON_FIELDS | TYPE_FIELDS[job_type]
        payload: dict[str, Any] = {"job_type": job_type}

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

        for key, value in data.items():
            if key == "job_type":
                continue
            if key in allowed:
                payload[key] = value
            elif key not in ALL_FIELDS:
                result.errors.append(f"Unknown field: {key}")
            elif warn_dropped:
                result.warnings.append(f"'{key}' does not apply to {job_type} jobs and is ignored")

        for key, value in list(payload.items()):
            if key == "job_type":
                continue
            try:
                if key in _INT_RANGES:
                    payload[key] = _coerce_int(key, value)
                elif key in _ENUMS:
                    payload[key] = _coerce_enum(key, value)
                elif key in _BOOL_FIELDS:
                    payload[key] = _truthy(value)
                elif key == "health_check":
                    payload[key] = _coerce_health_check(value)
                else:
                    payload[key] = str(value).strip()
            except ValueError as exc:
                result.errors.append(str(exc))
                del payload[key]

        if not data.get("imagename"):
            result.errors.append("image is required")

        if job_type != "webservice" and not payload.get("cmd"):
            result.errors.append("command is required")

        if job_type == "scheduled" and not payload.get("schedule"):
            result.errors.append("schedule is required for scheduled jobs")

        result.payload = payload
        return result


__all__ = [
    "ValidatedJob",
]
