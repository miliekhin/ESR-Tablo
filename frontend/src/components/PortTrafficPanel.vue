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
  MetricsRange,
  NetworkPortSnapshot,
  PortTrafficPayload,
  PortTrafficPoint,
} from '../types'
import {
  METRICS_RANGES,
  formatDayTime,
  formatFullDateTime,
  formatTick,
} from '../utils/metrics'
import { formatBitRate, formatDataVolume, portDescription, portDisplayName } from '../utils/network'
import { asTooltipText } from '../utils/tooltipText'
import { useErrorToasts } from '../utils/useErrorToasts'
import AppIcon from './AppIcon.vue'

Chart.register(LineController, LineElement, LinearScale, PointElement, Tooltip, Filler, zoomPlugin)

type ChartPoint = { x: number; y: number | null }
type ZoomWindow = { min: number; max: number }

const props = defineProps<{
  port: NetworkPortSnapshot
  refreshToken?: number
  kind?: 'port' | 'tunnel'
}>()

const themeStore = useThemeStore()
const errorToasts = useErrorToasts()
const isTunnel = computed(() => props.kind === 'tunnel')
const subjectGenitive = computed(() => (isTunnel.value ? 'туннеля' : 'порта'))
const subjectAria = computed(() => (isTunnel.value ? 'туннеля' : 'порта'))
const toastKey = `${isTunnel.value ? 'tunnel' : 'port'}-traffic-${props.port.id}`
const selectedRange = ref<MetricsRange>('1h')
const payload = ref<PortTrafficPayload | null>(null)
const loading = ref(false)
const error = ref('')
const zoomed = ref(false)
const canvas = ref<HTMLCanvasElement | null>(null)

let mounted = false
let chart: Chart<'line', ChartPoint[]> | null = null
let controller: AbortController | null = null
let requestSeq = 0

const portName = computed(() => portDisplayName(props.port))
const rangeTitle = computed(
  () => METRICS_RANGES.find((option) => option.key === selectedRange.value)?.title ?? '',
)
const hasSeries = computed(() =>
  (payload.value?.points ?? []).some(
    (point) => point.rx_bps !== null || point.tx_bps !== null,
  ),
)
const hasSamples = computed(() => (payload.value?.summary.samples ?? 0) > 0)
const updatedLabel = computed(() =>
  payload.value ? formatDayTime(payload.value.generated_at) : '',
)
const trafficErrors = computed(() => {
  const summary = payload.value?.summary
  if (!summary) return 0
  return (summary.rx_errors_delta ?? 0) + (summary.tx_errors_delta ?? 0)
})
const emptyMessage = computed(() => {
  if (hasSamples.value) {
    return {
      title: 'Пока недостаточно данных для графика',
      detail: `Скорость появится после следующего успешного опроса ${subjectGenitive.value}.`,
    }
  }
  return {
    title: 'За выбранный период данных о трафике нет',
    detail: 'Можно выбрать период побольше — сбор данных продолжается автоматически.',
  }
})
const chartAriaLabel = computed(() => {
  const current = payload.value
  if (!current || !hasSeries.value) {
    return `График скорости ${subjectGenitive.value} ${portName.value} ${rangeTitle.value}. Данных для построения графика нет.`
  }
  const summary = current.summary
  return [
    `График скорости ${subjectGenitive.value} ${portName.value} ${rangeTitle.value}.`,
    `Приём: среднее ${formatBitRate(summary.rx.avg_bps)}, максимум ${formatBitRate(summary.rx.max_bps)}.`,
    `Передача: среднее ${formatBitRate(summary.tx.avg_bps)}, максимум ${formatBitRate(summary.tx.max_bps)}.`,
    `Сэмплов: ${summary.samples}.`,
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

function destroyChart(): void {
  chart?.destroy()
  chart = null
  zoomed.value = false
}

function syncZoomState(): void {
  zoomed.value = chart?.isZoomedOrPanned() ?? false
}

function renderChart(restoreZoom?: ZoomWindow | null): void {
  destroyChart()
  const current = payload.value
  if (!canvas.value || !current || !hasSeries.value) return

  const rxColor = cssVar('--accent', '#2563eb')
  const txColor = cssVar('--success', '#0b8f61')
  const textColor = cssVar('--text-3', '#78879d')
  const borderColor = cssVar('--border', '#e2e8f2')
  const surface = cssVar('--surface', '#ffffff')
  const fontFamily = cssVar('--font-sans', 'Segoe UI, sans-serif')
  const points: PortTrafficPoint[] = current.points
  const rxData: ChartPoint[] = points.map((point) => ({
    x: Date.parse(point.t),
    y: point.rx_bps,
  }))
  const txData: ChartPoint[] = points.map((point) => ({
    x: Date.parse(point.t),
    y: point.tx_bps,
  }))
  const min = Date.parse(current.from)
  const max = Date.parse(current.to)
  const showPoints = current.summary.samples <= 24

  const datasets: ChartDataset<'line', ChartPoint[]>[] = [
    {
      label: 'Приём (RX)',
      data: rxData,
      parsing: false,
      normalized: true,
      borderColor: rxColor,
      backgroundColor: withAlpha(rxColor, 0.11),
      fill: current.summary.samples > 1 ? 'origin' : false,
      borderWidth: 2.2,
      tension: 0.25,
      cubicInterpolationMode: 'monotone',
      spanGaps: false,
      pointRadius: showPoints ? 2.8 : 0,
      pointHoverRadius: 5,
      pointBorderWidth: 2,
      pointBorderColor: surface,
      pointBackgroundColor: rxColor,
      pointHoverBorderColor: surface,
      pointHoverBackgroundColor: rxColor,
      order: 2,
    },
    {
      label: 'Передача (TX)',
      data: txData,
      parsing: false,
      normalized: true,
      borderColor: txColor,
      backgroundColor: 'transparent',
      fill: false,
      borderWidth: 2.2,
      tension: 0.25,
      cubicInterpolationMode: 'monotone',
      spanGaps: false,
      pointRadius: showPoints ? 2.8 : 0,
      pointHoverRadius: 5,
      pointBorderWidth: 2,
      pointBorderColor: surface,
      pointBackgroundColor: txColor,
      pointHoverBorderColor: surface,
      pointHoverBackgroundColor: txColor,
      order: 1,
    },
  ]

  const options: ChartOptions<'line'> = {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    normalized: true,
    parsing: false,
    interaction: { mode: 'index', intersect: false },
    layout: { padding: { top: 8, right: 8, left: 0, bottom: 0 } },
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
          label: (item) => asTooltipText(`${item.dataset.label ?? ''}: ${formatBitRate(item.parsed.y)}`),
        },
      },
      zoom: {
        limits: {
          x: {
            min: Number.isFinite(min) ? min : undefined,
            max: Number.isFinite(max) ? max : undefined,
            minRange: Math.max(60_000, current.step_seconds * 2000),
          },
        },
        pan: {
          enabled: true,
          mode: 'x',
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
        min: Number.isFinite(min) ? min : undefined,
        max: Number.isFinite(max) ? max : undefined,
        border: { display: false },
        grid: { display: false, drawTicks: false },
        ticks: {
          color: textColor,
          padding: 9,
          maxTicksLimit: 6,
          maxRotation: 0,
          minRotation: 0,
          font: { family: fontFamily, size: 10.5, weight: 500 },
          callback: (value) => formatTick(Number(value), selectedRange.value),
        },
      },
      y: {
        type: 'linear',
        min: 0,
        beginAtZero: true,
        grace: '8%',
        border: { display: false },
        grid: { color: withAlpha(borderColor, 0.72), drawTicks: false },
        ticks: {
          color: textColor,
          padding: 9,
          maxTicksLimit: 4,
          font: { family: fontFamily, size: 10.5, weight: 500 },
          callback: (value) => formatBitRate(Number(value)),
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
    syncZoomState()
  }
}

async function loadTraffic(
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
  errorToasts.resolve(toastKey)
  try {
    const result = await apiRequest<PortTrafficPayload>(
      isTunnel.value
        ? `/monitoring/tunnels/${props.port.id}/traffic/`
        : `/monitoring/ports/${props.port.id}/traffic/`,
      { query: { range: selectedRange.value }, signal: nextController.signal },
    )
    if (!mounted || seq !== requestSeq) return
    const previousZoom =
      !options.resetZoom && zoomed.value && chart
        ? { min: chart.scales.x.min, max: chart.scales.x.max }
        : null
    payload.value = result
    error.value = ''
    errorToasts.resolve(toastKey)
    await nextTick()
    if (!mounted || seq !== requestSeq) return
    renderChart(previousZoom)
  } catch (caught) {
    if (!mounted || seq !== requestSeq || nextController.signal.aborted) return
    const message = errorMessage(
      caught,
      `Не удалось загрузить график скорости ${subjectGenitive.value}. Проверьте соединение и попробуйте ещё раз.`,
    )
    error.value = message
    errorToasts.notify(toastKey, message)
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
  errorToasts.resolve(toastKey)
  void loadTraffic(payload.value ? 'refresh' : 'initial', { resetZoom: true })
}

function retry(): void {
  errorToasts.resolve(toastKey)
  void loadTraffic(payload.value ? 'refresh' : 'initial')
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
    void loadTraffic('refresh')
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
  void loadTraffic('initial')
})

onBeforeUnmount(() => {
  mounted = false
  requestSeq += 1
  controller?.abort()
  errorToasts.resolve(toastKey)
  destroyChart()
})
</script>

<template>
  <section
    :id="`${isTunnel ? 'tunnel' : 'port'}-traffic-${port.id}`"
    class="traffic-panel"
    :aria-label="`График скорости ${subjectAria} ${portName}`"
    :aria-busy="loading"
  >
    <header class="traffic-header">
      <div class="traffic-heading">
        <span class="traffic-icon" aria-hidden="true">
          <AppIcon name="activity" :size="19" />
        </span>
        <div class="traffic-heading-copy">
          <h3>{{ isTunnel ? 'Скорость туннеля' : 'Скорость порта' }}</h3>
          <p>
            {{ portName }}
            · {{ portDescription(port) }}
            <template v-if="updatedLabel"> · обновлено {{ updatedLabel }}</template>
          </p>
        </div>
      </div>

      <div class="traffic-ranges" role="group" :aria-label="`Период графика скорости ${subjectGenitive}`">
        <button
          v-for="option in METRICS_RANGES"
          :key="option.key"
          type="button"
          class="traffic-range"
          :class="{ 'is-active': selectedRange === option.key }"
          :aria-pressed="selectedRange === option.key"
          :disabled="loading && !payload"
          @click="selectRange(option.key)"
        >
          {{ option.label }}
        </button>
      </div>
    </header>

    <div v-if="loading && !payload" class="traffic-loading" role="status">
      <span class="spinner" aria-hidden="true"></span>
      <span>Загружаем график скорости…</span>
    </div>

    <div v-else-if="error && !payload" class="traffic-error" role="alert">
      <AppIcon name="alert-circle" :size="20" />
      <div class="traffic-error-copy">
        <p>Не удалось загрузить график скорости</p>
        <span>{{ error }}</span>
      </div>
      <button type="button" class="btn btn-secondary traffic-retry" :disabled="loading" @click="retry">
        <AppIcon name="refresh" :size="15" />
        Повторить
      </button>
    </div>

    <template v-else-if="payload">
      <div v-if="error" class="traffic-inline-error" role="alert">
        <AppIcon name="alert-circle" :size="16" />
        <span>{{ error }}</span>
        <button type="button" class="traffic-retry-link" :disabled="loading" @click="retry">
          Повторить
        </button>
      </div>

      <div class="traffic-chart-tools">
        <div class="traffic-legend" aria-label="Обозначения графика">
          <span class="traffic-legend-item">
            <span class="traffic-legend-line is-rx" aria-hidden="true"></span>
            Приём (RX)
          </span>
          <span class="traffic-legend-item">
            <span class="traffic-legend-line is-tx" aria-hidden="true"></span>
            Передача (TX)
          </span>
        </div>

        <div
          v-if="hasSeries"
          class="traffic-zoom"
          role="group"
          aria-label="Масштаб графика скорости по времени"
        >
          <span class="traffic-zoom-label">Масштаб</span>
          <button
            type="button"
            class="traffic-zoom-button"
            aria-label="Отдалить график скорости по времени"
            title="Отдалить"
            :disabled="!zoomed || loading"
            @click="zoomOut"
          >
            <AppIcon name="minus" :size="15" />
          </button>
          <button
            type="button"
            class="traffic-zoom-button"
            aria-label="Приблизить график скорости по времени"
            title="Приблизить"
            :disabled="!hasSeries || loading"
            @click="zoomIn"
          >
            <AppIcon name="plus" :size="15" />
          </button>
          <button
            type="button"
            class="traffic-zoom-reset"
            :disabled="!zoomed || loading"
            @click="resetZoom"
          >
            Сбросить
          </button>
        </div>
      </div>

      <div class="traffic-plot">
        <div
          v-if="hasSeries"
          class="traffic-chart-wrap"
          :class="{ 'is-refreshing': loading }"
        >
          <canvas ref="canvas" role="img" :aria-label="chartAriaLabel"></canvas>
        </div>
        <div v-else class="traffic-no-data" role="status">
          <span class="traffic-no-data-icon" aria-hidden="true">
            <AppIcon name="activity" :size="21" />
          </span>
          <div>
            <p>{{ emptyMessage.title }}</p>
            <span>{{ emptyMessage.detail }}</span>
          </div>
        </div>
      </div>
      <dl class="traffic-stats" aria-label="Статистика трафика за период">
        <div>
          <dt>Приём · среднее</dt>
          <dd>{{ formatBitRate(payload.summary.rx.avg_bps) }}</dd>
        </div>
        <div>
          <dt>Передача · среднее</dt>
          <dd>{{ formatBitRate(payload.summary.tx.avg_bps) }}</dd>
        </div>
        <div>
          <dt>Принято</dt>
          <dd>{{ formatDataVolume(payload.summary.rx_total_bytes) }}</dd>
        </div>
        <div>
          <dt>Отправлено</dt>
          <dd>{{ formatDataVolume(payload.summary.tx_total_bytes) }}</dd>
        </div>
      </dl>

      <p
        v-if="payload.summary.counter_resets > 0"
        class="traffic-note"
      >
        Сбросов счётчиков: {{ payload.summary.counter_resets }} — интервалы без корректной разницы
        исключены из графика.
      </p>
      <p v-if="trafficErrors > 0" class="traffic-note is-warning">
        Ошибок за период: приём {{ payload.summary.rx_errors_delta }}, передача
        {{ payload.summary.tx_errors_delta }}.
      </p>
    </template>
  </section>
</template>

<style scoped>
.traffic-panel {
  min-width: 0;
  padding: 16px 18px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background:
    radial-gradient(460px 190px at 100% 0%, rgb(var(--accent-rgb) / 0.055), transparent 72%),
    var(--surface-2);
}

.traffic-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px 18px;
}

.traffic-heading {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}

.traffic-icon {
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

.traffic-heading-copy {
  min-width: 0;
}

.traffic-heading h3 {
  color: var(--text);
  font-size: 14px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.35;
}

.traffic-heading p {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.45;
}

.traffic-ranges {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
}

.traffic-range {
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

.traffic-range:hover:not(:disabled) {
  color: var(--text);
}

.traffic-range.is-active {
  background: var(--accent-soft);
  color: var(--accent-text);
  box-shadow: inset 0 0 0 1px var(--accent-border);
}

.traffic-range:focus-visible,
.traffic-zoom-button:focus-visible,
.traffic-zoom-reset:focus-visible,
.traffic-retry:focus-visible,
.traffic-retry-link:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.traffic-range:disabled {
  cursor: default;
  opacity: 0.48;
}

.traffic-loading {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 210px;
  color: var(--text-2);
  font-size: 13px;
}

.traffic-loading .spinner {
  color: var(--accent);
}

.traffic-error {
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

.traffic-error-copy {
  flex: 1 1 220px;
  min-width: 0;
  font-size: 12px;
  line-height: 1.5;
}

.traffic-error-copy p {
  font-size: 13px;
  font-weight: 700;
}

.traffic-error-copy span {
  color: var(--text-2);
}

.traffic-retry {
  min-height: 34px;
  padding: 6px 12px;
  font-size: 12px;
}

.traffic-inline-error {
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

.traffic-inline-error > span {
  flex: 1 1 220px;
  min-width: 0;
}

.traffic-retry-link {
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

.traffic-legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 18px;
  color: var(--text-2);
  font-size: 11.5px;
  line-height: 1.4;
}

.traffic-chart-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-top: 13px;
}

.traffic-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  white-space: nowrap;
}

.traffic-legend-line {
  width: 18px;
  height: 3px;
  border-radius: 3px;
  background: var(--accent);
}

.traffic-legend-line.is-tx {
  background: var(--success);
}

.traffic-zoom {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.traffic-zoom-label {
  margin-right: 2px;
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.traffic-zoom-button {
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

.traffic-zoom-button:hover:not(:disabled),
.traffic-zoom-reset:hover:not(:disabled) {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.traffic-zoom-button:disabled,
.traffic-zoom-reset:disabled {
  cursor: default;
  opacity: 0.48;
}

.traffic-zoom-reset {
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

.traffic-plot {
  position: relative;
  height: 190px;
  margin-top: 8px;
}

.traffic-chart-wrap {
  position: relative;
  height: 100%;
  transition: opacity var(--dur) var(--ease);
}

.traffic-chart-wrap.is-refreshing {
  opacity: 0.55;
}

.traffic-chart-wrap canvas {
  display: block;
  width: 100% !important;
  height: 100% !important;
}

.traffic-no-data {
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

.traffic-no-data-icon {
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

.traffic-no-data p {
  color: var(--text);
  font-size: 13px;
  font-weight: 700;
  line-height: 1.4;
}

.traffic-no-data div > span {
  display: block;
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.5;
}

.traffic-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px 18px;
  margin: 10px 0 0;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.traffic-stats > div {
  min-width: 0;
}

.traffic-stats dt {
  margin: 0;
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.055em;
  line-height: 1.4;
  text-transform: uppercase;
}

.traffic-stats dd {
  margin: 2px 0 0;
  color: var(--text);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  line-height: 1.4;
}

.traffic-note {
  margin: 9px 0 0;
  color: var(--text-3);
  font-size: 11px;
  line-height: 1.45;
}

.traffic-note.is-warning {
  color: var(--warning);
}

@media (max-width: 760px) {
  .traffic-panel {
    padding: 14px 13px 13px;
  }

  .traffic-ranges {
    width: 100%;
    justify-content: space-between;
  }

  .traffic-range {
    flex: 1 1 0;
    padding: 4px 5px;
  }

  .traffic-plot {
    height: 170px;
  }

  .traffic-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 9px 16px;
  }
}
</style>
