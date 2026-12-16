import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const workbenchSource = await readFile(
  new URL('../../astro-blog/src/components/vue/WorkbenchView.vue', import.meta.url),
  'utf8',
);

test('asset library forces a fresh catalog request when reopened', () => {
  assert.ok(
    /watch\(activeSection,[\s\S]{0,320}section === 'assets'[\s\S]{0,100}refreshAssetWorkspace\(\)/.test(workbenchSource),
    'opening the asset section should refresh the catalog instead of using stale cached data',
  );
});

test('asset library exposes a refresh control that bypasses the frontend cache', () => {
  assert.ok(
    /@click="refreshAssetWorkspace"/.test(workbenchSource),
    'asset library header should render a refresh button',
  );
  assert.ok(
    /async function refreshAssetWorkspace\(\)[\s\S]{0,300}fetchCapabilities\(true\)/.test(workbenchSource),
    'refresh action should bypass the capability cache',
  );
});

test('pending review capabilities are surfaced before the long built-in catalog', () => {
  assert.ok(
    /\.sort\(\(left, right\) => \([\s\S]{0,140}status === 'review'/.test(workbenchSource),
    'review drafts should sort ahead of the built-in catalog',
  );
  assert.ok(
    /reviewCapabilityCount/.test(workbenchSource),
    'the library should show how many pending drafts are visible',
  );
});
