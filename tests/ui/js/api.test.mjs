// The API client (specs/004 T003).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createApi, ApiError, SessionExpired } from '../../../src/co_scientist/hosted/ui/api.js';

function fakeFetch(responses, seen = []) {
  return async (url, init) => {
    seen.push({ url, init });
    const r = responses.shift();
    if (r instanceof Error) throw r;
    return {
      ok: r.status >= 200 && r.status < 300,
      status: r.status,
      type: r.type ?? 'basic',
      headers: { get: (k) => (k.toLowerCase() === 'content-type' ? r.contentType ?? 'application/json' : null) },
      json: async () => r.body,
      text: async () => JSON.stringify(r.body),
    };
  };
}

test('requests carry JSON bodies and never follow redirects', async () => {
  const seen = [];
  const api = createApi(fakeFetch([{ status: 201, body: { id: 'hr_1' } }], seen));
  const meta = await api.createRun({ goal: 'g' });
  assert.equal(meta.id, 'hr_1');
  assert.equal(seen[0].url, '/api/runs');
  assert.equal(seen[0].init.method, 'POST');
  assert.equal(seen[0].init.redirect, 'manual');
  assert.deepEqual(JSON.parse(seen[0].init.body), { goal: 'g' });
});

test('API errors keep their code and message', async () => {
  const api = createApi(fakeFetch([{ status: 409, body: { error: 'team_cap_reached', message: 'cap reached', cap_usd: 20 } }]));
  await assert.rejects(api.createRun({ goal: 'g' }), (e) => {
    assert.ok(e instanceof ApiError);
    assert.equal(e.status, 409);
    assert.equal(e.code, 'team_cap_reached');
    assert.equal(e.message, 'cap reached');
    assert.equal(e.body.cap_usd, 20);
    return true;
  });
});

test('a 401 or an IAP redirect means the session expired', async () => {
  for (const r of [{ status: 401, body: { error: 'unauthenticated', message: 'x' } }, { status: 0, type: 'opaqueredirect' }]) {
    const api = createApi(fakeFetch([r]));
    await assert.rejects(api.me(), SessionExpired);
  }
});

test('a deleted run is a 404 with its message', async () => {
  const api = createApi(fakeFetch([{ status: 404, body: { error: 'not_found', message: 'run hr_1 was deleted' } }]));
  await assert.rejects(api.run('hr_1'), (e) => e.status === 404 && e.code === 'not_found');
});

test('network failures are reported, not thrown raw', async () => {
  const api = createApi(fakeFetch([new TypeError('Failed to fetch')]));
  await assert.rejects(api.runs(), (e) => e instanceof ApiError && e.code === 'network');
});

test('paths are encoded and every route is reachable', async () => {
  const seen = [];
  const ok = () => ({ status: 200, body: {} });
  const api = createApi(fakeFetch(Array.from({ length: 14 }, ok), seen));
  await api.me(); await api.settings(); await api.runs(); await api.run('hr_1');
  await api.hypotheses('hr_1', true); await api.hypothesis('hr_1', 'hyp/x'); await api.tournament('hr_1');
  await api.sources('hr_1'); await api.overview('hr_1');
  await api.steer('hr_1', 'mark', { hypothesis_id: 'h', mark: 'preferred' });
  await api.pause('hr_1'); await api.resume('hr_1');
  await api.remove('hr_1');
  assert.deepEqual(seen.map((s) => `${s.init.method} ${s.url}`), [
    'GET /api/me', 'GET /api/settings', 'GET /api/runs', 'GET /api/runs/hr_1',
    'GET /api/runs/hr_1/hypotheses?all=true', 'GET /api/runs/hr_1/hypotheses/hyp%2Fx', 'GET /api/runs/hr_1/tournament',
    'GET /api/runs/hr_1/sources', 'GET /api/runs/hr_1/overview',
    'POST /api/runs/hr_1/steer', 'POST /api/runs/hr_1/pause', 'POST /api/runs/hr_1/resume', 'DELETE /api/runs/hr_1',
  ]);
});

test('a 204 has no body', async () => {
  const api = createApi(fakeFetch([{ status: 204, body: null }]));
  assert.equal(await api.remove('hr_1'), null);
});

test('an unreadable answer is a network failure, unless its status already says what went wrong', async () => {
  const cut = (status) => async () => ({
    ok: status < 300, status, type: 'basic', headers: { get: () => 'application/json' },
    json: async () => { throw new SyntaxError('Unexpected end of JSON input'); },
  });
  await assert.rejects(createApi(cut(200)).runs(), (e) => e instanceof ApiError && e.code === 'network' && e.status === 0);
  await assert.rejects(createApi(cut(404)).runs(), (e) => e instanceof ApiError && e.status === 404);
});

test('model routes', async () => {
  const seen = [];
  const api = createApi(fakeFetch([{ status: 200, body: {} }, { status: 200, body: {} }, { status: 200, body: {} }], seen));
  await api.models();
  await api.adminModels();
  await api.allowModels(['flash']);
  assert.deepEqual(seen.map((s) => [s.init.method, s.url]), [['GET', '/api/models'], ['GET', '/api/admin/models'], ['PUT', '/api/admin/models']]);
  assert.deepEqual(JSON.parse(seen[2].init.body), { allowed: ['flash'] });
});
