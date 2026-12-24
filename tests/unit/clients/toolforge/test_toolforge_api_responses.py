"""Wire-level tests for ToolforgeApiService / ToolforgeJobsService using ``responses``.

The MagicMock-based suites verify argument forwarding; these tests exercise
the real ``requests`` stack (URL building, query strings, headers, JSON and
error-body parsing) against a mocked transport adapter.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
import responses
from src.main_app.clients.toolforge.toolforge_api_service import (
    ToolforgeApiService,
)
from src.main_app.clients.toolforge.toolforge_jobs_api_service import (
    ToolforgeApiError,
    ToolforgeJobsService,
)

API_URL: str = "https://api.svc.tools.eqiad1.wikimedia.cloud:30003"  # inside toolforge environment
EXTERNAL_API_URL: str = "https://api.svc.toolforge.org"  # external endpoint

TOOL_NAME = "svg-translate"
INTERNAL_HEALTHZ = f"{API_URL}/jobs/v1/healthz"
INTERNAL_METRICS = f"{API_URL}/jobs/v1/metrics"
INTERNAL_JOBS = f"{API_URL}/jobs/v1/tool/{TOOL_NAME}/jobs"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the environment variables read by the service."""
    monkeypatch.delenv("TOOLS_DEPLOY_TOKEN", raising=False)
    monkeypatch.delenv("TOOL_NAME", raising=False)


@pytest.fixture
def make_internal_api() -> Callable[..., ToolforgeApiService]:
    def _factory(api_route: str = "jobs", **kwargs) -> ToolforgeApiService:
        return ToolforgeApiService(
            api_route=api_route,
            tool_name=TOOL_NAME,
            home_dir="/home/tester",
            token="",
            internal=True,
            **kwargs,
        )

    return _factory


@pytest.fixture
def internal_api(make_internal_api: Callable[..., ToolforgeApiService]) -> ToolforgeApiService:
    return make_internal_api()


@pytest.fixture
def jobs_service() -> ToolforgeJobsService:
    return ToolforgeJobsService(tool_name=TOOL_NAME, home_dir="/home/tester", token="", internal=True)


# ----------------------------------------------------------------------
# ToolforgeApiService.request / healthcheck / metrics
# ----------------------------------------------------------------------
@responses.activate
def test_healthcheck_uses_internal_url_and_json_headers(internal_api: ToolforgeApiService) -> None:
    responses.add(responses.GET, INTERNAL_HEALTHZ, json={"status": "healthy"}, status=200)

    payload = internal_api.healthcheck()

    assert payload == {"status": "healthy"}
    request = responses.calls[0].request
    assert request.method == "GET"
    assert request.url == INTERNAL_HEALTHZ
    assert request.headers["Accept"] == "application/json"
    assert "User-Agent" in request.headers


@responses.activate
def test_metrics_returns_plain_text(internal_api: ToolforgeApiService) -> None:
    responses.add(
        responses.GET,
        INTERNAL_METRICS,
        body="jobs_created_total 42",
        status=200,
        content_type="text/plain",
    )

    assert internal_api.metrics() == "jobs_created_total 42"
    assert responses.calls[0].request.url == INTERNAL_METRICS


@responses.activate
def test_metrics_unversioned_route(make_internal_api: Callable[..., ToolforgeApiService]) -> None:
    api = make_internal_api(api_route="components")
    url = f"{API_URL}/components/metrics"
    responses.add(responses.GET, url, body="up 1", status=200)

    assert api.metrics() == "up 1"
    assert responses.calls[0].request.url == url


@responses.activate
def test_external_mode_targets_external_host_and_appends_token() -> None:
    api = ToolforgeApiService(
        api_route="jobs",
        tool_name=TOOL_NAME,
        home_dir="/home/tester",
        token="deploy-tok",
    )
    responses.add(responses.GET, f"{EXTERNAL_API_URL}/jobs/v1/healthz", json={"ok": True}, status=200)

    api.healthcheck()

    request = responses.calls[0].request
    assert urlsplit(request.url).netloc == "api.svc.toolforge.org"
    assert _query(request.url) == {"token": ["deploy-tok"]}


@responses.activate
def test_request_encodes_params_and_drops_none(internal_api: ToolforgeApiService) -> None:
    responses.add(responses.GET, INTERNAL_JOBS, json={"jobs": []}, status=200)

    internal_api.request("GET", f"/jobs/v1/tool/{TOOL_NAME}/jobs", params={"include_unset": True, "skip": None})

    assert _query(responses.calls[0].request.url) == {"include_unset": ["true"]}


@responses.activate
def test_request_sends_json_body(internal_api: ToolforgeApiService) -> None:
    responses.add(responses.POST, INTERNAL_JOBS, json={"job": {"name": "j1"}}, status=200)
    body = {"name": "j1", "cmd": "run.sh", "job_type": "one-off"}

    internal_api.request("POST", f"/jobs/v1/tool/{TOOL_NAME}/jobs", json=body)

    request = responses.calls[0].request
    assert request.method == "POST"
    assert json.loads(request.body) == body


@responses.activate
def test_request_check_true_raises_http_error(internal_api: ToolforgeApiService) -> None:
    responses.add(responses.GET, INTERNAL_HEALTHZ, body="kaboom", status=500)

    with pytest.raises(requests.HTTPError):
        internal_api.healthcheck()


@responses.activate
def test_request_check_false_returns_error_response(internal_api: ToolforgeApiService) -> None:
    responses.add(responses.GET, INTERNAL_HEALTHZ, body="kaboom", status=500)

    response = internal_api.request("GET", "/jobs/v1/healthz", check=False)

    assert response.status_code == 500
    assert response.text == "kaboom"


@responses.activate
def test_payload_empty_body_returns_empty_dict(internal_api: ToolforgeApiService) -> None:
    responses.add(responses.GET, INTERNAL_HEALTHZ, body=b"", status=200)

    assert internal_api.healthcheck() == {}


@responses.activate
def test_payload_non_json_body_falls_back_to_text(internal_api: ToolforgeApiService) -> None:
    responses.add(
        responses.GET,
        INTERNAL_HEALTHZ,
        body="plain text body",
        status=200,
        content_type="text/plain",
    )

    assert internal_api.healthcheck() == "plain text body"


@responses.activate
def test_external_mode_without_token_raises_before_any_http_call() -> None:
    api = ToolforgeApiService(api_route="jobs", tool_name=TOOL_NAME, home_dir="/home/tester", internal=False)

    with pytest.raises(ValueError, match="TOOLS_DEPLOY_TOKEN"):
        api.healthcheck()

    assert len(responses.calls) == 0


@responses.activate
def test_tool_name_is_percent_encoded_in_path() -> None:
    api = ToolforgeApiService(
        api_route="jobs",
        tool_name="my tool",
        home_dir="/home/tester",
        token="",
        internal=True,
    )
    url = f"{API_URL}/jobs/v1/tool/my%20tool/jobs"
    responses.add(responses.GET, url, json={"jobs": []}, status=200)

    api.request("GET", api._tool_path("/jobs"))

    assert responses.calls[0].request.url == url


def _query(url: str) -> dict[str, list[str]]:
    """Return the decoded query string of a URL."""
    return parse_qs(urlsplit(url).query)


# ----------------------------------------------------------------------
# ToolforgeJobsService endpoints
# ----------------------------------------------------------------------
@responses.activate
def test_show_job_success_returns_dataclass(jobs_service: ToolforgeJobsService) -> None:
    url = f"{INTERNAL_JOBS}/copy-svg-42"
    responses.add(
        responses.GET,
        url,
        json={
            "job": {"name": "copy-svg-42", "job_type": "one-off", "status": {"short": "succeeded"}},
            "messages": {"info": ["fetched"]},
        },
        status=200,
    )

    result = jobs_service.show_job("copy-svg-42")

    assert result.job is not None
    assert result.job.name == "copy-svg-42"
    assert result.job.job_type == "one-off"
    assert result.messages is not None
    assert result.messages.info == ["fetched"]
    assert responses.calls[0].request.method == "GET"


@responses.activate
def test_show_job_404_raises_toolforge_api_error_with_messages(jobs_service: ToolforgeJobsService) -> None:
    url = f"{INTERNAL_JOBS}/missing-job"
    responses.add(
        responses.GET,
        url,
        json={"error": ["Job 'missing-job' does not exist."], "info": ["check the name"]},
        status=404,
    )

    with pytest.raises(ToolforgeApiError) as exc_info:
        jobs_service.show_job("missing-job")

    exc = exc_info.value
    assert exc.status_code == 404
    assert exc.messages.error == ["Job 'missing-job' does not exist."]
    assert exc.messages.info == ["check the name"]
    assert "404 error from the Toolforge API" in str(exc)
    assert "Job 'missing-job' does not exist." in str(exc)
    assert exc.response is not None
    assert exc.response.status_code == 404
    # The error is an HTTPError, so existing handlers keep working.
    assert isinstance(exc, requests.HTTPError)


@responses.activate
def test_error_with_non_json_body_yields_default_messages(jobs_service: ToolforgeJobsService) -> None:
    url = f"{INTERNAL_JOBS}/weird-job"
    responses.add(responses.GET, url, body="<html>gateway error</html>", status=502)

    with pytest.raises(ToolforgeApiError) as exc_info:
        jobs_service.show_job("weird-job")

    exc = exc_info.value
    assert exc.status_code == 502
    assert exc.messages.error is None
    assert str(exc) == "502 error from the Toolforge API"


@responses.activate
def test_create_job_sends_post_with_json_payload(jobs_service: ToolforgeJobsService) -> None:
    responses.add(
        responses.POST,
        INTERNAL_JOBS,
        json={"job": {"name": "copy-svg-7", "job_type": "one-off"}, "messages": {}},
        status=200,
    )
    body = {
        "name": "copy-svg-7",
        "imagename": "tool-socks",
        "cmd": "bash run.sh",
        "job_type": "one-off",
        "memory": "1Gi",
    }

    result = jobs_service.create_job(body)

    assert result.job is not None
    assert result.job.name == "copy-svg-7"
    request = responses.calls[0].request
    assert request.method == "POST"
    assert json.loads(request.body) == body
    assert request.headers["Accept"] == "application/json"


@responses.activate
def test_delete_job_success(jobs_service: ToolforgeJobsService) -> None:
    url = f"{INTERNAL_JOBS}/old-job"
    responses.add(responses.DELETE, url, json={"messages": {"info": ["job deleted"]}}, status=200)

    result = jobs_service.delete_job("old-job")

    assert result.messages is not None
    assert result.messages.info == ["job deleted"]
    assert responses.calls[0].request.method == "DELETE"


@responses.activate
def test_list_jobs_with_include_unset_param(jobs_service: ToolforgeJobsService) -> None:
    responses.add(
        responses.GET,
        INTERNAL_JOBS,
        json={"jobs": [{"name": "j1", "job_type": "one-off"}], "messages": {}},
        status=200,
    )

    result = jobs_service.list_jobs(include_unset=True)

    assert result.jobs is not None
    assert [job.name for job in result.jobs] == ["j1"]
    assert _query(responses.calls[0].request.url) == {"include_unset": ["true"]}


@responses.activate
def test_get_logs_returns_plain_text(jobs_service: ToolforgeJobsService) -> None:
    url = f"{INTERNAL_JOBS}/copy-svg-1/logs"
    responses.add(responses.GET, url, body="line1\nline2\n", status=200, content_type="text/plain")

    logs = jobs_service.get_logs("copy-svg-1")

    assert logs == "line1\nline2\n"
    assert responses.calls[0].request.url == url


@responses.activate
def test_job_id_is_percent_encoded(jobs_service: ToolforgeJobsService) -> None:
    url = f"{INTERNAL_JOBS}/job%20with%20spaces/logs"
    responses.add(responses.GET, url, body="logs", status=200)

    jobs_service.get_logs("job with spaces")

    assert responses.calls[0].request.url == url


@responses.activate
def test_restart_job_posts_to_restart_path(jobs_service: ToolforgeJobsService) -> None:
    url = f"{INTERNAL_JOBS}/cron-job/restart"
    responses.add(responses.POST, url, json={"messages": {"info": ["restarted"]}}, status=200)

    result = jobs_service.restart_job("cron-job")

    assert responses.calls[0].request.method == "POST"
    assert result.messages is not None
    assert result.messages.info == ["restarted"]


@responses.activate
def test_network_error_propagates_as_requests_exception(jobs_service: ToolforgeJobsService) -> None:
    responses.add(responses.GET, f"{INTERNAL_JOBS}/j1", body=requests.ConnectionError("unreachable"))

    with pytest.raises(requests.ConnectionError):
        jobs_service.show_job("j1")
