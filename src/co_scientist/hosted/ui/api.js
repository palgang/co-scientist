// Client for the team API (specs/003 contracts/api.md). Every error becomes an ApiError with the
// API's code and message, so views can show the reason; an expired sign-in is SessionExpired.

export class ApiError extends Error {
  constructor(status, code, message, body = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.body = body;
  }
}

export class SessionExpired extends ApiError {
  constructor() {
    super(401, 'session_expired', 'Your session expired. Sign in again to continue.');
    this.name = 'SessionExpired';
  }
}

const enc = encodeURIComponent;

export function createApi(fetchImpl = globalThis.fetch.bind(globalThis), base = '') {
  async function request(method, path, body) {
    const init = { method, redirect: 'manual', credentials: 'same-origin', headers: { accept: 'application/json' } };
    if (body !== undefined) {
      init.headers['content-type'] = 'application/json';
      init.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetchImpl(base + path, init);
    } catch (err) {
      throw new ApiError(0, 'network', `The service could not be reached (${err.message}).`);
    }
    // IAP answers an expired session with a redirect to Google sign-in.
    if (response.type === 'opaqueredirect' || response.status === 401) throw new SessionExpired();
    if (response.status === 204) return null;
    const isJson = (response.headers.get('content-type') || '').includes('application/json');
    let data = null;
    try {
      if (isJson) data = await response.json();
    } catch (err) {
      // The answer was cut short. A refusal still has its status; a success has lost its content.
      if (response.ok) throw new ApiError(0, 'network', `The service's answer could not be read (${err.message}).`);
    }
    if (!response.ok) {
      const code = (data && data.error) || `http_${response.status}`;
      const message = (data && data.message) || `The request failed (HTTP ${response.status}).`;
      throw new ApiError(response.status, code, message, data || {});
    }
    return data;
  }

  return {
    me: () => request('GET', '/api/me'),
    settings: () => request('GET', '/api/settings'),
    models: () => request('GET', '/api/models'),
    adminModels: () => request('GET', '/api/admin/models'),
    allowModels: (allowed) => request('PUT', '/api/admin/models', { allowed }),
    runs: () => request('GET', '/api/runs'),
    run: (id) => request('GET', `/api/runs/${enc(id)}`),
    createRun: (body) => request('POST', '/api/runs', body),
    hypotheses: (id, all = false) => request('GET', `/api/runs/${enc(id)}/hypotheses${all ? '?all=true' : ''}`),
    hypothesis: (id, hid) => request('GET', `/api/runs/${enc(id)}/hypotheses/${enc(hid)}`),
    tournament: (id) => request('GET', `/api/runs/${enc(id)}/tournament`),
    sources: (id) => request('GET', `/api/runs/${enc(id)}/sources`),
    overview: (id) => request('GET', `/api/runs/${enc(id)}/overview`),
    steer: (id, action, payload) => request('POST', `/api/runs/${enc(id)}/steer`, { action, payload }),
    pause: (id) => request('POST', `/api/runs/${enc(id)}/pause`),
    resume: (id, body) => request('POST', `/api/runs/${enc(id)}/resume`, body),
    remove: (id) => request('DELETE', `/api/runs/${enc(id)}`),
  };
}
