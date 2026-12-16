import test from 'node:test';
import assert from 'node:assert/strict';

import {
  closeWindow,
  minimizeWindow,
  openWindow,
  restoreWindow,
  toggleTaskbarWindow,
} from '../../astro-blog/src/lib/workbenchWindows.js';

test('restored window remains in the taskbar and can minimize again', () => {
  const initial = { active: 'overview', open: ['overview'], minimized: [] };
  const minimized = minimizeWindow(initial, 'overview');
  assert.equal(minimized.active, 'desktop');
  assert.deepEqual(minimized.minimized, ['overview']);
  assert.deepEqual(minimized.open, ['overview']);

  const restored = restoreWindow(minimized, 'overview');
  assert.equal(restored.active, 'overview');
  assert.deepEqual(restored.minimized, []);
  assert.deepEqual(restored.open, ['overview']);

  const minimizedAgain = toggleTaskbarWindow(restored, 'overview');
  assert.equal(minimizedAgain.active, 'desktop');
  assert.deepEqual(minimizedAgain.minimized, ['overview']);
});

test('switching among open windows preserves their taskbar entries', () => {
  const overview = openWindow(
    { active: 'desktop', open: [], minimized: [] },
    'overview',
  );
  const notes = openWindow(overview, 'notes');
  const articles = openWindow(notes, 'articles');
  assert.deepEqual(articles.open, ['overview', 'notes', 'articles']);
  assert.equal(articles.active, 'articles');

  const restored = toggleTaskbarWindow(articles, 'notes');
  assert.equal(restored.active, 'notes');
  assert.deepEqual(restored.open, ['overview', 'notes', 'articles']);
});

test('closing a window removes it while keeping other open windows', () => {
  const state = {
    active: 'notes',
    open: ['overview', 'notes', 'articles'],
    minimized: [],
  };
  const closed = closeWindow(state, 'notes');
  assert.deepEqual(closed.open, ['overview', 'articles']);
  assert.equal(closed.active, 'articles');
});

