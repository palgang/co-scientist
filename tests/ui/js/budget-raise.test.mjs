// Resuming a run with a new cost limit (specs/010 contracts/ui.md).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as r from '../../../src/co_scientist/hosted/ui/render.js';
import { ApiError, createApi } from '../../../src/co_scientist/hosted/ui/api.js';
import { ANN, BOB, meta, status } from './fixtures.mjs';

const text = r.textOf;
const tags = (node, tag) => r.findAll(node, (n) => n.tag === tag);
const offer = { used_usd: 4.913, limit_usd: 5, required: true };
const view = (over = {}, { cost_raise = offer, me = ANN, ...extra } = {}) =>
  r.runView({ me, detail: { meta: meta({ state: 'stopped', ...over }), status, cost_raise }, ...extra });
const form = (node) => tags(node, 'form').find((f) => f.attrs['data-form'] === 'resume');
const plainResume = (node) => tags(node, 'button').filter((b) => b.attrs['data-action'] === 'resume').length;

test('a run stopped on its cost limit asks for a new one', () => {
  const node = view();
  assert.equal(plainResume(node), 0);
  const box = tags(node, 'details').find((d) => form(d));
  assert.equal(text(tags(box, 'summary')[0]), 'Resume');
  assert.ok(!box.attrs.open, 'opened by choosing Resume');
  const [input] = tags(form(node), 'input');
  assert.deepEqual([input.attrs.name, input.attrs.type, input.attrs.required], ['max_cost_usd', 'number', true]);
  const [label] = tags(form(node), 'label');
  assert.equal(label.attrs.for, input.attrs.id);
  assert.match(text(form(node)), /4\.91 of 5\.00 USD/);
  assert.match(text(form(node)), /new total, not an amount to add/);
  assert.match(text(form(node)), /monthly cap/);
});

test('the limit may be left empty when a token limit may have stopped the run', () => {
  const node = view({}, { cost_raise: { ...offer, required: false } });
  assert.ok(!tags(form(node), 'input')[0].attrs.required);
  assert.match(text(form(node)), /Leave empty/);
});

test('other runs keep the plain resume button, and other members get neither', () => {
  for (const state of ['paused', 'stopped']) {
    const node = view({ state }, { cost_raise: null });
    assert.equal(plainResume(node), 1, state);
    assert.equal(form(node), undefined);
  }
  assert.equal(form(view({}, { me: BOB })), undefined);
  assert.equal(plainResume(view({}, { me: BOB })), 0);
});

test('a refused limit stays in the open form', () => {
  const error = new ApiError(422, 'invalid_cost_limit', 'the new cost limit must be above the current limit of 5.00 USD');
  const node = view({}, { error, values: { max_cost_usd: '4' } });
  assert.match(text(node), /must be above the current limit/);
  assert.ok(tags(node, 'details').find((d) => form(d)).attrs.open);
  assert.equal(tags(form(node), 'input')[0].attrs.value, '4');
});

test('the form becomes the request body', async () => {
  assert.deepEqual(r.resumeBody({ max_cost_usd: '12.5' }), { max_cost_usd: 12.5 });
  assert.equal(r.resumeBody({ max_cost_usd: ' ' }), undefined);
  const seen = [];
  const api = createApi(async (url, init) => {
    seen.push(init.body);
    return { ok: true, status: 200, type: 'basic', headers: { get: () => 'application/json' }, json: async () => ({}) };
  });
  await api.resume('hr_1', { max_cost_usd: 12.5 });
  await api.resume('hr_1');
  assert.deepEqual(seen, ['{"max_cost_usd":12.5}', undefined]);
});

test('every raise is listed with its amounts, person and time', () => {
  const raises = [
    { previous_usd: 5, new_usd: 10, by: 'ann@lab.eu', created_at: '2026-12-21T09:30:00Z' },
    { previous_usd: 10, new_usd: 12.5, by: 'boss@lab.eu', created_at: '2026-12-22T10:00:00Z' },
  ];
  const shown = text(view({ budget_raises: raises }));
  assert.match(shown, /Cost limit raised from 5\.00 to 10\.00 USD by ann@lab\.eu, 2026-12-21 09:30 UTC/);
  assert.match(shown, /from 10\.00 to 12\.50 USD by boss@lab\.eu/);
  assert.doesNotMatch(text(view()), /Cost limit raised/);
});
