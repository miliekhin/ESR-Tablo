import type { HostAvailabilityScale } from '../types'

export interface HostAvailabilityScaleOption {
  value: HostAvailabilityScale
  label: string
  tooltipLabel: string
  windowLabel: string
  stepSeconds: number
}

export const HOST_AVAILABILITY_SCALE_OPTIONS: readonly HostAvailabilityScaleOption[] = [
  { value: '5m', label: '5м', tooltipLabel: '5 минут', windowLabel: '2 часа', stepSeconds: 300 },
  { value: '10m', label: '10м', tooltipLabel: '10 минут', windowLabel: '4 часа', stepSeconds: 600 },
  { value: '30m', label: '30м', tooltipLabel: '30 минут', windowLabel: '12 часов', stepSeconds: 1800 },
  { value: '1h', label: '1ч', tooltipLabel: '1 час', windowLabel: '24 часа', stepSeconds: 3600 },
]

export const DEFAULT_HOST_AVAILABILITY_SCALE: HostAvailabilityScale = '5m'
export const HOST_AVAILABILITY_BUCKET_COUNT = 24

export function getHostAvailabilityScaleOption(value: HostAvailabilityScale): HostAvailabilityScaleOption {
  return (
    HOST_AVAILABILITY_SCALE_OPTIONS.find((option) => option.value === value) ??
    HOST_AVAILABILITY_SCALE_OPTIONS[0]
  )
}

export function getHostAvailabilityWindowShortLabel(scale: HostAvailabilityScale): string {
  const option = getHostAvailabilityScaleOption(scale)
  const windowHours = (option.stepSeconds * HOST_AVAILABILITY_BUCKET_COUNT) / 3600
  return `${Number.isInteger(windowHours) ? windowHours : windowHours.toFixed(1)}ч`
}
