from __future__ import annotations

import logging

from flask import flash, render_template

from ....core.auth.current_user_resolver import CurrentUserResolver
from ....database import db_session
from ....database.services import JobsDbService, UserJobsStats
from ....jobs_workers.workers_lists import jobs_data_public
from ...base import BaseMethodView, BaseViewsRegistrar

logger = logging.getLogger(__name__)


class UserProfileView(BaseMethodView):
    """View to handle rendering user profile dashboard and statistics."""

    VIEW_PATHS = [
        BaseMethodView.url_rule("dashboard_main", "/"),
        BaseMethodView.url_rule("dashboard", "/<string:user_name>"),
    ]

    def __init__(self) -> None:
        self.jobs_service = JobsDbService(session=db_session)

    def get(self, user_name: str = "") -> str:
        """Render user profile page with job statistics."""
        user = CurrentUserResolver.get_current_user()

        if not user_name:
            if not user:
                flash("You must be logged in to view your profile.", "warning")
                return render_template("profile.html")

            user_name = user.username
            show_all = True
        else:
            show_all = bool(user and getattr(user, "is_active_admin", False))

        try:
            if show_all:
                data = self.jobs_service.get_all_user_jobs_stats(user_name)
            else:
                data = self.jobs_service.get_user_jobs_stats(
                    username=user_name,
                    jobs_types=list(jobs_data_public.keys()),
                )

        except Exception:  # pragma: no cover - defensive guard
            logger.exception("Unable to load user stats.")
            flash("Unable to load user job statistics.", "danger")
            data = UserJobsStats.empty()

        return render_template(
            "profile.html",
            username=user_name,
            stats=data.stats,
            recent_jobs=data.recent_jobs,
            jobs_data_public=list(jobs_data_public.keys()),
        )


class ProfileView(BaseViewsRegistrar):
    NAME = "profile"
    URL_PREFIX = "/profile"

    view_funcs = [
        UserProfileView,
    ]


__all__ = [
    "ProfileView",
]
