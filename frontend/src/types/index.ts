export type Role = 'user' | 'admin'
export type SectionKey = 'monitoring' | 'hosts' | 'tunnels' | 'routes'
export type Theme = 'light' | 'dark'

export interface Principal {
  id: string
  full_name: string
  email: string
  role: Role
  is_root: boolean
  allowed_sections: string[]
}

export interface User {
  id: string
  full_name: string
  email: string
  role: Role
  allowed_sections: string[]
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface UsersPage {
  count: number
  page: number
  page_size: number
  total_pages: number
  results: User[]
}

export interface UserPayload {
  full_name: string
  email: string
  role: Role
  allowed_sections: SectionKey[]
  password?: string
}

export interface UsersQuery {
  search: string
  role: Role | ''
  status: 'active' | 'inactive' | ''
  page: number
  page_size: number
}

export interface RouterSettings {
  address: string
  snmp_username: string
  snmp_password: string
  ssh_username: string
  ssh_password: string
  auto_sync_enabled: boolean
  auto_sync_interval_minutes: number
  updated_at: string
}

export interface RouterSettingsResponse {
  router: RouterSettings
}

export interface RouterAvailability {
  available: boolean
  router_address: string
  ping_source: string
  reason: 'reachable' | 'unreachable' | 'not_configured' | string
  checked_at: string
}

export interface SnmpAvailability {
  available: boolean
  router_address: string
  snmp_username: string
  reason: 'reachable' | 'unreachable' | 'authentication_failed' | 'not_configured' | string
  checked_at: string
}

export interface SshAvailability {
  available: boolean
  router_address: string
  ssh_username: string
  reason:
    | 'reachable'
    | 'unreachable'
    | 'authentication_failed'
    | 'timeout'
    | 'host_key_error'
    | 'error'
    | string
  checked_at: string
}

export type MetricsRange = '1h' | '6h' | '24h' | '7d'
export type MetricKey = 'cpu' | 'ram' | 'cpu_temperature'

export interface MetricPoint {
  t: string
  cpu: number | null
  ram: number | null
  cpu_temperature: number | null
}

export interface LatestMetric {
  t: string
  cpu: number | null
  ram: number | null
  cpu_temperature: number | null
  ram_used_kb: number | null
  ram_total_kb: number | null
  fans: FanStatus[]
}

export type FanStatusState =
  | 'normal'
  | 'warning'
  | 'critical'
  | 'shutdown'
  | 'not_present'
  | 'not_functioning'
  | 'unknown'

export interface FanStatus {
  index: number
  status: FanStatusState
  status_code: number | null
}

export interface CollectorInfo {
  status: 'unknown' | 'ok' | 'error' | 'not_configured'
  reason: string | null
  last_attempt_at: string | null
  last_success_at: string | null
  interval_seconds: number
  stale: boolean
}

export type NetworkPortOperStatus =
  | 'up'
  | 'down'
  | 'testing'
  | 'unknown'
  | 'dormant'
  | 'not_present'
  | 'lower_layer_down'
  | string

export interface NetworkPortIdentity {
  id: number
  if_index: number
  name: string
  description: string
  custom_description: string
  if_type: number
}

export interface NetworkPortSnapshot extends NetworkPortIdentity {
  admin_status: string
  oper_status: NetworkPortOperStatus
  speed_mbps: number | null
  rx_octets: number | null
  tx_octets: number | null
  rx_bps: number | null
  tx_bps: number | null
  rx_bytes_delta: number | null
  tx_bytes_delta: number | null
  rx_utilization_percent: number | null
  tx_utilization_percent: number | null
  utilization_percent: number | null
  rx_errors: number | null
  tx_errors: number | null
  rx_errors_delta: number | null
  tx_errors_delta: number | null
  counter_reset: boolean
  first_seen_at: string
  updated_at: string
}

export interface NetworkPortsCollectorInfo {
  status: 'unknown' | 'ok' | 'error' | 'not_configured'
  reason: string | null
  last_attempt_at: string | null
  last_success_at: string | null
  interval_seconds: number
  stale: boolean
}

export interface PortTrafficPoint {
  t: string
  rx_bps: number | null
  tx_bps: number | null
}

export interface PortTrafficSeriesSummary {
  min_bps: number | null
  avg_bps: number | null
  max_bps: number | null
}

export interface PortTrafficPayload {
  port: NetworkPortIdentity | NetworkPortSnapshot
  range: MetricsRange
  step_seconds: number
  from: string
  to: string
  generated_at: string
  points: PortTrafficPoint[]
  summary: {
    rx: PortTrafficSeriesSummary
    tx: PortTrafficSeriesSummary
    rx_total_bytes: number
    tx_total_bytes: number
    rx_errors_delta: number
    tx_errors_delta: number
    samples: number
    counter_resets: number
  }
  collector: NetworkPortsCollectorInfo
}

export interface ResourceMetrics {
  range: MetricsRange
  step_seconds: number
  from: string
  to: string
  generated_at: string
  router_address: string
  points: MetricPoint[]
  latest: LatestMetric | null
  collector: CollectorInfo
  ports: NetworkPortSnapshot[]
  ports_collector: NetworkPortsCollectorInfo
}

export type HostStatus = 'up' | 'down' | 'unknown' | 'disabled'
export type HostMethod = 'ip_sla' | 'ping_router' | 'ping_server'
export type HostAvailabilityScale = '5m' | '10m' | '30m' | '1h'

export interface HostAvailabilityBucket {
  at: string
  state: HostStatus
  successful_checks: number
  failed_checks: number
}

export interface HostRow {
  id: number
  method: HostMethod
  interval_seconds: number
  sla_id: number | null
  name: string
  description: string
  status: HostStatus
  status_code: number | null
  ip: string
  source: string
  source_interface_cli?: string
  response_ms: number | null
  availability_24h: HostAvailabilityBucket[]
}

export interface HostSourceOption {
  value: string
  label: string
  depth: number
}

export interface HostSourceGroup {
  key: string
  label: string
  options: HostSourceOption[]
}

export interface HostCreateOptions {
  router_address: string
  source_groups: HostSourceGroup[]
  next_sla_id: number
  default_ping_interval_seconds: number
}

export interface HostGroup {
  id: number
  name: string
  description: string
  position: number
  is_default: boolean
  hosts: HostRow[]
}

export interface HostsScannerInfo {
  status: CollectorInfo['status']
  reason: string | null
  last_attempt_at: string | null
  last_success_at: string | null
  interval_seconds: number
  auto_sync_enabled: boolean
  stale: boolean
  hosts_found: number
  added_count: number
  removed_count: number
}

export interface HostsSyncResponse {
  scanner: HostsScannerInfo
}

export interface HostsOverview {
  generated_at: string
  router_address: string
  /** Устаревший алиас первого теста; для интерфейса используйте test_ids. */
  test_id: number
  test_ids: number[]
  hosts: HostRow[]
  groups: HostGroup[]
  collector: CollectorInfo
  scanner: HostsScannerInfo
  availability_scale: HostAvailabilityScale
  availability_bucket_seconds: number
}

export interface HostLatencyPoint {
  t: string
  response_ms: number | null
  status: HostStatus
  successful_checks: number
  failed_checks: number
}

export interface HostLatencySummary {
  min_ms: number | null
  avg_ms: number | null
  max_ms: number | null
  checks: number
  successful_checks: number
  failed_checks: number
}

export interface HostLatencyPayload {
  range: MetricsRange
  step_seconds: number
  from: string
  to: string
  generated_at: string
  host: Pick<
    HostRow,
    'id' | 'name' | 'description' | 'status' | 'ip' | 'source' | 'response_ms'
  >
  points: HostLatencyPoint[]
  summary: HostLatencySummary
  collector: CollectorInfo
}

export type StaticRouteFamily = 'ipv4' | 'ipv6'

export interface StaticRouteRow {
  id: number
  address_family: StaticRouteFamily
  destination: string
  vrf: string
  route_code: string
  fib: boolean
  admin_distance: number | null
  metrics: number[]
  protocol: string
  origin_updated: string
  origin_from: string
  origin_peer: string
  gateway: string
  interface: string
  description: string
  is_static: boolean
  raw: string
  last_seen_at: string
}

export interface RoutesScannerInfo {
  status: CollectorInfo['status']
  reason: string | null
  detail: string
  last_attempt_at: string | null
  last_success_at: string | null
  interval_seconds: number
  auto_sync_enabled: boolean
  stale: boolean
  routes_found: number
  added_count: number
  removed_count: number
}

export interface RoutesOverview {
  router_address: string
  routes: StaticRouteRow[]
  total: number
  scanner: RoutesScannerInfo
}

export interface TunnelSnapshot extends NetworkPortSnapshot {
  mtu: number | null
  tunnel_encapsulation: string
}

export interface NhrpPeer {
  id: number
  tunnel_name: string
  tunnel_address: string
  nbma_address: string
  peer_type: string
  flags: string
  expire: string
  created: string
  available: boolean
  first_seen_at: string
  last_seen_at: string
  custom_description: string
}

export interface NhrpCollectorInfo {
  status: 'unknown' | 'ok' | 'error' | 'not_configured'
  reason: string | null
  last_attempt_at: string | null
  last_success_at: string | null
  interval_seconds: number
  stale: boolean
}

export interface TunnelsOverview {
  router_address: string
  generated_at: string
  tunnels: TunnelSnapshot[]
  nhrp_peers: NhrpPeer[]
  nhrp_collector: NhrpCollectorInfo
  collector: NetworkPortsCollectorInfo
  auto_sync_enabled: boolean
  sync_interval_seconds: number
}
