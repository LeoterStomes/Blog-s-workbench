import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const configPath = join(__dirname, '..', 'app-config.json');
const config = JSON.parse(readFileSync(configPath, 'utf8'));
const backendUrl = String(process.env.WORKBENCH_BACKEND_URL || config.backendUrl || '')
  .trim()
  .replace(/\/+$/, '');
if (!backendUrl) {
  throw new Error('发行版需要设置 WORKBENCH_BACKEND_URL 或 desktop/app-config.json 的 backendUrl');
}
const parsed = new URL(backendUrl);
if (!['http:', 'https:'].includes(parsed.protocol)) {
  throw new Error('backendUrl 仅支持 HTTP 或 HTTPS');
}
if (parsed.username || parsed.password || parsed.search || parsed.hash || parsed.pathname !== '/') {
  throw new Error('backendUrl 必须是纯域名根地址，不能包含路径、查询或登录凭据');
}
if (
  parsed.protocol === 'http:'
  && !['127.0.0.1', 'localhost', '::1'].includes(parsed.hostname)
) {
  throw new Error('远程 backendUrl 必须使用 HTTPS');
}
