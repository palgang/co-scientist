# Contract: run sources endpoint and reference rendering

## API addition (extends [003 contracts/api.md](../../003-gcp-team-workers/contracts/api.md))

| Method and path | Who | Result |
|---|---|---|
| `GET /api/runs/{id}/sources` | any member | `[{id, title, url}]`: every source retrieved during the run, oldest first; `[]` before planning; `404` for an unknown or deleted run |

Read only. Same identity check and error shape as every other route.

## Rendering rules (all human-readable surfaces)

- A source id is `src_` followed by 26 characters of `0-9A-HJKMNP-TV-Z` on word boundaries.
- Known id: text is the source title, or its URL when the title is empty.
  - Web UI: a link (`rel="noopener noreferrer"`, new tab) when the URL is http or https, else the
    text alone. Inside text that is already a link (a hypothesis name), the text alone.
  - Markdown export: `[title](url)` with `[` and `]` in the title escaped.
  - `hypotheses show`: `title (url)`.
- Unknown id: `unavailable source`, never a link.
- Everything else in the text is unchanged.
- Research direction name: the cluster label with surrounding blanks removed, or
  `Unlabelled direction N`, N being the 1-based position in the tournament's `clusters` list.
