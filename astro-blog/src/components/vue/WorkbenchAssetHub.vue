<template>
  <section class="asset-hub" :class="`asset-hub-${view}`">
    <template v-if="view === 'materials'">
      <div class="asset-hub-toolbar">
        <label class="asset-hub-search">
          <svg viewBox="0 0 24 24"><path d="M11 18a7 7 0 100-14 7 7 0 000 14zm5-2l5 5" /></svg>
          <input v-model.trim="materialSearch" type="search" placeholder="搜索标题、网页正文或标签" />
        </label>
        <button type="button" class="asset-hub-secondary" :disabled="materialsLoading" @click="loadMaterials">
          <svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 10-2.34 5.66M20 4v7h-7" /></svg>
          刷新
        </button>
        <button type="button" class="asset-hub-primary" @click="emit('open-browser')">
          <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3a15 15 0 010 18M12 3a15 15 0 000 18" /></svg>
          打开网页并收藏
        </button>
      </div>
      <p class="asset-hub-note">在内置浏览器打开网页后，点击工具栏里的“保存素材”。正文会按当前账号隔离保存，不会记录密码框、Cookie 或本地存储。</p>
      <div v-if="materialsLoading" class="asset-hub-empty"><span class="asset-hub-loader" /><strong>正在读取网页素材</strong></div>
      <div v-else-if="materialsError" class="asset-hub-empty error"><strong>{{ materialsError }}</strong><button type="button" @click="loadMaterials">重试</button></div>
      <div v-else-if="materials.length" class="material-grid">
        <article v-for="material in materials" :key="material.id" class="material-card">
          <header>
            <span class="material-favicon">{{ materialHost(material.url).slice(0, 1).toUpperCase() }}</span>
            <span>
              <strong>{{ material.title }}</strong>
              <small>{{ materialHost(material.url) }} · {{ formatTime(material.updated_at) }}</small>
            </span>
          </header>
          <p>{{ material.summary || '没有摘要' }}</p>
          <div v-if="material.tags.length" class="material-tags">
            <span v-for="tag in material.tags" :key="tag">{{ tag }}</span>
          </div>
          <footer>
            <button type="button" @click="emit('open-browser', material.url)">打开原文</button>
            <button type="button" :disabled="materialActionId === material.id" @click="useMaterial(material)">
              {{ materialActionId === material.id ? '读取中' : '带入任务' }}
            </button>
            <button type="button" class="danger" @click="removeMaterial(material)">移除</button>
          </footer>
        </article>
      </div>
      <div v-else class="asset-hub-empty">
        <span class="asset-hub-empty-mark">W</span>
        <strong>{{ materialSearch ? '没有匹配的网页素材' : '还没有收藏网页素材' }}</strong>
        <small>{{ materialSearch ? '换一个关键词试试' : '打开任意网页，在工作台浏览器中保存正文或选中文字' }}</small>
      </div>
      <button
        v-if="materialsHasMore"
        type="button"
        class="material-load-more"
        :disabled="materialsLoadingMore"
        @click="loadMaterials(false)"
      >
        {{ materialsLoadingMore ? '正在加载...' : `加载更多素材 · 已显示 ${materials.length}/${materialsTotal}` }}
      </button>
    </template>

    <template v-else-if="view === 'templates'">
      <div class="template-intro">
        <div>
          <span class="eyebrow">DELIVERY SYSTEMS</span>
          <h2>交付模板</h2>
          <p>模板会作为明确指令带入任务；Word 与 PPT 都生成可继续编辑的原生文件。</p>
        </div>
        <span class="template-intro-mark">O</span>
      </div>
      <div v-if="templatesLoading" class="asset-hub-empty"><span class="asset-hub-loader" /><strong>正在读取交付模板</strong></div>
      <div v-else-if="templatesError" class="asset-hub-empty error"><strong>{{ templatesError }}</strong><button type="button" @click="loadTemplates">重试</button></div>
      <div v-else class="template-groups">
        <section v-for="group in templateGroups" :key="group.kind" class="template-group">
          <div class="template-group-head">
            <span>{{ group.kind === 'docx' ? 'WORD DOCUMENT' : 'PRESENTATION' }}</span>
            <small>{{ group.kind === 'docx' ? '原生可编辑文档' : '原生可编辑幻灯片' }}</small>
          </div>
          <div class="template-grid">
            <article
              v-for="template in group.items"
              :key="template.id"
              class="template-card"
              :class="{ selected: preferredTemplate === template.id }"
              @click="preferredTemplate = template.id"
            >
              <span class="template-preview" :class="`preview-${template.id}`">
                <i /><i /><i />
              </span>
              <div class="template-copy">
                <span><strong>{{ template.name }}</strong><i>{{ template.tag }}</i></span>
                <p>{{ template.description }}</p>
                <small>模板 ID：{{ template.id }}</small>
              </div>
              <button type="button" @click.stop="useTemplate(template)">使用此模板</button>
            </article>
          </div>
        </section>
      </div>
      <div class="template-footnote">
        <strong>可编辑交付</strong>
        <span>DOCX 不经过截图转换；标题、正文、列表、引用与表格会落成 Word 原生结构，PPT 也能继续编辑文字和版式。</span>
      </div>
    </template>

    <template v-else>
      <div class="preset-hero">
        <div>
          <span class="eyebrow">PORTABLE AGENT PRESET</span>
          <h2>Agent 预设迁移</h2>
          <p>把允许迁移的 Prompt、个人能力、启停状态和界面偏好打包成一个文件，换设备后继续使用。</p>
        </div>
        <span class="preset-safe-badge"><i /> 不含密钥</span>
      </div>

      <div class="preset-action-grid">
        <section class="preset-card">
          <span class="preset-card-index">01</span>
          <h3>导出当前预设</h3>
          <p>只导出你当前有权编辑的 Prompt、导入的个人能力、能力开关和界面偏好。MCP 配置、API Key、登录令牌、会话记录和本地路径不会进入文件。</p>
          <button type="button" class="asset-hub-primary" :disabled="presetExporting" @click="exportCurrentPreset">
            {{ presetExporting ? '正在打包...' : '导出 .raypreset' }}
          </button>
        </section>

        <section class="preset-card">
          <span class="preset-card-index">02</span>
          <h3>导入预设</h3>
          <p>先读取并预览，再决定冲突时跳过或替换。普通用户仍受现有权限限制，不能通过预设导入 Skill。</p>
          <label class="preset-file-button">
            {{ presetPreview ? '重新选择预设文件' : '选择预设文件' }}
            <input type="file" accept=".raypreset,.json,application/json" @change="loadPresetFile" />
          </label>
        </section>
      </div>

      <div v-if="presetError" class="preset-message error">{{ presetError }}</div>
      <div v-if="presetSuccess" class="preset-message success">{{ presetSuccess }}</div>

      <section v-if="presetPreview" class="preset-preview">
        <header>
          <div>
            <span class="eyebrow">IMPORT PREVIEW</span>
            <h3>{{ presetFileName || 'Agent 预设' }}</h3>
            <p>
              {{ presetPreview.counts.prompts }} 个 Prompt ·
              {{ presetPreview.counts.skills }} 个 Skill ·
              {{ presetPreview.counts.conflicts }} 个冲突
            </p>
          </div>
          <label class="preset-conflict-select">
            冲突处理
            <select v-model="conflictMode">
              <option value="skip">跳过已有项</option>
              <option value="replace">替换已有项</option>
            </select>
          </label>
        </header>
        <div class="preset-item-list">
          <div v-for="item in presetPreview.items" :key="`${item.kind}:${item.name}`" class="preset-item-row">
            <span class="preset-item-kind" :class="`is-${item.kind}`">{{ item.kind === 'skill' ? 'S' : 'P' }}</span>
            <span>
              <strong>{{ item.name }}</strong>
              <small>{{ item.kind === 'skill' ? 'Skill' : 'Prompt' }} · {{ item.source === 'builtin' ? '内置覆盖' : '个人能力' }}</small>
            </span>
            <i v-if="item.conflict" class="preset-item-status conflict">已存在</i>
            <i v-else-if="item.allowed" class="preset-item-status ready">可导入</i>
            <i v-else class="preset-item-status blocked" :title="item.reason">无权限</i>
          </div>
          <div v-if="!presetPreview.items.length" class="preset-empty-row">这个预设没有需要迁移的能力内容，只会恢复界面偏好。</div>
        </div>
        <footer>
          <span v-if="presetPreview.counts.skipped">{{ presetPreview.counts.skipped }} 项会因当前账号权限被跳过</span>
          <span v-else>所有条目都符合当前账号权限</span>
          <button type="button" class="asset-hub-primary" :disabled="presetImporting" @click="importCurrentPreset">
            {{ presetImporting ? '正在导入...' : '确认导入' }}
          </button>
        </footer>
      </section>

      <div class="preset-security">
        <span>S</span>
        <div>
          <strong>预设不是凭据备份</strong>
          <p>API Key、MCP Token、Cookie、JWT、会话历史和绝对路径始终留在本机账号体系里，不会随预设迁移。</p>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { getToken } from '@lib/auth';

type AssetHubView = 'materials' | 'templates' | 'presets';

interface WebMaterial {
  id: string;
  title: string;
  url: string;
  summary: string;
  excerpt: string;
  content_length: number;
  selected_text_length: number;
  content?: string;
  selected_text?: string;
  tags: string[];
  updated_at: string;
}

interface DeliveryTemplate {
  id: string;
  name: string;
  kind: 'docx' | 'pptx';
  description: string;
  tag: string;
}

interface PresetPreview {
  counts: {
    prompts: number;
    skills: number;
    conflicts: number;
    skipped: number;
  };
  items: {
    kind: 'prompt' | 'skill';
    name: string;
    source: string;
    allowed: boolean;
    conflict: boolean;
    reason: string;
  }[];
  preferences: Record<string, any>;
}

const props = defineProps<{
  view: AssetHubView;
  appVersion?: string;
}>();

const emit = defineEmits<{
  'use-context': [text: string];
  'use-prompt': [prompt: string];
  'open-browser': [url?: string];
  'preset-imported': [preferences: Record<string, any>];
}>();

const materials = ref<WebMaterial[]>([]);
const materialSearch = ref('');
const materialsLoading = ref(false);
const materialsLoadingMore = ref(false);
const materialsError = ref('');
const materialsTotal = ref(0);
const materialsHasMore = ref(false);
const materialActionId = ref('');
let materialsRequestSequence = 0;
let materialSearchTimer: number | null = null;
const templates = ref<DeliveryTemplate[]>([]);
const templatesLoading = ref(false);
const templatesError = ref('');
const preferredTemplate = ref(localStorage.getItem('workbench:deliveryTemplate') || 'classic');
const presetFileName = ref('');
const presetPreview = ref<PresetPreview | null>(null);
const presetPackage = ref<Record<string, any> | null>(null);
const presetExporting = ref(false);
const presetImporting = ref(false);
const presetError = ref('');
const presetSuccess = ref('');
const conflictMode = ref<'skip' | 'replace'>('skip');

const templateGroups = computed(() => [
  {
    kind: 'docx' as const,
    items: templates.value.filter(item => item.kind === 'docx'),
  },
  {
    kind: 'pptx' as const,
    items: templates.value.filter(item => item.kind === 'pptx'),
  },
].filter(group => group.items.length));

function authHeaders(json = false): Record<string, string> {
  return {
    ...(json ? { 'Content-Type': 'application/json' } : {}),
    token: getToken() || '',
  };
}

async function readPayload(response: Response) {
  const payload = await response.json();
  if (!response.ok || payload.code !== '200') {
    throw new Error(payload.detail || payload.msg || '请求失败');
  }
  return payload;
}

async function loadMaterials(reset = true) {
  const requestId = ++materialsRequestSequence;
  const offset = reset ? 0 : materials.value.length;
  if (reset) materialsLoading.value = true;
  else materialsLoadingMore.value = true;
  materialsError.value = '';
  try {
    const params = new URLSearchParams({
      limit: '24',
      offset: String(offset),
    });
    if (materialSearch.value.trim()) params.set('query', materialSearch.value.trim());
    const payload = await readPayload(await fetch(`/api/workbench/materials?${params}`, {
      headers: authHeaders(),
      cache: 'no-store',
    }));
    if (requestId !== materialsRequestSequence) return;
    const page = payload.data || {};
    const items = page.items || [];
    materials.value = reset ? items : [...materials.value, ...items];
    materialsTotal.value = Number(page.total) || 0;
    materialsHasMore.value = Boolean(page.has_more);
  } catch (error) {
    if (requestId === materialsRequestSequence) {
      materialsError.value = error instanceof Error ? error.message : '网页素材读取失败';
    }
  } finally {
    if (requestId === materialsRequestSequence) {
      materialsLoading.value = false;
      materialsLoadingMore.value = false;
    }
  }
}

async function loadTemplates() {
  if (templatesLoading.value || templates.value.length) return;
  templatesLoading.value = true;
  templatesError.value = '';
  try {
    const payload = await readPayload(await fetch('/api/workbench/delivery-templates', {
      headers: authHeaders(),
      cache: 'no-store',
    }));
    templates.value = payload.data || [];
  } catch (error) {
    templatesError.value = error instanceof Error ? error.message : '模板读取失败';
  } finally {
    templatesLoading.value = false;
  }
}

function materialHost(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return '网页';
  }
}

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '刚刚更新';
  return new Intl.DateTimeFormat('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

async function useMaterial(material: WebMaterial) {
  if (materialActionId.value) return;
  materialActionId.value = material.id;
  materialsError.value = '';
  try {
    const payload = await readPayload(await fetch(
      `/api/workbench/materials/${encodeURIComponent(material.id)}`,
      { headers: authHeaders(), cache: 'no-store' },
    ));
    const detail = payload.data as WebMaterial;
    const text = (detail.selected_text || detail.content || '').slice(0, 40000);
    emit('use-context', [
      `[网页素材] ${detail.title}`,
      `来源：${detail.url}`,
      detail.selected_text ? `选中内容：\n${detail.selected_text}` : '',
      `正文摘录：\n${text}`,
    ].filter(Boolean).join('\n'));
  } catch (error) {
    materialsError.value = error instanceof Error ? error.message : '素材正文读取失败';
  } finally {
    materialActionId.value = '';
  }
}

async function removeMaterial(material: WebMaterial) {
  if (!window.confirm(`从素材库移除「${material.title}」？`)) return;
  try {
    await readPayload(await fetch(`/api/workbench/materials/${encodeURIComponent(material.id)}`, {
      method: 'DELETE',
      headers: authHeaders(),
    }));
    materials.value = materials.value.filter(item => item.id !== material.id);
    materialsTotal.value = Math.max(0, materialsTotal.value - 1);
  } catch (error) {
    materialsError.value = error instanceof Error ? error.message : '移除失败';
  }
}

function useTemplate(template: DeliveryTemplate) {
  preferredTemplate.value = template.id;
  const instruction = template.kind === 'docx'
    ? `请使用「${template.name}」Word 交付模板（模板 ID：${template.id}），把我接下来提供的内容整理成结构清晰、可继续编辑的原生 Word 文档。保留标题层级、正文段落、列表、引用和表格。\n\n内容/要求：`
    : `请使用「${template.name}」PPT 模板（主题 ID：${template.id}），把我接下来提供的主题整理成可继续编辑的演示文稿。\n\n主题/要求：`;
  emit('use-prompt', instruction);
}

function currentPreferences(): Record<string, any> {
  let appearance: Record<string, any> = {};
  try {
    appearance = JSON.parse(localStorage.getItem('panel-style') || '{}');
  } catch {
    appearance = {};
  }
  return {
    default_agent_mode: localStorage.getItem('workbench:defaultAgentMode') || 'plan',
    appearance: {
      ...appearance,
      dark: localStorage.getItem('dark-mode') === 'true',
    },
    delivery_template: preferredTemplate.value,
  };
}

async function exportCurrentPreset() {
  presetExporting.value = true;
  presetError.value = '';
  presetSuccess.value = '';
  try {
    const payload = await readPayload(await fetch('/api/workbench/presets/export', {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({
        app_version: props.appVersion || '',
        preferences: currentPreferences(),
      }),
    }));
    const content = JSON.stringify(payload.data, null, 2);
    const blob = new Blob([content], { type: 'application/json;charset=utf-8' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `Ray-Agent-Preset-${new Date().toISOString().slice(0, 10)}.raypreset`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    presetSuccess.value = '预设已导出。文件中不包含 API Key、MCP 凭据或会话记录。';
  } catch (error) {
    presetError.value = error instanceof Error ? error.message : '预设导出失败';
  } finally {
    presetExporting.value = false;
  }
}

async function loadPresetFile(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  presetError.value = '';
  presetSuccess.value = '';
  presetPreview.value = null;
  presetPackage.value = null;
  presetFileName.value = file.name;
  try {
    if (file.size > 3 * 1024 * 1024) throw new Error('预设文件不能超过 3 MB');
    const parsed = JSON.parse((await file.text()).replace(/^\uFEFF/, ''));
    const payload = await readPayload(await fetch('/api/workbench/presets/preview', {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({ package: parsed }),
    }));
    presetPackage.value = parsed;
    presetPreview.value = payload.data as PresetPreview;
  } catch (error) {
    presetError.value = error instanceof Error ? error.message : '预设预览失败';
  } finally {
    input.value = '';
  }
}

async function importCurrentPreset() {
  if (!presetPackage.value || presetImporting.value) return;
  presetImporting.value = true;
  presetError.value = '';
  presetSuccess.value = '';
  try {
    const payload = await readPayload(await fetch('/api/workbench/presets/import', {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({
        package: presetPackage.value,
        conflict_mode: conflictMode.value,
      }),
    }));
    const result = payload.data || {};
    presetSuccess.value = `已导入 ${result.imported || 0} 项，替换 ${result.replaced || 0} 项，跳过 ${result.skipped || 0} 项。`;
    presetPreview.value = null;
    presetPackage.value = null;
    emit('preset-imported', result.preferences || {});
  } catch (error) {
    presetError.value = error instanceof Error ? error.message : '预设导入失败';
  } finally {
    presetImporting.value = false;
  }
}

watch(() => props.view, (view) => {
  if (view === 'materials') void loadMaterials(true);
  if (view === 'templates') void loadTemplates();
});

watch(materialSearch, () => {
  if (props.view !== 'materials') return;
  if (materialSearchTimer !== null) window.clearTimeout(materialSearchTimer);
  materialSearchTimer = window.setTimeout(() => {
    materialSearchTimer = null;
    void loadMaterials(true);
  }, 350);
});

onMounted(() => {
  if (props.view === 'materials') void loadMaterials(true);
  if (props.view === 'templates') void loadTemplates();
});

onBeforeUnmount(() => {
  if (materialSearchTimer !== null) window.clearTimeout(materialSearchTimer);
});
</script>

<style scoped>
.asset-hub {
  display: grid;
  gap: 16px;
  color: #22283c;
}

.eyebrow {
  color: #67718a;
  font-size: calc(var(--wb-font-scale) * 8px);
  font-weight: 750;
  letter-spacing: 0.15em;
}

.asset-hub-toolbar,
.asset-hub-toolbar > *,
.template-group-head,
.preset-card,
.preset-preview > header,
.preset-preview > footer,
.preset-security {
  align-items: center;
}

.asset-hub-toolbar {
  display: flex;
  gap: 9px;
}

.asset-hub-search {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 8px;
  min-width: 220px;
  height: 38px;
  padding: 0 12px;
  border: 1px solid rgba(98, 106, 140, 0.16);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.76);
}

.asset-hub-search svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: #9aa1b1;
  stroke-width: 1.7;
}

.asset-hub-search input {
  width: 100%;
  border: 0;
  outline: 0;
  background: transparent;
  color: #353b4e;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 10px);
}

.asset-hub-primary,
.asset-hub-secondary,
.preset-file-button,
.material-card footer button,
.template-card > button {
  display: inline-flex;
  height: 36px;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 0 13px;
  border-radius: 9px;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 9px);
  font-weight: 650;
  white-space: nowrap;
  cursor: pointer;
}

.asset-hub-primary {
  border: 1px solid #5b7bff;
  background: #5b7bff;
  color: white;
  box-shadow: 0 7px 18px rgba(91, 123, 255, 0.18);
}

.asset-hub-primary:disabled {
  opacity: 0.58;
  cursor: wait;
}

.asset-hub-secondary,
.preset-file-button {
  border: 1px solid rgba(98, 106, 140, 0.16);
  background: rgba(255, 255, 255, 0.76);
  color: #60697d;
}

.asset-hub-primary svg,
.asset-hub-secondary svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
}

.asset-hub-note {
  margin: -3px 1px 0;
  padding: 9px 11px;
  border-left: 2px solid rgba(91, 123, 255, 0.34);
  border-radius: 0 8px 8px 0;
  background: rgba(244, 247, 255, 0.62);
  color: #7d8597;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  line-height: 1.65;
}

.material-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 12px;
}

.material-load-more {
  width: max-content;
  min-width: 220px;
  height: 34px;
  align-self: center;
  padding: 0 14px;
  border: 1px solid rgba(91, 123, 255, 0.18);
  border-radius: 9px;
  background: rgba(91, 123, 255, 0.06);
  color: #536bd0;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  cursor: pointer;
}

.material-load-more:disabled {
  opacity: 0.55;
  cursor: wait;
}

.material-card {
  display: grid;
  gap: 11px;
  padding: 14px;
  border: 1px solid rgba(98, 106, 140, 0.14);
  border-radius: 13px;
  background: rgba(255, 255, 255, 0.82);
  box-shadow: 0 10px 26px rgba(36, 47, 81, 0.055);
}

.material-card header {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}

.material-card header > span:last-child {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.material-card strong {
  overflow: hidden;
  color: #30364a;
  font-size: calc(var(--wb-font-scale) * 10px);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.material-card small,
.template-copy small {
  color: #959cab;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.material-favicon {
  display: grid;
  width: 29px;
  height: 29px;
  flex: 0 0 29px;
  place-items: center;
  border-radius: 8px;
  background: linear-gradient(145deg, #edf1ff, #dfe6ff);
  color: #536ed6;
  font-size: 11px;
  font-weight: 800;
}

.material-card > p {
  display: -webkit-box;
  overflow: hidden;
  margin: 0;
  color: #70788b;
  font-size: calc(var(--wb-font-scale) * 9px);
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}

.material-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.material-tags span {
  padding: 3px 7px;
  border-radius: 999px;
  background: #f0f3f8;
  color: #778094;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.material-card footer {
  display: flex;
  gap: 6px;
  padding-top: 3px;
}

.material-card footer button {
  height: 29px;
  padding: 0 9px;
  border: 1px solid rgba(98, 106, 140, 0.14);
  background: rgba(249, 250, 253, 0.8);
  color: #60697c;
}

.material-card footer button:nth-child(2) {
  border-color: rgba(91, 123, 255, 0.2);
  color: #536ed6;
}

.material-card footer button.danger {
  margin-left: auto;
  color: #b76868;
}

.material-card footer button:disabled {
  opacity: 0.55;
  cursor: wait;
}

.asset-hub-empty {
  display: grid;
  min-height: 180px;
  place-items: center;
  align-content: center;
  gap: 8px;
  padding: 24px;
  border: 1px dashed rgba(98, 106, 140, 0.2);
  border-radius: 13px;
  background: rgba(250, 251, 254, 0.58);
  text-align: center;
}

.asset-hub-empty strong {
  color: #555d72;
  font-size: calc(var(--wb-font-scale) * 10px);
}

.asset-hub-empty small {
  color: #9299aa;
  font-size: calc(var(--wb-font-scale) * 8.5px);
}

.asset-hub-empty.error strong {
  color: #b55555;
}

.asset-hub-empty button {
  border: 0;
  background: transparent;
  color: #536ed6;
  cursor: pointer;
}

.asset-hub-empty-mark,
.template-intro-mark {
  display: grid;
  width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 13px;
  background: linear-gradient(145deg, #e8edff, #d9e2ff);
  color: #4e66c8;
  font-size: 15px;
  font-weight: 800;
}

.asset-hub-loader {
  width: 20px;
  height: 20px;
  border: 2px solid rgba(91, 123, 255, 0.18);
  border-top-color: #5b7bff;
  border-radius: 50%;
  animation: asset-hub-spin 0.8s linear infinite;
}

@keyframes asset-hub-spin {
  to { transform: rotate(360deg); }
}

.template-intro,
.preset-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding: 17px 18px;
  border: 1px solid rgba(91, 123, 255, 0.12);
  border-radius: 14px;
  background: linear-gradient(135deg, rgba(244, 247, 255, 0.9), rgba(255, 255, 255, 0.76));
}

.template-intro h2,
.preset-hero h2 {
  margin: 4px 0;
  color: #242a3d;
  font-size: calc(var(--wb-font-scale) * 18px);
}

.template-intro p,
.preset-hero p {
  margin: 0;
  color: #7e8698;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.template-groups {
  display: grid;
  gap: 18px;
}

.template-group {
  display: grid;
  gap: 9px;
}

.template-group-head {
  display: flex;
  justify-content: space-between;
  padding: 0 2px;
}

.template-group-head span {
  color: #59637b;
  font-size: calc(var(--wb-font-scale) * 8px);
  font-weight: 750;
  letter-spacing: 0.12em;
}

.template-group-head small {
  color: #979eac;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.template-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 11px;
}

.template-card {
  display: grid;
  gap: 11px;
  padding: 11px;
  border: 1px solid rgba(98, 106, 140, 0.14);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.8);
  cursor: pointer;
  transition: border-color 150ms ease, transform 150ms ease, box-shadow 150ms ease;
}

.template-card:hover,
.template-card.selected {
  border-color: rgba(91, 123, 255, 0.36);
  box-shadow: 0 12px 24px rgba(68, 88, 160, 0.09);
  transform: translateY(-1px);
}

.template-preview {
  position: relative;
  display: grid;
  height: 88px;
  align-content: center;
  gap: 7px;
  overflow: hidden;
  padding: 16px 18px;
  border-radius: 8px;
  background: #f4f6fb;
}

.template-preview::before {
  position: absolute;
  top: 0;
  left: 0;
  width: 4px;
  height: 100%;
  background: #315a9a;
  content: '';
}

.template-preview i {
  display: block;
  height: 3px;
  border-radius: 2px;
  background: rgba(42, 53, 83, 0.22);
}

.template-preview i:nth-child(1) {
  width: 58%;
  height: 7px;
  background: rgba(33, 47, 86, 0.55);
}

.template-preview i:nth-child(3) {
  width: 72%;
}

.preview-editorial {
  background: #fbf7f3;
}

.preview-editorial::before {
  width: 100%;
  height: 3px;
  background: #a24d33;
}

.preview-brief {
  background: #f1f8f5;
  padding: 12px 15px;
}

.preview-brief::before {
  width: 3px;
  background: #17806d;
}

.preview-dark {
  background: linear-gradient(135deg, #0f172a, #26355a);
}

.preview-dark i {
  background: rgba(210, 220, 255, 0.28);
}

.preview-dark i:first-child {
  background: #7f8fff;
}

.preview-tech {
  background: linear-gradient(135deg, #07111f, #12304a);
}

.preview-tech::before {
  background: #58a6ff;
}

.preview-tech i:first-child {
  background: #58a6ff;
}

.preview-warm {
  background: linear-gradient(135deg, #fffaf2, #fff1df);
}

.preview-warm::before {
  background: #f59e0b;
}

.preview-warm i:first-child {
  background: #d97706;
}

.template-copy {
  display: grid;
  gap: 6px;
}

.template-copy > span {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.template-copy strong {
  color: #30364a;
  font-size: calc(var(--wb-font-scale) * 10px);
}

.template-copy i {
  padding: 2px 6px;
  border-radius: 999px;
  background: #eef2ff;
  color: #5a6fc8;
  font-size: calc(var(--wb-font-scale) * 7px);
  font-style: normal;
}

.template-copy p {
  min-height: 39px;
  margin: 0;
  color: #7d8597;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  line-height: 1.55;
}

.template-card > button {
  width: 100%;
  height: 31px;
  border: 1px solid rgba(91, 123, 255, 0.18);
  background: rgba(91, 123, 255, 0.06);
  color: #526bcf;
}

.template-footnote,
.preset-security {
  display: flex;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 11px;
  background: rgba(239, 243, 250, 0.72);
}

.template-footnote strong {
  flex: 0 0 auto;
  color: #4d566b;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.template-footnote span {
  color: #7e8698;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  line-height: 1.55;
}

.preset-safe-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
  padding: 6px 9px;
  border-radius: 999px;
  background: rgba(34, 160, 107, 0.09);
  color: #177b54;
  font-size: calc(var(--wb-font-scale) * 8px);
  font-weight: 700;
  white-space: nowrap;
}

.preset-safe-badge i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #22a06b;
}

.preset-action-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.preset-card {
  display: grid;
  gap: 9px;
  padding: 16px;
  border: 1px solid rgba(98, 106, 140, 0.14);
  border-radius: 13px;
  background: rgba(255, 255, 255, 0.8);
}

.preset-card-index {
  color: #9ba2b1;
  font-size: calc(var(--wb-font-scale) * 8px);
  font-weight: 750;
  letter-spacing: 0.12em;
}

.preset-card h3,
.preset-preview h3 {
  margin: 0;
  color: #30364a;
  font-size: calc(var(--wb-font-scale) * 13px);
}

.preset-card p {
  margin: 0;
  color: #7d8597;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  line-height: 1.65;
}

.preset-card .asset-hub-primary,
.preset-file-button {
  width: max-content;
  margin-top: 3px;
}

.preset-file-button {
  position: relative;
  height: 36px;
  cursor: pointer;
}

.preset-file-button input {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  opacity: 0;
}

.preset-message {
  padding: 10px 12px;
  border-radius: 9px;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.preset-message.error {
  background: rgba(212, 71, 71, 0.08);
  color: #a74747;
}

.preset-message.success {
  background: rgba(34, 160, 107, 0.08);
  color: #187a55;
}

.preset-preview {
  display: grid;
  overflow: hidden;
  border: 1px solid rgba(98, 106, 140, 0.14);
  border-radius: 13px;
  background: rgba(255, 255, 255, 0.84);
}

.preset-preview > header,
.preset-preview > footer {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 16px;
}

.preset-preview > header {
  border-bottom: 1px solid rgba(98, 106, 140, 0.1);
}

.preset-preview > header p {
  margin: 4px 0 0;
  color: #8a92a4;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.preset-conflict-select {
  display: grid;
  gap: 5px;
  color: #8a92a4;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.preset-conflict-select select {
  height: 32px;
  padding: 0 9px;
  border: 1px solid rgba(98, 106, 140, 0.16);
  border-radius: 8px;
  background: white;
  color: #555f73;
  font: inherit;
}

.preset-item-list {
  display: grid;
  max-height: 270px;
  overflow: auto;
}

.preset-item-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-bottom: 1px solid rgba(98, 106, 140, 0.075);
}

.preset-item-row > span:nth-child(2) {
  display: grid;
  flex: 1;
  gap: 2px;
}

.preset-item-row strong {
  color: #42495d;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.preset-item-row small {
  color: #969dab;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.preset-item-kind {
  display: grid;
  width: 27px;
  height: 27px;
  place-items: center;
  border-radius: 7px;
  background: #eef2ff;
  color: #566ac4;
  font-size: 9px;
  font-weight: 800;
}

.preset-item-kind.is-skill {
  background: #eaf7f2;
  color: #218262;
}

.preset-item-status {
  padding: 3px 7px;
  border-radius: 999px;
  font-size: calc(var(--wb-font-scale) * 7px);
  font-style: normal;
}

.preset-item-status.ready {
  background: rgba(34, 160, 107, 0.08);
  color: #20815d;
}

.preset-item-status.conflict {
  background: rgba(216, 149, 34, 0.1);
  color: #9b6a15;
}

.preset-item-status.blocked {
  background: rgba(212, 71, 71, 0.08);
  color: #a84d4d;
}

.preset-empty-row {
  padding: 18px 16px;
  color: #8c94a4;
  font-size: calc(var(--wb-font-scale) * 9px);
  text-align: center;
}

.preset-preview > footer {
  border-top: 1px solid rgba(98, 106, 140, 0.1);
}

.preset-preview > footer > span {
  color: #858d9e;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.preset-security > span {
  display: grid;
  width: 30px;
  height: 30px;
  flex: 0 0 30px;
  place-items: center;
  border-radius: 8px;
  background: rgba(91, 123, 255, 0.1);
  color: #536bd0;
  font-size: 10px;
  font-weight: 800;
}

.preset-security > div {
  display: grid;
  gap: 3px;
}

.preset-security strong {
  color: #535c70;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.preset-security p {
  margin: 0;
  color: #848c9e;
  font-size: calc(var(--wb-font-scale) * 8px);
  line-height: 1.6;
}

:global(.dark-mode) .asset-hub {
  color: #e6eaf5;
}

:global(.dark-mode) .asset-hub-search,
:global(.dark-mode) .material-card,
:global(.dark-mode) .template-card,
:global(.dark-mode) .preset-card,
:global(.dark-mode) .preset-preview {
  border-color: rgba(167, 181, 220, 0.13);
  background: rgba(20, 27, 45, 0.82);
}

:global(.dark-mode) .asset-hub-note,
:global(.dark-mode) .template-intro,
:global(.dark-mode) .preset-hero,
:global(.dark-mode) .template-footnote,
:global(.dark-mode) .preset-security {
  border-color: rgba(167, 181, 220, 0.12);
  background: rgba(30, 39, 63, 0.74);
}

:global(.dark-mode) .material-card strong,
:global(.dark-mode) .template-copy strong,
:global(.dark-mode) .preset-card h3,
:global(.dark-mode) .preset-preview h3,
:global(.dark-mode) .preset-item-row strong,
:global(.dark-mode) .asset-hub-empty strong {
  color: #e3e8f4;
}

:global(.dark-mode) .material-card > p,
:global(.dark-mode) .template-copy p,
:global(.dark-mode) .preset-card p,
:global(.dark-mode) .template-intro p,
:global(.dark-mode) .preset-hero p,
:global(.dark-mode) .asset-hub-note,
:global(.dark-mode) .preset-security p {
  color: #a6afc4;
}

:global(.dark-mode) .asset-hub-secondary,
:global(.dark-mode) .preset-file-button,
:global(.dark-mode) .material-card footer button {
  border-color: rgba(167, 181, 220, 0.14);
  background: rgba(30, 39, 63, 0.72);
  color: #b8c1d5;
}

:global(.dark-mode) .preset-item-row,
:global(.dark-mode) .preset-preview > header,
:global(.dark-mode) .preset-preview > footer {
  border-color: rgba(167, 181, 220, 0.1);
}

@media (max-width: 980px) {
  .template-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 760px) {
  .asset-hub-toolbar,
  .preset-action-grid,
  .preset-preview > header,
  .preset-preview > footer {
    align-items: stretch;
    flex-direction: column;
  }

  .asset-hub-primary,
  .asset-hub-secondary,
  .preset-file-button {
    width: 100%;
  }

  .material-grid,
  .preset-action-grid {
    grid-template-columns: 1fr;
  }
}
</style>
