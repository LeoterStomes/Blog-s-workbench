<template>
  <section class="settings-card appearance-settings-card">
    <div class="settings-card-head">
      <span>界面外观</span>
      <small>仅保存在本机</small>
    </div>

    <div class="appearance-grid">
      <label class="appearance-slider">
        <span>面板不透明度 <strong>{{ Math.round(opacity * 100) }}%</strong></span>
        <input v-model.number="opacity" type="range" min="0.1" max="1" step="0.05" />
      </label>

      <label class="appearance-slider">
        <span>背景模糊度 <strong>{{ Math.round(blur) }}px</strong></span>
        <input v-model.number="blur" type="range" min="0" max="30" step="1" />
      </label>

      <div class="appearance-presets">
        <span>面板预设</span>
        <div>
          <button
            v-for="preset in presets"
            :key="preset.label"
            type="button"
            :class="{ active: opacity === preset.opacity && blur === preset.blur }"
            @click="applyPreset(preset)"
          >
            {{ preset.label }}
          </button>
        </div>
      </div>

      <div class="appearance-dark">
        <span>
          <strong>深色模式</strong>
          <small>{{ dark ? '已开启暗色背景' : '当前使用亮色背景' }}</small>
        </span>
        <button
          type="button"
          class="appearance-switch"
          :class="{ active: dark }"
          :aria-pressed="dark"
          @click="toggleDark"
        >
          <span />
        </button>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';

const opacity = ref(0.75);
const blur = ref(12);
const dark = ref(false);
const presets = [
  { label: '透亮', opacity: 0.4, blur: 4 },
  { label: '默认', opacity: 0.75, blur: 12 },
  { label: '磨砂', opacity: 0.9, blur: 24 },
];

function applyPanelStyle(nextOpacity = opacity.value, nextBlur = blur.value) {
  document.documentElement.style.setProperty('--panel-opacity', String(nextOpacity));
  document.documentElement.style.setProperty('--panel-blur', `${nextBlur}px`);
}

function applyPreset(preset: typeof presets[number]) {
  opacity.value = preset.opacity;
  blur.value = preset.blur;
}

function toggleDark() {
  dark.value = !dark.value;
  document.documentElement.classList.toggle('dark-mode', dark.value);
  localStorage.setItem('dark-mode', String(dark.value));
}

watch([opacity, blur], () => {
  applyPanelStyle();
  localStorage.setItem('panel-style', JSON.stringify({
    opacity: opacity.value,
    blur: blur.value,
  }));
});

onMounted(() => {
  try {
    const saved = JSON.parse(localStorage.getItem('panel-style') || '{}');
    if (Number.isFinite(saved.opacity)) opacity.value = saved.opacity;
    if (Number.isFinite(saved.blur)) blur.value = saved.blur;
  } catch {
    // Keep defaults when local settings are invalid.
  }
  dark.value = localStorage.getItem('dark-mode') === 'true';
  document.documentElement.classList.toggle('dark-mode', dark.value);
  applyPanelStyle();
});

onBeforeUnmount(() => {
  document.documentElement.classList.toggle(
    'dark-mode',
    localStorage.getItem('dark-mode') === 'true',
  );
});
</script>

<style scoped>
.appearance-settings-card {
  grid-column: 1 / -1;
}

.appearance-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px 18px;
}

.appearance-slider {
  display: grid;
  gap: 9px;
  color: #878e9f;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.appearance-slider > span {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}

.appearance-slider strong {
  color: #5b6276;
  font-weight: 650;
}

.appearance-slider input {
  width: 100%;
  height: 5px;
  accent-color: var(--wb-blue);
  cursor: pointer;
}

.appearance-presets {
  display: grid;
  gap: 8px;
  color: #878e9f;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.appearance-presets > div {
  display: flex;
  gap: 6px;
}

.appearance-presets button {
  height: 30px;
  flex: 1;
  border: 1px solid var(--wb-line);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.68);
  color: #72798c;
  font: inherit;
  cursor: pointer;
}

.appearance-presets button.active {
  border-color: rgba(91, 123, 255, 0.28);
  background: rgba(91, 123, 255, 0.08);
  color: var(--wb-blue-deep);
}

.appearance-dark {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 12px;
  border-radius: 9px;
  background: rgba(239, 242, 248, 0.65);
}

.appearance-dark > span {
  display: grid;
  gap: 3px;
}

.appearance-dark strong {
  color: #565d71;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.appearance-dark small {
  color: #9ca2b1;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.appearance-switch {
  position: relative;
  width: 38px;
  height: 21px;
  flex-shrink: 0;
  border: 0;
  border-radius: 999px;
  background: #d1d5df;
  cursor: pointer;
  transition: background 160ms ease;
}

.appearance-switch span {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 15px;
  height: 15px;
  border-radius: 50%;
  background: white;
  box-shadow: 0 1px 4px rgba(35, 42, 68, 0.18);
  transition: transform 160ms ease;
}

.appearance-switch.active {
  background: var(--wb-blue);
}

.appearance-switch.active span {
  transform: translateX(17px);
}

@media (max-width: 760px) {
  .appearance-grid {
    grid-template-columns: 1fr;
  }
}
</style>
