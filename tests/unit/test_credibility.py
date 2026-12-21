"""Source type classification and title matching (specs/007 research.md R3, R5)."""

from __future__ import annotations

import pytest

from co_scientist.literature.credibility import (
    classify_url,
    crossref_kind,
    doi_from_url,
    normalize_doi,
    title_matches,
)
from co_scientist.models.telemetry import SourceKind


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("https://arxiv.org/abs/2401.00001", SourceKind.PREPRINT),
        ("https://www.biorxiv.org/content/10.1101/2024.01.01.123v1", SourceKind.PREPRINT),
        ("https://www.medrxiv.org/content/x", SourceKind.PREPRINT),
        ("https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1", SourceKind.PREPRINT),
        ("https://www.nature.com/articles/s41586-020-1", SourceKind.PEER_REVIEWED),
        ("https://pubmed.ncbi.nlm.nih.gov/12345/", SourceKind.PEER_REVIEWED),
        ("https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1/", SourceKind.PEER_REVIEWED),
        ("https://europepmc.org/article/MED/1", SourceKind.PEER_REVIEWED),
        ("https://onlinelibrary.wiley.com/doi/10.1002/x", SourceKind.PEER_REVIEWED),
        ("https://doi.org/10.1101/2024.01.01.123", SourceKind.PREPRINT),
        ("https://doi.org/10.48550/arXiv.2401.00001", SourceKind.PREPRINT),
        ("https://doi.org/10.1038/nature123", SourceKind.UNKNOWN),
        ("https://dx.doi.org/10.5281/zenodo.1", SourceKind.UNKNOWN),
        ("https://someblog.example.com/post", SourceKind.WEB),
        ("http://notnature.com/articles/x", SourceKind.WEB),
        ("file:///data/papers/a.pdf#chunk=0", SourceKind.LOCAL),
        ("ftp://example.org/x", SourceKind.UNKNOWN),
    ],
)
def test_classify_url(url: str, kind: SourceKind) -> None:
    assert classify_url(url) == kind


@pytest.mark.parametrize(
    ("url", "doi"),
    [
        ("https://doi.org/10.1038/Nature123", "10.1038/nature123"),
        ("https://dx.doi.org/10.1234/a%2Fb", "10.1234/a/b"),
        ("https://www.nature.com/articles/x", None),
        ("https://doi.org/not-a-doi", None),
    ],
)
def test_doi_from_url(url: str, doi: str | None) -> None:
    assert doi_from_url(url) == doi


def test_normalize_doi() -> None:
    assert normalize_doi(" https://doi.org/10.1234/ABC ") == "10.1234/abc"
    assert normalize_doi("doi:10.1234/x") == "10.1234/x"
    assert normalize_doi("nonsense") is None
    assert normalize_doi(None) is None


@pytest.mark.parametrize(
    ("work_type", "kind"),
    [
        ("journal-article", SourceKind.PEER_REVIEWED),
        ("proceedings-article", SourceKind.PEER_REVIEWED),
        ("book-chapter", SourceKind.PEER_REVIEWED),
        ("posted-content", SourceKind.PREPRINT),
        ("dataset", None),
        ("", None),
    ],
)
def test_crossref_kind(work_type: str, kind: SourceKind | None) -> None:
    assert crossref_kind(work_type) == kind


@pytest.mark.parametrize(
    ("registered", "stored", "match"),
    [
        ("Gut microbes and mood", "Gut microbes and mood (Nature, 2020)", True),
        ("Gut Microbes & Mood!", "gut microbes and mood", True),
        ("A hypothesis engine", "A hypothesis engine (arXiv)", True),
        ("Gut microbes and mood", "Soil bacteria in winter", False),
        ("", "anything", False),
        ("Gut microbes and mood", "", False),
    ],
)
def test_title_matches(registered: str, stored: str, match: bool) -> None:
    assert title_matches(registered, stored) is match
