"""Helpers for creating OAuth-authenticated MediaWiki clients."""

from __future__ import annotations

import logging
import os
from typing import Any

import requests
from mwclient.client import Site

from ....config import Settings
from ....core.crypto import CryptoService

logger = logging.getLogger(__name__)


def coerce_encrypted(value: object) -> bytes | None:
    """Coerce supported token representations into UTF-8 bytes."""
    if value is None:
        return None
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, str):
        return value.encode("utf-8")
    return None


class WikiSiteClient:
    """Helper for creating OAuth-authenticated MediaWiki clients."""

    def __init__(
        self,
        app_settings: Settings | None = None,
        crypto_service: CryptoService | None = None,
    ) -> None:
        self.app_settings = app_settings or Settings.load()
        self.crypto_service = crypto_service

        self.user_agent = self.app_settings.other.user_agent
        self.consumer_key = self.app_settings.oauth.consumer_key
        self.consumer_secret = self.app_settings.oauth.consumer_secret

    def _get_user_site(
        self,
        wiki_domain: str,
        user: dict[str, Any] | None,
        force_login: bool = True,
        do_init: bool = True,
    ) -> Site | None:
        if user is None:
            return None

        if not self.consumer_key or not self.consumer_secret:
            logger.warning("MediaWiki OAuth consumer not configured")
            return None

        access_token = coerce_encrypted(user.get("access_token"))
        access_secret = coerce_encrypted(user.get("access_secret"))

        if not access_token or not access_secret:
            return None

        crypto_service = self.crypto_service or CryptoService(app_settings=self.app_settings)

        try:
            decrypted_key = crypto_service.decrypt(access_token)
            decrypted_secret = crypto_service.decrypt(access_secret)
        except ValueError:
            logger.error("Failed to decrypt access token")
            return None

        try:
            return Site(
                wiki_domain,
                scheme="https",
                clients_useragent=self.user_agent,
                consumer_token=self.consumer_key,
                consumer_secret=self.consumer_secret,
                access_token=decrypted_key,
                access_secret=decrypted_secret,
                force_login=force_login,
                do_init=do_init,
            )
        except requests.exceptions.ReadTimeout as exc:  # pragma: no cover - network interaction
            logger.error(f"Failed to build OAuth site, {str(exc)}")
            return None
        except requests.exceptions.ConnectionError:  # pragma: no cover - network interaction
            logger.error("Failed to build OAuth site, connection error")
            return None
        except Exception as exc:  # pragma: no cover - network interaction
            logger.exception("Failed to build OAuth site", exc_info=exc)
            return None

    def get_cronjob_site(self, domain: str) -> Site | None:
        """Build an unauthenticated MediaWiki client for background jobs."""
        try:
            return Site(
                domain,
                scheme="https",
                clients_useragent=self.user_agent,
                force_login=False,
            )
        except requests.exceptions.ReadTimeout as exc:  # pragma: no cover - network interaction
            logger.error(f"Failed to build OAuth site, {str(exc)}")
            return None
        except requests.exceptions.ConnectionError:  # pragma: no cover - network interaction
            logger.error("Failed to build OAuth site, connection error")
            return None
        except Exception as exc:  # pragma: no cover - network interaction
            logger.exception("Failed to build OAuth site", exc_info=exc)
            return None

    def _cron_job_enabled(self) -> bool:
        return os.getenv("CRON_JOB", "false").lower() == "true"

    def get_user_site(self, wiki_domain: str, user: dict[str, Any] | None) -> Site | None:
        """Return an OAuth-authenticated site, or a cronjob site when applicable."""
        if self._cron_job_enabled() or (user and user.get("username") == "Background job"):
            return self.get_cronjob_site(wiki_domain)

        return self._get_user_site(wiki_domain, user)


__all__ = [
    "WikiSiteClient",
    "coerce_encrypted",
]
