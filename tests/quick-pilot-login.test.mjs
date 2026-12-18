import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const html = readFileSync(new URL('../src/jobmitra/templates/v12/pilot-login.html', import.meta.url), 'utf8');
const script = html.match(/<script nonce="[^"]+">([\s\S]*?)<\/script>/)[1];

async function submit(status, search = '') {
  const fields = { '#email': { value: 'example@example.test' }, '#secret': { value: 'synthetic' }, button: {}, p: {} };
  const form = { querySelector: selector => fields[selector] };
  const destinations = [];
  let count = 0;
  runInNewContext(script, {
    document: { querySelector: () => form },
    URLSearchParams,
    location: { search, replace: path => destinations.push(path) },
    fetch: async (path, options) => {
      count++;
      assert.equal(path, '/_pilot/login');
      assert.equal(options.method, 'POST');
      assert.equal(options.credentials, 'same-origin');
      assert.equal(options.redirect, 'error');
      assert.equal(options.headers['X-Jobmitra-UI'], '1');
      return { status, ok: status === 200 };
    }
  });
  await form.onsubmit({ preventDefault() {} });
  assert.equal(count, 1);
  assert.equal(fields['#secret'].value, '');
  return { destinations, error: fields.p.textContent };
}

test('expired tunnel session starts one GET without replay or a redirect loop', async () => {
  assert.deepEqual((await submit(401)).destinations, ['/_pilot/login?verify=1']);
  const denied = await submit(401, '?verify=1');
  assert.deepEqual(denied.destinations, []);
  assert.match(denied.error, /Cloudflare.*401/);
});

test('employee rejection, length and rate limits never trigger OTP renewal', async () => {
  for (const [status, message] of [[403, /403/], [422, /8–128/], [429, /five minutes/]]) {
    const denied = await submit(status);
    assert.deepEqual(denied.destinations, []);
    assert.match(denied.error, message);
  }
  assert.deepEqual((await submit(200, '?verify=1')).destinations, ['/workspace-v12/jobs']);
});
