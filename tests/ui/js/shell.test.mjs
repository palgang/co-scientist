// The page shell under the content security policy (specs/004 contracts/ui.md): inline code and
// styles would be blocked with nothing on screen to say so.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const html = readFileSync(new URL('../../../src/co_scientist/hosted/ui/index.html', import.meta.url), 'utf8');

// Everything in `page` the policy (default-src 'self') would block.
function blocked(page) {
  const found = [];
  for (const script of page.split(/<script\b/i).slice(1)) {
    const open = script.indexOf('>');
    const end = script.toLowerCase().indexOf('</script', open);
    const body = script.slice(open + 1, end < 0 ? undefined : end);
    if (!/\ssrc\s*=/i.test(script.slice(0, open)) || body.trim()) found.push('inline script');
  }
  if (/<style\b/i.test(page)) found.push('inline style');
  for (const [tag] of page.matchAll(/<[a-z][^>]*>/gi)) {
    if (/\sstyle\s*=/i.test(tag)) found.push('style attribute');
    if (/\son[a-z]+\s*=/i.test(tag)) found.push('event handler');
    if (/\s(?:src|href)\s*=\s*["']?\s*(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(tag)) found.push('other origin');
  }
  return found;
}

test('index.html has nothing the content security policy would block', () => {
  assert.deepEqual(blocked(html), []);
  assert.match(html, /<script type="module" src="\/ui\/app\.js"><\/script>/);
});

test('the check finds what the policy blocks', () => {
  assert.deepEqual(blocked('<script>go()</script>'), ['inline script']);
  assert.deepEqual(blocked('<script src="/ui/app.js">go()</script>'), ['inline script']);
  assert.deepEqual(blocked('<script src="/ui/app.js">go()</script\t\n bar>'), ['inline script']);
  assert.deepEqual(blocked('<style>p{}</style>'), ['inline style']);
  assert.deepEqual(blocked('<p style="color:red">'), ['style attribute']);
  assert.deepEqual(blocked('<body onload="go()">'), ['event handler']);
  assert.deepEqual(blocked('<a href="javascript:go()">'), ['other origin']);
  assert.deepEqual(blocked('<script src="//cdn.example/x.js"></script>'), ['other origin']);
});
