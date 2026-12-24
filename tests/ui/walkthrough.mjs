// Manual walkthrough of the web UI in a real browser (specs/004 T019); not part of CI.
// Usage: node tests/ui/walkthrough.mjs http://127.0.0.1:8080 [screenshot-dir]
// Expects a running API with at least one completed run, signed in as the run's owner.
import { createRequire } from 'node:module';
// require() honours NODE_PATH, so a globally installed Playwright works: NODE_PATH=$(npm root -g)
const { chromium } = createRequire(import.meta.url)('playwright');
import { mkdirSync } from 'node:fs';

const base = process.argv[2] || 'http://127.0.0.1:8080';
const out = process.argv[3] || 'walkthrough';
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2 });
const errors = [];
page.on('pageerror', (e) => errors.push(String(e)));
// The browser logs every failed response; those this script fakes below are expected.
let faking = false;
page.on('console', (m) => {
  if (m.type() === 'error' && !(faking && m.text().startsWith('Failed to load resource'))) errors.push(m.text());
});
const shot = (name) => page.screenshot({ path: `${out}/${name}.png`, fullPage: true });
const step = (msg) => console.log(`✓ ${msg}`);

await page.goto(`${base}/`);
await page.getByRole('heading', { name: 'Runs' }).waitFor();
await shot('1-runs'); step('run list');

await page.getByRole('link', { name: 'New run' }).click();
await page.getByLabel('Research goal').waitFor();
await shot('2-new-run'); step('new-run form');
await page.getByLabel('Research goal').fill('How does root suberin respond to drought?');
await page.getByLabel('Constraints').fill('Wheat only\nField-relevant conditions');
await page.getByLabel('Iterations').fill('1');
await page.getByRole('button', { name: 'Start run' }).click();
await page.getByText('Waiting for the run to be planned').waitFor();
await page.getByRole('button', { name: 'Pause' }).waitFor();
await page.locator('summary', { hasText: 'Add your own hypothesis' }).click();
await shot('2b-submitted'); step('submitted a goal and landed on its progress view');

// Error handling (contracts/ui.md). The run stays queued, so its view refreshes every 3 s.
const check = (ok, msg) => { if (!ok) throw new Error(msg); };
const fake = (url, status, message) => page.route(url, (route) => route.fulfill({
  status, contentType: 'application/json', body: JSON.stringify({ error: 'faked', message }),
}));
const runUrl = page.url();
const runApi = `${base}/api/runs/${runUrl.split('/').pop()}`;
const refreshed = () => page.waitForResponse((res) => res.url() === runApi);
const alert = page.getByRole('alert');
const live = page.locator('#live');
const idea = page.getByLabel('Hypothesis', { exact: true });
const openForm = () => page.locator('summary', { hasText: 'Add your own hypothesis' }).click();
faking = true;

await fake(`${runApi}/steer`, 409, 'Refused for the walkthrough');
await idea.fill('Suberin lamellae thicken first');
await page.getByRole('button', { name: 'Add hypothesis' }).click();
await alert.getByText('Refused for the walkthrough').waitFor();
await refreshed(); await refreshed();
check(await alert.isVisible(), 'the refusal disappeared on a background refresh');
await shot('2c-refused');
await alert.getByRole('button', { name: 'Dismiss' }).click();
await refreshed(); await refreshed();
check((await alert.count()) === 0, 'the dismissed refusal came back');
check((await idea.inputValue()) === 'Suberin lamellae thicken first', 'dismissing lost the typed text');
await page.unroute(`${runApi}/steer`); step('a refusal stays until dismissed, and keeps the typed text');

let release;
const held = new Promise((done) => { release = done; });
await page.route(`${runApi}/pause`, async (route) => {
  await held;
  await route.fulfill({ status: 409, contentType: 'application/json', body: '{"error":"faked","message":"Too late"}' });
});
await page.getByRole('button', { name: 'Pause' }).click();
await page.goto(`${base}/#/`);
await page.getByRole('heading', { name: 'Runs' }).waitFor();
release();
await live.getByText('Your last request did not go through: Too late').waitFor();
check(await page.getByRole('heading', { name: 'Runs' }).isVisible(), 'a late refusal replaced another view');
await page.unroute(`${runApi}/pause`); step('a refusal that arrives after moving on leaves the new view alone');

await page.goto(runUrl);
await page.getByRole('button', { name: 'Pause' }).waitFor();
await fake(runApi, 503, 'Service unavailable');
await live.getByText('Could not refresh').waitFor();
check(await page.getByRole('button', { name: 'Pause' }).isVisible(), 'a transient failure replaced the view');
await page.unroute(runApi);
await live.getByText('Could not refresh').waitFor({ state: 'detached' });
step('a transient failure keeps the view and recovers');

await openForm();
await idea.fill('Unsent text');
await fake(runApi, 404, 'The run was deleted');
await alert.getByText('This no longer exists').waitFor();
check((await idea.inputValue()) === 'Unsent text', 'a permanent error discarded the form being edited');
await shot('2d-error-beside-form'); step('a permanent error leaves the form being edited');
await page.unroute(runApi);
faking = false;

await page.goto(`${base}/#/`);
const completed = page.locator('tr[data-run]').filter({ hasText: 'Completed' }).first();
await completed.getByRole('link').click();
await page.getByRole('heading', { name: 'Hypotheses' }).waitFor();
if (!(await page.getByText('Unverified hypothesis').first().isVisible())) throw new Error('unverified label missing');
await shot('3-run'); step('run view');

await page.locator('tr[data-hypothesis] a').first().click();
await page.getByRole('heading', { name: 'Provenance' }).waitFor();
await shot('4-hypothesis'); step('hypothesis detail');

await page.getByRole('link', { name: 'Back to the run' }).click();
await page.getByRole('link', { name: 'Tournament' }).click();
await page.getByRole('heading', { name: 'Leaderboard' }).waitFor();
await shot('5-tournament'); step('tournament');

await page.keyboard.press('Tab');
const focused = await page.evaluate(() => document.activeElement && document.activeElement.textContent);
step(`keyboard focus reaches: ${focused}`);

await browser.close();
if (errors.length) { console.error('browser errors:', errors); process.exit(1); }
console.log(`screenshots in ${out}/`);
