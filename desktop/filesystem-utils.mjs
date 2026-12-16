import { promises as fsPromises } from 'node:fs';
import { join, relative, sep } from 'node:path';

async function mapInBatches(items, batchSize, mapper) {
  const results = [];
  for (let index = 0; index < items.length; index += batchSize) {
    const batch = items.slice(index, index + batchSize);
    results.push(...await Promise.all(batch.map(mapper)));
  }
  return results;
}

export async function listWorkspaceDirectory(target, workspaceRoot) {
  const dirents = await fsPromises.readdir(target, { withFileTypes: true });
  const entries = await mapInBatches(
    dirents.filter(entry => !entry.name.startsWith('.')),
    64,
    async entry => {
      const fullPath = join(target, entry.name);
      const info = await fsPromises.stat(fullPath);
      return {
        name: entry.name,
        path: relative(workspaceRoot, fullPath).split(sep).join('/'),
        directory: entry.isDirectory(),
        size: entry.isFile() ? info.size : 0,
        modifiedAt: info.mtime.toISOString(),
      };
    },
  );
  return entries.sort(
    (left, right) => Number(right.directory) - Number(left.directory)
      || left.name.localeCompare(right.name),
  );
}

export async function listComputerDirectoryEntries(target, limit = 1500) {
  const targetInfo = await fsPromises.stat(target);
  if (!targetInfo.isDirectory()) throw new Error('该路径不是文件夹');
  const dirents = await fsPromises.readdir(target, { withFileTypes: true });
  const candidates = [];
  let truncated = false;
  for (const entry of dirents) {
    if (
      entry.name.startsWith('.')
      || entry.name.startsWith('$')
      || entry.name === 'System Volume Information'
    ) {
      continue;
    }
    if (candidates.length >= limit) {
      truncated = true;
      break;
    }
    candidates.push(entry);
  }
  const entries = (await mapInBatches(candidates, 64, async entry => {
    try {
      const fullPath = join(target, entry.name);
      const info = await fsPromises.stat(fullPath);
      return {
        name: entry.name,
        path: fullPath,
        directory: info.isDirectory(),
        size: info.isFile() ? info.size : 0,
        modifiedAt: info.mtime.toISOString(),
      };
    } catch {
      return null;
    }
  })).filter(Boolean);
  entries.sort(
    (left, right) => Number(right.directory) - Number(left.directory)
      || left.name.localeCompare(right.name),
  );
  return { entries, truncated };
}

