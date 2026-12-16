import test from 'node:test';
import assert from 'node:assert/strict';

import {
  BROWSER_CAPTURE_SCRIPT,
  normalizeBrowserUrl,
  sanitizeBrowserBounds,
} from '../browser-utils.mjs';

test('normalizes domains and validates browser protocols', () => {
  assert.equal(normalizeBrowserUrl('example.com/path'), 'https://example.com/path');
  assert.equal(normalizeBrowserUrl('https://example.com/a'), 'https://example.com/a');
  assert.throws(() => normalizeBrowserUrl('file:///C:/secret.txt'), /HTTP/);
  assert.throws(() => normalizeBrowserUrl('javascript:alert(1)'), /HTTP/);
});

test('sanitizes embedded browser bounds for Electron', () => {
  assert.deepEqual(
    sanitizeBrowserBounds({ x: 12.4, y: 30.8, width: 900.2, height: 600.6 }),
    { x: 12, y: 31, width: 900, height: 601 },
  );
  assert.throws(() => sanitizeBrowserBounds(null), /区域无效/);
});

test('browser capture excludes secret inputs and sensitive storage', () => {
  assert.match(BROWSER_CAPTURE_SCRIPT, /input\[type="password"\]/);
  assert.doesNotMatch(BROWSER_CAPTURE_SCRIPT, /localStorage|cookie/i);
  assert.match(BROWSER_CAPTURE_SCRIPT, /selectedText/);
});
