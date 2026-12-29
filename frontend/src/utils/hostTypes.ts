import type { HostMethod, HostRow } from '../types'

const HOST_TYPE_META: Record<HostMethod, { hint: string; prefix: string }> = {
  ip_sla: { hint: 'IP SLA-тест', prefix: 'sla' },
  ping_router: { hint: 'PING с роутере', prefix: 'rt ping' },
  ping_server: { hint: 'PING с текущего сервера', prefix: 'lc ping' },
}

export function hostTypeCode(host: Pick<HostRow, 'method' | 'sla_id'>): string {
  const meta = HOST_TYPE_META[host.method]
  if (!meta) return '—'
  if (host.method === 'ip_sla') return `${meta.prefix} ${host.sla_id ?? '—'}`
  return meta.prefix
}

export function hostTypeHint(host: Pick<HostRow, 'method'>): string {
  return HOST_TYPE_META[host.method]?.hint ?? ''
}
