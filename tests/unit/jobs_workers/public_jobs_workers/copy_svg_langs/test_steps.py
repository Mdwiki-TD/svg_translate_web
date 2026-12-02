from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from src.main_app.jobs_workers.public_jobs_workers.copy_svg_langs.steps import ExtractText, ExtractTitles

WIKITEXT = """*[[Commons:List of interactive graphs|Return to list]]

{{owidslider
|start        = 2024
|list         = Template:OWID/Absolute change co2#gallery
|location      = commons
|caption      =
|title        =
|language     =
|file         = [[File:absolute change co2, World, 2024 (cropped).svg|link=|thumb|upright=1.6|Absolute change co2]]
|startingView = World
}}

*'''Translate''': https://svgtranslate.toolforge.org/File:absolute_change_co2,_World,_1751.svg
*{{SVGLanguageszz|absolute_change_co2,_World,_1751.svg}}
{{-}}

==Data==
{{owidslidersrcs|id=gallery|widths=240|heights=240
|gallery-Asia=
File:absolute change co2, Asia, 1751.svg!year=1751
File:absolute change co2, Asia, 1752.svg!year=1752
File:absolute change co2, Asia, 1753.svg!year=1753
File:absolute change co2, Asia, 1754.svg!year=1754
File:absolute change co2, Asia, 1755.svg!year=1755
File:absolute change co2, Asia, 1756.svg!year=1756
File:absolute change co2, Asia, 1757.svg!year=1757
File:absolute change co2, Asia, 1758.svg!year=1758
File:absolute change co2, Asia, 1759.svg!year=1759
File:absolute change co2, Asia, 1760.svg!year=1760
File:absolute change co2, Asia, 1761.svg!year=1761
}}
"""


def test_titles_task_success():

    data = ExtractTitles.extract_titles(WIKITEXT)

    assert data.success is True
    assert data.main_title == "absolute change co2, World, 1751.svg"
    assert len(data.titles) == 12
    assert "absolute change co2, World, 2024 (cropped).svg" in data.titles


@pytest.fixture
def mock_extract_titles_services(monkeypatch: pytest.MonkeyPatch):
    mocks = {
        "get_files_list_data": MagicMock(),
    }
    monkeypatch.setattr(
        "src.main_app.jobs_workers.public_jobs_workers.copy_svg_langs.steps.SvgFilesCollector.get_files_list_data",
        mocks["get_files_list_data"],
    )
    return mocks


@pytest.fixture
def mock_extract_text_services(monkeypatch: pytest.MonkeyPatch):
    mocks = {
        "MwClientPage": MagicMock(),
    }
    monkeypatch.setattr(
        "src.main_app.jobs_workers.public_jobs_workers.copy_svg_langs.steps.MwClientPage",
        mocks["MwClientPage"],
    )
    return mocks


class TestextractText:
    def test_text_task_success(self, mock_extract_text_services):
        mock_extract_text_services["MwClientPage"].return_value.get_text.return_value = "content"

        result = ExtractText.extract_text_step("Title")

        assert result.success is True
        assert result.text == "content"

    def test_text_task_fail(self, mock_extract_text_services):
        mock_extract_text_services["MwClientPage"].return_value.get_text.return_value = None

        result = ExtractText.extract_text_step("Title")

        assert result.success is False
        assert result.text == ""

    def test_extract_text_step_success(self, mock_extract_text_services):
        mock_extract_text_services["MwClientPage"].return_value.get_text.return_value = "some wikitext"

        result = ExtractText.extract_text_step("File:Example.svg")

        assert result.success is True
        assert result.text == "some wikitext"
        assert result.error is None
        mock_extract_text_services["MwClientPage"].assert_called_once_with("File:Example.svg", None)

    def test_extract_text_step_fail(self, mock_extract_text_services):
        mock_extract_text_services["MwClientPage"].return_value.get_text.return_value = ""

        result = ExtractText.extract_text_step("File:Example.svg")

        assert result.success is False
        assert result.text == ""
        assert result.error == "No wikitext found"

    def test_extract_text_step_empty_title(self):
        result = ExtractText.extract_text_step("")

        assert result.success is False
        assert result.text == ""
        assert result.error == "No title found"

    def test_extract_text_step_none_title(self):
        result = ExtractText.extract_text_step(None)  # pyright: ignore[reportArgumentType]

        assert result.success is False
        assert result.text == ""
        assert result.error == "No title found"


class TestextractTitles:
    def test_titles_task_success(self, mock_extract_titles_services):
        mock_extract_titles_services["get_files_list_data"].return_value = {
            "main_title": "Main.svg",
            "titles": ["f1.svg", "f2.svg"],
        }

        data = ExtractTitles.extract_titles("wikitext")

        assert data.success is True
        assert data.main_title == "Main.svg"
        assert len(data.titles) == 2

    def test_titles_task_manual_title(self, mock_extract_titles_services):
        mock_extract_titles_services["get_files_list_data"].return_value = {
            "main_title": "Main.svg",
            "titles": ["f1.svg"],
        }

        data = ExtractTitles.extract_titles("wikitext", manual_main_title="Manual.svg")

        assert data.main_title == "Manual.svg"

    def test_titles_task_fail(self, mock_extract_titles_services):
        mock_extract_titles_services["get_files_list_data"].return_value = {"main_title": None, "titles": []}

        data = ExtractTitles.extract_titles("wikitext")

        assert data.success is False

    def test_extract_titles_step_success(self, mock_extract_titles_services):
        mock_extract_titles_services["get_files_list_data"].return_value = {
            "main_title": "Main.svg",
            "titles": ["File1.svg", "File2.svg"],
        }

        result = ExtractTitles.extract_titles("some text")

        assert result.success is True
        assert result.main_title == "Main.svg"
        assert result.titles == ["File1.svg", "File2.svg"]
        assert result.error is None

    def test_extract_titles_step_manual_title(self, mock_extract_titles_services):
        mock_extract_titles_services["get_files_list_data"].return_value = {
            "main_title": "Main.svg",
            "titles": ["File1.svg", "File2.svg"],
        }

        result = ExtractTitles.extract_titles("some text", manual_main_title="Manual.svg")

        assert result.success is True
        assert result.main_title == "Manual.svg"
