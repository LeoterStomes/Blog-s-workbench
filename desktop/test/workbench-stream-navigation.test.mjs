import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const root = join(__dirname, '..', '..');
const workbench = readFileSync(
  join(root, 'astro-blog', 'src', 'components', 'vue', 'WorkbenchView.vue'),
  'utf8',
);
const notes = readFileSync(
  join(root, 'astro-blog', 'src', 'components', 'vue', 'WorkbenchNotes.vue'),
  'utf8',
);
const notesGuide = readFileSync(
  join(root, 'python-backend', 'prompts', 'notes-guide.md'),
  'utf8',
);

test('streaming chat batches text updates and lets the user scroll away', () => {
  assert.ok(workbench.includes('pendingStreamText'));
  assert.ok(workbench.includes('requestAnimationFrame('));
  assert.ok(workbench.includes('flushPendingStreamText();'));
  assert.ok(workbench.includes('handleTaskFeedWheel'));
  assert.ok(workbench.includes('overflow-anchor: none'));
  assert.ok(workbench.includes("'is-streaming': isRunning"));
});

test('note agent uses server-side grants and batches streaming output', () => {
  assert.ok(workbench.includes('<WorkbenchNotes />'));
  assert.ok(!workbench.includes('fileRoots: agentFileRoots.value'));
  assert.ok(!notes.includes('fileRoots: props.fileRoots || []'));
  assert.ok(notes.includes('scheduleNoteAgentTextFlush'));
  assert.ok(notes.includes('handleNoteAgentFeedWheel'));
});

test('note prompt requires complete reads and markdown-aware edits', () => {
  assert.ok(notesGuide.includes('has_more'));
  assert.ok(notesGuide.includes('append_markdown'));
  assert.ok(notesGuide.includes('replace_block_markdown'));
});

test('workspace feature windows minimize to the taskbar and preserve state', () => {
  assert.ok(workbench.includes('taskbar-section-window'));
  assert.ok(workbench.includes('taskbar-task-progress'));
  assert.ok(workbench.includes('v-for="section in openSections"'));
  assert.ok(workbench.includes('minimizeSection(activeSection)'));
  assert.ok(workbench.includes('toggleSectionTask(section)'));
  assert.ok(workbench.includes('active: activeSection === section'));
  assert.ok(workbench.includes('minimized: minimizedSections.includes(section)'));
  assert.ok(workbench.includes('minimizedSections'));
  assert.ok(workbench.includes('workspace-desktop-view'));
  assert.ok(workbench.includes("v-if=\"openSections.includes('notes')\""));
  assert.ok(workbench.includes("v-show=\"activeSection === 'notes'\""));
  assert.ok(!workbench.includes('taskbar-nav-window'));
  assert.ok(workbench.includes('grid-template-columns: 0 minmax(0, 1fr)'));
  assert.ok(!workbench.includes('<aside v-if="leftSidebarCollapsed" class="workbench-rail"'));
});

test('local access is requested by the agent with task and persistent choices', () => {
  assert.ok(workbench.includes('request_local_file_access'));
  assert.ok(workbench.includes('Agent 会在需要时主动申请访问'));
  assert.ok(workbench.includes('仅本次任务'));
  assert.ok(workbench.includes('以后都允许'));
  assert.ok(workbench.includes('/api/workbench/local-grants'));
  assert.ok(!workbench.includes('授权后可直接查看和读取此目录中的文件'));
  assert.ok(!workbench.includes('@click="authorizeCurrentFolder"'));
  assert.ok(notes.includes('noteAgentLocalAccessAction'));
});

test('workbench upload picker accepts Excel workbooks', () => {
  assert.ok(workbench.includes('.xls,.xlsx,.xlsm,.xltx,.xltm'));
});
