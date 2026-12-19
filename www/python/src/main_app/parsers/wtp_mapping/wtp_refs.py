"""
Citation parser for WikiText reference tags
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import cached_property

import wikitextparser as wtp

logger = logging.getLogger(__name__)


@dataclass
class WtpRef:
    """Represents a citation reference"""

    tag: wtp.Tag

    @property
    def attrs(self) -> dict[str, str]:
        return self.tag.attrs

    @property
    def tag_str(self) -> str:
        return self.tag.string

    @property
    def contents(self) -> str:
        return self.tag.contents or ""

    @property
    def match_key(self) -> tuple[str, str]:
        return (self.name, self.group)

    @property
    def name(self) -> str:
        """Get citation name"""
        return self.tag.attrs.get("name", "").strip()

    def is_self_closing(self) -> bool:
        return not self.tag.contents or not self.tag.contents.strip()

    @property
    def group(self) -> str:
        return (self.tag.get_attr("group") or "").strip()

    @property
    def span(self) -> tuple[int, int]:
        return self.tag.span

    def to_short(self) -> str:
        """Build a self-closing tag that keeps all original attributes."""
        if self.is_self_closing() and self.tag_str.rstrip().endswith("/>"):
            return self.tag_str

        clone = wtp.Tag(self.tag_str)
        clone.contents = ""
        return clone.string.replace("></ref>", " />")

    @classmethod
    def load(cls, ref: wtp.Tag) -> WtpRef:
        return cls(tag=ref)

    @staticmethod
    def is_same_content(a: WtpRef, b: WtpRef) -> bool:
        """Return True if two refs carry the same citation (group and contents)."""
        return a.group == b.group and a.contents.strip() == b.contents.strip()

    def with_name(self, name: str) -> WtpRef:
        """Return a copy of this ref carrying a different name."""
        clone = wtp.Tag(self.tag_str)
        clone.set_attr("name", name)
        return WtpRef(tag=clone)


@dataclass
class WtpRefs:
    """Parser for extracting reference tags and citations from WikiText."""

    parsed: wtp.WikiText

    @classmethod
    def load(
        cls,
        text: str = "",
        parsed: wtp.WikiText | None = None,
    ) -> WtpRefs:
        return cls(parsed=parsed or wtp.parse(text))

    # ---------- helpers ----------

    @cached_property
    def all_refs(self) -> list[WtpRef]:
        """Extract all citation reference tags from text"""
        return [WtpRef.load(t) for t in self.parsed.get_tags("ref")]

    @property
    def full_refs(self) -> list[WtpRef]:
        return [x for x in self.all_refs if not x.is_self_closing()]

    @property
    def full_named_refs(self) -> list[WtpRef]:
        return [x for x in self.full_refs if x.name]

    @property
    def short_refs(self) -> list[WtpRef]:
        return [x for x in self.all_refs if x.is_self_closing()]

    @staticmethod
    def list_wtpref_to_dict(data: list[WtpRef]) -> dict[tuple[str, str], WtpRef]:
        # use match_key to match name and group, (self.name, self.group)
        return {x.match_key: x for x in data}

    @staticmethod
    def remove_duplicate(text: str) -> str:
        """
        Remove duplicate references by converting them to self-closing tags

        First occurrence keeps full content, subsequent references become <ref name="..."/>

        Args:
            text: Text containing citations

        Returns:
            Text with duplicate references converted to self-closing tags
        """
        ref_obj = WtpRefs.load(text)

        seen: set[tuple[str, str]] = set()
        edits: list[tuple[tuple[int, int], str]] = []

        # Walk refs in document order so the first occurrence is the one kept
        for r in sorted(ref_obj.all_refs, key=lambda x: x.span[0]):
            if not r.name or r.is_self_closing():
                continue

            if r.match_key not in seen:
                seen.add(r.match_key)
                continue

            edits.append((r.span, r.to_short()))

        # Apply from the end so earlier spans stay valid
        for (start, end), short in reversed(edits):
            text = text[:start] + short + text[end:]

        logger.info("Replaced %d duplicate refs with short refs", len(edits))
        return text

    @staticmethod
    def expand_short_refs(text: str) -> str:
        """Expand short references using full definitions within the same text.

        Args:
            text: The page text containing short references and their definitions.

        Returns:
            The text with short references expanded to their full definitions.
        """
        loader = WtpRefs.load(text)
        short_refs = loader.short_refs

        if not short_refs:
            return text

        full_refs = WtpRefs.list_wtpref_to_dict(loader.full_named_refs)

        logger.debug("short_refs: %d", len(short_refs))

        for cite in short_refs:
            match_key = cite.match_key
            short_tag = cite.tag_str

            if not match_key or not short_tag:
                continue

            expanded_ref = full_refs.get(match_key)

            if not expanded_ref:
                continue

            logger.debug(
                "name=(%s), short_tag=(%s), full_ref=(%s)",
                match_key,
                short_tag,
                expanded_ref.tag_str,
            )

            text = text.replace(short_tag, expanded_ref.tag_str)

        return text


__all__ = [
    "WtpRef",
    "WtpRefs",
]
