import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const workbenchSource = await readFile(
  new URL('../../astro-blog/src/components/vue/WorkbenchView.vue', import.meta.url),
  'utf8',
);

function functionBlock(startMarker, endMarker) {
  const start = workbenchSource.indexOf(startMarker);
  const end = workbenchSource.indexOf(endMarker, start + startMarker.length);
  assert.notEqual(start, -1, `missing ${startMarker}`);
  assert.notEqual(end, -1, `missing ${endMarker}`);
  return workbenchSource.slice(start, end);
}

test('background API 401 responses revalidate the session before showing login', () => {
  assert.ok(
    /function requestAuthenticationRevalidation\(\)[\s\S]{0,260}refreshAuthentication\(true\)/.test(workbenchSource),
    '401 recovery should verify the current token before clearing authentication',
  );

  for (const [startMarker, endMarker] of [
    ['async function fetchCapabilities', 'async function refreshAssetWorkspace'],
    ['async function fetchSessions', 'function handleShortcut'],
  ]) {
    const block = functionBlock(startMarker, endMarker);
    assert.ok(
      block.includes('requestAuthenticationRevalidation()'),
      `${startMarker} should revalidate instead of forcing the login gate`,
    );
    assert.ok(
      !block.includes('invalidateAuthentication()'),
      `${startMarker} should not clear a valid session on a single 401`,
    );
  }
});

test('composer resets height after programmatic draft changes', () => {
  assert.ok(
    /watch\(draft,[\s\S]{0,120}nextTick\(resizeComposer\)/.test(workbenchSource),
    'draft changes should recompute textarea height',
  );
  assert.ok(
    functionBlock('function resetUserScopedState', 'function applyAuthenticatedUser')
      .includes('nextTick(resizeComposer)'),
    'authentication state changes should reset a stale expanded composer',
  );
});

test('composer keeps a centered maximum width when sidebars are hidden', () => {
  assert.ok(
    /\.composer\s*\{[\s\S]{0,500}max-width:\s*1120px[\s\S]{0,200}margin-inline:\s*auto/.test(workbenchSource),
    'the composer should not stretch across the whole window after both sidebars collapse',
  );
});
