"""Helpers for building prompts that wrap untrusted text in delimiter tags."""

from __future__ import annotations

import re


def escape_tags(text: str, *tags: str) -> str:
    """Neutralise our own delimiter tags inside untrusted text.

    Only `<tag`, `</tag`, `< /tag`, `</ tag` (any case, any whitespace) for the given
    tag names are touched: the `<` becomes `&lt;`. Other `<` characters (p<0.05)
    are left alone so quoted text stays verbatim.
    """
    if not tags:
        return text
    names = "|".join(re.escape(t) for t in tags)
    return re.sub(rf"(?i)<(\s*/?\s*(?:{names})\b)", r"&lt;\1", text)
