"""Tests for shared_jobs_view ."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from src.main_app.routes.public.shared_jobs_view import JobsManagements


class TestCanManageJob:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path):
        """Setup test."""
        self.service = JobsManagements(bp_name="public_jobs", jobs_dir=tmp_path)

    def test_can_manage_job_none_user(self):
        """Test can_manage_job returns False when user is None."""
        job = MagicMock()
        job.username = "test_user"
        assert self.service.can_manage_job(job.username, None) is False

    def test_can_manage_job_admin(self):
        """Test can_manage_job returns True when user is admin (admin)."""
        job = MagicMock()
        job.username = "other_user"

        user = MagicMock()
        user.username = "admin_user"
        user.is_active_admin = True
        assert self.service.can_manage_job(job.username, user) is True

    def test_can_manage_job_owner(self):
        """Test can_manage_job returns True when user is job owner."""
        job = MagicMock()
        job.username = "owner_user"

        user = MagicMock()
        user.username = "owner_user"
        user.is_active_admin = False
        assert self.service.can_manage_job(job.username, user) is True

    def test_can_manage_job_not_owner_not_admin(self):
        """Test can_manage_job returns False when user is not owner and not admin."""
        job = MagicMock()
        job.username = "owner_user"

        user = MagicMock()
        user.username = "other_user"
        user.is_active_admin = False
        assert self.service.can_manage_job(job.username, user) is False

    def test_job_with_no_username(self):
        job = MagicMock()
        job.username = None
        user = MagicMock()
        user.username = "user"
        user.is_active_admin = False
        assert self.service.can_manage_job(job.username, user) is False

    def test_can_manage_job_no_job_username(self):
        """Test can_manage_job returns True for admin when job has no username."""
        job = MagicMock()
        job.username = None

        user = MagicMock()
        user.username = "admin"
        user.is_active_admin = True
        assert self.service.can_manage_job(job.username, user) is True
