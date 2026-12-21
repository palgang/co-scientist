// The single-page app: routing by URL hash, data loading, polling and event handling.
// All rendering is in render.js; strings become text nodes only.
import { createApi, ApiError } from './api.js';
import * as r from './render.js';

const api = createApi();
const SVG = new Set(['svg', 'polyline']);
const POLL_MS = 3000;
let me = null;
let timer = null;
let generation = 0;
const once = r.submitGuard();
// A refused request's error and typed values, kept on screen across background refreshes.
let sticky = {};

function toDom(node) {
  if (typeof node === 'string') return document.createTextNode(node);
  const el = SVG.has(node.tag)
    ? document.createElementNS('http://www.w3.org/2000/svg', node.tag)
    : document.createElement(node.tag);
  for (const [k, v] of Object.entries(node.attrs)) {
    if (v === undefined || v === null || v === false) continue;
    el.setAttribute(k, v === true ? '' : String(v));
  }
  if (node.tag === 'textarea') el.value = node.children.join('');
  else node.children.forEach((c) => el.appendChild(toDom(c)));
  return el;
}

function route() {
  return r.parseRoute(location.hash);
}

function announce(message) {
  document.getElementById('live').textContent = message;
}

function show(node) {
  const main = document.getElementById('main');
  main.replaceChildren(toDom(node));
}

// Returns the view and whether it should be refreshed; render() schedules the refresh only if
// this load is still the current one.
async function load(rt, extra = {}) {
  me = me || (await api.me());
  if (rt.view === 'new') return { node: r.newRunView({ settings: await api.settings(), ...extra }) };
  if (rt.view === 'runs') {
    const [runs, settings] = await Promise.all([api.runs(), api.settings()]);
    return { node: r.runsView({ me, runs, settings, page: rt.page, ...extra }) };
  }
  const detail = await api.run(rt.id);
  if (rt.view === 'run') {
    const [rows, sources, overview] = detail.status
      ? await Promise.all([api.hypotheses(rt.id, true), api.sources(rt.id), api.overview(rt.id)])
      : [[], [], null];
    return { node: r.runView({ me, detail, rows, sources, overview, page: rt.page, ...extra }), poll: r.shouldPoll(detail.meta) };
  }
  const [tournament, sources] = await Promise.all([api.tournament(rt.id), api.sources(rt.id)]);
  if (rt.view === 'tournament') {
    return { node: r.tournamentView({ meta: detail.meta, tournament, rows: await api.hypotheses(rt.id), sources, page: rt.page, ...extra }) };
  }
  const [hyp, rows] = await Promise.all([api.hypothesis(rt.id, rt.hid), api.hypotheses(rt.id, true)]);
  return { node: r.hypothesisView({ me, meta: detail.meta, detail: hyp, tournament, rows, sources, ...extra }) };
}

function schedule(rt) {
  clearTimeout(timer);
  const mine = generation;
  timer = setTimeout(() => {
    if (mine !== generation) return;
    if (document.visibilityState === 'visible') render(rt, {}, true);
    else schedule(rt);
  }, POLL_MS);
}

async function render(rt = route(), extra = {}, quiet = false) {
  const mine = quiet ? generation : ++generation;
  if (quiet) extra = sticky;
  else sticky = extra.error ? { error: extra.error, values: extra.values } : {};
  clearTimeout(timer);
  if (!quiet) announce('Loading…');
  const slow = quiet ? null : setTimeout(() => announce('Starting the service, this can take a few seconds…'), 1500);
  try {
    const { node, poll = false } = await load(rt, extra);
    // Keep what the member is typing: a poll does not replace a view with a form being edited.
    const editing = Boolean(document.activeElement && document.activeElement.closest('form'));
    const next = r.afterLoad({ mine, current: generation, quiet, editing, poll });
    if (next.poll) schedule(rt);
    if (!next.show) return;
    show(node);
    if (!quiet) announce('');
  } catch (err) {
    if (mine !== generation) return;
    if (r.onLoadError(err, quiet) === 'keep') {
      // A failed background refresh: keep what the member is reading and try again.
      announce(`Could not refresh: ${err.message || 'network error'}. Retrying.`);
      schedule(rt);
      return;
    }
    show(r.h('section', null, r.errorBox(err instanceof ApiError ? err : new ApiError(0, 'client', String(err)))));
    announce(err.message || 'Something went wrong');
  } finally {
    clearTimeout(slow);
  }
}

function fields(form) {
  return Object.fromEntries(new FormData(form).entries());
}

// `values` refills the form when the request is refused, so typed text is not lost.
async function act(promise, rt, notice, values = {}) {
  try {
    await promise;
    await render(rt, { notice });
    announce(notice);
  } catch (err) {
    await render(rt, { error: err, values });
  }
}

// Disables a form's buttons while its request runs; a second submit is ignored by `once`.
function busy(form, on) {
  form.querySelectorAll('button').forEach((b) => { b.disabled = on; });
  form.setAttribute('aria-busy', on ? 'true' : 'false');
}

async function submit(form) {
  const rt = route();
  const kind = form.dataset.form;
  const f = fields(form);
  if (kind === 'new-run') {
    try {
      const meta = await api.createRun(r.goalBody(f));
      location.hash = `#/runs/${encodeURIComponent(meta.id)}`;
    } catch (err) {
      show(r.newRunView({ settings: await api.settings().catch(() => null), error: err, values: f }));
      announce(err.message);
    }
    return;
  }
  // steerRequest runs inside the promise, so a malformed form is shown like a refused request.
  const send = Promise.resolve().then(() => {
    const { action, payload } = r.steerRequest(kind, f);
    return api.steer(rt.id, action, payload);
  });
  await act(send, rt, 'Sent. The run applies it at its next step.', f);
}

document.addEventListener('submit', async (ev) => {
  const form = ev.target.closest('form[data-form]');
  if (!form) return;
  ev.preventDefault();
  // A second submit while this form's request runs is ignored here, so only the submit that
  // ran releases the form.
  if (form.getAttribute('aria-busy') === 'true') return;
  busy(form, true);
  try {
    await once(`form:${form.dataset.form}`, () => submit(form));
  } finally {
    if (form.isConnected) busy(form, false);
  }
});

document.addEventListener('click', async (ev) => {
  const button = ev.target.closest('button[data-action]');
  if (!button) return;
  const rt = route();
  const action = button.dataset.action;
  if (action === 'reload') return location.reload();
  if (action === 'pause') {
    return once('pause', () => act(api.pause(rt.id), rt, 'Pause requested; in-flight tasks finish first.'));
  }
  if (action === 'resume') return once('resume', () => act(api.resume(rt.id), rt, 'Resumed.'));
  if (action === 'remove') {
    if (!window.confirm('Delete this run and all its data?')) return;
    await once('remove', async () => {
      try {
        await api.remove(rt.id);
        location.hash = '#/';
      } catch (err) {
        await render(rt, { error: err });
      }
    });
  }
});

window.addEventListener('hashchange', () => render());
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') {
    const rt = route();
    if (rt.view === 'run') render(rt, {}, true);
  }
});
render();
