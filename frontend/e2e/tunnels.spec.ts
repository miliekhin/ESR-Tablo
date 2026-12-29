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
      name: 'tunnel 1',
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
      name: 'tunnel 2',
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
    auto_sync_enabled: true,
    sync_interval_seconds: 300,
  }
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
    await expect(first).toContainText('tunnel 1')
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
    let requests = 0
    await page.unroute('**/api/monitoring/tunnels/**')
    await mockTunnels(page, { onTraffic: (url) => trafficRequests.push(url) })
    await page.route('**/api/monitoring/tunnels/', async (route) => {
      requests += 1
      await route.fallback()
    })
    await page.goto('/tunnels')
    await expect(page.getByText('Обнаружено 4 туннеля', { exact: true })).toBeVisible()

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

    const before = requests
    await page.getByRole('button', { name: 'Обновить данные о туннелях' }).click()
    await expect.poll(() => requests).toBeGreaterThan(before)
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
    await expect(page.locator('.tunnels-banner')).toContainText('Данные о туннелях устарели')
    await expect(page.getByText('Данные о туннелях устарели', { exact: true }).first()).toBeVisible()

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
    await expect(page.locator('.tunnels-mobile-list')).toContainText('tunnel 1')
    await expect(page.locator('.tunnels-mobile-list')).toContainText('L2TP')
    await expect(cards.first()).toContainText('1 476 Б')
    await expect(page.getByText('Автосинхронизация: 5 мин', { exact: true })).toBeVisible()
    await cards.first().getByRole('button', { name: 'Показать график скорости туннеля tunnel 1' }).click()
    await expect(cards.first().locator('.traffic-panel')).toBeVisible()
    await expect(cards.first().locator('canvas')).toBeVisible()
    await screenshot(page, 'tunnels-mobile')
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(1)
  })
})
