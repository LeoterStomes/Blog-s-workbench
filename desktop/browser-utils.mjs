export function normalizeBrowserUrl(rawUrl) {
  const value = String(rawUrl || '').trim();
  if (!value) throw new Error('请输入网址');
  const candidate = /^[a-z][a-z0-9+.-]*:/i.test(value) ? value : `https://${value}`;
  let parsed;
  try {
    parsed = new URL(candidate);
  } catch {
    throw new Error('网址格式不正确');
  }
  if (!['http:', 'https:'].includes(parsed.protocol)) {
    throw new Error('仅支持 HTTP 或 HTTPS 网址');
  }
  return parsed.toString();
}

export function sanitizeBrowserBounds(bounds) {
  if (!bounds || typeof bounds !== 'object') throw new Error('浏览器区域无效');
  const width = Math.max(1, Math.round(Number(bounds.width) || 0));
  const height = Math.max(1, Math.round(Number(bounds.height) || 0));
  const x = Math.max(0, Math.round(Number(bounds.x) || 0));
  const y = Math.max(0, Math.round(Number(bounds.y) || 0));
  return { x, y, width, height };
}

export const BROWSER_CAPTURE_SCRIPT = `(() => {
  const MAX_CHARS = 80000;
  const selectedText = String(window.getSelection()?.toString() || '').trim();
  const clone = document.body?.cloneNode(true);
  if (!clone) return { selectedText, text: '', truncated: false };
  clone.querySelectorAll([
    'script', 'style', 'noscript', 'svg', 'canvas',
    'input[type="password"]', 'input[type="hidden"]',
    '[hidden]', '[aria-hidden="true"]'
  ].join(',')).forEach(element => element.remove());
  const text = String(clone.innerText || clone.textContent || '')
    .replace(/[\\t\\u00a0]+/g, ' ')
    .replace(/\\n{3,}/g, '\\n\\n')
    .trim();
  return {
    url: window.location.href,
    title: document.title || '',
    selectedText,
    text: text.slice(0, MAX_CHARS),
    truncated: text.length > MAX_CHARS
  };
})()`;
