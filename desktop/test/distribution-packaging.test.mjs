import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const desktopRoot = join(__dirname, '..');
const packageJson = JSON.parse(readFileSync(join(desktopRoot, 'package.json'), 'utf8'));
const mainSource = readFileSync(join(desktopRoot, 'main.mjs'), 'utf8');

test('distribution resources exclude backend source and environment secrets', () => {
  const resources = JSON.stringify(packageJson.build.extraResources);
  assert.doesNotMatch(resources, /python-backend/);
  assert.doesNotMatch(resources, /\.env/);
  assert.doesNotMatch(resources, /ffmpeg\.exe/);
});

test('distribution includes non-secret backend configuration', () => {
  assert.ok(packageJson.build.files.includes('app-config.json'));
});

test('distribution includes every local module imported by the main process', () => {
  const localImports = [
    ...mainSource.matchAll(/from\s+['"]\.\/([^'"]+\.mjs)['"]/g),
  ].map(match => match[1]);
  for (const filename of localImports) {
    assert.ok(
      packageJson.build.files.includes(filename),
      `missing packaged module: ${filename}`,
    );
  }
});

test('packaged clients require a remote backend and proxy API traffic to it', () => {
  assert.match(mainSource, /发行版未配置远程后端/);
  assert.match(mainSource, /backendUrl: remoteUrl \|\| undefined/);
});

test('distribution preflight rejects an empty backend URL', () => {
  const env = { ...process.env };
  delete env.WORKBENCH_BACKEND_URL;
  const result = spawnSync(
    process.execPath,
    [join(desktopRoot, 'scripts', 'check-distribution-config.mjs')],
    { env, encoding: 'utf8' },
  );
  assert.notEqual(result.status, 0);
});

test('distribution preflight accepts an HTTPS backend URL', () => {
  const result = spawnSync(
    process.execPath,
    [join(desktopRoot, 'scripts', 'check-distribution-config.mjs')],
    {
      env: {
        ...process.env,
        WORKBENCH_BACKEND_URL: 'https://workbench-api.example.com',
      },
      encoding: 'utf8',
    },
  );
  assert.equal(result.status, 0, result.stderr);
});
