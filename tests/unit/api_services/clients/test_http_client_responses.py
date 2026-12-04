"""Wire-level tests for HttpClient using the ``responses`` library.

Unlike ``test_http_client.py`` (which mocks ``requests.request`` and only
checks argument forwarding), these tests exercise the real ``requests``
machinery against a mocked transport adapter, so they validate what is
actually sent on the wire: URLs, query strings, methods, headers and
payload bodies.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
import responses
from src.main_app.api_services.clients import http_client as hc
from src.main_app.api_services.clients.http_client import ApiRequestError, HttpClient

BASE_URL = "https://api.example.com/endpoint"


def _query(url: str) -> dict[str, list[str]]:
    """Return the decoded query string of a URL."""
    return parse_qs(urlsplit(url).query)


@pytest.fixture
def client() -> HttpClient:
    return HttpClient(default_timeout=10.0, user_agent="TestAgent/1.0")


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Neutralize ``time.sleep`` in the retry loop and record the delays."""
    delays: list[float] = []
    monkeypatch.setattr(hc.time, "sleep", delays.append)
    return delays


# ----------------------------------------------------------------------
# Raw-response API: real request behaviour
# ----------------------------------------------------------------------
@responses.activate
def test_get_sends_method_url_params_and_user_agent(client: HttpClient) -> None:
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
def test_get_does_not_override_explicit_user_agent(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body="ok", status=200)

    client.get(BASE_URL, headers={"User-Agent": "Custom/2.0"})

    assert responses.calls[0].request.headers["User-Agent"] == "Custom/2.0"


@responses.activate
def test_post_sends_json_payload_on_the_wire(client: HttpClient) -> None:
    responses.add(responses.POST, BASE_URL, json={"received": True}, status=201)

    resp = client.post(BASE_URL, json={"k": "v", "n": 3})

    assert resp.status_code == 201
    assert resp.json() == {"received": True}
    request = responses.calls[0].request
    assert request.method == "POST"
    assert json.loads(request.body) == {"k": "v", "n": 3}
    assert request.headers["Content-Type"] == "application/json"


@responses.activate
def test_post_sends_form_data_on_the_wire(client: HttpClient) -> None:
    responses.add(responses.POST, BASE_URL, body="ok", status=200)

    client.post(BASE_URL, data={"field": "value"})

    request = responses.calls[0].request
    assert request.body == "field=value"
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"


@responses.activate
def test_request_maps_json_data_and_uppercases_method(client: HttpClient) -> None:
    responses.add(responses.PUT, BASE_URL, body="ok", status=200)

    resp = client.request("put", BASE_URL, json_data={"x": 1})

    assert resp.status_code == 200
    request = responses.calls[0].request
    assert request.method == "PUT"
    assert json.loads(request.body) == {"x": 1}


@responses.activate
def test_session_mode_reuses_session_and_persists_cookies() -> None:
    responses.add(
        responses.GET,
        "https://api.example.com/login",
        body="ok",
        status=200,
        headers={"Set-Cookie": "sid=abc123"},
    )
    responses.add(responses.GET, BASE_URL, body="ok", status=200)

    with HttpClient(use_session=True, user_agent="TestAgent/1.0") as client:
        assert client.session is not None
        client.get("https://api.example.com/login")
        client.get(BASE_URL)

    assert len(responses.calls) == 2
    assert responses.calls[1].request.headers.get("Cookie") == "sid=abc123"


# ----------------------------------------------------------------------
# safe_request
# ----------------------------------------------------------------------
@responses.activate
def test_safe_request_success_returns_body(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body="payload", status=200)

    result = client.safe_request(BASE_URL)

    assert result == {"output": "payload", "error": "", "error_code": "", "http_code": 200}


@responses.activate
def test_safe_request_sends_method_and_json_body(client: HttpClient) -> None:
    responses.add(responses.POST, BASE_URL, body="ok", status=200)

    result = client.safe_request(BASE_URL, method="post", json_data={"k": "v"})

    assert result["http_code"] == 200
    request = responses.calls[0].request
    assert request.method == "POST"
    assert json.loads(request.body) == {"k": "v"}


@responses.activate
def test_safe_request_http_error(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body="nope", status=404)

    result = client.safe_request(BASE_URL)

    assert result == {"output": "", "error": "HTTP_ERROR", "error_code": "404", "http_code": 404}


@responses.activate
def test_safe_request_detects_cloudflare_protection(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body="<html><title>Just a moment...</title></html>", status=403)

    result = client.safe_request(BASE_URL)

    assert result["error"] == "CLOUDFLARE_PROTECTION"
    assert result["error_code"] == "403"
    assert result["output"] == ""


@responses.activate
def test_safe_request_timeout(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body=requests.Timeout())

    result = client.safe_request(BASE_URL)

    assert result["error"] == "Request timed out"
    assert result["error_code"] == "TIMEOUT"
    assert result["http_code"] == 0
    assert result["output"] == ""


@responses.activate
def test_safe_request_connection_error(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("boom"))

    result = client.safe_request(BASE_URL)

    assert result["error_code"] == "REQUEST_ERROR"
    assert "boom" in result["error"]


# ----------------------------------------------------------------------
# get_url_json
# ----------------------------------------------------------------------
@responses.activate
def test_get_url_json_success(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, json={"a": [1, 2]}, status=200)

    assert client.get_url_json(BASE_URL) == {"a": [1, 2]}


@responses.activate
def test_get_url_json_http_error_returns_none(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body="server boom", status=500)

    assert client.get_url_json(BASE_URL) is None


@responses.activate
def test_get_url_json_malformed_body_returns_none(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body="<html>not json</html>", status=200)

    assert client.get_url_json(BASE_URL) is None


@responses.activate
def test_get_url_json_connection_error_returns_none(client: HttpClient) -> None:
    responses.add(responses.GET, BASE_URL, body=requests.ConnectionError())

    assert client.get_url_json(BASE_URL) is None


# ----------------------------------------------------------------------
# request_with_retry
# ----------------------------------------------------------------------
@responses.activate
def test_request_with_retry_success_first_attempt(client: HttpClient, no_sleep: list[float]) -> None:
    responses.add(responses.GET, BASE_URL, json={"ok": True}, status=200)

    result = client.request_with_retry(BASE_URL, params={"p": 1})

    assert result == {"ok": True}
    assert len(responses.calls) == 1
    assert _query(responses.calls[0].request.url) == {"p": ["1"]}
    assert no_sleep == []


@responses.activate
def test_request_with_retry_recovers_after_transient_errors(
    client: HttpClient, no_sleep: list[float]
) -> None:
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
def test_request_with_retry_exhausts_retries_on_500(
    client: HttpClient, no_sleep: list[float]
) -> None:
    responses.add(responses.GET, BASE_URL, body="err", status=500)
    responses.add(responses.GET, BASE_URL, body="err", status=502)
    responses.add(responses.GET, BASE_URL, body="err", status=504)

    with pytest.raises(ApiRequestError, match="failed after 3 attempts"):
        client.request_with_retry(BASE_URL, params={}, max_retries=3)

    assert len(responses.calls) == 3
    assert no_sleep == [1.0, 2.0]


@responses.activate
def test_request_with_retry_fatal_status_is_not_retried(client: HttpClient, no_sleep: list[float]) -> None:
    responses.add(responses.GET, BASE_URL, body="gone", status=404)

    with pytest.raises(ApiRequestError, match=r"Fatal HTTP 404"):
        client.request_with_retry(BASE_URL, params={}, max_retries=3)

    assert len(responses.calls) == 1
    assert no_sleep == []


@responses.activate
def test_request_with_retry_corrupt_json_raises_immediately(
    client: HttpClient, no_sleep: list[float]
) -> None:
    responses.add(responses.GET, BASE_URL, body="{not-valid-json", status=200)

    with pytest.raises(ApiRequestError, match="Corrupt JSON response"):
        client.request_with_retry(BASE_URL, params={})

    assert len(responses.calls) == 1
    assert no_sleep == []


@responses.activate
def test_request_with_retry_retries_connection_errors(
    client: HttpClient, no_sleep: list[float]
) -> None:
    responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("refused"))
    responses.add(responses.GET, BASE_URL, body=requests.Timeout())
    responses.add(responses.GET, BASE_URL, body=requests.ConnectionError("refused"))

    with pytest.raises(ApiRequestError, match="failed after 3 attempts"):
        client.request_with_retry(BASE_URL, params={}, max_retries=3)

    assert len(responses.calls) == 3
    assert no_sleep == [1.0, 2.0]


@responses.activate
def test_request_with_retry_respects_backoff_factor(client: HttpClient, no_sleep: list[float]) -> None:
    responses.add(responses.GET, BASE_URL, body="err", status=503)
    responses.add(responses.GET, BASE_URL, body="err", status=503)

    with pytest.raises(ApiRequestError):
        client.request_with_retry(BASE_URL, params={}, max_retries=2, backoff_factor=0.5)

    assert no_sleep == [0.5]


# ----------------------------------------------------------------------
# Unmatched requests must never reach the network
# ----------------------------------------------------------------------
@responses.activate
def test_unregistered_url_raises_connection_error(client: HttpClient) -> None:
    """With no registered mock, requests fails instead of hitting the network."""
    with pytest.raises(requests.ConnectionError):
        client.get("https://not-registered.example.com/x")


@responses.activate
def test_close_session_then_get_still_works() -> None:
    """After close(), the client falls back to one-off requests."""
    responses.add(responses.GET, BASE_URL, body="ok", status=200)

    client: HttpClient = HttpClient(use_session=True, user_agent="TestAgent/1.0")
    client.close()
    assert client.session is None

    resp = client.get(BASE_URL)
    assert resp.text == "ok"
