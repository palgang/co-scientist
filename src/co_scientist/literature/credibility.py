"""What kind of work a source is, from its address or DOI (specs/007 research.md R3, R5).

The lists are short and conservative: a label is a guide for the scientist, not a guarantee.
"""

from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

from co_scientist.models.telemetry import DoiCheck, SourceKind, SourceRecord

PREPRINT_HOSTS = (
    "arxiv.org",
    "biorxiv.org",
    "medrxiv.org",
    "chemrxiv.org",
    "ssrn.com",
    "preprints.org",
    "researchsquare.com",
    "osf.io",
)
PUBLISHER_HOSTS = (
    "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "europepmc.org",
    "nature.com",
    "science.org",
    "cell.com",
    "sciencedirect.com",
    "link.springer.com",
    "onlinelibrary.wiley.com",
    "pnas.org",
    "academic.oup.com",
    "journals.plos.org",
    "frontiersin.org",
    "mdpi.com",
    "nejm.org",
    "thelancet.com",
    "jamanetwork.com",
    "bmj.com",
    "pubs.acs.org",
    "pubs.rsc.org",
    "tandfonline.com",
    "journals.sagepub.com",
    "ieeexplore.ieee.org",
    "dl.acm.org",
    "elifesciences.org",
    "embopress.org",
)
DOI_HOSTS = ("doi.org", "dx.doi.org")
# bioRxiv/medRxiv, arXiv, Research Square, ChemRxiv, Preprints.org, OSF, SSRN.
PREPRINT_DOI_PREFIXES = (
    "10.1101/",
    "10.48550/",
    "10.21203/",
    "10.26434/",
    "10.20944/",
    "10.31219/",
    "10.31234/",
    "10.2139/",
)
CROSSREF_KINDS = {
    "journal-article": SourceKind.PEER_REVIEWED,
    "proceedings-article": SourceKind.PEER_REVIEWED,
    "book-chapter": SourceKind.PEER_REVIEWED,
    "posted-content": SourceKind.PREPRINT,
}
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_WORD = re.compile(r"[a-z0-9]+")
TITLE_MATCH = 0.8


def _host_in(host: str, hosts: tuple[str, ...]) -> bool:
    return any(host == h or host.endswith("." + h) for h in hosts)


def normalize_doi(value: str | None) -> str | None:
    """A bare, lower-case DOI, or None when `value` is not one."""
    if not value:
        return None
    text = value.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi:"):
        if text.lower().startswith(prefix):
            text = text[len(prefix) :]
            break
    text = text.lower()
    return text if _DOI.match(text) else None


def doi_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    if not _host_in(parsed.netloc.lower(), DOI_HOSTS):
        return None
    return normalize_doi(unquote(parsed.path.lstrip("/")))


def classify_url(url: str) -> SourceKind:
    """The type of a source found by address only (web search hits, research.md R3)."""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme == "file":
        return SourceKind.LOCAL
    if scheme not in ("http", "https"):
        return SourceKind.UNKNOWN
    host = parsed.netloc.lower().split(":")[0]
    if _host_in(host, DOI_HOSTS):
        doi = doi_from_url(url)
        if doi and doi.startswith(PREPRINT_DOI_PREFIXES):
            return SourceKind.PREPRINT
        return SourceKind.UNKNOWN  # a DOI alone does not say the work was peer-reviewed
    if _host_in(host, PREPRINT_HOSTS):
        return SourceKind.PREPRINT
    if _host_in(host, PUBLISHER_HOSTS):
        return SourceKind.PEER_REVIEWED
    return SourceKind.WEB


def crossref_kind(work_type: str) -> SourceKind | None:
    return CROSSREF_KINDS.get(work_type)


def title_matches(registered: str, stored: str) -> bool:
    """True when nearly all words of the registered title appear in the stored one.

    Stored titles may carry a "(journal, year)" or "(arXiv)" suffix, so this is containment,
    not equality.
    """
    wanted = _WORD.findall(registered.lower())
    have = set(_WORD.findall(stored.lower()))
    if not wanted or not have:
        return False
    return sum(w in have for w in wanted) / len(wanted) >= TITLE_MATCH


KIND_LABELS = {
    SourceKind.PEER_REVIEWED: "peer-reviewed",
    SourceKind.PREPRINT: "preprint",
    SourceKind.WEB: "web page",
    SourceKind.LOCAL: "local document",
    SourceKind.UNKNOWN: "type unknown",
}
DOI_CHECK_LABELS = {
    DoiCheck.VERIFIED: "DOI verified",
    DoiCheck.MISMATCH: "DOI title mismatch",
    DoiCheck.NOT_FOUND: "DOI not found",
}


def type_label(record: SourceRecord) -> str:
    """`peer-reviewed`, `preprint; RETRACTED`, ... as shown to models (FR-014)."""
    label = KIND_LABELS[record.kind]
    return f"{label}; RETRACTED" if record.retracted else label


def source_facts(record: SourceRecord) -> str:
    """Type, retraction and DOI check, as shown to people (contracts/display.md)."""
    check = DOI_CHECK_LABELS.get(record.doi_check)
    return f"{type_label(record)}; {check}" if check else type_label(record)
