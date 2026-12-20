"""Readable source references in free text (specs/005-readable-references).

Models write source ids into free text. For people, each id is shown as the retrieved source's
title (linked where the surface allows), or as a neutral placeholder when no source was retrieved
under that id. Stored records are never changed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Literal

from co_scientist.models.telemetry import SourceRecord

SOURCE_ID = re.compile(r"\bsrc_[0-9A-HJKMNP-TV-Z]{26}\b")
UNAVAILABLE_SOURCE = "unavailable source"

Style = Literal["markdown", "plain"]


def source_ids_in(text: str) -> list[str]:
    return SOURCE_ID.findall(text)


def _is_http(url: str) -> bool:
    return url.lower().startswith(("http://", "https://"))


def _markdown_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def markdown_url(url: str) -> str:
    # Percent-encode what would end or split a Markdown link destination.
    return (
        url.replace(" ", "%20")
        .replace("(", "%28")
        .replace(")", "%29")
        .replace("<", "%3C")
        .replace(">", "%3E")
    )


def source_text(source: SourceRecord | None, style: Style) -> str:
    """One reference: title (or URL) as a Markdown link or as `title (url)`."""
    if source is None:
        return UNAVAILABLE_SOURCE
    title = source.title.strip() or source.url
    if not _is_http(source.url):
        return title
    if style == "markdown":
        return f"[{_markdown_text(title)}]({markdown_url(source.url)})"
    return title if title == source.url else f"{title} ({source.url})"


def link_sources(text: str, sources: Mapping[str, SourceRecord], style: Style) -> str:
    """Replace every well-formed source id in `text`; leave everything else as written."""
    return SOURCE_ID.sub(lambda m: source_text(sources.get(m.group(0)), style), text)


def truncate(text: str, limit: int) -> str:
    """Cut `text` at `limit` characters, extended so that no source id is split."""
    if len(text) <= limit:
        return text
    for match in SOURCE_ID.finditer(text):
        if match.start() < limit < match.end():
            return text[: match.end()]
    return text[:limit]
