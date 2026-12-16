<template>
  <div>
    <div class="flex items-center justify-between mb-4">
      <input v-model="search" @input="load" placeholder="搜索用户..." class="px-4 py-2 border rounded-lg text-sm w-64 outline-none focus:ring-2 focus:ring-brand-500" />
    </div>

    <div class="bg-white rounded-xl shadow-sm overflow-hidden">
      <table class="w-full text-sm">
        <thead class="bg-gray-50 text-gray-500">
          <tr>
            <th class="text-left px-4 py-3 font-medium">ID</th>
            <th class="text-left px-4 py-3 font-medium">用户名</th>
            <th class="text-left px-4 py-3 font-medium">昵称</th>
            <th class="text-left px-4 py-3 font-medium">邮箱</th>
            <th class="text-left px-4 py-3 font-medium w-20">角色</th>
            <th class="text-left px-4 py-3 font-medium w-20">状态</th>
            <th class="text-right px-4 py-3 font-medium w-40">操作</th>
          </tr>
        </thead>
        <tbody class="divide-y">
          <tr v-for="u in users" :key="u.id" class="hover:bg-gray-50">
            <td class="px-4 py-3 text-gray-400">{{ u.id }}</td>
            <td class="px-4 py-3 text-gray-800">{{ u.username }}</td>
            <td class="px-4 py-3 text-gray-600">{{ u.nickname || '-' }}</td>
            <td class="px-4 py-3 text-gray-500">{{ u.email || '-' }}</td>
            <td class="px-4 py-3">
              <span class="text-xs px-2 py-0.5 rounded-full" :class="roleBadge(u.userType)">{{ roleName(u.userType) }}</span>
            </td>
            <td class="px-4 py-3">
              <span :class="u.status === 1 ? 'text-green-600' : 'text-red-500'" class="text-xs">{{ u.status === 1 ? '正常' : '禁用' }}</span>
            </td>
            <td class="px-4 py-3 text-right">
              <div class="flex items-center justify-end gap-3">
                <button @click="openMcpAccess(u)" class="text-xs text-brand-600 hover:text-brand-700">MCP 权限</button>
                <button @click="toggleStatus(u)" class="text-xs" :class="u.status === 1 ? 'text-red-500 hover:text-red-600' : 'text-green-600 hover:text-green-700'">
                  {{ u.status === 1 ? '禁用' : '启用' }}
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="mcpUser" class="fixed inset-0 z-50 grid place-items-center bg-gray-900/35 p-6" @click.self="mcpUser = null">
      <section class="w-full max-w-xl overflow-hidden rounded-2xl bg-white shadow-2xl">
        <header class="flex items-start justify-between border-b border-gray-100 px-5 py-4">
          <div>
            <h3 class="text-base font-semibold text-gray-800">MCP 权限</h3>
            <p class="mt-1 text-xs text-gray-400">{{ mcpUser.username }} · 仅管理员可分配</p>
          </div>
          <button type="button" class="text-xl leading-none text-gray-400 hover:text-gray-700" @click="mcpUser = null">×</button>
        </header>
        <div class="max-h-[60vh] overflow-auto p-5">
          <div v-if="mcpLoading" class="py-8 text-center text-sm text-gray-400">正在读取 MCP 服务...</div>
          <div v-else-if="mcpServers.length === 0" class="py-8 text-center text-sm text-gray-400">当前没有已连接的 MCP 服务</div>
          <div v-else class="space-y-2">
            <div v-for="server in mcpServers" :key="server.name" class="flex items-center justify-between gap-4 rounded-xl border border-gray-100 px-4 py-3">
              <div>
                <strong class="text-sm font-medium text-gray-700">{{ server.name }}</strong>
                <p class="mt-1 text-xs text-gray-400">{{ server.transport.toUpperCase() }} · {{ server.tool_count }} 个工具</p>
              </div>
              <div class="flex items-center gap-3">
                <span class="text-xs" :class="server.allowed ? 'text-green-600' : 'text-gray-400'">
                  {{ server.inherited ? '管理员默认拥有' : server.allowed ? '已授权' : '未授权' }}
                </span>
                <button
                  v-if="!server.inherited"
                  type="button"
                  class="relative h-6 w-11 rounded-full transition-colors"
                  :class="server.allowed ? 'bg-brand-600' : 'bg-gray-200'"
                  :disabled="mcpSaving === server.name"
                  @click="toggleMcpServer(server)"
                >
                  <span class="absolute top-1 h-4 w-4 rounded-full bg-white shadow transition-all" :class="server.allowed ? 'left-6' : 'left-1'" />
                </button>
              </div>
            </div>
          </div>
          <p v-if="mcpMessage" class="mt-3 text-xs" :class="mcpError ? 'text-red-500' : 'text-green-600'">{{ mcpMessage }}</p>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue';
import { getToken } from '@lib/auth';

const api = (url: string, opts?: RequestInit) =>
  fetch(url, { ...opts, headers: { ...opts?.headers, token: getToken() || '', 'Content-Type': 'application/json' } }).then(r => r.json());

const users = ref<any[]>([]);
const search = ref('');
const mcpUser = ref<any | null>(null);
const mcpServers = ref<any[]>([]);
const mcpLoading = ref(false);
const mcpSaving = ref('');
const mcpMessage = ref('');
const mcpError = ref(false);

onMounted(load);

async function load() {
  const params = new URLSearchParams({ size: '50' });
  if (search.value) params.set('username', search.value);
  const r = await api(`/api/user/page?${params}`);
  users.value = r?.data?.records || [];
}

function roleName(t: number) {
  if (t === 2) return '管理员';
  if (t === 3) return '医生';
  return '用户';
}
function roleBadge(t: number) {
  if (t === 2) return 'bg-purple-50 text-purple-600';
  return 'bg-gray-100 text-gray-500';
}

async function toggleStatus(u: any) {
  const newStatus = u.status === 1 ? 0 : 1;
  await api(`/api/user/${u.id}/status?status=${newStatus}`, { method: 'PUT' });
  load();
}

async function openMcpAccess(user: any) {
  mcpUser.value = user;
  mcpLoading.value = true;
  mcpMessage.value = '';
  mcpError.value = false;
  try {
    const result = await api(`/api/admin/mcp-access/${user.id}`);
    if (result?.code !== '200') throw new Error(result?.detail || result?.msg || 'MCP 权限读取失败');
    mcpServers.value = result.data?.servers || [];
  } catch (error) {
    mcpServers.value = [];
    mcpMessage.value = error instanceof Error ? error.message : 'MCP 权限读取失败';
    mcpError.value = true;
  } finally {
    mcpLoading.value = false;
  }
}

async function toggleMcpServer(server: any) {
  if (!mcpUser.value || mcpSaving.value) return;
  mcpSaving.value = server.name;
  mcpMessage.value = '';
  try {
    const result = await api(`/api/admin/mcp-access/${mcpUser.value.id}`, {
      method: 'PUT',
      body: JSON.stringify({ server: server.name, enabled: !server.allowed }),
    });
    if (result?.code !== '200') throw new Error(result?.detail || result?.msg || 'MCP 权限更新失败');
    server.allowed = !server.allowed;
    mcpMessage.value = `${server.name} 已${server.allowed ? '授权' : '关闭'}`;
    mcpError.value = false;
  } catch (error) {
    mcpMessage.value = error instanceof Error ? error.message : 'MCP 权限更新失败';
    mcpError.value = true;
  } finally {
    mcpSaving.value = '';
  }
}
</script>
