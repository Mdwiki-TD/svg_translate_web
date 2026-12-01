"""Flask-WTF form used to create AND edit a Toolforge job.

The form only takes care of the HTML side (CSRF, rendering, reading the submitted values).
All the real validation stays in ``ValidatedJob.build_payload`` so the HTML form keep applying exactly the same rules.

Create::

    form = JobForm(images=page.images, values=page.values)

Edit (``page`` is the ``JobFormPage`` built by ``JobFormPage.form_page``)::

    form = JobForm(images=page.images, values=page.values, editing=True)

Then ``form.validate_on_submit()``; the checked definition is ``form.validated`` (a
``ValidatedJob``, request body in ``form.payload``). In the template:
``{{ form.render(cancel_url=...) }}``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from flask_wtf import FlaskForm
from markupsafe import Markup
from wtforms import BooleanField, SelectField, StringField
from wtforms.widgets import NumberInput

from .job_form_render import render_form
from .validated_job import (  # adjust the import paths to your package
    COMMON_FIELDS,
    EMAIL_OPTIONS,
    HEALTH_CHECK_TYPES,
    JOB_TYPES,
    MOUNT_OPTIONS,
    PORT_PROTOCOLS,
    TYPE_FIELDS,
    ValidatedJob,
)

# Form fields that do not exist in the API with the same name.
_API_KEY = {"health_check_type": "health_check", "health_check_value": "health_check"}

# Only for the browser's ``required`` attribute; the server validates everything again.
REQUIRED_TYPES = {
    "name": "one-off scheduled continuous",
    "cmd": "one-off scheduled continuous",
    "schedule": "scheduled",
}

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
    """Turn the submitted form into the raw dict that ``ValidatedJob.build_payload`` expects."""
    raw: dict[str, Any] = {key: form.get(key, "") for key in _FORM_TEXT_FIELDS}
    raw["filelog"] = form.get("filelog") in ("on", "true", "1")

    kind = form.get("health_check_type", "none")
    if kind in HEALTH_CHECK_TYPES:
        target_key = "script" if kind == "script" else "path"
        raw["health_check"] = {"type": kind, target_key: form.get("health_check_value", "")}

    return raw


def applicable_types(key: str) -> str:
    """Space separated job types a field applies to; '' when it applies to every type."""
    key = _API_KEY.get(key, key)
    if key in COMMON_FIELDS:
        return ""
    types = [job_type for job_type in JOB_TYPES if key in TYPE_FIELDS[job_type]]
    return "" if len(types) == len(JOB_TYPES) else " ".join(types)


def _choices(options: Iterable[str]) -> list[tuple[str, str]]:
    return [(option, option) for option in options]


class JobForm(FlaskForm):
    job_type = SelectField("Type", choices=_choices(JOB_TYPES), default="one-off")
    name = StringField(
        "Name",
        description="Lowercase letters, digits, '-' and '.' (max 52). Webservice: optional.",
        render_kw={"placeholder": "my-job"},
    )
    # Choices are filled in __init__; the value is validated by ValidatedJob (images built with
    # the build service, "tool-x/tool-x:latest", are not in the list).
    imagename = SelectField("Image", choices=[], default="", validate_choice=False, render_kw={"required": True})
    cmd = StringField(
        "Command",
        description="Webservice: optional (the default start command of the image is used).",
        render_kw={"placeholder": "python3 ~/www/python/src/script.py"},
    )

    schedule = StringField(
        "Schedule (cron)",
        description="Cron expression or @hourly, @daily, @weekly...",
        render_kw={"placeholder": "0 3 * * *"},
    )
    timeout = StringField("Timeout (seconds)", widget=NumberInput(min=0))
    retry = StringField(
        "Retries", widget=NumberInput(min=0, max=5), description="0 to 5.", render_kw={"placeholder": "0"}
    )

    replicas = StringField("Replicas", widget=NumberInput(min=1))
    port = StringField("Port", widget=NumberInput(min=1, max=65535), description="Webservice default: 8000.")
    port_protocol = SelectField("Port protocol", choices=_choices(PORT_PROTOCOLS), default=PORT_PROTOCOLS[0])
    publish = StringField("Publish")

    health_check_type = SelectField("Health check", choices=_choices(("none", *HEALTH_CHECK_TYPES)), default="none")
    health_check_value = StringField("Health check script or path", render_kw={"placeholder": "./check.sh or /health"})

    cpu = StringField("CPU", render_kw={"placeholder": "0.5"})
    memory = StringField("Memory", render_kw={"placeholder": "512Mi"})
    emails = SelectField("Emails", choices=_choices(EMAIL_OPTIONS), default="none")
    mount = SelectField("Mount", choices=_choices(MOUNT_OPTIONS), default="all")

    filelog = BooleanField("Write stdout and stderr to files")
    filelog_stdout = StringField("Stdout file", render_kw={"placeholder": "default: ~/<name>.out"})
    filelog_stderr = StringField("Stderr file", render_kw={"placeholder": "default: ~/<name>.err"})

    def __init__(
        self,
        *args: Any,
        images: Iterable[Any] = (),
        values: Mapping[str, str] | None = None,
        editing: bool = False,
        **kwargs: Any,
    ):
        """``values``: initial values, as built by ``job_to_form_values`` (form field names)."""
        initial = dict(values or {})
        kwargs.setdefault("data", initial)
        super().__init__(*args, **kwargs)

        self.images = list(images)
        self.editing = editing
        self.result: ValidatedJob | None = None
        self.job_errors: list[str] = []

        choices = [("", "Select an image")]
        choices += [
            (image.shortname, f"{image.shortname} — {image.image}" if getattr(image, "image", "") else image.shortname)
            for image in self.images
        ]
        current_image = initial.get("imagename")
        if current_image and current_image not in dict(choices):
            choices.append((current_image, current_image))
        self.imagename.choices = choices

        if self.editing:
            # The type and the name of an existing job cannot change: whatever was posted is ignored.
            self.job_type.data = initial.get("job_type", "")
            self.name.data = initial.get("name", "")
            self.job_type.render_kw = {**(self.job_type.render_kw or {}), "disabled": True}
            self.name.render_kw = {**(self.name.render_kw or {}), "readonly": True}

    # -- rendering ------------------------------------------------------------

    def types_for(self, field_name: str) -> str:
        return applicable_types(field_name)

    def required_types_for(self, field_name: str) -> str:
        return REQUIRED_TYPES.get(field_name, "")

    def render(self, **options: Any) -> Markup:
        """HTML of the form: ``cancel_url``, ``submit_label``, ``form_id`` (see ``render_form``)."""
        return render_form(self, **options)

    # -- submitted values -----------------------------------------------------

    @property
    def submitted(self) -> dict[str, str]:
        """The values like ``request.form`` would hold, for services that take a form mapping.

        Like the browser does, fields of other job types are left out, and the locked type and
        name of an edited job are the real ones, not what was posted.
        """
        job_type = self.job_type.data
        values: dict[str, str] = {}
        for field in self:
            if field.name == "csrf_token":
                continue
            types = applicable_types(field.name).split()
            if types and job_type not in types:
                continue
            if field.type == "BooleanField":
                if field.data:
                    values[field.name] = "on"
            else:
                values[field.name] = "" if field.data is None else str(field.data)
        return values

    def to_raw(self) -> dict[str, Any]:
        """Submitted values with API field names, as ``ValidatedJob.build_payload`` expects."""
        return raw_from_form(self.submitted)

    # -- validation -----------------------------------------------------------

    def validate(self, extra_validators: Any = None) -> bool:
        self.result = None
        self.job_errors = []
        if not super().validate(extra_validators=extra_validators):  # CSRF and the basic field checks
            return False
        self.result = ValidatedJob.build_payload(self.to_raw(), self.images, warn_dropped=False)
        self.job_errors = list(self.result.errors)
        return self.result.ok

    @property
    def validated(self) -> ValidatedJob:
        """The checked definition; only available after a successful ``validate_on_submit()``."""
        if self.result is None or not self.result.ok:
            raise ValueError("the form has not been validated successfully")
        return self.result

    @property
    def payload(self) -> dict[str, Any]:
        """Request body of create/update job; only meaningful after a successful validation."""
        return self.result.payload if self.result else {}
