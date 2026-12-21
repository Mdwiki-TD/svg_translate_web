"""Unit tests for OAuth mwclient site builder (no network)."""

from __future__ import annotations

from unittest.mock import MagicMock

from cryptography.fernet import Fernet
from src.main_app.clients.api_services.wiki_clients.wikisite_client import (
    WikiSiteClient,
    coerce_encrypted,
)
from src.main_app.core.crypto import CryptoService


class TestCoerceEncrypted:
    def test_coerce_encrypted_supported_types(self) -> None:
        assert coerce_encrypted(b"bytes") == b"bytes"
        assert coerce_encrypted(bytearray(b"array")) == b"array"
        assert coerce_encrypted(memoryview(b"view")) == b"view"
        assert coerce_encrypted("string") == b"string"

    def test_coerce_encrypted_invalid_and_none(self) -> None:
        assert coerce_encrypted(None) is None
        assert coerce_encrypted(123) is None
        assert coerce_encrypted([1, 2, 3]) is None
        assert coerce_encrypted(None) is None

    def test_coerce_encrypted_bytes(self) -> None:
        result = coerce_encrypted(b"test-bytes")
        assert result == b"test-bytes"

    def test_coerce_encrypted_bytearray(self) -> None:
        result = coerce_encrypted(bytearray(b"test-bytearray"))
        assert result == b"test-bytearray"

    def test_coerce_encrypted_memoryview(self) -> None:
        result = coerce_encrypted(memoryview(b"test-memoryview"))
        assert result == b"test-memoryview"

    def test_coerce_encrypted_str(self) -> None:
        result = coerce_encrypted("test-string")
        assert result == b"test-string"

    def test_coerce_encrypted_invalid_type(self) -> None:
        result = coerce_encrypted(12345)
        assert result is None

    def test_coerce_encrypted_list(self) -> None:
        result = coerce_encrypted([1, 2, 3])
        assert result is None


class TestGetUserSite:
    def test_get_user_site_none_user(self) -> None:
        assert WikiSiteClient().get_user_site("test.wikipedia.org", None) is None

    def test_get_user_site_missing_access_token(self) -> None:
        user = {"access_secret": b"secret"}
        assert WikiSiteClient().get_user_site("test.wikipedia.org", user) is None

    def test_get_user_site_missing_access_secret(self) -> None:
        user = {"access_token": b"token"}
        assert WikiSiteClient().get_user_site("test.wikipedia.org", user) is None

    def test_get_user_site_empty_tokens(self) -> None:
        user = {"access_token": b"", "access_secret": b"secret"}
        assert WikiSiteClient().get_user_site("test.wikipedia.org", user) is None

    def test_get_user_site_success(self) -> None:

        user = {
            "access_token": CryptoService().encrypt("my-access-key"),
            "access_secret": CryptoService().encrypt("my-access-secret"),
        }
        site = WikiSiteClient()._get_user_site(
            "test.wikipedia.org",
            user,
            force_login=False,
            do_init=False,
        )

        assert site is not None

    def test_get_user_site(self):
        crypto_service = MagicMock()
        crypto_service.encrypt = MagicMock()

        mock_settings = MagicMock()
        mock_settings.oauth = MagicMock()
        mock_settings.oauth.consumer_key = "consumer_key"
        mock_settings.oauth.consumer_secret = "consumer_secret"
        mock_settings.oauth.encryption_key = Fernet.generate_key().decode("utf-8")
        mock_settings.other.user_agent = "user_agent"

        user = {"access_token": b"token", "access_secret": b"secret"}

        client = WikiSiteClient(app_settings=mock_settings, crypto_service=crypto_service)
        site = client._get_user_site(
            "test.wikipedia.org",
            user,
            force_login=False,
            do_init=False,
        )
        assert site is not None

    def test_get_user_site_no_user(self):
        assert WikiSiteClient().get_user_site("test.wikipedia.org", None) is None

    def test_get_user_site_no_tokens(self):
        assert WikiSiteClient().get_user_site("test.wikipedia.org", {}) is None
