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
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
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
