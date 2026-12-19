"""Symmetric encryption helpers for storing OAuth secrets."""

from __future__ import annotations

import logging

from cryptography.fernet import Fernet, InvalidToken

from ..config import Settings

logger = logging.getLogger(__name__)


class CryptoService:
    """Symmetric encryption using Fernet.

    The encryption key must be passed in at construction time
    (sourced from the TOKEN_ENCRYPTION_KEY environment variable).
    """

    def __init__(
        self,
        app_settings: Settings | None = None,
    ) -> None:
        app_settings = app_settings or Settings.load()
        if not app_settings.oauth or not app_settings.oauth.encryption_key:
            raise RuntimeError("OAUTH_ENCRYPTION_KEY must be configured before using the crypto helpers")

        enc_key = app_settings.oauth.encryption_key
        key_bytes = enc_key.encode() if isinstance(enc_key, str) else enc_key

        try:
            self._fernet = Fernet(key_bytes)
        except ValueError as exc:
            logger.error("Invalid Fernet key (OAUTH_ENCRYPTION_KEY): %s", exc)
            raise

    def generate_key(self) -> str:
        """Utility: generate a new Fernet key."""
        return Fernet.generate_key().decode("utf-8")

    def encrypt(self, plaintext: str) -> bytes:
        """Encrypt a UTF-8 string and return the raw Fernet token bytes."""
        return self._fernet.encrypt(plaintext.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        """Decrypt a Fernet token and return the UTF-8 string contents."""

        try:
            decrypted = self._fernet.decrypt(ciphertext)
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt stored token") from exc
        return decrypted.decode("utf-8")


__all__ = [
    "CryptoService",
]
