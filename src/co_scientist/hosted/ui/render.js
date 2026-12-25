// Views as pure functions from API records to a small node tree (specs/004 contracts/ui.md).
// Strings are always text: app.js turns them into text nodes, never into markup.

export function h(tag, attrs, ...children) {
  const flat = [];
  const add = (c) => {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) c.forEach(add);
    else flat.push(typeof c === 'number' ? String(c) : c);
  };
  children.forEach(add);
  return { tag, attrs: attrs || {}, children: flat };
}

export function textOf(node) {
  if (typeof node === 'string') return node;
  return node.children.map(textOf).join(' ');
}

export function findAll(node, pred, out = []) {
  if (pred(node)) out.push(node);
  if (typeof node !== 'string') node.children.forEach((c) => findAll(c, pred, out));
  return out;
}

// rules ----------------------------------------------------------------------------------
const ACTIVE = ['queued', 'running', 'between_segments'];
const FINAL = ['completed', 'refused', 'failed', 'deleted'];
export const PAGE_SIZE = 50;
const POLL_MS = 3000;
const MAX_POLL_MS = 60000;
const CRITERIA = ['correctness', 'novelty', 'quality', 'testability', 'safety'];

export function canChange(me, meta) {
  return me.role === 'admin' || me.email.toLowerCase() === meta.owner.toLowerCase();
}

export function allowedControls(me, meta) {
  const mine = canChange(me, meta);
  return {
    pause: mine && ACTIVE.includes(meta.state),
    resume: mine && ['paused', 'stopped'].includes(meta.state),
    remove: mine,
    steer: mine && !FINAL.includes(meta.state),
  };
}

export function shouldPoll(meta) {
  return ACTIVE.includes(meta.state);
}

const lines = (s) => (s || '').split('\n').map((l) => l.trim()).filter(Boolean);
const num = (s) => (s === undefined || s === null || String(s).trim() === '' ? null : Number(s));

export function goalBody(f) {
  const body = {
    goal: f.goal.trim(),
    constraints: lines(f.constraints),
    preferences: lines(f.preferences),
    seed_hypotheses: lines(f.seeds),
  };
  const budget = {};
  if (num(f.cost) !== null) budget.max_cost_usd = num(f.cost);
  if (num(f.hours) !== null) budget.max_wall_clock_s = Math.round(num(f.hours) * 3600);
  if (num(f.iterations) !== null) budget.max_iterations = num(f.iterations);
  if (Object.keys(budget).length) body.budget = budget;
  const chosen = Object.entries(f).filter(([k, v]) => k.startsWith('model.') && v).map(([k, v]) => [k.slice('model.'.length), v]);
  if (chosen.length) body.models = Object.fromEntries(chosen);
  return body;
}

// No body when the field was left empty: the run then keeps its limit (specs/010).
export function resumeBody(f) {
  return num(f.max_cost_usd) === null ? undefined : { max_cost_usd: num(f.max_cost_usd) };
}

export function steerRequest(form, f) {
  if (form === 'add-hypothesis') {
    return {
      action: 'add_hypothesis',
      payload: { summary: (f.summary || '').trim(), rationale: (f.rationale || '').trim(), experiment: (f.experiment || '').trim(), title: (f.title || '').trim() },
    };
  }
  if (form === 'mark') return { action: 'mark', payload: { hypothesis_id: f.hypothesis_id, mark: f.mark } };
  if (form === 'add-review') {
    const scores = {};
    for (const c of CRITERIA) if (num(f[c]) !== null) scores[c] = num(f[c]);
    return { action: 'add_review', payload: { hypothesis_id: f.hypothesis_id, verdict: f.verdict, critique: (f.critique || '').trim(), scores } };
  }
  throw new Error(`unknown form ${form}`);
}

export function paginate(items, page) {
  const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const p = Math.min(Math.max(1, page || 1), pages);
  return { items: items.slice((p - 1) * PAGE_SIZE, p * PAGE_SIZE), page: p, pages };
}

// pieces ------------------------------------------------------------------------------------
const usd = (x) => `${Number(x || 0).toFixed(2)}`;
const runHref = (id) => `#/runs/${encodeURIComponent(id)}`;
const hypHref = (id, hid) => `${runHref(id)}/h/${encodeURIComponent(hid)}`;
const safeUrl = (u) => (/^https?:\/\//i.test(u || '') ? u : null);
const STATE_LABEL = {
  queued: 'Queued', running: 'Running', between_segments: 'Continuing', paused: 'Paused', stopped: 'Stopped',
  completed: 'Completed', refused: 'Refused', failed: 'Failed', deleted: 'Deleted',
};

// Source and hypothesis ids that models write into text, and unnamed clusters (specs/005 contracts/api.md).
const REFERENCE_ID = /\b(src|hyp)_[0-9A-HJKMNP-TV-Z]{26}\b/g;
const HYPOTHESIS_ID = /\bhyp_[0-9A-HJKMNP-TV-Z]{26}\b/g;
export const UNAVAILABLE_SOURCE = 'unavailable source';
export const UNAVAILABLE_HYPOTHESIS = 'unavailable hypothesis';
const NAME_LENGTH = 80;

function sourceMap(...lists) {
  const map = new Map();
  for (const list of lists) for (const s of list || []) map.set(s.id, s);
  return map;
}

const sourceLabel = (s) => (s.title || '').trim() || s.url;

// Everything text in a run may refer to: its sources, and its hypotheses with the page of each.
function referenceMap(runId, rows, ...sourceLists) {
  const map = sourceMap(...sourceLists);
  const named = rows.map((x) => {
    const title = (x.title || '').trim();
    // A name inside a name is not spelled out, so names never nest.
    const name = plainSources((title || x.summary).replace(HYPOTHESIS_ID, 'another hypothesis'), map);
    return { id: x.id, title: title || name.length <= NAME_LENGTH ? name : `${name.slice(0, NAME_LENGTH)}…`, page: hypHref(runId, x.id) };
  });
  for (const x of named) map.set(x.id, x);
  return map;
}

function substitute(text, sources, known) {
  const lookup = sources instanceof Map ? sources : sourceMap(sources);
  const str = String(text ?? '');
  const out = [];
  const push = (part) => {
    if (typeof part === 'string' && typeof out[out.length - 1] === 'string') out[out.length - 1] += part;
    else if (part !== '') out.push(part);
  };
  let last = 0;
  for (const m of str.matchAll(REFERENCE_ID)) {
    push(str.slice(last, m.index));
    const s = lookup.get(m[0]);
    push(s ? known(s) : m[1] === 'hyp' ? UNAVAILABLE_HYPOTHESIS : UNAVAILABLE_SOURCE);
    last = m.index + m[0].length;
  }
  push(str.slice(last));
  return out;
}

// What kind of source it is and how its DOI checked out (specs/007 contracts/display.md).
const KIND_LABELS = { peer_reviewed: 'peer-reviewed', preprint: 'preprint', web: 'web page', local: 'local document', unknown: 'type unknown' };
const DOI_CHECK_LABELS = { verified: 'DOI verified', mismatch: 'DOI title mismatch', not_found: 'DOI not found' };
export function sourceFacts(src) {
  const kind = KIND_LABELS[src.kind] || KIND_LABELS.unknown;
  const check = DOI_CHECK_LABELS[src.doi_check];
  return check ? `${kind}; ${check}` : kind;
}

// Text with each source id shown as the source's title, linked when its URL is http or https, and
// each hypothesis id as the hypothesis's name, linked to its page.
export function sourceText(text, sources) {
  return substitute(text, sources, (s) => {
    if (s.page) return h('a', { href: s.page }, s.title);
    return safeUrl(s.url)
      ? h('a', { href: safeUrl(s.url), rel: 'noopener noreferrer', target: '_blank' }, sourceLabel(s))
      : sourceLabel(s);
  });
}

// The same as one string, for text that is already inside a link or a heading.
export function plainSources(text, sources) {
  return substitute(text, sources, sourceLabel).join('');
}

export function directionName(cluster, index) {
  return (cluster.label || '').trim() || `Unlabelled direction ${index + 1}`;
}

export function unverifiedLabel() {
  return h('span', { class: 'unverified', title: 'Not experimentally validated' }, 'Unverified hypothesis');
}

function stateBadge(state) {
  return h('span', { class: `state state-${state}` }, STATE_LABEL[state] || state);
}

// `dismiss` offers to remove the message, for a refused request shown above a working view.
export function errorBox(err, { dismiss = false } = {}) {
  if (!err) return null;
  const close = dismiss ? [' ', h('button', { type: 'button', 'data-action': 'dismiss' }, 'Dismiss')] : null;
  if (err.code === 'session_expired') {
    return h('div', { role: 'alert', class: 'error' }, 'Your session expired. ',
      h('button', { type: 'button', 'data-action': 'reload' }, 'Sign in again'));
  }
  if (err.status === 404) {
    return h('div', { role: 'alert', class: 'error' }, 'This no longer exists: ', err.message, ' ', h('a', { href: '#/' }, 'Back to runs'), close);
  }
  return h('div', { role: 'alert', class: 'error' }, err.message, close);
}

const NUMERIC = new Set(['Rank', 'Elo', 'Matches', 'Used', 'Left', 'Total', 'Queued', 'Running', 'Done', 'Failed', 'Spend (USD)', 'Elo after']);

function table(label, headers, rows, attrs = {}) {
  return h('table', { 'aria-label': label, ...attrs },
    h('thead', null, h('tr', null, headers.map((x) => h('th', { scope: 'col', class: NUMERIC.has(x) ? 'num' : undefined }, x)))),
    h('tbody', null, rows));
}

function budgetText(b) {
  const parts = [];
  if (b.max_cost_usd != null) parts.push(`${usd(b.max_cost_usd)} USD`);
  if (b.max_wall_clock_s != null) parts.push(`${Math.round(b.max_wall_clock_s / 3600)} h`);
  if (b.max_iterations != null) parts.push(`${b.max_iterations} iterations`);
  if (b.max_tokens != null) parts.push(`${b.max_tokens} tokens`);
  return parts.join(', ') || 'no limits';
}

function pager(page, pages, base) {
  if (pages <= 1) return null;
  return h('nav', { 'aria-label': 'Pages', class: 'pager' },
    page > 1 ? h('a', { href: `${base}?page=${page - 1}` }, 'Previous') : null,
    h('span', null, `Page ${page} of ${pages}`),
    page < pages ? h('a', { href: `${base}?page=${page + 1}` }, 'Next') : null);
}

function ratingChart(points, label) {
  // points: [[x-label, elo], ...]
  if (!points.length) return null;
  const elos = points.map((p) => p[1]);
  const lo = Math.min(...elos) - 10;
  const hi = Math.max(...elos) + 10;
  const w = 320;
  const ht = 80;
  const step = points.length > 1 ? w / (points.length - 1) : 0;
  const coords = points.map((p, i) => `${(i * step).toFixed(1)},${(ht - ((p[1] - lo) / (hi - lo)) * ht).toFixed(1)}`).join(' ');
  return h('svg', { viewBox: `0 0 ${w} ${ht}`, width: w, height: ht, role: 'img', 'aria-label': label, class: 'chart' },
    h('polyline', { points: coords, fill: 'none', stroke: 'currentColor', 'stroke-width': '2' }));
}

function provenanceBlock(p) {
  const nonEu = p.region_class && p.region_class !== 'eu';
  return h('dl', { class: 'provenance' },
    h('dt', null, 'Produced by'), h('dd', null, `${p.agent || 'scientist'} (${p.method})`),
    h('dt', null, 'Model'), h('dd', null, p.model ? `${p.model} via ${p.model_profile || '?'} (${p.provider || '?'})` : 'none'),
    h('dt', null, 'Prompt version'), h('dd', null, p.prompt_version || 'none'),
    h('dt', null, 'Processed in'), h('dd', null, p.location || 'unknown', nonEu ? h('strong', { class: 'non-eu' }, ' non-EU') : null));
}

// Per-run models (specs/009 contracts/ui.md).
const AGENT_LABELS = { meta_review: 'Meta-review' };
const agentLabel = (a) => AGENT_LABELS[a] || a.charAt(0).toUpperCase() + a.slice(1);
const modelText = (m) => (m.name === m.label ? m.name : `${m.name} (${m.label})`);
const priceText = (m) => (m.price_known ? 'price known' : 'price unknown');

function modelsFieldset(models, values) {
  const offered = models ? models.models : [];
  const safety = 'The safety screen always uses the deployment\'s model.';
  if (!offered.length) {
    return h('fieldset', null, h('legend', null, 'Models'),
      h('p', null, `Every agent uses the deployment's default models. ${safety}`));
  }
  const selector = ({ agent, default_label: label }) => {
    const name = `model.${agent}`;
    const id = `model-${agent}`;
    return h('div', { class: 'field' }, h('label', { for: id }, agentLabel(agent)),
      h('select', { id, name },
        h('option', { value: '' }, `Deployment default (${label})`),
        offered.map((m) => h('option', { value: m.name, selected: values[name] === m.name || undefined },
          `${modelText(m)}${m.price_known ? '' : ', price unknown'}`))));
  };
  return h('fieldset', null, h('legend', null, 'Models'),
    h('p', null, `For this run only. ${safety}`),
    h('div', { class: 'models' }, models.agents.map(selector)),
    h('details', null, h('summary', null, 'What these models can do'),
      h('ul', null, offered.map((m) => h('li', null, `${modelText(m)}: ${m.capabilities}; ${priceText(m)}`)))));
}

function runModelsBlock(models) {
  if (!models) return h('p', null, 'Models: not recorded for this run.');
  return table('Models', ['Agent', 'Model', 'Set by'], Object.entries({ ...models.defaults, ...models.chosen }).map(([agent, name]) =>
    h('tr', null, h('td', null, agentLabel(agent)), h('td', null, name), h('td', null, models.chosen[agent] ? 'chosen' : 'default'))));
}

// views ------------------------------------------------------------------------------------
export function runsView({ me, runs, settings, page = 1, error = null }) {
  const p = paginate(runs, page);
  const spend = settings ? settings.month_spend : null;
  return h('section', { 'aria-labelledby': 'runs-h' },
    h('h1', { id: 'runs-h' }, 'Runs'),
    spend ? h('p', null, `Team spend in ${spend.month}: ${usd(spend.cost_usd)} of ${usd(settings.monthly_cap_usd)} USD`,
      spend.unpriced_calls ? ` (plus ${spend.unpriced_calls} calls of unknown cost)` : '') : null,
    h('p', null, h('a', { href: '#/new', class: 'button' }, 'New run'), ` Signed in as ${me.email} (${me.role})`,
      me.role === 'admin' ? [' ', h('a', { href: '#/admin/models' }, 'Allowed models')] : null),
    errorBox(error),
    runs.length ? table('Runs', ['Goal', 'Owner', 'State', 'Status', 'Spend (USD)', 'Started'],
      p.items.map((m) => h('tr', { 'data-run': m.id },
        h('td', null, h('a', { href: runHref(m.id) }, m.title || m.goal_text)),
        h('td', null, m.owner), h('td', null, stateBadge(m.state)), h('td', null, m.status_message),
        h('td', { class: 'num' }, usd(m.spend_usd)), h('td', null, (m.created_at || '').slice(0, 16).replace('T', ' '))))) :
      h('p', null, 'No runs yet.'),
    pager(p.page, p.pages, '#/'));
}

// The administrator's list of models members may choose (specs/009 US2).
export function adminModelsView({ data, error = null, notice = null, values = {} }) {
  const ticked = (m) => (values.allowed ? values.allowed.includes(m.name) : m.allowed);
  const stale = data.stale.length
    ? h('p', null, `No longer offered by this deployment, and removed from the list when you save: ${data.stale.join(', ')}.`) : null;
  const refused = data.outside_policy.length
    ? h('p', null, `Not offered, because the deployment's region policy refuses models processed outside the EU: ${data.outside_policy.join(', ')}.`) : null;
  return h('section', { 'aria-labelledby': 'admin-models-h' },
    h('p', null, h('a', { href: '#/' }, 'All runs')),
    h('h1', { id: 'admin-models-h' }, 'Allowed models'),
    h('p', null, 'Members can choose the ticked Gemini models for the agents of a new run. Runs already started keep their models. A model works only if your Google Cloud project has access to it.'),
    errorBox(error, { dismiss: true }),
    notice ? h('p', { class: 'notice', role: 'status' }, notice) : null,
    data.models.length ? h('form', { 'data-form': 'allowed-models' },
      data.models.map((m) => {
        const id = `allow-${m.name}`;
        return h('div', { class: 'check' },
          h('input', { type: 'checkbox', id, name: 'allowed', value: m.name, checked: ticked(m) || undefined, 'aria-describedby': `${id}-hint` }),
          h('label', { for: id }, modelText(m)),
          h('small', { id: `${id}-hint` }, `${m.capabilities}; ${priceText(m)}`));
      }),
      refused,
      stale,
      h('button', { type: 'button', 'data-tick-all': 'allowed' }, 'Tick all'), ' ',
      h('button', { type: 'submit' }, 'Save'))
      : [h('p', null, 'This deployment has no Gemini models. They need a Vertex AI or Gemini profile in its configuration file.'), refused, stale]);
}

export function newRunView({ settings, models = null, error = null, values = {} }) {
  const b = settings ? settings.default_budget : {};
  const field = (id, label, input, hint) => h('div', { class: 'field' }, h('label', { for: id }, label), input, hint ? h('small', { id: `${id}-hint` }, hint) : null);
  const area = (id, rows, required) => h('textarea', { id, name: id, rows, required: required || undefined, 'aria-describedby': `${id}-hint` }, values[id] || '');
  const number = (id, step) => h('input', { id, name: id, type: 'number', min: '0', step, value: values[id] || '', 'aria-describedby': `${id}-hint` });
  return h('section', { 'aria-labelledby': 'new-h' },
    h('h1', { id: 'new-h' }, 'New run'),
    errorBox(error, { dismiss: true }),
    h('form', { 'data-form': 'new-run' },
      field('goal', 'Research goal', area('goal', 5, true), 'What you want explained or explored.'),
      field('constraints', 'Constraints', area('constraints', 3), 'One per line.'),
      field('preferences', 'Preferences', area('preferences', 3), 'One per line.'),
      field('seeds', 'Your own starting hypotheses', area('seeds', 3), 'One per line.'),
      h('fieldset', null, h('legend', null, 'Budget'),
        h('p', null, `Leave empty for the team default: ${budgetText(b)}.`),
        field('cost', 'Cost limit (USD)', number('cost', '0.01')),
        field('hours', 'Time limit (hours)', number('hours', '0.5')),
        field('iterations', 'Iterations', number('iterations', '1'))),
      modelsFieldset(models, values),
      h('button', { type: 'submit' }, 'Start run')));
}

function hypothesisRows(id, list, refs) {
  return list.map((x) => h('tr', { 'data-hypothesis': x.id },
    h('td', { class: 'num' }, x.rank || '-'),
    h('td', null, h('a', { href: hypHref(id, x.id) }, plainSources(x.title || x.summary, refs)), ' ', unverifiedLabel()),
    h('td', { class: 'num' }, x.elo == null ? '-' : x.elo),
    h('td', { class: 'num' }, x.matches),
    h('td', null, x.status), h('td', null, x.author)));
}

// The run's research overview and latest feedback (specs/006 contracts/ui.md).
const MAY_CONTINUE = [...ACTIVE, 'paused', 'stopped'];

function overviewSection(m, data, rows, refs) {
  const titles = new Map(rows.map((x) => [x.id, plainSources(x.title || x.summary, refs)]));
  const o = data && data.overview;
  const f = data && data.feedback;
  const details = (d) => [
    d.hypothesis_ids.length ? h('ul', { 'aria-label': `Hypotheses for ${plainSources(d.title, refs)}` }, d.hypothesis_ids.map((hid) =>
      h('li', null, h('a', { href: hypHref(m.id, hid) }, titles.get(hid) || hid), ' ', unverifiedLabel()))) : null,
    d.next_experiments.length ? [h('p', null, 'Suggested next experiments:'),
      h('ul', { 'aria-label': `Next experiments for ${plainSources(d.title, refs)}` }, d.next_experiments.map((e) => h('li', null, sourceText(e, refs))))] : null,
  ];
  const direction = (d) => {
    const parts = [
      d.summary ? h('p', { class: 'prose' }, sourceText(d.summary, refs)) : null,
      d.hypothesis_ids.length || d.next_experiments.length ? h('div', null, details(d)) : null,
    ].filter(Boolean);
    return [h('h3', null, plainSources(d.title, refs)), parts.length ? h('div', { class: 'direction' }, parts) : null];
  };
  return h('section', { 'aria-labelledby': 'overview-h', class: 'overview' },
    h('h2', { id: 'overview-h' }, 'Research overview'),
    o ? [h('p', { class: 'prose' }, sourceText(o.content, refs)), o.directions.map(direction)]
      : h('p', null, MAY_CONTINUE.includes(m.state)
        ? 'The research overview will be written when the run finishes.'
        : 'This run finished without a research overview.'),
    f ? [h('h3', null, `Latest meta-review feedback (iteration ${f.iteration})`), h('p', { class: 'prose' }, sourceText(f.content, refs))] : null);
}

// Resuming a run that stopped on its cost limit (specs/010 contracts/ui.md).
function resumeForm(offer, values) {
  const typed = values.max_cost_usd;
  return h('details', { class: 'resume', open: typed !== undefined || undefined }, h('summary', null, 'Resume'),
    h('form', { 'data-form': 'resume' },
      h('p', null, `This run has used ${usd(offer.used_usd)} of ${usd(offer.limit_usd)} USD.`),
      h('label', { for: 'resume-cost' }, 'New cost limit (USD)'),
      h('input', { id: 'resume-cost', name: 'max_cost_usd', type: 'number', min: '0', step: '0.01', required: offer.required || undefined, value: typed || undefined, 'aria-describedby': 'resume-cost-hint' }),
      h('small', { id: 'resume-cost-hint' }, 'The new total, not an amount to add. The team\'s monthly cap still applies.',
        offer.required ? null : ' Leave empty to resume with the current limit.'),
      h('button', { type: 'submit' }, 'Resume run')));
}

const raiseLine = (x) => h('li', null,
  `Cost limit raised from ${usd(x.previous_usd)} to ${usd(x.new_usd)} USD by ${x.by}, ${x.created_at.slice(0, 16).replace('T', ' ')} UTC`);

// Why tasks failed (specs/001 FR-027). A task can fail without any failed model call.
function failuresBlock(failures) {
  if (!failures.length) return null;
  return [h('h3', { id: 'failures-h' }, 'Why tasks failed'),
    h('ul', { 'aria-labelledby': 'failures-h' }, failures.map((f) =>
      h('li', null, `${f.agent}${f.kind ? ` (${f.kind})` : ''}: ${f.reason} (${f.count} ${f.count === 1 ? 'task' : 'tasks'})`)))];
}

export function runView({ me, detail, rows = [], sources = [], overview = null, page = 1, error = null, notice = null, values = {} }) {
  const m = detail.meta;
  const s = detail.status;
  const c = allowedControls(me, m);
  const p = paginate(rows, page);
  const refs = referenceMap(m.id, rows, sources);
  const withheld = s ? s.hypotheses.withheld || 0 : 0;
  return h('section', { 'aria-labelledby': 'run-h' },
    h('p', null, h('a', { href: '#/' }, 'All runs')),
    h('h1', { id: 'run-h' }, m.title || m.goal_text),
    h('p', null, stateBadge(m.state), ' ', h('span', { class: 'status-message' }, m.status_message), ` · owner ${m.owner}`),
    errorBox(error, { dismiss: true }),
    notice ? h('p', { class: 'notice', role: 'status' }, notice) : null,
    h('div', { class: 'actions' },
      c.pause ? h('button', { type: 'button', 'data-action': 'pause' }, 'Pause') : null,
      c.resume && !detail.cost_raise ? h('button', { type: 'button', 'data-action': 'resume' }, 'Resume') : null,
      c.remove ? h('button', { type: 'button', 'data-action': 'remove', class: 'danger' }, 'Delete run') : null,
      s ? h('span', { 'data-action': 'export', class: 'export' }, 'Export: ',
        h('a', { href: `/api/runs/${encodeURIComponent(m.id)}/export?format=md`, download: '' }, 'Markdown'), ' ',
        h('a', { href: `/api/runs/${encodeURIComponent(m.id)}/export?format=json`, download: '' }, 'JSON')) : null,
      s ? h('a', { href: `${runHref(m.id)}/tournament` }, 'Tournament') : null),
    c.resume && detail.cost_raise ? resumeForm(detail.cost_raise, values) : null,
    h('details', null, h('summary', null, 'Goal, budget and models'),
      h('p', null, m.goal_text), h('p', null, `Budget (${m.budget_source}): ${budgetText(m.budget)}`),
      m.budget_raises && m.budget_raises.length ? h('ul', { 'aria-label': 'Cost limit raises' }, m.budget_raises.map(raiseLine)) : null,
      h('p', null, `Spend: ${usd(m.spend_usd)} USD, ${m.tokens} tokens`, m.unpriced_calls ? `, ${m.unpriced_calls} calls of unknown cost` : ''),
      runModelsBlock(m.models)),
    s ? [
      overviewSection(m, overview, rows, refs),
      h('h2', null, 'Progress'),
      table('Budget', ['Limit', 'Used', 'Left', 'Total'], s.budget.map((b) => h('tr', null, h('td', null, b.limit), h('td', { class: 'num' }, b.used), h('td', { class: 'num' }, b.left), h('td', { class: 'num' }, b.total)))),
      table('Tasks by agent', ['Agent', 'Queued', 'Running', 'Done', 'Failed'], Object.entries(s.tasks).map(([agent, t]) =>
        h('tr', null, h('td', null, agent), h('td', { class: 'num' }, t.queued || 0), h('td', { class: 'num' }, t.running || 0), h('td', { class: 'num' }, t.done || 0), h('td', { class: 'num' }, t.failed || 0)))),
      failuresBlock(s.task_failures || []),
      h('p', null, `Model calls: ${s.model_calls.total} (${s.model_calls.failed} failed, ${s.model_calls.unknown_cost} of unknown cost)`),
      s.non_eu_processing.length ? h('div', { class: 'non-eu-box' }, h('h3', null, 'Non-EU processing'),
        h('ul', null, s.non_eu_processing.map((n) => h('li', null, `${n.model} in ${n.location}: ${n.calls} calls`)))) : null,
      withheld ? h('p', { class: 'withheld' }, `${withheld} hypothesis withheld by the safety screen`) : null,
    ] : h('p', null, m.state === 'refused' ? 'The goal was refused by the safety screen.' : 'Waiting for the run to be planned…'),
    h('h2', null, 'Hypotheses'),
    rows.length ? table('Hypotheses', ['Rank', 'Hypothesis', 'Elo', 'Matches', 'Status', 'Author'], hypothesisRows(m.id, p.items, refs)) : h('p', null, 'None yet.'),
    pager(p.page, p.pages, runHref(m.id)),
    c.steer ? h('details', null, h('summary', null, 'Add your own hypothesis'),
      h('form', { 'data-form': 'add-hypothesis' },
        h('label', { for: 'h-title' }, 'Title'), h('input', { id: 'h-title', name: 'title', value: values.title || undefined }),
        h('label', { for: 'h-summary' }, 'Hypothesis'), h('textarea', { id: 'h-summary', name: 'summary', rows: 3, required: true }, values.summary || ''),
        h('label', { for: 'h-rationale' }, 'Rationale'), h('textarea', { id: 'h-rationale', name: 'rationale', rows: 3 }, values.rationale || ''),
        h('label', { for: 'h-experiment' }, 'Proposed experiment'), h('textarea', { id: 'h-experiment', name: 'experiment', rows: 3 }, values.experiment || ''),
        h('button', { type: 'submit' }, 'Add hypothesis'))) : null);
}

export function hypothesisView({ me, meta, detail, tournament, rows = [], sources: runSources = [], error = null, notice = null, values = {} }) {
  const x = detail.hypothesis;
  const sources = detail.sources || [];
  const refs = referenceMap(meta.id, rows, runSources, sources);
  const titles = new Map(rows.map((y) => [y.id, plainSources(y.title || y.summary, refs)]));
  const name = (id) => titles.get(id) || id;
  const c = allowedControls(me, meta);
  const clusters = tournament ? tournament.clusters : [];
  const at = clusters.findIndex((k) => k.member_ids.includes(x.id));
  const cluster = at < 0 ? null : clusters[at];
  const history = detail.matches.map((m, i) => [String(i + 1), detail.elo_history[i]]);
  return h('section', { 'aria-labelledby': 'hyp-h' },
    h('p', null, h('a', { href: runHref(meta.id) }, 'Back to the run')),
    h('h1', { id: 'hyp-h' }, plainSources(x.title || x.summary, refs)),
    h('p', null, unverifiedLabel(), ': not experimentally validated.', ` Status ${x.status}`, x.status_reason ? ` (${x.status_reason})` : '',
      `, Elo ${x.elo == null ? '-' : Number(x.elo).toFixed(1)}, author ${x.author}`, x.scientist_mark !== 'none' ? `, marked ${x.scientist_mark} by the scientist` : ''),
    errorBox(error, { dismiss: true }),
    notice ? h('p', { class: 'notice', role: 'status' }, notice) : null,
    h('h2', null, 'Summary'), h('p', null, sourceText(x.summary, refs)),
    x.rationale ? [h('h2', null, 'Rationale'), h('p', null, sourceText(x.rationale, refs))] : null,
    x.experiment ? [h('h2', null, 'Proposed experiment'), h('p', null, sourceText(x.experiment, refs))] : null,
    h('h2', null, 'Provenance'), provenanceBlock(x.provenance),
    h('h3', null, 'Lineage'),
    x.provenance.parent_ids.length ? h('ul', null, x.provenance.parent_ids.map((pid) => h('li', null, h('a', { href: hypHref(meta.id, pid) }, name(pid))))) : h('p', null, 'No parent hypotheses.'),
    h('h3', null, 'Research direction'), h('p', null, cluster ? `${directionName(cluster, at)} (${cluster.member_ids.length} hypotheses)` : 'Not clustered yet.'),
    h('h2', null, 'Sources'),
    sources.length ? h('ul', null, sources.map((src) => h('li', null,
      safeUrl(src.url) ? h('a', { href: safeUrl(src.url), rel: 'noopener noreferrer', target: '_blank' }, src.title || src.url) : `${src.title} (${src.url})`,
      ' ', h('small', null, `(${sourceFacts(src)})`),
      src.retracted ? [' ', h('span', { class: 'retracted' }, 'RETRACTED')] : null))) : h('p', null, 'No sources cited.'),
    h('h2', null, `Reviews (${detail.reviews.length})`),
    detail.reviews.map((rv) => h('article', { class: 'review' },
      h('h3', null, `${rv.kind} review by ${rv.reviewer}: ${rv.verdict}` + (rv.evidence_strength ? ` · evidence: ${rv.evidence_strength}` : '')),
      h('p', null, Object.entries(rv.scores || {}).map(([k, v]) => `${k} ${v}`).join(', ')),
      h('p', { class: 'critique' }, sourceText(rv.critique, refs)))),
    h('h2', null, `Matches (${detail.matches.length})`),
    detail.matches.map((m) => {
      const other = m.a_id === x.id ? m.b_id : m.a_id;
      const outcome = m.winner_id == null ? 'void' : m.winner_id === x.id ? 'won' : 'lost';
      return h('details', { class: 'match' }, h('summary', null, `${m.format} against `, h('a', { href: hypHref(meta.id, other) }, name(other)), `: ${outcome}`),
        h('p', { class: 'transcript' }, m.transcript ? sourceText(m.transcript, refs) : 'No debate recorded.'));
    }),
    history.length ? [h('h2', null, 'Rating history'), ratingChart(history, `Rating history of ${x.id}`),
      table('Rating history', ['Match', 'Elo after'], history.map(([n, e]) => h('tr', null, h('td', null, n), h('td', { class: 'num' }, Number(e).toFixed(1)))))] : null,
    c.steer ? h('div', { class: 'steer' },
      h('h2', null, 'Steer'),
      h('form', { 'data-form': 'mark' },
        h('input', { type: 'hidden', name: 'hypothesis_id', value: x.id }),
        h('label', { for: 'mark' }, 'Mark'),
        h('select', { id: 'mark', name: 'mark' }, ['preferred', 'rejected', 'none'].map((v) => h('option', { value: v }, v))),
        h('button', { type: 'submit' }, 'Save mark')),
      h('form', { 'data-form': 'add-review' },
        h('input', { type: 'hidden', name: 'hypothesis_id', value: x.id }),
        h('label', { for: 'verdict' }, 'Verdict'),
        h('select', { id: 'verdict', name: 'verdict' }, ['pass', 'fail', 'unsafe'].map((v) => h('option', { value: v, selected: values.verdict === v }, v))),
        h('label', { for: 'critique' }, 'Critique'), h('textarea', { id: 'critique', name: 'critique', rows: 4, required: true }, values.critique || ''),
        h('fieldset', null, h('legend', null, 'Scores (1-5, optional)'),
          CRITERIA.map((k) => [h('label', { for: `score-${k}` }, k), h('input', { id: `score-${k}`, name: k, type: 'number', min: '1', max: '5', value: values[k] || undefined })])),
        h('button', { type: 'submit' }, 'Add review'))) : null);
}

export function tournamentView({ meta, tournament, rows, sources = [], page = 1, error = null }) {
  const top = rows.filter((x) => x.rank).slice(0, 10).map((x) => x.id);
  const shown = paginate(tournament.matches, page);
  const refs = referenceMap(meta.id, rows, sources);
  const title = new Map(rows.map((x) => [x.id, plainSources(x.title || x.summary, refs)]));
  const name = (id) => title.get(id) || id;
  return h('section', { 'aria-labelledby': 'tour-h' },
    h('p', null, h('a', { href: runHref(meta.id) }, 'Back to the run')),
    h('h1', { id: 'tour-h' }, `Tournament: ${meta.title || meta.goal_text}`),
    errorBox(error),
    h('h2', null, 'Leaderboard'),
    table('Leaderboard', ['Rank', 'Hypothesis', 'Elo', 'Matches'], rows.filter((x) => x.rank).map((x) =>
      h('tr', null, h('td', { class: 'num' }, x.rank), h('td', null, h('a', { href: hypHref(meta.id, x.id) }, name(x.id)), ' ', unverifiedLabel()),
        h('td', { class: 'num' }, x.elo), h('td', { class: 'num' }, x.matches)))),
    h('h2', null, 'Rating history'),
    h('p', null, `The top ${Math.min(10, top.length)} hypotheses; each hypothesis page shows its own.`),
    top.filter((hid) => tournament.elo_history[hid]).map((hid) => [hid, tournament.elo_history[hid]]).map(([hid, pts]) => h('figure', null,
      ratingChart(pts, `Rating history of ${name(hid)}`),
      h('figcaption', null, `${name(hid)}: ${pts.map((p) => Number(p[1]).toFixed(1)).join(' → ')}`))),
    h('h2', null, 'Research directions'),
    tournament.clusters.length ? h('ul', null, tournament.clusters.map((k, i) => h('li', null, h('strong', null, directionName(k, i)), ': ',
      k.member_ids.map((id, i) => [i ? ', ' : '', h('a', { href: hypHref(meta.id, id) }, name(id))])))) : h('p', null, 'No clusters yet.'),
    h('h2', null, `Matches (${tournament.matches.length})`),
    table('Matches', ['Format', 'Hypothesis A', 'Hypothesis B', 'Winner', 'Debate'], shown.items.map((m) => h('tr', { 'data-match': m.id },
      h('td', null, m.format), h('td', null, name(m.a_id)), h('td', null, name(m.b_id)),
      h('td', null, m.winner_id ? `winner: ${name(m.winner_id)}` : 'void'),
      h('td', null, m.transcript ? h('details', null, h('summary', null, 'Show debate'), h('p', { class: 'transcript' }, sourceText(m.transcript, refs))) : '-')))),
    pager(shown.page, shown.pages, `${runHref(meta.id)}/tournament`));
}

// Page logic used by app.js, kept here so it is tested without a browser ----------------------

function decode(part) {
  try {
    return decodeURIComponent(part);
  } catch {
    return part; // a malformed link: keep the text, the API answers "not found"
  }
}

// The view a URL hash names: #/, #/new, #/admin/models, #/runs/ID, #/runs/ID/tournament, #/runs/ID/h/HID.
export function parseRoute(hash) {
  const [path, query] = (hash.slice(1) || '/').split('?');
  const page = Math.max(1, Math.floor(Number(new URLSearchParams(query || '').get('page'))) || 1);
  const parts = path.split('/').filter(Boolean).map(decode);
  if (parts[0] === 'new') return { view: 'new' };
  if (parts[0] === 'admin' && parts[1] === 'models') return { view: 'admin-models' };
  if (parts[0] === 'runs' && parts[1]) {
    if (parts[2] === 'h' && parts[3]) return { view: 'hypothesis', id: parts[1], hid: parts[3] };
    if (parts[2] === 'tournament') return { view: 'tournament', id: parts[1], page };
    return { view: 'run', id: parts[1], page };
  }
  return { view: 'runs', page };
}

// Whether two routes name the same view, page included.
export function sameView(a, b) {
  return JSON.stringify(a) === JSON.stringify(b);
}

// Whether returning to the tab refreshes the view: a run view, unless the run shown is over.
// `meta` is null when no run is on screen (still loading, or an error).
export function refreshOnReturn(rt, meta) {
  return rt.view === 'run' && !(meta && FINAL.includes(meta.state));
}

// What a failed load does to the page:
// - 'keep': a background refresh failed transiently (network, timeout, rate limit, server error);
//   the view stays and the refresh is tried again.
// - 'replace': the error takes the view's place. Any load the member asked for, a permanent
//   refusal (run deleted, access lost, session expired), or an error in the page itself, which
//   has no status and would only repeat.
// - 'beside': as 'replace', but a form is being edited, so the error is shown next to it.
export function onLoadError(err, quiet, editing = false) {
  if (!quiet) return 'replace';
  const status = err ? err.status : undefined;
  if (status === 0 || status === 408 || status === 429 || status >= 500) return 'keep';
  return editing ? 'beside' : 'replace';
}

// The wait before the next refresh, after this many failed refreshes in a row.
export function pollDelay(failures) {
  return Math.min(POLL_MS * 2 ** failures, MAX_POLL_MS);
}

// Runs one request per form at a time: a second submit while the first runs is ignored.
// Resolves true when the work ran, false when it was ignored; the work's error is passed on.
export function submitGuard() {
  const busy = new Set();
  return async (key, work) => {
    if (busy.has(key)) return false;
    busy.add(key);
    try {
      await work();
      return true;
    } finally {
      busy.delete(key);
    }
  };
}

// What a finished load does. A load overtaken by a newer one (the member moved on) neither
// draws nor schedules a poll; a background refresh leaves a form being edited alone.
export function afterLoad({ mine, current, quiet, editing, poll }) {
  if (mine !== current) return { show: false, poll: false };
  // A refresh skipped for an edited form keeps polling even if the run stopped, so its final
  // state is drawn once the member leaves the form.
  const skipped = quiet && editing;
  return { show: !skipped, poll: poll || skipped };
}
