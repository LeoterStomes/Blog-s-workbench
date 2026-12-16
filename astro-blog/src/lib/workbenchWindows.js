export const WORKBENCH_SECTIONS = [
  'overview',
  'articles',
  'notes',
  'assets',
  'profile',
  'secrets',
];

function snapshot(active, open, minimized) {
  return {
    active,
    open: [...open],
    minimized: [...minimized],
  };
}

function addUnique(values, value) {
  return values.includes(value) ? [...values] : [...values, value];
}

export function openWindow(state, section) {
  return snapshot(
    section,
    addUnique(state.open, section),
    state.minimized.filter(item => item !== section),
  );
}

export function minimizeWindow(state, section) {
  const open = addUnique(state.open, section);
  const minimized = addUnique(state.minimized, section);
  const remaining = open.filter(
    item => item !== section && !minimized.includes(item),
  );
  return snapshot(remaining[remaining.length - 1] || 'desktop', open, minimized);
}

export function restoreWindow(state, section) {
  return openWindow(state, section);
}

export function toggleTaskbarWindow(state, section) {
  if (
    state.active === section
    && !state.minimized.includes(section)
  ) {
    return minimizeWindow(state, section);
  }
  return restoreWindow(state, section);
}

export function closeWindow(state, section) {
  const open = state.open.filter(item => item !== section);
  const minimized = state.minimized.filter(item => item !== section);
  if (state.active !== section) {
    return snapshot(state.active, open, minimized);
  }
  const remaining = open.filter(item => !minimized.includes(item));
  return snapshot(remaining[remaining.length - 1] || 'desktop', open, minimized);
}

