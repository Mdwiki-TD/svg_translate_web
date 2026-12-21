"""
Citation parser for WikiText reference tags
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import cached_property
from typing import Final

import wikitextparser as wtp

logger = logging.getLogger(__name__)

# Prefix of the default names given to refs that have no name.
DEFAULT_NAME_PREFIX: Final[str] = "auto"


def apply_replacements(
    text: str,
    replacements: list[tuple[tuple[int, int], str]],
) -> str:
    """Apply (start, end, new) spans from the end so earlier indices stay valid."""
    # Sort by span descending so earlier indices remain valid during edits.
    # for (start, end), short in sorted(replacements, reverse=True):
    # for (start, end), short in reversed(replacements):
    for (start, end), short in sorted(replacements, key=lambda item: item[0], reverse=True):
        text = text[:start] + short + text[end:]

    return text


@dataclass
class WtpRef:
    """Represents a citation reference"""

    tag: wtp.Tag

    @classmethod
    def load(cls, ref: wtp.Tag) -> WtpRef:
        return cls(tag=ref)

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
class WtpRefsHelper:
    @staticmethod
    def fix_empty_refs(text: str) -> str:
        """
        Convert named refs with no content into self-closing tags.

        ``<ref name='foo'></ref>`` (or with only whitespace inside) becomes
        ``<ref name='foo' />``. Attributes are kept exactly as written, refs that
        are already self-closing are left alone, and empty refs without a name are
        not touched because a self-closing tag without a name is meaningless.

        Args:
            text: Text containing citations

        Returns:
            Text with empty named refs converted to self-closing tags
        """
        edits: list[tuple[tuple[int, int], str]] = []

        for r in WtpRefs.load(text).all_refs:
            if not r.name or not r.is_self_closing():
                continue

            # Already a proper self-closing tag, nothing to fix
            if r.tag_str.rstrip().endswith("/>"):
                continue

            edits.append((r.span, r.to_short()))

        # Apply from the end so earlier spans stay valid
        text = apply_replacements(text, edits)

        logger.info("Fixed %d empty refs", len(edits))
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

    @staticmethod
    def remove_duplicate(text: str) -> str:
        """
        Keep one full ref per (name, group, contents); shorten identical repeats.

        A repeat of a name with different contents is renamed and kept full.

        Remove duplicate references by converting them to self-closing tags

        First occurrence keeps full content, subsequent references become <ref name="..."/>
        """
        refs = WtpRefs.load(text)

        claimed: set[tuple[str, str]] = set()  # (name, group) already defined in full
        replacements: list[tuple[tuple[int, int], str]] = []

        # Walk refs in document order so the first occurrence is the one kept
        for ref in sorted(refs.full_named_refs, key=lambda r: r.span[0]):
            if ref.match_key not in claimed:
                claimed.add(ref.match_key)
                continue

            replacements.append((ref.span, ref.to_short()))

        # Apply from the end so earlier spans stay valid
        text = apply_replacements(text, replacements)

        logger.info("Replaced %d duplicate refs with short refs", len(replacements))
        return text

    @staticmethod
    def add_names_to_unnamed_refs(text: str) -> str:
        """
        Give a default name ("auto1", "auto2", ...) to every full <ref> without one.

        The names are written into the text itself, so they become permanent:
        extraction and restoration no longer need to treat unnamed refs specially.
        Default names never collide with a name already used in the text.

        Args:
            text: The raw WikiText content.

        Returns:
            The text where every full ref has a name attribute.
        """
        refs = WtpRefs.load(text)

        replacements: list[tuple[tuple[int, int], str]] = []

        # Full refs only, in document order.
        for ref in sorted(refs.full_refs, key=lambda r: r.span[0]):
            if ref.name:
                continue

            clone = wtp.Tag(ref.tag_str)
            clone.set_attr("name", refs.next_name())

            replacements.append((ref.span, clone.string))

        # Apply from the end so earlier indices stay valid.
        result = apply_replacements(text, replacements)

        return result


@dataclass
class WtpRefs(WtpRefsHelper):
    """Parser for extracting reference tags and citations from WikiText."""

    parsed: wtp.WikiText
    used_names: set[str] = field(default_factory=set)
    _counter: int = 0

    @classmethod
    def load(
        cls,
        text: str = "",
        parsed: wtp.WikiText | None = None,
    ) -> WtpRefs:
        result = cls(
            parsed=parsed or wtp.parse(text),
        )
        result.used_names = {r.name for r in result.all_refs if r.name}
        return result

    # ---------- helpers ----------

    def next_name(self) -> str:
        while True:
            self._counter += 1
            candidate = f"{DEFAULT_NAME_PREFIX}{self._counter}"
            if candidate not in self.used_names:
                self.used_names.add(candidate)
                return candidate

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


__all__ = [
    "WtpRef",
    "WtpRefs",
]
