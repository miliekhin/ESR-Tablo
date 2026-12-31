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
  type ChartDataset,
  type ChartOptions,
} from 'chart.js'
import zoomPlugin from 'chartjs-plugin-zoom'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { apiRequest, errorMessage } from '../api/http'
import { useThemeStore } from '../stores/theme'
import type {
  HostLatencyPayload,
  HostLatencyPoint,
  MetricsRange,
} from '../types'
import {
  METRICS_RANGES,
  calculateLatencyAxisMax,
  formatDayTime,
  formatFullDateTime,
  formatTick,
} from '../utils/metrics'
import { asTooltipText } from '../utils/tooltipText'
import { useErrorToasts } from '../utils/useErrorToasts'
import AppIcon from './AppIcon.vue'

Chart.register(LineController, LineElement, LinearScale, PointElement, Tooltip, Filler, zoomPlugin)

type ChartPoint = { x: number; y: number | null }
type ZoomWindow = { min: number; max: number }

const props = defineProps<{
  hostId: number
  hostName: string
  refreshToken?: number
}>()

const themeStore = useThemeStore()
const errorToasts = useErrorToasts()
const selectedRange = ref<MetricsRange>('1h')
const payload = ref<HostLatencyPayload | null>(null)
const loading = ref(false)
const error = ref('')
const zoomed = ref(false)
const canvas = ref<HTMLCanvasElement | null>(null)

let mounted = false
let chart: Chart<'line', ChartPoint[]> | null = null
let controller: AbortController | null = null
let requestSeq = 0

const valueFormatter = new Intl.NumberFormat('ru-RU', {
  maximumFractionDigits: 2,
})

const latencyAxisTickFormatter = new Intl.NumberFormat('ru-RU', {
  maximumFractionDigits: 3,
})

const rangeTitle = computed(
  () =>
    METRICS_RANGES.find((option) => option.key === selectedRange.value)?.title ?? '',
)
const hasChartData = computed(() => (payload.value?.summary.checks ?? 0) > 0)
const hasFailedChecks = computed(() => (payload.value?.summary.failed_checks ?? 0) > 0)
const latencyAxisMax = computed(() => {
  const values = (payload.value?.points ?? [])
    .map((point) => point.response_ms)
    .filter((value): value is number => value !== null && Number.isFinite(value))
  return calculateLatencyAxisMax(values.length ? Math.max(...values) : null)
})
const updatedLabel = computed(() =>
  payload.value ? formatDayTime(payload.value.generated_at) : '',
)

const chartAriaLabel = computed(() => {
  const current = payload.value
  if (!current || !current.summary.checks) {
    return `График задержки ответов хоста ${props.hostName}. За выбранный период данных нет.`
  }
  const stats = current.summary
  return [
    `График задержки ответов хоста ${props.hostName} ${rangeTitle.value}.`,
    `Минимум ${formatLatency(stats.min_ms)}, среднее ${formatLatency(stats.avg_ms)}, максимум ${formatLatency(stats.max_ms)}.`,
    `Проверок: ${stats.checks}, неуспешных: ${stats.failed_checks}.`,
  ].join(' ')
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

function formatLatency(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return `${valueFormatter.format(value)} мс`
}

function syncZoomState(): void {
  zoomed.value = chart?.isZoomedOrPanned() ?? false
}

function destroyChart(): void {
  chart?.destroy()
  chart = null
  zoomed.value = false
}

function renderChart(restoreZoom?: ZoomWindow | null): void {
  destroyChart()
  const current = payload.value
  if (!canvas.value || !current || !current.summary.checks) return

  const points = current.points
  const baseMin = Date.parse(current.from)
  const baseMax = Date.parse(current.to)
  const lineColor = cssVar('--accent', '#2563eb')
  const downColor = cssVar('--danger', '#dc2626')
  const textColor = cssVar('--text-3', '#78879d')
  const borderColor = cssVar('--border', '#e2e8f2')
  const surface = cssVar('--surface', '#ffffff')
  const fontFamily = cssVar('--font-sans', 'Segoe UI, sans-serif')
  const pointsByTime = new Map<number, HostLatencyPoint>(
    points.map((point) => [Date.parse(point.t), point]),
  )
  const latencyData: ChartPoint[] = points.map((point) => ({
    x: Date.parse(point.t),
    y: point.response_ms,
  }))
  const downData: ChartPoint[] = points
    .filter((point) => point.failed_checks > 0)
    .map((point) => ({ x: Date.parse(point.t), y: 0 }))
  const responseValues = points
    .map((point) => point.response_ms)
    .filter((value): value is number => value !== null)
  const maxResponse = responseValues.length ? Math.max(...responseValues) : 0
  const yAxisMax = calculateLatencyAxisMax(maxResponse)
  const showResponsePoints = current.summary.successful_checks <= 24

  const datasets: ChartDataset<'line', ChartPoint[]>[] = [
    {
      label: 'Средняя задержка',
      data: latencyData,
      parsing: false,
      normalized: true,
      borderColor: lineColor,
      backgroundColor: withAlpha(lineColor, 0.13),
      fill: current.summary.successful_checks > 1 ? 'origin' : false,
      borderWidth: 2.2,
      tension: 0.25,
      cubicInterpolationMode: 'monotone',
      // Пустые бакеты между опросами не должны разрывать график: иначе при
      // интервале опроса больше шага шкалы линия исчезает и остаются только точки.
      spanGaps: true,
      pointRadius: showResponsePoints ? 3.4 : 0,
      pointHoverRadius: 5.5,
      pointBorderWidth: 2,
      pointBorderColor: surface,
      pointBackgroundColor: lineColor,
      pointHoverBorderColor: surface,
      pointHoverBackgroundColor: lineColor,
      order: 1,
    },
  ]
  if (downData.length) {
    datasets.push({
      label: 'Есть неуспешные проверки',
      data: downData,
      parsing: false,
      normalized: true,
      showLine: false,
      pointStyle: 'circle',
      pointRadius: 4.6,
      pointHoverRadius: 6.5,
      pointBorderWidth: 2,
      pointBorderColor: surface,
      pointBackgroundColor: downColor,
      pointHoverBorderColor: surface,
      pointHoverBackgroundColor: downColor,
      order: 0,
    })
  }

  const options: ChartOptions<'line'> = {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    normalized: true,
    parsing: false,
    interaction: { mode: 'nearest', intersect: false, axis: 'x' },
    layout: { padding: { top: 10, right: 8, left: 0, bottom: 0 } },
    plugins: {
      legend: { display: false },
      tooltip: {
        enabled: true,
        padding: 11,
        cornerRadius: 9,
        backgroundColor: cssVar('--text', '#142036'),
        titleColor: surface,
        bodyColor: surface,
        titleFont: { family: fontFamily, size: 11, weight: 500 },
        bodyFont: { family: fontFamily, size: 12, weight: 600 },
        titleMarginBottom: 5,
        callbacks: {
          title: (items) => {
            const value = Number(items[0]?.parsed.x)
            return asTooltipText(Number.isFinite(value) ? formatFullDateTime(value) : '')
          },
          label: (item) => {
            const point = pointsByTime.get(Number(item.parsed.x))
            if (item.datasetIndex === 1) {
              return asTooltipText(point
                ? `Неуспешные проверки: ${point.failed_checks}`
                : 'Есть неуспешные проверки')
            }
            return asTooltipText(`Средняя задержка: ${formatLatency(item.parsed.y)}`)
          },
          afterLabel: (item) => {
            if (item.datasetIndex !== 0) return ''
            const point = pointsByTime.get(Number(item.parsed.x))
            return asTooltipText(point && point.failed_checks > 0
              ? `Неуспешных проверок: ${point.failed_checks}`
              : '')
          },
        },
      },
      zoom: {
        limits: {
          x: {
            min: Number.isFinite(baseMin) ? baseMin : undefined,
            max: Number.isFinite(baseMax) ? baseMax : undefined,
            minRange: 60_000,
          },
        },
        pan: {
          enabled: true,
          mode: 'x',
          modifierKey: null,
          threshold: 8,
          onPan: syncZoomState,
          onPanComplete: syncZoomState,
        },
        zoom: {
          mode: 'x',
          wheel: { enabled: true, speed: 0.12, modifierKey: 'ctrl' },
          pinch: { enabled: false },
          onZoom: syncZoomState,
          onZoomComplete: syncZoomState,
        },
      },
    },
    scales: {
      x: {
        type: 'linear',
        min: Number.isFinite(baseMin) ? baseMin : undefined,
        max: Number.isFinite(baseMax) ? baseMax : undefined,
        border: { display: false },
        grid: { display: false, drawTicks: false },
        ticks: {
          color: textColor,
          padding: 9,
          maxTicksLimit: 7,
          maxRotation: 0,
          minRotation: 0,
          font: { family: fontFamily, size: 10.5, weight: 500 },
          callback: (value) => {
            const span = chart
              ? chart.scales.x.max - chart.scales.x.min
              : baseMax - baseMin
            return formatTick(Number(value), span <= 24 * 60 * 60 * 1000 ? '24h' : '7d')
          },
        },
      },
      y: {
        type: 'linear',
        min: 0,
        max: yAxisMax,
        beginAtZero: true,
        grace: 0,
        border: { display: false },
        grid: { color: withAlpha(borderColor, 0.72), drawTicks: false },
        ticks: {
          color: textColor,
          padding: 9,
          font: { family: fontFamily, size: 10.5, weight: 500 },
          callback: (value) =>
            `${latencyAxisTickFormatter.format(Number(value))} мс`,
        },
      },
    },
  }

  const config: ChartConfiguration<'line', ChartPoint[]> = {
    type: 'line',
    data: { datasets },
    options,
  }
  chart = new Chart(canvas.value, config)
  if (restoreZoom && restoreZoom.max > restoreZoom.min) {
    chart.zoomScale('x', { min: restoreZoom.min, max: restoreZoom.max })
  }
  syncZoomState()
}

async function loadLatency(
  kind: 'initial' | 'refresh',
  options: { resetZoom?: boolean } = {},
): Promise<void> {
  const seq = ++requestSeq
  controller?.abort()
  const nextController = new AbortController()
  controller = nextController
  if (kind === 'initial') {
    payload.value = null
    error.value = ''
    destroyChart()
  } else if (options.resetZoom) {
    chart?.resetZoom('none')
    syncZoomState()
  }
  loading.value = true
  try {
    const result = await apiRequest<HostLatencyPayload>(
      `/hosts/${props.hostId}/latency/`,
      { query: { range: selectedRange.value }, signal: nextController.signal },
    )
    if (!mounted || seq !== requestSeq) return
    const previousZoom =
      !options.resetZoom && zoomed.value && chart
        ? { min: chart.scales.x.min, max: chart.scales.x.max }
        : null
    payload.value = result
    error.value = ''
    errorToasts.resolve('latency')
    await nextTick()
    if (!mounted || seq !== requestSeq) return
    renderChart(previousZoom)
  } catch (caught) {
    if (!mounted || seq !== requestSeq || nextController.signal.aborted) return
    const message = errorMessage(
      caught,
      'Не удалось загрузить график задержек. Проверьте соединение и попробуйте ещё раз.',
    )
    error.value = message
    errorToasts.notify('latency', message)
  } finally {
    if (seq === requestSeq) {
      loading.value = false
      if (controller === nextController) controller = null
    }
  }
}

function selectRange(range: MetricsRange): void {
  if (range === selectedRange.value) return
  selectedRange.value = range
  errorToasts.resolve('latency')
  if (payload.value) {
    void loadLatency('refresh', { resetZoom: true })
  } else {
    void loadLatency('initial')
  }
}

function retry(): void {
  errorToasts.resolve('latency')
  void loadLatency(payload.value ? 'refresh' : 'initial')
}

function zoomIn(): void {
  chart?.zoom(1.5)
  syncZoomState()
}

function zoomOut(): void {
  chart?.zoom(1 / 1.5)
  syncZoomState()
}

function resetZoom(): void {
  chart?.resetZoom('none')
  syncZoomState()
}

watch(
  () => props.refreshToken,
  () => {
    if (!mounted || loading.value) return
    void loadLatency('refresh')
  },
)

watch(
  () => themeStore.theme,
  () => {
    if (!payload.value) return
    const previousZoom =
      zoomed.value && chart ? { min: chart.scales.x.min, max: chart.scales.x.max } : null
    renderChart(previousZoom)
  },
)

onMounted(() => {
  mounted = true
  void loadLatency('initial')
})

onBeforeUnmount(() => {
  mounted = false
  requestSeq += 1
  controller?.abort()
  destroyChart()
})
</script>

<template>
  <section
    :id="`host-latency-${hostId}`"
    class="latency-panel"
    :aria-label="`График задержки ответов хоста ${hostName}`"
    :aria-busy="loading"
  >
    <header class="latency-header">
      <div class="latency-heading">
        <span class="latency-icon" aria-hidden="true">
          <AppIcon name="activity" :size="20" />
        </span>
        <div class="latency-heading-copy">
          <h3>Задержка ответов</h3>
          <p>
            {{ hostName }}
            <template v-if="payload?.host.ip"> · {{ payload.host.ip }}</template>
            <template v-if="updatedLabel"> · обновлено {{ updatedLabel }}</template>
          </p>
        </div>
      </div>

      <div class="latency-ranges" role="group" aria-label="Период графика">
        <button
          v-for="option in METRICS_RANGES"
          :key="option.key"
          type="button"
          class="latency-range"
          :class="{ 'is-active': selectedRange === option.key }"
          :aria-pressed="selectedRange === option.key"
          :disabled="loading && !payload"
          @click="selectRange(option.key)"
        >
          {{ option.label }}
        </button>
      </div>
    </header>

    <div v-if="loading && !payload" class="latency-loading" role="status">
      <span class="spinner" aria-hidden="true"></span>
      <span>Загружаем график…</span>
    </div>

    <div v-else-if="error && !payload" class="latency-error" role="alert">
      <AppIcon name="alert-circle" :size="20" />
      <div class="latency-error-copy">
        <p>Не удалось загрузить график задержек</p>
        <span>{{ error }}</span>
      </div>
      <button type="button" class="btn btn-secondary latency-retry" :disabled="loading" @click="retry">
        <AppIcon name="refresh" :size="15" />
        Повторить
      </button>
    </div>

    <template v-else-if="payload">
      <div v-if="error" class="latency-inline-error" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <span>{{ error }}</span>
        <button type="button" class="latency-retry-link" :disabled="loading" @click="retry">
          Повторить
        </button>
      </div>

      <div class="latency-toolbar">
        <div class="latency-legend" aria-label="Обозначения графика">
          <span class="latency-legend-item">
            <span class="latency-legend-line" aria-hidden="true"></span>
            Средняя задержка, мс
          </span>
          <span
            class="latency-legend-item"
            :class="{ 'is-placeholder': !hasFailedChecks }"
            :aria-hidden="!hasFailedChecks"
          >
            <span class="latency-legend-dot" aria-hidden="true"></span>
            Есть неуспешные проверки
          </span>
        </div>

        <div class="latency-zoom" role="group" aria-label="Масштаб графика по времени">
          <span class="latency-zoom-label">Масштаб</span>
          <button
            type="button"
            class="latency-zoom-button"
            aria-label="Отдалить график по времени"
            title="Отдалить"
            :disabled="!zoomed || loading"
            @click="zoomOut"
          >
            <AppIcon name="minus" :size="15" />
          </button>
          <button
            type="button"
            class="latency-zoom-button"
            aria-label="Приблизить график по времени"
            title="Приблизить"
            :disabled="!hasChartData || loading"
            @click="zoomIn"
          >
            <AppIcon name="plus" :size="15" />
          </button>
          <button
            type="button"
            class="latency-zoom-reset"
            :disabled="!zoomed || loading"
            @click="resetZoom"
          >
            Сбросить
          </button>
        </div>
      </div>

      <div class="latency-plot">
        <div
          v-if="hasChartData"
          class="latency-chart-wrap"
          :class="{ 'is-refreshing': loading }"
          :data-y-axis-max="latencyAxisMax"
        >
          <canvas ref="canvas" role="img" :aria-label="chartAriaLabel"></canvas>
        </div>
        <div v-else class="latency-no-data" role="status">
          <span class="latency-no-data-icon" aria-hidden="true">
            <AppIcon name="activity" :size="21" />
          </span>
          <div>
            <p>За выбранный период данных о задержках нет</p>
            <span>Можно выбрать период побольше — сбор данных продолжается автоматически.</span>
          </div>
        </div>
      </div>

      <div class="latency-stats" aria-label="Статистика за период">
        <div>
          <span>Минимум</span>
          <strong>{{ hasChartData ? formatLatency(payload.summary.min_ms) : '—' }}</strong>
        </div>
        <div>
          <span>Среднее</span>
          <strong>{{ hasChartData ? formatLatency(payload.summary.avg_ms) : '—' }}</strong>
        </div>
        <div>
          <span>Максимум</span>
          <strong>{{ hasChartData ? formatLatency(payload.summary.max_ms) : '—' }}</strong>
        </div>
        <div>
          <span>Проверок</span>
          <strong>{{ payload.summary.checks }}</strong>
          <small :class="{ 'has-failures': payload.summary.failed_checks > 0 }">
            неуспешных: {{ payload.summary.failed_checks }}
          </small>
        </div>
      </div>

      <p
        class="latency-hint"
        :class="{ 'is-placeholder': !hasChartData }"
        :aria-hidden="!hasChartData"
      >
        Колесо мыши с Ctrl — масштаб · перетаскивание — сдвиг по времени
      </p>
    </template>
  </section>
</template>

<style scoped>
.latency-panel {
  min-width: 0;
  padding: 18px 20px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background:
    radial-gradient(460px 190px at 100% 0%, rgb(var(--accent-rgb) / 0.06), transparent 72%),
    var(--surface-2);
  animation: latency-reveal 0.22s var(--ease) both;
}

@keyframes latency-reveal {
  from {
    opacity: 0;
    transform: translateY(-8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.latency-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px 18px;
}

.latency-heading {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}

.latency-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex: none;
  border: 1px solid var(--accent-border);
  border-radius: 11px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.latency-heading-copy {
  min-width: 0;
}

.latency-heading h3 {
  color: var(--text);
  font-size: 14px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.35;
}

.latency-heading p {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.45;
}

.latency-ranges {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
}

.latency-range {
  min-height: 28px;
  padding: 4px 10px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--text-2);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.3;
  white-space: nowrap;
  transition: background-color var(--dur) var(--ease), color var(--dur) var(--ease);
}

.latency-range:hover:not(:disabled) {
  color: var(--text);
}

.latency-range.is-active {
  background: var(--accent-soft);
  color: var(--accent-text);
  box-shadow: inset 0 0 0 1px var(--accent-border);
}

.latency-range:focus-visible,
.latency-zoom-button:focus-visible,
.latency-zoom-reset:focus-visible,
.latency-retry:focus-visible,
.latency-retry-link:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.latency-range:disabled,
.latency-zoom-button:disabled,
.latency-zoom-reset:disabled {
  cursor: default;
  opacity: 0.48;
}

.latency-loading {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 280px;
  color: var(--text-2);
  font-size: 13px;
}

.latency-loading .spinner {
  color: var(--accent);
}

.latency-error {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 11px;
  margin-top: 16px;
  padding: 14px;
  border: 1px solid var(--danger-border);
  border-radius: var(--radius-md);
  background: var(--danger-soft);
  color: var(--danger-text);
}

.latency-error-copy {
  flex: 1 1 220px;
  min-width: 0;
  font-size: 12px;
  line-height: 1.5;
}

.latency-error-copy p {
  font-size: 13px;
  font-weight: 700;
}

.latency-error-copy span {
  color: var(--text-2);
}

.latency-retry {
  min-height: 34px;
  padding: 6px 12px;
  font-size: 12px;
}

.latency-inline-error {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
  padding: 9px 11px;
  border: 1px solid var(--danger-border);
  border-radius: var(--radius-md);
  background: var(--danger-soft);
  color: var(--danger-text);
  font-size: 12px;
  line-height: 1.45;
}

.latency-inline-error > span {
  flex: 1 1 220px;
  min-width: 0;
}

.latency-retry-link {
  padding: 2px 5px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: inherit;
  font-size: 12px;
  font-weight: 700;
  text-decoration: underline;
  text-underline-offset: 2px;
}

.latency-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
  margin-top: 14px;
}

.latency-legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px 16px;
  color: var(--text-2);
  font-size: 11.5px;
  line-height: 1.4;
}

.latency-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  white-space: nowrap;
}

.latency-legend-item.is-placeholder {
  visibility: hidden;
}

.latency-legend-line {
  width: 18px;
  height: 3px;
  border-radius: 3px;
  background: var(--accent);
}

.latency-legend-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--danger);
  box-shadow: 0 0 0 2px var(--danger-soft);
}

.latency-zoom {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.latency-zoom-label {
  margin-right: 2px;
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.latency-zoom-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  color: var(--text-2);
  transition: border-color var(--dur) var(--ease), color var(--dur) var(--ease),
    background-color var(--dur) var(--ease);
}

.latency-zoom-button:hover:not(:disabled),
.latency-zoom-reset:hover:not(:disabled) {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.latency-zoom-reset {
  min-height: 28px;
  margin-left: 2px;
  padding: 3px 9px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--text-2);
  font-size: 11.5px;
  font-weight: 600;
  transition: border-color var(--dur) var(--ease), color var(--dur) var(--ease),
    background-color var(--dur) var(--ease);
}

.latency-plot {
  position: relative;
  height: 138px;
  margin-top: 6px;
}

.latency-chart-wrap {
  position: relative;
  height: 100%;
  transition: opacity var(--dur) var(--ease);
}

.latency-chart-wrap.is-refreshing {
  opacity: 0.55;
}

.latency-chart-wrap canvas {
  touch-action: pan-y;
}

.latency-no-data {
  display: flex;
  align-items: center;
  gap: 11px;
  box-sizing: border-box;
  height: 100%;
  padding: 23px 16px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.latency-no-data-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: none;
  border-radius: 11px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.latency-no-data p {
  color: var(--text);
  font-size: 13px;
  font-weight: 700;
  line-height: 1.4;
}

.latency-no-data div > span {
  display: block;
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.5;
}

.latency-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px 20px;
  margin-top: 9px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.latency-stats > div {
  min-width: 0;
}

.latency-stats span {
  display: block;
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.055em;
  line-height: 1.4;
  text-transform: uppercase;
}

.latency-stats strong {
  display: block;
  margin-top: 2px;
  color: var(--text);
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  line-height: 1.4;
}

.latency-stats small {
  display: block;
  margin-top: 1px;
  color: var(--text-3);
  font-size: 10.5px;
  line-height: 1.4;
}

.latency-stats small.has-failures {
  color: var(--danger-text);
}

.latency-hint {
  margin-top: 10px;
  color: var(--text-3);
  font-size: 11px;
  line-height: 1.45;
}

.latency-hint.is-placeholder {
  visibility: hidden;
}

@media (max-width: 760px) {
  .latency-panel {
    padding: 15px 14px 13px;
  }

  .latency-ranges {
    width: 100%;
    justify-content: space-between;
  }

  .latency-range {
    flex: 1 1 0;
    padding: 4px 5px;
  }

  .latency-toolbar {
    align-items: flex-start;
    gap: 10px;
  }

  .latency-zoom-label {
    display: none;
  }

  .latency-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px 16px;
  }

  .latency-hint {
    display: none;
  }

  .latency-loading {
    min-height: 225px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .latency-panel {
    animation: none;
  }
}
</style>
