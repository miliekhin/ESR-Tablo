import type { MetricKey, MetricPoint, MetricsRange } from '../types'

export const METRICS_RANGES: ReadonlyArray<{ key: MetricsRange; label: string; title: string }> = [
  { key: '1h', label: '1 час', title: 'за последний час' },
  { key: '6h', label: '6 часов', title: 'за последние 6 часов' },
  { key: '24h', label: '24 часа', title: 'за последние 24 часа' },
  { key: '7d', label: '7 дней', title: 'за последние 7 дней' },
]

/** Доля высоты шкалы графика задержки, которую занимает максимальное значение. */
export const LATENCY_MAX_SCALE_FRACTION = 2 / 3

/** Минимальный верх шкалы, если в периоде нет успешных измерений задержки. */
export const LATENCY_FALLBACK_AXIS_MAX_MS = 3

/** Верх вертикальной шкалы, при котором максимум графика находится на 2/3 высоты. */
export function calculateLatencyAxisMax(maxLatencyMs: number | null | undefined): number {
  if (
    maxLatencyMs === null ||
    maxLatencyMs === undefined ||
    !Number.isFinite(maxLatencyMs) ||
    maxLatencyMs <= 0
  ) {
    return LATENCY_FALLBACK_AXIS_MAX_MS
  }
  return Number((maxLatencyMs / LATENCY_MAX_SCALE_FRACTION).toPrecision(12))
}

const numberFormatter = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
})

const shortTimeFormatter = new Intl.DateTimeFormat('ru-RU', {
  hour: '2-digit',
  minute: '2-digit',
})

const dayTickFormatter = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric',
  month: 'short',
})

const dayTimeFormatter = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})

const fullFormatter = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric',
  month: 'long',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
})

export interface MetricStats {
  min: number | null
  avg: number | null
  max: number | null
  count: number
}

export function formatPercentNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return numberFormatter.format(value)
}

export function formatPercent(value: number | null | undefined): string {
  const formatted = formatPercentNumber(value)
  return formatted === '—' ? formatted : `${formatted}%`
}

export function metricUnit(key: MetricKey): string {
  return key === 'cpu_temperature' ? '°C' : '%'
}

export function formatMetric(value: number | null | undefined, key: MetricKey): string {
  const formatted = formatPercentNumber(value)
  return formatted === '—' ? formatted : `${formatted} ${metricUnit(key)}`
}

/** Округление до десятых, чтобы статистика совпадала с точностью API. */
export function roundMetric(value: number): number {
  return Math.round(value * 10) / 10
}

export function calculateMetricStats(points: MetricPoint[], key: MetricKey): MetricStats {
  const values = points
    .map((point) => point[key])
    .filter((value): value is number => value !== null && Number.isFinite(value))
  if (values.length === 0) return { min: null, avg: null, max: null, count: 0 }
  const sum = values.reduce((total, value) => total + value, 0)
  return {
    min: roundMetric(Math.min(...values)),
    avg: roundMetric(sum / values.length),
    max: roundMetric(Math.max(...values)),
    count: values.length,
  }
}

export function formatTick(timestamp: number, range: MetricsRange): string {
  const date = new Date(timestamp)
  if (range === '7d') return dayTickFormatter.format(date).replace('.', '')
  return shortTimeFormatter.format(date)
}

export function formatDayTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return dayTimeFormatter.format(date)
}

export function formatFullDateTime(iso: string | number | null | undefined): string {
  if (iso === null || iso === undefined) return '—'
  const date = typeof iso === 'number' ? new Date(iso) : new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return fullFormatter.format(date)
}

export function metricLabel(key: MetricKey): string {
  if (key === 'cpu') return 'Загрузка CPU'
  if (key === 'ram') return 'Использование RAM'
  return 'Температура CPU'
}
