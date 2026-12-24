"""arXiv responses are untrusted XML: parsed with defusedxml, never by expanding entities."""

from __future__ import annotations

import httpx
import pytest

from co_scientist.literature.scholarly_api import ARXIV, ScholarlyApiSource
from co_scientist.providers.base import ProviderError

ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2401.00001v1</id>
    <title>  A   hypothesis
      engine </title>
    <summary> Short abstract. </summary>
  </entry>
</feed>
"""

# An internal entity: harmless in size, but any entity declaration in a response is refused.
ENTITY = """<?xml version="1.0"?>
<!DOCTYPE feed [<!ENTITY x "expanded">]>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><id>http://arxiv.org/abs/1</id><title>&x;</title><summary>s</summary></entry>
</feed>
"""

# An external entity that names a local file.
EXTERNAL = """<?xml version="1.0"?>
<!DOCTYPE feed [<!ENTITY x SYSTEM "file:///etc/hostname">]>
<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>&x;</id></entry></feed>
"""


def _source(arxiv_body: str, pmc_ok: bool = True) -> ScholarlyApiSource:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(ARXIV):
            return httpx.Response(200, text=arxiv_body)
        if not pmc_ok:
            return httpx.Response(503)
        return httpx.Response(
            200, json={"resultList": {"result": [{"doi": "10.1234/x", "title": "Paper"}]}}
        )

    return ScholarlyApiSource(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_arxiv_atom_feed_is_parsed() -> None:
    hits = await _source(ATOM).search("hypothesis", 2)
    assert [(h.url, h.title, h.excerpt) for h in hits][1:] == [
        ("http://arxiv.org/abs/2401.00001v1", "A hypothesis engine (arXiv)", "Short abstract.")
    ]


@pytest.mark.parametrize("body", [ENTITY, EXTERNAL], ids=["internal-entity", "external-entity"])
async def test_arxiv_response_with_entities_is_refused(body: str) -> None:
    with pytest.raises(ProviderError, match="literature search failed"):
        await _source(body, pmc_ok=False).search("hypothesis", 2)


async def test_refused_arxiv_response_leaves_other_sources_usable() -> None:
    hits = await _source(ENTITY).search("hypothesis", 2)
    assert [h.url for h in hits] == ["https://doi.org/10.1234/x"]
