"""Wire-level tests for OwidClient using the ``responses`` library.

These tests use the real ``HttpClient`` against a mocked transport, so the
full stack (URL building, headers, JSON decoding, error normalization) is
exercised without any network access.
"""

from __future__ import annotations

import pytest
import requests
import responses
from src.main_app.api_services.clients.http_client import HttpClient
from src.main_app.api_services.clients.owid_client import (
    INDICATORS_METADATA_URL,
    METADATA_URL,
    OwidClient,
)

USER_AGENT = "TestAgent/1.0"


@pytest.fixture
def owid_client() -> OwidClient:
    http_client = HttpClient(use_session=True, default_timeout=15.0, user_agent=USER_AGENT)
    client = OwidClient(http_client=http_client, timeout=15.0)
    yield client
    client.http_client.close()


# ----------------------------------------------------------------------
# fetch_grapher_metadata_raw
# ----------------------------------------------------------------------
@responses.activate
def test_fetch_grapher_metadata_success(owid_client: OwidClient) -> None:
    slug = "share-electricity-renewables"
    url = METADATA_URL.format(slug=slug)
    payload = {"chart": {"slug": slug, "title": "Share of electricity from renewables"}}
    responses.add(responses.GET, url, json=payload, status=200)

    result = owid_client.fetch_grapher_metadata_raw(slug)

    assert result.status_code == 200
    assert result.data == payload
    request = responses.calls[0].request
    assert request.method == "GET"
    assert request.url == url
    assert request.headers["User-Agent"] == USER_AGENT


@responses.activate
def test_fetch_grapher_metadata_404(owid_client: OwidClient) -> None:
    slug = "missing-chart"
    responses.add(responses.GET, METADATA_URL.format(slug=slug), body="not found", status=404)

    result = owid_client.fetch_grapher_metadata_raw(slug)

    assert result.status_code == 404
    assert result.data is None


@responses.activate
def test_fetch_grapher_metadata_server_error(owid_client: OwidClient) -> None:
    slug = "broken-chart"
    responses.add(responses.GET, METADATA_URL.format(slug=slug), body="boom", status=500)

    result = owid_client.fetch_grapher_metadata_raw(slug)

    assert result.status_code == 500
    assert result.data is None


@responses.activate
def test_fetch_grapher_metadata_malformed_json(owid_client: OwidClient) -> None:
    """A 200 with a non-JSON body is normalized to data=None, status_code=None."""
    slug = "html-instead-of-json"
    responses.add(
        responses.GET,
        METADATA_URL.format(slug=slug),
        body="<html>Just a moment...</html>",
        status=200,
    )

    result = owid_client.fetch_grapher_metadata_raw(slug)

    assert result.data is None
    assert result.status_code is None


@responses.activate
def test_fetch_grapher_metadata_connection_error(owid_client: OwidClient) -> None:
    slug = "unreachable-chart"
    responses.add(responses.GET, METADATA_URL.format(slug=slug), body=requests.ConnectionError("dns failure"))

    result = owid_client.fetch_grapher_metadata_raw(slug)

    assert result.data is None
    assert result.status_code is None


@responses.activate
def test_fetch_grapher_metadata_timeout(owid_client: OwidClient) -> None:
    slug = "slow-chart"
    responses.add(responses.GET, METADATA_URL.format(slug=slug), body=requests.Timeout())

    result = owid_client.fetch_grapher_metadata_raw(slug)

    assert result.data is None
    assert result.status_code is None


# ----------------------------------------------------------------------
# fetch_indicators_metadata
# ----------------------------------------------------------------------
@responses.activate
def test_fetch_indicators_metadata_success(owid_client: OwidClient) -> None:
    variable_id = 123456
    url = INDICATORS_METADATA_URL.format(variable_id=variable_id)
    payload = {"indicator": {"id": variable_id, "name": "Population"}}
    responses.add(responses.GET, url, json=payload, status=200)

    result = owid_client.fetch_indicators_metadata(variable_id)

    assert result.status_code == 200
    assert result.data == payload
    assert responses.calls[0].request.url == "https://api.ourworldindata.org/v1/indicators/123456.metadata.json"


@responses.activate
def test_fetch_indicators_metadata_404(owid_client: OwidClient) -> None:
    variable_id = 999999
    responses.add(responses.GET, INDICATORS_METADATA_URL.format(variable_id=variable_id), body="", status=404)

    result = owid_client.fetch_indicators_metadata(variable_id)

    assert result.status_code == 404
    assert result.data is None


@responses.activate
def test_default_http_client_is_used_when_not_injected() -> None:
    """OwidClient() without injection still goes through the mocked transport."""
    slug = "default-client-chart"
    responses.add(responses.GET, METADATA_URL.format(slug=slug), json={"ok": 1}, status=200)

    client = OwidClient()
    try:
        result = client.fetch_grapher_metadata_raw(slug)
    finally:
        client.http_client.close()

    assert result.status_code == 200
    assert result.data == {"ok": 1}
