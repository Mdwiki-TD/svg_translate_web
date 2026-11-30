"""Tests for the ``load`` classmethods of toolforge_api_types (they use dacite)."""

from __future__ import annotations

import dataclasses

from pydantic import ValidationError
from pydantic import BaseModel, Field
import pytest
import src.main_app.api_services.clients.toolforge.toolforge_api_types as t
from dacite import DaciteError

from src.main_app.api_services.clients.toolforge.toolforge_api_types import (
    EmailOption,
    MountOption,
)

# Helper is the shared base class, not one of the API shapes.
ALL_CLASSES = [
    obj
    for obj in vars(t).values()
    if dataclasses.is_dataclass(obj) and isinstance(obj, type) and obj is not t.Helper and obj.__name__ != "Config"
]


# ---------------------------------------------------------------------------
# Generic behaviour for every dataclass
# ---------------------------------------------------------------------------


class TestGenericBehaviour:
    def test_all_dataclasses_were_discovered(self) -> None:
        assert len(ALL_CLASSES) == 12

    @pytest.mark.parametrize("cls", ALL_CLASSES, ids=lambda c: c.__name__)
    def test_has_load_classmethod(self, cls: type) -> None:
        assert callable(getattr(cls, "load", None)), f"{cls.__name__} has no load()"

    @pytest.mark.parametrize("cls", ALL_CLASSES, ids=lambda c: c.__name__)
    def test_load_empty_dict_gives_all_none(self, cls: type) -> None:
        obj = cls.load({})
        assert isinstance(obj, cls)
        for field in dataclasses.fields(cls):
            if field.default_factory is not dataclasses.MISSING:  # e.g. ToolForgeJob.status
                assert getattr(obj, field.name) == field.default_factory()
            else:
                assert getattr(obj, field.name) is None

    @pytest.mark.parametrize("cls", ALL_CLASSES, ids=lambda c: c.__name__)
    def test_load_ignores_unknown_fields(self, cls: type) -> None:
        obj = cls.load({"some_new_field_from_the_api": 123})
        assert isinstance(obj, cls)
        assert not hasattr(obj, "some_new_field_from_the_api")


# ---------------------------------------------------------------------------
# Simple classes
# ---------------------------------------------------------------------------


class TestSimpleClasses:
    def test_response_messages(self) -> None:
        obj = t.ResponseMessages.load({"info": ["a"], "warning": ["b", "c"], "error": []})
        assert obj.info == ["a"]
        assert obj.warning == ["b", "c"]
        assert obj.error == []

    def test_bare_error_body_is_a_response_messages_not_a_messages_response(self) -> None:
        """4xx bodies are a bare ResponseMessages; MessagesResponse would silently drop them."""
        body = {"error": ["Unable to restart a one-off job"]}

        assert t.ResponseMessages.load(body).error == ["Unable to restart a one-off job"]
        assert t.MessagesResponse.load(body).messages is None  # the shape is not guessed

    @pytest.mark.parametrize(
        "data",
        [
            {"type": "script", "script": "test -e /tmp/ok"},
            {"type": "http", "path": "/healthz"},
        ],
    )
    def test_health_check(self, data: dict) -> None:
        obj = t.HealthCheck.load(data)
        assert obj.type == data["type"]
        assert obj.script == data.get("script")
        assert obj.path == data.get("path")

    def test_health_check_invalid_type(self) -> None:
        with pytest.raises(DaciteError):
            t.HealthCheck.load({"type": "tcp"})

    def test_image(self) -> None:
        obj = t.Image.load({"shortname": "python3.11", "image": "docker-registry/python:3.11"})
        assert obj.shortname == "python3.11"
        assert obj.image == "docker-registry/python:3.11"

    def test_health(self) -> None:
        assert t.Health.load({"status": "OK", "message": "fine"}).status == "OK"
        with pytest.raises(DaciteError):
            t.Health.load({"status": "MAYBE"})


# ---------------------------------------------------------------------------
# Response wrappers
# ---------------------------------------------------------------------------


class TestResponseWrappers:
    def test_messages_response(self) -> None:
        resp = t.MessagesResponse.load({"messages": {"error": ["boom"]}})
        assert resp.messages is not None and resp.messages.error == ["boom"]

    def test_update_response(self) -> None:
        resp = t.UpdateResponse.load({"job_changed": True, "messages": {"info": []}})
        assert resp.job_changed is True
        assert isinstance(resp.messages, t.ResponseMessages)

    def test_images_response(self) -> None:
        resp = t.ImagesResponse.load(
            {
                "images": [
                    {"shortname": "bash", "image": "reg/bash:5"},
                    {"shortname": "php8.2", "image": "reg/php:8.2"},
                ]
            }
        )
        assert resp.images is not None
        assert [i.shortname for i in resp.images] == ["bash", "php8.2"]
        assert all(isinstance(i, t.Image) for i in resp.images)

    def test_quota_response_deeply_nested(self) -> None:
        resp = t.QuotaResponse.load(
            {
                "quota": {
                    "categories": [
                        {
                            "name": "Basic",
                            "items": [
                                {"name": "Running jobs", "limit": "10", "used": "3"},
                                {"name": "Memory", "limit": "1G", "used": "512M"},
                            ],
                        },
                        {"name": "Empty", "items": []},
                    ]
                },
                "messages": {"info": ["hi"]},
            }
        )
        assert isinstance(resp.quota, t.Quota)
        assert resp.quota.categories is not None
        cat = resp.quota.categories[0]
        assert isinstance(cat, t.QuotaCategory)
        assert cat.name == "Basic"
        assert cat.items is not None and isinstance(cat.items[1], t.QuotaItem)
        assert cat.items[1].limit == "1G"
        assert resp.quota.categories[1].items == []

    def test_quota_item_requires_string_values(self) -> None:
        with pytest.raises(DaciteError):
            t.QuotaItem.load({"name": "x", "limit": 10, "used": 3})

    def test_health_response(self) -> None:
        resp = t.HealthResponse.load(
            {"health": {"status": "ERROR", "message": "db down"}, "messages": {"error": ["db down"]}}
        )
        assert isinstance(resp.health, t.Health)
        assert resp.health.status == "ERROR"
        assert resp.messages is not None and resp.messages.error == ["db down"]


# ---------------------------------------------------------------------------
# test literals (EmailOption, MountOption)
# ---------------------------------------------------------------------------


class ToolforgeJobConfig(BaseModel):
    emails: EmailOption = "none"
    mount: MountOption = "all"
    command: str = Field(min_length=1)


class TestToolforgeJobConfigModel:
    # Verify default values and explicit valid literal assignments
    def test_defaults(self) -> None:
        config = ToolforgeJobConfig(command="python app.py")

        assert config.emails == "none"
        assert config.mount == "all"

    @pytest.mark.parametrize("emails", ["none", "all", "onfinish", "onfailure"])
    def test_valid_email_options(self, emails: EmailOption) -> None:
        config = ToolforgeJobConfig(
            emails=emails,
            command="job.sh",
        )
        assert config.emails == emails

    @pytest.mark.parametrize("mount", ["all", "none"])
    def test_valid_mount_options(self, mount: MountOption) -> None:
        config = ToolforgeJobConfig(
            mount=mount,
            command="web.sh",
        )
        assert config.mount == mount

    @pytest.mark.parametrize(
        ("field_name", "bad_value"),
        [
            ("emails", "onerror"),
            ("mount", "selected"),
        ],
    )
    def test_invalid_literal_values_raise_validation_error(
        self,
        field_name: str,
        bad_value: str,
    ) -> None:
        payload = {"command": "run.sh", field_name: bad_value}

        with pytest.raises(ValidationError) as exc_info:
            ToolforgeJobConfig(**payload)  # pyright: ignore[reportArgumentType]

        assert field_name in str(exc_info.value)
