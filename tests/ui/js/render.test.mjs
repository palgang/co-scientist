// Rendering and client rules (specs/004 T005, T007, T009, T011, T013, T015).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as r from '../../../src/co_scientist/hosted/ui/render.js';
import { ApiError, SessionExpired } from '../../../src/co_scientist/hosted/ui/api.js';
import { ADMIN, ANN, BOB, meta, settings, status, rows, detail, tournament, overview } from './fixtures.mjs';

const text = r.textOf;
const all = (node, pred) => r.findAll(node, pred);
const controls = (node) => all(node, (n) => n.attrs && (n.attrs['data-action'] || n.attrs['data-form'])).map((n) => n.attrs['data-action'] || n.attrs['data-form']);

test('record text is kept as text, never markup', () => {
  const node = r.runView({ me: ANN, detail: { meta: meta({ title: 'Suberin <b>shift</b>' }), status }, rows });
  const titled = all(node, (n) => typeof n === 'string' && n.includes('<b>'));
  assert.ok(titled.length > 0, 'the title stays literal text');
  assert.ok(!all(node, (n) => n.tag === 'b').length);
});

test('who may change a run, and in which states', () => {
  assert.equal(r.canChange(ANN, meta()), true);
  assert.equal(r.canChange(ADMIN, meta()), true);
  assert.equal(r.canChange(BOB, meta()), false);
  assert.deepEqual(r.allowedControls(ANN, meta({ state: 'running' })), { pause: true, resume: false, remove: true, steer: true });
  assert.deepEqual(r.allowedControls(ANN, meta({ state: 'paused' })), { pause: false, resume: true, remove: true, steer: true });
  assert.deepEqual(r.allowedControls(ANN, meta({ state: 'completed' })), { pause: false, resume: false, remove: true, steer: false });
  assert.deepEqual(r.allowedControls(ANN, meta({ state: 'refused' })), { pause: false, resume: false, remove: true, steer: false });
  assert.deepEqual(r.allowedControls(BOB, meta()), { pause: false, resume: false, remove: false, steer: false });
});

test('the submit form becomes the API body', () => {
  const body = r.goalBody({ goal: '  Explain X  ', constraints: 'a\n\n b \n', preferences: '', seeds: 'idea 1', cost: '2.5', hours: '4', iterations: '2' });
  assert.deepEqual(body, { goal: 'Explain X', constraints: ['a', 'b'], preferences: [], seed_hypotheses: ['idea 1'],
    budget: { max_cost_usd: 2.5, max_wall_clock_s: 14400, max_iterations: 2 } });
  assert.equal(r.goalBody({ goal: 'g', constraints: '', preferences: '', seeds: '', cost: '', hours: '', iterations: '' }).budget, undefined);
});

test('the new-run form shows the default budget and labels every field', () => {
  const node = r.newRunView({ settings });
  const inputs = all(node, (n) => n.tag === 'input' || n.tag === 'textarea');
  const labels = all(node, (n) => n.tag === 'label').map((l) => l.attrs.for);
  for (const input of inputs) assert.ok(labels.includes(input.attrs.id), `label for ${input.attrs.id}`);
  assert.match(text(node), /5\.00 USD, 8 h, 3 iterations/);
});

test('a cap refusal shows the cap and the month spend', () => {
  const err = new ApiError(409, 'team_cap_reached', "the team's monthly cap of 20.00 USD is reached (20.00 USD spent in 2026-12)", { cap_usd: 20, month_spend_usd: 20 });
  const node = r.newRunView({ settings, error: err });
  assert.match(text(node), /monthly cap of 20\.00 USD is reached/);
  assert.ok(all(node, (n) => n.attrs && n.attrs.role === 'alert').length);
});

test('a session expiry offers sign-in again; other errors show their message', () => {
  assert.match(text(r.errorBox(new SessionExpired())), /Sign in again/);
  assert.ok(all(r.errorBox(new SessionExpired()), (n) => n.attrs && n.attrs['data-action'] === 'reload').length);
  assert.match(text(r.errorBox(new ApiError(404, 'not_found', 'run hr_1 was deleted'))), /no longer exists/);
});

test('the runs list shows owner, state and spend, and pages after 50', () => {
  const many = Array.from({ length: 120 }, (_, i) => meta({ id: `hr_${i}`, title: `Run ${i}` }));
  const node = r.runsView({ me: ANN, runs: many, settings, page: 2 });
  const body = all(node, (n) => n.tag === 'tr' && n.attrs['data-run']);
  assert.equal(body.length, 50);
  assert.equal(body[0].attrs['data-run'], 'hr_50');
  assert.match(text(node), /ann@lab\.eu/);
  assert.match(text(node), /0\.42/);
  assert.match(text(node), /Page 2 of 3/);
  assert.match(text(node), /3\.50 of 20\.00 USD/);
});

test('a running run shows progress, the withheld count, non-EU processing and the label', () => {
  const node = r.runView({ me: ANN, detail: { meta: meta(), status }, rows });
  const t = text(node);
  for (const expected of ['running (segment 1)', '4.58', 'generation', '1 hypothesis withheld', 'Non-EU processing', 'global', 'Unverified hypothesis']) {
    assert.ok(t.includes(expected), expected);
  }
  assert.deepEqual(controls(node).sort(), ['add-hypothesis', 'export', 'pause', 'remove'].sort());
});

test('another member sees the run but no steering controls', () => {
  const node = r.runView({ me: BOB, detail: { meta: meta(), status }, rows });
  assert.deepEqual(controls(node), ['export']);
});

test('a refused run shows its reason and nothing to override it', () => {
  const node = r.runView({ me: ANN, detail: { meta: meta({ state: 'refused', status_message: 'refused: dual-use risk' }), status: null }, rows: [] });
  assert.match(text(node), /refused: dual-use risk/);
  assert.deepEqual(controls(node).sort(), ['remove']);
});

test('polling continues only while the run is active', () => {
  for (const s of ['queued', 'running', 'between_segments']) assert.equal(r.shouldPoll(meta({ state: s })), true);
  for (const s of ['paused', 'stopped', 'completed', 'refused', 'failed']) assert.equal(r.shouldPoll(meta({ state: s })), false);
});

test('hypothesis detail shows everything needed to trace it', () => {
  const node = r.hypothesisView({ me: ANN, meta: meta(), detail, tournament, rows });
  const t = text(node);
  assert.match(t, /against\s+My own idea/, 'opponents by title');
  assert.ok(t.includes('Elo 1230.5'), 'rounded rating');
  for (const expected of ['Unverified hypothesis', 'Because roots', 'Measure flux', 'Unverified claim: X [unverified]', 'novelty 4',
    'won', 'lost', 'A argued...', 'Root barriers', 'evolution', 'combine', 'google/gemini-3.7-flash', 'evolution_combine@3',
    'global', 'non-EU', 'Root paper']) {
    assert.ok(t.includes(expected), expected);
  }
  const links = all(node, (n) => n.tag === 'a').map((a) => a.attrs.href);
  assert.ok(links.includes('https://doi.org/10.1/x'), 'source link');
  assert.ok(links.includes('#/runs/hr_1/h/hyp_p'), 'parent link');
  assert.ok(links.includes('#/runs/hr_1/h/hyp_b'), 'opponent link');
  assert.ok(all(node, (n) => n.tag === 'svg').length, 'rating chart');
  assert.ok(all(node, (n) => n.tag === 'table' && n.attrs['aria-label'] === 'Rating history').length, 'rating table');
  assert.deepEqual(controls(node).sort(), ['add-review', 'mark'].sort());
  assert.deepEqual(controls(r.hypothesisView({ me: BOB, meta: meta(), detail, tournament })), []);
});

test('source links are only ever http or https', () => {
  const bad = { ...detail, sources: [{ id: 'src_x', url: 'javascript:alert(1)', title: 'Bad' }] };
  const links = all(r.hypothesisView({ me: ANN, meta: meta(), detail: bad, tournament }), (n) => n.tag === 'a').map((a) => a.attrs.href);
  assert.ok(!links.some((h) => h.startsWith('javascript:')));
});

test('the tournament shows the leaderboard, history, matches and directions', () => {
  const node = r.tournamentView({ meta: meta(), tournament, rows });
  const t = text(node);
  for (const expected of ['Suberin shift', '1230.5', 'Root barriers', 'debate', 'A argued...', 'winner']) assert.ok(t.includes(expected), expected);
  assert.equal(all(node, (n) => n.tag === 'tr' && n.attrs['data-match']).length, 2);
  assert.ok(all(node, (n) => n.tag === 'svg').length);
  const many = { ...tournament, matches: Array.from({ length: 120 }, (_, i) => ({ ...tournament.matches[0], id: `m${i}` })) };
  const paged = r.tournamentView({ meta: meta(), tournament: many, rows, page: 3 });
  assert.equal(all(paged, (n) => n.tag === 'tr' && n.attrs['data-match']).length, 20);
  assert.match(text(paged), /Page 3 of 3/);
});

test('steering requests carry the API bodies', () => {
  assert.deepEqual(r.steerRequest('add-hypothesis', { summary: ' S ', rationale: 'R', title: '' }),
    { action: 'add_hypothesis', payload: { summary: 'S', rationale: 'R', experiment: '', title: '' } });
  assert.deepEqual(r.steerRequest('mark', { hypothesis_id: 'hyp_a', mark: 'preferred' }),
    { action: 'mark', payload: { hypothesis_id: 'hyp_a', mark: 'preferred' } });
  assert.deepEqual(r.steerRequest('add-review', { hypothesis_id: 'hyp_a', verdict: 'fail', critique: 'weak', novelty: '2', testability: '' }),
    { action: 'add_review', payload: { hypothesis_id: 'hyp_a', verdict: 'fail', critique: 'weak', scores: { novelty: 2 } } });
});

test('exports link to the API files', () => {
  const node = r.runView({ me: BOB, detail: { meta: meta(), status }, rows });
  const links = all(node, (n) => n.tag === 'a' && n.attrs.download !== undefined).map((a) => a.attrs.href);
  assert.deepEqual(links, ['/api/runs/hr_1/export?format=md', '/api/runs/hr_1/export?format=json']);
});

test('a refused steering request keeps what the member typed', () => {
  const run = r.runView({ me: ANN, detail: { meta: meta(), status }, rows, values: { title: 'T', summary: 'My idea', rationale: 'Because' } });
  const field = (node, name) => all(node, (n) => n.attrs && n.attrs.name === name)[0];
  assert.equal(text(field(run, 'summary')), 'My idea');
  assert.equal(text(field(run, 'rationale')), 'Because');
  assert.equal(field(run, 'title').attrs.value, 'T');

  const hyp = r.hypothesisView({ me: ANN, meta: meta(), detail, tournament, rows, values: { critique: 'A long review', verdict: 'fail', novelty: '4' } });
  assert.equal(text(field(hyp, 'critique')), 'A long review');
  assert.equal(field(hyp, 'novelty').attrs.value, '4');
  const chosen = all(field(hyp, 'verdict'), (n) => n.tag === 'option' && n.attrs.selected).map(text);
  assert.deepEqual(chosen, ['fail']);
});

// specs/005: the research overview section of the run page.
const findAllH2 = (node) => r.findAll(node, (n) => typeof n !== 'string' && n.tag === 'h2').map(r.textOf);
const section = (node) => r.findAll(node, (n) => typeof n !== 'string' && n.attrs['aria-labelledby'] === 'overview-h')[0];

test('a finished run shows its overview, directions, linked hypotheses and next experiments', () => {
  const node = r.runView({ me: BOB, detail: { meta: meta({ state: 'completed' }), status }, rows, overview });
  const headings = findAllH2(node);
  assert.ok(headings.indexOf('Research overview') >= 0);
  assert.ok(headings.indexOf('Research overview') < headings.indexOf('Progress'), 'the conclusion comes first');
  const s = section(node);
  const text = r.textOf(s);
  assert.match(text, /Roots <i>shift<\/i> barriers\./);
  assert.ok(r.findAll(s, (n) => typeof n === 'string' && n.includes('<i>')).length === 1, 'markup stays a string');
  assert.deepEqual(r.findAll(s, (n) => n.tag === 'h3').map(r.textOf).slice(0, 2), ['Root barriers', 'Signalling']);
  assert.match(text, /Suberin and lignin/);
  const links = r.findAll(s, (n) => n.tag === 'a').map((a) => [a.attrs.href, r.textOf(a)]);
  assert.deepEqual(links, [
    ['#/runs/hr_1/h/hyp_a', 'Suberin shift'],
    ['#/runs/hr_1/h/hyp_b', 'My own idea'],
    ['#/runs/hr_1/h/hyp_gone', 'hyp_gone'],
  ]);
  assert.equal(r.findAll(s, (n) => n.attrs && n.attrs.class === 'unverified').length, 3);
  assert.match(text, /Suggested next experiments/);
  assert.match(text, /Stain roots/);
  // A direction with no hypotheses or experiments omits those parts.
  assert.equal(r.findAll(s, (n) => n.tag === 'ul').length, 2);
});

test('without an overview the section says why', () => {
  for (const state of ['queued', 'running', 'between_segments', 'paused', 'stopped']) {
    const node = r.runView({ me: ANN, detail: { meta: meta({ state }), status }, rows, overview: { overview: null, feedback: null } });
    assert.match(r.textOf(section(node)), /will be written when the run finishes/, state);
  }
  for (const state of ['completed', 'failed']) {
    const node = r.runView({ me: ANN, detail: { meta: meta({ state }), status }, rows, overview: { overview: null, feedback: null } });
    assert.match(r.textOf(section(node)), /finished without a research overview/, state);
  }
  // Not loaded yet (or before the first answer) reads the same as no overview.
  assert.match(r.textOf(section(r.runView({ me: ANN, detail: { meta: meta(), status }, rows }))), /will be written/);
});

test('no overview section before planning or for a refused run', () => {
  for (const state of ['queued', 'refused']) {
    const node = r.runView({ me: ANN, detail: { meta: meta({ state }), status: null }, rows: [] });
    assert.equal(section(node), undefined, state);
    assert.ok(!findAllH2(node).includes('Research overview'));
  }
});

test('the latest meta-review feedback is shown with its iteration', () => {
  const running = r.runView({ me: ANN, detail: { meta: meta(), status }, rows, overview: { overview: null, feedback: overview.feedback } });
  const s = section(running);
  assert.ok(r.findAll(s, (n) => n.tag === 'h3').map(r.textOf).includes('Latest meta-review feedback (iteration 2)'));
  assert.match(r.textOf(s), /Reviews favour barrier ideas/);
  const none = r.runView({ me: ANN, detail: { meta: meta(), status }, rows, overview: { overview: null, feedback: null } });
  assert.doesNotMatch(r.textOf(section(none)), /Latest meta-review feedback/);
});
