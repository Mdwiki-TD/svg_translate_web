"""Utility modules for the main application."""

from ..jobs_workers.admin_jobs_workers.add_lang_categories_to_owid_pages.categories_data import (
    LANG_CODE_CATEGORY_MAP,
    lang_code_category,
)

__all__ = [
    "LANG_CODE_CATEGORY_MAP",
    "lang_code_category",
]
