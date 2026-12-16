import assert from 'node:assert/strict';
import { mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises';
import { createServer as createHttpServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { startWorkbenchServer } from '../local-server.mjs';

test('serves workbench HTML with a content security policy', async () => {
  const root = await mkdtemp(join(tmpdir(), 'ray-workbench-'));
  await mkdir(join(root, 'workbench'));
  await writeFile(join(root, 'workbench', 'index.html'), '<h1>workbench</h1>', 'utf8');

  const server = await startWorkbenchServer({
    root,
    backendPort: 9,
    port: 0,
  });

  try {
    const response = await fetch(`${server.url}/workbench`);
    assert.equal(response.status, 200);
    const csp = response.headers.get('content-security-policy') || '';
    assert.match(csp, /default-src 'self'/);
    assert.match(csp, /frame-src 'self'/);
    assert.match(csp, /frame-ancestors 'self'/);
    assert.equal(await response.text(), '<h1>workbench</h1>');
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true });
  }
});

test('rejects missing static files', async () => {
  const root = await mkdtemp(join(tmpdir(), 'ray-workbench-'));
  const server = await startWorkbenchServer({
    root,
    backendPort: 9,
    port: 0,
  });

  try {
    const response = await fetch(`${server.url}/missing`);
    assert.equal(response.status, 404);
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true });
  }
});

test('serves the static article shell for blog detail routes', async () => {
  const root = await mkdtemp(join(tmpdir(), 'ray-workbench-'));
  await mkdir(join(root, 'article'));
  await writeFile(join(root, 'article', 'index.html'), '<h1>article shell</h1>', 'utf8');
  const server = await startWorkbenchServer({
    root,
    backendPort: 9,
    port: 0,
  });

  try {
    const response = await fetch(`${server.url}/blog/article-id`);
    assert.equal(response.status, 200);
    assert.equal(await response.text(), '<h1>article shell</h1>');
  } finally {
    await server.close();
    await rm(root, { recursive: true, force: true });
  }
});

test('proxies API requests to a configured remote backend URL', async () => {
  const root = await mkdtemp(join(tmpdir(), 'ray-workbench-'));
  const upstream = createHttpServer((request, response) => {
    response.writeHead(200, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({
      path: request.url,
      host: request.headers.host,
    }));
  });
  await new Promise(resolveListen => upstream.listen(0, '127.0.0.1', resolveListen));
  const upstreamPort = upstream.address().port;
  const server = await startWorkbenchServer({
    root,
    backendUrl: `http://127.0.0.1:${upstreamPort}`,
    port: 0,
  });

  try {
    const response = await fetch(`${server.url}/api/health?source=test`);
    assert.equal(response.status, 200);
    const payload = await response.json();
    assert.equal(payload.path, '/api/health?source=test');
    assert.equal(payload.host, `127.0.0.1:${upstreamPort}`);
  } finally {
    await server.close();
    await new Promise(resolveClose => upstream.close(resolveClose));
    await rm(root, { recursive: true, force: true });
  }
});

test('does not write a second response after an upstream stream is interrupted', async () => {
  const root = await mkdtemp(join(tmpdir(), 'ray-workbench-'));
  const upstream = createHttpServer((request, response) => {
    response.writeHead(200, {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
    });
    response.write('event: message\ndata: {"text":"partial"}\n\n');
    setTimeout(() => response.destroy(new Error('upstream interrupted')), 20);
  });
  await new Promise(resolveListen => upstream.listen(0, '127.0.0.1', resolveListen));
  const upstreamPort = upstream.address().port;
  const server = await startWorkbenchServer({
    root,
    backendUrl: `http://127.0.0.1:${upstreamPort}`,
    port: 0,
  });
  const uncaught = [];
  const captureError = error => uncaught.push(error);
  process.on('uncaughtException', captureError);

  try {
    const response = await fetch(`${server.url}/api/events`);
    assert.equal(response.status, 200);
    await Promise.race([
      response.text().catch(() => ''),
      new Promise(resolveWait => setTimeout(resolveWait, 250)),
    ]);
    await new Promise(resolveWait => setTimeout(resolveWait, 80));
    assert.deepEqual(uncaught, []);
  } finally {
    process.removeListener('uncaughtException', captureError);
    await server.close();
    await new Promise(resolveClose => upstream.close(resolveClose));
    await rm(root, { recursive: true, force: true });
  }
});
