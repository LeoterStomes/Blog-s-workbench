import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const root = join(__dirname, '..', '..');
const notes = readFileSync(
  join(root, 'astro-blog', 'src', 'components', 'vue', 'WorkbenchNotes.vue'),
  'utf8',
);
const main = readFileSync(join(root, 'desktop', 'main.mjs'), 'utf8');
const preload = readFileSync(join(root, 'desktop', 'preload.cjs'), 'utf8');
const workbench = readFileSync(
  join(root, 'astro-blog', 'src', 'components', 'vue', 'WorkbenchView.vue'),
  'utf8',
);

test('slash keyboard navigation scrolls the active option into view', () => {
  assert.ok(notes.includes("scrollIntoView({ block: 'nearest' })"));
  assert.ok(notes.includes('setSlashIndex('));
  assert.ok(notes.includes('width: 312px'));
  assert.ok(notes.includes('font-size: calc(var(--wb-font-scale) * 10.5px)'));
});

test('heading Enter creates a paragraph and block delete uses the Delete key', () => {
  assert.ok(notes.includes('onHeadingKeydown(section, blockIndex, $event)'));
  assert.ok(notes.includes("const paragraph = newBlock('paragraph')"));
  assert.ok(notes.includes('@mousedown.prevent="selectBlock('));
  assert.ok(notes.includes("event.key !== 'Delete'"));
  assert.ok(!notes.includes('title="删除" @click="removeBlock'));
});

test('notes use content-driven heights and support tab plus block formatting', () => {
  assert.ok(notes.includes('function resizeNoteControl('));
  assert.ok(notes.includes('.note-callout textarea'));
  assert.ok(notes.includes('.note-quote textarea'));
  assert.ok(notes.includes('field-sizing: content'));
  assert.ok(notes.includes('function insertTwoSpaces('));
  assert.ok(notes.includes('@keydown.tab.prevent="insertTwoSpaces('));
  assert.ok(notes.includes('class="note-format-toolbar"'));
  assert.ok(notes.includes("aria-label=\"字号\""));
  assert.ok(notes.includes('function blockTextStyle('));
  assert.ok(notes.includes("['b', 'i', 'u'].includes(event.key.toLowerCase())"));
});

test('note cards and editors avoid duplicate labels and instructional placeholders', () => {
  assert.ok(notes.includes('<small v-if="note.summary">{{ note.summary }}</small>'));
  assert.ok(!notes.includes('note.summary || templateName(note.template_id)'));
  assert.ok(!notes.includes('或输入 / 呼出命令'));
  assert.ok(!notes.includes('placeholder="开始记录。支持 Markdown 行内语法。"'));
  assert.ok(!notes.includes('class="note-add-block"'));
  assert.ok(!notes.includes('添加内容块</button>'));
});

test('note list inputs fill the available editor width', () => {
  assert.ok(notes.includes('class="note-list-block"'));
  assert.ok(notes.includes('type="text"'));
  assert.ok(notes.includes('flex: 1 1 auto'));
  assert.ok(notes.includes('min-width: 0;'));
});

test('workbench agent offers single, no-follow-up and reject for note writes', () => {
  assert.ok(workbench.includes('pendingNoteWriteAction'));
  assert.ok(workbench.includes('仅允许单次'));
  assert.ok(workbench.includes('之后不询问'));
  assert.ok(workbench.includes("action.tool === 'patch_note'"));
  assert.ok(notes.includes('允许修改'));
});

test('note agent can run confirmed write tools and expose confirmation', () => {
  assert.ok(notes.includes("agentMode: 'execute'"));
  assert.ok(notes.includes("eventName === 'confirmation_required'"));
  assert.ok(notes.includes('/confirmation`'));
});

test('hiding or closing embedded browser restores main renderer focus', () => {
  assert.ok(main.includes('function focusMainRenderer()'));
  assert.ok(main.includes("ipcMain.handle('renderer:focus'"));
  assert.ok(main.includes('focusMainRenderer();'));
  assert.ok(preload.includes("focusRenderer: () => ipcRenderer.invoke('renderer:focus')"));
  assert.ok(workbench.includes("document.addEventListener('pointerdown', restoreRendererFocus, true)"));
});
