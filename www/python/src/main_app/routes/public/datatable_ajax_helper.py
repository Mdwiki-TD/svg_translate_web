""" """

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


class DataTableAjaxHelper:

    @staticmethod
    def _row_matches_search(
        item: dict[str, Any],
        search_value: str,
        row_keys: list[str],
    ) -> bool:
        """
        Basic substring search across the fields that matter for this table.
        Extend this list if you want status/step messages searchable too.
        """
        search_value = search_value.strip().lower()

        if not row_keys:
            if search_value in str(item).lower():
                return True

        values = [str(item[k]).lower() for k in row_keys if k in item]
        if search_value in values:
            return True

        for v in values:
            if search_value in v:
                return True

        return False

    @classmethod
    def ajax_result(
        cls,
        raw: dict[str, Any],
        list_data: list[Any],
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
        records_total = len(list_data)
        if add_index:
            # add index to all list_data items.
            for i, item in enumerate(list_data, start=1):
                item["index"] = i

        # DataTables' default GET param names
        draw = int(raw.get("draw", 1))
        start = int(raw.get("start", 0))
        length = int(raw.get("length", 100))
        search_value = raw.get("search[value]", "").strip().lower()

        order_name = raw.get("order[0][name]", "").strip().lower()
        order_dir = raw.get("order[0][dir]", "desc").strip().lower()

        # --- search/filter ---
        if search_value:
            filtered = [
                item
                for item in list_data
                if cls._row_matches_search(
                    item,
                    search_value,
                    row_keys,
                )
            ]
            logger.debug("Found %r matching %r, from %r items", len(filtered), search_value, records_total)
        else:
            filtered = list_data

        records_filtered = len(filtered)

        # --- order ---
        if order_name:
            filtered = sorted(
                filtered,
                key=lambda item: item.get(order_name, ""),
                reverse=order_dir == "desc",
            )

        # --- pagination ---
        if length == -1:
            # DataTables sends length=-1 for "show all"
            page = filtered[start:]
        else:
            page = filtered[start : start + length]

        return {
            "draw": draw,
            "recordsTotal": records_total,
            "recordsFiltered": records_filtered,
            "data": page,
        }


__all__ = [
    "DataTableAjaxHelper",
]
