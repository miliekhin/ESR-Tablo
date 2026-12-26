<script setup lang="ts">
import { computed } from 'vue'

import type { HostAvailabilityBucket, HostStatus } from '../types'

const props = defineProps<{
  buckets: HostAvailabilityBucket[]
}>()

const stateLabels: Record<HostStatus, string> = {
  up: 'доступен',
  down: 'недоступен',
  unknown: 'нет данных',
  disabled: 'мониторинг отключен',
}

const shortTime = new Intl.DateTimeFormat('ru-RU', {
  hour: '2-digit',
  minute: '2-digit',
})

const summary = computed(() => {
  if (!props.buckets.length) return 'Нет данных о доступности за 24 часа'
  const up = props.buckets.filter((bucket) => bucket.state === 'up').length
  const down = props.buckets.filter((bucket) => bucket.state === 'down').length
  const unknown = props.buckets.length - up - down
  const parts: string[] = []
  if (up) parts.push(`${up} ч без сбоев`)
  if (down) parts.push(`${down} ч со сбоями`)
  if (unknown) parts.push(`${unknown} ч без данных`)
  return `Доступность за 24 часа: ${parts.join(', ')}`
})

function bucketTitle(bucket: HostAvailabilityBucket): string {
  const start = new Date(bucket.at)
  const end = new Date(start.getTime() + 60 * 60 * 1000)
  const counts =
    bucket.state === 'unknown'
      ? 'опросов не было'
      : `успешных: ${bucket.successful_checks}, неуспешных: ${bucket.failed_checks}`
  return `Каждый столбец — один час за последние 24 часа. ${shortTime.format(start)}–${shortTime.format(end)} · ${stateLabels[bucket.state]} · ${counts}`
}
</script>

<template>
  <div class="availability-bars" role="img" :aria-label="summary">
    <span
      v-for="bucket in buckets"
      :key="bucket.at"
      class="availability-hour"
      :class="`is-${bucket.state}`"
      :title="bucketTitle(bucket)"
      aria-hidden="true"
    ></span>
  </div>
</template>

<style scoped>
.availability-bars {
  display: flex;
  align-items: stretch;
  gap: 3px;
  width: 100%;
  height: 28px;
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-2);
}

.availability-hour {
  flex: 1 1 0;
  min-width: 3px;
  max-width: 10px;
  border-radius: 3px;
  transform-origin: center bottom;
  transition:
    transform var(--dur) var(--ease),
    opacity var(--dur) var(--ease);
}

.availability-hour:hover {
  opacity: 0.78;
  transform: scaleY(1.12);
}

.availability-hour.is-up {
  background: var(--success);
}

.availability-hour.is-down {
  background: var(--danger);
}

.availability-hour.is-unknown {
  background: var(--border-strong);
  opacity: 0.65;
}

.availability-hour.is-disabled {
  background: var(--border-strong);
  opacity: 0.4;
}

@media (prefers-reduced-motion: reduce) {
  .availability-hour {
    transition: none;
  }

  .availability-hour:hover {
    transform: none;
  }
}
</style>
