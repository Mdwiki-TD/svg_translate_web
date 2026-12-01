"""Validation of one Toolforge job definition (merge of ``ValidatedJob`` and ``CreateJobService``).

``ValidatedJob.build_payload`` turns raw values (HTML form or YAML entry, API field names)
into the request body of create/update job, or into a list of errors. It is a pipeline of
small functions, each one in charge of a group of inputs that are validated the same way:

========================  ====================================  ==================================
step                      inputs                                function
========================  ====================================  ==================================
job type                  ``job_type``                          ``_check_job_type``
applicable fields         every key                             ``_select_fields``
identifier                ``name``                              ``_check_name``
choice among known items  ``imagename``                         ``_check_image``
bounded integers          retry, timeout, replicas, port        ``_coerce_integers``
fixed choices             emails, mount, port_protocol          ``_coerce_choices``
flags                     filelog                               ``_coerce_flags``
free text                 cmd, schedule, cpu, memory, ...       ``_coerce_texts``
structured value          health_check                          ``_coerce_health_checks``
fixed value               publish                               ``_check_publish``
required per type         cmd, schedule                         ``_check_required``
========================  ====================================  ==================================

This is a leaf module: it imports nothing from the project, so ``toolforge_jobs_forms`` and the
services can import it without cycles.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

# ----------------------------------------------------------------------
# Rules taken from the OpenAPI spec (jobsNew*Job schemas)
# ----------------------------------------------------------------------

JOB_NAME_PATTERN = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?([.][a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
JOB_NAME_MAX_LENGTH = 52
WEBSERVICE_DEFAULT_NAME = "webservice"  # the API default; needed here to identify the job

JOB_TYPES = ("one-off", "scheduled", "continuous", "webservice")
EMAIL_OPTIONS = ("none", "all", "onfinish", "onfailure")
MOUNT_OPTIONS = ("all", "none")
PORT_PROTOCOLS = ("tcp", "udp")
HEALTH_CHECK_TYPES = ("script", "http")

# The spec: "Only the root path '/' is supported for now".
SUPPORTED_PUBLISH_PATH = "/"
# Images built with the build service are named "tool-x/tool-x:latest" (see the spec example);
# they are not listed by ``GET /images``, so they are not compared with that list.
BUILD_IMAGE_SEPARATOR = "/"

_FILELOG_FIELDS = ("filelog", "filelog_stdout", "filelog_stderr")

COMMON_FIELDS = frozenset({"name", "imagename", "job_type", "memory", "cpu", "emails", "mount"})

# Fields accepted by each job type, besides COMMON_FIELDS.
TYPE_FIELDS: dict[str, frozenset[str]] = {
    "one-off": frozenset({"cmd", "retry", *_FILELOG_FIELDS}),
    "scheduled": frozenset({"cmd", "retry", "schedule", "timeout", *_FILELOG_FIELDS}),
    "continuous": frozenset({"cmd", "replicas", "port", "port_protocol", "publish", "health_check", *_FILELOG_FIELDS}),
    "webservice": frozenset({"cmd", "replicas", "port", "health_check"}),  # no filelog in the spec
}
ALL_FIELDS = COMMON_FIELDS.union(*TYPE_FIELDS.values())

# Inputs grouped by how they are validated.
_INT_RANGES: dict[str, tuple[int, int | None]] = {
    "retry": (0, 5),
    "timeout": (0, None),
    "replicas": (1, None),
    "port": (1, 65535),
}
_CHOICES: dict[str, tuple[str, ...]] = {
    "emails": EMAIL_OPTIONS,
    "mount": MOUNT_OPTIONS,
    "port_protocol": PORT_PROTOCOLS,
}
_FLAGS = ("filelog",)
_TEXTS = ("cmd", "schedule", "memory", "cpu", "publish", "filelog_stdout", "filelog_stderr")
_HEALTH_CHECKS = ("health_check",)

# What every job type must have, besides the name and the image.
_REQUIRED_BY_TYPE: dict[str, tuple[tuple[str, str], ...]] = {
    "one-off": (("cmd", "command"),),
    "scheduled": (("cmd", "command"), ("schedule", "schedule")),
    "continuous": (("cmd", "command"),),
    "webservice": (),  # the image start command is used
}

_TRUE_VALUES = {"true", "yes", "on", "1"}

Coercer = Callable[[str, Any], Any]
GroupResult = tuple[dict[str, Any], list[str]]


# ----------------------------------------------------------------------
# Small helpers (also used by the forms module)
# ----------------------------------------------------------------------


def is_blank(value: Any) -> bool:
    """True for None and for strings with only whitespace (0 and False are values)."""
    return value is None or (isinstance(value, str) and not value.strip())


def is_truthy(value: Any) -> bool:
    """Read a boolean from YAML (true) or from an HTML checkbox ("on")."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE_VALUES


def invalid_name_message(name: str) -> str | None:
    """Return why ``name`` cannot be a job name, or None when it is valid."""
    if len(name) <= JOB_NAME_MAX_LENGTH and JOB_NAME_PATTERN.match(name):
        return None
    return (
        f"Invalid job name {name[:60]!r}: use lowercase letters, digits, '.' and '-' "
        f"(up to {JOB_NAME_MAX_LENGTH} characters)."
    )


def _label(key: str) -> str:
    """'port_protocol' -> 'Port protocol', for messages."""
    return key.replace("_", " ").capitalize()


# ----------------------------------------------------------------------
# Coercers: one value in, a clean value out, or ValueError with the message to show
# ----------------------------------------------------------------------


def _coerce_int(key: str, value: Any) -> int:
    low, high = _INT_RANGES[key]
    if isinstance(value, bool):
        raise ValueError(f"{_label(key)} must be a whole number.")
    try:
        number = int(str(value).strip())
    except ValueError:
        raise ValueError(f"{_label(key)} must be a whole number.") from None
    if number < low or (high is not None and number > high):
        bound = f"between {low} and {high}" if high is not None else f"of at least {low}"
        raise ValueError(f"{_label(key)} must be a whole number {bound}.")
    return number


def _coerce_choice(key: str, value: Any) -> str:
    text = str(value).strip().lower()
    if text not in _CHOICES[key]:
        raise ValueError(f"{_label(key)} must be one of: {', '.join(_CHOICES[key])}.")
    return text


def _coerce_flag(key: str, value: Any) -> bool:
    return is_truthy(value)


def _coerce_text(key: str, value: Any) -> str:
    return str(value).strip()


def _coerce_health_check(key: str, value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("Health check must have a type and a script or path.")
    kind = str(value.get("type", "")).strip().lower()
    if kind not in HEALTH_CHECK_TYPES:
        raise ValueError(f"Health check type must be one of: {', '.join(HEALTH_CHECK_TYPES)}.")
    target_key = "script" if kind == "script" else "path"
    target = str(value.get(target_key) or "").strip()
    if not target:
        raise ValueError(f"A health check of type {kind} needs a {target_key}.")
    return {"type": kind, target_key: target}


def _coerce_group(selected: Mapping[str, Any], keys: Iterable[str], coercer: Coercer) -> GroupResult:
    """Apply ``coercer`` to the ``keys`` present in ``selected``; a failing key is left out."""
    values: dict[str, Any] = {}
    errors: list[str] = []
    for key in keys:
        if key not in selected:
            continue
        try:
            values[key] = coercer(key, selected[key])
        except ValueError as exc:
            errors.append(str(exc))
    return values, errors


# ----------------------------------------------------------------------
# Validation steps: each one handles a group of inputs with the same kind of rule
# ----------------------------------------------------------------------


def _drop_blank(raw: Mapping[str, Any]) -> dict[str, Any]:
    return {str(key): value for key, value in raw.items() if not is_blank(value)}


def _check_job_type(data: Mapping[str, Any]) -> tuple[str, list[str]]:
    """``job_type`` decides which other fields apply, so an error here stops the validation."""
    job_type = str(data.get("job_type", "")).strip()
    if job_type in JOB_TYPES:
        return job_type, []
    return job_type, [f"job_type must be one of: {', '.join(JOB_TYPES)}."]


def _select_fields(data: Mapping[str, Any], job_type: str, warn_dropped: bool) -> tuple[dict[str, Any], list[str], list[str]]:
    """Keep the fields that apply to ``job_type``.

    Unknown fields are errors (a typo must not silently change the kind of job); known fields
    of another type are dropped, with a warning when ``warn_dropped`` (the HTML form passes
    false: the browser may send them).
    """
    allowed = COMMON_FIELDS | TYPE_FIELDS[job_type]
    selected: dict[str, Any] = {}
    errors: list[str] = []
    warnings: list[str] = []
    for key, value in data.items():
        if key == "job_type":
            continue
        if key in allowed:
            selected[key] = value
        elif key not in ALL_FIELDS:
            errors.append(f"Unknown field: {key}.")
        elif warn_dropped:
            warnings.append(f"'{key}' does not apply to {job_type} jobs and is ignored.")
    return selected, errors, warnings


def _check_name(selected: Mapping[str, Any], job_type: str) -> tuple[str, list[str]]:
    """Identifier: required (a webservice defaults to "webservice") and matching the name rules."""
    name = str(selected.get("name") or "").strip()
    if not name and job_type == "webservice":
        name = WEBSERVICE_DEFAULT_NAME
    if not name:
        return "", ["A job name is required."]
    message = invalid_name_message(name)
    return name, [message] if message else []


def _image_names(images: Iterable[Any] | None) -> set[str] | None:
    """Short names of the available images, or None when there is nothing to compare with.

    ``images`` may hold names or objects with a ``shortname``. An empty list means the list
    could not be loaded, so the API is left to validate the image.
    """
    items = list(images or [])
    if not items:
        return None
    return {str(getattr(item, "shortname", item)) for item in items}


def _check_image(selected: Mapping[str, Any], images: Iterable[Any] | None) -> tuple[str, list[str]]:
    """Choice among known items: required and, when the list is known, one of the available images."""
    imagename = str(selected.get("imagename") or "").strip()
    if not imagename:
        return "", ["An image is required."]
    available = _image_names(images)
    if available is None or BUILD_IMAGE_SEPARATOR in imagename or imagename in available:
        return imagename, []
    return imagename, [f"Image {imagename[:60]!r} is not one of the available images."]


def _coerce_integers(selected: Mapping[str, Any]) -> GroupResult:
    """Bounded integers: retry, timeout, replicas, port."""
    return _coerce_group(selected, _INT_RANGES, _coerce_int)


def _coerce_choices(selected: Mapping[str, Any]) -> GroupResult:
    """Fixed choices: emails, mount, port_protocol."""
    return _coerce_group(selected, _CHOICES, _coerce_choice)


def _coerce_flags(selected: Mapping[str, Any]) -> GroupResult:
    """Booleans: filelog."""
    return _coerce_group(selected, _FLAGS, _coerce_flag)


def _coerce_texts(selected: Mapping[str, Any]) -> GroupResult:
    """Free text, only trimmed: cmd, schedule, cpu, memory, publish, log file paths."""
    return _coerce_group(selected, _TEXTS, _coerce_text)


def _coerce_health_checks(selected: Mapping[str, Any]) -> GroupResult:
    """Structured value: health_check ({type, script} or {type, path})."""
    return _coerce_group(selected, _HEALTH_CHECKS, _coerce_health_check)


def _check_publish(payload: Mapping[str, Any]) -> list[str]:
    if "publish" in payload and payload["publish"] != SUPPORTED_PUBLISH_PATH:
        return [f"The Toolforge API currently supports only the root publish path ({SUPPORTED_PUBLISH_PATH})."]
    return []


def _check_required(payload: Mapping[str, Any], job_type: str) -> list[str]:
    return [
        f"A {label} is required for {job_type} jobs."
        for key, label in _REQUIRED_BY_TYPE[job_type]
        if not payload.get(key)
    ]


# Order of the value groups; each one returns (values, errors).
_COERCION_GROUPS: tuple[Callable[[Mapping[str, Any]], GroupResult], ...] = (
    _coerce_integers,
    _coerce_choices,
    _coerce_flags,
    _coerce_texts,
    _coerce_health_checks,
)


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
    def build_payload(
        cls,
        raw: Mapping[str, Any],
        images: Iterable[Any] | None = None,
        *,
        warn_dropped: bool = True,
    ) -> ValidatedJob:
        """Validate ``raw`` (API field names) and return the request body of create/update job.

        ``images`` (names or objects with ``shortname``) enables the check that the image is an
        available one; leave it None, or empty, to let the API decide. Every problem found is
        reported, not only the first one.
        """
        result = cls()
        data = _drop_blank(raw)

        job_type, errors = _check_job_type(data)
        if errors:
            result.errors = errors
            return result

        selected, errors, result.warnings = _select_fields(data, job_type, warn_dropped)
        result.errors += errors

        payload: dict[str, Any] = {"job_type": job_type}

        name, errors = _check_name(selected, job_type)
        result.errors += errors
        if name:
            payload["name"] = name

        imagename, errors = _check_image(selected, images)
        result.errors += errors
        if imagename:
            payload["imagename"] = imagename

        for coerce_group in _COERCION_GROUPS:
            values, errors = coerce_group(selected)
            payload.update(values)
            result.errors += errors

        result.errors += _check_publish(payload)
        result.errors += _check_required(payload, job_type)

        result.payload = payload
        return result


__all__ = [
    "ALL_FIELDS",
    "BUILD_IMAGE_SEPARATOR",
    "COMMON_FIELDS",
    "EMAIL_OPTIONS",
    "HEALTH_CHECK_TYPES",
    "JOB_NAME_MAX_LENGTH",
    "JOB_NAME_PATTERN",
    "JOB_TYPES",
    "MOUNT_OPTIONS",
    "PORT_PROTOCOLS",
    "SUPPORTED_PUBLISH_PATH",
    "TYPE_FIELDS",
    "ValidatedJob",
    "invalid_name_message",
    "is_blank",
    "is_truthy",
            ]
    
