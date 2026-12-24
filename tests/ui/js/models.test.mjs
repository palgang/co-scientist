// Choosing and allowing models in the UI (specs/009 contracts/ui.md).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as r from '../../../src/co_scientist/hosted/ui/render.js';
import { ApiError } from '../../../src/co_scientist/hosted/ui/api.js';
import { ADMIN, ANN, adminModels, meta, models, runModels, settings } from './fixtures.mjs';

const text = r.textOf;
const tags = (node, tag) => r.findAll(node, (n) => n.tag === tag);
const EMPTY = { goal: 'g', constraints: '', preferences: '', seeds: '', cost: '', hours: '', iterations: '' };

test('the new-run form has one labelled selector per assignable agent', () => {
  const node = r.newRunView({ settings, models });
  const selects = tags(node, 'select');
  assert.deepEqual(selects.map((s) => s.attrs.name), models.agents.map((a) => `model.${a.agent}`));
  const labels = tags(node, 'label');
  for (const s of selects) {
    assert.ok(labels.some((l) => l.attrs.for === s.attrs.id), s.attrs.id);
    const options = tags(s, 'option');
    assert.deepEqual(options.map((o) => o.attrs.value), ['', 'flash', 'pro']);
    assert.match(text(options[0]), /Deployment default \(claude-opus-5-5\)/);
    assert.ok(!options.some((o) => o.attrs.selected), 'the default is preselected');
  }
  assert.match(text(node), /Meta-review/);
  assert.match(text(node), /safety screen always uses the deployment's model/i);
});

test('an unknown price is shown next to the model', () => {
  const [first] = tags(r.newRunView({ settings, models }), 'select');
  const [, flash, pro] = tags(first, 'option').map(text);
  assert.match(flash, /flash.*price unknown/);
  assert.doesNotMatch(pro, /price unknown/);
});

test('without allowed models the form offers no selectors and still starts a run', () => {
  for (const none of [{ ...models, models: [] }, null]) {
    const node = r.newRunView({ settings, models: none });
    assert.equal(tags(node, 'select').length, 0);
    assert.match(text(node), /deployment's default models/);
    assert.ok(tags(node, 'button').some((b) => text(b) === 'Start run'));
  }
});

test('only chosen models are sent', () => {
  assert.deepEqual(r.goalBody({ ...EMPTY, 'model.generation': 'flash', 'model.ranking': '' }).models, { generation: 'flash' });
  assert.equal(r.goalBody({ ...EMPTY, 'model.generation': '' }).models, undefined);
});

test('a refusal keeps the selections and shows the reason', () => {
  const error = new ApiError(422, 'invalid_models', "generation: 'flash' is not one of the allowed models");
  const node = r.newRunView({ settings, models, error, values: { goal: 'g', 'model.generation': 'pro' } });
  assert.match(text(node), /generation: 'flash' is not one of the allowed models/);
  const chosen = r.findAll(node, (n) => n.tag === 'option' && n.attrs.selected);
  assert.deepEqual(chosen.map((o) => o.attrs.value), ['pro']);
});

test('the run page shows the model of every agent and which were chosen', () => {
  const node = r.runView({ me: ANN, detail: { meta: meta({ models: runModels }), status: null } });
  const [table] = r.findAll(node, (n) => n.tag === 'table' && n.attrs['aria-label'] === 'Models');
  const rows = tags(table, 'tr').slice(1).map(text);
  assert.equal(rows.length, 7);
  assert.match(rows[1], /Generation.*flash.*chosen/);
  assert.match(rows[3], /Ranking.*opus.*default/);
});

test('a run from before the feature says its models were not recorded', () => {
  for (const old of [undefined, null]) {
    const node = r.runView({ me: ANN, detail: { meta: meta({ models: old }), status: null } });
    assert.match(text(node), /Models: not recorded/);
  }
});

test('the admin screen has a checkbox per profile and nothing to edit one', () => {
  const node = r.adminModelsView({ data: adminModels });
  const inputs = tags(node, 'input');
  assert.deepEqual(inputs.map((i) => [i.attrs.type, i.attrs.name, i.attrs.value, Boolean(i.attrs.checked)]),
    [['checkbox', 'allowed', 'flash', true], ['checkbox', 'allowed', 'pro', false]]);
  for (const i of inputs) assert.ok(tags(node, 'label').some((l) => l.attrs.for === i.attrs.id));
  assert.equal(tags(node, 'textarea').length + tags(node, 'select').length, 0);
  assert.match(text(node), /gemini-2\.5-flash/);
  assert.match(text(node), /price unknown/);
  assert.match(text(node), /price known/);
  assert.match(text(node), /old-gemini/);
});

test('the admin screen names the models the region policy refuses', () => {
  assert.match(text(r.adminModelsView({ data: adminModels })), /region policy.*: gemini-3\.1-pro-preview\./);
  assert.doesNotMatch(text(r.adminModelsView({ data: { ...adminModels, outside_policy: [] } })), /region policy/);
});

test('all models can be ticked at once, and nothing is saved by it', () => {
  const [all] = tags(r.adminModelsView({ data: adminModels }), 'button').filter((b) => text(b) === 'Tick all');
  assert.equal(all.attrs.type, 'button');
  assert.equal(all.attrs['data-tick-all'], 'allowed');
});

test('a model named by its ID is not shown twice', () => {
  const neon = { name: 'gemini-4-neon', label: 'gemini-4-neon', capabilities: 'JSON output', price_known: true };
  const [select] = tags(r.newRunView({ settings, models: { ...models, models: [neon] } }), 'select');
  assert.equal(text(tags(select, 'option')[1]), 'gemini-4-neon');
  const admin = r.adminModelsView({ data: { models: [{ ...neon, allowed: false }], stale: [], outside_policy: [] } });
  assert.equal(text(tags(admin, 'label')[0]), 'gemini-4-neon');
});

test('an admin screen without Gemini profiles says so', () => {
  const node = r.adminModelsView({ data: { models: [], stale: [], outside_policy: [] } });
  assert.match(text(node), /no Gemini models/);
  assert.equal(tags(node, 'button').length, 0);
});

test('a refused save keeps the ticked boxes', () => {
  const node = r.adminModelsView({ data: adminModels, error: new ApiError(422, 'invalid_models', 'no'), values: { allowed: ['pro'] } });
  assert.deepEqual(tags(node, 'input').filter((i) => i.attrs.checked).map((i) => i.attrs.value), ['pro']);
  assert.match(text(node), /no/);
});

test('only administrators get the link to the admin screen', () => {
  const link = (me) => r.findAll(r.runsView({ me, runs: [], settings }), (n) => n.tag === 'a' && n.attrs.href === '#/admin/models').length;
  assert.equal(link(ADMIN), 1);
  assert.equal(link(ANN), 0);
  assert.deepEqual(r.parseRoute('#/admin/models'), { view: 'admin-models' });
});
