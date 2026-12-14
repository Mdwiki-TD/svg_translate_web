"""Unit tests for HttpClient.

These tests call methods directly (or mock the transport) and never go through
the ``responses`` transport adapter. Wire-level behaviour (URLs, headers, bodies,
retries over a mocked adapter) lives in ``test_http_client_wire.py``.
"""

from __future__ import annotations

import pytest
import requests
from src.main_app.clients.http_client import ApiRequestError, HttpClient
from src.main_app.clients.http_client import http_client as hc
from src.main_app.clients.http_client.objects import GetWithRetryData

BASE_URL = "https://api.example.com/endpoint"
DEFAULT_UA = "mytool/1.0 (https://mytool.toolforge.org; tools.mytool@toolforge.org)"


def _make_response(status: int, headers: dict[str, str] | None = None, body: bytes = b"") -> requests.Response:
    """Build a standalone ``requests.Response`` for direct unit tests."""
    resp = requests.Response()
    resp.status_code = status
    resp._content = body
    resp.url = BASE_URL
    resp.reason = "test"
    if headers:
        resp.headers.update(headers)
    return resp


@pytest.fixture
def client() -> HttpClient:
    return HttpClient(default_timeout=10.0, user_agent="TestAgent/1.0")


@pytest.fixture
def clean_user_agent_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("USER_AGENT", raising=False)


# ----------------------------------------------------------------------
# Module level
# ----------------------------------------------------------------------
class TestModule:
    def test_all_exports(self) -> None:
        assert hc.__all__ == ["ApiRequestError", "HttpClient"]

    def test_api_request_error_is_an_exception(self) -> None:
        assert issubclass(ApiRequestError, Exception)
        with pytest.raises(ApiRequestError, match="boom"):
            raise ApiRequestError("boom")


# ----------------------------------------------------------------------
# __init__ and user agent resolution
# ----------------------------------------------------------------------
class TestInit:
    def test_defaults(self, clean_user_agent_env: None) -> None:
        client = HttpClient()

        assert client.default_timeout == 30.0
        assert client.user_agent == DEFAULT_UA
        assert client.use_session is False
        assert client.session is None

    def test_explicit_values(self) -> None:
        client = HttpClient(default_timeout=5.0, user_agent="Agent/9")

        assert client.default_timeout == 5.0
        assert client.user_agent == "Agent/9"

    def test_user_agent_from_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("USER_AGENT", "EnvAgent/3.0")

        assert HttpClient().user_agent == "EnvAgent/3.0"

    def test_explicit_user_agent_beats_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("USER_AGENT", "EnvAgent/3.0")

        assert HttpClient(user_agent="Explicit/1").user_agent == "Explicit/1"

    def test_private_user_agent_property_default(self, clean_user_agent_env: None) -> None:
        assert HttpClient()._user_agent == DEFAULT_UA

    def test_use_session_creates_session(self) -> None:
        client = HttpClient(use_session=True)

        assert isinstance(client.session, requests.Session)
        client.close()

    def test_injected_session_is_used_as_is(self) -> None:
        session = requests.Session()

        client = HttpClient(session=session)

        assert client.session is session
        client.close()


# ----------------------------------------------------------------------
# _prepare_headers
# ----------------------------------------------------------------------
class TestPrepareHeaders:
    def test_none_headers_get_user_agent(self, client: HttpClient) -> None:
        assert client._prepare_headers(None) == {"User-Agent": "TestAgent/1.0"}

    def test_other_headers_are_kept_and_user_agent_added(self, client: HttpClient) -> None:
        result = client._prepare_headers({"X-Test": "1"})

        assert result == {"X-Test": "1", "User-Agent": "TestAgent/1.0"}

    @pytest.mark.parametrize("key", ["User-Agent", "user-agent", "USER-AGENT"])
    def test_explicit_user_agent_is_case_insensitive(self, client: HttpClient, key: str) -> None:
        result = client._prepare_headers({key: "Custom/2.0"})

        assert result == {key: "Custom/2.0"}

    def test_input_dict_is_not_mutated(self, client: HttpClient) -> None:
        original = {"X-Test": "1"}

        client._prepare_headers(original)

        assert original == {"X-Test": "1"}


# ----------------------------------------------------------------------
# parse_retry_after
# ----------------------------------------------------------------------
class TestParseRetryAfter:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("3", 3),
            (7, 7),
            ("0", 0),  # a non-empty string is truthy, and int("0") == 0
            (None, 5),
            ("", 5),
            ("soon", 5),
            ("Wed, 21 Oct 2026 07:28:00 GMT", 5),  # the HTTP-date form is not supported
        ],
    )
    def test_values(self, client: HttpClient, value: str | int | None, expected: int) -> None:
        assert client.parse_retry_after(value) == expected

    def test_integer_zero_falls_back_to_default(self, client: HttpClient) -> None:
        """A falsy integer ``0`` is treated as "no header" and gives the default."""
        assert client.parse_retry_after(0) == 5


# ----------------------------------------------------------------------
# _handle_response (unit tests on standalone Response objects)
# ----------------------------------------------------------------------
class TestHandleResponse:
    def test_200_returns_content_immediately(self, client: HttpClient) -> None:
        result, wait = client._handle_response(_make_response(200, body=b"data"), attempts=2, max_attempts=5)

        assert wait == 0
        assert isinstance(result, GetWithRetryData)
        assert result.success is True
        assert result.content == b"data"
        assert result.status_code == 200
        assert result.attempts == 2
        assert result.wait_time is None

    def test_404_is_final_without_retry(self, client: HttpClient) -> None:
        result, wait = client._handle_response(_make_response(404), attempts=0, max_attempts=5)

        assert wait == 0
        assert result is not None
        assert result.success is False
        assert result.content is None
        assert result.status_code == 404
        assert result.msg == "Not found"
        assert result.wait_time is None

    def test_429_short_wait_requests_retry(self, client: HttpClient) -> None:
        response = _make_response(429, headers={"Retry-After": "4"})

        result, wait = client._handle_response(response, attempts=0, max_attempts=5)

        assert result is None
        assert wait == 4

    def test_429_without_header_uses_default_wait(self, client: HttpClient) -> None:
        result, wait = client._handle_response(_make_response(429), attempts=0, max_attempts=5)

        assert result is None
        assert wait == 5

    def test_429_wait_exactly_ten_still_retries(self, client: HttpClient) -> None:
        response = _make_response(429, headers={"Retry-After": "10"})

        result, wait = client._handle_response(response, attempts=0, max_attempts=5)

        assert result is None
        assert wait == 10

    def test_429_long_wait_gives_up(self, client: HttpClient) -> None:
        response = _make_response(429, headers={"Retry-After": "11"})

        result, wait = client._handle_response(response, attempts=1, max_attempts=5)

        assert wait == 11
        assert result is not None
        assert result.success is False
        assert result.content is None
        assert result.status_code == 429
        assert result.attempts == 1
        assert result.wait_time == 11
        assert "11s" in result.msg  # pyright: ignore[reportOperatorIssue]

    @pytest.mark.parametrize("status", [500, 502, 503, 504, 403])
    def test_other_errors_raise_http_error(self, client: HttpClient, status: int) -> None:
        with pytest.raises(requests.HTTPError):
            client._handle_response(_make_response(status), attempts=0, max_attempts=5)

    @pytest.mark.parametrize("status", [202, 204, 304])
    def test_non_error_non_200_status_requests_retry_without_wait(self, client: HttpClient, status: int) -> None:
        """Statuses that do not raise in ``raise_for_status`` fall through to ``(None, 0)``."""
        result, wait = client._handle_response(_make_response(status), attempts=0, max_attempts=5)

        assert result is None
        assert wait == 0

    @pytest.mark.parametrize("status", [429, 500])
    def test_error_statuses_are_logged_for_429(
        self, client: HttpClient, caplog: pytest.LogCaptureFixture, status: int
    ) -> None:
        response = _make_response(status, headers={"Retry-After": "2"})

        with caplog.at_level("ERROR", logger=hc.logger.name):
            try:
                client._handle_response(response, attempts=0, max_attempts=5)
            except requests.HTTPError:
                pass

        assert ("Rate Limit" in caplog.text) == (status == 429)


# ----------------------------------------------------------------------
# _send (transport selection)
# ----------------------------------------------------------------------
class TestSendTransport:
    def test_session_is_used_when_available(self, monkeypatch: pytest.MonkeyPatch) -> None:
        session = requests.Session()
        seen: list[dict] = []

        def fake_request(**kwargs):
            seen.append(kwargs)
            return _make_response(200)

        monkeypatch.setattr(session, "request", fake_request)
        client = HttpClient(session=session, user_agent="TestAgent/1.0")

        client._send("get", BASE_URL, {"X": "1"}, 3.0)

        assert seen == [
            {
                "method": "GET",
                "url": BASE_URL,
                "headers": {"X": "1", "User-Agent": "TestAgent/1.0"},
                "timeout": 3.0,
            }
        ]
