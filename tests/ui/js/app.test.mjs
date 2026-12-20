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

test('a failed poll keeps the view and polls again; only an expired session replaces it', () => {
  const failure = new ApiError(503, 'unavailable', 'Service unavailable');
  assert.equal(r.onLoadError(failure, true), 'keep');
  assert.equal(r.onLoadError(new TypeError('Failed to fetch'), true), 'keep');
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
