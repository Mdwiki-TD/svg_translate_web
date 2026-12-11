# pyright: reportAttributeAccessIssue=false
# pyright: reportArgumentType=false
"""Wire-level tests for HttpClient using the ``responses`` library.

Unlike ``test_http_client.py`` (which mocks ``requests.request`` and only
checks argument forwarding), these tests exercise the real ``requests``
machinery against a mocked transport adapter, so they validate what is
actually sent on the wire: URLs, query strings, methods, headers and
payload bodies.

The tests are grouped into one class per method of ``HttpClient``. Pure unit tests
(no ``responses`` transport) live in ``test_http_client_unit.py``.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
import responses
from src.main_app.clients.http_client import http_client as hc
from src.main_app.clients.http_client.http_client import ApiRequestError, HttpClient

BASE_URL = "https://api.example.com/endpoint"


def _query(url: str) -> dict[str, list[str]]:
    """Return the decoded query string of a URL."""
    return parse_qs(urlsplit(url).query)


# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------
@pytest.fixture
def client() -> HttpClient:
    return HttpClient(default_timeout=10.0, user_agent="TestAgent/1.0")


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Neutralize ``time.sleep`` in the retry loops and record the delays."""
    delays: list[float] = []
    monkeypatch.setattr(hc.time, "sleep", delays.append)
    return delays


# ----------------------------------------------------------------------
# Session management: session / close / context manager
# ----------------------------------------------------------------------
class TestSessionManagement:
    def test_close_without_session_is_noop(self, client: HttpClient) -> None:
        client.close()

        assert client.session is None

    def test_close_is_idempotent(self) -> None:
        client = HttpClient(use_session=True)

        client.close()
        client.close()

        assert client.session is None

    def test_close_closes_the_underlying_session(self, monkeypatch: pytest.MonkeyPatch) -> None:
        session = requests.Session()
        closed: list[bool] = []
        monkeypatch.setattr(session, "close", lambda: closed.append(True))

        HttpClient(session=session).close()

        assert closed == [True]

    def test_context_manager_returns_self_and_closes(self) -> None:
        with HttpClient(use_session=True) as client:
            assert isinstance(client, HttpClient)
            assert client.session is not None

        assert client.session is None

    def test_context_manager_closes_on_exception(self) -> None:
        with pytest.raises(RuntimeError):
            with HttpClient(use_session=True) as client:
                raise RuntimeError("inside with")

        assert client.session is None

    @responses.activate
    def test_session_mode_reuses_session_and_persists_cookies(self) -> None:
        responses.add(
            responses.GET,
            "https://api.example.com/login",
            body="ok",
            status=200,
            headers={"Set-Cookie": "sid=abc123"},
        )
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        with HttpClient(use_session=True, user_agent="TestAgent/1.0") as client:
            client.get("https://api.example.com/login")
            client.get(BASE_URL)

        assert len(responses.calls) == 2
        assert responses.calls[1].request.headers.get("Cookie") == "sid=abc123"

    @responses.activate
    def test_without_session_cookies_are_not_persisted(self, client: HttpClient) -> None:
        responses.add(
            responses.GET,
            "https://api.example.com/login",
            body="ok",
            status=200,
            headers={"Set-Cookie": "sid=abc123"},
        )
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.get("https://api.example.com/login")
        client.get(BASE_URL)

        assert "Cookie" not in responses.calls[1].request.headers

    @responses.activate
    def test_injected_session_sends_the_requests(self) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)
        session = requests.Session()
        session.headers["X-Session-Header"] = "yes"

        client = HttpClient(session=session, user_agent="TestAgent/1.0")
        client.get(BASE_URL)
        client.close()

        assert responses.calls[0].request.headers["X-Session-Header"] == "yes"

    @responses.activate
    def test_close_session_then_get_still_works(self) -> None:
        """After close(), the client falls back to one-off requests."""
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client = HttpClient(use_session=True, user_agent="TestAgent/1.0")
        client.close()
        assert client.session is None

        resp = client.get(BASE_URL)
        assert resp.text == "ok"


# ----------------------------------------------------------------------
# _send (timeout handling and transport selection)
# ----------------------------------------------------------------------
class TestSend:
    @responses.activate
    def test_default_timeout_is_applied(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client._send("GET", BASE_URL, None, None)

        assert responses.calls[0].request.req_kwargs["timeout"] == 10.0

    @responses.activate
    def test_explicit_timeout_wins(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client._send("GET", BASE_URL, None, 2.5)

        assert responses.calls[0].request.req_kwargs["timeout"] == 2.5

    @responses.activate
    def test_zero_timeout_is_not_replaced_by_default(self, client: HttpClient) -> None:
        """``0`` is a valid explicit value and must not fall back to the default."""
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client._send("GET", BASE_URL, None, 0)

        assert responses.calls[0].request.req_kwargs["timeout"] == 0

    @responses.activate
    def test_method_is_uppercased(self, client: HttpClient) -> None:
        responses.add(responses.DELETE, BASE_URL, body="ok", status=200)

        client._send("delete", BASE_URL, None, None)

        assert responses.calls[0].request.method == "DELETE"


# ----------------------------------------------------------------------
# get
# ----------------------------------------------------------------------
class TestGet:
    @responses.activate
    def test_sends_method_url_params_and_user_agent(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="hello", status=200)

        resp = client.get(BASE_URL, params={"a": 1, "b": "x y"})

        assert resp.status_code == 200
        assert resp.text == "hello"
        request = responses.calls[0].request
        assert request.method == "GET"
        assert urlsplit(request.url).path == "/endpoint"
        assert _query(request.url) == {"a": ["1"], "b": ["x y"]}
        assert request.headers["User-Agent"] == "TestAgent/1.0"

    @responses.activate
    def test_does_not_override_explicit_user_agent(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.get(BASE_URL, headers={"User-Agent": "Custom/2.0"})

        assert responses.calls[0].request.headers["User-Agent"] == "Custom/2.0"

    @responses.activate
    def test_forwards_custom_headers(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.get(BASE_URL, headers={"X-Token": "abc"})

        assert responses.calls[0].request.headers["X-Token"] == "abc"

    @responses.activate
    def test_forwards_basic_auth(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.get(BASE_URL, auth=("user", "pass"))

        assert responses.calls[0].request.headers["Authorization"].startswith("Basic ")

    @responses.activate
    def test_uses_default_timeout(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.get(BASE_URL)

        assert responses.calls[0].request.req_kwargs["timeout"] == 10.0

    @responses.activate
    def test_explicit_timeout_and_extra_kwargs(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.get(BASE_URL, timeout=1.5, stream=True)

        kwargs = responses.calls[0].request.req_kwargs
        assert kwargs["timeout"] == 1.5
        assert kwargs["stream"] is True

    @responses.activate
    def test_http_error_status_is_returned_not_raised(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="missing", status=404)

        resp = client.get(BASE_URL)

        assert resp.status_code == 404


# ----------------------------------------------------------------------
# post
# ----------------------------------------------------------------------
class TestPost:
    @responses.activate
    def test_sends_json_payload_on_the_wire(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, json={"received": True}, status=201)

        resp = client.post(BASE_URL, json={"k": "v", "n": 3})

        assert resp.status_code == 201
        assert resp.json() == {"received": True}
        request = responses.calls[0].request
        assert request.method == "POST"
        assert json.loads(request.body) == {"k": "v", "n": 3}
        assert request.headers["Content-Type"] == "application/json"

    @responses.activate
    def test_sends_form_data_on_the_wire(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        client.post(BASE_URL, data={"field": "value"})

        request = responses.calls[0].request
        assert request.body == "field=value"
        assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"

    @responses.activate
    def test_sends_query_params_and_user_agent(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        client.post(BASE_URL, params={"q": "1"}, json={})

        request = responses.calls[0].request
        assert _query(request.url) == {"q": ["1"]}
        assert request.headers["User-Agent"] == "TestAgent/1.0"

    @responses.activate
    def test_explicit_user_agent_and_headers(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        client.post(BASE_URL, data="raw", headers={"User-Agent": "Custom/2.0", "X-A": "b"})

        headers = responses.calls[0].request.headers
        assert headers["User-Agent"] == "Custom/2.0"
        assert headers["X-A"] == "b"

    @responses.activate
    def test_forwards_auth_and_timeout(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        client.post(BASE_URL, auth=("u", "p"), timeout=4.0)

        request = responses.calls[0].request
        assert request.headers["Authorization"].startswith("Basic ")
        assert request.req_kwargs["timeout"] == 4.0

    @responses.activate
    def test_without_body(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        resp = client.post(BASE_URL)

        assert resp.status_code == 200
        assert not responses.calls[0].request.body


# ----------------------------------------------------------------------
# request
# ----------------------------------------------------------------------
class TestRequest:
    @responses.activate
    def test_maps_json_data_and_uppercases_method(self, client: HttpClient) -> None:
        responses.add(responses.PUT, BASE_URL, body="ok", status=200)

        resp = client.request("put", BASE_URL, json_data={"x": 1})

        assert resp.status_code == 200
        request = responses.calls[0].request
        assert request.method == "PUT"
        assert json.loads(request.body) == {"x": 1}

    @responses.activate
    def test_json_kwarg_overrides_json_data(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        client.request("POST", BASE_URL, json_data={"from": "json_data"}, json={"from": "json_kwarg"})

        assert json.loads(responses.calls[0].request.body) == {"from": "json_kwarg"}

    @responses.activate
    def test_json_kwarg_alone(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        client.request("POST", BASE_URL, json={"only": "kwarg"})

        assert json.loads(responses.calls[0].request.body) == {"only": "kwarg"}

    @responses.activate
    def test_sends_params_data_headers_and_auth(self, client: HttpClient) -> None:
        responses.add(responses.PATCH, BASE_URL, body="ok", status=200)

        client.request(
            "PATCH",
            BASE_URL,
            params={"p": "1"},
            data={"f": "v"},
            headers={"X-H": "h"},
            auth=("u", "p"),
            timeout=2.0,
        )

        request = responses.calls[0].request
        assert request.method == "PATCH"
        assert _query(request.url) == {"p": ["1"]}
        assert request.body == "f=v"
        assert request.headers["X-H"] == "h"
        assert request.headers["Authorization"].startswith("Basic ")
        assert request.req_kwargs["timeout"] == 2.0

    @responses.activate
    def test_get_without_payload(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        resp = client.request("GET", BASE_URL)

        assert resp.text == "ok"
        assert not responses.calls[0].request.body


# ----------------------------------------------------------------------
# safe_request
# ----------------------------------------------------------------------
class TestSafeRequest:
    @responses.activate
    def test_success_returns_body(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="payload", status=200)

        result = client.safe_request(BASE_URL)

        assert result == {"output": "payload", "error": "", "error_code": "", "http_code": 200}

    @responses.activate
    def test_sends_method_and_json_body(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        result = client.safe_request(BASE_URL, method="post", json_data={"k": "v"})

        assert result["http_code"] == 200
        request = responses.calls[0].request
        assert request.method == "POST"
        assert json.loads(request.body) == {"k": "v"}

    @responses.activate
    def test_sends_params_data_and_headers(self, client: HttpClient) -> None:
        responses.add(responses.POST, BASE_URL, body="ok", status=200)

        client.safe_request(BASE_URL, method="POST", params={"p": "1"}, data={"f": "v"}, headers={"X-H": "h"})

        request = responses.calls[0].request
        assert _query(request.url) == {"p": ["1"]}
        assert request.body == "f=v"
        assert request.headers["X-H"] == "h"

    @responses.activate
    def test_default_timeout_is_fifteen_seconds(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.safe_request(BASE_URL)

        assert responses.calls[0].request.req_kwargs["timeout"] == 15.0

    @responses.activate
    def test_explicit_timeout(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.safe_request(BASE_URL, timeout=3.0)

        assert responses.calls[0].request.req_kwargs["timeout"] == 3.0

    @responses.activate
    def test_http_error(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="nope", status=404)

        result = client.safe_request(BASE_URL)

        assert result == {"output": "", "error": "HTTP_ERROR", "error_code": "404", "http_code": 404}

    @responses.activate
    @pytest.mark.parametrize("status", [201, 202, 500, 503])
    def test_any_non_200_status_is_an_error(self, client: HttpClient, status: int) -> None:
        responses.add(responses.GET, BASE_URL, body="body", status=status)

        result = client.safe_request(BASE_URL)

        assert result["error"] == "HTTP_ERROR"
        assert result["error_code"] == str(status)
        assert result["http_code"] == status
        assert result["output"] == ""

    @responses.activate
    def test_detects_cloudflare_protection(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="<html><title>Just a moment...</title></html>", status=403)

        result = client.safe_request(BASE_URL)

        assert result["error"] == "CLOUDFLARE_PROTECTION"
        assert result["error_code"] == "403"
        assert result["http_code"] == 403
        assert result["output"] == ""

    @responses.activate
    def test_non_cloudflare_error_body_is_logged(self, client: HttpClient, caplog: pytest.LogCaptureFixture) -> None:
        responses.add(responses.GET, BASE_URL, body="plain failure", status=500)

        with caplog.at_level("ERROR", logger=hc.logger.name):
            client.safe_request(BASE_URL)

        assert "plain failure" in caplog.text

    @responses.activate
    def test_cloudflare_error_is_logged(self, client: HttpClient, caplog: pytest.LogCaptureFixture) -> None:
        responses.add(responses.GET, BASE_URL, body="Just a moment...", status=503)

        with caplog.at_level("ERROR", logger=hc.logger.name):
            client.safe_request(BASE_URL)

        assert "Cloudflare protection detected" in caplog.text

    @responses.activate
    def test_timeout(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.Timeout())

        result = client.safe_request(BASE_URL)

        assert result["error"] == "Request timed out"
        assert result["error_code"] == "TIMEOUT"
        assert result["http_code"] == 0
        assert result["output"] == ""

    @responses.activate
    def test_connection_error(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("boom"))

        result = client.safe_request(BASE_URL)

        assert result["error_code"] == "REQUEST_ERROR"
        assert "boom" in result["error"]
        assert result["http_code"] == 0

    @responses.activate
    def test_unexpected_exception_is_swallowed(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body=ValueError("odd failure"))

        result = client.safe_request(BASE_URL)

        assert result["error_code"] == "REQUEST_ERROR"
        assert "odd failure" in result["error"]


# ----------------------------------------------------------------------
# get_url_json
# ----------------------------------------------------------------------
class TestGetUrlJson:
    @responses.activate
    def test_success(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, json={"a": [1, 2]}, status=200)

        assert client.get_url_json(BASE_URL) == {"a": [1, 2]}

    @responses.activate
    @pytest.mark.parametrize("status", [404, 500])
    def test_http_error_returns_none(self, client: HttpClient, status: int) -> None:
        responses.add(responses.GET, BASE_URL, body="server boom", status=status)

        assert client.get_url_json(BASE_URL) is None

    @responses.activate
    def test_malformed_body_returns_none(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body="<html>not json</html>", status=200)

        assert client.get_url_json(BASE_URL) is None

    @responses.activate
    def test_connection_error_returns_none(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.ConnectionError())

        assert client.get_url_json(BASE_URL) is None

    @responses.activate
    def test_timeout_returns_none(self, client: HttpClient) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.Timeout())

        assert client.get_url_json(BASE_URL) is None

    @responses.activate
    def test_errors_are_logged_at_debug_level(self, client: HttpClient, caplog: pytest.LogCaptureFixture) -> None:
        responses.add(responses.GET, BASE_URL, body="not json", status=200)

        with caplog.at_level("DEBUG", logger=hc.logger.name):
            client.get_url_json(BASE_URL)

        assert BASE_URL in caplog.text

        # ``requests.JSONDecodeError`` derives from ``RequestException``, so the
        # first ``except`` branch logs it (the dedicated JSON branch is not reached).
        # assert "Request Error" in caplog.text
        assert "JSON Decode Error" in caplog.text

    @responses.activate
    def test_json_decode_branch_for_plain_value_error(
        self, client: HttpClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A plain ``ValueError`` (not a RequestException) reaches the JSON branch."""
        responses.add(responses.GET, BASE_URL, body="{}", status=200)

        def raise_value_error(self: requests.Response, **kwargs: object) -> None:
            raise ValueError("bad payload")

        monkeypatch.setattr(requests.Response, "json", raise_value_error)

        with caplog.at_level("DEBUG", logger=hc.logger.name):
            assert client.get_url_json(BASE_URL) is None

        assert "JSON Decode Error" in caplog.text


# ----------------------------------------------------------------------
# get_with_retry_obj
# ----------------------------------------------------------------------
class TestGetWithRetryObj:
    @responses.activate
    def test_success_first_attempt(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="payload", status=200)

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is True
        assert result.content == b"payload"
        assert result.status_code == 200
        assert len(responses.calls) == 1
        assert no_sleep == []

    @responses.activate
    def test_sends_get_with_user_agent(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        client.get_with_retry_obj(BASE_URL)

        request = responses.calls[0].request
        assert request.method == "GET"
        assert request.headers["User-Agent"] == "TestAgent/1.0"

    @responses.activate
    def test_404_is_not_retried(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="missing", status=404)

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is False
        assert result.status_code == 404
        assert result.msg == "Not found"
        assert len(responses.calls) == 1
        assert no_sleep == []

    @responses.activate
    def test_429_then_success_sleeps_retry_after(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="slow down", status=429, headers={"Retry-After": "3"})
        responses.add(responses.GET, BASE_URL, body="finally", status=200)

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is True
        assert result.content == b"finally"
        assert len(responses.calls) == 2
        assert no_sleep == [3]

    @responses.activate
    def test_429_without_header_sleeps_default(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="slow down", status=429)
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is True
        assert no_sleep == [5]

    @responses.activate
    def test_429_with_long_wait_returns_immediately(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="busy", status=429, headers={"Retry-After": "60"})

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is False
        assert result.status_code == 429
        assert result.wait_time == 60
        assert len(responses.calls) == 1
        assert no_sleep == []

    @responses.activate
    def test_server_error_then_success(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=503)
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is True
        assert len(responses.calls) == 2
        assert no_sleep == [2]

    @responses.activate
    def test_connection_error_then_success(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("down"))
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is True
        assert no_sleep == [2]

    @responses.activate
    def test_timeout_then_success(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.Timeout())
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is True
        assert no_sleep == [2]

    @responses.activate
    def test_exhausts_all_attempts_on_server_errors(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=500)

        result = client.get_with_retry_obj(BASE_URL, max_attempts=3)

        assert result.success is False
        assert result.content is None
        assert result.attempts == 3
        assert result.wait_time == 0
        assert len(responses.calls) == 3
        assert no_sleep == [2, 2, 2]

    @responses.activate
    def test_exhausts_all_attempts_on_429_and_keeps_last_wait(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="busy", status=429, headers={"Retry-After": "2"})

        result = client.get_with_retry_obj(BASE_URL, max_attempts=3)

        assert result.success is False
        assert result.attempts == 3
        assert result.wait_time == 2
        assert len(responses.calls) == 3
        assert no_sleep == [2, 2, 2]

    @responses.activate
    def test_mixed_failures_then_success(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("down"))
        responses.add(responses.GET, BASE_URL, body="busy", status=429, headers={"Retry-After": "1"})
        responses.add(responses.GET, BASE_URL, body="err", status=502)
        responses.add(responses.GET, BASE_URL, body="ok", status=200)

        result = client.get_with_retry_obj(BASE_URL)

        assert result.success is True
        assert len(responses.calls) == 4
        # connection error -> 2s, 429 -> Retry-After 1s, 502 (HTTPError) -> 2s
        assert no_sleep == [2, 1, 2]

    @responses.activate
    def test_unexpected_success_status_is_retried_without_sleep(
        self, client: HttpClient, no_sleep: list[float]
    ) -> None:
        responses.add(responses.GET, BASE_URL, body="accepted", status=202)

        result = client.get_with_retry_obj(BASE_URL, max_attempts=3)

        assert result.success is False
        assert result.attempts == 3
        assert len(responses.calls) == 3
        assert no_sleep == []

    @responses.activate
    def test_single_attempt_makes_one_call(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=500)

        result = client.get_with_retry_obj(BASE_URL, max_attempts=1)

        assert result.success is False
        assert result.attempts == 1
        assert len(responses.calls) == 1

    @responses.activate
    def test_zero_attempts_makes_no_call(self, client: HttpClient, no_sleep: list[float]) -> None:
        result = client.get_with_retry_obj(BASE_URL, max_attempts=0)

        assert result.success is False
        assert result.attempts == 0
        assert len(responses.calls) == 0


# ----------------------------------------------------------------------
# request_with_retry
# ----------------------------------------------------------------------
class TestRequestWithRetry:
    @responses.activate
    def test_success_first_attempt(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, json={"ok": True}, status=200)

        result = client.request_with_retry(BASE_URL, params={"p": 1})

        assert result == {"ok": True}
        assert len(responses.calls) == 1
        assert _query(responses.calls[0].request.url) == {"p": ["1"]}
        assert no_sleep == []

    @responses.activate
    def test_uses_given_timeout(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, json={}, status=200)

        client.request_with_retry(BASE_URL, params={}, timeout=7.5)

        assert responses.calls[0].request.req_kwargs["timeout"] == 7.5

    @responses.activate
    def test_default_timeout_is_twenty_seconds(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, json={}, status=200)

        client.request_with_retry(BASE_URL, params={})

        assert responses.calls[0].request.req_kwargs["timeout"] == 20.0

    @responses.activate
    def test_recovers_after_transient_errors(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="busy", status=503)
        responses.add(responses.GET, BASE_URL, body="busy", status=429)
        responses.add(responses.GET, BASE_URL, json={"ok": True}, status=200)

        result = client.request_with_retry(BASE_URL, params={}, max_retries=3, backoff_factor=1.0)

        assert result == {"ok": True}
        assert len(responses.calls) == 3
        assert [c.response.status_code for c in responses.calls] == [503, 429, 200]
        # Exponential backoff: 1s after the first failure, 2s after the second.
        assert no_sleep == [1.0, 2.0]

    @responses.activate
    @pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
    def test_each_retryable_status_is_retried(self, client: HttpClient, no_sleep: list[float], status: int) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=status)
        responses.add(responses.GET, BASE_URL, json={"ok": True}, status=200)

        assert client.request_with_retry(BASE_URL, params={}) == {"ok": True}
        assert len(responses.calls) == 2

    @responses.activate
    def test_exhausts_retries_on_500(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=500)
        responses.add(responses.GET, BASE_URL, body="err", status=502)
        responses.add(responses.GET, BASE_URL, body="err", status=504)

        with pytest.raises(ApiRequestError, match="failed after 3 attempts"):
            client.request_with_retry(BASE_URL, params={}, max_retries=3)

        assert len(responses.calls) == 3
        assert no_sleep == [1.0, 2.0]

    @responses.activate
    def test_exhausted_retryable_status_has_no_cause(self, client: HttpClient, no_sleep: list[float]) -> None:
        """No exception was caught, so ``last_error`` stays ``None`` and nothing is chained."""
        responses.add(responses.GET, BASE_URL, body="err", status=503)

        with pytest.raises(ApiRequestError, match="None") as exc_info:
            client.request_with_retry(BASE_URL, params={}, max_retries=2)

        assert exc_info.value.__cause__ is None

    @responses.activate
    @pytest.mark.parametrize("status", [400, 401, 403, 404, 410])
    def test_fatal_status_is_not_retried(self, client: HttpClient, no_sleep: list[float], status: int) -> None:
        responses.add(responses.GET, BASE_URL, body="gone", status=status)

        with pytest.raises(ApiRequestError, match=rf"Fatal HTTP {status}"):
            client.request_with_retry(BASE_URL, params={}, max_retries=3)

        assert len(responses.calls) == 1
        assert no_sleep == []

    @responses.activate
    def test_corrupt_json_raises_immediately(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="{not-valid-json", status=200)

        with pytest.raises(ApiRequestError, match="Corrupt JSON response") as exc_info:
            client.request_with_retry(BASE_URL, params={})

        assert len(responses.calls) == 1
        assert no_sleep == []
        assert exc_info.value.__cause__ is not None

    @responses.activate
    def test_retries_connection_errors(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("refused"))
        responses.add(responses.GET, BASE_URL, body=requests.Timeout())
        responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("refused"))

        with pytest.raises(ApiRequestError, match="failed after 3 attempts") as exc_info:
            client.request_with_retry(BASE_URL, params={}, max_retries=3)

        assert len(responses.calls) == 3
        assert no_sleep == [1.0, 2.0]
        # The last caught exception is chained as the cause.
        assert isinstance(exc_info.value.__cause__, requests.ConnectionError)
        assert "refused" in str(exc_info.value)

    @responses.activate
    def test_recovers_after_connection_error(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("refused"))
        responses.add(responses.GET, BASE_URL, json={"ok": 1}, status=200)

        assert client.request_with_retry(BASE_URL, params={}) == {"ok": 1}
        assert no_sleep == [1.0]

    @responses.activate
    def test_respects_backoff_factor(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=503)
        responses.add(responses.GET, BASE_URL, body="err", status=503)

        with pytest.raises(ApiRequestError):
            client.request_with_retry(BASE_URL, params={}, max_retries=2, backoff_factor=0.5)

        assert no_sleep == [0.5]

    @responses.activate
    def test_backoff_grows_exponentially(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=503)

        with pytest.raises(ApiRequestError):
            client.request_with_retry(BASE_URL, params={}, max_retries=4, backoff_factor=2.0)

        assert no_sleep == [2.0, 4.0, 8.0]

    @responses.activate
    def test_single_retry_never_sleeps(self, client: HttpClient, no_sleep: list[float]) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=503)

        with pytest.raises(ApiRequestError, match="failed after 1 attempts"):
            client.request_with_retry(BASE_URL, params={}, max_retries=1)

        assert len(responses.calls) == 1
        assert no_sleep == []

    @responses.activate
    def test_retryable_statuses_are_logged_as_warnings(
        self, client: HttpClient, no_sleep: list[float], caplog: pytest.LogCaptureFixture
    ) -> None:
        responses.add(responses.GET, BASE_URL, body="err", status=503)
        responses.add(responses.GET, BASE_URL, json={}, status=200)

        with caplog.at_level("WARNING", logger=hc.logger.name):
            client.request_with_retry(BASE_URL, params={})

        assert "HTTP 503" in caplog.text


# ----------------------------------------------------------------------
# Unmatched requests must never reach the network
# ----------------------------------------------------------------------
class TestNetworkIsolation:
    @responses.activate
    def test_unregistered_url_raises_connection_error(self, client: HttpClient) -> None:
        """With no registered mock, requests fails instead of hitting the network."""
        with pytest.raises(requests.ConnectionError):
            client.get("https://not-registered.example.com/x")
