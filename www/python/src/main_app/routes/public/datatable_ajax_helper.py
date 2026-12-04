""" """

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def _to_int(raw: dict[str, Any], key: str, default: int) -> int:
    """Parse an integer query parameter safely, falling back to a default."""
    try:
        return int(raw.get(key, default))
    except (TypeError, ValueError):
        return default


def _get_str(raw: dict[str, Any], key: str, default: str = "") -> str:
    """Return a stripped, lower-cased string parameter (None-safe)."""
    return str(raw.get(key) or default).strip().lower()


def _sort_key(value: Any) -> tuple[bool, bool, Any]:
    """Build a sort key that tolerates None and mixed str/number values."""
    if value is None:
        return (True, False, 0)
    if isinstance(value, str):
        return (False, True, value.lower())
    return (False, False, value)


class DataTableAjaxHelper:
    @staticmethod
    def _row_matches_search(
        item: dict[str, Any],
        search_value: str,
        row_keys: list[str],
    ) -> bool:
        """Substring match; `search_value` must already be normalized (lower-cased)."""
        if row_keys:
            haystacks = (str(item[k]) for k in row_keys if k in item)
        else:
            haystacks = (str(item),)
        return any(search_value in h.lower() for h in haystacks)

    @classmethod
    def ajax_result(
        cls,
        raw: dict[str, Any],
        list_data: list[dict[str, Any]],
        row_keys: list[str],
        *,
        add_index: bool = False,
    ) -> dict[str, Any]:
        """
        returns a list of reports filtered by query parameters.

        &order[0][column]=6&order[0][dir]=desc&order[0][name]=updated_codes
        TODO: Add `name` to all columns in DataTable tables in html templates/js scripts.
        example:
        {
            data: null,
            title: 'New languages',
            name: 'new_codes',      # add this
            render: function (row) { return renderCodes(row.new_codes); },
        }

        """
        draw = _to_int(raw, "draw", 1)
        start = max(_to_int(raw, "start", 0), 0)
        length = _to_int(raw, "length", 100)
        search_value = _get_str(raw, "search[value]")
        order_desc = _get_str(raw, "order[0][dir]", "desc") != "asc"

        records_total = len(list_data)

        # --- early exit ---
        if not list_data:
            return {
                "draw": draw,
                "recordsTotal": records_total,
                "recordsFiltered": records_total,
                "data": {},
            }

        if add_index:
            # Copy each row so the caller's data is not mutated.
            list_data = [{**item, "index": i} for i, item in enumerate(list_data, start=1)]

        # Order name must not be lowercased, because it's a column name.
        order_name = str(raw.get("order[0][name]") or "").strip()

        # --- search/filter ---
        filtered = list_data
        if search_value:
            filtered = [i for i in list_data if cls._row_matches_search(i, search_value, row_keys)]
            logger.debug("Found %d matching %r from %d items", len(filtered), search_value, records_total)

        records_filtered = len(filtered)

        # --- order ---
        if order_name:
            filtered = sorted(
                filtered,
                key=lambda item: _sort_key(item.get(order_name)),
                reverse=order_desc,
            )

        # --- pagination (DataTables sends length=-1 for "show all") ---
        page = filtered[start:] if length < 0 else filtered[start : start + length]

        return {
            "draw": draw,
            "start": start,
            "length": length,
            "page_length": len(page),
            "recordsTotal": records_total,
            "recordsFiltered": records_filtered,
            "data": page,
        }


__all__ = [
    "DataTableAjaxHelper",
]
