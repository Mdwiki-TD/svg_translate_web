"""Validation and conversion of Toolforge job definitions. Flask-free.

Used by the "new / edit job" form and by the "load YAML" page, so both go through
the same rules (taken from the OpenAPI spec, ``jobsNew*Job`` schemas):

- ``build_job_payload``: raw values (HTML form or YAML entry) -> validated request body.
- ``parse_jobs_yaml``: text of a ``jobs.yaml`` file -> one ValidatedJob per entry.
- ``jobs_to_yaml``: defined jobs -> text of a ``jobs.yaml`` file (inverse of the above).

The YAML format is the one of the ``toolforge jobs load`` command (``command``, ``image``,
``continuous: true``, ``filelog-stdout``...). The API names (``cmd``, ``imagename``,
``job_type``) are accepted too.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import yaml


from ...api_services.clients.toolforge.toolforge_api_jobs_types import ToolForgeJob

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

# ``jobs.yaml`` keys (after "-" -> "_") that map to an API field.
_YAML_ALIASES = {"command": "cmd", "image": "imagename", "type": "job_type"}
# Keys of the toolforge CLI that have no meaning here.
_IGNORED_YAML_KEYS = {"wait"}

_TRUE_VALUES = {"true", "yes", "on", "1"}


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


@dataclass
class YamlParseResult:
    jobs: list[ValidatedJob] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # problems of the file itself

    @property
    def ok(self) -> bool:
        return not self.errors and all(job.ok for job in self.jobs)


# ----------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE_VALUES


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


def build_job_payload(raw: Mapping[str, Any], *, warn_dropped: bool = True) -> ValidatedJob:
    """Validate ``raw`` (API field names) and return the request body of create/update job.

    Fields that do not apply to the job type are dropped, with a warning when
    ``warn_dropped`` is true (the HTML form passes false: the browser may send them).
    Unknown fields are errors, so a typo does not silently change the kind of job.
    """
    result = ValidatedJob()
    data = {str(k): v for k, v in raw.items() if not _is_blank(v)}

    job_type = str(data.get("job_type", "")).strip()
    if job_type not in JOB_TYPES:
        result.errors.append(f"job_type must be one of: {', '.join(JOB_TYPES)}")
        return result

    allowed = COMMON_FIELDS | TYPE_FIELDS[job_type]
    payload: dict[str, Any] = {"job_type": job_type}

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

    if job_type == "webservice":
        payload.setdefault("name", "webservice")  # the API default, shown in the preview

    name = payload.get("name")
    if not name:
        result.errors.append("name is required")
    elif len(name) > JOB_NAME_MAX_LENGTH or not JOB_NAME_PATTERN.match(name):
        result.errors.append(
            f"Invalid name {name[:60]!r}: use lowercase letters, digits, '-' and '.' "
            f"(at most {JOB_NAME_MAX_LENGTH} characters)"
        )
    if not payload.get("imagename"):
        result.errors.append("image is required")
    if job_type != "webservice" and not payload.get("cmd"):
        result.errors.append("command is required")
    if job_type == "scheduled" and not payload.get("schedule"):
        result.errors.append("schedule is required for scheduled jobs")

    result.payload = payload
    return result


# ----------------------------------------------------------------------
# HTML form <-> payload
# ----------------------------------------------------------------------

_FORM_TEXT_FIELDS = (
    "name",
    "imagename",
    "job_type",
    "cmd",
    "schedule",
    "timeout",
    "retry",
    "replicas",
    "port",
    "port_protocol",
    "publish",
    "memory",
    "cpu",
    "emails",
    "mount",
    "filelog_stdout",
    "filelog_stderr",
)


def raw_from_form(form: Mapping[str, str]) -> dict[str, Any]:
    """Turn the submitted form into the raw dict that ``build_job_payload`` expects."""
    raw: dict[str, Any] = {key: form.get(key, "") for key in _FORM_TEXT_FIELDS}
    raw["filelog"] = form.get("filelog") in ("on", "true", "1")

    kind = form.get("health_check_type", "none")
    if kind in HEALTH_CHECK_TYPES:
        target_key = "script" if kind == "script" else "path"
        raw["health_check"] = {"type": kind, target_key: form.get("health_check_value", "")}
    return raw


def job_to_form_values(job: ToolForgeJob) -> dict[str, str]:
    """Values to prefill the edit form with (everything is a string)."""
    values: dict[str, str] = {}
    for key in ALL_FIELDS:
        if key in ("health_check", "filelog", "imagename"):
            continue
        value = getattr(job, key, None)
        if value is not None:
            values[key] = str(value)

    values["imagename"] = job.imagename or job.image or ""
    if job.filelog:
        values["filelog"] = "on"
    if job.health_check and job.health_check.type:
        values["health_check_type"] = job.health_check.type
        values["health_check_value"] = job.health_check.script or job.health_check.path or ""
    return values


# ----------------------------------------------------------------------
# YAML <-> jobs
# ----------------------------------------------------------------------


def _normalize_yaml_entry(entry: Mapping[Any, Any]) -> tuple[dict[str, Any], list[str]]:
    """Map the keys of one ``jobs.yaml`` entry to API field names."""
    errors: list[str] = []
    raw: dict[str, Any] = {}
    for key, value in entry.items():
        name = str(key).strip().replace("-", "_")
        raw[_YAML_ALIASES.get(name, name)] = value

    for key in _IGNORED_YAML_KEYS:
        raw.pop(key, None)

    script = raw.pop("health_check_script", None)
    http_path = raw.pop("health_check_http", None)
    if not _is_blank(script):
        raw["health_check"] = {"type": "script", "script": script}
    elif not _is_blank(http_path):
        raw["health_check"] = {"type": "http", "path": http_path}

    continuous = raw.pop("continuous", None)
    if _is_blank(raw.get("job_type")):
        if _truthy(continuous) and not _is_blank(continuous):
            raw["job_type"] = "continuous"
        elif not _is_blank(raw.get("schedule")):
            raw["job_type"] = "scheduled"
        else:
            raw["job_type"] = "one-off"
        if raw["job_type"] == "continuous" and not _is_blank(raw.get("schedule")):
            errors.append("A job cannot be both continuous and scheduled")
    return raw, errors


def parse_jobs_yaml(text: str) -> YamlParseResult:
    """Parse and validate the text of a ``jobs.yaml`` file, never raising."""
    result = YamlParseResult()
    if len(text.encode("utf-8")) > MAX_YAML_BYTES:
        result.errors.append(f"The YAML is too big (the limit is {MAX_YAML_BYTES // 1000} KB).")
        return result
    if not text.strip():
        result.errors.append("The YAML is empty.")
        return result

    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        result.errors.append(f"Invalid YAML: {str(exc)[:300]}")
        return result

    if isinstance(document, dict) and isinstance(document.get("jobs"), list):
        document = document["jobs"]
    elif isinstance(document, dict):
        document = [document]  # a single job without the list

    if not isinstance(document, list) or not document:
        result.errors.append("Expected a list of jobs (each entry starts with '- name: ...').")
        return result
    if len(document) > MAX_YAML_JOBS:
        result.errors.append(f"Too many jobs in the file (the limit is {MAX_YAML_JOBS}).")
        return result

    seen: set[str] = set()
    for index, entry in enumerate(document, start=1):
        if not isinstance(entry, Mapping):
            job = ValidatedJob(index=index, errors=["The entry is not a mapping of fields"])
        else:
            raw, errors = _normalize_yaml_entry(entry)
            job = build_job_payload(raw)
            job.errors[:0] = errors
            job.index = index
            if job.name in seen:
                job.errors.append("Duplicate job name in the file")
            seen.add(job.name)
        result.jobs.append(job)
    return result


_EXPORT_DEFAULTS = {"emails": "none", "mount": "all", "retry": 0, "port_protocol": "tcp"}
_EXPORT_OPTIONAL = (
    ("emails", "emails"),
    ("mount", "mount"),
    ("retry", "retry"),
    ("memory", "memory"),
    ("cpu", "cpu"),
    ("timeout", "timeout"),
    ("replicas", "replicas"),
    ("port", "port"),
    ("port-protocol", "port_protocol"),
    ("publish", "publish"),
)


def job_to_yaml_entry(job: ToolForgeJob) -> dict[str, Any]:
    """One entry of ``jobs.yaml`` in the format of ``toolforge jobs load``."""
    entry: dict[str, Any] = {
        "name": job.name,
        "image": job.imagename or job.image,
        "command": job.cmd,
    }
    if job.job_type == "scheduled":
        entry["schedule"] = job.schedule
    elif job.job_type == "continuous":
        entry["continuous"] = True

    for yaml_key, attr in _EXPORT_OPTIONAL:
        value = getattr(job, attr, None)
        if value is None or value == "" or _EXPORT_DEFAULTS.get(attr) == value:
            continue
        entry[yaml_key] = value

    if job.filelog:
        entry["filelog"] = True
        # The API fills in default paths (<name>.out / <name>.err); keep only custom ones.
        if job.filelog_stdout and not job.filelog_stdout.endswith(f"/{job.name}.out"):
            entry["filelog-stdout"] = job.filelog_stdout
        if job.filelog_stderr and not job.filelog_stderr.endswith(f"/{job.name}.err"):
            entry["filelog-stderr"] = job.filelog_stderr

    check = job.health_check
    if check and check.type == "script" and check.script:
        entry["health-check-script"] = check.script
    elif check and check.type == "http" and check.path:
        entry["health_check"] = {"type": "http", "path": check.path}
    return entry


def jobs_to_yaml(jobs: list[ToolForgeJob]) -> str:
    """Text of a ``jobs.yaml`` file. Webservice jobs are skipped (managed with ``webservice``)."""
    entries = [job_to_yaml_entry(job) for job in jobs if job.job_type != "webservice"]
    header = "# Toolforge jobs, exported from the admin panel.\n# Load them back with the 'Load YAML' page.\n"
    return header + yaml.safe_dump(entries, sort_keys=False, allow_unicode=True, default_flow_style=False)


__all__ = [
    "ALL_FIELDS",
    "JOB_NAME_MAX_LENGTH",
    "JOB_NAME_PATTERN",
    "JOB_TYPES",
    "MAX_YAML_BYTES",
    "TYPE_FIELDS",
    "ValidatedJob",
    "YamlParseResult",
    "build_job_payload",
    "job_to_form_values",
    "job_to_yaml_entry",
    "jobs_to_yaml",
    "parse_jobs_yaml",
    "raw_from_form",
]
