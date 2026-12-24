// API records shaped as workstream B's API returns them.
export const ADMIN = { email: 'boss@lab.eu', role: 'admin' };
export const ANN = { email: 'ann@lab.eu', role: 'member' };
export const BOB = { email: 'bob@lab.eu', role: 'member' };

export const meta = (over = {}) => ({
  id: 'hr_1', owner: 'ann@lab.eu', title: 'Explain drought and nitrate uptake', goal_text: 'Explain drought and nitrate uptake',
  state: 'running', status_message: 'running (segment 1)', spend_usd: 0.42, unpriced_calls: 0, tokens: 1000,
  budget: { max_cost_usd: 5, max_wall_clock_s: 28800, max_iterations: 3, max_tokens: null }, budget_source: 'default',
  created_at: '2026-12-20T10:00:00Z', segments: 1, ...over,
});

export const settings = {
  admins: ['boss@lab.eu'], monthly_cap_usd: 20, max_concurrent_runs: 3,
  default_budget: { max_cost_usd: 5, max_wall_clock_s: 28800, max_iterations: 3, max_tokens: null },
  month_spend: { month: '2026-12', cost_usd: 3.5, unpriced_calls: 1, tokens: 10 },
};

export const status = {
  run: { id: 'run_1', status: 'running', iteration: 1, stop_reason: null, status_message: '' },
  budget: [{ limit: 'cost (USD)', used: '0.42', left: '4.58', total: '5.00', fraction_used: '0.08' }],
  leaderboard: [{ rank: 1, id: 'hyp_a', elo: 1230.5, matches: 4, author: 'agent', scientist_mark: 'none', title: 'Suberin <b>shift</b>' }],
  hypotheses: { new: 1, reviewed: 0, ranked: 2, rejected: 0, withheld: 1 },
  tasks: { generation: { queued: 1, running: 1, done: 3, failed: 0, cancelled: 0 } },
  model_calls: { total: 12, failed: 0, unknown_cost: 0, by_agent: { generation: 12 } },
  non_eu_processing: [{ model: 'google/gemini-3-flash-preview', location: 'global', calls: 2 }],
};

export const rows = [
  { rank: 1, id: 'hyp_a', elo: 1230.5, matches: 4, status: 'ranked', author: 'agent', title: 'Suberin shift', summary: 'Suberin shifts uptake', status_reason: null },
  { rank: 2, id: 'hyp_b', elo: 1190, matches: 4, status: 'ranked', author: 'scientist', title: '', summary: 'My own idea', status_reason: null },
];

export const detail = {
  hypothesis: {
    id: 'hyp_a', run_id: 'run_1', title: 'Suberin shift', summary: 'Suberin shifts uptake', rationale: 'Because roots', experiment: 'Measure flux',
    citations: ['src_1'], author: 'agent', status: 'ranked', elo: 1230.5, matches_played: 2, scientist_mark: 'none', cluster_id: 'clu_1',
    provenance: { agent: 'evolution', method: 'combine', parent_ids: ['hyp_p'], source_ids: ['src_1'], model_profile: 'flash', provider: 'openai_compatible',
      model: 'google/gemini-3.7-flash', prompt_version: 'evolution_combine@3', location: 'global', region_class: 'non-eu' },
  },
  reviews: [{ id: 'rev_1', kind: 'initial', verdict: 'pass', scores: { novelty: 4 }, critique: 'Unverified claim: X [unverified]', reviewer: 'agent' }],
  matches: [
    { id: 'm1', a_id: 'hyp_a', b_id: 'hyp_b', format: 'debate', transcript: 'A argued...', winner_id: 'hyp_a', elo_before: [1200, 1200], elo_after: [1216, 1184], created_at: '2026-12-20T10:01:00Z' },
    { id: 'm2', a_id: 'hyp_c', b_id: 'hyp_a', format: 'single', transcript: '', winner_id: 'hyp_c', elo_before: [1200, 1216], elo_after: [1215, 1201], created_at: '2026-12-20T10:02:00Z' },
  ],
  elo_history: [1216, 1201],
  sources: [{ id: 'src_1', url: 'https://doi.org/10.1/x', title: 'Root paper' }],
};

export const tournament = {
  matches: detail.matches,
  elo_history: { hyp_a: [['2026-12-20T10:01:00Z', 1216], ['2026-12-20T10:02:00Z', 1201]], hyp_b: [['2026-12-20T10:01:00Z', 1184]] },
  clusters: [{ id: 'clu_1', label: 'Root barriers', member_ids: ['hyp_a', 'hyp_b'] }],
};

// GET /api/runs/{id}/overview (specs/006 contracts/api.md).
export const overview = {
  overview: {
    id: 'meta_o', run_id: 'run_1', iteration: 2, kind: 'overview',
    content: 'Roots <i>shift</i> barriers.\nSecond line.',
    directions: [
      { title: 'Root barriers', summary: 'Suberin and lignin', hypothesis_ids: ['hyp_a', 'hyp_b', 'hyp_gone'], next_experiments: ['Stain roots', 'Measure flux'] },
      { title: 'Signalling', summary: 'ABA cues', hypothesis_ids: [], next_experiments: [] },
    ],
  },
  feedback: { id: 'meta_f', run_id: 'run_1', iteration: 2, kind: 'feedback', content: 'Reviews favour barrier ideas.', directions: [] },
};

// GET /api/models and GET /api/admin/models (specs/009 contracts/api.md).
const AGENTS = ['supervisor', 'generation', 'reflection', 'ranking', 'proximity', 'evolution', 'meta_review'];
const flash = { name: 'flash', label: 'gemini-2.5-flash', capabilities: 'JSON output, tools, 1,048,576-token context', price_known: false };
const pro = { name: 'pro', label: 'gemini-3-pro <b>', capabilities: 'JSON schema output, 1,000,000-token context', price_known: true };
export const models = {
  agents: AGENTS.map((agent) => ({ agent, default: 'opus', default_label: 'claude-opus-5-5' })),
  models: [flash, pro],
};
export const adminModels = { models: [{ ...flash, allowed: true }, { ...pro, allowed: false }], stale: ['old-gemini'], outside_policy: ['gemini-3.1-pro-preview'] };
export const runModels = { chosen: { generation: 'flash' }, default_model: 'opus', defaults: Object.fromEntries(AGENTS.map((a) => [a, 'opus'])) };
