// The page logic app.js relies on: routing, what an error does to the view, and the
// guard against sending a form twice (specs/004 contracts/ui.md).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as r from '../../../src/co_scientist/hosted/ui/render.js';
import { ApiError, SessionExpired } from '../../../src/co_scientist/hosted/ui/api.js';

test('routes from the URL hash', () => {
  assert.deepEqual(r.parseRoute(''), { view: 'runs', page: 1 });
  assert.deepEqual(r.parseRoute('#/?page=3'), { view: 'runs', page: 3 });
  assert.deepEqual(r.parseRoute('#/new'), { view: 'new' });
  assert.deepEqual(r.parseRoute('#/runs/hr_1?page=2'), { view: 'run', id: 'hr_1', page: 2 });
  assert.deepEqual(r.parseRoute('#/runs/hr_1/tournament'), { view: 'tournament', id: 'hr_1', page: 1 });
  assert.deepEqual(r.parseRoute('#/runs/hr_1/h/h%201'), { view: 'hypothesis', id: 'hr_1', hid: 'h 1' });
});

test('a malformed link does not break routing', () => {
  assert.deepEqual(r.parseRoute('#/runs/%E0%A4%A/h/x'), { view: 'hypothesis', id: '%E0%A4%A', hid: 'x' });
  assert.deepEqual(r.parseRoute('#/runs/hr_1?page=abc'), { view: 'run', id: 'hr_1', page: 1 });
});

test('a failed poll keeps the view and polls again; a permanent refusal replaces it', () => {
  const failure = new ApiError(503, 'unavailable', 'Service unavailable');
  assert.equal(r.onLoadError(failure, true), 'keep');
  assert.equal(r.onLoadError(new ApiError(0, 'network', 'The service could not be reached'), true), 'keep');
  assert.equal(r.onLoadError(new SessionExpired(), true), 'replace');
  assert.equal(r.onLoadError(failure, false), 'replace');
  // Permanent refusals are shown rather than retried every few seconds.
  assert.equal(r.onLoadError(new ApiError(404, 'not_found', 'This run no longer exists'), true), 'replace');
  assert.equal(r.onLoadError(new ApiError(403, 'forbidden', 'Not on the team'), true), 'replace');
  assert.equal(r.onLoadError(new ApiError(429, 'rate_limited', 'Slow down'), true), 'keep');
  assert.equal(r.onLoadError(new ApiError(408, 'timeout', 'Timed out'), true), 'keep');
});

test('a form cannot be sent again while its request runs', async () => {
  const guard = r.submitGuard();
  let release;
  let calls = 0;
  const work = () => { calls += 1; return new Promise((done) => { release = done; }); };
  const first = guard('steer', work);
  assert.equal(await guard('steer', work), false, 'the second send is ignored');
  assert.equal(calls, 1);
  release();
  assert.equal(await first, true);
  await guard('steer', async () => { calls += 1; });
  assert.equal(calls, 2, 'it can be sent again once the first finished');
});

test('a failing request frees the form for another try', async () => {
  const guard = r.submitGuard();
  await assert.rejects(guard('new-run', async () => { throw new Error('nope'); }));
  assert.equal(await guard('new-run', async () => {}), true);
});

test('a load that finished after the member moved on neither draws nor polls', () => {
  const stale = r.afterLoad({ mine: 1, current: 2, quiet: false, editing: false, poll: true });
  assert.deepEqual(stale, { show: false, poll: false });
  assert.deepEqual(r.afterLoad({ mine: 2, current: 2, quiet: false, editing: false, poll: true }), { show: true, poll: true });
  assert.deepEqual(r.afterLoad({ mine: 2, current: 2, quiet: true, editing: true, poll: true }), { show: false, poll: true });
  assert.deepEqual(r.afterLoad({ mine: 2, current: 2, quiet: false, editing: false, poll: false }), { show: true, poll: false });
});

test('a refresh skipped for an edited form keeps polling, so a finished run is still drawn', () => {
  assert.deepEqual(r.afterLoad({ mine: 2, current: 2, quiet: true, editing: true, poll: false }), { show: false, poll: true });
});

test('an error in the page itself is shown, not retried as a network failure', () => {
  assert.equal(r.onLoadError(new TypeError("Cannot read properties of undefined (reading 'map')"), true), 'replace');
  assert.equal(r.onLoadError(undefined, true), 'replace');
});

test('a permanent error during a background refresh leaves a form being edited in place', () => {
  const gone = new ApiError(404, 'not_found', 'run hr_1 was deleted');
  for (const err of [gone, new SessionExpired(), new TypeError('bug')]) {
    assert.equal(r.onLoadError(err, true, true), 'beside');
    assert.equal(r.onLoadError(err, true, false), 'replace');
    assert.equal(r.onLoadError(err, false, true), 'replace', 'a load the member asked for shows its error');
  }
  assert.equal(r.onLoadError(new ApiError(503, 'unavailable', 'x'), true, true), 'keep');
});

test('polling backs off while refreshes keep failing', () => {
  assert.deepEqual([0, 1, 2, 3, 4, 5, 6].map(r.pollDelay), [3000, 6000, 12000, 24000, 48000, 60000, 60000]);
  assert.equal(r.pollDelay(5000), 60000, 'a long outage does not overflow');
});

test('returning to the tab refreshes a run view unless the run is over', () => {
  const run = { view: 'run', id: 'hr_1', page: 1 };
  for (const state of ['queued', 'running', 'between_segments', 'paused', 'stopped']) {
    assert.equal(r.refreshOnReturn(run, { state }), true, state);
  }
  for (const state of ['completed', 'refused', 'failed', 'deleted']) {
    assert.equal(r.refreshOnReturn(run, { state }), false, state);
  }
  assert.equal(r.refreshOnReturn(run, null), true, 'nothing shown yet, or an error: try again');
  assert.equal(r.refreshOnReturn({ view: 'hypothesis', id: 'hr_1', hid: 'h' }, { state: 'running' }), false);
  assert.equal(r.refreshOnReturn({ view: 'runs', page: 1 }, null), false);
});

test('the outcome of a request belongs to the view it was sent from', () => {
  const at = r.parseRoute('#/runs/hr_1');
  assert.equal(r.sameView(at, r.parseRoute('#/runs/hr_1')), true);
  for (const hash of ['#/runs/hr_1/tournament', '#/runs/hr_1/h/h1', '#/runs/hr_1?page=2', '#/runs/hr_2', '#/']) {
    assert.equal(r.sameView(at, r.parseRoute(hash)), false, hash);
  }
});
