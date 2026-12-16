import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const workbenchPath = join(
  __dirname,
  '..',
  '..',
  'astro-blog',
  'src',
  'components',
  'vue',
  'WorkbenchView.vue',
);
const source = readFileSync(workbenchPath, 'utf8');

test('session refresh does not pass a click event as the auth epoch', () => {
  assert.ok(
    source.includes('@click="fetchSessions()"'),
    'refresh handler must explicitly call fetchSessions without passing the click event',
  );
});

test('session refresh normalizes accidental non-numeric handler arguments', () => {
  assert.ok(
    source.includes('async function fetchSessions(epoch: unknown = authEpoch.value)'),
    'fetchSessions should accept an untrusted optional argument',
  );
  assert.ok(
    source.includes("const requestEpoch = typeof epoch === 'number' ? epoch : authEpoch.value"),
    'non-numeric click events must fall back to the current auth epoch',
  );
});

test('session loading only resets for the current request epoch', () => {
  assert.ok(
    source.includes(
      'if (requestEpoch === authEpoch.value) loadingSessions.value = false',
    ),
    'the loading state must always clear for the matching request epoch',
  );
});
