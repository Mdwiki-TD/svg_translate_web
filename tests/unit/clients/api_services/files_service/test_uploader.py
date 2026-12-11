from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import mwclient.errors
import pytest
import requests
from src.main_app.clients.api_services.files_service.objects import FileData
from src.main_app.clients.api_services.files_service.uploader import (
    _RETRY_DELAYS,
    FileUploader,
)

# ══════════════════════════════════════════════════════════════════════════════
# Fixtures & Helpers
# ══════════════════════════════════════════════════════════════════════════════


@pytest.fixture(autouse=True)
def mock_sleep(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    _mock = MagicMock()
    monkeypatch.setattr(
        "src.main_app.clients.api_services.files_service.uploader.time.sleep",
        _mock,
    )
    return _mock


def _err(message: str | None, error_details: str = "") -> dict[str, object]:
    """Helper to match the expected return structure of FileUploader."""
    return {"success": False, "error": message, "error_details": error_details}


@pytest.fixture
def tmp_file(tmp_path):
    """A real file on disk so Path.exists() returns True for unit logic."""
    f = tmp_path / "test.jpg"
    f.write_bytes(b"fake image data")
    return f


@pytest.fixture
def uploader(mock_site, tmp_file):
    """Standard uploader instance with mocks."""
    return FileUploader(
        site=mock_site,
    )


def make_api_error(code: str, info: str = "") -> mwclient.errors.APIError:
    return mwclient.errors.APIError(code, info, {})


def make_upload_response(result: str = "success") -> dict[str, Any]:
    return {"result": result, "filename": "Test_file.jpg"}


# ══════════════════════════════════════════════════════════════════════════════
# Test Groups
# ══════════════════════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════════════════════
# _check_kwargs
# ══════════════════════════════════════════════════════════════════════════════


class TestCheckKwargs:
    def test_no_site(self, tmp_file):
        u = FileUploader(site=None)
        data = FileData.from_dict(file_name="Test.jpg", file_path=tmp_file)
        assert u._check_kwargs(data) == _err("No site provided")

    def test_no_file_name(self, mock_site, tmp_file):
        u = FileUploader(site=mock_site)

        data = FileData.from_dict(file_name=None, file_path=tmp_file)
        assert u._check_kwargs(data) == _err("File name is required")

    def test_no_file_path(self, mock_site):
        u = FileUploader(site=mock_site)

        data = FileData.from_dict(file_name="Test.jpg", file_path=None)
        assert u._check_kwargs(data) == _err("File path is None")

    def test_existing_file_mode_not_on_commons(self, mock_site, tmp_file):
        mock_site.pages.__getitem__.return_value.exists = False
        u = FileUploader(site=mock_site)

        data = FileData.from_dict(file_name="Test.jpg", file_path=tmp_file, new_file=False)
        assert u._check_kwargs(data) == _err("File not found on Commons")

    def test_new_file_mode_already_on_commons(self, mock_site, tmp_file):
        mock_site.pages.__getitem__.return_value.exists = True
        u = FileUploader(site=mock_site)

        data = FileData.from_dict(file_name="Test.jpg", file_path=tmp_file, new_file=True)
        assert u._check_kwargs(data) == _err("File already exists on Commons")

    def test_file_not_on_local_filesystem(self, mock_site):
        mock_site.pages.__getitem__.return_value.exists = True
        u = FileUploader(site=mock_site)

        data = FileData.from_dict(file_name="Test.jpg", file_path=Path("/nonexistent/path.jpg"), new_file=False)
        assert u._check_kwargs(data) == _err("File not found")

    def test_all_valid_existing_file(self, mock_site, tmp_file):
        mock_page = MagicMock()
        mock_page.exists = True
        mock_site.pages.__getitem__.return_value = mock_page
        data = FileData.from_dict(file_name="Test.jpg", file_path=tmp_file, new_file=False)
        u = FileUploader(site=mock_site)

        assert u._check_kwargs(data) == {"success": True, "error": None}

    def test_all_valid_new_file(self, mock_site_pages, tmp_file):
        _site = mock_site_pages(False)
        u = FileUploader(site=_site)

        data = FileData.from_dict(file_name="Test.jpg", file_path=tmp_file, new_file=True)
        assert u._check_kwargs(data) == {"success": True, "error": None}


# ══════════════════════════════════════════════════════════════════════════════
# _upload_file  (single attempt)
# ══════════════════════════════════════════════════════════════════════════════


class TestUploadFileInternal:
    """Tests the error handling mapping in _upload_file."""

    def test_success(self, uploader: FileUploader) -> None:
        uploader._site_upload = MagicMock(return_value=make_upload_response())
        data = FileData.from_dict(
            file_name="Test_file.jpg",
            file_path=tmp_file,
            summary="test summary",
            description="test description",
            new_file=False,
        )

        result = uploader._upload_file(data)
        assert result["result"] == "success"
        assert "error" not in result

    @pytest.mark.parametrize(
        "exception, expected_code",
        [
            (mwclient.errors.AssertUserFailedError(), "assertuserfailed"),
            (mwclient.errors.UserBlocked(MagicMock()), "userblocked"),  # type: ignore
            (mwclient.errors.InsufficientPermission(MagicMock()), "insufficientpermission"),
            (mwclient.errors.FileExists("Test.jpg"), "fileexists"),
            (mwclient.errors.MaximumRetriesExceeded(MagicMock(), MagicMock()), "maxretriesexceeded"),
            (requests.exceptions.Timeout("timed out"), "timeout"),
            (requests.exceptions.ConnectionError("refused"), "connectionerror"),
            (requests.exceptions.HTTPError("403"), "httperror"),
            (make_api_error("ratelimited"), "ratelimited"),
            (make_api_error("fileexists-no-change"), "fileexists-no-change"),
        ],
    )
    def test_exception_mapping(self, uploader, exception, expected_code):
        uploader._site_upload = MagicMock(side_effect=exception)
        data = FileData.from_dict(
            file_name="Test_file.jpg",
            file_path=tmp_file,
            summary="test summary",
            description="test description",
            new_file=False,
        )

        result = uploader._upload_file(data)
        assert result["error"] == expected_code

    def test_other_api_error(self, uploader: FileUploader) -> None:
        uploader._site_upload = MagicMock(side_effect=make_api_error("badtoken", "Invalid token"))
        data = FileData.from_dict(
            file_name="Test_file.jpg",
            file_path=tmp_file,
            summary="test summary",
            description="test description",
            new_file=False,
        )

        result = uploader._upload_file(data)
        assert result["error"] == "badtoken"
        assert "error_details" in result

    def test_unexpected_exception(self, uploader: FileUploader) -> None:
        uploader._site_upload = MagicMock(side_effect=RuntimeError("boom"))
        data = FileData.from_dict(
            file_name="Test_file.jpg",
            file_path=tmp_file,
            summary="test summary",
            description="test description",
            new_file=False,
        )

        result = uploader._upload_file(data)
        assert result["error"] == "unexpected"
        assert "boom" in str(result["error_details"])


# ══════════════════════════════════════════════════════════════════════════════
# _upload_with_retry
# ══════════════════════════════════════════════════════════════════════════════


class TestUploadWithRetry:
    def test_succeeds_on_first_retry(self, uploader: FileUploader) -> None:
        uploader._upload_file = MagicMock(return_value=make_upload_response())
        result = uploader._upload_with_retry(FileData(file_name="file.svg", file_path=""))
        assert result["result"] == "success"

    def test_exhausts_all_retries(self, uploader: FileUploader) -> None:
        uploader._upload_file = MagicMock(return_value=_err("ratelimited", ""))
        result = uploader._upload_with_retry(FileData(file_name="file.svg", file_path=""))
        assert result["error"] == "ratelimited"
        assert uploader._upload_file.call_count == len(_RETRY_DELAYS)

    def test_sleeps_correct_delays(self, uploader: MagicMock, mock_sleep):
        uploader._upload_file = MagicMock(return_value=_err("ratelimited", ""))
        uploader._upload_with_retry(FileData(file_name="file.svg", file_path=""))
        sleep_calls = [call.args[0] for call in mock_sleep.call_args_list]
        assert sleep_calls == list(_RETRY_DELAYS)

    def test_stops_early_on_non_ratelimited_error(self, uploader: FileUploader) -> None:
        """If a non-ratelimited error occurs during retry, return it immediately."""
        uploader._upload_file = MagicMock(
            side_effect=[
                _err("ratelimited", ""),
                _err("userblocked", "User is blocked"),
            ]
        )
        result = uploader._upload_with_retry(FileData(file_name="file.svg", file_path=""))
        assert result["error"] == "userblocked"
        assert uploader._upload_file.call_count == 2

    def test_succeeds_on_second_retry(self, uploader: FileUploader) -> None:
        uploader._upload_file = MagicMock(
            side_effect=[
                _err("ratelimited", ""),
                _err("ratelimited", ""),
                make_upload_response(),
            ]
        )
        result = uploader._upload_with_retry(FileData(file_name="file.svg", file_path=""))
        assert result["result"] == "success"
        assert uploader._upload_file.call_count == 3
