import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

type HostsMode =
  | 'ok'
  | 'multi'
  | 'stale'
  | 'empty'
  | 'router-missing'
  | 'snmp-missing'
  | 'auth-failed'
  | 'test-missing'
  | 'http-error'
  | 'no-tests'
  | 'scanner-error'
  | 'scanner-empty-error'
  | 'new-host'
  | 'disabled-monitoring'
  | 'long-name'

type LatencyMode = 'ok' | 'empty' | 'http-error' | 'sparse'
type AvailabilityScale = '5m' | '10m' | '30m' | '1h'

const AVAILABILITY_SCALE_SECONDS: Record<AvailabilityScale, number> = {
  '5m': 300,
  '10m': 600,
  '30m': 1800,
  '1h': 3600,
}

let mode: HostsMode = 'ok'
let latencyMode: LatencyMode = 'ok'
let latencyDelayMs = 0
let tick = 0
let requestCount = 0
let intervalSeconds = 30
let autoSyncEnabledMock = true
let autoSyncIntervalMockSeconds = 300
const latencyRequests: string[] = []
type GroupMock = {
  id: number
  name: string
  description: string
  is_default: boolean
  hosts: number[]
}
let groupsState: GroupMock[] | null = null
let nextGroupId = 2
let groupSaveRequests: Array<{
  groups: Array<{ id: number | null; name: string; description: string; hosts: number[] }>
  monitoring: Record<string, boolean>
  deleted_hosts?: number[]
}> = []
let dismissedHostIds = new Set<number>()
let groupSaveError = ''
let groupMonitoringError: {
  status: number
  body: {
    detail: string
    error_code: string
    config_lines: string[]
    rollback_succeeded: boolean | null
  }
} | null = null
let groupSaveDelayMs = 0
let monitoringState: Record<number, boolean> = {}
let createRequests: Array<{
  method: 'ip_sla' | 'ping_router' | 'ping_server'
  name: string
  destination: string
  interval_seconds: number
  source_interface?: string
  group_id?: number
}> = []
let createOptionsRequests = 0
let createOptionsError = ''
let createSubmitError: { status: number; body: Record<string, unknown> } | null = null
type CreatedHost = {
  id: number
  method: 'ip_sla' | 'ping_router' | 'ping_server'
  interval_seconds: number
  sla_id: number | null
  name: string
  description: string
  status: 'unknown'
  status_code: null
  ip: string
  source: string
  source_interface_cli: string
  response_ms: null
  availability_24h: ReturnType<typeof buckets>
}
let createdHosts: CreatedHost[] = []
let nextCreatedId = 1001

function iso(ms: number): string {
  return new Date(ms).toISOString()
}

function formatMs(value: number): string {
  return value.toFixed(2)
}

function buckets(
  pattern: Array<'up' | 'down' | null>,
  scale: AvailabilityScale = '5m',
) {
  const stepMs = AVAILABILITY_SCALE_SECONDS[scale] * 1000
  const count = 24
  const end = Math.floor(Date.now() / stepMs) * stepMs
  const start = end - (count - 1) * stepMs
  return Array.from({ length: count }, (_, index) => {
    const state = pattern[index] ?? 'unknown'
    return {
      at: iso(start + index * stepMs),
      state,
      successful_checks: state === 'up' ? 2 : 0,
      failed_checks: state === 'down' ? 1 : 0,
    }
  })
}

function rescaleBuckets(base: ReturnType<typeof buckets>, scale: AvailabilityScale) {
  if (scale === '5m') return base
  const stepMs = AVAILABILITY_SCALE_SECONDS[scale] * 1000
  const end = Math.floor(Date.now() / stepMs) * stepMs
  const start = end - (base.length - 1) * stepMs
  return base.map((source, index) => {
    return {
      ...source,
      at: iso(start + index * stepMs),
    }
  })
}

const ROSTOV_PATTERN: Array<'up' | 'down' | null> = [
  ...Array.from({ length: 14 }, () => null),
  'up',
  'up',
  'down',
  'up',
  null,
  'up',
  'up',
  'up',
  'up',
  'up',
]

const UP_HOST = {
  id: 101,
  method: 'ip_sla',
  interval_seconds: 30,
  sla_id: 101,
  name: 'Ростов',
  description: 'Monitoring Rostov availability',
  status: 'up',
  status_code: 2,
  ip: '31.47.144.196',
  source: 'GE1/0/1',
  source_interface_cli: 'GigabitEthernet 1/0/1',
  response_ms: 46.8,
  availability_24h: buckets(ROSTOV_PATTERN),
}

const DOWN_HOST = {
  id: 102,
  method: 'ip_sla',
  interval_seconds: 30,
  sla_id: 102,
  name: 'Филиал Москва',
  description: 'Monitoring Moscow availability',
  status: 'down',
  status_code: 1,
  ip: '10.10.0.5',
  source: 'GE1/0/2',
  response_ms: null,
  availability_24h: buckets([...Array.from({ length: 19 }, () => null), 'down', 'down', 'down', 'down', 'up']),
}

const NEW_HOST = {
  id: 102,
  method: 'ip_sla',
  interval_seconds: 30,
  sla_id: 102,
  name: 'Новый хост',
  description: 'Monitoring new host availability',
  status: 'unknown',
  status_code: null,
  ip: '10.10.0.50',
  source: 'GE1/0/3',
  response_ms: null,
  availability_24h: buckets([]),
}

const DISABLED_HOST = {
  id: 102,
  method: 'ip_sla',
  interval_seconds: 30,
  sla_id: 102,
  name: 'Филиал Омск',
  description: 'Monitoring Omsk availability',
  status: 'disabled',
  status_code: null,
  ip: '10.10.0.7',
  source: 'GE1/0/3',
  response_ms: null,
  availability_24h: buckets([...Array.from({ length: 22 }, () => null), 'up', 'up']),
}

const LONG_HOST_NAME =
  'Высоконагруженныймаршрутизаторрезервногоконтурафилиала Очень длинное имя хоста для проверки переноса текста'

const LONG_HOST = {
  ...UP_HOST,
  id: 105,
  sla_id: 105,
  name: LONG_HOST_NAME,
  description: 'Monitoring long host name availability',
  status: 'unknown',
  status_code: null,
  ip: '10.10.0.105',
  source: 'GE1/0/5',
  response_ms: null,
  availability_24h: buckets([
    ...Array.from({ length: 12 }, () => null),
    'up',
    'up',
    'up',
    'up',
    'up',
    'down',
    'up',
    'up',
    'up',
    'up',
    'up',
    'up',
  ]),
}

const LATENCY_RANGE_SECONDS: Record<string, number> = {
  '1h': 60 * 60,
  '6h': 6 * 60 * 60,
  '24h': 24 * 60 * 60,
  '7d': 7 * 24 * 60 * 60,
}

const LATENCY_RANGE_SCALE: Record<string, number> = {
  '1h': 1,
  '6h': 2,
  '24h': 0.5,
  '7d': 3,
}

function buildLatencyPayload(hostId: number, range: string) {
  const now = Date.now()
  const rangeSeconds = LATENCY_RANGE_SECONDS[range] ?? 3600
  const stepSeconds = range === '1h' ? 300 : range === '6h' ? 1800 : range === '24h' ? 7200 : 43200
  const host =
    hostId === 101
      ? UP_HOST
      : hostId === 105
        ? LONG_HOST
        : hostId === 102
          ? mode === 'new-host'
            ? NEW_HOST
            : mode === 'disabled-monitoring'
              ? DISABLED_HOST
              : DOWN_HOST
          : UP_HOST
  const empty = latencyMode === 'empty' || (mode === 'new-host' && hostId === 102)
  const sparse = latencyMode === 'sparse'
  const hasFailure = !empty && !sparse && range !== '6h'
  const rangeScale = LATENCY_RANGE_SCALE[range] ?? 1
  const pointCount = sparse ? Math.floor(rangeSeconds / stepSeconds) + 1 : 12
  const sparseStride = range === '1h' ? 4 : 10
  const rawPoints = Array.from({ length: pointCount }, (_, index) => {
    const isDown = hasFailure && index === 7
    const isGap = sparse && index % sparseStride !== 0 && index !== pointCount - 1
    const response =
      isDown || isGap ? null : Math.round((40 + index) * rangeScale * 100) / 100
    return {
      t: iso(now - (pointCount - 1 - index) * stepSeconds * 1000),
      response_ms: empty || isDown || isGap ? null : response,
      status: empty || isGap ? 'unknown' : isDown ? 'down' : 'up',
      successful_checks: empty || isDown || isGap ? 0 : 1,
      failed_checks: empty ? 0 : isDown ? 1 : 0,
      _response: empty || isDown || isGap ? null : response,
    }
  })
  const responses = rawPoints
    .map((point) => point._response)
    .filter((value): value is number => value !== null)
  const points = rawPoints.map(({ _response: _discard, ...point }) => point)
  const successfulChecks = rawPoints.reduce(
    (total, point) => total + point.successful_checks,
    0,
  )
  const checks = sparse
    ? successfulChecks + (hasFailure ? 1 : 0)
    : range === '1h'
      ? 12
      : range === '6h'
        ? 13
        : range === '24h'
          ? 14
          : 15
  const summary = empty
    ? {
        min_ms: null,
        avg_ms: null,
        max_ms: null,
        checks: 0,
        successful_checks: 0,
        failed_checks: 0,
      }
    : {
        min_ms: Math.min(...responses),
        avg_ms: Number((responses.reduce((sum, value) => sum + value, 0) / responses.length).toFixed(2)),
        max_ms: Math.max(...responses),
        checks,
        successful_checks: sparse ? successfulChecks : checks - (hasFailure ? 1 : 0),
        failed_checks: hasFailure ? 1 : 0,
      }
  return {
    range,
    step_seconds: stepSeconds,
    from: iso(now - rangeSeconds * 1000),
    to: iso(now),
    generated_at: iso(now),
    host: {
      id: host.id,
      name: host.name,
      description: host.description,
      status: host.status,
      ip: host.ip,
      source: host.source,
      response_ms: empty ? null : host.response_ms,
    },
    points,
    summary,
    collector: {
      status: 'ok',
      reason: null,
      last_attempt_at: iso(now),
      last_success_at: iso(now - 5_000),
      interval_seconds: intervalSeconds,
      stale: false,
    },
  }
}

function buildPayload(scale: AvailabilityScale = '5m') {
  const now = Date.now()
  const lastSuccess = now - 5_000
  const address = mode === 'router-missing' ? '' : '192.168.10.20'
  const hasHosts = [
    'ok',
    'multi',
    'stale',
    'new-host',
    'scanner-error',
    'disabled-monitoring',
    'long-name',
  ].includes(mode)
  const hasCollectorSuccess = hasHosts || ['no-tests', 'scanner-empty-error'].includes(mode)
  const hasScannerSuccess = hasCollectorSuccess
  const baseTestIds =
    mode === 'multi' || mode === 'new-host' || mode === 'disabled-monitoring'
      ? [101, 102]
      : mode === 'long-name'
        ? [101, 105]
        : hasHosts
          ? [101]
          : []
  const testIds = [
    ...baseTestIds,
    ...createdHosts
      .filter((host) => host.method === 'ip_sla')
      .map((host) => host.id),
  ].filter((id) => !dismissedHostIds.has(id))
  const rawHosts = hasHosts
    ? mode === 'new-host'
      ? [
          { ...UP_HOST, response_ms: Number((UP_HOST.response_ms + tick * 1.1).toFixed(2)) },
          NEW_HOST,
        ]
      : [
          { ...UP_HOST, response_ms: Number((UP_HOST.response_ms + tick * 1.1).toFixed(2)) },
          ...(mode === 'multi' ? [DOWN_HOST] : []),
          ...(mode === 'disabled-monitoring' ? [DISABLED_HOST] : []),
          ...(mode === 'long-name' ? [LONG_HOST] : []),
        ]
    : []
  rawHosts.push(...createdHosts)
  const activeRawHosts = rawHosts.filter((host) => !dismissedHostIds.has(host.id))
  const hosts = activeRawHosts.map((host) => {
    const next = monitoringState[host.id] === false
      ? { ...host, status: 'disabled', status_code: null, response_ms: null }
      : host
    return { ...next, availability_24h: rescaleBuckets(next.availability_24h, scale) }
  })
  const groups = groupsState
    ? groupsState.map((group, index) => ({
        id: group.id,
        name: group.name,
        description: group.description,
        position: index,
        is_default: group.is_default,
        hosts: group.hosts
          .map((hostId) => hosts.find((host) => host.id === hostId))
          .filter((host): host is (typeof hosts)[number] => Boolean(host)),
      }))
    : [
        {
          id: 1,
          name: 'Общая группа',
          description: 'Все активные хосты IP SLA, добавленные в Табло автоматически.',
          position: 0,
          is_default: true,
          hosts,
        },
      ]
  const isError = ['stale', 'auth-failed', 'test-missing', 'http-error'].includes(mode)
  const scannerError = ['scanner-error', 'scanner-empty-error'].includes(mode)
  const scannerStatus =
    scannerError
      ? 'error'
      : mode === 'router-missing' || mode === 'snmp-missing'
        ? 'not_configured'
        : hasScannerSuccess
          ? 'ok'
          : 'unknown'

  let status = 'ok'
  let reason: string | null = null
  if (mode === 'router-missing') status = 'not_configured'
  if (mode === 'empty' || mode === 'http-error') status = 'unknown'
  if (mode === 'snmp-missing') {
    status = 'not_configured'
    reason = 'snmp_not_configured'
  }
  if (mode === 'auth-failed') {
    status = 'error'
    reason = 'authentication_failed'
  }
  if (mode === 'test-missing') {
    status = 'error'
    reason = 'test_not_found'
  }
  if (mode === 'stale') {
    status = 'error'
    reason = 'timeout'
  }

  return {
    generated_at: iso(now),
    router_address: address,
    test_id: 101,
    test_ids: testIds,
    hosts,
    groups,
    collector: {
      status,
      reason,
      last_attempt_at: hasCollectorSuccess || isError ? iso(now) : null,
      last_success_at: hasCollectorSuccess ? iso(lastSuccess) : null,
      interval_seconds: intervalSeconds,
      stale: mode === 'stale',
    },
    scanner: {
      status: scannerStatus,
      reason: scannerError ? 'timeout' : null,
      last_attempt_at: hasScannerSuccess || scannerError ? iso(now) : null,
      last_success_at: hasScannerSuccess ? iso(lastSuccess) : null,
      interval_seconds: autoSyncIntervalMockSeconds,
      stale: false,
      hosts_found: testIds.length,
      added_count: mode === 'new-host' ? 1 : 0,
      removed_count: 0,
      auto_sync_enabled: autoSyncEnabledMock,
    },
    availability_scale: scale,
    availability_bucket_seconds: AVAILABILITY_SCALE_SECONDS[scale],
  }
}

async function installHostsRoute(page: Page): Promise<void> {
  await page.route('**/api/hosts/overview/**', async (route) => {
    requestCount += 1
    if (mode === 'http-error') {
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Сервис мониторинга хостов временно недоступен.' }),
      })
      return
    }
    const requested = new URL(route.request().url()).searchParams.get('availability_scale') ?? '5m'
    const scale = (requested in AVAILABILITY_SCALE_SECONDS ? requested : '5m') as AvailabilityScale
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify(buildPayload(scale)),
    })
  })
}

async function installLatencyRoute(page: Page): Promise<void> {
  await page.route('**/api/hosts/*/latency/**', async (route) => {
    const url = new URL(route.request().url())
    const hostId = Number(url.pathname.match(/\/api\/hosts\/(\d+)\/latency\//)?.[1])
    const range = url.searchParams.get('range') ?? '1h'
    latencyRequests.push(`${hostId}:${range}`)
    if (latencyMode === 'http-error') {
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'История задержек временно недоступна.' }),
      })
      return
    }
    if (latencyDelayMs > 0) {
      await new Promise((resolve) => setTimeout(resolve, latencyDelayMs))
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify(buildLatencyPayload(hostId, range)),
    })
  })
}

async function installGroupsRoute(page: Page): Promise<void> {
  await page.route('**/api/hosts/groups/', async (route) => {
    if (route.request().method() !== 'PUT') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ groups: buildPayload().groups }),
      })
      return
    }
    const body = route.request().postDataJSON() as {
      groups: Array<{ id: number | null; name: string; description: string; hosts: number[] }>
      monitoring?: Record<string, boolean>
      deleted_hosts?: number[]
    }
    groupSaveRequests.push(body)
    if (groupSaveDelayMs > 0) {
      await new Promise((resolve) => setTimeout(resolve, groupSaveDelayMs))
    }
    if (groupSaveError) {
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: groupSaveError }),
      })
      return
    }
    if (groupMonitoringError) {
      await route.fulfill({
        status: groupMonitoringError.status,
        contentType: 'application/json',
        body: JSON.stringify(groupMonitoringError.body),
      })
      return
    }
    let nextId = nextGroupId
    const oldDefaultId = groupsState?.find((group) => group.is_default)?.id ?? 1
    const saved = body.groups.map((group, index) => ({
      id: group.id ?? nextId++,
      name: group.name,
      description: group.description,
      hosts: [...group.hosts],
      position: index,
      is_default: false,
    }))
    const defaultGroup = saved.find((group) => group.id === oldDefaultId) ?? saved[0]
    if (defaultGroup) {
      for (const group of saved) group.is_default = group.id === defaultGroup.id
    }
    nextGroupId = nextId
    for (const hostId of body.deleted_hosts ?? []) dismissedHostIds.add(hostId)
    groupsState = saved.map(({ position: _discard, ...group }) => ({
      ...group,
      hosts: group.hosts.filter((hostId) => !dismissedHostIds.has(hostId)),
    }))
    for (const [hostId, enabled] of Object.entries(body.monitoring ?? {})) {
      monitoringState[Number(hostId)] = enabled
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ groups: buildPayload().groups }),
    })
  })
}

async function installCreateRoute(page: Page): Promise<void> {
  await page.route('**/api/hosts/create-options/', async (route) => {
    createOptionsRequests += 1
    if (createOptionsError) {
      await route.fulfill({
        status: 502,
        contentType: 'application/json',
        body: JSON.stringify({
          detail: createOptionsError,
          error_code: 'router_cli_error',
        }),
      })
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        router_address: '192.168.10.20',
        next_sla_id: 103,
        default_ping_interval_seconds: 180,
        source_groups: [
          {
            key: 'gigabitethernet',
            label: 'GigabitEthernet',
            options: [
              { value: 'GigabitEthernet 1/0/1', label: 'GE 1/0/1', depth: 0 },
              { value: 'GigabitEthernet 1/0/2', label: 'GE 1/0/2', depth: 0 },
            ],
          },
          {
            key: 'tunnel',
            label: 'Туннели',
            options: [{ value: 'tunnel 0', label: 'GRE 0', depth: 0 }],
          },
          {
            key: 'source_ip',
            label: 'IP-адреса (source-ip)',
            options: [{ value: 'source-ip 10.0.1.1', label: '10.0.1.1', depth: 0 }],
          },
          {
            key: 'object_group',
            label: 'Группы объектов (object-group)',
            options: [
              {
                value: 'source-ip object-group LAN_ADDRESSES',
                label: 'LAN_ADDRESSES',
                depth: 0,
              },
            ],
          },
        ],
      }),
    })
  })
  await page.route('**/api/hosts/create/', async (route) => {
    if (route.request().method() !== 'POST') {
      await route.continue()
      return
    }
    const body = route.request().postDataJSON() as (typeof createRequests)[number]
    createRequests.push(body)
    if (createSubmitError) {
      await route.fulfill({
        status: createSubmitError.status,
        contentType: 'application/json',
        body: JSON.stringify(createSubmitError.body),
      })
      return
    }
    const id = nextCreatedId++
    const host: CreatedHost = {
      id,
      method: body.method,
      interval_seconds: body.interval_seconds,
      sla_id: body.method === 'ip_sla' ? id : null,
      name: body.name,
      description: '',
      status: 'unknown',
      status_code: null,
      ip: body.destination,
      source: body.source_interface ?? '',
      source_interface_cli: body.source_interface ?? '',
      response_ms: null,
      availability_24h: buckets([]),
    }
    createdHosts.push(host)
    const payload = buildPayload()
    await route.fulfill({
      status: 201,
      contentType: 'application/json',
      body: JSON.stringify({ id, host, groups: payload.groups }),
    })
  })
}

async function goToHosts(page: Page): Promise<void> {
  await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
  if ((page.viewportSize()?.width ?? 1440) <= 960) {
    await page.getByRole('button', { name: 'Открыть меню' }).click()
  }
  await page.getByRole('link', { name: 'Хосты', exact: true }).click()
  await expect(page).toHaveURL(/\/hosts$/)
  await expect(page.getByRole('heading', { level: 1, name: 'Хосты', exact: true })).toBeVisible()
}

async function refreshHosts(page: Page): Promise<void> {
  const before = requestCount
  await page.getByRole('button', { name: 'Обновить данные о хостах' }).click()
  await expect.poll(() => requestCount).toBeGreaterThan(before)
}

test.describe.configure({ mode: 'serial' })

test.describe('Хосты — доступность по IP SLA', () => {
  test.beforeEach(async ({ page }) => {
    mode = 'ok'
    latencyMode = 'ok'
    latencyDelayMs = 0
    tick = 0
    requestCount = 0
    intervalSeconds = 30
    autoSyncEnabledMock = true
    autoSyncIntervalMockSeconds = 300
    latencyRequests.length = 0
    groupsState = null
    dismissedHostIds = new Set()
    nextGroupId = 2
    groupSaveRequests = []
    groupSaveError = ''
    groupMonitoringError = null
    groupSaveDelayMs = 0
    monitoringState = {}
    createRequests = []
    createOptionsRequests = 0
    createOptionsError = ''
    createSubmitError = null
    createdHosts = []
    nextCreatedId = 1001
    await installHostsRoute(page)
    await installLatencyRoute(page)
    await installGroupsRoute(page)
    await installCreateRoute(page)
  })

  test('root видит таблицу доступности, 24-часовую шкалу и обновляет показания', async ({
    page,
  }) => {
    await goToHosts(page)
    await expect(page).toHaveTitle('Хосты — ESR-3250 Табло')
    await expect(page.locator('.nav-item[aria-current="page"]')).toContainText('Хосты')
    await expect(page.locator('.hosts-page')).not.toContainText('Находится в разработке')

    const summary = page.locator('.hosts-summary')
    await expect(summary).toHaveClass(/is-ok/)
    await expect(summary).toContainText('Хосты доступны')
    await expect(summary).toContainText('каждые 30 с')

    const table = page.locator('.hosts-table')
    await expect(table.getByRole('columnheader')).toHaveText([
      'Статус',
      'IP',
      'Источник',
      'Ответ (мс)',
      'Доступность 2ч',
      'Интервал',
      'Тип',
      'График задержки ответов',
    ])
    const row = page.locator('.host-row[data-host-id="101"]')
    await expect(row).toHaveCount(1)
    await expect(row).toHaveAttribute('data-host-status', 'up')
    await expect(row.locator('.host-name')).toHaveText('Ростов')
    await expect(row.locator('.host-status-dot')).toHaveClass(/is-up/)
    await expect(row.locator('.host-ip')).toHaveText('31.47.144.196')
    await expect(row.locator('.source-pill')).toHaveText('GE1/0/1')
    await expect(row.locator('.host-response')).toHaveText('46,8')
    await expect(row.locator('.host-interval')).toHaveText('30 с')
    await expect(row.locator('.host-id')).toHaveText('sla 101')
    await expect(row.locator('.host-id')).toHaveAttribute('title', 'IP SLA-тест')
    await expect(row.getByText('Доступен', { exact: true })).toHaveCount(1)
    const dotSize = await row.locator('.host-status-dot').evaluate((element) => {
      const style = getComputedStyle(element)
      return { width: style.width, height: style.height }
    })
    expect(dotSize).toEqual({ width: '13px', height: '13px' })

    const bars = row.locator('.availability-hour')
    await expect(bars).toHaveCount(24)
    await expect(row.locator('.availability-hour.is-up')).toHaveCount(8)
    await expect(row.locator('.availability-hour.is-down')).toHaveCount(1)
    await expect(row.locator('.availability-hour.is-unknown')).toHaveCount(15)
    await expect(row.locator('.availability-bars')).toHaveAttribute(
      'aria-label',
      'Доступность за 2 часа, масштаб 5 минут: доступно - 8, недоступно - 1, без данных - 15',
    )
    await expect(bars.nth(16)).toHaveAttribute('title', /недоступен/)
    await expect(bars.nth(16)).toHaveAttribute(
      'title',
      /^Каждый индикатор - 5 минут за последние 2 часа\./,
    )
    expect(await bars.nth(16).getAttribute('title')).not.toMatch(/[—–]/)
    expect(await page.locator('.auto-refresh-note').getAttribute('title')).not.toMatch(/[—–]/)
    expect(await page.locator('.availability-scale-button').first().getAttribute('title')).not.toMatch(
      /[—–]/,
    )
    await expect(page.locator('.hosts-legend')).toHaveCount(0)
    await expect(page.locator('.hosts-card').first()).not.toContainText('Каждый индикатор')

    const expandButton = row.locator('.expand-button[aria-expanded]')
    await expect(expandButton).toHaveCount(1)
    await expect(expandButton).toHaveAttribute('aria-expanded', 'false')
    await expect(expandButton).toHaveAccessibleName('Показать график задержки для Ростов')
    expect((await expandButton.innerText()).trim()).toBe('')

    await screenshot(page, 'hosts-desktop')

    const panel = page.locator('#host-latency-101')
    await row.locator('.host-name').click()
    await expect(panel).toHaveCount(0)
    await expect(expandButton).toHaveAttribute('aria-expanded', 'false')
    await row.locator('.host-ip').click()
    await expect(panel).toHaveCount(0)
    await expect(expandButton).toHaveAttribute('aria-expanded', 'false')
    await expandButton.click()
    await expect(panel).toBeVisible()
    await expect(expandButton).toHaveAttribute('aria-expanded', 'true')
    await expect(panel.getByRole('heading', { name: 'Задержка ответов' })).toBeVisible()
    await expect(panel.getByRole('button', { name: '1 час', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await expect.poll(() => latencyRequests.at(-1)).toBe('101:1h')
    await expect(panel.locator('canvas')).toBeVisible()
    await expect(panel.locator('.latency-plot')).toHaveCSS('height', '138px')
    const chartWrap = panel.locator('.latency-chart-wrap')
    await expect(chartWrap).toHaveAttribute('data-y-axis-max', '76.5')

    const zoomIn = panel.getByRole('button', { name: 'Приблизить график по времени' })
    const zoomOut = panel.getByRole('button', { name: 'Отдалить график по времени' })
    const zoomReset = panel.getByRole('button', { name: 'Сбросить' })
    await expect(zoomIn).toBeEnabled()
    await expect(zoomReset).toBeDisabled()
    await zoomIn.click()
    await expect(zoomReset).toBeEnabled()
    await zoomIn.click()
    await expect(zoomOut).toBeEnabled()
    await zoomReset.click()
    await expect(zoomReset).toBeDisabled()

    await panel.getByRole('button', { name: '24 часа', exact: true }).click()
    await expect.poll(() => latencyRequests.at(-1)).toBe('101:24h')
    await expect(panel.getByRole('button', { name: '24 часа', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await expect(panel.locator('canvas')).toBeVisible()
    await expect(panel.locator('.latency-stats')).toContainText('14')
    await expect(panel.locator('.latency-chart-wrap')).not.toHaveClass(/is-refreshing/)
    await expect(panel.locator('.latency-chart-wrap')).toHaveAttribute(
      'data-y-axis-max',
      '38.25',
    )
    await expect(panel).toHaveCSS('opacity', '1')

    const beforeRefresh = latencyRequests.length
    await refreshHosts(page)
    await expect.poll(() => latencyRequests.length).toBeGreaterThan(beforeRefresh)
    await expect.poll(() => latencyRequests.at(-1)).toBe('101:24h')
    await expect(panel.getByRole('button', { name: '24 часа', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await expect(panel.locator('.latency-chart-wrap')).not.toHaveClass(/is-refreshing/)
    await page.waitForTimeout(300)
    await screenshot(page, 'hosts-latency')

    await expandButton.click()
    await expect(panel).toHaveCount(0)
    await expect(expandButton).toHaveAttribute('aria-expanded', 'false')

    tick = 1
    await refreshHosts(page)
    await expect(row.locator('.host-response')).toHaveText('47,9')
    await expect(page.locator('.hosts-inline-error')).toHaveCount(0)
  })

  test('длинное имя переносится в первой колонке до 210px и не сжимает шкалу доступности', async ({
    page,
  }) => {
    mode = 'long-name'
    await goToHosts(page)
    const table = page.locator('.hosts-table')
    const longRow = page.locator('.host-row[data-host-id="105"]')
    const normalRow = page.locator('.host-row[data-host-id="101"]')
    const longName = longRow.locator('.host-name')

    await expect(table).toBeVisible()
    await expect(longName).toHaveText(LONG_HOST_NAME)
    await expect(longRow.locator('.host-id')).toHaveText('sla 105')

    const layout = await page.evaluate(() => {
      const table = document.querySelector('.hosts-table') as HTMLTableElement
      const wrap = table.parentElement as HTMLElement
      const measureRow = (id: string) => {
        const row = document.querySelector(`.host-row[data-host-id="${id}"]`) as HTMLElement
        const firstCell = row.querySelector('td') as HTMLElement
        const name = row.querySelector('.host-name') as HTMLElement
        const availabilityCell = row.querySelector('.host-availability-cell') as HTMLElement
        const bars = row.querySelector('.availability-bars') as HTMLElement
        const nameStyle = getComputedStyle(name)
        const textRange = document.createRange()
        textRange.selectNodeContents(name)
        const textRects = [...textRange.getClientRects()]
        return {
          firstCellWidth: firstCell.getBoundingClientRect().width,
          firstCellRight: firstCell.getBoundingClientRect().right,
          nameRight: Math.max(...textRects.map((rect) => rect.right)),
          nameHeight: name.getBoundingClientRect().height,
          lineHeight: Number.parseFloat(nameStyle.lineHeight),
          whiteSpace: nameStyle.whiteSpace,
          overflowWrap: nameStyle.overflowWrap,
          availabilityCellWidth: availabilityCell.getBoundingClientRect().width,
          barsWidth: bars.getBoundingClientRect().width,
          barWidths: [...row.querySelectorAll('.availability-hour')].map(
            (bar) => bar.getBoundingClientRect().width,
          ),
        }
      }
      return {
        tableWidth: table.getBoundingClientRect().width,
        wrapWidth: wrap.getBoundingClientRect().width,
        tableScrollWidth: table.scrollWidth,
        wrapScrollWidth: wrap.scrollWidth,
        availabilityHeaderWidth: (
          table.querySelector('th.col-availability') as HTMLElement
        ).getBoundingClientRect().width,
        long: measureRow('105'),
        normal: measureRow('101'),
      }
    })

    expect(layout.tableWidth).toBeLessThanOrEqual(layout.wrapWidth + 1)
    expect(layout.tableScrollWidth).toBeLessThanOrEqual(layout.wrapScrollWidth + 1)

    expect(layout.long.firstCellWidth).toBeLessThanOrEqual(210.5)
    expect(layout.long.firstCellWidth).toBeCloseTo(layout.normal.firstCellWidth, 1)
    expect(layout.long.whiteSpace).toBe('normal')
    expect(layout.long.overflowWrap).toBe('anywhere')
    expect(layout.long.nameHeight).toBeGreaterThan(layout.long.lineHeight * 2)
    expect(layout.long.nameRight).toBeLessThanOrEqual(layout.long.firstCellRight)

    expect(layout.long.availabilityCellWidth).toBeCloseTo(310, 1)
    expect(layout.long.availabilityCellWidth).toBeCloseTo(layout.normal.availabilityCellWidth, 2)
    expect(layout.availabilityHeaderWidth).toBeCloseTo(layout.long.availabilityCellWidth, 2)
    expect(layout.long.barsWidth).toBeCloseTo(layout.normal.barsWidth, 2)
    const allBarWidths = [...layout.long.barWidths, ...layout.normal.barWidths]
    expect(allBarWidths).toHaveLength(48)
    expect(Math.max(...allBarWidths) - Math.min(...allBarWidths)).toBeLessThan(0.02)

    await expect(normalRow.locator('.host-name')).toHaveText('Ростов')
    await screenshot(page, 'hosts-long-name')
  })

  test('переключает масштаб индикации доступности и обновляет заголовки и подсказки', async ({
    page,
  }) => {
    await goToHosts(page)
    const summary = page.locator('.hosts-summary')
    const picker = page.getByRole('group', { name: /Масштаб индикации доступности/ })
    const row = page.locator('.host-row[data-host-id="101"]')
    const bars = row.locator('.availability-hour')
    const scaleButtons = picker.getByRole('button')
    const availabilityHeader = page.locator('.hosts-table th.col-availability')
    const barWidths: number[][] = []
    const measureBarWidths = async () => {
      const widths = await bars.evaluateAll((elements) =>
        elements.map((element) => element.getBoundingClientRect().width),
      )
      barWidths.push(widths)
      return widths
    }

    await expect(picker).toBeVisible()
    await expect(picker.locator('.availability-scale-label')).toHaveText(
      'Масштаб индикации доступности:',
    )
    await expect(scaleButtons).toHaveText(['5м', '10м', '30м', '1ч'])
    await expect(scaleButtons.nth(0)).toHaveAttribute('aria-pressed', 'true')
    const noteBox = await summary.locator('.auto-refresh-note').boundingBox()
    const pickerBox = await picker.boundingBox()
    expect(noteBox).not.toBeNull()
    expect(pickerBox).not.toBeNull()
    expect(pickerBox!.y).toBeGreaterThanOrEqual(noteBox!.y + noteBox!.height)

    await expect(availabilityHeader).toHaveText('Доступность 2ч')
    await expect(bars).toHaveCount(24)
    await expect(row.locator('.availability-hour.is-up')).toHaveCount(8)
    await expect(row.locator('.availability-hour.is-down')).toHaveCount(1)
    await expect(row.locator('.availability-hour.is-unknown')).toHaveCount(15)
    await expect(row.locator('.availability-bars')).toHaveAttribute(
      'aria-label',
      'Доступность за 2 часа, масштаб 5 минут: доступно - 8, недоступно - 1, без данных - 15',
    )
    await expect(bars.nth(16)).toHaveAttribute(
      'title',
      /^Каждый индикатор - 5 минут за последние 2 часа\./,
    )
    await expect(bars.nth(16)).toHaveAttribute('title', /недоступен/)
    await measureBarWidths()
    expect(
      await row.locator('.availability-bars').evaluate(
        (element) => element.scrollWidth - element.clientWidth,
      ),
    ).toBeLessThanOrEqual(1)

    await scaleButtons.nth(1).click()
    await expect(availabilityHeader).toHaveText('Доступность 4ч')
    await expect(scaleButtons.nth(1)).toHaveAttribute('aria-pressed', 'true')
    await expect(scaleButtons.nth(0)).toHaveAttribute('aria-pressed', 'false')
    await expect(bars).toHaveCount(24)
    await expect(row.locator('.availability-hour.is-up')).toHaveCount(8)
    await expect(row.locator('.availability-hour.is-down')).toHaveCount(1)
    await expect(row.locator('.availability-hour.is-unknown')).toHaveCount(15)
    await expect(row.locator('.availability-bars')).toHaveAttribute(
      'aria-label',
      'Доступность за 4 часа, масштаб 10 минут: доступно - 8, недоступно - 1, без данных - 15',
    )
    await expect(bars.nth(16)).toHaveAttribute(
      'title',
      /^Каждый индикатор - 10 минут за последние 4 часа\./,
    )
    await measureBarWidths()

    await scaleButtons.nth(2).click()
    await expect(availabilityHeader).toHaveText('Доступность 12ч')
    await expect(bars).toHaveCount(24)
    await expect(row.locator('.availability-hour.is-up')).toHaveCount(8)
    await expect(row.locator('.availability-hour.is-down')).toHaveCount(1)
    await expect(row.locator('.availability-hour.is-unknown')).toHaveCount(15)
    await expect(row.locator('.availability-bars')).toHaveAttribute(
      'aria-label',
      'Доступность за 12 часов, масштаб 30 минут: доступно - 8, недоступно - 1, без данных - 15',
    )
    await expect(bars.nth(16)).toHaveAttribute(
      'title',
      /^Каждый индикатор - 30 минут за последние 12 часов\./,
    )
    await measureBarWidths()

    await scaleButtons.nth(3).click()
    await expect(availabilityHeader).toHaveText('Доступность 24ч')
    await expect(bars).toHaveCount(24)
    await expect(row.locator('.availability-hour.is-up')).toHaveCount(8)
    await expect(row.locator('.availability-hour.is-down')).toHaveCount(1)
    await expect(row.locator('.availability-hour.is-unknown')).toHaveCount(15)
    await expect(row.locator('.availability-bars')).toHaveAttribute(
      'aria-label',
      'Доступность за 24 часа, масштаб 1 час: доступно - 8, недоступно - 1, без данных - 15',
    )
    await expect(bars.nth(16)).toHaveAttribute(
      'title',
      /^Каждый индикатор - 1 час за последние 24 часа\./,
    )
    await measureBarWidths()

    const referenceWidths = barWidths[3]
    for (const widths of barWidths) {
      expect(widths).toHaveLength(24)
      expect(Math.max(...widths) - Math.min(...widths)).toBeLessThan(0.05)
      widths.forEach((width, index) => {
        expect(Math.abs(width - referenceWidths[index])).toBeLessThan(0.05)
      })
    }

    const beforeRefresh = requestCount
    await refreshHosts(page)
    await expect.poll(() => requestCount).toBeGreaterThan(beforeRefresh)
    await expect(availabilityHeader).toHaveText('Доступность 24ч')
    await expect(scaleButtons.nth(3)).toHaveAttribute('aria-pressed', 'true')
    await expect(bars).toHaveCount(24)

    mode = 'http-error'
    await scaleButtons.nth(1).click()
    await expect(page.locator('.hosts-inline-error')).toBeVisible()
    await expect(availabilityHeader).toHaveText('Доступность 24ч')
    await expect(scaleButtons.nth(3)).toHaveAttribute('aria-pressed', 'true')
    await expect(bars).toHaveCount(24)
  })

  test('переключение периода не скрывает график и не меняет высоту блока', async ({ page }) => {
    await goToHosts(page)
    const row = page.locator('.host-row[data-host-id="101"]')
    await row.locator('.expand-button[aria-expanded]').click()

    const panel = page.locator('#host-latency-101')
    const chartWrap = panel.locator('.latency-chart-wrap')
    await expect(panel.locator('canvas')).toBeVisible()
    await expect(chartWrap).not.toHaveClass(/is-refreshing/)
    await expect(chartWrap).toHaveAttribute('data-y-axis-max', '76.5')
    await expect(panel.locator('.latency-stats')).toContainText('неуспешных: 1')

    const initialBox = await panel.boundingBox()
    expect(initialBox).not.toBeNull()
    const initialHeight = initialBox!.height

    latencyDelayMs = 450
    await panel.getByRole('button', { name: '6 часов', exact: true }).click()
    await expect(chartWrap).toHaveClass(/is-refreshing/)
    await expect(panel).toHaveAttribute('aria-busy', 'true')

    const loadingFrames = await page.evaluate(async () => {
      const root = document.querySelector<HTMLElement>('.latency-panel')
      const frames: Array<{ height: number; hasCanvas: boolean }> = []
      for (let index = 0; index < 12; index += 1) {
        await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()))
        frames.push({
          height: root?.getBoundingClientRect().height ?? -1,
          hasCanvas: Boolean(root?.querySelector('canvas')),
        })
      }
      return frames
    })
    expect(loadingFrames.every((frame) => frame.hasCanvas)).toBe(true)
    expect(
      loadingFrames.every((frame) => Math.abs(frame.height - initialHeight) < 0.6),
    ).toBe(true)

    await expect(chartWrap).not.toHaveClass(/is-refreshing/)
    await expect(chartWrap).toHaveAttribute('data-y-axis-max', '153')
    await expect(panel).toHaveAttribute('aria-busy', 'false')
    await expect(panel.locator('canvas')).toBeVisible()
    await expect(panel.locator('.latency-stats')).toContainText('13')
    await expect(panel.locator('.latency-stats')).toContainText('неуспешных: 0')
    await expect(panel.locator('.latency-legend-item.is-placeholder')).toHaveCount(1)

    const updatedBox = await panel.boundingBox()
    expect(updatedBox).not.toBeNull()
    expect(Math.abs(updatedBox!.height - initialHeight)).toBeLessThan(0.6)
  })

  test('график задержек показывает ошибку, пустые данные и восстанавливается', async ({
    page,
  }) => {
    latencyMode = 'http-error'
    await goToHosts(page)
    const row = page.locator('.host-row[data-host-id="101"]')
    await row.locator('.expand-button[aria-expanded]').click()

    const panel = page.locator('#host-latency-101')
    await expect(panel).toBeVisible()
    await expect(panel.locator('.latency-error')).toBeVisible()
    await expect(panel.locator('.latency-error')).toContainText(
      'История задержек временно недоступна.',
    )
    await expect(panel.locator('canvas')).toHaveCount(0)

    latencyMode = 'ok'
    await panel.getByRole('button', { name: 'Повторить' }).click()
    await expect(panel.locator('canvas')).toBeVisible()

    latencyMode = 'empty'
    await panel.getByRole('button', { name: '6 часов', exact: true }).click()
    await expect(panel.locator('.latency-no-data')).toBeVisible()
    await expect(panel.locator('.latency-no-data')).toContainText(
      'За выбранный период данных о задержках нет',
    )
    await expect(panel.locator('canvas')).toHaveCount(0)

    latencyMode = 'ok'
    await panel.getByRole('button', { name: '1 час', exact: true }).click()
    await expect(panel.locator('canvas')).toBeVisible()

    await row.locator('.expand-button[aria-expanded]').click()
    await expect(panel).toHaveCount(0)
  })

  test('рисует линию графика при разреженных проверках во всех масштабах', async ({
    page,
  }) => {
    latencyMode = 'sparse'
    await goToHosts(page)
    const row = page.locator('.host-row[data-host-id="101"]')
    await row.locator('.expand-button[aria-expanded]').click()

    const panel = page.locator('#host-latency-101')
    const canvas = panel.locator('canvas')
    await expect(canvas).toBeVisible()

    const linePixels = async () =>
      canvas.evaluate((element) => {
        const context = (element as HTMLCanvasElement).getContext('2d')
        if (!context) return 0
        const pixels = context.getImageData(0, 0, element.width, element.height).data
        let count = 0
        for (let index = 0; index < pixels.length; index += 4) {
          const red = pixels[index]
          const green = pixels[index + 1]
          const blue = pixels[index + 2]
          const alpha = pixels[index + 3]
          if (alpha > 128 && blue - red > 80 && blue - green > 40) count += 1
        }
        return count
      })

    const scales = [
      { label: '1 час', range: '1h' },
      { label: '6 часов', range: '6h' },
      { label: '24 часа', range: '24h' },
      { label: '7 дней', range: '7d' },
    ]
    for (const scale of scales) {
      if (scale.range !== '1h') {
        await panel.getByRole('button', { name: scale.label, exact: true }).click()
      }
      await expect(panel).toHaveAttribute('aria-busy', 'false')
      await expect(canvas).toBeVisible()
      await expect.poll(linePixels, { message: `линия графика ${scale.range}` }).toBeGreaterThan(100)
    }
    await screenshot(page, 'hosts-latency-sparse')
  })

  test('показывает несколько хостов, недоступный хост и устаревшие данные', async ({ page }) => {
    mode = 'multi'
    await goToHosts(page)
    await expect(page.locator('.host-row')).toHaveCount(2)
    const summary = page.locator('.hosts-summary')
    await expect(summary).toHaveClass(/is-error/)
    await expect(summary).toContainText('Есть недоступные хосты')
    await expect(summary).toContainText('Недоступных хостов: 1 из 2')

    const down = page.locator('.host-row[data-host-id="102"]')
    await expect(down).toHaveAttribute('data-host-status', 'down')
    await expect(down.locator('.host-name')).toHaveText('Филиал Москва')
    await expect(down.locator('.host-status-dot')).toHaveClass(/is-down/)
    await expect(down.locator('.host-response')).toHaveText('—')
    await expect(down.locator('.availability-hour.is-down')).toHaveCount(4)
    await expect(down.getByText('Недоступен', { exact: true })).toHaveCount(1)

    mode = 'stale'
    await refreshHosts(page)
    await expect(summary).toHaveClass(/is-warning/)
    await expect(summary).toContainText('Данные устарели')
    await expect(summary).toContainText('Роутер не ответил на SNMP-запрос вовремя')
    await expect(page.locator('.host-row')).toHaveCount(1)
  })

  test('выключенный IP SLA остаётся в списке с иконкой и учитывается в свёрнутой группе', async ({
    page,
  }) => {
    mode = 'disabled-monitoring'
    await goToHosts(page)
    const summary = page.locator('.hosts-summary')
    await expect(summary).toHaveClass(/is-ok/)
    await expect(summary).not.toContainText('Есть недоступные хосты')
    await expect(summary.locator('.summary-detail')).toContainText('отключено: 1')
    await expect(page.locator('.host-row')).toHaveCount(2)

    const disabled = page.locator('.host-row[data-host-id="102"]')
    await expect(disabled).toHaveAttribute('data-host-status', 'disabled')
    await expect(disabled.locator('.host-status-icon')).toBeVisible()
    await expect(disabled.locator('.host-status-dot')).toHaveCount(0)
    await expect(disabled.locator('.host-name')).toHaveText('Филиал Омск')
    await expect(disabled.locator('.host-identity')).toHaveAttribute('title', 'Мониторинг отключен')
    await expect(disabled.getByText('Мониторинг отключен', { exact: true })).toHaveCount(1)
    await expect(disabled.locator('.host-response')).toHaveText('—')
    await expect(disabled.locator('.availability-hour.is-up')).toHaveCount(2)
    await screenshot(page, 'hosts-disabled-monitoring')

    await disabled.click()
    await expect(disabled).not.toHaveClass(/is-expanded/)
    await expect(page.locator('#host-latency-102')).toHaveCount(0)
    await expect(page.locator('.latency-panel')).toHaveCount(0)

    await page.getByRole('button', { name: 'Свернуть группу Общая группа' }).click()
    const collapsed = page.locator('.host-group-collapsed')
    await expect(collapsed.locator('.collapsed-stat.is-disabled')).toHaveText('Отключены: 1')
    await expect(collapsed.locator('.collapsed-stat.is-down')).toHaveText('Недоступны: 0')
    await screenshot(page, 'hosts-disabled-collapsed')
  })

  test('на мобильном выключенный хост показывает иконку вместо цветной точки', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    mode = 'disabled-monitoring'
    await goToHosts(page)
    const card = page.locator('.host-card[data-host-id="102"]')
    await expect(card).toHaveAttribute('data-host-status', 'disabled')
    await expect(card.locator('.host-status-icon')).toBeVisible()
    await expect(card.locator('.host-status-dot')).toHaveCount(0)
    await expect(card).toContainText('Мониторинг отключен')
    await expect(card.locator('.response-unit')).toHaveCount(0)

    await card.click()
    await expect(card).not.toHaveClass(/is-expanded/)
    await expect(page.locator('#host-latency-102')).toHaveCount(0)
    await expect(page.locator('.latency-panel')).toHaveCount(0)
  })

  test('показывает понятные состояния без данных, ошибки конфигурации и восстанавливается после 503', async ({
    page,
  }) => {
    mode = 'empty'
    await goToHosts(page)
    const summary = page.locator('.hosts-summary')
    const empty = page.locator('.hosts-empty')
    await expect(summary).toHaveClass(/is-neutral/)
    await expect(summary).toContainText('Данные о хостах ещё не собраны')
    await expect(empty.getByRole('heading', { name: 'Данные о хостах ещё не собраны' })).toBeVisible()
    await expect(empty.getByRole('link')).toHaveCount(0)

    mode = 'router-missing'
    await refreshHosts(page)
    await expect(summary).toContainText('Адрес роутера не задан')
    await expect(empty.getByRole('heading', { name: 'Адрес роутера не задан' })).toBeVisible()
    await expect(empty.getByRole('link', { name: 'Перейти в настройки' })).toHaveAttribute(
      'href',
      '/settings/router',
    )

    mode = 'snmp-missing'
    await refreshHosts(page)
    await expect(summary).toContainText('SNMP не настроен')
    await expect(empty.getByRole('heading', { name: 'SNMP не настроен' })).toBeVisible()
    await expect(empty.getByRole('link', { name: 'Настроить SNMP' })).toHaveAttribute(
      'href',
      '/settings/router',
    )

    mode = 'auth-failed'
    await refreshHosts(page)
    await expect(summary).toHaveClass(/is-error/)
    await expect(summary).toContainText('SNMP-сервер отклонил вход')
    await expect(empty.getByRole('link', { name: 'Проверить доступ' })).toBeVisible()

    mode = 'test-missing'
    await refreshHosts(page)
    await expect(summary).toContainText('IP SLA тест не настроен')
    await expect(empty).toContainText('101')
    await expect(empty.getByRole('link', { name: 'Проверить настройки' })).toBeVisible()

    mode = 'http-error'
    await page.reload()
    await expect(page.locator('.hosts-empty.is-error')).toContainText('Не удалось загрузить данные о хостах')
    await expect(page.locator('.hosts-empty.is-error')).toContainText('Повторить')

    mode = 'ok'
    const retry = page.getByRole('button', { name: 'Повторить' })
    await retry.click()
    await expect(page.locator('.host-row[data-host-id="101"]')).toBeVisible()
    await expect(page.locator('.hosts-inline-error')).toHaveCount(0)
  })

  test('синхронизирует список IP SLA: новый хост, удаление, ошибка сканера и пустой список', async ({
    page,
  }) => {
    mode = 'new-host'
    await goToHosts(page)
    const summary = page.locator('.hosts-summary')
    await expect(summary).toContainText('Статус хостов неизвестен')
    await expect(summary.locator('.auto-refresh-note')).toContainText('данные каждые 30 с')
    await expect(summary.locator('.auto-refresh-note')).toContainText('список каждые 5 мин')
    await expect(page.locator('.host-row')).toHaveCount(2)

    const newRow = page.locator('.host-row[data-host-id="102"]')
    await expect(newRow).toHaveAttribute('data-host-status', 'unknown')
    await expect(newRow.locator('.host-name')).toHaveText('Новый хост')
    await expect(newRow.locator('.host-ip')).toHaveText('10.10.0.50')
    await expect(newRow.locator('.source-pill')).toHaveText('GE1/0/3')
    await expect(newRow.locator('.host-response')).toHaveText('—')
    await expect(newRow.locator('.host-status-dot')).toHaveClass(/is-unknown/)
    await expect(newRow.locator('.host-identity')).toHaveAttribute('title', 'Статус неизвестен')

    await newRow.locator('.expand-button[aria-expanded]').click()
    const newPanel = page.locator('#host-latency-102')
    await expect(newPanel.locator('.latency-no-data')).toBeVisible()
    await expect(newPanel.locator('.latency-no-data')).toContainText(
      'За выбранный период данных о задержках нет',
    )

    mode = 'ok'
    await refreshHosts(page)
    await expect(page.locator('.host-row')).toHaveCount(1)
    await expect(page.locator('.host-row[data-host-id="102"]')).toHaveCount(0)
    await expect(page.locator('#host-latency-102')).toHaveCount(0)
    await expect(page.locator('.host-row[data-host-id="101"]')).toBeVisible()
    await expect(page.locator('.hosts-scanner-notice')).toHaveCount(0)

    mode = 'scanner-error'
    await refreshHosts(page)
    await expect(page.locator('.host-row[data-host-id="101"]')).toBeVisible()
    const notice = page.locator('.hosts-scanner-notice')
    await expect(notice).toContainText('Не удалось обновить список IP SLA тестов')
    await expect(notice).toContainText('Показан список от')
    await expect(page.locator('.host-row[data-host-id="101"]')).toBeVisible()

    mode = 'no-tests'
    await refreshHosts(page)
    const empty = page.locator('.hosts-empty')
    await expect(summary).toContainText('Хосты ещё не добавлены')
    await expect(summary.locator('.summary-chip')).toHaveCount(0)
    await expect(summary.locator('.auto-refresh-note')).toContainText('данные каждые 30 с')
    await expect(summary.locator('.auto-refresh-note')).toContainText('список каждые 5 мин')
    await expect(empty.getByRole('heading', { name: 'Хосты ещё не добавлены' })).toBeVisible()
    await expect(empty).toContainText('Добавьте хост вручную или дождитесь синхронизации')
    await expect(empty).toContainText('конфигурация проверяется каждые 5 мин')
    await expect(empty.getByRole('button', { name: 'Добавить хост' })).toBeVisible()
    await expect(empty.getByRole('link')).toHaveCount(0)
    await expect(page.locator('.hosts-scanner-notice')).toHaveCount(0)

    mode = 'scanner-empty-error'
    await refreshHosts(page)
    await expect(summary).toHaveClass(/is-error/)
    await expect(
      empty.getByRole('heading', { name: 'Не удалось обновить список IP SLA тестов' }),
    ).toBeVisible()
    await expect(empty).toContainText('Последняя успешная синхронизация')
    await expect(empty.getByRole('link', { name: 'Проверить настройки' })).toHaveAttribute(
      'href',
      '/settings/router',
    )

    mode = 'ok'
    await refreshHosts(page)
    await expect(page.locator('.host-row[data-host-id="101"]')).toBeVisible()
    await expect(page.locator('.hosts-scanner-notice')).toHaveCount(0)

    autoSyncEnabledMock = false
    autoSyncIntervalMockSeconds = 600
    await refreshHosts(page)
    const autoRefresh = summary.locator('.auto-refresh-note')
    await expect(autoRefresh).toContainText('данные каждые 30 с')
    await expect(autoRefresh).toContainText('список вручную')
    await expect(autoRefresh).not.toContainText('список каждые')
    await expect(autoRefresh).toHaveAttribute('title', /Автосинхронизация списка отключена/)
    await expect(page.locator('.hosts-scanner-notice')).toHaveCount(0)

    mode = 'no-tests'
    await refreshHosts(page)
    await expect(summary).toContainText('Хосты ещё не добавлены')
    await expect(empty).toContainText('запустите синхронизацию в настройках роутера')
    await expect(empty.getByRole('link', { name: 'Настроить синхронизацию' })).toHaveAttribute(
      'href',
      '/settings/router',
    )
  })

  test('показывает группы, сворачивает их и переносит подсказку в ячейки доступности', async ({
    page,
  }) => {
    mode = 'multi'
    groupsState = [
      { id: 1, name: 'Офис', description: 'Основные узлы', is_default: true, hosts: [101] },
      { id: 2, name: 'Резерв', description: 'Узлы филиала', is_default: false, hosts: [102] },
      { id: 3, name: 'Архив', description: '', is_default: false, hosts: [] },
    ]
    await goToHosts(page)

    const cards = page.locator('.host-group-card')
    await expect(cards).toHaveCount(3)
    await expect(cards.nth(0).getByRole('heading', { level: 2, name: 'Офис' })).toBeVisible()
    await expect(cards.nth(0)).toContainText('Основные узлы')
    await expect(cards.nth(1).getByRole('heading', { level: 2, name: 'Резерв' })).toBeVisible()
    await expect(cards.nth(1)).toContainText('Узлы филиала')
    await expect(cards.nth(2).getByRole('heading', { level: 2, name: 'Архив' })).toBeVisible()
    await expect(cards.nth(0).locator('.hosts-heading p')).toHaveText('Основные узлы')
    await expect(cards.nth(2).locator('.hosts-heading p')).toHaveCount(0)
    await expect(cards.nth(2)).not.toContainText('Без описания')
    await expect(cards.nth(0).locator('.host-row[data-host-id="101"]')).toHaveCount(1)
    await expect(cards.nth(0).locator('.host-row[data-host-id="102"]')).toHaveCount(0)
    await expect(cards.nth(1).locator('.host-row[data-host-id="102"]')).toHaveCount(1)
    await expect(cards.nth(2).locator('.host-group-empty')).toContainText(
      'В этой группе пока нет хостов',
    )
    await expect(page.locator('.hosts-legend')).toHaveCount(0)
    await expect(cards.first()).not.toContainText('Каждый индикатор')

    const bar = cards.nth(0).locator('.availability-hour').first()
    await expect(bar).toHaveAttribute(
      'title',
      /^Каждый индикатор - 5 минут за последние 2 часа\./,
    )
    await expect(cards.nth(1).locator('.availability-hour').first()).toHaveAttribute(
      'title',
      /^Каждый индикатор - 5 минут за последние 2 часа\./,
    )

    const officeToggle = cards.nth(0).locator('.group-toggle-button')
    await expect(officeToggle).toHaveAttribute('aria-expanded', 'true')
    await expect(officeToggle).toHaveAccessibleName('Свернуть группу Офис')
    await screenshot(page, 'hosts-groups')

    await officeToggle.click()
    await expect(officeToggle).toHaveAttribute('aria-expanded', 'false')
    await expect(officeToggle).toHaveAccessibleName('Развернуть группу Офис')
    const collapsedOffice = cards.nth(0).locator('.host-group-collapsed')
    await expect(collapsedOffice).toBeVisible()
    await expect(collapsedOffice).toContainText('Доступны: 1')
    await expect(collapsedOffice).toContainText('Недоступны: 0')
    await expect(collapsedOffice).toContainText('Нет данных: 0')
    await expect(cards.nth(0).locator('.hosts-table-wrap')).toHaveCount(0)
    await expect(cards.nth(1).locator('.host-row[data-host-id="102"]')).toBeVisible()

    const reserveToggle = cards.nth(1).locator('.group-toggle-button')
    await reserveToggle.click()
    const collapsedReserve = cards.nth(1).locator('.host-group-collapsed')
    await expect(collapsedReserve).toContainText('Доступны: 0')
    await expect(collapsedReserve).toContainText('Недоступны: 1')
    await expect(collapsedReserve).toContainText('Нет данных: 0')

    await officeToggle.click()
    await expect(cards.nth(0).locator('.host-row[data-host-id="101"]')).toBeVisible()
    await expect(cards.nth(0).locator('.host-group-collapsed')).toHaveCount(0)
    await expect(cards.nth(1).locator('.host-group-collapsed')).toBeVisible()
  })

  test('редактор групп: порядок, перенос, пустая группа, применение и отмена', async ({ page }) => {
    mode = 'multi'
    await goToHosts(page)

    const editButton = page.getByRole('button', { name: 'Изменить', exact: true })
    await expect(editButton).toBeVisible()
    await editButton.click()
    const dialog = page.getByRole('dialog', { name: 'Редактор групп' })
    await expect(dialog).toBeVisible()
    await expect(dialog.locator('.group-editor-card')).toHaveCount(1)
    await expect(dialog.locator('.group-name-input')).toHaveValue('Общая группа')
    await expect(dialog).not.toContainText('Пустые группы сохраняются')
    await expect(dialog.locator('.groups-editor-body')).not.toContainText('Перетаскивайте группы')
    const footerNote = dialog.locator('.groups-editor-footer-note')
    await expect(footerNote).toContainText('Перетаскивайте группы и хосты за маркер слева')
    await expect(footerNote).toContainText('Группы не изменяют конфигурацию роутера.')
    await expect(footerNote).toContainText(
      'Флажок мониторинга включает или отключает IP SLA-тест на роутере или выполнение команд ping.',
    )
    expect(await footerNote.locator('span').allTextContents()).toHaveLength(3)

    const firstCard = dialog.locator('.group-editor-card').first()
    await expect(firstCard.locator('.group-host-name')).toHaveText(['Ростов', 'Филиал Москва'])
    await expect(firstCard.locator('.host-id-chip')).toHaveText(['sla 101', 'sla 102'])
    await expect(firstCard.locator('.host-id-chip').first()).toHaveAttribute('title', 'IP SLA-тест')
    await dialog
      .getByRole('button', { name: 'Перетащить хост Филиал Москва' })
      .dragTo(firstCard.locator('.group-host-item[data-host-id="101"]'))
    await expect(firstCard.locator('.group-host-name')).toHaveText(['Филиал Москва', 'Ростов'])

    await dialog.getByLabel('Название группы 1').fill('Основные')
    await dialog.getByLabel('Описание группы 1').fill('Главные площадки')
    await dialog.getByRole('button', { name: 'Добавить группу' }).click()
    await expect(dialog.locator('.group-editor-card')).toHaveCount(2)
    await dialog.getByLabel('Название группы 2').fill('Резерв')
    await dialog.getByLabel('Описание группы 2').fill('Узлы филиала')
    await dialog
      .getByLabel('Группа для хоста Филиал Москва')
      .selectOption({ label: 'Резерв' })
    await expect(
      dialog.locator('.group-editor-card').nth(1).locator('.group-host-name'),
    ).toHaveText(['Филиал Москва'])
    await expect(
      dialog.locator('.group-editor-card').nth(0).locator('.group-host-name'),
    ).toHaveText(['Ростов'])

    await dialog.getByRole('button', { name: 'Добавить группу' }).click()
    await expect(dialog.locator('.group-editor-card')).toHaveCount(3)
    await dialog.getByLabel('Название группы 3').fill('Архив')
    await dialog.getByLabel('Описание группы 3').fill('Пустая группа')
    await expect(dialog.locator('.editor-group-move')).toHaveCount(0)

    const groupHandle = dialog.getByRole('button', { name: 'Перетащить группу Резерв' })
    const sourceCard = dialog.locator('.group-editor-card').nth(1)
    const targetCard = dialog.locator('.group-editor-card').nth(0)
    const sourceCardText = (await sourceCard.innerText()).replace(/\s+/g, ' ').trim()
    const groupHandleBox = await groupHandle.boundingBox()
    const sourceCardBox = await sourceCard.boundingBox()
    const targetCardBox = await targetCard.boundingBox()
    if (!groupHandleBox || !sourceCardBox || !targetCardBox) {
      throw new Error('Нет геометрии карточек групп для drag')
    }
    await page.evaluate(() => {
      const state = window as unknown as { __groupDragStartCount: number }
      state.__groupDragStartCount = 0
      document.addEventListener('dragstart', () => {
        state.__groupDragStartCount += 1
      })
    })

    const groupStartX = groupHandleBox.x + groupHandleBox.width / 2
    const groupStartY = groupHandleBox.y + groupHandleBox.height / 2
    const groupPointerX = groupStartX + 40
    const groupPointerY = targetCardBox.y + 2
    await page.mouse.move(groupStartX, groupStartY)
    await page.mouse.down()
    await page.mouse.move(groupPointerX, groupPointerY, { steps: 8 })

    const groupGhost = page.locator('.group-drag-ghost')
    await expect(groupGhost).toHaveCount(1)
    await expect(groupGhost).toBeVisible()
    expect((await groupGhost.innerText()).replace(/\s+/g, ' ').trim()).toBe(sourceCardText)
    await expect(groupGhost.locator('.group-name-input')).toHaveValue('Резерв')
    await expect(groupGhost.locator('.group-host-name')).toHaveText(['Филиал Москва'])
    await expect(groupGhost.locator('.group-editor-head')).toHaveCount(1)
    await expect(groupGhost.locator('.drag-handle .grip-dots')).toHaveCount(2)

    const groupGhostBox = await groupGhost.boundingBox()
    if (!groupGhostBox) throw new Error('Нет геометрии перетаскиваемой карточки группы')
    expect(Math.abs(groupGhostBox.x - sourceCardBox.x)).toBeLessThan(1)
    expect(Math.abs(groupGhostBox.width - sourceCardBox.width)).toBeLessThan(1)
    expect(Math.abs(groupGhostBox.height - sourceCardBox.height)).toBeLessThan(1)
    expect(
      Math.abs(groupGhostBox.y - (sourceCardBox.y + groupPointerY - groupStartY)),
    ).toBeLessThan(1.5)

    const groupLine = dialog.locator('.group-drop-line')
    await expect(groupLine).toHaveCount(1)
    await expect(groupLine).toBeVisible()
    const groupLineBox = await groupLine.boundingBox()
    if (!groupLineBox) throw new Error('Нет геометрии линии вставки группы')
    expect(Math.abs(groupLineBox.x - targetCardBox.x)).toBeLessThan(2)
    expect(Math.abs(groupLineBox.y + 7 - targetCardBox.y)).toBeLessThan(2)
    expect(groupLineBox.width).toBeGreaterThan(0)
    expect(
      await page.evaluate(() => document.body.classList.contains('host-group-drag-active')),
    ).toBe(true)
    const groupCursor = await page.evaluate(
      ([x, y]) => {
        const element = document.elementFromPoint(x, y)
        return element ? getComputedStyle(element).cursor : ''
      },
      [groupPointerX, groupPointerY],
    )
    expect(groupCursor).toBe('grabbing')
    expect(
      await page.evaluate(() => (window as unknown as { __groupDragStartCount: number }).__groupDragStartCount),
    ).toBe(0)

    await screenshot(page, 'hosts-group-card-drag')
    await page.mouse.up()
    expect(
      await dialog.locator('.group-name-input').evaluateAll((inputs) =>
        inputs.map((input) => (input as HTMLInputElement).value),
      ),
    ).toEqual(['Резерв', 'Основные', 'Архив'])
    await expect(page.locator('.group-drag-ghost')).toHaveCount(0)
    await expect(dialog.locator('.group-drop-line')).toHaveCount(0)
    await expect.poll(() => page.evaluate(() => document.body.classList.contains('host-group-drag-active'))).toBe(false)

    await dialog.getByRole('button', { name: 'Добавить группу' }).click()
    await dialog.getByLabel('Название группы 4').fill('Временная')
    await dialog.getByRole('button', { name: 'Удалить группу Временная' }).click()
    const deleteGroupConfirm = page.getByRole('dialog', {
      name: 'Удалить группу «Временная»?',
    })
    await expect(deleteGroupConfirm).toBeVisible()
    await expect(deleteGroupConfirm.locator('.group-removal-extra')).toHaveCount(0)
    await screenshot(page, 'hosts-group-delete-confirm')
    await deleteGroupConfirm.getByRole('button', { name: 'Удалить группу', exact: true }).click()
    await expect(deleteGroupConfirm).toHaveCount(0)
    await expect(dialog.locator('.group-editor-card')).toHaveCount(3)
    await screenshot(page, 'hosts-groups-editor')
    await dialog.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect.poll(() => groupSaveRequests.length).toBe(1)
    expect(groupSaveRequests[0]).toEqual({
      groups: [
        { id: null, name: 'Резерв', description: 'Узлы филиала', hosts: [102] },
        { id: 1, name: 'Основные', description: 'Главные площадки', hosts: [101] },
        { id: null, name: 'Архив', description: 'Пустая группа', hosts: [] },
      ],
      monitoring: { '101': true, '102': true },
      deleted_hosts: [],
    })

    const cards = page.locator('.host-group-card')
    await expect(cards).toHaveCount(3)
    await expect(cards.locator('h2')).toHaveText(['Резерв', 'Основные', 'Архив'])
    await expect(cards.nth(0).locator('.host-row[data-host-id="102"]')).toHaveCount(1)
    await expect(cards.nth(1).locator('.host-row[data-host-id="101"]')).toHaveCount(1)
    await expect(cards.nth(2).locator('.host-group-empty')).toBeVisible()

    await page.reload()
    await expect(page.locator('.host-group-card h2')).toHaveText(['Резерв', 'Основные', 'Архив'])
    await expect(page.locator('.host-group-card').nth(0).locator('.host-row[data-host-id="102"]')).toBeVisible()
    await expect(page.locator('.host-group-card').nth(1).locator('.host-row[data-host-id="101"]')).toBeVisible()

    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const reopened = page.getByRole('dialog', { name: 'Редактор групп' })
    await expect(reopened).toBeVisible()
    await reopened.getByLabel('Название группы 1').fill('Не применять')
    await reopened.getByRole('button', { name: 'Отмена', exact: true }).click()
    await expect(reopened).toHaveCount(0)
    await expect(page.locator('.host-group-card h2')).toHaveText(['Резерв', 'Основные', 'Архив'])
  })

  test('редактор групп: удаление хоста требует подтверждения и уходит в deleted_hosts', async ({
    page,
  }) => {
    mode = 'multi'
    await goToHosts(page)
    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Редактор групп' })

    const deleteHost = dialog.getByRole('button', { name: 'Удалить хост Филиал Москва' })
    await deleteHost.click()
    const confirm = page.getByRole('dialog', { name: 'Удалить хост «Филиал Москва»?' })
    await expect(confirm).toBeVisible()
    await expect(confirm).toContainText('будет удалён из мониторинга')
    await expect(confirm).toContainText('IP SLA-тест на роутере будет отключен.')
    await expect(confirm).not.toContainText('останется без изменений')
    await expect(confirm.locator('.group-removal-extra')).toHaveCount(0)
    await screenshot(page, 'host-delete-confirm')

    await confirm.getByRole('button', { name: 'Отмена', exact: true }).click()
    await expect(confirm).toHaveCount(0)
    await expect(dialog.locator('.group-host-name')).toHaveText(['Ростов', 'Филиал Москва'])
    expect(groupSaveRequests).toHaveLength(0)

    await deleteHost.click()
    const secondConfirm = page.getByRole('dialog', { name: 'Удалить хост «Филиал Москва»?' })
    await secondConfirm.getByRole('button', { name: 'Удалить хост', exact: true }).click()
    await expect(secondConfirm).toHaveCount(0)
    await expect(dialog.locator('.group-host-name')).toHaveText(['Ростов'])
    await expect(dialog.locator('.group-host-item[data-host-id="102"]')).toHaveCount(0)
    expect(groupSaveRequests).toHaveLength(0)

    await dialog.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect.poll(() => groupSaveRequests.length).toBe(1)
    expect(groupSaveRequests[0].groups[0].hosts).toEqual([101])
    expect(groupSaveRequests[0].deleted_hosts).toEqual([102])
    await expect(page.locator('.host-row[data-host-id="102"]')).toHaveCount(0)
    await expect(page.locator('.host-row[data-host-id="101"]')).toBeVisible()
  })

  test('редактор групп: удаление группы с хостами без переноса удаляет хосты после подтверждения', async ({
    page,
  }) => {
    mode = 'multi'
    groupsState = [
      { id: 1, name: 'Общая группа', description: '', is_default: true, hosts: [101] },
      { id: 2, name: 'Резерв', description: 'Узлы филиала', is_default: false, hosts: [102] },
    ]
    nextGroupId = 3
    await goToHosts(page)
    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Редактор групп' })
    await expect(dialog.locator('.group-editor-card')).toHaveCount(2)

    await dialog.getByRole('button', { name: 'Удалить группу Резерв' }).click()
    const confirm = page.getByRole('dialog', { name: 'Удалить группу «Резерв»?' })
    await expect(confirm).toBeVisible()
    await expect(confirm).toContainText('Вы уверены, что хотите удалить группу вместе с хостами?')
    await expect(confirm).toContainText('и все её хосты (1) будут удалены из «Табло»')
    await expect(confirm).toContainText('IP SLA-тесты на роутере будут удалены')
    const transfer = confirm.getByRole('checkbox', { name: 'Перенести хосты в другую группу' })
    await expect(transfer).not.toBeChecked()
    await expect(confirm.getByLabel('Группа для переноса')).toHaveCount(0)
    expect(groupSaveRequests).toHaveLength(0)
    await screenshot(page, 'hosts-group-delete-with-hosts')

    await confirm.getByRole('button', { name: 'Удалить группу и хосты', exact: true }).click()
    await expect(confirm).toHaveCount(0)
    await expect(dialog.locator('.group-editor-card')).toHaveCount(1)
    await expect(dialog.locator('.group-name-input')).toHaveValue('Общая группа')
    await expect(dialog.locator('.group-host-item[data-host-id="102"]')).toHaveCount(0)

    await dialog.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect.poll(() => groupSaveRequests.length).toBe(1)
    expect(groupSaveRequests[0].groups).toHaveLength(1)
    expect(groupSaveRequests[0].groups[0].hosts).toEqual([101])
    expect(groupSaveRequests[0].deleted_hosts).toEqual([102])
    await expect(page.locator('.host-group-card h2')).toHaveText(['Общая группа'])
    await expect(page.locator('.host-row[data-host-id="102"]')).toHaveCount(0)
    await expect(page.locator('.host-row[data-host-id="101"]')).toBeVisible()
  })

  test('редактор групп: удаление группы с переносом хостов в другую группу', async ({
    page,
  }) => {
    mode = 'multi'
    groupsState = [
      { id: 1, name: 'Общая группа', description: '', is_default: true, hosts: [101] },
      { id: 2, name: 'Резерв', description: 'Узлы филиала', is_default: false, hosts: [102] },
    ]
    nextGroupId = 3
    await goToHosts(page)
    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Редактор групп' })
    await dialog.getByRole('button', { name: 'Удалить группу Резерв' }).click()
    const confirm = page.getByRole('dialog', { name: 'Удалить группу «Резерв»?' })
    await confirm.getByRole('checkbox', { name: 'Перенести хосты в другую группу' }).check()
    await expect(confirm.getByText('Хосты (1) будут перенесены в выбранную группу.')).toBeVisible()
    await expect(confirm).not.toContainText('Вы уверены, что хотите удалить группу вместе с хостами?')
    await expect(confirm.getByLabel('Группа для переноса')).toHaveValue('group-draft-1')
    await screenshot(page, 'hosts-group-delete-transfer')

    await confirm.getByRole('button', { name: 'Удалить группу', exact: true }).click()
    await expect(confirm).toHaveCount(0)
    await expect(dialog.locator('.group-editor-card')).toHaveCount(1)
    await expect(dialog.locator('.group-host-item[data-host-id="102"]')).toHaveCount(1)
    await expect(dialog.locator('.group-host-item[data-host-id="101"]')).toHaveCount(1)
    await expect(
      dialog.getByRole('checkbox', { name: 'Мониторинг хоста Филиал Москва' }),
    ).toBeChecked()

    await dialog.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect.poll(() => groupSaveRequests.length).toBe(1)
    expect(groupSaveRequests[0].groups).toEqual([
      { id: 1, name: 'Общая группа', description: '', hosts: [101, 102] },
    ])
    expect(groupSaveRequests[0].deleted_hosts).toEqual([])
    await expect(page.locator('.host-group-card')).toHaveCount(1)
    await expect(page.locator('.host-row[data-host-id="101"]')).toBeVisible()
    await expect(page.locator('.host-row[data-host-id="102"]')).toBeVisible()
  })

  test('редактор групп: стрелки плавно меняют порядок групп и хостов', async ({ page }) => {
    mode = 'multi'
    await goToHosts(page)
    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Редактор групп' })
    await dialog.getByRole('button', { name: 'Добавить группу' }).click()
    await expect(dialog.locator('.group-editor-card')).toHaveCount(2)

    await page.evaluate(() => {
      const state = window as unknown as {
        __editorMoveClasses: string[]
        __editorMoveObserver?: MutationObserver
      }
      state.__editorMoveClasses = []
      state.__editorMoveObserver?.disconnect()
      const list = document.querySelector('.groups-editor-list')
      if (!list) throw new Error('Нет списка редактора групп')
      const observer = new MutationObserver((records) => {
        for (const record of records) {
          if (record.type !== 'attributes' || !(record.target instanceof HTMLElement)) continue
          for (const name of ['editor-group-move', 'editor-host-move']) {
            if (record.target.classList.contains(name)) state.__editorMoveClasses.push(name)
          }
        }
      })
      observer.observe(list, { subtree: true, attributes: true, attributeFilter: ['class'] })
      state.__editorMoveObserver = observer
    })

    await dialog.getByRole('button', { name: 'Опустить группу Общая группа', exact: true }).click()
    await expect
      .poll(() => dialog.locator('.group-name-input').evaluateAll((inputs) =>
        inputs.map((input) => (input as HTMLInputElement).value),
      ))
      .toEqual(['Новая группа', 'Общая группа'])
    await expect
      .poll(() =>
        page.evaluate(() =>
          (window as unknown as { __editorMoveClasses: string[] }).__editorMoveClasses.includes(
            'editor-group-move',
          ),
        ),
      )
      .toBe(true)
    await expect(dialog.locator('.editor-group-move')).toHaveCount(0)

    await page.evaluate(() => {
      ;(window as unknown as { __editorMoveClasses: string[] }).__editorMoveClasses.length = 0
    })
    await dialog
      .locator('.group-host-item[data-host-id="101"]')
      .getByRole('button', { name: 'Переместить хост Ростов ниже', exact: true })
      .click()
    await expect
      .poll(() =>
        dialog.locator('.group-host-item[data-host-id]').evaluateAll((items) =>
          items.map((item) => item.getAttribute('data-host-id')),
        ),
      )
      .toEqual(['102', '101'])
    await expect
      .poll(() =>
        page.evaluate(() =>
          (window as unknown as { __editorMoveClasses: string[] }).__editorMoveClasses.includes(
            'editor-host-move',
          ),
        ),
      )
      .toBe(true)
    await expect(dialog.locator('.editor-host-move')).toHaveCount(0)
  })

  test('редактор групп: при перетаскивании хоста видны линия вставки и вся строка', async ({
    page,
  }) => {
    mode = 'multi'
    await goToHosts(page)
    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Редактор групп' })
    await expect(dialog).toBeVisible()
    await expect.poll(() => dialog.evaluate((node) => getComputedStyle(node).transform)).toBe('none')

    const handle = dialog.getByRole('button', { name: 'Перетащить хост Филиал Москва' })
    const sourceRow = dialog.locator('.group-host-item[data-host-id="102"]')
    const targetRow = dialog.locator('.group-host-item[data-host-id="101"]')
    const sourceText = (await sourceRow.innerText()).replace(/\s+/g, ' ').trim()
    const sourceBox = await sourceRow.boundingBox()
    const targetBox = await targetRow.boundingBox()
    const handleBox = await handle.boundingBox()
    if (!sourceBox || !targetBox || !handleBox) throw new Error('Нет геометрии строк для drag')

    await page.evaluate(() => {
      const state = window as unknown as { __hostDragStartCount: number }
      state.__hostDragStartCount = 0
      document.addEventListener('dragstart', () => {
        state.__hostDragStartCount += 1
      })
    })

    const startX = handleBox.x + handleBox.width / 2
    const startY = handleBox.y + handleBox.height / 2
    const pointerX = startX + 80
    const pointerY = targetBox.y + 4
    await page.mouse.move(startX, startY)
    await page.mouse.down()
    await page.mouse.move(pointerX, pointerY, { steps: 8 })
    await expect(page.locator('.host-drag-ghost')).toHaveCount(1)

    const ghost = page.locator('.host-drag-ghost')
    await expect(ghost).toBeVisible()
    await expect(ghost).toContainText('Филиал Москва')
    await expect(ghost).toContainText('sla 102')
    await expect(ghost.locator('.group-host-select select')).toHaveCount(1)
    await expect(ghost.locator('.host-drag-handle .grip-dots')).toHaveCount(1)
    await expect(ghost.locator('.host-order-actions .icon-button')).toHaveCount(3)
    await expect(ghost.locator('.host-delete-button')).toHaveCount(1)
    expect((await ghost.innerText()).replace(/\s+/g, ' ').trim()).toBe(sourceText)

    const ghostBox = await ghost.boundingBox()
    if (!ghostBox) throw new Error('Нет геометрии перетаскиваемой строки')
    expect(Math.abs(ghostBox.x - sourceBox.x)).toBeLessThan(1)
    expect(Math.abs(ghostBox.width - sourceBox.width)).toBeLessThan(1)
    expect(Math.abs(ghostBox.height - sourceBox.height)).toBeLessThan(1)
    expect(Math.abs(ghostBox.y - (sourceBox.y + pointerY - startY))).toBeLessThan(1.5)

    const line = dialog.locator('.host-drop-line')
    await expect(line).toHaveCount(1)
    await expect(line).toBeVisible()
    const lineBox = await line.boundingBox()
    if (!lineBox) throw new Error('Нет геометрии линии вставки')
    expect(Math.abs(lineBox.x - targetBox.x)).toBeLessThan(1)
    expect(Math.abs(lineBox.y + 4 - targetBox.y)).toBeLessThan(2)
    expect(lineBox.width).toBeGreaterThan(0)

    await expect.poll(() => page.evaluate(() => document.body.classList.contains('host-group-drag-active'))).toBe(true)
    const cursor = await page.evaluate(
      ([x, y]) => {
        const element = document.elementFromPoint(x, y)
        return element ? getComputedStyle(element).cursor : ''
      },
      [pointerX, pointerY],
    )
    expect(cursor).toBe('grabbing')
    expect(await page.evaluate(() => (window as unknown as { __hostDragStartCount: number }).__hostDragStartCount)).toBe(0)

    await screenshot(page, 'hosts-group-drag')
    await page.mouse.up()
    await expect(dialog.locator('.group-editor-card').first().locator('.group-host-name')).toHaveText(
      ['Филиал Москва', 'Ростов'],
    )
    await expect(page.locator('.host-drag-ghost')).toHaveCount(0)
    await expect(dialog.locator('.host-drop-line')).toHaveCount(0)
    await expect.poll(() => page.evaluate(() => document.body.classList.contains('host-group-drag-active'))).toBe(false)
  })

  test('редактор групп: меняет мониторинг хоста и показывает ошибку роутера только во всплывающем уведомлении', async ({
    page,
  }) => {
    mode = 'multi'
    await goToHosts(page)
    const initiallyMonitored = page.locator('.host-row[data-host-id="102"]')
    await initiallyMonitored.locator('.expand-button[aria-expanded]').click()
    await expect(page.locator('#host-latency-102')).toBeVisible()
    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Редактор групп' })
    const moscowMonitoring = dialog.getByRole('checkbox', {
      name: 'Мониторинг хоста Филиал Москва',
    })
    const rostovMonitoring = dialog.getByRole('checkbox', {
      name: 'Мониторинг хоста Ростов',
    })
    await expect(rostovMonitoring).toBeChecked()
    await expect(moscowMonitoring).toBeChecked()
    await moscowMonitoring.uncheck()

    const sentLines = [
      'configure',
      'ip sla test 102',
      'no enable',
      'exit',
      'exit',
      'rollback',
    ]
    groupMonitoringError = {
      status: 502,
      body: {
        detail:
          'Команда «no enable» отклонена роутером. Изменения отменены командой rollback.',
        error_code: 'command_rejected',
        config_lines: sentLines,
        rollback_succeeded: true,
      },
    }
    await dialog.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect.poll(() => groupSaveRequests.length).toBe(1)
    expect(groupSaveRequests[0].monitoring).toEqual({ '101': true, '102': false })

    await expect(dialog.locator('.groups-editor-error')).toHaveCount(0)
    await expect(dialog.locator('[role="alert"]')).toHaveCount(0)
    const errorToast = page.locator('.toast-error').last()
    await expect(errorToast).toBeVisible()
    await expect(errorToast).toContainText('Изменения отменены командой rollback.')
    await expect(errorToast).toContainText('Отправленные на роутер строки конфигурации:')
    await expect(errorToast).toContainText(sentLines.join(' '))
    await expect(dialog).toBeVisible()
    await screenshot(page, 'hosts-group-monitoring-error')

    // Полный текст ошибки и конфигурации доступен только из уведомления.
    await errorToast.locator('.toast-open').click()
    const detail = page.locator('.notice-detail')
    await expect(detail).toContainText('Изменения отменены командой rollback.')
    await expect(detail).toContainText('Отправленные на роутер строки конфигурации:')
    await expect(detail.locator('.notice-detail-message')).toContainText(sentLines.join('\n'))
    await page.keyboard.press('Escape')
    await expect(detail).toHaveCount(0)
    await expect(dialog).toBeVisible()

    groupMonitoringError = null
    await dialog.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect.poll(() => groupSaveRequests.length).toBe(2)
    await expect(page.locator('.toast-info').last()).toContainText('Группы хостов сохранены.')
    const disabledRow = page.locator('.host-row[data-host-id="102"]')
    await expect(disabledRow).toHaveAttribute('data-host-status', 'disabled')
    await expect(disabledRow).toContainText('Мониторинг отключен')
    await expect(disabledRow.locator('.availability-hour')).toHaveCount(24)
    await expect(disabledRow.locator('.expand-button[aria-expanded]')).toHaveCount(0)
    await expect(disabledRow).not.toHaveClass(/is-expanded/)
    await expect(page.locator('#host-latency-102')).toHaveCount(0)
    await expect(page.locator('.hosts-summary')).toContainText('отключено: 1')
    await disabledRow.click()
    await expect(disabledRow).not.toHaveClass(/is-expanded/)
    await expect(page.locator('#host-latency-102')).toHaveCount(0)

    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const reopened = page.getByRole('dialog', { name: 'Редактор групп' })
    await expect(
      reopened.getByRole('checkbox', { name: 'Мониторинг хоста Филиал Москва' }),
    ).not.toBeChecked()
    await expect(
      reopened.getByRole('checkbox', { name: 'Мониторинг хоста Ростов' }),
    ).toBeChecked()
    await reopened
      .getByRole('checkbox', { name: 'Мониторинг хоста Филиал Москва' })
      .check()
    await reopened.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect(reopened).toHaveCount(0)
    await expect.poll(() => groupSaveRequests.length).toBe(3)
    expect(groupSaveRequests[2].monitoring).toEqual({ '101': true, '102': true })
    await expect(page.locator('.host-row[data-host-id="102"]')).toHaveAttribute(
      'data-host-status',
      'down',
    )
  })

  test('редактор групп: ошибка валидации показывается во всплывающем уведомлении', async ({
    page,
  }) => {
    mode = 'multi'
    await goToHosts(page)
    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Редактор групп' })
    await dialog.getByLabel('Название группы 1').fill('')
    await dialog.getByRole('button', { name: 'Применить', exact: true }).click()

    const toast = page.locator('.toast-error').last()
    await expect(toast).toBeVisible()
    await expect(toast).toContainText('Укажите название группы №1.')
    await expect(dialog.locator('.groups-editor-error')).toHaveCount(0)
    await expect(dialog.locator('[role="alert"]')).toHaveCount(0)
    expect(groupSaveRequests).toHaveLength(0)
  })

  test('форма добавления хоста: IP SLA, методы PING, валидация и создание', async ({ page }) => {
    await goToHosts(page)
    await expect(page.locator('.add-host-button').first()).toContainText('Добавить хост')
    await page.getByRole('button', { name: 'Добавить хост в группу Общая группа' }).click()
    const dialog = page.getByRole('dialog', { name: 'Добавить хост' })
    await expect(dialog).toBeVisible()
    await expect.poll(() => createOptionsRequests).toBe(1)

    await expect(dialog.locator('input[name="method"][value="ip_sla"]')).toBeChecked()
    await expect(dialog.locator('#host-source')).toBeVisible()
    await expect(dialog.locator('#host-interval')).toHaveCount(0)
    await expect(dialog.locator('.method-note')).toContainText('№ 103')

    await dialog.locator('.method-card').filter({ hasText: 'PING на роутере' }).click()
    await expect(dialog.locator('#host-source')).toBeVisible()
    await expect(dialog.locator('#host-interval')).toHaveValue('180')
    await expect(dialog.locator('#host-source')).toHaveValue('')
    await expect(dialog.locator('.method-note')).toContainText('Конфигурация роутера не изменяется')

    await dialog.locator('.method-card').filter({ hasText: 'PING на текущем сервере' }).click()
    await expect(dialog.locator('#host-source')).toHaveCount(0)
    await expect(dialog.locator('#host-interval')).toBeVisible()

    await dialog.getByRole('button', { name: 'Добавить хост', exact: true }).click()
    await expect(dialog.locator('.field-error')).toHaveCount(2)
    await expect(dialog.locator('#host-name-error')).toContainText('Укажите название хоста.')
    await expect(dialog.locator('#host-destination-error')).toContainText('Укажите IPv4-адрес назначения.')
    await expect(page.locator('.toast-error').last()).toContainText('Укажите название хоста.')
    expect(createRequests).toHaveLength(0)

    await dialog.locator('#host-name').fill('Сервер касс')
    await dialog.locator('#host-destination').fill('10.10.10.300')
    await dialog.locator('#host-interval').fill('60')
    await dialog.getByRole('button', { name: 'Добавить хост', exact: true }).click()
    await expect(dialog.locator('#host-destination-error')).toContainText(
      'Введите корректный IPv4-адрес',
    )
    await expect(page.locator('.toast-error').last()).toContainText('Введите корректный IPv4-адрес')
    expect(createRequests).toHaveLength(0)

    await dialog.locator('.method-card').filter({ hasText: 'IP SLA на роутере' }).click()
    await dialog.locator('#host-source').selectOption('GigabitEthernet 1/0/1')
    await dialog.locator('#host-destination').fill('10.10.10.15')
    await expect(dialog.locator('#host-name')).toHaveValue('Сервер касс')
    await screenshot(page, 'hosts-add-dialog')

    await dialog.getByRole('button', { name: 'Добавить хост', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    expect(createRequests).toEqual([
      {
        method: 'ip_sla',
        name: 'Сервер касс',
        destination: '10.10.10.15',
        interval_seconds: 30,
        source_interface: 'GigabitEthernet 1/0/1',
        group_id: 1,
      },
    ])
    await expect(page.locator('.toast-info').last()).toContainText('Хост «Сервер касс» добавлен.')
    const createdRow = page.locator('.host-row[data-host-id="1001"]')
    await expect(createdRow).toBeVisible()
    await expect(createdRow.locator('.host-name')).toHaveText('Сервер касс')
    await expect(createdRow.locator('.host-ip')).toHaveText('10.10.10.15')
    await expect(createdRow.locator('.source-pill')).toHaveText('GigabitEthernet 1/0/1')
    await expect(createdRow.locator('.host-interval')).toHaveText('30 с')
    await expect(createdRow.locator('.host-id')).toHaveText('sla 1001')
    await expect(createdRow.locator('.host-id')).toHaveAttribute('title', 'IP SLA-тест')
    await expect(createdRow.locator('.host-status-dot')).toHaveClass(/is-unknown/)

    await page.getByRole('button', { name: 'Добавить хост в группу Общая группа' }).click()
    const again = page.getByRole('dialog', { name: 'Добавить хост' })
    await expect(again).toBeVisible()
    await again.locator('.method-card').filter({ hasText: 'PING на текущем сервере' }).click()
    await again.locator('#host-name').fill('Внешний сервер')
    await again.locator('#host-destination').fill('10.10.10.25')
    await again.locator('#host-interval').fill('60')
    await again.getByRole('button', { name: 'Добавить хост', exact: true }).click()
    await expect(again).toHaveCount(0)
    expect(createRequests.at(-1)).toEqual({
      method: 'ping_server',
      name: 'Внешний сервер',
      destination: '10.10.10.25',
      interval_seconds: 60,
      group_id: 1,
    })
    const pingRow = page.locator('.host-row[data-host-id="1002"]')
    await expect(pingRow).toBeVisible()
    await expect(pingRow.locator('.source-pill')).toHaveCount(0)
    await expect(pingRow.locator('.host-interval')).toHaveText('1 мин')
    await expect(pingRow.locator('.host-id')).toHaveText('lc ping')
    await expect(pingRow.locator('.host-id')).toHaveAttribute('title', 'PING с текущего сервера')
    await expect(page.locator('.toast-info').last()).toContainText('Хост «Внешний сервер» добавлен.')

    await page.getByRole('button', { name: 'Изменить', exact: true }).click()
    const editor = page.getByRole('dialog', { name: 'Редактор групп' })
    await expect(editor.locator('.group-host-item[data-host-id="1001"] .host-id-chip')).toHaveText(
      'sla 1001',
    )
    await expect(editor.locator('.group-host-item[data-host-id="1002"] .host-id-chip')).toHaveText(
      'lc ping',
    )
    await expect(editor.locator('.group-host-item[data-host-id="1002"] .host-id-chip')).toHaveAttribute(
      'title',
      'PING с текущего сервера',
    )
    await editor.getByRole('button', { name: 'Удалить хост Внешний сервер' }).click()
    const deletePing = page.getByRole('dialog', { name: 'Удалить хост «Внешний сервер»?' })
    await expect(deletePing).toContainText('Хост «Внешний сервер» будет удалён из мониторинга.')
    await expect(deletePing).not.toContainText('IP SLA-тест на роутере')
    await deletePing.getByRole('button', { name: 'Отмена', exact: true }).click()
    await editor.getByRole('button', { name: 'Отмена', exact: true }).click()
  })

  test('редактор хоста: меняет параметры IP SLA и переключает на PING с удалением теста', async ({
    page,
  }) => {
    type EditableHost = typeof UP_HOST & { id: number }
    let editedHost: EditableHost | null = null
    const patchRequests: Array<Record<string, unknown>> = []

    await page.route('**/api/hosts/overview/**', async (route) => {
      const payload = buildPayload()
      if (editedHost) {
        const host = payload.hosts.find((item) => item.id === 101)
        if (host) {
          Object.assign(host, editedHost)
          payload.test_ids = payload.test_ids.filter((id) => id !== 101)
          if (editedHost.method === 'ip_sla') payload.test_ids.push(editedHost.id)
        }
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        headers: { 'Cache-Control': 'no-store' },
        body: JSON.stringify(payload),
      })
    })

    await page.route('**/api/hosts/101/', async (route) => {
      if (route.request().method() !== 'PATCH') {
        await route.continue()
        return
      }
      const body = route.request().postDataJSON() as Record<string, unknown>
      patchRequests.push(body)
      const method = body.method as EditableHost['method']
      const next: EditableHost = {
        ...(editedHost ?? UP_HOST),
        id: method === 'ip_sla' ? 101 : 1000001,
        method,
        name: String(body.name),
        ip: String(body.destination),
        interval_seconds: Number(body.interval_seconds),
        source: body.source_interface ? 'GE1/0/1' : '',
        source_interface_cli: body.source_interface ? String(body.source_interface) : '',
        sla_id: method === 'ip_sla' ? 101 : null,
      }
      editedHost = next
      const payload = buildPayload()
      const host = payload.hosts.find((item) => item.id === 101)
      if (host) Object.assign(host, next)
      payload.test_ids = payload.test_ids.filter((id) => id !== 101)
      if (method === 'ip_sla') payload.test_ids.push(next.id)
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ id: next.id, host: next, groups: payload.groups }),
      })
    })

    await goToHosts(page)
    await page.getByRole('button', { name: 'Редактировать хост Ростов' }).click()
    const dialog = page.getByRole('dialog', { name: 'Редактировать хост' })
    await expect(dialog).toBeVisible()
    await expect(dialog.locator('#host-name')).toHaveValue('Ростов')
    await expect(dialog.locator('#host-destination')).toHaveValue('31.47.144.196')
    await expect(dialog.locator('#host-source')).toHaveValue('GigabitEthernet 1/0/1')
    await expect(dialog.locator('.method-note')).toContainText(
      'IP SLA-тест № 101 уже настроен на роутере',
    )
    await screenshot(page, 'hosts-edit-dialog')

    await dialog.locator('#host-name').fill('Ростов обновлён')
    await dialog.locator('#host-destination').fill('31.47.144.197')
    await dialog.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    expect(patchRequests).toHaveLength(1)
    expect(patchRequests[0]).toMatchObject({
      method: 'ip_sla',
      name: 'Ростов обновлён',
      destination: '31.47.144.197',
      interval_seconds: 30,
      source_interface: 'GigabitEthernet 1/0/1',
    })
    const updatedRow = page.locator('.host-row[data-host-id="101"]')
    await expect(updatedRow.locator('.host-name')).toHaveText('Ростов обновлён')
    await expect(updatedRow.locator('.host-ip')).toHaveText('31.47.144.197')
    await expect(updatedRow.locator('.host-id')).toHaveText('sla 101')
    await expect(page.locator('.toast-info').last()).toContainText(
      'Хост «Ростов обновлён» сохранён.',
    )

    await page.getByRole('button', { name: 'Редактировать хост Ростов обновлён' }).click()
    const secondDialog = page.getByRole('dialog', { name: 'Редактировать хост' })
    await secondDialog.locator('.method-card').filter({ hasText: 'PING на текущем сервере' }).click()
    await expect(secondDialog.locator('.method-note')).toContainText(
      'После применения IP SLA-тест № 101 на роутере будет удалён.',
    )
    await expect(secondDialog.locator('#host-source')).toHaveCount(0)
    await expect(secondDialog.locator('#host-interval')).toHaveValue('180')
    await secondDialog.locator('#host-name').fill('Ростов — PING')
    await secondDialog.getByRole('button', { name: 'Применить', exact: true }).click()
    await expect(secondDialog).toHaveCount(0)
    expect(patchRequests[1]).toMatchObject({
      method: 'ping_server',
      name: 'Ростов — PING',
      destination: '31.47.144.197',
      interval_seconds: 180,
    })
    expect(patchRequests[1]).not.toHaveProperty('source_interface')
    const pingRow = page.locator('.host-row[data-host-id="1000001"]')
    await expect(pingRow.locator('.host-name')).toHaveText('Ростов — PING')
    await expect(pingRow.locator('.host-id')).toHaveText('lc ping')
    await expect(pingRow.locator('.host-id')).toHaveAttribute('title', 'PING с текущего сервера')
    await expect(pingRow.locator('.host-interval')).toHaveText('3 мин')
  })

  test('форма добавления хоста: source-ip и object-group как источники проверки', async ({
    page,
  }) => {
    await goToHosts(page)
    await page.getByRole('button', { name: 'Добавить хост в группу Общая группа' }).click()
    const dialog = page.getByRole('dialog', { name: 'Добавить хост' })

    await expect(
      dialog.locator('#host-source optgroup[label="IP-адреса (source-ip)"]'),
    ).toHaveCount(1)
    await expect(
      dialog.locator('#host-source optgroup[label="Группы объектов (object-group)"]'),
    ).toHaveCount(1)
    await expect(
      dialog.locator('#host-source option[value="source-ip object-group LAN_ADDRESSES"]'),
    ).toHaveCount(1)
    await expect(dialog.locator('.source-status')).toHaveCount(0)

    await dialog.locator('.method-card').filter({ hasText: 'PING на роутере' }).click()
    await expect(
      dialog.locator('#host-source optgroup[label="Группы объектов (object-group)"]'),
    ).toHaveCount(0)
    await expect(dialog.locator('#host-source option[value="source-ip 10.0.1.1"]')).toHaveCount(1)
    await expect(dialog.locator('#host-source-hint')).toContainText(
      'Интерфейс или IP-адрес роутера',
    )

    await dialog.locator('#host-name').fill('Маршрут через WAN')
    await dialog.locator('#host-destination').fill('10.10.10.40')
    await dialog.locator('#host-interval').fill('60')
    await dialog.locator('#host-source').selectOption('source-ip 10.0.1.1')
    await dialog.getByRole('button', { name: 'Добавить хост', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    expect(createRequests.at(-1)).toEqual({
      method: 'ping_router',
      name: 'Маршрут через WAN',
      destination: '10.10.10.40',
      interval_seconds: 60,
      source_interface: 'source-ip 10.0.1.1',
      group_id: 1,
    })
    await expect(page.locator('.host-row[data-host-id="1001"] .source-pill')).toHaveText(
      'source-ip 10.0.1.1',
    )
    await expect(page.locator('.host-row[data-host-id="1001"] .host-id')).toHaveText('rt ping')
    await expect(page.locator('.host-row[data-host-id="1001"] .host-id')).toHaveAttribute(
      'title',
      'PING с роутере',
    )

    await page.getByRole('button', { name: 'Добавить хост в группу Общая группа' }).click()
    const slaDialog = page.getByRole('dialog', { name: 'Добавить хост' })
    await expect(
      slaDialog.locator('#host-source option[value="source-ip object-group LAN_ADDRESSES"]'),
    ).toHaveCount(1)
    await slaDialog.locator('#host-source').selectOption('source-ip object-group LAN_ADDRESSES')
    await slaDialog.locator('.method-card').filter({ hasText: 'PING на роутере' }).click()
    await expect(slaDialog.locator('#host-source')).toHaveValue(
      '',
    )
    await slaDialog.locator('.method-card').filter({ hasText: 'IP SLA на роутере' }).click()
    await slaDialog.locator('#host-name').fill('Офис через object-group')
    await slaDialog.locator('#host-destination').fill('10.10.10.50')
    await slaDialog.locator('#host-source').selectOption('source-ip object-group LAN_ADDRESSES')
    await expect(slaDialog.locator('#host-source-hint')).toContainText(
      'Интерфейс, IP-адрес или группа объектов роутера',
    )
    await slaDialog.getByRole('button', { name: 'Добавить хост', exact: true }).click()
    await expect(slaDialog).toHaveCount(0)
    expect(createRequests.at(-1)).toEqual({
      method: 'ip_sla',
      name: 'Офис через object-group',
      destination: '10.10.10.50',
      interval_seconds: 30,
      source_interface: 'source-ip object-group LAN_ADDRESSES',
      group_id: 1,
    })
  })

  test('форма добавления хоста: ошибки получения интерфейсов и применения конфигурации', async ({
    page,
  }) => {
    createOptionsError =
      'Не удалось получить список интерфейсов и туннелей роутера. Проверьте SSH-доступ в настройках.'
    await goToHosts(page)
    await page.getByRole('button', { name: 'Добавить хост в группу Общая группа' }).click()
    const dialog = page.getByRole('dialog', { name: 'Добавить хост' })
    await expect(dialog.locator('.source-error')).toContainText('Проверьте SSH-доступ в настройках')
    await expect(page.locator('.toast-error').last()).toContainText('Проверьте SSH-доступ в настройках')

    createOptionsError = ''
    await dialog.getByRole('button', { name: 'Повторить', exact: true }).click()
    await expect(dialog.locator('#host-source')).toBeVisible()
    await expect(dialog.locator('.source-error')).toHaveCount(0)

    createSubmitError = {
      status: 502,
      body: {
        detail: 'Команда на роутере отклонена. Изменения отменены.',
        error_code: 'router_cli_error',
        config_lines: ['configure', 'ip sla 103', 'icmp-echo 10.10.10.15', 'rollback'],
        rollback_succeeded: true,
      },
    }
    await dialog.locator('#host-name').fill('Сервер бухгалтерии')
    await dialog.locator('#host-destination').fill('10.10.10.15')
    await dialog.locator('#host-source').selectOption('GigabitEthernet 1/0/2')
    await dialog.getByRole('button', { name: 'Добавить хост', exact: true }).click()
    await expect(dialog).toBeVisible()
    await expect(dialog.locator('.form-alert')).toContainText('Команда на роутере отклонена')
    await expect(dialog.locator('.host-form-commands')).toContainText('rollback')
    await expect(page.locator('.toast-error').last()).toContainText('Команда на роутере отклонена')
    expect(createRequests).toHaveLength(1)
    expect(createRequests[0].source_interface).toBe('GigabitEthernet 1/0/2')

    createSubmitError = null
    await dialog.getByRole('button', { name: 'Добавить хост', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.host-row[data-host-id="1001"]')).toBeVisible()
  })

  test('мобильная версия показывает карточки без горизонтальной прокрутки', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await goToHosts(page)

    await expect(page.locator('.hosts-table-wrap')).toBeHidden()
    await expect(page.locator('.hosts-legend')).toHaveCount(0)
    const card = page.locator('.host-card[data-host-id="101"]')
    await expect(card).toBeVisible()
    await expect(card).toHaveAttribute('data-host-status', 'up')
    await expect(card.getByRole('heading', { name: 'Ростов' })).toBeVisible()
    await expect(card).toContainText('31.47.144.196')
    await expect(card).toContainText('GE1/0/1')
    await expect(card).toContainText('46,8')
    await expect(card).toContainText('Доступен')
    const mobileAvailabilityHead = card.locator('.host-card-availability-head')
    await expect(mobileAvailabilityHead).toContainText('Доступность 2ч')
    await expect(mobileAvailabilityHead).toContainText('последние 2 часа')
    await expect(card.locator('.availability-hour')).toHaveCount(24)
    const mobileBarWidths = await card.locator('.availability-hour').evaluateAll((elements) =>
      elements.map((element) => element.getBoundingClientRect().width),
    )
    expect(mobileBarWidths).toHaveLength(24)
    expect(Math.max(...mobileBarWidths) - Math.min(...mobileBarWidths)).toBeLessThan(0.05)
    await expect(card.locator('.host-card-id')).toHaveText('sla 101')
    await expect(card.locator('.host-card-id')).toHaveAttribute('title', 'IP SLA-тест')
    const mobileDotSize = await card.locator('.host-status-dot').evaluate((element) => {
      const style = getComputedStyle(element)
      return { width: style.width, height: style.height }
    })
    expect(mobileDotSize).toEqual({ width: '13px', height: '13px' })
    const cardButton = card.locator('.expand-button[aria-expanded]')
    await expect(cardButton).toHaveAttribute('aria-expanded', 'false')
    expect((await cardButton.innerText()).trim()).toBe('')

    let overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(0)
    await screenshot(page, 'hosts-mobile')

    const mobilePicker = page.getByRole('group', { name: /Масштаб индикации доступности/ })
    await mobilePicker.getByRole('button', { name: /^10м:/ }).click()
    await expect(mobileAvailabilityHead).toContainText('Доступность 4ч')
    await expect(mobileAvailabilityHead).toContainText('последние 4 часа')

    const panel = page.locator('#host-latency-101')
    await card.getByRole('heading', { name: 'Ростов' }).click()
    await expect(panel).toHaveCount(0)
    await expect(cardButton).toHaveAttribute('aria-expanded', 'false')
    await cardButton.click()
    await expect(panel).toBeVisible()
    await expect(cardButton).toHaveAttribute('aria-expanded', 'true')
    await expect(panel.locator('canvas')).toBeVisible()
    await expect.poll(() => latencyRequests.at(-1)).toBe('101:1h')
    await expect(panel.locator('.latency-plot')).toHaveCSS('height', '138px')
    const panelZoomIn = panel.getByRole('button', { name: 'Приблизить график по времени' })
    const panelZoomReset = panel.getByRole('button', { name: 'Сбросить' })
    await panelZoomIn.click()
    await expect(panelZoomReset).toBeEnabled()
    await panelZoomReset.click()
    await expect(panelZoomReset).toBeDisabled()
    await expect(panel).toHaveCSS('opacity', '1')
    await expect(panel.locator('.latency-chart-wrap')).not.toHaveClass(/is-refreshing/)
    overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(0)
    await page.evaluate(() => {
      window.scrollTo(0, 0)
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    })
    await screenshot(page, 'hosts-latency-mobile')

    await cardButton.click()
    await expect(panel).toHaveCount(0)
    await expect(cardButton).toHaveAttribute('aria-expanded', 'false')
  })
})
