import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const workbenchSource = readFileSync(
  new URL('../../astro-blog/src/components/vue/WorkbenchView.vue', import.meta.url),
  'utf8',
);

test('window drag regions are disabled while the embedded blog overlay is open', () => {
  assert.match(
    workbenchSource,
    /class="workbench-topbar"\s+:class="\{ 'window-overlay-open': blogOpen \|\| workflowExpanded \}"/s,
  );
  assert.match(
    workbenchSource,
    /\.workbench-topbar\.window-overlay-open\s*\{[^}]*-webkit-app-region:\s*no-drag;/s,
  );
});

test('embedded blog actions explicitly opt out of the window drag region', () => {
  assert.match(
    workbenchSource,
    /\.blog-window-actions a,\s*\.blog-window-actions button\s*\{[^}]*-webkit-app-region:\s*no-drag;/s,
  );
});
