"""Readable references in free text (specs/005-readable-references).

Models write source and hypothesis ids into free text. For people, a source id is shown as the
retrieved source's title (linked where the surface allows) and a hypothesis id as the hypothesis's
name; an id that names nothing the reader may see becomes a neutral placeholder. Stored records are
never changed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Literal

from co_scientist.models.hypothesis import Hypothesis
from co_scientist.models.telemetry import SourceRecord

SOURCE_ID = re.compile(r"\bsrc_[0-9A-HJKMNP-TV-Z]{26}\b")
HYPOTHESIS_ID = re.compile(r"\bhyp_[0-9A-HJKMNP-TV-Z]{26}\b")
REFERENCE_ID = re.compile(f"{SOURCE_ID.pattern}|{HYPOTHESIS_ID.pattern}")
UNAVAILABLE_SOURCE = "unavailable source"
UNAVAILABLE_HYPOTHESIS = "unavailable hypothesis"
NAME_LENGTH = 80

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


def hypothesis_names(
    hypotheses: Iterable[Hypothesis], sources: Mapping[str, SourceRecord]
) -> dict[str, str]:
    """The name each hypothesis goes by when text mentions it: free of ids and links.

    Pass only hypotheses the reader may see (FR-021).
    """

    def source_name(match: re.Match[str]) -> str:
        source = sources.get(match.group(0))
        return (source.title.strip() or source.url) if source else UNAVAILABLE_SOURCE

    def name(h: Hypothesis) -> str:
        # A name inside a name is not spelled out, so names never nest.
        text = HYPOTHESIS_ID.sub("another hypothesis", h.title.strip() or h.summary)
        text = SOURCE_ID.sub(source_name, text)
        if h.title.strip() or len(text) <= NAME_LENGTH:
            return text
        return text[:NAME_LENGTH] + "…"

    return {h.id: name(h) for h in hypotheses}


def link_references(
    text: str,
    sources: Mapping[str, SourceRecord],
    names: Mapping[str, str],
    style: Style,
) -> str:
    """Replace every well-formed source and hypothesis id in `text`; leave the rest as written.

    `names` comes from `hypothesis_names`.
    """

    def shown(match: re.Match[str]) -> str:
        ref = match.group(0)
        if SOURCE_ID.fullmatch(ref):
            return source_text(sources.get(ref), style)
        if ref not in names:
            return UNAVAILABLE_HYPOTHESIS
        return f'"{_markdown_text(names[ref]) if style == "markdown" else names[ref]}"'

    return REFERENCE_ID.sub(shown, text)


def truncate(text: str, limit: int) -> str:
    """Cut `text` at `limit` characters, extended so that no source or hypothesis id is split."""
    if len(text) <= limit:
        return text
    for match in REFERENCE_ID.finditer(text):
        if match.start() < limit < match.end():
            return text[: match.end()]
    return text[:limit]
