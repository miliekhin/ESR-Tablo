import type { NetworkPortSnapshot } from '../types'

export type PortStatusTone = 'up' | 'down' | 'warning' | 'neutral'

export interface PortStatusView {
  label: string
  tone: PortStatusTone
}

const bitRateUnits = ['бит/с', 'Кбит/с', 'Мбит/с', 'Гбит/с', 'Тбит/с'] as const
const dataUnits = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'] as const

function numberFormatter(digits: number): Intl.NumberFormat {
  return new Intl.NumberFormat('ru-RU', {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  })
}

const formatters = [numberFormatter(0), numberFormatter(1), numberFormatter(2)]

function scaledNumber(
  value: number,
  units: ReadonlyArray<string>,
  base: number,
): { formatted: string; unit: string } {
  let scaled = value
  let unitIndex = 0
  while (scaled >= base && unitIndex < units.length - 1) {
    scaled /= base
    unitIndex += 1
  }
  const digits = unitIndex === 0 ? 0 : scaled < 10 ? 2 : scaled < 100 ? 1 : 0
  return {
    formatted: formatters[Math.min(digits, formatters.length - 1)].format(scaled),
    unit: units[unitIndex],
  }
}

/** Скорость передачи данных в битах в секунду с десятичными приставками. */
export function formatBitRate(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value) || value < 0) {
    return '—'
  }
  const { formatted, unit } = scaledNumber(value, bitRateUnits, 1000)
  return `${formatted} ${unit}`
}

/** Скорость Ethernet-линка: в API она хранится в Мбит/с. */
export function formatLinkSpeed(speedMbps: number | null | undefined): string {
  if (
    speedMbps === null ||
    speedMbps === undefined ||
    !Number.isFinite(speedMbps) ||
    speedMbps <= 0
  ) {
    return '—'
  }
  if (speedMbps >= 1000) {
    const gbps = speedMbps / 1000
    return `${formatters[gbps < 10 && !Number.isInteger(gbps) ? 2 : 1].format(gbps)} Гбит/с`
  }
  return `${formatters[Number.isInteger(speedMbps) ? 0 : 1].format(speedMbps)} Мбит/с`
}

/** Объём трафика за период. */
export function formatDataVolume(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) {
    return '—'
  }
  const { formatted, unit } = scaledNumber(bytes, dataUnits, 1000)
  return `${formatted} ${unit}`
}

/**
 * Человекочитаемое состояние физического порта.
 * Административно отключённый порт — не авария, поэтому он нейтральный, а не красный.
 */
export function describePortStatus(
  port: Pick<NetworkPortSnapshot, 'admin_status' | 'oper_status'>,
): PortStatusView {
  if (port.oper_status === 'up') return { label: 'Подключён', tone: 'up' }
  if (port.admin_status !== 'up') return { label: 'Отключён', tone: 'neutral' }
  if (port.oper_status === 'testing') return { label: 'Тестирование', tone: 'warning' }
  if (port.oper_status === 'dormant') return { label: 'Ожидание', tone: 'warning' }
  if (port.oper_status === 'not_present') return { label: 'Не подключён', tone: 'neutral' }
  if (port.oper_status === 'unknown') return { label: 'Состояние неизвестно', tone: 'neutral' }
  return { label: 'Нет связи', tone: 'down' }
}

export function portDisplayName(
  port: Pick<NetworkPortSnapshot, 'name' | 'description' | 'if_index'>,
): string {
  return port.name.trim() || port.description.trim() || `Порт ${port.if_index}`
}

export function portDescription(
  port: Pick<NetworkPortSnapshot, 'name' | 'description' | 'custom_description' | 'if_index'>,
): string {
  const description = port.custom_description.trim()
  if (description && description !== portDisplayName(port)) return description
  return `ifIndex ${port.if_index}`
}

/** Редактируемое описание хранится только в базе «Табло». */
export function portCustomDescription(
  port: Pick<NetworkPortSnapshot, 'custom_description'>,
): string {
  return port.custom_description.trim()
}

/** Порт без действующей связи: именно такие скрывает фильтр по умолчанию. */
export function isPortWithoutLink(
  port: Pick<NetworkPortSnapshot, 'admin_status' | 'oper_status'>,
): boolean {
  return describePortStatus(port).tone === 'down'
}

export function portUtilizationWidth(value: number | null | undefined): number {
  if (value === null || value === undefined || !Number.isFinite(value)) return 0
  return Math.min(100, Math.max(0, value))
}
