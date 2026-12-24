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
