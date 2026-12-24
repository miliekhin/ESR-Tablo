<script setup lang="ts">
import {
  Chart,
  Filler,
  LineController,
  LineElement,
  LinearScale,
  PointElement,
  Tooltip,
  type ChartConfiguration,
  type ChartOptions,
} from 'chart.js'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { useThemeStore } from '../stores/theme'
import type { LatestMetric, MetricKey, MetricPoint, MetricsRange } from '../types'
import {
  METRICS_RANGES,
  calculateMetricStats,
  formatFullDateTime,
  formatMetric,
  formatPercentNumber,
  formatTick,
  metricLabel,
  metricUnit,
} from '../utils/metrics'
import AppIcon from './AppIcon.vue'

Chart.register(LineController, LineElement, LinearScale, PointElement, Tooltip, Filler)

type ChartPoint = { x: number; y: number | null }

const props = defineProps<{
  kind: MetricKey
  title: string
  description: string
  points: MetricPoint[]
  latest: LatestMetric | null
  range: MetricsRange
  from: string
  to: string
  refreshing?: boolean
}>()

const themeStore = useThemeStore()
const canvas = ref<HTMLCanvasElement | null>(null)
let chart: Chart<'line', ChartPoint[]> | null = null

const stats = computed(() => calculateMetricStats(props.points, props.kind))
const current = computed<number | null>(() => {
  const latestValue = props.latest?.[props.kind]
  if (latestValue !== null && latestValue !== undefined) return latestValue
  const values = props.points
    .map((point) => point[props.kind])
    .filter((value): value is number => value !== null)
  return values.length ? values[values.length - 1] : null
})
const hasData = computed(() => stats.value.count > 0)
const rangeTitle = computed(
  () => METRICS_RANGES.find((option) => option.key === props.range)?.title ?? '',
)
const currentLabel = computed(() => formatMetric(current.value, props.kind))
const currentUnit = computed(() => metricUnit(props.kind))
const rangeText = computed(() => `за период ${rangeTitle.value.replace(/^за /, '')}`)
const metricIcon = computed(() => {
  if (props.kind === 'cpu') return 'cpu'
  if (props.kind === 'ram') return 'memory'
  return 'thermometer'
})

const chartAriaLabel = computed(() => {
  const statsText = hasData.value
    ? `Минимум ${formatMetric(stats.value.min, props.kind)}, среднее ${formatMetric(stats.value.avg, props.kind)}, максимум ${formatMetric(stats.value.max, props.kind)} ${rangeTitle.value}.`
    : 'Данных за выбранный период нет.'
  return `График «${props.title}»: текущее значение ${currentLabel.value}. ${statsText}`
})

function cssVar(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

function withAlpha(color: string, alpha: number): string {
  const match = color.trim().match(/^#([0-9a-f]{6})$/i)
  if (!match) return color
  const value = Number.parseInt(match[1], 16)
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`
}

function destroyChart(): void {
  chart?.destroy()
  chart = null
}

function renderChart(): void {
  destroyChart()
  if (!canvas.value || !hasData.value) return

  const lineColor =
    props.kind === 'cpu'
      ? cssVar('--accent', '#2563eb')
      : props.kind === 'ram'
        ? cssVar('--success', '#0b8f61')
        : cssVar('--warning', '#a45d07')
  const textColor = cssVar('--text-3', '#78879d')
  const borderColor = cssVar('--border', '#e2e8f2')
  const surface = cssVar('--surface', '#ffffff')
  const fontFamily = cssVar('--font-sans', 'Segoe UI, sans-serif')
  const data: ChartPoint[] = props.points.map((point) => ({
    x: Date.parse(point.t),
    y: point[props.kind],
  }))
  const showPoints = stats.value.count <= 8
  const seriesLabel = metricLabel(props.kind)
  const min = Date.parse(props.from)
  const max = Date.parse(props.to)
  const isTemperature = props.kind === 'cpu_temperature'
  const temperatureMax = Math.min(
    110,
    Math.max(60, Math.ceil(((stats.value.max ?? 0) + 5) / 10) * 10),
  )
  const yMax = isTemperature ? temperatureMax : 100
  const yStep = isTemperature ? (yMax <= 60 ? 15 : yMax <= 80 ? 20 : 25) : 25

  const options: ChartOptions<'line'> = {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    normalized: true,
    parsing: false,
    interaction: { mode: 'index', intersect: false },
    layout: { padding: { top: 6, right: 4, left: 0, bottom: 0 } },
    plugins: {
      legend: { display: false },
      tooltip: {
        enabled: true,
        displayColors: false,
        padding: 11,
        cornerRadius: 9,
        backgroundColor: cssVar('--text', '#142036'),
        titleColor: surface,
        bodyColor: surface,
        titleFont: { family: fontFamily, size: 11, weight: 500 },
        bodyFont: { family: fontFamily, size: 12.5, weight: 600 },
        titleMarginBottom: 5,
        callbacks: {
          title: (items) => {
            const value = items[0]?.parsed.x
            return typeof value === 'number' ? formatFullDateTime(value) : ''
          },
          label: (item) => `${seriesLabel}: ${formatMetric(item.parsed.y, props.kind)}`,
        },
      },
    },
    scales: {
      x: {
        type: 'linear',
        min: Number.isFinite(min) ? min : undefined,
        max: Number.isFinite(max) ? max : undefined,
        border: { display: false },
        grid: { display: false, drawTicks: false },
        ticks: {
          color: textColor,
          padding: 9,
          maxTicksLimit: 7,
          maxRotation: 0,
          minRotation: 0,
          font: { family: fontFamily, size: 10.5, weight: 500 },
          callback: (value) => formatTick(Number(value), props.range),
        },
      },
      y: {
        type: 'linear',
        min: 0,
        max: yMax,
        border: { display: false },
        grid: { color: withAlpha(borderColor, 0.72), drawTicks: false },
        ticks: {
          color: textColor,
          padding: 9,
          stepSize: yStep,
          font: { family: fontFamily, size: 10.5, weight: 500 },
          callback: (value) => `${value}${metricUnit(props.kind)}`,
        },
      },
    },
  }

  const config: ChartConfiguration<'line', ChartPoint[]> = {
    type: 'line',
    data: {
      datasets: [
        {
          label: seriesLabel,
          data,
          parsing: false,
          normalized: true,
          borderColor: lineColor,
          backgroundColor: withAlpha(lineColor, 0.13),
          fill: stats.value.count > 1 ? 'origin' : false,
          borderWidth: 2.2,
          tension: 0.3,
          spanGaps: false,
          pointRadius: showPoints ? 3 : 0,
          pointHoverRadius: 5,
          pointBorderWidth: 2,
          pointBorderColor: surface,
          pointBackgroundColor: lineColor,
          pointHoverBorderColor: surface,
          pointHoverBackgroundColor: lineColor,
          hoverBorderWidth: 2.4,
        },
      ],
    },
    options,
  }
  chart = new Chart(canvas.value, config)
}

onMounted(renderChart)
onBeforeUnmount(destroyChart)
watch(
  () => [props.points, props.latest, props.range, props.from, props.to, themeStore.theme],
  () => renderChart(),
)
</script>

<template>
  <article
    class="metric-card"
    :class="[`metric-card--${kind}`, { 'is-refreshing': refreshing }]"
    :data-metric="kind"
    :aria-labelledby="`metric-title-${kind}`"
    :aria-busy="refreshing ? 'true' : undefined"
  >
    <header class="metric-head">
      <div class="metric-heading">
        <span class="metric-icon" aria-hidden="true">
          <AppIcon :name="metricIcon" :size="21" />
        </span>
        <div>
          <h2 :id="`metric-title-${kind}`">{{ title }}</h2>
          <p>{{ description }}</p>
        </div>
      </div>
      <div class="metric-current" :aria-label="`Текущее значение: ${currentLabel}`">
        <span class="metric-value">{{ formatPercentNumber(current) }}</span>
        <span v-if="current !== null" class="metric-unit">{{ currentUnit }}</span>
      </div>
    </header>

    <div class="metric-chart">
      <template v-if="hasData">
        <canvas ref="canvas" role="img" :aria-label="chartAriaLabel"></canvas>
      </template>
      <div v-else class="metric-chart-empty">
        <AppIcon name="activity" :size="21" />
        <span>Нет данных по этому показателю за выбранный период</span>
      </div>
    </div>

    <dl v-if="hasData" class="metric-stats">
      <div>
        <dt>Минимум</dt>
        <dd>{{ formatMetric(stats.min, kind) }}</dd>
      </div>
      <div>
        <dt>Среднее</dt>
        <dd>{{ formatMetric(stats.avg, kind) }}</dd>
      </div>
      <div>
        <dt>Максимум</dt>
        <dd>{{ formatMetric(stats.max, kind) }}</dd>
      </div>
      <span class="metric-period">{{ rangeText }}</span>
    </dl>
  </article>
</template>

<style scoped>
.metric-card {
  --metric-color: var(--accent);
  --metric-soft: var(--accent-soft);
  --metric-border: var(--accent-border);
  --metric-text: var(--accent-text);

  position: relative;
  min-width: 0;
  padding: 22px 22px 20px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background:
    radial-gradient(460px 220px at 100% 0%, rgb(var(--metric-rgb) / 0.075), transparent 72%),
    var(--surface);
  box-shadow: var(--shadow-sm);
  transition:
    opacity var(--dur) var(--ease),
    border-color var(--dur) var(--ease);
}

.metric-card--cpu {
  --metric-color: var(--accent);
  --metric-soft: var(--accent-soft);
  --metric-border: var(--accent-border);
  --metric-text: var(--accent-text);
  --metric-rgb: var(--accent-rgb);
}

.metric-card--ram {
  --metric-color: var(--success);
  --metric-soft: var(--success-soft);
  --metric-border: var(--success-border);
  --metric-text: var(--success-text);
  --metric-rgb: var(--success-rgb);
}

.metric-card--cpu_temperature {
  --metric-color: var(--warning);
  --metric-soft: var(--warning-soft);
  --metric-border: var(--warning-border);
  --metric-text: var(--warning);
  --metric-rgb: var(--warning-rgb);
}

.metric-card::before {
  position: absolute;
  top: 0;
  left: 22px;
  width: 52px;
  height: 3px;
  border-radius: 0 0 4px 4px;
  background: var(--metric-color);
  content: '';
  opacity: 0.85;
}

.metric-card.is-refreshing {
  opacity: 0.72;
}

.metric-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.metric-heading {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  min-width: 0;
}

.metric-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  flex: none;
  border: 1px solid var(--metric-border);
  border-radius: 13px;
  background: var(--metric-soft);
  color: var(--metric-text);
}

.metric-heading h2 {
  padding-top: 1px;
  color: var(--text);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.35;
}

.metric-heading p {
  margin-top: 3px;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.5;
}

.metric-current {
  display: flex;
  align-items: baseline;
  flex: none;
  gap: 3px;
  color: var(--text);
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.045em;
  line-height: 1;
}

.metric-value {
  font-size: clamp(30px, 3vw, 39px);
  font-weight: 700;
}

.metric-unit {
  color: var(--text-3);
  font-size: 18px;
  font-weight: 600;
  letter-spacing: -0.02em;
}

.metric-chart {
  position: relative;
  height: clamp(195px, 20vw, 245px);
  margin-top: 19px;
  padding-top: 4px;
}

.metric-chart canvas {
  display: block;
  width: 100% !important;
  height: 100% !important;
}

.metric-chart-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 9px;
  height: 100%;
  padding: 16px;
  color: var(--text-3);
  font-size: 12.5px;
  text-align: center;
}

.metric-stats {
  display: flex;
  align-items: center;
  gap: clamp(16px, 2.5vw, 30px);
  margin: 12px 0 0;
  padding-top: 15px;
  border-top: 1px solid var(--border);
}

.metric-stats > div {
  min-width: 0;
}

.metric-stats dt {
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.055em;
  line-height: 1.4;
  text-transform: uppercase;
}

.metric-stats dd {
  margin: 3px 0 0;
  color: var(--text);
  font-size: 13.5px;
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  line-height: 1.35;
}

.metric-period {
  align-self: flex-end;
  margin-left: auto;
  padding-bottom: 2px;
  color: var(--text-3);
  font-size: 11px;
  line-height: 1.4;
  text-align: right;
}

@media (max-width: 1080px) {
  .metric-chart {
    height: 220px;
  }
}

@media (max-width: 720px) {
  .metric-card {
    padding: 20px 18px 18px;
    border-radius: var(--radius-lg);
  }

  .metric-card::before {
    left: 18px;
  }

  .metric-head {
    gap: 10px;
  }

  .metric-heading {
    gap: 10px;
  }

  .metric-icon {
    width: 38px;
    height: 38px;
    border-radius: 11px;
  }

  .metric-heading h2 {
    font-size: 15px;
  }

  .metric-heading p {
    font-size: 12px;
  }

  .metric-value {
    font-size: 30px;
  }

  .metric-chart {
    height: 205px;
    margin-top: 14px;
  }

  .metric-stats {
    gap: 18px;
    flex-wrap: wrap;
    margin-top: 8px;
    padding-top: 13px;
  }

  .metric-period {
    width: 100%;
    margin-left: 0;
    text-align: left;
  }
}
</style>
