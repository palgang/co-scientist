# Research and Architecture Decision Record: Web UI

Decisions for [plan.md](./plan.md).

## R1. Where the UI is served (FR-C03, FR-C07)

**Decision**: the API service (workstream B) serves the UI's static files at `/`, next to `/api`.

| Option | Idle cost | Sign-in | Verdict |
|---|---|---|---|
| **Static files from the existing Cloud Run service** | 0: same min-0 service | the same IAP and identity check as the API | **Chosen** |
| Cloud Storage static website | ~0 | none: a bucket cannot sit behind IAP without a load balancer | Rejected: the UI must be behind sign-in (FR-C03) |
| Firebase Hosting | 0 | its own auth, a second sign-in system | Rejected: duplicates access control |
| External HTTPS load balancer with a backend bucket and IAP | ~18 USD/month forwarding rule | IAP | Rejected: most of the monthly ceiling |

A load balancer's fixed fee is therefore not needed. The service already scales to zero; serving a few
small static files adds no compute while idle (SC-C05).

## R2. Front-end technology

**Decision**: plain HTML, CSS and JavaScript modules shipped in the Python package
(`src/co_scientist/hosted/ui/`), with no build step and no npm dependencies.

Alternatives: React or Svelte with a bundler (Vite). They help large UIs but add a second toolchain,
a lock file, a build step in CI and the image, and dependency maintenance. The UI is a handful of
views over a JSON API used by about ten people (Principle VII). If it grows, moving to a framework
is contained: the views are already split from the API client.

Rendering is done by functions that turn API records into DOM nodes; all text from records is
inserted as text, never as HTML, so a hypothesis or review cannot inject markup.

## R3. Live progress (FR-C06)

**Decision**: poll `GET /api/runs/{id}` every 3 seconds while a run is active and the tab is
visible; stop when it is completed, refused, failed or stopped. The API reads snapshots that a
worker writes every 30 seconds (configurable), so the UI is never the bottleneck. Server-sent
events would need a long-lived request, which keeps a Cloud Run instance busy and billed; polling
lets the instance idle between requests.

## R4. Sign-in, expiry and cold starts

IAP signs members in before any request reaches the service. When the IAP session expires, API
requests fail (IAP answers with a redirect or 401); the UI then shows "Your session expired" with a
link that reloads the current view, which goes through sign-in and returns to the same URL (views
are addressed by the URL hash). A slow first response after idle shows a loading state; only an
error response is shown as an error.

## R5. Tests (FR-C09)

- Rendering and client logic are pure functions over API records, tested with Node's built-in
  test runner (`node --test`, no packages), driven from pytest so CI runs them in the existing job.
  GitHub's Ubuntu runners include Node; the pytest wrapper fails in CI if Node is missing and skips
  locally.
- The Python side (static files served behind the identity check, cache headers) uses FastAPI's
  `TestClient`.
- An end-to-end check in a real browser (Playwright, against the API with fake data) is a manual
  verification script, not part of CI, so CI needs no browser.

## R6. Accessibility (FR-C08)

Semantic HTML (forms with labels, buttons, tables with headers), visible focus, hash-based
navigation that works with the keyboard, status changes announced through an `aria-live` region,
and colours with at least 4.5:1 contrast. Charts (rating history) have a table equivalent.
