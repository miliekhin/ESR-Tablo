import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

const UPDATED_AT = '2026-12-29T19:41:00Z'
const BASE = 'http://127.0.0.1:8080'

function isoAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60 * 1000).toISOString()
}

function buildTunnels() {
  return [
    {
      id: 11,
      if_index: 10001,
      name: 'gre 1',
      description: 'Офис — Москва',
      custom_description: 'Офис — Москва',
      if_type: 131,
      admin_status: 'up',
      oper_status: 'up',
      speed_mbps: null,
      rx_octets: 919_000_000,
      tx_octets: 120_000_000,
      rx_bps: 245_000_000,
      tx_bps: 32_000_000,
      rx_bytes_delta: 919_000_000,
      tx_bytes_delta: 120_000_000,
      rx_utilization_percent: null,
      tx_utilization_percent: null,
      utilization_percent: null,
      rx_errors: 0,
      tx_errors: 4,
      rx_errors_delta: 0,
      tx_errors_delta: 1,
      counter_reset: false,
      first_seen_at: UPDATED_AT,
      updated_at: UPDATED_AT,
      mtu: 1476,
      tunnel_encapsulation: 'gre',
    },
    {
      id: 12,
      if_index: 10002,
      name: 'l2tp 1',
      description: 'Филиал Север',
      custom_description: '',
      if_type: 131,
      admin_status: 'up',
      oper_status: 'down',
      speed_mbps: null,
      rx_octets: null,
      tx_octets: null,
      rx_bps: null,
      tx_bps: null,
      rx_bytes_delta: null,
      tx_bytes_delta: null,
      rx_utilization_percent: null,
      tx_utilization_percent: null,
      utilization_percent: null,
      rx_errors: null,
      tx_errors: null,
      rx_errors_delta: null,
      tx_errors_delta: null,
      counter_reset: false,
      first_seen_at: UPDATED_AT,
      updated_at: UPDATED_AT,
      mtu: 1400,
      tunnel_encapsulation: 'l2tp',
    },
    {
      id: 13,
      if_index: 10003,
      name: 'gre 2',
      description: 'Резервный канал',
      custom_description: 'Резервный канал',
      if_type: 131,
      admin_status: 'up',
      oper_status: 'lower_layer_down',
      speed_mbps: null,
      rx_octets: 42_000,
      tx_octets: 21_000,
      rx_bps: null,
      tx_bps: null,
      rx_bytes_delta: null,
      tx_bytes_delta: null,
      rx_utilization_percent: null,
      tx_utilization_percent: null,
      utilization_percent: null,
      rx_errors: 2,
      tx_errors: 1,
      rx_errors_delta: 0,
      tx_errors_delta: 0,
      counter_reset: false,
      first_seen_at: UPDATED_AT,
      updated_at: UPDATED_AT,
      mtu: 1476,
      tunnel_encapsulation: 'gre',
    },
    {
      id: 14,
      if_index: 10004,
      name: 'tunnel 4',
      description: '',
      custom_description: '',
      if_type: 131,
      admin_status: 'down',
      oper_status: 'lower_layer_down',
      speed_mbps: null,
      rx_octets: 0,
      tx_octets: 0,
      rx_bps: null,
      tx_bps: null,
      rx_bytes_delta: null,
      tx_bytes_delta: null,
      rx_utilization_percent: null,
      tx_utilization_percent: null,
      utilization_percent: null,
      rx_errors: 0,
      tx_errors: 0,
      rx_errors_delta: 0,
      tx_errors_delta: 0,
      counter_reset: false,
      first_seen_at: UPDATED_AT,
      updated_at: UPDATED_AT,
      mtu: 1500,
      tunnel_encapsulation: 'direct',
    },
  ]
}

function buildOverview(tunnels = buildTunnels()) {
  return {
    router_address: '10.7.33.254',
    generated_at: UPDATED_AT,
    tunnels,
    collector: {
      status: 'ok',
      reason: null,
      last_attempt_at: UPDATED_AT,
      last_success_at: UPDATED_AT,
      interval_seconds: 30,
      stale: false,
    },
    nhrp_peers: [],
    nhrp_collector: {
      status: 'ok',
      reason: null,
      last_attempt_at: UPDATED_AT,
      last_success_at: UPDATED_AT,
      interval_seconds: 30,
      stale: false,
    },
    auto_sync_enabled: true,
    sync_interval_seconds: 300,
  }
}

function buildNhrpPeer(overrides: Record<string, unknown> = {}) {
  return {
    id: 101,
    tunnel_name: 'gre 2',
    tunnel_address: '10.255.255.13',
    nbma_address: '185.253.41.2',
    peer_type: 'dynamic',
    flags: 'LCNP',
    expire: '00:09:53',
    created: '00,06:48:51',
    available: true,
    first_seen_at: '2026-12-28T10:00:00Z',
    last_seen_at: '2026-12-29T19:40:00Z',
    custom_description: '',
    ...overrides,
  }
}

const OK_NHRP_COLLECTOR = {
  status: 'ok',
  reason: null,
  last_attempt_at: UPDATED_AT,
  last_success_at: UPDATED_AT,
  interval_seconds: 30,
  stale: false,
}

function buildTraffic(range: string) {
  const steps: Record<string, [number, number]> = {
    '1h': [60, 3600],
    '6h': [300, 21600],
    '24h': [1200, 86400],
    '7d': [7200, 604800],
  }
  const [step, span] = steps[range] ?? steps['1h']
  const end = Math.floor(Date.now() / (step * 1000)) * step * 1000
  const points = Array.from({ length: 13 }, (_, index) => ({
    t: new Date(end - (12 - index) * step * 1000).toISOString(),
    rx_bps: index < 11 ? 245_000_000 + index * 1_000_000 : null,
    tx_bps: index < 11 ? 32_000_000 + index * 250_000 : null,
  }))
  return {
    port: buildTunnels()[0],
    range,
    step_seconds: step,
    from: new Date(end - span * 1000).toISOString(),
    to: new Date(end).toISOString(),
    generated_at: UPDATED_AT,
    points,
    summary: {
      rx: { min_bps: 245_000_000, avg_bps: 250_000_000, max_bps: 255_000_000 },
      tx: { min_bps: 32_000_000, avg_bps: 33_250_000, max_bps: 34_500_000 },
      rx_total_bytes: 919_000_000,
      tx_total_bytes: 120_000_000,
      rx_errors_delta: 0,
      tx_errors_delta: 1,
      samples: 12,
      counter_resets: 0,
    },
    collector: buildOverview().collector,
  }
}

type TunnelMockOptions = {
  overview?: () => Record<string, unknown>
  overviewStatus?: () => number
  trafficStatus?: number
  onTraffic?: (url: URL) => void
  onOverview?: (method: string, url: URL) => void
}

async function mockTunnels(page: Page, options: TunnelMockOptions = {}): Promise<void> {
  await page.route('**/api/monitoring/tunnels/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/traffic/')) {
      options.onTraffic?.(url)
      if (options.trafficStatus && options.trafficStatus !== 200) {
        await route.fulfill({ status: options.trafficStatus, contentType: 'application/json', body: '{"detail":"Ошибка"}' })
        return
      }
      const range = url.searchParams.get('range') || '1h'
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(buildTraffic(range)) })
      return
    }
    const method = route.request().method()
    if (url.pathname.endsWith('/refresh/') && method !== 'POST') {
      await route.fulfill({ status: 405, contentType: 'application/json', body: '{"detail":"Метод не поддерживается"}' })
      return
    }
    options.onOverview?.(method, url)
    await route.fulfill({
      status: options.overviewStatus?.() ?? 200,
      contentType: 'application/json',
      body: JSON.stringify((options.overview ?? buildOverview)()),
    })
  })
}

test.describe('Раздел «Туннели»', () => {
  test.beforeEach(async ({ page }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await mockTunnels(page)
  })

  test('показывает туннели, тип, состояние, MTU, трафик и счётчики из SNMP', async ({ page }) => {
    await page.goto('/tunnels')
    await expect(page.getByRole('heading', { level: 1, name: 'Туннели', exact: true })).toBeVisible()
    await expect(page.getByText('Обнаружено 4 туннеля', { exact: true })).toBeVisible()
    await expect(page.getByText('Автосинхронизация: 5 мин', { exact: true })).toBeVisible()
    await expect(page.getByText('опрос SNMP каждые 30 сек', { exact: true })).toBeVisible()

    const table = page.locator('.tunnels-table')
    await expect(table.getByRole('columnheader')).toHaveText([
      'Туннель', 'Тип', 'Состояние', 'MTU', 'Трафик сейчас', 'Счётчики трафика', 'График',
    ])
    await expect(table.locator('.tunnel-row')).toHaveCount(4)
    const first = table.locator('.tunnel-row').first()
    await expect(first).toContainText('gre 1')
    await expect(first).toContainText('Офис — Москва')
    await expect(first.locator('.tunnel-type')).toHaveText('GRE')
    await expect(first.locator('.tunnel-status')).toHaveText('Активен')
    await expect(first).toContainText('1 476 Б')
    await expect(first).toContainText('245 Мбит/с')
    await expect(first).toContainText('32 Мбит/с')
    await expect(first).toContainText('919 МБ')
    await expect(first).toContainText('120 МБ')
    await expect(first).toContainText('Ошибки RX/TX: 0 / 4')

    const second = table.locator('.tunnel-row').nth(1)
    await expect(second.locator('.tunnel-type')).toHaveText('L2TP')
    await expect(second.locator('.tunnel-status')).toHaveText('Нет связи')
    await expect(second.locator('.tunnel-type')).toHaveClass(/is-l2tp/)
    const fourth = table.locator('.tunnel-row').nth(3)
    await expect(fourth.locator('.tunnel-status')).toHaveText('Отключён')

    await screenshot(page, 'tunnels-desktop')
  })

  test('раскрывает график туннеля, меняет период и обновляет снимок', async ({ page }) => {
    const trafficRequests: URL[] = []
    const overviewRequests: Array<{ method: string; url: URL }> = []
    await page.unroute('**/api/monitoring/tunnels/**')
    await mockTunnels(page, {
      onTraffic: (url) => trafficRequests.push(url),
      onOverview: (method, url) => overviewRequests.push({ method, url }),
    })
    await page.goto('/tunnels')
    await expect(page.getByText('Обнаружено 4 туннеля', { exact: true })).toBeVisible()
    expect(overviewRequests).toHaveLength(1)
    expect(overviewRequests[0].method).toBe('GET')
    expect(overviewRequests[0].url.pathname).toBe('/api/monitoring/tunnels/')

    const row = page.locator('.tunnels-table .tunnel-row').first()
    const toggle = row.locator('button.tunnel-expand')
    await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const panel = page.locator('.tunnels-table .tunnel-traffic-row .traffic-panel')
    await expect(panel).toBeVisible()
    await expect(panel.getByRole('heading', { name: 'Скорость туннеля', exact: true })).toBeVisible()
    await expect(panel.getByRole('button', { name: '1 час', exact: true })).toHaveAttribute('aria-pressed', 'true')
    await expect(panel.locator('canvas')).toBeVisible()
    await expect(panel).toContainText('250 Мбит/с')
    await expect.poll(() => trafficRequests.length).toBe(1)
    expect(trafficRequests[0].pathname).toBe('/api/monitoring/tunnels/11/traffic/')
    expect(trafficRequests[0].searchParams.get('range')).toBe('1h')

    await panel.getByRole('button', { name: '24 часа', exact: true }).click()
    await expect(panel.getByRole('button', { name: '24 часа', exact: true })).toHaveAttribute('aria-pressed', 'true')
    await expect.poll(() => trafficRequests.length).toBe(2)
    expect(trafficRequests[1].searchParams.get('range')).toBe('24h')
    await screenshot(page, 'tunnels-expanded')

    const before = overviewRequests.length
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect.poll(() => overviewRequests.length).toBeGreaterThan(before)
    const refreshRequest = overviewRequests[overviewRequests.length - 1]
    expect(refreshRequest.method).toBe('POST')
    expect(refreshRequest.url.pathname).toBe('/api/monitoring/tunnels/refresh/')
    await expect(panel).toBeVisible()
    await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  })

  test('показывает состояния без SNMP-доступа, ошибку и устаревшие данные', async ({ page }) => {
    await page.unroute('**/api/monitoring/tunnels/**')
    let mode: 'snmp' | 'error' | 'stale' | 'empty' = 'snmp'
    await mockTunnels(page, {
      overview: () => {
        const base = buildOverview(mode === 'empty' ? [] : buildTunnels())
        if (mode === 'snmp') {
          return { ...base, router_address: '10.7.33.254', tunnels: [], collector: { ...base.collector, status: 'not_configured', reason: 'snmp_not_configured', stale: true } }
        }
        if (mode === 'error') {
          return { ...base, collector: { ...base.collector, status: 'error', reason: 'timeout', stale: true } }
        }
        if (mode === 'stale') {
          return { ...base, collector: { ...base.collector, status: 'ok', stale: true } }
        }
        return base
      },
    })
    await page.goto('/tunnels')
    await expect(page.getByRole('heading', { name: 'SNMP не настроен', exact: true })).toBeVisible()
    await expect(page.getByText('Укажите логин и пароль SNMP-сервера в настройках роутера.', { exact: true }).first()).toBeVisible()
    await expect(page.getByRole('link', { name: 'Перейти в настройки' })).toBeVisible()

    mode = 'error'
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect(page.locator('.tunnels-summary .summary-title')).toHaveText('Не удалось получить данные о туннелях')
    await expect(page.locator('.tunnels-summary')).toContainText('Роутер не ответил на SNMP-запрос вовремя.')

    mode = 'stale'
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect(page.locator('.tunnels-summary .summary-title')).toHaveText('Данные о туннелях устарели')
    await expect(page.locator('.tunnels-summary')).toContainText('Последний успешный SNMP-опрос')
    await expect(page.locator('.tunnels-banner')).toHaveCount(0)

    mode = 'empty'
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect(page.getByRole('heading', { name: 'Туннели не обнаружены', exact: true })).toBeVisible()
    await expect(page.getByText('Обнаружено 4 туннеля', { exact: true })).toHaveCount(0)
  })

  test('мобильная версия показывает карточки и график без горизонтальной прокрутки', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto('/tunnels')
    await expect(page.locator('.tunnels-table-wrap')).toBeHidden()
    const cards = page.locator('.tunnels-mobile-list .tunnel-mobile-card')
    await expect(cards).toHaveCount(4)
    await expect(page.locator('.tunnels-mobile-list')).toContainText('gre 1')
    await expect(page.locator('.tunnels-mobile-list')).toContainText('L2TP')
    await expect(cards.first()).toContainText('1 476 Б')
    await expect(page.getByText('Автосинхронизация: 5 мин', { exact: true })).toBeVisible()
    await cards.first().getByRole('button', { name: 'Показать график скорости туннеля gre 1' }).click()
    await expect(cards.first().locator('.traffic-panel')).toBeVisible()
    await expect(cards.first().locator('canvas')).toBeVisible()
    await screenshot(page, 'tunnels-mobile')
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(1)
  })

  test('NHRP: показывает пиров выбранного туннеля под графиком, раскрывает флаги и не смешивает туннели', async ({ page }) => {
    const available = buildNhrpPeer({ id: 101, custom_description: 'Офис Казань', flags: 'ELCNP' })
    const unavailable = buildNhrpPeer({
      id: 102,
      tunnel_address: '10.255.255.14',
      nbma_address: '185.253.41.115',
      available: false,
      flags: 'RUGQIX',
      expire: '00:00:21',
      custom_description: 'Старый филиал',
      last_seen_at: '2026-12-29T17:15:00Z',
    })
    const otherTunnel = buildNhrpPeer({
      id: 103,
      tunnel_name: 'gre 1',
      tunnel_address: '10.255.255.10',
      nbma_address: '185.253.41.10',
    })
    await page.unroute('**/api/monitoring/tunnels/**')
    await mockTunnels(page, {
      overview: () => ({
        ...buildOverview(),
        nhrp_collector: OK_NHRP_COLLECTOR,
        nhrp_peers: [unavailable, available, otherTunnel],
      }),
    })
    await page.goto('/tunnels')

    await expect(page.locator('.nhrp-panel')).toHaveCount(0)
    const tunnel = page.locator('.tunnels-table .tunnel-row').filter({ hasText: 'gre 2' }).first()
    await tunnel.locator('button.tunnel-expand').click()
    const rowPanel = page.locator('.tunnels-table .tunnel-traffic-row .nhrp-panel')
    await expect(rowPanel).toBeVisible()
    await expect(rowPanel.getByRole('heading', { name: 'NHRP peers', exact: true })).toBeVisible()
    await expect(page.getByText('Динамические пиры NHRP, известные «Табло» по данным SSH.')).toHaveCount(0)
    await expect(page.locator('.nhrp-count')).toHaveText('Доступно: 1 из 2')
    const table = rowPanel.locator('.nhrp-table')
    await expect(table.getByRole('columnheader')).toHaveText([
      'Туннельный адрес', 'NBMA-адрес', 'Истекает', 'Тип', 'Флаги', 'Описание', 'Статус',
    ])
    await expect(table.locator('.nhrp-row')).toHaveCount(2)
    await expect(rowPanel.locator('.nhrp-tunnel-name')).toHaveCount(0)

    const first = table.locator('.nhrp-row').nth(0)
    await expect(first).toContainText('10.255.255.13')
    await expect(first).toContainText('185.253.41.2')
    await expect(first).toContainText('00:09:53')
    await expect(first).toContainText('dynamic')
    await expect(first).toContainText('Офис Казань')
    await expect(first.locator('.nhrp-status')).toHaveText('Доступен')
    await expect(first.locator('.nhrp-type-badge')).toHaveText('dynamic')
    await expect(first.locator('.nhrp-flags-cell')).toHaveText('ELCNP')

    const second = table.locator('.nhrp-row').nth(1)
    await expect(second).toContainText('10.255.255.14')
    await expect(second).toContainText('185.253.41.115')
    await expect(second).toContainText('Старый филиал')
    await expect(second.locator('.nhrp-status')).toHaveText('Недоступен')
    await expect(second).toContainText('Последний раз доступен:')
    await expect(second).toHaveClass(/is-unavailable/)
    await expect(page.locator('.nhrp-count')).toContainText('Доступно: 1 из 2')
    await expect(page.locator('.nhrp-notice')).toHaveCount(0)
    await expect(page.locator('.nhrp-description-value.is-empty')).toHaveCount(0)

    await first.locator('.nhrp-flags').hover()
    const tooltip = page.locator('#nhrp-flag-tooltip')
    await expect(tooltip).toBeVisible()
    await expect(tooltip).toContainText('Флаги NHRP: E, L, C, N, P')
    await expect(tooltip).not.toContainText(/[—–]/)
    await expect(tooltip).toContainText('unique - уникальный адрес')
    await expect(tooltip).toContainText('lower-up - нижний уровень активен')
    await expect(tooltip).toContainText('connected - соединение установлено')
    await expect(tooltip).toContainText('nat - применяется NAT')
    await expect(tooltip).toContainText('protected - защищённая запись')
    await page.mouse.move(10, 10)
    await expect(tooltip).toHaveCount(0)

    await second.locator('.nhrp-flags').focus()
    await expect(tooltip).toBeVisible()
    await expect(tooltip).toContainText('Флаги NHRP: R, U, G, Q, I, X')
    await expect(tooltip).not.toContainText(/[—–]/)
    await expect(tooltip).toContainText('nhs - адрес next hop server')
    await expect(tooltip).toContainText('used - запись используется')
    await expect(tooltip).toContainText('group - групповой адрес')
    await expect(tooltip).toContainText('qos - применяется QoS')
    await expect(tooltip).toContainText('Redirect-ignored - редирект игнорируется')
    await expect(tooltip).toContainText('undefined - неопределённый тип')
    await page.keyboard.press('Escape')
    await expect(tooltip).toHaveCount(0)

    await screenshot(page, 'tunnels-nhrp')

    await page.locator('.tunnels-table .tunnel-row').filter({ hasText: 'gre 1' }).first()
      .locator('button.tunnel-expand').click()
    const otherPanel = page.locator('.tunnels-table .tunnel-traffic-row .nhrp-panel')
    await expect(otherPanel.locator('.nhrp-row')).toHaveCount(1)
    await expect(otherPanel).toContainText('10.255.255.10')
    await expect(otherPanel).not.toContainText('10.255.255.13')
    await expect(otherPanel.locator('.nhrp-count')).toHaveText('Доступно: 1 из 1')
  })

  test('NHRP: редактирует описание пира в ячейке и показывает ошибку сервера', async ({ page }) => {
    const peer = buildNhrpPeer({ id: 201 })
    const patchBodies: unknown[] = []
    let failFirst = true
    await page.unroute('**/api/monitoring/tunnels/**')
    await mockTunnels(page, {
      overview: () => ({ ...buildOverview(), nhrp_collector: OK_NHRP_COLLECTOR, nhrp_peers: [peer] }),
    })
    await page.route('**/api/monitoring/nhrp/peers/*/', async (route) => {
      const request = route.request()
      if (request.method() !== 'PATCH') {
        await route.fallback()
        return
      }
      patchBodies.push(request.postDataJSON())
      if (failFirst) {
        failFirst = false
        await route.fulfill({
          status: 400,
          contentType: 'application/json',
          body: JSON.stringify({ custom_description: ['Сервер отклонил описание.'] }),
        })
        return
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ peer: { id: peer.id, custom_description: 'Новый офис' } }),
      })
    })
    await page.goto('/tunnels')
    await page.locator('.tunnels-table .tunnel-row').filter({ hasText: 'gre 2' }).first()
      .locator('button.tunnel-expand').click()
    const row = page.locator('.tunnels-table .tunnel-traffic-row .nhrp-panel .nhrp-row').first()
    await expect(row.locator('.nhrp-description-edit')).toContainText('Добавить описание')
    const descriptionTrigger = row.locator('.nhrp-description-edit')
    const emptyTextColor = await descriptionTrigger.locator('.nhrp-description-value')
      .evaluate((element) => getComputedStyle(element).color)
    const emptyIconColor = await descriptionTrigger.locator('svg')
      .evaluate((element) => getComputedStyle(element).color)
    expect(emptyIconColor).toBe(emptyTextColor)

    await row.locator('.nhrp-description-edit').click()
    const input = row.locator('.nhrp-description-input')
    await expect(input).toBeVisible()
    await expect(input).toBeFocused()
    await input.fill('Новый офис')
    await input.press('Enter')

    await expect(row.locator('.nhrp-description-error')).toHaveText('Сервер отклонил описание.')
    await expect(row.locator('.nhrp-description-input')).toHaveValue('Новый офис')
    await expect(page.locator('.toast-error').last()).toContainText('Сервер отклонил описание.')
    expect(patchBodies).toHaveLength(1)
    expect(patchBodies[0]).toEqual({ custom_description: 'Новый офис' })

    await input.press('Escape')
    await expect(row.locator('.nhrp-description-input')).toHaveCount(0)
    await expect(row.locator('.nhrp-description-edit')).toContainText('Добавить описание')

    await row.locator('.nhrp-description-edit').click()
    await row.locator('.nhrp-description-input').fill('Новый офис')
    await row.locator('.nhrp-description-action.is-save').click()

    await expect(row.locator('.nhrp-description-edit')).toContainText('Новый офис')
    await expect(row.locator('.nhrp-description-input')).toHaveCount(0)
    await expect(row.locator('.nhrp-description-value')).toHaveText('Новый офис')
    await expect(page.locator('.toast-info').last()).toContainText('Описание NHRP peers 10.255.255.13 сохранено.')
    expect(patchBodies).toHaveLength(2)
    expect(patchBodies[1]).toEqual({ custom_description: 'Новый офис' })
  })

  test('NHRP: сбрасывает только недоступных пиров выбранного туннеля через подтверждение и показывает ошибку API', async ({ page }) => {
    let peers = [
      buildNhrpPeer({ id: 301 }),
      buildNhrpPeer({ id: 302, tunnel_address: '10.255.255.14', available: false }),
      buildNhrpPeer({ id: 303, tunnel_address: '10.255.255.15', available: false }),
      buildNhrpPeer({ id: 304, tunnel_name: 'gre 1', tunnel_address: '10.255.255.10' }),
      buildNhrpPeer({ id: 305, tunnel_name: 'gre 1', tunnel_address: '10.255.255.11', available: false }),
    ]
    const resetBodies: unknown[] = []
    let failReset = true
    await page.unroute('**/api/monitoring/tunnels/**')
    await mockTunnels(page, {
      overview: () => ({ ...buildOverview(), nhrp_collector: OK_NHRP_COLLECTOR, nhrp_peers: peers }),
    })
    await page.route('**/api/monitoring/nhrp/peers/reset/', async (route) => {
      if (route.request().method() !== 'POST') {
        await route.fallback()
        return
      }
      const body = route.request().postDataJSON() as { tunnel_name?: string }
      resetBodies.push(body)
      if (failReset) {
        failReset = false
        await route.fulfill({
          status: 500,
          contentType: 'application/json',
          body: JSON.stringify({ detail: 'Сервис временно недоступен.' }),
        })
        return
      }
      const tunnelName = String(body.tunnel_name ?? '').toLowerCase()
      const affected = peers.filter((peer) => peer.tunnel_name.toLowerCase() === tunnelName)
      const deleted = affected.filter((peer) => !peer.available).length
      peers = peers.filter((peer) => peer.tunnel_name.toLowerCase() !== tunnelName || peer.available)
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ deleted }),
      })
    })
    await page.goto('/tunnels')

    await page.locator('.tunnels-table .tunnel-row').filter({ hasText: 'gre 2' }).first()
      .locator('button.tunnel-expand').click()
    let panel = page.locator('.tunnels-table .tunnel-traffic-row .nhrp-panel')
    await expect(panel).toBeVisible()
    await expect(panel.locator('.nhrp-row')).toHaveCount(3)
    const resetButton = panel.locator('.nhrp-reset-button')
    await expect(resetButton).toBeEnabled()
    await resetButton.click()
    let dialog = page.getByRole('dialog')
    await expect(dialog).toContainText('Сбросить данные peers?')
    await expect(dialog).toContainText('туннеля «gre 2»')
    await expect(dialog).toContainText('недоступные пиры туннеля «gre 2»: 2')
    await dialog.getByRole('button', { name: 'Отмена', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    expect(resetBodies).toEqual([])

    await resetButton.click()
    dialog = page.getByRole('dialog')
    await dialog.getByRole('button', { name: 'Удалить недоступные', exact: true }).click()
    await expect(dialog.locator('.nhrp-reset-error')).toContainText('Сервис временно недоступен.')
    await expect(page.locator('.toast-error').last()).toContainText('Сервис временно недоступен.')
    expect(resetBodies).toEqual([{ tunnel_name: 'gre 2' }])
    await expect(panel.locator('.nhrp-row')).toHaveCount(3)

    await dialog.getByRole('button', { name: 'Удалить недоступные', exact: true }).click()
    await expect(dialog).toHaveCount(0)
    await expect(panel.locator('.nhrp-row')).toHaveCount(1)
    await expect(panel.locator('.nhrp-count')).toHaveText('Доступно: 1 из 1')
    await expect(panel.locator('.nhrp-reset-button')).toBeDisabled()
    await expect(page.locator('.toast-info').last()).toContainText('Удалено: 2.')
    expect(resetBodies).toEqual([{ tunnel_name: 'gre 2' }, { tunnel_name: 'gre 2' }])

    await page.locator('.tunnels-table .tunnel-row').filter({ hasText: 'gre 1' }).first()
      .locator('button.tunnel-expand').click()
    panel = page.locator('.tunnels-table .tunnel-traffic-row .nhrp-panel')
    await expect(panel.locator('.nhrp-row')).toHaveCount(2)
    await expect(panel.locator('.nhrp-count')).toHaveText('Доступно: 1 из 2')
    await expect(panel.locator('.nhrp-reset-button')).toBeEnabled()
  })

  test('NHRP: показывает пустые состояния SSH, ошибки, ожидания и устаревших данных', async ({ page }) => {
    let mode: 'ssh' | 'error' | 'unknown' | 'empty' | 'stale' = 'ssh'
    await page.unroute('**/api/monitoring/tunnels/**')
    await mockTunnels(page, {
      overview: () => {
        const base = { ...buildOverview(), nhrp_collector: { ...OK_NHRP_COLLECTOR } }
        if (mode === 'ssh') {
          return {
            ...base,
            nhrp_peers: [],
            nhrp_collector: { ...base.nhrp_collector, status: 'not_configured', reason: 'ssh_not_configured', stale: true, last_success_at: null },
          }
        }
        if (mode === 'error') {
          return {
            ...base,
            nhrp_peers: [],
            nhrp_collector: { ...base.nhrp_collector, status: 'error', reason: 'ssh_timeout', stale: true },
          }
        }
        if (mode === 'unknown') {
          return {
            ...base,
            nhrp_peers: [],
            nhrp_collector: { ...base.nhrp_collector, status: 'unknown', reason: null, stale: true, last_success_at: null },
          }
        }
        if (mode === 'stale') {
          return {
            ...base,
            nhrp_peers: [buildNhrpPeer({ id: 401, tunnel_name: 'gre 1' })],
            nhrp_collector: { ...base.nhrp_collector, stale: true },
          }
        }
        return base
      },
    })
    await page.goto('/tunnels')
    await page.locator('.tunnels-table .tunnel-row').filter({ hasText: 'gre 1' }).first()
      .locator('button.tunnel-expand').click()
    const panel = page.locator('.tunnels-table .tunnel-traffic-row .nhrp-panel')
    await expect(panel).toBeVisible()

    const empty = panel.locator('.nhrp-empty')
    await expect(empty.getByRole('heading', { name: 'SSH-доступ не настроен' })).toBeVisible()
    await expect(empty.getByRole('link', { name: 'Перейти в настройки' })).toBeVisible()

    mode = 'error'
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect(empty.getByRole('heading', { name: 'Не удалось получить таблицу NHRP' })).toBeVisible()
    await expect(empty).toContainText('Роутер не ответил на SSH-запрос вовремя.')

    mode = 'unknown'
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect(empty.getByRole('heading', { name: 'Данные NHRP peers ещё не собраны' })).toBeVisible()

    mode = 'empty'
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect(empty.getByRole('heading', { name: 'NHRP peers не обнаружены' })).toBeVisible()

    mode = 'stale'
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect(panel.locator('.nhrp-notice')).toContainText('Данные NHRP peers устарели.')
    await expect(panel.locator('.nhrp-row')).toHaveCount(1)
  })

  test('NHRP: мобильная версия показывает карточки без горизонтальной прокрутки', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    const available = buildNhrpPeer({ id: 501, custom_description: 'Офис Казань' })
    const unavailable = buildNhrpPeer({
      id: 502,
      tunnel_name: 'gre 2',
      tunnel_address: '10.255.255.14',
      available: false,
      last_seen_at: '2026-12-29T17:15:00Z',
    })
    await page.unroute('**/api/monitoring/tunnels/**')
    await mockTunnels(page, {
      overview: () => ({
        ...buildOverview(),
        nhrp_collector: OK_NHRP_COLLECTOR,
        nhrp_peers: [available, unavailable],
      }),
    })
    await page.goto('/tunnels')

    await expect(page.locator('.nhrp-table-wrap')).toHaveCount(0)
    const tunnelCard = page.locator('.tunnel-mobile-card').filter({ hasText: 'gre 2' }).first()
    await tunnelCard.locator('button.tunnel-expand').click()
    const panel = tunnelCard.locator('.nhrp-panel')
    await expect(panel).toBeVisible()
    await expect(panel.locator('.nhrp-tunnel-name')).toHaveCount(0)
    const cards = panel.locator('.nhrp-mobile-list .nhrp-card')
    await expect(cards).toHaveCount(2)
    await expect(cards.nth(0)).toContainText('10.255.255.13')
    await expect(cards.nth(0)).toContainText('Офис Казань')
    await expect(cards.nth(1)).toContainText('10.255.255.14')
    await expect(cards.nth(1)).toContainText('Недоступен')
    await expect(cards.nth(1)).toContainText('Последний раз доступен:')
    await expect(panel.locator('.nhrp-count')).toHaveText('Доступно: 1 из 2')
    await screenshot(page, 'tunnels-nhrp-mobile')
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(1)
  })
})
