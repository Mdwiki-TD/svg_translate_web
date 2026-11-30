"""Tests for the owidslidersrcs_utils module."""

from __future__ import annotations

from src.main_app.app_services.new_wikitext.owid_gallery import SlidersGalleryReader


class TestMatchLastWorldFileWithFullDate:
    """Tests for match_newest_world_file function."""

    def test_empty_text_returns_empty(self):
        """Test that empty text returns empty string."""
        result = SlidersGalleryReader.match_newest_world_file("")
        assert result == ""

    def test_no_valid_lines_returns_empty(self):
        """Test that text without valid lines returns empty string."""
        result = SlidersGalleryReader.match_newest_world_file("Some random text\nMore text")
        assert result == ""

    def test_single_valid_line_with_full_date(self):
        """Test with single valid line containing full date."""
        text = "File:test, World, Apr 15, 1950.svg!year=Apr 15, 1950"
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test, World, Apr 15, 1950.svg"

    def test_multiple_lines_returns_latest_date(self):
        """Test that function returns file with latest full date."""
        text = """
File:youth mortality rate, World, Apr 15, 1950.svg!year=Apr 15, 1950
File:youth mortality rate, World, May 20, 1951.svg!year=May 20, 1951
File:youth mortality rate, World, Mar 10, 1951.svg!year=Mar 10, 1951
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:youth mortality rate, World, May 20, 1951.svg"

    def test_invalid_month_skipped(self):
        """Test that lines with invalid month are skipped."""
        text = """
File:test, World, Xyz 15, 1950.svg!year=Xyz 15, 1950
File:valid, World, Apr 15, 1950.svg!year=Apr 15, 1950
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:valid, World, Apr 15, 1950.svg"

    def test_invalid_year_format_skipped(self):
        """Test that lines with invalid year format are skipped."""
        text = """
File:test, World, 1950.svg!invalid_year
File:valid, World, Apr 15, 2000.svg!year=Apr 15, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:valid, World, Apr 15, 2000.svg"

    def test_line_without_exclamation_skipped(self):
        """Test that lines without ! are skipped."""
        text = """
File:test.svg
File:valid, World, Apr 15, 2000.svg!year=Apr 15, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:valid, World, Apr 15, 2000.svg"

    def test_underscores_replaced_with_spaces(self):
        """Test that underscores in filename are replaced with spaces."""
        text = "File:test_file_name, World, Apr 15, 1950.svg!year=Apr 15, 1950"
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test file name, World, Apr 15, 1950.svg"

    def test_filename_with_parentheses(self):
        """Test filename with parentheses."""
        text = "File:test_(example), World, Apr 15, 2020.svg!year=Apr 15, 2020"
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test (example), World, Apr 15, 2020.svg"

    def test_filename_with_hyphen(self):
        """Test filename with hyphen."""
        text = "File:test-file, World, Apr 15, 2020.svg!year=Apr 15, 2020"
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test-file, World, Apr 15, 2020.svg"

    def test_fallback_to_year_only(self):
        """Test fallback to year-only format when no full date."""
        text = """
File:test, World, 1950.svg!year=1950
File:test, World, 1960.svg!year=1960
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test, World, 1960.svg"

    def test_mixed_date_formats(self):
        """Test handling of mixed date formats (full date and year only)."""
        text = """
File:test, World, 1950.svg!year=1950
File:test, World, Apr 15, 1949.svg!year=Apr 15, 1949
File:test, World, 1955.svg!year=1955
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        # 1955 is the latest year
        assert result == "File:test, World, 1955.svg"

    def test_same_year_different_month(self):
        """Test comparing different months in the same year."""
        text = """
File:test, World, Dec 31, 2000.svg!year=Dec 31, 2000
File:test, World, Jan 1, 2000.svg!year=Jan 1, 2000
File:test, World, Jun 15, 2000.svg!year=Jun 15, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test, World, Dec 31, 2000.svg"

    def test_all_months(self):
        """Test all month abbreviations are recognized."""
        text = """
File:test, World, Jan 1, 2000.svg!year=Jan 1, 2000
File:test, World, Feb 2, 2000.svg!year=Feb 2, 2000
File:test, World, Mar 3, 2000.svg!year=Mar 3, 2000
File:test, World, Apr 4, 2000.svg!year=Apr 4, 2000
File:test, World, May 5, 2000.svg!year=May 5, 2000
File:test, World, Jun 6, 2000.svg!year=Jun 6, 2000
File:test, World, Jul 7, 2000.svg!year=Jul 7, 2000
File:test, World, Aug 8, 2000.svg!year=Aug 8, 2000
File:test, World, Sep 9, 2000.svg!year=Sep 9, 2000
File:test, World, Oct 10, 2000.svg!year=Oct 10, 2000
File:test, World, Nov 11, 2000.svg!year=Nov 11, 2000
File:test, World, Dec 12, 2000.svg!year=Dec 12, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test, World, Dec 12, 2000.svg"

    def test_whitespace_in_year_part(self):
        """Test handling of whitespace in year part."""
        text = "File:test, World, Apr 15, 1950.svg!  year  =  Apr 15, 1950  "
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test, World, Apr 15, 1950.svg"


class TestMatchLastWorldFileWithFullDateEdgeCases:
    """Edge case tests for match_newest_world_file."""

    def test_invalid_filename_formats_skipped(self):
        """Test that various invalid filename formats are skipped."""
        text = """
NoFilePrefix.svg!year=Apr 15, 1950
File:.svg!year=Apr 15, 1950
File:test.txt!year=Apr 15, 1950
File:valid, World, Apr 15, 2000.svg!year=Apr 15, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:valid, World, Apr 15, 2000.svg"

    def test_single_digit_day(self):
        """Test handling of single digit day."""
        text = "File:test, World, Apr 5, 1950.svg!year=Apr 5, 1950"
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test, World, Apr 5, 1950.svg"

    def test_case_insensitive_month(self):
        """Test that month matching is case insensitive."""
        text = """
File:test, World, apr 15, 1950.svg!year=apr 15, 1950
File:test, World, APR 20, 1950.svg!year=APR 20, 1950
File:test, World, Apr 25, 1950.svg!year=Apr 25, 1950
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test, World, Apr 25, 1950.svg"

    def test_line_without_bang_skipped(self):
        """Test that lines without ! are skipped (line 45)."""
        text = """
File:test.svg
File:valid, World, Apr 15, 2000.svg!year=Apr 15, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:valid, World, Apr 15, 2000.svg"

    def test_invalid_filename_regex_skipped(self):
        """Test that lines not matching filename regex are skipped (line 53)."""
        text = """
NoFilePrefix.svg!year=Apr 15, 1950
File:valid, World, Apr 15, 2000.svg!year=Apr 15, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:valid, World, Apr 15, 2000.svg"

    def test_invalid_month_skipped(self):
        """Test that lines with invalid month are skipped (line 61)."""
        text = """
File:test, World, Invalid 15, 1950.svg!year=Invalid 15, 1950
File:valid, World, Apr 15, 2000.svg!year=Apr 15, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:valid, World, Apr 15, 2000.svg"

    def test_invalid_date_format_skipped(self):
        """Test that lines with invalid date format are skipped (line 67)."""
        text = """
File:test, World, 1950.svg!year=not_a_year
File:valid, World, Apr 15, 2000.svg!year=Apr 15, 2000
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:valid, World, Apr 15, 2000.svg"


class TestMatchLastWorldFile:
    """Tests for the match_newest_world_file function."""

    def test_find_last_file_by_year(self) -> None:
        """Test finding the file with the latest year."""
        text = """
        File:youth mortality rate, World, 1950.svg!year=1950
        File:youth mortality rate, World, 1951.svg!year=1951
        File:youth mortality rate, World, 1952.svg!year=1952
        File:youth mortality rate, World, 1953.svg!year=1953
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:youth mortality rate, World, 1953.svg"

    def test_single_file(self) -> None:
        """Test with a single file entry."""
        text = "File:test.svg!year=2020"
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test.svg"

    def test_unordered_years(self) -> None:
        """Test finding last file when years are not in order."""
        text = """
        File:test, World, 1953.svg!year=1953
        File:test, World, 1950.svg!year=1950
        File:test, World, 1952.svg!year=1952
        File:test, World, 1951.svg!year=1951
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test, World, 1953.svg"

    def test_underscores_replaced_with_spaces(self) -> None:
        """Test that underscores in filename are replaced with spaces."""
        text = "File:test_file_name, World, 2020.svg!year=2020"
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test file name, World, 2020.svg"

    def test_invalid_line_format_ignored(self) -> None:
        """Test that lines without proper format are ignored."""
        text = """
        Invalid line without year
        File:test.svg!year=2020
        Another invalid line
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test.svg"

    def test_invalid_year_format_ignored(self) -> None:
        """Test that lines with invalid year format are ignored."""
        text = """
        File:test.svg!year=invalid
        File:test2.svg!year=2020
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test2.svg"

    def test_invalid_filename_format_ignored(self) -> None:
        """Test that lines with invalid filename format are ignored."""
        text = """
        NotAFile!year=2020
        File:test.svg!year=2020
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test.svg"

    def test_empty_text(self) -> None:
        """Test with empty text."""
        result = SlidersGalleryReader.match_newest_world_file("")
        assert result == ""

    def test_no_valid_files(self) -> None:
        """Test when no valid file entries exist."""
        text = """
        Invalid line 1
        Invalid line 2
        """
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == ""

    def test_whitespace_stripped(self) -> None:
        """Test that whitespace is stripped from filenames."""
        text = "  File:test.svg!year=2020  "
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:test.svg"

    def test_complex_filename(self) -> None:
        """Test with complex filename containing special characters."""
        text = "File:health-expenditure(test), World, 2020.svg!year=2020"
        result = SlidersGalleryReader.match_newest_world_file(text)
        assert result == "File:health-expenditure(test), World, 2020.svg"


class TestFindLastWorldFileFromOwidslidersrcs:
    """Tests for the find_newest_world_file function."""

    def test_extract_from_gallery_world(self) -> None:
        """Test extracting last file from gallery-World argument."""
        text = """
        ==Data==
        {{owidslidersrcs|id=gallery|widths=240|heights=240
        |gallery-World=
        File:youth mortality rate, World, 1950.svg!year=1950
        File:youth mortality rate, World, 1951.svg!year=1951
        File:youth mortality rate, World, 1952.svg!year=1952
        File:youth mortality rate, World, 1953.svg!year=1953
        }}
        """
        result = SlidersGalleryReader.find_newest_world_file(text)
        assert result == "File:youth mortality rate, World, 1953.svg"

    def test_no_owidslidersrcs_template(self) -> None:
        """Test when no {{owidslidersrcs}} template exists."""
        text = "Some text without the template"
        result = SlidersGalleryReader.find_newest_world_file(text)
        assert result is None

    def test_no_gallery_world_argument(self) -> None:
        """Test when gallery-World argument is missing."""
        text = """
        {{owidslidersrcs|id=gallery
        |gallery-AllCountries=
        File:test.svg!country=XX
        }}
        """
        result = SlidersGalleryReader.find_newest_world_file(text)
        assert result is None

    def test_empty_gallery_world(self) -> None:
        """Test when gallery-World is empty."""
        text = """
        {{owidslidersrcs|gallery-World=
        }}
        """
        result = SlidersGalleryReader.find_newest_world_file(text)
        assert result is None

    def test_case_insensitive_template_name(self) -> None:
        """Test that template name matching is case-insensitive."""
        text = """
        {{OWIDSLIDERSRCS|gallery-World=
        File:test, World, 2020.svg!year=2020
        }}
        """
        result = SlidersGalleryReader.find_newest_world_file(text)
        assert result == "File:test, World, 2020.svg"

    def test_empty_text(self) -> None:
        """Test with empty text."""
        result = SlidersGalleryReader.find_newest_world_file("")
        assert result is None

    def test_single_file_in_gallery(self) -> None:
        """Test with a single file in gallery-World."""
        text = """
        {{owidslidersrcs|gallery-World=
        File:single.svg!year=2020
        }}
        """
        result = SlidersGalleryReader.find_newest_world_file(text)
        assert result == "File:single.svg"
