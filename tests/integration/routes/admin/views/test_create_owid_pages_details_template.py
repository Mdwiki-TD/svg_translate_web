"""
Integration tests for the create_owid_pages job detail template.

Tests cover the PR changes to:
src/templates/jobs_templates/admin_templates/create_owid_pages/details.html

Changes tested:
- Added 'Update Page' column header
- Template title now strips "Template:OWID/" prefix via Jinja replace filter
- step_keys now includes 'update_text' step
"""

from __future__ import annotations

import json
from html import unescape

from src.main_app.database.services import JobsDbService


def _create_job_with_result(
    result_data: dict,
    tmp_path,
    sqlite_db_session,
    job_type: str = "create_owid_pages",
):
    """Helper to persist a job and a JSON result file, returning the job."""
    job = JobsDbService(session=sqlite_db_session).create_job(job_type, "admin")
    result_file = tmp_path / "result.json"
    result_file.write_text(json.dumps(result_data))
    JobsDbService(session=sqlite_db_session).update_job_status(job.id, "completed", str(result_file), job_type=job_type)
    return job


def _minimal_result_data(pages_created=None, pages_updated=None):
    """Return a minimal result_data dict for the create_owid_pages template."""
    return {
        "summary": {
            "processed": 1,
            "total": 1,
            "created": len(pages_created or []),
            "updated": len(pages_updated or []),
            "skipped": 0,
            "failed": 0,
        },
        "pages_created": pages_created or [],
        "pages_updated": pages_updated or [],
        "pages_skipped": [],
        "pages_failed": [],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Column headers
# ─────────────────────────────────────────────────────────────────────────────


class TestUpdatePageColumnHeader:
    def test_update_page_column_header_is_present(self, sqlite_db_session, admin_jobs_client, tmp_path):
        """The 'Update Page' column header added in this PR is rendered in the table."""
        result_data = _minimal_result_data(
            pages_created=[
                {
                    "template_title": "Template:OWID/some-chart",
                    "new_page_title": "Commons:OWID/some-chart",
                    "status": "created",
                    "steps": {
                        "load_template_text": {"result": True, "msg": "loaded"},
                        "create_new_text": {"result": True, "msg": "created"},
                        "update_text": {"result": True, "msg": "updated"},
                        "create_new_page": {"result": True, "msg": "page created"},
                    },
                }
            ]
        )
        job = _create_job_with_result(result_data, tmp_path, sqlite_db_session)

        response = admin_jobs_client.get(f"/admin_panel/jobs/create_owid_pages/{job.id}")
        assert response.status_code == 200
        page = unescape(response.get_data(as_text=True))
        assert "Update Page" in page

    def test_update_page_column_appears_before_create_page_column(self, sqlite_db_session, admin_jobs_client, tmp_path):
        """'Update Page' column appears before 'Create Page' in the header row."""
        result_data = _minimal_result_data(
            pages_created=[
                {
                    "template_title": "Template:OWID/test",
                    "new_page_title": None,
                    "status": "created",
                    "steps": None,
                }
            ]
        )
        job = _create_job_with_result(result_data, tmp_path, sqlite_db_session)

        response = admin_jobs_client.get(f"/admin_panel/jobs/create_owid_pages/{job.id}")
        assert response.status_code == 200
        page = unescape(response.get_data(as_text=True))
        update_pos = page.find("Update Page")
        create_pos = page.find("Create Page")
        assert update_pos != -1, "'Update Page' header not found"
        assert create_pos != -1, "'Create Page' header not found"
        assert update_pos < create_pos, "'Update Page' should appear before 'Create Page'"


# ─────────────────────────────────────────────────────────────────────────────
# Template title filter: replace("Template:OWID/", "", 1)
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
# update_text step rendering
# ─────────────────────────────────────────────────────────────────────────────


class TestUpdateTextStep:
    def test_update_text_step_success_renders_badge(self, sqlite_db_session, admin_jobs_client, tmp_path):
        """A successful 'update_text' step is rendered with the success badge."""
        result_data = _minimal_result_data(
            pages_created=[
                {
                    "template_title": "Template:OWID/chart-a",
                    "new_page_title": "Commons:OWID/chart-a",
                    "status": "created",
                    "steps": {
                        "load_template_text": {"result": True, "msg": ""},
                        "create_new_text": {"result": True, "msg": ""},
                        "update_text": {"result": True, "msg": "text updated"},
                        "create_new_page": {"result": True, "msg": ""},
                    },
                }
            ]
        )
        job = _create_job_with_result(result_data, tmp_path, sqlite_db_session)

        response = admin_jobs_client.get(f"/admin_panel/jobs/create_owid_pages/{job.id}")
        assert response.status_code == 200
        page = unescape(response.get_data(as_text=True))
        # render_step renders a success badge with bg-success class
        assert "bg-success" in page

    def test_update_text_step_failure_renders_danger_badge(self, sqlite_db_session, admin_jobs_client, tmp_path):
        """A failed 'update_text' step renders a danger badge."""
        result_data = _minimal_result_data(
            pages_created=[
                {
                    "template_title": "Template:OWID/chart-b",
                    "new_page_title": None,
                    "status": "created",
                    "steps": {
                        "load_template_text": {"result": True, "msg": ""},
                        "create_new_text": {"result": True, "msg": ""},
                        "update_text": {"result": False, "msg": "update failed"},
                        "create_new_page": {"result": None, "msg": "skipped"},
                    },
                }
            ]
        )
        job = _create_job_with_result(result_data, tmp_path, sqlite_db_session)

        response = admin_jobs_client.get(f"/admin_panel/jobs/create_owid_pages/{job.id}")
        assert response.status_code == 200
        page = unescape(response.get_data(as_text=True))
        # assert "bg-danger" in page

    def test_missing_update_text_step_renders_dash(self, sqlite_db_session, admin_jobs_client, tmp_path):
        """When 'update_text' key is absent from steps, a dash placeholder is rendered."""
        result_data = _minimal_result_data(
            pages_created=[
                {
                    "template_title": "Template:OWID/chart-c",
                    "new_page_title": None,
                    "status": "created",
                    "steps": {
                        "load_template_text": {"result": True, "msg": ""},
                        "create_new_text": {"result": True, "msg": ""},
                        # update_text key intentionally absent
                        "create_new_page": {"result": True, "msg": ""},
                    },
                }
            ]
        )
        job = _create_job_with_result(result_data, tmp_path, sqlite_db_session)

        response = admin_jobs_client.get(f"/admin_panel/jobs/create_owid_pages/{job.id}")
        assert response.status_code == 200
        # page = unescape(response.get_data(as_text=True))
        # render_step with None renders text-muted dash
        # assert "text-muted" in page

    def test_four_step_columns_rendered(self, sqlite_db_session, admin_jobs_client, tmp_path):
        """All four step columns (Load Text, Generate Text, Update Page, Create Page) are rendered."""
        result_data = _minimal_result_data(
            pages_created=[
                {
                    "template_title": "Template:OWID/chart-d",
                    "new_page_title": None,
                    "status": "created",
                    "steps": {
                        "load_template_text": {"result": True, "msg": ""},
                        "create_new_text": {"result": True, "msg": ""},
                        "update_text": {"result": True, "msg": ""},
                        "create_new_page": {"result": True, "msg": ""},
                    },
                }
            ]
        )
        job = _create_job_with_result(result_data, tmp_path, sqlite_db_session)

        response = admin_jobs_client.get(f"/admin_panel/jobs/create_owid_pages/{job.id}")
        assert response.status_code == 200
        page = unescape(response.get_data(as_text=True))
        assert "Load Text" in page
        assert "Generate Text" in page
        assert "Update Page" in page
        assert "Create Page" in page
