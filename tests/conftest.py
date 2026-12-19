"""
Shared pytest fixtures.

Boot a Flask app once per session with CSRF on (so tests exercise the
real protection path) and provide helpers for scraping CSRF tokens and
for switching session identity. Each test gets a fresh JobStore so jobs
don't leak across tests.
"""

from __future__ import annotations

import os
import secrets
import sys
import tempfile
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from cryptography.fernet import Fernet
from flask.app import Flask
from flask.testing import FlaskClient
from pytest_socket import disable_socket
from sqlalchemy import text
from sqlalchemy.engine import Engine

if sys:
    # tempfile.gettempdir() returns the path to the system's directory for temporary files
    system_temp_dir = Path(tempfile.gettempdir())

    # Now correctly combine it with "test" and set the environment variable
    os.environ["MAIN_DIR"] = str(system_temp_dir / "test")

    # Make the src/ directory importable as `main_app`. The repo's prod
    # entrypoint src/app.py does the same trick.
    _REPO = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(_REPO / "www/python"))

    # ── Set ALL env vars before any src.* import ─────────────────────────────────
    # config.py executes Settings.load() at module level and raises RuntimeError
    # if FLASK_SECRET_KEY is missing, so every env var must be set here first,
    # before any import that pulls in src.main_app.
    os.environ.setdefault("FLASK_SECRET_KEY", secrets.token_hex(16))
    os.environ.setdefault("FLASK_ENV", "testing")
    os.environ.setdefault("APP_ENV", "testing")
    os.environ.setdefault("OAUTH_ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8"))
    os.environ.setdefault("OAUTH_CONSUMER_KEY", "test-consumer-key")
    os.environ.setdefault("OAUTH_CONSUMER_SECRET", "test-consumer-secret")

    os.environ.setdefault("OAUTH_MWURI", "https://example.org/w/index.php")
    os.environ.setdefault("WIKI_DOMAIN", "test.wikipedia.org")

    # Get the project root directory (parent of pytests folder)
    project_root = Path(__file__).parent.parent

    # Add python_src to sys.path so we can import from 'src' as a package
    python_src_path = project_root  # / "python_src"
    sys.path.insert(0, str(python_src_path))

    # Initialize environment variables and imports before tests run
    from src.bootstrap import EnvironmentInitializer

    EnvironmentInitializer.setup(load_env=False)


# Import after environment setup
from src.main_app import AppFactory
from src.main_app.config import TestingConfig
from src.main_app.core.auth.current_user import CurrentUser
from src.main_app.database import db as _db
from src.main_app.database import db_session
from src.main_app.database.create_helper import create_tables, create_views


@pytest.fixture(autouse=True)
def stop_nets(request):
    # Allow network access only if the 'network' mark is explicitly present
    if "network" in request.node.keywords or "enable_socket" in request.node.keywords:
        from pytest_socket import enable_socket

        enable_socket()
        return

    # Otherwise, disable the socket for all other tests
    disable_socket(allow_unix_socket=True)


@pytest.fixture
def load_fixture() -> Callable[[str], str]:
    def loader(name: str) -> str:
        path = Path(__file__).parent / name
        assert path.exists(), f"Fixture file missing: {path}"

        return path.read_text(encoding="utf-8")

    return loader


# ── app fixtures ───────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def mock_app() -> Generator[Flask, Any, None]:  # noqa: UP043
    """
    Create and configure a test Flask application.
    """
    application = AppFactory.create(TestingConfig)
    application.config.update(TESTING=True)

    with application.app_context():
        yield application


@pytest.fixture
def test_client(mock_app: Flask) -> FlaskClient:
    """Create a test client for the app.

    Args:
        mock_app: The Flask application fixture.

    Returns:
        Test client for making HTTP requests.
    """
    return mock_app.test_client()


# ── db fixtures ───────────────────────────────────────────────────────────────────


def sqlite_view_functions(engine: Engine) -> None:
    """Register MySQL-compatible functions used by views for SQLite tests."""
    raw_connection = engine.raw_connection()
    raw_connection.create_function("now", 0, lambda: "2026-01-01")
    raw_connection.create_function("YEAR", 1, lambda value: int(str(value)[:4]))
    raw_connection.close()


@pytest.fixture(autouse=True)
def setup_db(mock_app: Flask, sqlite_db_session):
    """
    Initialize an in-memory SQLite database for tests using Flask-SQLAlchemy.

    Creates all real tables (skipping views) and creates views manually.
    The Flask-SQLAlchemy session (db_session) is used throughout tests.
    """
    from src.main_app.database import DatabaseBuilder

    with mock_app.app_context():
        DatabaseBuilder.register_events(_db.engine)
        sqlite_view_functions(_db.engine)

        create_tables(_db)
        create_views(_db)

        yield

        sqlite_db_session.remove()

        # Drop views first (SQLite requires DROP VIEW, not DROP TABLE)
        with _db.engine.connect() as conn:
            for table in _db.metadata.tables.values():
                if table.info.get("is_view"):
                    try:
                        conn.execute(text(f"DROP VIEW IF EXISTS {table.name}"))
                    except Exception:
                        pass
            conn.commit()

        # Drop only real tables
        real_tables = [t for t in _db.metadata.tables.values() if not t.info.get("is_view")]
        _db.metadata.drop_all(_db.engine, tables=real_tables)


@pytest.fixture
def sqlite_db_session():
    yield db_session


# ── mwclient_page fixtures ───────────────────────────────────────────────────────────────────


@pytest.fixture
def mock_site() -> MagicMock:
    _mock_site = MagicMock(name="mw_site")
    _mock_site.username = "user"
    _mock_site.rights = ["autopatrol", "edit", "upload"]
    return _mock_site


@pytest.fixture
def mock_page() -> MagicMock:
    return MagicMock()


@pytest.fixture
def mock_site_pages(mock_site, mock_page):
    def _factory(page_exists: bool) -> MagicMock:
        mock_page.exists = page_exists

        mock_pages = MagicMock()
        mock_pages.__getitem__ = MagicMock(return_value=mock_page)

        mock_site.pages = mock_pages
        return mock_site

    return _factory


# ── get_current_user mocks ───────────────────────────────────────────────────────────────────


@pytest.fixture
def mock_get_current_user(monkeypatch):
    mock_user = MagicMock(return_value=MagicMock())
    monkeypatch.setattr(
        "src.main_app.core.auth.current_user_resolver.CurrentUserResolver.get_current_user",
        mock_user,
    )
    monkeypatch.setattr(
        "src.main_app.decorators.admin_decorators.CurrentUserResolver.get_current_user",
        mock_user,
    )
    monkeypatch.setattr(
        "src.main_app.decorators.auth_decorators.CurrentUserResolver.get_current_user",
        mock_user,
    )
    return mock_user


@pytest.fixture
def mock_admin_required(mock_get_current_user):
    """Mock admin_required decorator to bypass authentication checks.

    Inject this fixture into admin route tests to bypass authentication
    so tests can focus on route functionality rather than auth.
    """
    # Mock get_current_user to return a valid user object
    mock_user = CurrentUser(
        user_id=0,
        username="ADMIN_USER",
        access_token="",
        access_secret="",
        is_active_coordinator=True,
        is_active_admin=True,
    )
    mock_get_current_user.return_value = mock_user


@pytest.fixture
def mock_crypto_service():
    service = MagicMock()
    service.generate_key.return_value = "rand_key"
    service.encrypt.return_value = "fallback_key"
    service.decrypt.return_value = "fallback_key"
    return service


@pytest.fixture
def mock_token_service():
    token_service = MagicMock()
    mock_token = MagicMock()
    token_service.get_user_token_by_username.return_value = mock_token
    return token_service


@pytest.fixture
def mock_wikidata_client():
    return MagicMock()


@pytest.fixture
def mock_mediawiki_api():
    mw_api = MagicMock()
    mw_api.get_title_info.return_value = {"ns": 0}
    return mw_api


# ── jobs_workers fixtures ───────────────────────────────────────────────────────────────────


@pytest.fixture
def mock_before_run(monkeypatch: pytest.MonkeyPatch):
    # Bypass BaseObjectsJobWorker.before_run
    monkeypatch.setattr("src.main_app.jobs.base_worker.BaseObjectsJobWorker.before_run", MagicMock(return_value=True))


@pytest.fixture
def mock_base_worker(monkeypatch: pytest.MonkeyPatch):
    """Mock non-DB services common to workers (file I/O, mwclient site, DB calls).

    ``update_job_status`` and ``update_job_status_with_retry`` are kept mocked
    because most worker tests exercise orchestration logic and do not create
    real JobRecords in the database.  Tests that need real DB updates should
    use a ``seeded_job`` fixture instead.
    """
    mocks = {
        "get_user_site": MagicMock(return_value=MagicMock(name="mw_site")),
        "save_result": MagicMock(),
        "update_job_status": MagicMock(),
        "update_job_status_with_retry": MagicMock(),
        "is_cancel_file_exist": MagicMock(return_value=False),
    }
    monkeypatch.setattr(
        "src.main_app.jobs.base_worker.WikiSiteClient.get_user_site",
        mocks["get_user_site"],
    )
    monkeypatch.setattr("src.main_app.jobs.base_worker.JobsDbService.update_job_status", mocks["update_job_status"])
    monkeypatch.setattr(
        "src.main_app.jobs.base_worker.JobsDbService.update_job_status_with_retry",
        mocks["update_job_status_with_retry"],
    )
    monkeypatch.setattr(
        "src.main_app.jobs.base_worker.JobFilesService.save_result",
        mocks["save_result"],
    )
    monkeypatch.setattr(
        "src.main_app.jobs.base_worker.JobFilesService.is_cancel_file_exist",
        mocks["is_cancel_file_exist"],
    )
    return mocks
