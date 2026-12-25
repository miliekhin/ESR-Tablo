<script setup lang="ts">
import { computed } from 'vue'

import type { FanStatus, FanStatusState } from '../types'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ fans: FanStatus[] }>()

type FanTone = 'ok' | 'warning' | 'danger'

const statusMap: Record<
  Exclude<FanStatusState, 'unknown'>,
  { label: string; tone: FanTone }
> = {
  normal: { label: 'Норма', tone: 'ok' },
  warning: { label: 'Предупреждение', tone: 'warning' },
  critical: { label: 'Критическое состояние', tone: 'danger' },
  shutdown: { label: 'Остановлен', tone: 'danger' },
  not_present: { label: 'Отсутствует', tone: 'danger' },
  not_functioning: { label: 'Неисправен', tone: 'danger' },
}

const rows = computed(() =>
  props.fans.map((fan) => {
    const meta = statusMap[fan.status as Exclude<FanStatusState, 'unknown'>] ?? {
      label: 'Неизвестный статус',
      tone: 'danger' as const,
    }
    return { fan, ...meta }
  }),
)
</script>

<template>
  <div class="fans-panel" role="list" aria-label="Статусы вентиляторов">
    <div
      v-for="row in rows"
      :key="row.fan.index"
      class="fan-row"
      :class="`is-${row.tone}`"
      :data-fan-index="row.fan.index"
      :data-status="row.fan.status"
      :aria-label="`Вентилятор ${row.fan.index}: ${row.label} (${row.fan.status})`"
      role="listitem"
    >
      <span class="fan-icon" aria-hidden="true">
        <AppIcon name="fan" :size="18" />
      </span>
      <span class="fan-name">Вентилятор {{ row.fan.index }}</span>
      <span class="fan-result">
        <span class="fan-state">{{ row.label }}</span>
        <span class="fan-status">{{ row.fan.status }}</span>
      </span>
    </div>
  </div>
</template>

<style scoped>
.fans-panel {
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.fan-row {
  --fan-tone: var(--text-3);
  --fan-soft: var(--surface-2);
  --fan-border: var(--border);

  display: grid;
  grid-template-columns: 34px minmax(0, 1fr) auto;
  align-items: center;
  column-gap: 12px;
  row-gap: 8px;
  padding: 14px 20px 14px 17px;
  border-bottom: 1px solid var(--border);
  border-left: 3px solid var(--fan-tone);
}

.fan-row:last-child {
  border-bottom: 0;
}

.fan-row.is-ok {
  --fan-tone: var(--success);
  --fan-soft: var(--success-soft);
  --fan-border: var(--success-border);
}

.fan-row.is-warning {
  --fan-tone: var(--warning);
  --fan-soft: var(--warning-soft);
  --fan-border: var(--warning-border);
}

.fan-row.is-danger {
  --fan-tone: var(--danger);
  --fan-soft: var(--danger-soft);
  --fan-border: var(--danger-border);
}

.fan-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: var(--fan-soft);
  color: var(--fan-tone);
}

.fan-name {
  min-width: 0;
  color: var(--text);
  font-size: 13.5px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.35;
}

.fan-result {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 9px 10px;
  min-width: 0;
}

.fan-state {
  color: var(--text);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  text-align: right;
}

.fan-status {
  display: inline-flex;
  padding: 3px 8px;
  border: 1px solid var(--fan-border);
  border-radius: 7px;
  background: var(--fan-soft);
  color: var(--fan-tone);
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.45;
}

@media (max-width: 560px) {
  .fan-row {
    grid-template-columns: 34px minmax(0, 1fr);
    padding: 14px 16px 14px 13px;
    column-gap: 10px;
  }

  .fan-result {
    grid-column: 2;
    justify-content: flex-start;
    gap: 8px;
  }

  .fan-state {
    text-align: left;
  }
}
</style>
