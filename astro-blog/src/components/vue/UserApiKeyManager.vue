<template>
  <section class="workspace-view secrets-view">
    <header class="secrets-heading">
      <div>
        <span class="eyebrow">PRIVATE CONNECTIONS</span>
        <h1>密钥管理</h1>
        <p>{{ isAdmin ? '维护模型、搜索、邮件和飞书服务的部署级配置。' : '配置当前账号自己的模型服务与联网搜索凭证。' }}</p>
      </div>
      <span class="security-mark">
        <svg viewBox="0 0 24 24"><path d="M7 10V7a5 5 0 0110 0v3M5 10h14v11H5zM12 14v3" /></svg>
        {{ isAdmin ? '管理员配置' : '账号级加密' }}
      </span>
    </header>

    <div v-if="!loggedIn" class="secret-notice">
      <strong>登录后管理个人密钥</strong>
      <a href="/auth/login">去登录</a>
    </div>

    <div v-else-if="loading" class="secret-notice">
      <span class="status-pulse" />
      正在读取密钥状态...
    </div>

    <div v-else class="secrets-layout">
      <div class="secrets-groups">
        <article v-for="group in visiblePersonalGroups" :key="group.name" class="secret-group">
          <header>
            <span>{{ group.name }}</span>
            <small>{{ group.items.filter(item => item.configured).length }}/{{ group.items.length }} 已配置</small>
          </header>

          <div
            v-for="item in group.items"
            :key="item.key"
            class="secret-row"
            :class="{ configured: item.configured }"
          >
            <div class="secret-copy">
              <span class="secret-label">
                {{ item.label }}
                <i :class="item.source">{{ sourceLabel(item.source) }}</i>
              </span>
              <small>{{ item.description }}</small>
            </div>
            <div class="secret-control">
              <div class="secret-input">
                <input
                  v-model="draftValues[item.key]"
                  :type="item.sensitive && !revealed[item.key] ? 'password' : 'text'"
                  :autocomplete="item.sensitive ? 'new-password' : 'off'"
                  :placeholder="placeholderFor(item)"
                  spellcheck="false"
                />
                <button
                  v-if="item.sensitive"
                  type="button"
                  :aria-label="revealed[item.key] ? '隐藏密钥' : '显示密钥'"
                  @click="revealed[item.key] = !revealed[item.key]"
                >
                  <svg v-if="revealed[item.key]" viewBox="0 0 24 24"><path d="M3 3l18 18M10.6 10.7a2 2 0 002.7 2.7M9.2 5.5A10.5 10.5 0 0112 5c5.5 0 9 7 9 7a15 15 0 01-3.2 3.7M6.6 6.6C4.3 8.2 3 12 3 12s3.5 7 9 7c1.2 0 2.3-.3 3.3-.9" /></svg>
                  <svg v-else viewBox="0 0 24 24"><path d="M3 12s3.5-7 9-7 9 7 9 7-3.5 7-9 7-9-7-9-7z" /><circle cx="12" cy="12" r="2.5" /></svg>
                </button>
              </div>
              <button
                class="save-secret"
                type="button"
                :disabled="savingKey === item.key"
                @click="saveKey(item)"
              >
                {{ savingKey === item.key ? '保存中' : '保存' }}
              </button>
              <button
                v-if="item.source === 'user'"
                class="clear-secret"
                type="button"
                :disabled="clearingKey === item.key"
                @click="clearKey(item)"
              >
                清除
              </button>
            </div>
          </div>
        </article>

        <section v-if="isAdmin" class="system-section">
          <header class="system-heading">
            <div>
              <span class="eyebrow">DEPLOYMENT CONNECTIONS</span>
              <h2>系统服务</h2>
              <p>仅供管理员维护。个人密钥优先于这些默认值；修改部署配置后需要重启后端。</p>
            </div>
            <span class="admin-mark">管理员</span>
          </header>

          <article v-for="group in groupedAdminItems" :key="group.name" class="secret-group system-group">
            <header>
              <span>{{ group.name }}</span>
              <small>{{ group.items.filter(item => item.value).length }}/{{ group.items.length }} 已配置</small>
            </header>

            <div v-for="item in group.items" :key="item.key" class="secret-row">
              <div class="secret-copy">
                <span class="secret-label">
                  {{ item.label }}
                  <i class="system">系统配置</i>
                </span>
                <small>{{ item.description }}</small>
              </div>
              <div class="secret-control">
                <div class="secret-input">
                  <input
                    v-model="adminDraftValues[item.key]"
                    :type="item.is_sensitive && !revealed[`admin:${item.key}`] ? 'password' : 'text'"
                    :autocomplete="item.is_sensitive ? 'new-password' : 'off'"
                    :placeholder="item.value || item.placeholder"
                    spellcheck="false"
                  />
                  <button
                    v-if="item.is_sensitive"
                    type="button"
                    :aria-label="revealed[`admin:${item.key}`] ? '隐藏密钥' : '显示密钥'"
                    @click="revealed[`admin:${item.key}`] = !revealed[`admin:${item.key}`]"
                  >
                    <svg v-if="revealed[`admin:${item.key}`]" viewBox="0 0 24 24"><path d="M3 3l18 18M10.6 10.7a2 2 0 002.7 2.7M9.2 5.5A10.5 10.5 0 0112 5c5.5 0 9 7 9 7a15 15 0 01-3.2 3.7M6.6 6.6C4.3 8.2 3 12 3 12s3.5 7 9 7c1.2 0 2.3-.3 3.3-.9" /></svg>
                    <svg v-else viewBox="0 0 24 24"><path d="M3 12s3.5-7 9-7 9 7 9 7-3.5 7-9 7-9-7-9-7z" /><circle cx="12" cy="12" r="2.5" /></svg>
                  </button>
                </div>
                <button
                  class="save-secret"
                  type="button"
                  :disabled="savingAdminKey === item.key"
                  @click="saveAdminKey(item)"
                >
                  {{ savingAdminKey === item.key ? '保存中' : '保存' }}
                </button>
              </div>
            </div>
          </article>

          <p v-if="systemError" class="secret-message error">{{ systemError }}</p>
        </section>

        <p v-if="message" class="secret-message" :class="{ error: messageError }">
          {{ message }}
        </p>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { getToken, getUser, getUserType } from '@lib/auth';
import { notifyAuthChanged } from '@lib/authEvents';

interface ApiKeyItem {
  key: string;
  label: string;
  group: string;
  description: string;
  placeholder: string;
  sensitive: boolean;
  value: string;
  configured: boolean;
  source: 'user' | 'environment' | 'missing';
  updated_at?: string | null;
}

interface SystemKeyItem {
  key: string;
  label: string;
  group: string;
  description: string;
  placeholder: string;
  value: string;
  is_sensitive: boolean;
}

const loggedIn = ref(!!getToken());
const isAdmin = getUserType(getUser()) === 2;
const loading = ref(true);
const items = ref<ApiKeyItem[]>([]);
const adminItems = ref<SystemKeyItem[]>([]);
const draftValues = reactive<Record<string, string>>({});
const adminDraftValues = reactive<Record<string, string>>({});
const revealed = reactive<Record<string, boolean>>({});
const savingKey = ref('');
const savingAdminKey = ref('');
const clearingKey = ref('');
const message = ref('');
const messageError = ref(false);
const systemError = ref('');

const groupedItems = computed(() => {
  const groups = new Map<string, ApiKeyItem[]>();
  for (const item of items.value) {
    const entries = groups.get(item.group) || [];
    entries.push(item);
    groups.set(item.group, entries);
  }
  return [...groups.entries()].map(([name, groupItems]) => ({ name, items: groupItems }));
});

const visiblePersonalGroups = computed(() => isAdmin ? [] : groupedItems.value);

const groupedAdminItems = computed(() => {
  const groups = new Map<string, SystemKeyItem[]>();
  for (const item of adminItems.value) {
    const entries = groups.get(item.group) || [];
    entries.push(item);
    groups.set(item.group, entries);
  }
  return [...groups.entries()].map(([name, groupItems]) => ({ name, items: groupItems }));
});

function requestHeaders() {
  return {
    'Content-Type': 'application/json',
    token: getToken() || '',
  };
}

function sourceLabel(source: ApiKeyItem['source']) {
  return {
    user: '账号密钥',
    environment: '系统默认',
    missing: '未配置',
  }[source];
}

function placeholderFor(item: ApiKeyItem) {
  if (item.source === 'user' && item.sensitive) return '已保存，留空表示不修改';
  return item.placeholder || '输入配置值';
}

function flash(text: string, error = false) {
  message.value = text;
  messageError.value = error;
  window.setTimeout(() => {
    if (message.value === text) message.value = '';
  }, 3600);
}

async function loadKeys() {
  loggedIn.value = !!getToken();
  if (!loggedIn.value) {
    loading.value = false;
    return;
  }
  loading.value = true;
  if (isAdmin) {
    try {
      await loadSystemKeys();
    } finally {
      loading.value = false;
    }
    return;
  }
  try {
    const response = await fetch('/api/user/api-keys', {
      headers: { token: getToken() || '' },
      cache: 'no-store',
    });
    if (response.status === 401) {
      notifyAuthChanged();
      throw new Error('登录已过期，请重新登录');
    }
    const payload = await response.json();
    if (!response.ok || payload.code !== '200') {
      throw new Error(payload.detail || payload.msg || '密钥状态读取失败');
    }
    items.value = payload.data?.items || [];
    for (const item of items.value) {
      draftValues[item.key] = item.sensitive
        ? ''
        : (item.source === 'missing' ? '' : item.value);
    }
  } catch (error) {
    flash(error instanceof Error ? error.message : '密钥状态读取失败', true);
  } finally {
    loading.value = false;
  }
}

async function loadSystemKeys() {
  systemError.value = '';
  try {
    const response = await fetch('/api/admin/api-keys', {
      headers: { token: getToken() || '' },
      cache: 'no-store',
    });
    if (response.status === 401) {
      notifyAuthChanged();
      throw new Error('登录已过期，请重新登录');
    }
    const payload = await response.json();
    if (!response.ok || payload.code !== '200') {
      throw new Error(payload.detail || payload.msg || '系统服务配置读取失败');
    }
    adminItems.value = payload.data?.items || [];
    for (const item of adminItems.value) {
      adminDraftValues[item.key] = item.is_sensitive ? '' : item.value;
    }
  } catch (error) {
    systemError.value = error instanceof Error ? error.message : '系统服务配置读取失败';
  }
}

async function saveKey(item: ApiKeyItem) {
  const value = (draftValues[item.key] || '').trim();
  if (!value) {
    flash(item.sensitive && item.configured
      ? '请输入新密钥；如需移除，请使用“清除”'
      : '请输入配置值', true);
    return;
  }
  savingKey.value = item.key;
  try {
    const response = await fetch('/api/user/api-keys', {
      method: 'PUT',
      headers: requestHeaders(),
      body: JSON.stringify({ key: item.key, value }),
    });
    if (response.status === 401) {
      notifyAuthChanged();
      throw new Error('登录已过期，请重新登录');
    }
    const payload = await response.json();
    if (!response.ok || payload.code !== '200') {
      throw new Error(payload.detail || payload.msg || '保存失败');
    }
    draftValues[item.key] = item.sensitive ? '' : value;
    flash(payload.msg || '密钥已保存');
    await loadKeys();
  } catch (error) {
    flash(error instanceof Error ? error.message : '保存失败', true);
  } finally {
    savingKey.value = '';
  }
}

async function clearKey(item: ApiKeyItem) {
  if (!window.confirm(`清除“${item.label}”？清除后相关功能将无法使用，直到重新配置。`)) return;
  clearingKey.value = item.key;
  try {
    const response = await fetch(`/api/user/api-keys/${encodeURIComponent(item.key)}`, {
      method: 'DELETE',
      headers: { token: getToken() || '' },
    });
    if (response.status === 401) {
      notifyAuthChanged();
      throw new Error('登录已过期，请重新登录');
    }
    const payload = await response.json();
    if (!response.ok || payload.code !== '200') {
      throw new Error(payload.detail || payload.msg || '清除失败');
    }
    flash(payload.msg || '账号密钥已清除');
    await loadKeys();
  } catch (error) {
    flash(error instanceof Error ? error.message : '清除失败', true);
  } finally {
    clearingKey.value = '';
  }
}

async function saveAdminKey(item: SystemKeyItem) {
  const value = (adminDraftValues[item.key] || '').trim();
  if (item.is_sensitive && !value) {
    flash('请输入新的系统密钥', true);
    return;
  }
  savingAdminKey.value = item.key;
  try {
    const response = await fetch('/api/admin/api-keys', {
      method: 'PUT',
      headers: requestHeaders(),
      body: JSON.stringify({ key: item.key, value }),
    });
    if (response.status === 401) {
      notifyAuthChanged();
      throw new Error('登录已过期，请重新登录');
    }
    const payload = await response.json();
    if (!response.ok || payload.code !== '200') {
      throw new Error(payload.detail || payload.msg || '系统配置保存失败');
    }
    flash(payload.msg || '系统配置已保存，重启后端后生效');
    await loadSystemKeys();
  } catch (error) {
    flash(error instanceof Error ? error.message : '系统配置保存失败', true);
  } finally {
    savingAdminKey.value = '';
  }
}

onMounted(loadKeys);
</script>

<style scoped>
.secrets-view {
  --secret-ink: #191d31;
  --secret-muted: #80879a;
  --secret-line: rgba(94, 106, 145, 0.14);
  --secret-blue: #526cf2;
  position: relative;
  width: 100%;
  box-sizing: border-box;
  container-type: inline-size;
  display: block;
  padding: 30px clamp(20px, 4vw, 58px) 42px;
  overflow: auto;
  background:
    radial-gradient(circle at 78% 4%, rgba(81, 107, 243, 0.12), transparent 30%),
    linear-gradient(150deg, rgba(255, 255, 255, 0.5), rgba(240, 243, 251, 0.74));
  color: var(--secret-ink);
}

.secrets-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  padding-bottom: 24px;
  border-bottom: 1px solid var(--secret-line);
}

.eyebrow {
  color: #7380ac;
  font-size: calc(var(--wb-font-scale) * 8px);
  font-weight: 750;
  letter-spacing: 0.14em;
}

.secrets-heading h1 {
  margin: 8px 0 7px;
  font-family: Georgia, "Noto Serif SC", serif;
  font-size: calc(var(--wb-font-scale) * 30px);
  font-weight: 650;
  letter-spacing: -0.04em;
}

.secrets-heading p {
  max-width: 660px;
  margin: 0;
  color: var(--secret-muted);
  font-size: calc(var(--wb-font-scale) * 10px);
  line-height: 1.7;
}

.security-mark {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 8px;
  padding: 8px 11px;
  border: 1px solid rgba(38, 151, 101, 0.18);
  border-radius: 999px;
  background: rgba(236, 250, 243, 0.76);
  color: #27805d;
  font-size: calc(var(--wb-font-scale) * 8px);
  font-weight: 650;
}

.security-mark svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 1.8;
}

.secret-notice {
  margin-top: 24px;
  padding: 18px;
  border: 1px solid var(--secret-line);
  border-radius: 13px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  background: rgba(255, 255, 255, 0.7);
  color: #5c6378;
  font-size: calc(var(--wb-font-scale) * 10px);
}

.secret-notice a {
  color: var(--secret-blue);
}

.status-pulse {
  width: 8px;
  height: 8px;
  margin-right: 10px;
  border-radius: 50%;
  background: #5b7bff;
  box-shadow: 0 0 0 5px rgba(91, 123, 255, 0.1);
}

.secrets-layout {
  display: block;
  margin-top: 24px;
}

.secrets-groups {
  display: grid;
  gap: 12px;
  min-width: 0;
}

.system-section {
  display: grid;
  gap: 12px;
  margin-top: 22px;
  padding-top: 22px;
  border-top: 1px solid var(--secret-line);
}

.system-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
}

.system-heading h2 {
  margin: 6px 0 4px;
  color: #353b50;
  font-size: calc(var(--wb-font-scale) * 17px);
  letter-spacing: -0.025em;
}

.system-heading p {
  margin: 0;
  color: #8f95a6;
  font-size: calc(var(--wb-font-scale) * 8px);
  line-height: 1.6;
}

.admin-mark {
  flex-shrink: 0;
  padding: 5px 9px;
  border: 1px solid rgba(82, 108, 242, 0.14);
  border-radius: 999px;
  background: rgba(82, 108, 242, 0.06);
  color: #526cf2;
  font-size: calc(var(--wb-font-scale) * 8px);
  font-weight: 650;
}

.secret-group {
  min-width: 0;
  border: 1px solid var(--secret-line);
  border-radius: 14px;
  overflow: hidden;
  background: rgba(255, 255, 255, 0.72);
  box-shadow: 0 12px 35px rgba(62, 72, 111, 0.05);
}

.system-group {
  background: rgba(250, 250, 253, 0.74);
}

.secret-group > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 13px 16px;
  border-bottom: 1px solid var(--secret-line);
  background: rgba(247, 248, 252, 0.78);
}

.secret-group > header span {
  font-size: calc(var(--wb-font-scale) * 10px);
  font-weight: 700;
}

.secret-group > header small {
  color: #a0a6b5;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.secret-row {
  display: grid;
  grid-template-columns: minmax(150px, 0.7fr) minmax(240px, 1.3fr);
  align-items: center;
  gap: 18px;
  padding: 15px 16px;
  border-bottom: 1px solid var(--secret-line);
}

.secret-row:last-child {
  border-bottom: 0;
}

.secret-copy {
  min-width: 0;
}

.secret-label {
  display: flex;
  align-items: center;
  gap: 7px;
  color: #4d5469;
  font-size: calc(var(--wb-font-scale) * 9px);
  font-weight: 650;
}

.secret-label i {
  padding: 2px 5px;
  border-radius: 999px;
  background: rgba(124, 131, 150, 0.09);
  color: #9298a7;
  font-size: calc(var(--wb-font-scale) * 7px);
  font-style: normal;
  font-weight: 600;
}

.secret-label i.user {
  background: rgba(49, 166, 112, 0.1);
  color: #2d8560;
}

.secret-label i.environment {
  background: rgba(82, 108, 242, 0.08);
  color: #526cf2;
}

.secret-label i.system {
  background: rgba(111, 103, 151, 0.08);
  color: #716a93;
}

.secret-copy small {
  display: block;
  margin-top: 4px;
  color: #989eae;
  font-size: calc(var(--wb-font-scale) * 8px);
  line-height: 1.5;
}

.secret-control {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 6px;
}

.secret-input {
  position: relative;
  flex: 1;
  min-width: 0;
}

.secret-input input {
  width: 100%;
  height: 36px;
  padding: 0 36px 0 11px;
  border: 1px solid rgba(100, 111, 143, 0.16);
  border-radius: 8px;
  outline: none;
  background: rgba(255, 255, 255, 0.88);
  color: #4d5469;
  font: inherit;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: calc(var(--wb-font-scale) * 9px);
  transition: border-color 150ms ease, box-shadow 150ms ease;
}

.secret-input input:focus {
  border-color: rgba(82, 108, 242, 0.4);
  box-shadow: 0 0 0 3px rgba(82, 108, 242, 0.07);
}

.secret-input button {
  position: absolute;
  top: 50%;
  right: 5px;
  width: 27px;
  height: 27px;
  transform: translateY(-50%);
  border: 0;
  border-radius: 6px;
  display: grid;
  place-items: center;
  background: transparent;
  color: #9ba2b2;
  cursor: pointer;
}

.secret-input button:hover {
  background: rgba(82, 108, 242, 0.07);
  color: var(--secret-blue);
}

.secret-input button svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 1.7;
}

.save-secret,
.clear-secret {
  height: 34px;
  padding: 0 10px;
  border-radius: 8px;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8px);
  cursor: pointer;
}

.save-secret {
  border: 0;
  background: #20263e;
  color: white;
}

.clear-secret {
  border: 1px solid rgba(190, 74, 74, 0.14);
  background: transparent;
  color: #b35656;
}

.save-secret:disabled,
.clear-secret:disabled {
  opacity: 0.5;
  cursor: wait;
}

.secret-message {
  margin: 0;
  padding: 10px 13px;
  border: 1px solid rgba(40, 151, 102, 0.16);
  border-radius: 9px;
  background: rgba(236, 250, 243, 0.7);
  color: #2e805e;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.secret-message.error {
  border-color: rgba(193, 72, 72, 0.16);
  background: rgba(255, 242, 242, 0.72);
  color: #ae4c4c;
}

@container (max-width: 680px) {
  .secret-row {
    grid-template-columns: 1fr;
    gap: 10px;
  }
}

@container (max-width: 560px) {
  .secrets-heading {
    display: block;
  }

  .security-mark {
    width: fit-content;
    margin-top: 14px;
  }

  .secret-control {
    flex-wrap: wrap;
  }

  .secret-input {
    flex-basis: 100%;
  }
}
</style>
