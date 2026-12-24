# Research: Credible Literature Sources

## R1. How the web search fallback reaches the model at run time

- **Decision**: The literature kit wraps the client-side `literature_search` executor. When a search
  raises or returns no hits and the plan has `web_fallback`, it appends the built-in web search
  tool specs to the step's tool list once, records a note, and tells the model that web search is
  now available. `run_tool_loop` already reads `tools` each round; `AgentLLM.structured` passes a
  list through instead of copying it. In retrieve-then-generate mode the kit checks the one search
  it makes and offers the built-in tools for the single call.
- **Rationale**: The fallback follows each search's actual outcome, which the issue asks for, with
  no extra probe request and no change to provider adapters.
- **Alternatives**: Probe the scholarly source before the model call (an extra request per step,
  and later empty searches in the step would not fall back); always offer both tools and ask the
  model to prefer scholarly search (not enforceable).

## R2. Default fallback per source

- **Decision**: `fallback` is optional. Unset, it resolves to `builtin` for `scholarly_api`,
  `scholarly_api` for `builtin`, `none` for `local_corpus` and `none`. `builtin` as both source and
  fallback is refused, as today.
- **Rationale**: Keeps explicit `source = "builtin"` configurations and the air-gapped example
  exactly as they behave today (the fallback of a local corpus was never used).

## R3. Source type classification

- **Decision**: Types are `peer_reviewed`, `preprint`, `web`, `local`, `unknown`.
  - Europe PMC: `source == "PPR"` is a preprint, other records peer-reviewed; `pubTypeList` containing
    "Retracted Publication" sets the retracted flag.
  - arXiv: preprint.
  - OpenAlex: work `type` `preprint` (or `posted-content`) is a preprint; otherwise the primary
    location's source type `journal` or `conference` is peer-reviewed, `repository` a preprint, any
    other unknown. `is_retracted` sets the flag.
  - Web hits: a fixed host list. Preprint servers (arxiv.org, biorxiv.org, medrxiv.org,
    chemrxiv.org, ssrn.com, preprints.org, researchsquare.com, osf.io) are preprints; scholarly
    publishers and indexes (pubmed and PMC, europepmc.org, nature.com, science.org, cell.com,
    sciencedirect.com, link.springer.com, onlinelibrary.wiley.com, pnas.org, academic.oup.com,
    journals.plos.org, frontiersin.org, mdpi.com, nejm.org, thelancet.com, jamanetwork.com,
    bmj.com, pubs.acs.org, pubs.rsc.org, tandfonline.com, journals.sagepub.com,
    ieeexplore.ieee.org, dl.acm.org, elifesciences.org, embopress.org) are peer-reviewed;
    `doi.org` addresses with a preprint prefix (10.1101, 10.48550, 10.21203, 10.26434, 10.20944,
    10.31219, 10.31234, 10.2139) are preprints, other DOI addresses `unknown` until Crossref says;
    any other http(s) address is `web`. Subdomains match their parent host.
  - Crossref record types `journal-article`, `proceedings-article`, `book-chapter` are
    peer-reviewed and `posted-content` a preprint, applied only to sources typed web or unknown.
- **Rationale**: Uses the metadata each service publishes; the host list is short, conservative
  and testable. A DOI alone does not say the work was peer-reviewed (datasets and preprints have
  DOIs), so Crossref decides.

## R4. OpenAlex access

- **Decision**: `GET https://api.openalex.org/works?search=<q>&per-page=<n>&select=...`. An API key,
  when the environment variable named by `openalex_api_key_env` (default `OPENALEX_API_KEY`) is
  set, goes in the `api_key` query parameter. Abstracts are rebuilt from `abstract_inverted_index`.
  A 429 or other error counts as that service failing.
- **Rationale**: OpenAlex announced in January 2026 that heavier use needs a free API key and that
  the email-based polite pool ends; casual use without a key still works with a small daily
  allowance. Making the key optional keeps the default runnable while letting teams lift the limit.
- **Unverified**: the field names (`type`, `primary_location.source.type`, `is_retracted`,
  `abstract_inverted_index`) follow the published work object; the OpenAlex documentation host was
  not reachable from the development environment, so a live check is listed as outstanding.

## R5. Crossref checks

- **Decision**: `GET https://api.crossref.org/works/<doi>` with an optional `mailto` parameter from
  `contact_email`. 200: compare titles; 404: not found; anything else, a timeout or a network error:
  not checked. Title match: at least 80% of the Crossref title's words (lower case, letters and
  digits) appear in the stored title. One cached future per DOI per run, so concurrent tasks share
  one request.
- **Rationale**: Single-DOI lookups are Crossref's cheapest request (10 per second, concurrency 3
  in the polite pool as of December 2025); the cache keeps a run well under that. Stored titles carry
  a "(journal, year)" or "(arXiv)" suffix, so containment is used instead of equality.

## R6. Where DOI checks run

- **Decision**: In the agents, after citations are resolved: Generation and Evolution for the new
  hypotheses' citations, Reflection for the review's citations. The verifier is created once per run
  by the supervisor (`verifier_factory`, injectable like `literature_factory`).
- **Rationale**: The supervisor's result handling is synchronous; the agents are already async and
  hold the collector whose records the supervisor persists.

## R7. Evidence strength

- **Decision**: Full and deep reviews use an output schema whose `evidence_strength` (strong,
  moderate, weak, none) is required; initial reviews keep their schema. Prompts `reflection_full@2`
  and `reflection_deep@2` ask for it and for weighing sources by type.
- **Rationale**: A required field makes SC-004 hold; the repair round already handles a model that
  omits it once.

## R8. Compatibility of stored records

- **Decision**: New fields have defaults (`unknown`, `False`, `None`, `not_checked`, `None`), so
  records from older versions validate unchanged and no migration or schema version bump is needed.
  Records written by this version carry fields an older version rejects (`extra="forbid"`); that
  is the documented incompatibility (downgrade is not supported, as for earlier record additions).
