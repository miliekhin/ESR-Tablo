<script setup lang="ts">
import { computed } from 'vue'

import type { HostAvailabilityBucket, HostAvailabilityScale, HostStatus } from '../types'
import { getHostAvailabilityScaleOption } from '../utils/availability'

const props = defineProps<{
  buckets: HostAvailabilityBucket[]
  scale: HostAvailabilityScale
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
  const option = getHostAvailabilityScaleOption(props.scale)
  if (!props.buckets.length) {
    return `Нет данных о доступности за ${option.windowLabel}, масштаб ${option.tooltipLabel}`
  }
  const up = props.buckets.filter((bucket) => bucket.state === 'up').length
  const down = props.buckets.filter((bucket) => bucket.state === 'down').length
  const unknown = props.buckets.length - up - down
  return `Доступность за ${option.windowLabel}, масштаб ${option.tooltipLabel}: доступно — ${up}, недоступно — ${down}, без данных — ${unknown}`
})

function bucketTitle(bucket: HostAvailabilityBucket): string {
  const option = getHostAvailabilityScaleOption(props.scale)
  const start = new Date(bucket.at)
  const end = new Date(start.getTime() + option.stepSeconds * 1000)
  const counts =
    bucket.state === 'unknown'
      ? 'опросов не было'
      : `успешных: ${bucket.successful_checks}, неуспешных: ${bucket.failed_checks}`
  return `Каждый индикатор — ${option.tooltipLabel} за последние ${option.windowLabel}. ${shortTime.format(start)}–${shortTime.format(end)} · ${stateLabels[bucket.state]} · ${counts}`
}
</script>

<template>
  <div
    class="availability-bars"
    role="img"
    :aria-label="summary"
  >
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
  display: grid;
  grid-template-columns: repeat(24, minmax(0, 1fr));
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
  width: 100%;
  min-width: 0;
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
