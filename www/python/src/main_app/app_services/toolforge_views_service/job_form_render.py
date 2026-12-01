"""HTML of the job form, built with ``markupsafe`` (no template macros).

Every dynamic text goes through ``escape``; only the constants of this module are trusted.
Layout and field order live in ``_MAIN_FIELDS`` / ``_RESOURCE_FIELDS``; which job types show a
field comes from ``JobForm.types_for`` (so from ``TYPE_FIELDS``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from markupsafe import Markup, escape

# (field name, bootstrap columns)
_MAIN_FIELDS = (
    ("job_type", 6),
    ("name", 6),
    ("imagename", 6),
    ("cmd", 12),
    ("schedule", 6),
    ("timeout", 6),
    ("retry", 6),
    ("replicas", 6),
    ("port", 6),
    ("port_protocol", 6),
    ("publish", 6),
    ("health_check_type", 6),
    ("health_check_value", 6),
)
_RESOURCE_FIELDS = (("cpu", 3), ("memory", 3), ("emails", 3), ("mount", 3))
_LOG_FIELDS = (("filelog_stdout", 6), ("filelog_stderr", 6))

_SCRIPT = Markup(
    """
<script>
(function () {
  // Show the field groups of the selected job type; disable the others so they are not submitted.
  // (When editing, the type select is disabled but still holds the job's type.)
  const typeEl = document.getElementById("job_type");
  const groups = document.querySelectorAll("[data-types]");
  const hints = {
    "one-off": "Runs once, now.",
    "scheduled": "Runs on a cron schedule.",
    "continuous": "Always running; restarted if it stops.",
    "webservice": "Web server of the tool; the name defaults to \\"webservice\\"."
  };

  function update() {
    const type = typeEl.value;
    groups.forEach(function (group) {
      const show = group.dataset.types.split(" ").includes(type);
      group.hidden = !show;
      group.querySelectorAll("input, select, textarea").forEach(function (el) { el.disabled = !show; });
    });
    document.querySelectorAll("[data-required-types]").forEach(function (el) {
      el.required = !el.disabled && el.dataset.requiredTypes.split(" ").includes(type);
    });
    const hint = document.getElementById("type-help");
    if (hint) hint.textContent = hints[type] || "";
  }

  typeEl.addEventListener("change", update);
  update();
})();
</script>
"""
)


def _join(parts: Iterable[Any]) -> Markup:
    return Markup("").join(parts)


def _el(tag: str, content: Any = "", **attrs: Any) -> Markup:
    """``<tag attrs>content</tag>``; ``class_`` is written ``class``; None/False attributes are skipped."""
    rendered = Markup("")
    for key, value in attrs.items():
        key = "class" if key == "class_" else key
        if value is None or value is False:
            continue
        rendered += Markup(" {}").format(key) if value is True else Markup(' {}="{}"').format(key, value)
    return Markup("<{tag}{attrs}>{content}</{tag}>").format(tag=Markup(tag), attrs=rendered, content=escape(content))


def _field(form: Any, name: str, cols: int = 6, help_text: str = "", help_id: str = "") -> Markup:
    field = form[name]
    css = ("form-select" if field.type == "SelectField" else "form-control") + (" is-invalid" if field.errors else "")
    required_types = form.required_types_for(name)
    extra = {"data-required-types": required_types} if required_types else {}

    parts = [field.label(class_="form-label"), field(class_=css, **extra)]
    parts += [_el("div", error, class_="invalid-feedback") for error in field.errors]
    text = help_text or field.description
    if text or help_id:
        parts.append(_el("div", text, class_="form-text", id=help_id or None))
    return _el("div", _join(parts), class_=f"col-md-{cols}", **{"data-types": form.types_for(name) or None})


def _errors(form: Any) -> Markup:
    csrf = getattr(form, "csrf_token", None)
    messages = [*(csrf.errors if csrf is not None else ()), *form.job_errors]
    if not messages:
        return Markup("")
    items = _join(_el("li", message) for message in messages)
    return _el("div", _el("ul", items, class_="mb-0"), class_="alert alert-danger")


def _image_help(form: Any) -> str:
    count = len(form.images)
    return "Short name of a Toolforge image" + (f" ({count} available)" if count else "") + "."


def render_form(form: Any, cancel_url: str = "#", submit_label: str = "", form_id: str = "job-form") -> Markup:
    """The whole ``<form>`` (fields, buttons) plus the script that shows the fields of the job type."""
    submit_label = submit_label or ("Save changes" if form.editing else "Create job")

    main = [
        _field(
            form,
            name,
            cols,
            help_id="type-help" if name == "job_type" else "",
            help_text=_image_help(form) if name == "imagename" else "",
        )
        for name, cols in _MAIN_FIELDS
    ]
    resources = [_field(form, name, cols) for name, cols in _RESOURCE_FIELDS]

    filelog_box = _el(
        "div",
        _el(
            "div",
            _join([form.filelog(class_="form-check-input"), form.filelog.label(class_="form-check-label")]),
            class_="form-check",
        ),
        class_="col-12",
    )
    logs = [filelog_box, *(_field(form, name, cols) for name, cols in _LOG_FIELDS)]

    buttons = _el(
        "div",
        _join(
            [
                _el("button", submit_label, type="submit", class_="btn btn-primary"),
                _el("a", "Cancel", class_="btn btn-outline-secondary", href=cancel_url),
            ]
        ),
        class_="d-flex gap-2",
    )

    body = _join(
        [
            form.hidden_tag(),
            _errors(form),
            _el("div", _join(main), class_="row g-3 mb-4"),
            _el("h5", "Resources and options"),
            _el("div", _join(resources), class_="row g-3 mb-4"),
            _el("div", _join(logs), class_="row g-3 mb-4", **{"data-types": form.types_for("filelog") or None}),
            buttons,
        ]
    )
    return _join([_el("form", body, method="post", id=form_id), _SCRIPT])


__all__ = [
    "render_form",
]
