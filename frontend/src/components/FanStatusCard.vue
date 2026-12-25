<script setup lang="ts">
import { computed } from 'vue'

import type { FanStatus, FanStatusState } from '../types'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ fan: FanStatus }>()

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

const meta = computed(
  () => statusMap[props.fan.status as Exclude<FanStatusState, 'unknown'>] ?? {
    label: 'Неизвестный статус',
    tone: 'danger' as const,
  },
)

const tone = computed(() => meta.value.tone)
</script>

<template>
  <article
    class="fan-card"
    :class="`is-${tone}`"
    :data-fan-index="fan.index"
    :data-status="fan.status"
    :aria-label="`Вентилятор ${fan.index}: ${meta.label} (${fan.status})`"
  >
    <div class="fan-card-top">
      <span class="fan-lamp" aria-hidden="true"></span>
      <div class="fan-name">
        <h3>Вентилятор {{ fan.index }}</h3>
        <p>Статус SNMP: {{ fan.status_code ?? '—' }}</p>
      </div>
      <span class="fan-code" aria-hidden="true">
        <AppIcon name="fan" :size="19" />
      </span>
    </div>
    <div class="fan-card-value">
      <div>
        <p class="fan-label">Состояние</p>
        <p class="fan-state">{{ meta.label }}</p>
      </div>
      <span class="fan-status">{{ fan.status }}</span>
    </div>
  </article>
</template>

<style scoped>
.fan-card {
  --fan-tone: var(--text-3);
  --fan-soft: var(--surface-2);
  --fan-border: var(--border);
  --fan-glow: transparent;

  position: relative;
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-width: 0;
  padding: 18px;
  overflow: hidden;
  border: 1px solid var(--fan-border);
  border-radius: var(--radius-lg);
  background:
    radial-gradient(180px 110px at 0% 0%, var(--fan-soft), transparent 78%),
    var(--surface);
  box-shadow: var(--shadow-sm);
}

.fan-card.is-ok {
  --fan-tone: var(--success);
  --fan-soft: var(--success-soft);
  --fan-border: var(--success-border);
  --fan-glow: rgb(46 211 143 / 0.5);
}

.fan-card.is-warning {
  --fan-tone: var(--warning);
  --fan-soft: var(--warning-soft);
  --fan-border: var(--warning-border);
  --fan-glow: rgb(245 179 53 / 0.5);
}

.fan-card.is-danger {
  --fan-tone: var(--danger);
  --fan-soft: var(--danger-soft);
  --fan-border: var(--danger-border);
  --fan-glow: rgb(239 86 86 / 0.5);
}

.fan-card-top {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}

.fan-lamp {
  width: 15px;
  height: 15px;
  flex: none;
  border: 1px solid var(--fan-tone);
  border-radius: 50%;
  background: var(--fan-tone);
  box-shadow:
    0 0 0 4px var(--fan-soft),
    0 0 18px 2px var(--fan-glow);
}

.fan-name {
  min-width: 0;
  flex: 1;
}

.fan-name h3 {
  color: var(--text);
  font-size: 13.5px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.35;
}

.fan-name p {
  margin-top: 2px;
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  line-height: 1.45;
}

.fan-code {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 10px;
  background: var(--fan-soft);
  color: var(--fan-tone);
}

.fan-card-value {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.fan-label {
  color: var(--text-3);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.09em;
  line-height: 1.4;
  text-transform: uppercase;
}

.fan-state {
  margin-top: 3px;
  color: var(--text);
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.35;
}

.fan-status {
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

@media (max-width: 720px) {
  .fan-card {
    gap: 14px;
    padding: 16px;
  }
}
</style>
