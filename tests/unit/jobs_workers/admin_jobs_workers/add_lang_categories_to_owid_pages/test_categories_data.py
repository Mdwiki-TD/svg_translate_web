"""Tests for categories_data.py."""

from __future__ import annotations

from src.main_app.jobs_workers.admin_jobs_workers.add_lang_categories_to_owid_pages.categories_data import (
    lang_code_category,
)


class TestLangCodeCategory:
    def test_known_code(self):
        assert lang_code_category("en") == "English-language SVG"
        assert lang_code_category("fr") == "French-language SVG"
        assert lang_code_category("ar") == "Arabic-language SVG"

    def test_unknown_code(self):
        assert lang_code_category("xyz") is None

    def test_empty_string(self):
        assert lang_code_category("") is None
