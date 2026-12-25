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
  const urls = ['javascript:alert(1)', 'JavaScript:alert(1)', ' javascript:alert(1)', 'data:text/html,<b>x</b>', 'vbscript:msgbox(1)', '//example.org/x', ''];
  for (const url of urls) {
    const bad = { ...detail, sources: [{ id: 'src_x', url, title: 'Bad' }] };
    const node = r.hypothesisView({ me: ANN, meta: meta(), detail: bad, tournament });
    const links = all(node, (n) => n.tag === 'a').map((a) => a.attrs.href);
    assert.ok(text(node).includes('Bad'), 'the source is still listed');
    assert.ok(links.every((x) => /^(https?:\/\/|#\/)/.test(x)), `only http(s) links and app routes, for ${JSON.stringify(url)}`);
  }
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

// specs/006: the research overview section of the run page.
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

test('a direction puts its summary beside its hypotheses and experiments (specs/006 FR-010)', () => {
  const directions = [
    ...overview.overview.directions,
    { title: 'No summary', summary: '', hypothesis_ids: ['hyp_a'], next_experiments: [] },
    { title: 'Title only', summary: '', hypothesis_ids: [], next_experiments: [] },
  ];
  const node = r.runView({ me: BOB, detail: { meta: meta({ state: 'completed' }), status }, rows, overview: { overview: { ...overview.overview, directions }, feedback: null } });
  const bodies = r.findAll(section(node), (n) => n.attrs && n.attrs.class === 'direction');
  // One child per filled part, so a part without a neighbour gets the whole width.
  assert.deepEqual(bodies.map((b) => b.children.map((c) => c.tag)), [['p', 'div'], ['p'], ['div']]);
  assert.match(r.textOf(bodies[0].children[0]), /Suberin and lignin/);
  assert.match(r.textOf(bodies[0].children[1]), /Suberin shift.*Suggested next experiments.*Stain roots/);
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

// Readable references and directions (specs/005 T005).
const KNOWN = 'src_01MAACCX7354QGMXHMMC71XKSV';
const UNTITLED = 'src_01MAACCZ4PKCQWA6ZPC96X4NHE';
const ODD = 'src_01MAACFTBHA1HYXYX8Y167M9GX';
const UNKNOWN = 'src_01MAACFTBHPEKX7RMG8NGKVVRY';
const runSources = [
  { id: KNOWN, title: 'Root paper', url: 'https://doi.org/10.1/x' },
  { id: UNTITLED, title: '', url: 'https://example.org/b' },
  { id: ODD, title: 'Odd source', url: 'javascript:alert(1)' },
];
const withIds = {
  ...detail,
  hypothesis: {
    ...detail.hypothesis,
    title: `Suberin per ${KNOWN}`,
    summary: `Suberin shifts uptake [${KNOWN}, ${UNTITLED}].`,
    rationale: `Assumption 1 (Supported): roots adapt (e.g., ${KNOWN}, ${UNKNOWN}).`,
    experiment: `Measure flux as in ${ODD}.`,
  },
  reviews: [{ ...detail.reviews[0], critique: `Grounded in ${KNOWN}` }],
  matches: [{ ...detail.matches[0], transcript: `A cited ${UNKNOWN}` }],
};
const idRows = rows.map((x, i) => (i === 1 ? { ...x, summary: `Idea from ${KNOWN}` } : x));
const unlabelled = { ...tournament, clusters: [{ id: 'clu_0', label: 'Root barriers', member_ids: ['hyp_c'] }, { id: 'clu_1', label: ' ', member_ids: ['hyp_a', 'hyp_b'] }] };
const noIds = (t) => { assert.ok(!/src_|clu_/.test(t), t.match(/.{0,30}(src_|clu_).{0,30}/)?.[0]); };

test('source ids in text become source titles linked to the source, or a placeholder', () => {
  const nodes = r.sourceText(`see [${KNOWN}, ${UNKNOWN}] and ${ODD}`, runSources);
  const node = r.h('p', null, nodes);
  assert.equal(text(node).replace(/\s+/g, ' '), 'see [ Root paper , unavailable source] and Odd source');
  const links = all(node, (n) => n.tag === 'a');
  assert.equal(links.length, 1);
  assert.equal(links[0].attrs.href, 'https://doi.org/10.1/x');
  assert.equal(links[0].attrs.rel, 'noopener noreferrer');
  assert.deepEqual(r.sourceText('no ids, src_1 stays', runSources), ['no ids, src_1 stays']);
  assert.equal(r.plainSources(`from ${UNTITLED} and ${UNKNOWN}`, runSources), 'from https://example.org/b and unavailable source');
});

test('the hypothesis page shows no source or cluster ids', () => {
  const node = r.hypothesisView({ me: ANN, meta: meta(), detail: withIds, tournament: unlabelled, rows: idRows, sources: runSources });
  const t = text(node);
  noIds(t);
  for (const expected of ['Suberin per Root paper', 'Root paper', 'https://example.org/b', 'unavailable source', 'Odd source', 'Grounded in', 'A cited unavailable source', 'Unlabelled direction 2 (2 hypotheses)', 'Idea from Root paper']) {
    assert.ok(t.includes(expected), expected);
  }
  const hrefs = all(node, (n) => n.tag === 'a').map((a) => a.attrs.href);
  assert.ok(hrefs.filter((x) => x === 'https://doi.org/10.1/x').length >= 4, 'inline links agree with the Sources list');
  assert.ok(hrefs.every((x) => /^(https?:\/\/|#\/)/.test(x)), 'only http(s) links and app routes');
  // A name inside a link stays plain text: no link inside a link.
  for (const a of all(node, (n) => n.tag === 'a')) assert.equal(all(a, (n) => n !== a && n.tag === 'a').length, 0);
});

test('without the run sources an id still never shows', () => {
  const node = r.hypothesisView({ me: ANN, meta: meta(), detail: withIds, tournament: unlabelled, rows: idRows });
  noIds(text(node));
});

test('the run and tournament pages show no source or cluster ids', () => {
  const titled = idRows.map((x) => ({ ...x, title: '' }));
  const run = r.runView({ me: ANN, detail: { meta: meta(), status }, rows: titled, sources: runSources });
  noIds(text(run));
  assert.ok(text(run).includes('Idea from Root paper'));
  const tour = r.tournamentView({ meta: meta(), tournament: unlabelled, rows: titled, sources: runSources });
  noIds(text(tour));
  for (const expected of ['Root barriers', 'Unlabelled direction 2', 'Idea from Root paper']) assert.ok(text(tour).includes(expected), expected);
});

test('a research direction is named by its label or its position', () => {
  assert.equal(r.directionName({ id: 'clu_1', label: 'Root barriers' }, 0), 'Root barriers');
  assert.equal(r.directionName({ id: 'clu_1', label: '' }, 2), 'Unlabelled direction 3');
  assert.equal(r.directionName({ id: 'clu_1' }, 0), 'Unlabelled direction 1');
});

test('source ids in the overview and feedback read as their titles (specs/006 FR-007)', () => {
  const cited = {
    overview: { ...overview.overview, content: `Backed by ${KNOWN}.`, directions: [{ title: 'Barriers', summary: `See ${UNKNOWN}`, hypothesis_ids: [], next_experiments: [`Repeat ${KNOWN}`] }] },
    feedback: { ...overview.feedback, content: `Check ${KNOWN}` },
  };
  const s = r.findAll(r.runView({ me: ANN, detail: { meta: meta({ state: 'completed' }), status }, rows, sources: runSources, overview: cited }),
    (n) => typeof n !== 'string' && n.attrs['aria-labelledby'] === 'overview-h')[0];
  const text = r.textOf(s);
  assert.doesNotMatch(text, /src_01/);
  assert.match(text, new RegExp(r.UNAVAILABLE_SOURCE));
  const links = r.findAll(s, (n) => n.tag === 'a').map((a) => [a.attrs.href, r.textOf(a)]);
  assert.equal(links.filter(([href, t]) => href === 'https://doi.org/10.1/x' && t === 'Root paper').length, 3);
});

// Hypothesis mentions (specs/005 US4).
const HYP = 'hyp_01MAN6JPW8G6GJYJCV16K2HE9E';
const UNTITLED_HYP = 'hyp_01MAN6JPW8G6GJYJCV16K2HE9G';
const LOST_HYP = 'hyp_01MAN6JPW8G6GJYJCV16K2HE9F';
const mention = `postuliert ${HYP}, ${UNTITLED_HYP} und ${LOST_HYP}`;
const hypRows = [
  { ...rows[0], id: HYP, title: `Faraday waves, unlike ${UNTITLED_HYP}` },
  { ...rows[1], id: UNTITLED_HYP, rank: null, status: 'rejected', title: '', summary: 'x'.repeat(100) },
];
const mentions = (node) => {
  assert.doesNotMatch(text(node), /hyp_01/);
  for (const a of all(node, (n) => n.tag === 'a')) assert.equal(all(a, (n) => n !== a && n.tag === 'a').length, 0);
  return {
    titled: all(node, (n) => n.tag === 'a' && n.attrs.href === `#/runs/hr_1/h/${HYP}` && text(n) === 'Faraday waves, unlike another hypothesis').length,
    untitled: all(node, (n) => n.tag === 'a' && n.attrs.href === `#/runs/hr_1/h/${UNTITLED_HYP}` && text(n) === `${'x'.repeat(80)}…`).length,
    lost: text(node).split(r.UNAVAILABLE_HYPOTHESIS).length - 1,
    lostLinks: all(node, (n) => n.tag === 'a' && String(n.attrs.href).includes(LOST_HYP)).length,
  };
};

test('hypothesis ids in the overview and feedback read as linked titles', () => {
  const cited = {
    overview: { ...overview.overview, content: mention, directions: [{ title: `About ${HYP}`, summary: mention, hypothesis_ids: [], next_experiments: [mention] }] },
    feedback: { ...overview.feedback, content: mention },
  };
  const node = r.runView({ me: ANN, detail: { meta: meta({ state: 'completed' }), status }, rows: hypRows, sources: runSources, overview: cited });
  assert.deepEqual(mentions(section(node)), { titled: 4, untitled: 4, lost: 4, lostLinks: 0 });
  assert.ok(text(section(node)).includes('About Faraday waves'));
  mentions(node);
});

test('hypothesis ids in hypothesis text, reviews and debates read as linked titles', () => {
  const x = {
    ...detail,
    hypothesis: { ...detail.hypothesis, summary: mention, rationale: mention, experiment: mention },
    reviews: [{ ...detail.reviews[0], critique: mention }],
    matches: [{ ...detail.matches[0], transcript: mention }],
  };
  const node = r.hypothesisView({ me: BOB, meta: meta(), detail: x, tournament, rows: hypRows, sources: runSources });
  assert.deepEqual(mentions(node), { titled: 5, untitled: 5, lost: 5, lostLinks: 0 });
});

test('a debate on the tournament page names unranked hypotheses too, and the leaderboard omits them', () => {
  const t = { ...tournament, matches: [{ ...detail.matches[0], transcript: mention }] };
  const node = r.tournamentView({ meta: meta(), tournament: t, rows: hypRows, sources: runSources });
  assert.deepEqual(mentions(node), { titled: 1, untitled: 1, lost: 1, lostLinks: 0 });
  const board = all(node, (n) => n.attrs && n.attrs['aria-label'] === 'Leaderboard')[0];
  assert.equal(all(board, (n) => n.tag === 'a').length, 1);
});

// specs/007 FR-016, contracts/display.md: source type, retraction, DOI check and evidence strength.
test('sources show their type, retraction and DOI check; reviews their evidence strength', () => {
  const labelled = {
    ...detail,
    sources: [
      { id: 'src_a', url: 'https://doi.org/10.1234/a', title: 'Checked', kind: 'peer_reviewed', retracted: false, doi_check: 'verified' },
      { id: 'src_b', url: 'https://arxiv.org/abs/1', title: 'Withdrawn', kind: 'preprint', retracted: true, doi_check: 'not_checked' },
      { id: 'src_c', url: 'https://old.example.org', title: 'Old' },
    ],
    reviews: [
      { ...detail.reviews[0], id: 'rev_f', kind: 'full', evidence_strength: 'moderate' },
      { ...detail.reviews[0], id: 'rev_i', kind: 'initial', evidence_strength: null },
    ],
  };
  const node = r.hypothesisView({ me: ANN, meta: meta(), detail: labelled, tournament });
  const items = all(node, (n) => n.tag === 'li').map((n) => text(n).replace(/\s+/g, ' '));
  assert.ok(items.includes('Checked (peer-reviewed; DOI verified)'), items.join(' | '));
  assert.ok(items.includes('Withdrawn (preprint) RETRACTED'), items.join(' | '));
  assert.ok(items.includes('Old (type unknown)'), items.join(' | '));
  assert.equal(all(node, (n) => n.tag === 'span' && n.attrs.class === 'retracted').length, 1);
  const headings = all(node, (n) => n.tag === 'h3').map(text);
  assert.ok(headings.includes('full review by agent: pass · evidence: moderate'), headings.join(' | '));
  assert.ok(headings.includes('initial review by agent: pass'), headings.join(' | '));
});

test("a refused request's message can be dismissed; a page error and an expired session cannot", () => {
  const err = new ApiError(409, 'conflict', 'The run is already paused');
  const dismiss = (node) => all(node, (n) => n.attrs && n.attrs['data-action'] === 'dismiss').length;
  assert.equal(dismiss(r.runView({ me: ANN, detail: { meta: meta(), status: null }, error: err })), 1);
  assert.equal(dismiss(r.hypothesisView({ me: ANN, meta: meta(), detail, tournament, rows, error: err })), 1);
  assert.equal(dismiss(r.newRunView({ settings, error: err })), 1);
  assert.equal(dismiss(r.errorBox(err)), 0, 'an error shown instead of a view leaves nothing to return to');
  assert.equal(dismiss(r.runView({ me: ANN, detail: { meta: meta(), status: null }, error: new SessionExpired() })), 0);
});

test('the run page says why tasks failed (specs/001 FR-027)', () => {
  const failures = [
    { agent: 'meta_review', kind: 'feedback', reason: 'no budget left for this call', count: 2 },
    { agent: 'ranking', kind: null, reason: 'ProviderError: <b>busy</b>', count: 1 },
  ];
  const page = (task_failures) => r.runView({ me: ANN, detail: { meta: meta(), status: { ...status, task_failures } }, rows });
  const shown = r.textOf(page(failures));
  assert.match(shown, /Why tasks failed/);
  assert.match(shown, /meta_review \(feedback\): no budget left for this call \(2 tasks\)/);
  assert.match(shown, /ranking: ProviderError: <b>busy<\/b> \(1 task\)/);
  assert.doesNotMatch(r.textOf(page([])), /Why tasks failed/);
});
