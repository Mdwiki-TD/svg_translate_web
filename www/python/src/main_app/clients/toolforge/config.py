"""Centralised configuration for the OpenRouter integration."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import ClassVar

from ...config.classes import env_bool

logger = logging.getLogger(__name__)


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default)


@dataclass
class ToolforgeApiConfig:
    """
    All ToolforgeApi client in one place.
    """

    _loaded: ClassVar[ToolforgeApiConfig | None] = None

    # --- API connection ---
    API_URL: str = "https://api.svc.tools.eqiad1.wikimedia.cloud:30003"  # inside toolforge environment
    EXTERNAL_API_URL: str = "https://api.svc.toolforge.org"  # external endpoint

    TOOLS_DEPLOY_TOKEN: str | None = None
    use_test_service: bool = False
    REQUEST_TIMEOUT: int = 15  # seconds
    TOOL_NAME: str = "tool_name"

    @classmethod
    # @lru_cache(maxsize=1)
    def load(cls) -> ToolforgeApiConfig:
        data = cls()
        data.TOOLS_DEPLOY_TOKEN = _env("TOOLS_DEPLOY_TOKEN", "") or None
        data.TOOL_NAME = _env("TOOL_NAME", "tool_name")
        data.use_test_service = env_bool("USE_TOOLFORGE_JOBS_API_TEST_SERVICE", False)
        return data


__all__ = [
    "ToolforgeApiConfig",
]
