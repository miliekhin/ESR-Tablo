import type { HostAvailabilityScale } from '../types'

export interface HostAvailabilityScaleOption {
  value: HostAvailabilityScale
  label: string
  tooltipLabel: string
  stepSeconds: number
}

export const HOST_AVAILABILITY_SCALE_OPTIONS: readonly HostAvailabilityScaleOption[] = [
  { value: '5m', label: '5м', tooltipLabel: '5 минут', stepSeconds: 300 },
  { value: '10m', label: '10м', tooltipLabel: '10 минут', stepSeconds: 600 },
  { value: '30m', label: '30м', tooltipLabel: '30 минут', stepSeconds: 1800 },
  { value: '1h', label: '1ч', tooltipLabel: '1 час', stepSeconds: 3600 },
]

export const DEFAULT_HOST_AVAILABILITY_SCALE: HostAvailabilityScale = '5m'

export function getHostAvailabilityScaleOption(value: HostAvailabilityScale): HostAvailabilityScaleOption {
  return (
    HOST_AVAILABILITY_SCALE_OPTIONS.find((option) => option.value === value) ??
    HOST_AVAILABILITY_SCALE_OPTIONS[0]
  )
}
