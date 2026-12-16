import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import {
  listComputerDirectoryEntries,
  listWorkspaceDirectory,
} from '../filesystem-utils.mjs';

test('lists workspace and computer directories without blocking helpers', async () => {
  const root = await mkdtemp(join(tmpdir(), 'ray-workbench-files-'));
  try {
    await mkdir(join(root, 'folder'));
    await writeFile(join(root, 'note.txt'), 'hello', 'utf8');
    await writeFile(join(root, '.hidden'), 'hidden', 'utf8');

    const workspaceEntries = await listWorkspaceDirectory(root, root);
    assert.deepEqual(workspaceEntries.map(entry => entry.name), ['folder', 'note.txt']);
    assert.equal(workspaceEntries[0].directory, true);
    assert.equal(workspaceEntries[1].size, 5);

    const computer = await listComputerDirectoryEntries(root, 1);
    assert.equal(computer.entries.length, 1);
    assert.equal(computer.truncated, true);
    assert.ok(!computer.entries.some(entry => entry.name === '.hidden'));
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

