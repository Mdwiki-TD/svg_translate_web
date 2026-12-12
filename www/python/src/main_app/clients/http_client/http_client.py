"""HTTP client service for unified web requests."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

import requests

from .http_client_helper import HttpHelper
from .objects import GetWithRetryData

logger = logging.getLogger(__name__)


class ApiRequestError(Exception):
    """Raised when an API request fails after all retries or receives fatal responses."""


class HttpClient(HttpHelper):
    """HTTP client wrapper providing standardized methods for HTTP requests.

    - ``get`` / ``post`` / ``request`` return a raw ``requests.Response``.
    - ``safe_request`` never raises and returns a result dict with
      ``output``, ``error``, ``error_code`` and ``http_code``.

    When ``use_session=True`` a single ``requests.Session`` is created and
    reused for every request (connection pooling, persistent cookies).
    Call :meth:`close` when done, or use the client as a context manager.
    """

    def __init__(
        self,
        default_timeout: float = 30.0,
        user_agent: str | None = None,
        use_session: bool = False,
        session: requests.Session | None = None,
    ) -> None:
        self.default_timeout = default_timeout
        self.user_agent = user_agent or self._user_agent
        self.use_session = use_session
        self._session: requests.Session | None = session or (requests.Session() if use_session else None)

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------
    @property
    def session(self) -> requests.Session | None:
        """The underlying ``requests.Session`` (``None`` if not used)."""
        return self._session

    def close(self) -> None:
        """Close the session (if any). Safe to call multiple times."""
        if self._session is not None:
            self._session.close()
            self._session = None

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @property
    def _user_agent(self) -> str:
        user_agent = os.getenv(
            "USER_AGENT",
            "mytool/1.0 (https://mytool.toolforge.org; tools.mytool@toolforge.org)",
        )
        return user_agent

    def _prepare_headers(self, headers: dict[str, str] | None) -> dict[str, str]:
        req_headers = dict(headers) if headers is not None else {}
        if not any(key.lower() == "user-agent" for key in req_headers):
            req_headers["User-Agent"] = self.user_agent
        return req_headers

    def _send(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None,
        timeout: float | None,
        **kwargs: Any,
    ) -> requests.Response:
        """Single place where every request is actually sent."""
        # Reuse the session when enabled, otherwise fall back to one-off requests.
        sender = self._session.request if self._session is not None else requests.request
        return sender(
            method=method.upper(),
            url=url,
            headers=self._prepare_headers(headers),
            timeout=timeout if timeout is not None else self.default_timeout,
            **kwargs,
        )

    # ------------------------------------------------------------------
    # Raw-response API
    # ------------------------------------------------------------------
    def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        auth: Any = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> requests.Response:
        """Perform an HTTP GET request."""
        return self._send(
            "GET",
            url,
            headers,
            timeout,
            params=params,
            auth=auth,
            **kwargs,
        )

    def post(
        self,
        url: str,
        data: Any = None,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        auth: Any = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> requests.Response:
        """Perform an HTTP POST request."""
        return self._send(
            "POST",
            url,
            headers,
            timeout,
            data=data,
            json=json,
            params=params,
            auth=auth,
            **kwargs,
        )

    def request(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        auth: Any = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> requests.Response:
        """Perform a generic HTTP request."""
        json_payload = kwargs.pop("json", json_data)
        return self._send(
            method,
            url,
            headers,
            timeout,
            params=params,
            data=data,
            json=json_payload,
            auth=auth,
            **kwargs,
        )

    # ------------------------------------------------------------------
    # Safe (dict-result) API
    # ------------------------------------------------------------------
    def safe_request(
        self,
        url: str,
        method: str = "GET",
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 15.0,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Perform a request without raising; return a result dict.

        Keys: ``output`` (body on HTTP 200), ``error``, ``error_code``, ``http_code``.
        """
        result: dict[str, Any] = {
            "output": "",
            "error": "",
            "error_code": "",
            "http_code": 0,
        }

        try:
            response = self.request(
                method=method.upper(),
                url=url,
                params=params,
                data=data,
                json_data=json_data,
                headers=headers,
                timeout=timeout,
                **kwargs,
            )
        except requests.Timeout:
            result["error"] = "Request timed out"
            result["error_code"] = "TIMEOUT"
            logger.error("Timeout while requesting: %s", url)
            return result
        except Exception as exc:
            result["error"] = str(exc)
            result["error_code"] = "REQUEST_ERROR"
            logger.error("Request failed for %s: %s", url, exc)
            return result

        result["http_code"] = response.status_code

        if response.status_code != 200:
            logger.error("HttpClient: API returned HTTP %s for %s", response.status_code, url)
            result["error"] = "HTTP_ERROR"
            result["error_code"] = str(response.status_code)

            # check Cloudflare protection
            if "Just a moment..." in response.text:
                logger.error("Cloudflare protection detected for %s", url)
                result["error"] = "CLOUDFLARE_PROTECTION"
            else:
                logger.error(repr(response.text))

            return result

        result["output"] = response.text
        return result

    def get_url_json(self, url: str, **kwargs: Any) -> dict | None:
        """Fetch URL content and parse as JSON.

        Args:
            url: URL to fetch
            timeout: Request timeout in seconds

        Returns:
            Parsed JSON as dictionary, None on error
        """
        try:
            response = self.get(url, **kwargs)
            response.raise_for_status()
            return response.json()
        except (json.JSONDecodeError, ValueError) as e:
            logger.debug(f"JSON Decode Error: {e}\n{url}")
        except requests.RequestException as e:
            logger.debug(f"Request Error: {e}\n{url}")
        return None

    def parse_retry_after(self, retry_after: str | int | None) -> int:
        """Parse the Retry-After header value, defaulting to 5 seconds."""
        try:
            wait_time = int(retry_after) if retry_after else 5
        except ValueError:
            wait_time = 5

        return wait_time

    def _handle_response(
        self,
        response: requests.Response,
        attempts: int,
        max_attempts: int,
    ) -> tuple[GetWithRetryData | None, int]:
        """Decide what to do with a response.

        Returns:
            A tuple ``(final_result, wait_time)``.
            ``final_result`` is ``None`` when the request should be retried.
            ``wait_time`` is the number of seconds to wait before retrying
            (0 when no wait is needed).
        """
        status = response.status_code

        # Success: return the content immediately
        if status == 200:
            return (
                GetWithRetryData(
                    content=response.content,
                    success=True,
                    status_code=200,
                    attempts=attempts,
                    wait_time=None,
                ),
                0,
            )

        # Not found: no point in retrying
        if status == 404:
            return (
                GetWithRetryData(
                    content=None,
                    success=False,
                    status_code=404,
                    attempts=attempts,
                    msg="Not found",
                    wait_time=None,
                ),
                0,
            )

        # Rate limiting (HTTP 429)
        if status == 429:
            retry_after = response.headers.get("Retry-After")
            wait_time = self.parse_retry_after(retry_after)

            logger.error(f"Hit 429 (Rate Limit). Attempt {attempts + 1}/{max_attempts}. Waiting {wait_time}s...")

            # Waiting too long: give up and let the caller decide
            if wait_time > 10:
                logger.error(f"wait time {wait_time} > 10")
                return (
                    GetWithRetryData(
                        content=None,
                        success=False,
                        status_code=429,
                        attempts=attempts,
                        msg=f"Hit 429 (Rate Limit). wait time: {wait_time}s",
                        wait_time=wait_time,
                    ),
                    wait_time,
                )

            # Short wait: ask the caller to sleep and retry
            return None, wait_time

        # Other HTTP errors (e.g., 500, 503): raises HTTPError, which the
        # caller catches as a RequestException and retries
        response.raise_for_status()
        return None, 0

    def get_with_retry_obj(
        self,
        url: str,
        max_attempts: int = 5,
    ) -> GetWithRetryData:
        """
        Get a URL with retry logic for handling rate limiting and network errors.
        """
        wait_time = 0
        attempts = 0
        while attempts < max_attempts:
            try:
                response = self.request(method="GET", url=url)

                result, retry_wait = self._handle_response(response, attempts, max_attempts)

                # Final result (success, 404, or giving up on a long 429 wait)
                if result is not None:
                    return result

                # Retry requested: remember the last 429 wait and sleep
                if retry_wait:
                    wait_time = retry_wait
                    time.sleep(retry_wait)

            except requests.RequestException as e:
                # Handle network failures, timeouts, HTTP 5xx, etc.
                logger.error(f"Connection error on attempt {attempts + 1}/{max_attempts}: {e}. Retrying in 2s...")
                time.sleep(2)

            attempts += 1

        # All attempts failed
        return GetWithRetryData(
            content=None,
            success=False,
            # status_code=429,
            wait_time=wait_time,
            attempts=attempts,
        )

    def request_with_retry(
        self,
        url: str,
        params: dict[str, Any],
        max_retries: int = 3,
        timeout: float = 20.0,
        backoff_factor: float = 1.0,
    ) -> dict[str, Any]:
        """Perform an HTTP GET request with retry and exponential backoff.

        Raises ApiRequestError on failure.
        """
        last_error: Exception | None = None

        for attempt in range(1, max_retries + 1):
            try:
                response = self.get(url, params=params, timeout=timeout)
                if response.status_code == 200:
                    try:
                        res_json: dict[str, Any] = response.json()
                        return res_json
                    except (json.JSONDecodeError, ValueError) as json_err:
                        raise ApiRequestError(f"Corrupt JSON response from {url}: {json_err}") from json_err
                elif response.status_code in (429, 500, 502, 503, 504):
                    logger.warning(
                        "HTTP %s from %s (attempt %d/%d)",
                        response.status_code,
                        url,
                        attempt,
                        max_retries,
                    )
                else:
                    raise ApiRequestError(f"Fatal HTTP {response.status_code} from {url}")
            except (
                requests.Timeout,
                requests.ConnectionError,
                requests.RequestException,
            ) as exc:
                last_error = exc
                logger.warning(
                    "Request error for %s (attempt %d/%d): %s",
                    url,
                    attempt,
                    max_retries,
                    exc,
                )

            if attempt < max_retries:
                time.sleep(backoff_factor * (2 ** (attempt - 1)))

        error_msg = f"Request to {url} failed after {max_retries} attempts: {last_error}"
        raise ApiRequestError(error_msg) from last_error


__all__ = [
    "ApiRequestError",
    "HttpClient",
]
