import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

type MetricsRange = '1h' | '6h' | '24h' | '7d'
type PortsMode = 'ok' | 'stale' | 'error' | 'not-configured' | 'empty'

const RANGE_SECONDS: Record<MetricsRange, number> = {
  '1h': 3600,
  '6h': 21600,
  '24h': 86400,
  '7d': 604800,
}

const MAIN_VALUES: Record<MetricsRange, { cpu: number; ram: number; temperature: number }> = {
  '1h': { cpu: 34.6, ram: 52.8, temperature: 39.2 },
  '6h': { cpu: 41.3, ram: 55.1, temperature: 41.2 },
  '24h': { cpu: 57.2, ram: 61.4, temperature: 42.8 },
  '7d': { cpu: 28.7, ram: 49.5, temperature: 37.4 },
}

let portsMode: PortsMode = 'ok'
let allPortsWithoutLink = false
let tick = 0
let metricsRequests = 0
let trafficRequests: Array<{ portId: number; range: string }> = []
let portNames: Record<number, string> = {}
let portDescriptions: Record<number, string> = {}
let descriptionRequests: Array<{ portId: number; body: Record<string, unknown> }> = []
let failDescriptionPatch = false

function iso(ms: number): string {
  return new Date(ms).toISOString()
}

function buildPorts(updatedAt: string) {
  const seenAt = iso(Date.now() - 24 * 60 * 60 * 1000)
  const rxMbps = 245 + tick
  const txMbps = 32 + tick * 0.25
  const ports = [
    {
      id: 1,
      if_index: 1,
      name: portNames[1] ?? 'GE1/0/1',
      description: 'Магистраль к ядру',
      custom_description: portDescriptions[1] ?? '',
      if_type: 6,
      admin_status: 'up',
      oper_status: 'up',
      speed_mbps: 1000,
      rx_bps: rxMbps * 1_000_000,
      tx_bps: txMbps * 1_000_000,
      rx_bytes_delta: Math.round(rxMbps * 1_000_000 * 3.75) + tick * 3_750_000,
      tx_bytes_delta: Math.round(txMbps * 1_000_000 * 3.75) + tick * 937_500,
      rx_utilization_percent: rxMbps / 10,
      tx_utilization_percent: txMbps / 10,
      utilization_percent: rxMbps / 10,
      rx_errors: 0,
      tx_errors: 4,
      rx_errors_delta: 0,
      tx_errors_delta: 1,
      counter_reset: false,
      first_seen_at: seenAt,
      updated_at: updatedAt,
    },
    {
      id: 2,
      if_index: 2,
      name: portNames[2] ?? 'GE1/0/2',
      description: 'Доступ к офису',
      custom_description: portDescriptions[2] ?? '',
      if_type: 6,
      admin_status: 'up',
      oper_status: 'down',
      speed_mbps: 100,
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
      first_seen_at: seenAt,
      updated_at: updatedAt,
    },
    {
      id: 3,
      if_index: 3,
      name: portNames[3] ?? 'GE1/0/3',
      description: 'Камера наблюдения',
      custom_description: portDescriptions[3] ?? '',
      if_type: 6,
      admin_status: 'down',
      oper_status: 'lower_layer_down',
      speed_mbps: null,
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
      first_seen_at: seenAt,
      updated_at: updatedAt,
    },
    {
      id: 4,
      if_index: 4,
      name: portNames[4] ?? 'GE1/0/4',
      description: 'Резервный линк',
      custom_description: portDescriptions[4] ?? '',
      if_type: 6,
      admin_status: 'up',
      oper_status: 'up',
      speed_mbps: 10000,
      rx_bps: 6_500_000_000,
      tx_bps: 1_200_000_000,
      rx_bytes_delta: 24_375_000_000,
      tx_bytes_delta: 4_500_000_000,
      rx_utilization_percent: 65,
      tx_utilization_percent: 12,
      utilization_percent: 65,
      rx_errors: 155,
      tx_errors: 0,
      rx_errors_delta: 2,
      tx_errors_delta: 0,
      counter_reset: false,
      first_seen_at: seenAt,
      updated_at: updatedAt,
    },
  ]
  if (!allPortsWithoutLink) return ports
  return ports.map((port) => ({
    ...port,
    admin_status: 'up',
    oper_status: 'down',
    speed_mbps: null,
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
  }))
}

function portsCollector(hasPorts: boolean, lastUpdated: string | null) {
  if (portsMode === 'not-configured') {
    return {
      status: 'not_configured',
      reason: 'snmp_not_configured',
      last_attempt_at: iso(Date.now()),
      last_success_at: null,
      interval_seconds: 30,
      stale: true,
    }
  }
  if (portsMode === 'empty') {
    return {
      status: 'unknown',
      reason: null,
      last_attempt_at: null,
      last_success_at: null,
      interval_seconds: 30,
      stale: true,
    }
  }
  if (portsMode === 'error') {
    return {
      status: 'error',
      reason: 'timeout',
      last_attempt_at: iso(Date.now()),
      last_success_at: null,
      interval_seconds: 30,
      stale: true,
    }
  }
  return {
    status: 'ok',
    reason: null,
    last_attempt_at: iso(Date.now()),
    last_success_at: lastUpdated,
    interval_seconds: 30,
    stale: portsMode === 'stale' || !hasPorts,
  }
}

function buildMetrics(rawRange: string) {
  const range = rawRange in RANGE_SECONDS ? (rawRange as MetricsRange) : '1h'
  const seconds = RANGE_SECONDS[range]
  const step = seconds / 4
  const stepMs = step * 1000
  const endMs = Math.floor(Date.now() / stepMs) * stepMs
  const startMs = endMs - seconds * 1000
  const value = MAIN_VALUES[range]
  const points = [0, 1, 2, 3].map((index) => ({
    t: iso(startMs + index * stepMs),
    cpu: value.cpu - 4 + index * 1.3,
    ram: value.ram - 3 + index,
    cpu_temperature: value.temperature - 2 + index * 0.6,
  }))
  const last = points[points.length - 1]
  const hasPorts = portsMode === 'ok' || portsMode === 'stale'
  const lastSuccess = hasPorts ? last.t : null
  return {
    range,
    step_seconds: step,
    from: iso(startMs),
    to: iso(endMs),
    generated_at: iso(Date.now()),
    router_address: '192.168.10.20',
    points,
    latest: {
      t: last.t,
      cpu: last.cpu,
      ram: last.ram,
      cpu_temperature: last.cpu_temperature,
      ram_used_kb: Math.round((last.ram / 100) * 4194304),
      ram_total_kb: 4194304,
      fans: [
        { index: 1, status: 'normal', status_code: 1 },
        { index: 2, status: 'normal', status_code: 1 },
      ],
    },
    collector: {
      status: 'ok',
      reason: null,
      last_attempt_at: iso(Date.now()),
      last_success_at: last.t,
      interval_seconds: 30,
      stale: false,
    },
    ports: hasPorts ? buildPorts(last.t) : [],
    ports_collector: portsCollector(hasPorts, lastSuccess),
  }
}

function buildTraffic(portId: number, rawRange: string) {
  const range = rawRange in RANGE_SECONDS ? (rawRange as MetricsRange) : '1h'
  const seconds = RANGE_SECONDS[range]
  const step = seconds / 8
  const stepMs = step * 1000
  const endMs = Math.floor(Date.now() / stepMs) * stepMs
  const startMs = endMs - seconds * 1000
  const now = iso(endMs)
  const port = buildPorts(now).find((item) => item.id === portId) ?? buildPorts(now)[0]
  const avgRx = {
    '1h': 212_000_000,
    '6h': 480_000_000,
    '24h': 1_500_000_000,
    '7d': 800_000_000,
  }[range]
  const avgTx = {
    '1h': 27_500_000,
    '6h': 64_000_000,
    '24h': 90_000_000,
    '7d': 70_000_000,
  }[range]
  const points = Array.from({ length: 9 }, (_, index) => {
    if (index === 4) return { t: iso(startMs + index * stepMs), rx_bps: null, tx_bps: null }
    return {
      t: iso(startMs + index * stepMs),
      rx_bps: Math.round(avgRx + tick * 100_000_000 + Math.sin(index / 2) * avgRx * 0.15),
      tx_bps: Math.round(avgTx + tick * 7_000_000 + Math.cos(index / 2) * avgTx * 0.12),
    }
  })
  return {
    port,
    range,
    step_seconds: step,
    from: iso(startMs),
    to: iso(endMs),
    generated_at: iso(Date.now()),
    points,
    summary: {
      rx: {
        min_bps: Math.round(avgRx * 0.7),
        avg_bps: avgRx + tick * 100_000_000,
        max_bps: Math.round(avgRx * 1.25),
      },
      tx: {
        min_bps: Math.round(avgTx * 0.6),
        avg_bps: avgTx + tick * 7_000_000,
        max_bps: Math.round(avgTx * 1.3),
      },
      rx_total_bytes: range === '24h' ? 66_000_000_000 : 954_000_000,
      tx_total_bytes: range === '24h' ? 4_000_000_000 : 123_750_000,
      rx_errors_delta: 0,
      tx_errors_delta: 0,
      samples: 9,
      counter_resets: 0,
    },
    collector: portsCollector(portsMode === 'ok' || portsMode === 'stale', now),
  }
}

async function installRoutes(page: Page): Promise<void> {
  await page.route('**/api/monitoring/metrics/**', async (route) => {
    metricsRequests += 1
    const range = new URL(route.request().url()).searchParams.get('range') ?? '1h'
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify(buildMetrics(range)),
    })
  })
  await page.route('**/api/monitoring/ports/*/traffic/**', async (route) => {
    const url = new URL(route.request().url())
    const parts = url.pathname.split('/')
    const portId = Number(parts[parts.indexOf('ports') + 1])
    const range = url.searchParams.get('range') ?? '1h'
    trafficRequests.push({ portId, range })
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify(buildTraffic(portId, range)),
    })
  })
  await page.route('**/api/monitoring/ports/*/', async (route) => {
    if (route.request().method() !== 'PATCH') {
      await route.fallback()
      return
    }
    const url = new URL(route.request().url())
    const parts = url.pathname.split('/')
    const portId = Number(parts[parts.indexOf('ports') + 1])
    let body: Record<string, unknown> = {}
    try {
      body = route.request().postDataJSON() as Record<string, unknown>
    } catch {
      body = {}
    }
    descriptionRequests.push({ portId, body })
    if (failDescriptionPatch) {
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Не удалось сохранить описание порта. Попробуйте ещё раз.' }),
      })
      return
    }
    const raw = typeof body.custom_description === 'string' ? body.custom_description.trim() : ''
    if (raw.length > 255) {
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ custom_description: ['Описание порта не должно превышать 255 символов.'] }),
      })
      return
    }
    portDescriptions[portId] = raw
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify({ port: { id: portId, custom_description: raw } }),
    })
  })
}

test.describe.configure({ mode: 'serial' })

test.describe('Мониторинг сетевых портов', () => {
  test.beforeEach(async ({ page }) => {
    portsMode = 'ok'
    allPortsWithoutLink = false
    tick = 0
    metricsRequests = 0
    trafficRequests = []
    portNames = {}
    portDescriptions = {
      1: 'Магистраль к ядру',
      2: 'Доступ к офису',
      3: 'Камера наблюдения',
      4: 'Резервный линк',
    }
    descriptionRequests = []
    failDescriptionPatch = false
    await installRoutes(page)
  })

  test('показывает статусы, загрузку и раскрывает график скорости', async ({ page }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await expect(page).toHaveURL(/\/monitoring$/)

    const section = page.locator('.ports-section')
    await expect(section.getByRole('heading', { name: 'Сетевые порты', exact: true })).toBeVisible()
    const meta = section.locator('.ports-heading .ports-meta')
    await expect(meta).toContainText(/Подключено: 2 из 4 · данные на/)
    const titleBox = await section.locator('#network-ports-title').boundingBox()
    const metaBox = await meta.boundingBox()
    expect(titleBox).not.toBeNull()
    expect(metaBox).not.toBeNull()
    expect(metaBox!.y).toBeGreaterThanOrEqual(titleBox!.y + titleBox!.height - 1)
    expect(metaBox!.x).toBeCloseTo(titleBox!.x, 0)
    const checkbox = section.getByRole('checkbox', {
      name: 'Показывать отключенные порты',
      exact: true,
    })
    await expect(checkbox).not.toBeChecked()
    await expect(section.locator('.ports-filter-summary')).toHaveText('Скрыто портов без связи: 1')
    const items = section.locator('.port-item')
    await expect(items).toHaveCount(3)

    const first = items.nth(0)
    await expect(first.locator('.port-row-name')).toHaveText('GE1/0/1')
    await expect(first.locator('.port-row-desc')).toHaveText('ifIndex 1')
    await expect(first.locator('.port-description-value')).toHaveText('Магистраль к ядру')
    await expect(first.locator('.port-description-edit')).toHaveAttribute(
      'aria-label',
      'Редактировать описание порта GE1/0/1',
    )
    await expect(first.locator('.port-status')).toContainText('Подключён')
    await expect(first.locator('.port-link-speed')).toHaveText('1 Гбит/с')
    await expect(first.locator('.port-util-value')).toHaveText('24,5%')
    await expect(first.locator('.port-rates')).toContainText('245 Мбит/с')
    await expect(first.locator('.port-rates')).toContainText('32 Мбит/с')
    await expect(first.locator('.port-volume')).toContainText('RX 919 МБ')
    await expect(first.locator('.port-errors')).toContainText('Ошибки RX/TX: 0 / 4')
    await expect(first.locator('.port-util-fill')).toHaveAttribute('style', /width:\s*24\.5%/)

    await expect(items.nth(1).locator('.port-row-name')).toHaveText('GE1/0/3')
    await expect(items.nth(1).locator('.port-status')).toContainText('Отключён')
    await expect(items.nth(2).locator('.port-row-name')).toHaveText('GE1/0/4')
    await expect(items.nth(2).locator('.port-link-speed')).toHaveText('10 Гбит/с')
    await expect(items.nth(2).locator('.port-util-value')).toHaveText('65,0%')
    await expect(section.getByText('GE1/0/2', { exact: true })).toHaveCount(0)

    await screenshot(page, 'monitoring-ports')

    await checkbox.check()
    await expect(items).toHaveCount(4)
    await expect(section.locator('.ports-filter-summary')).toHaveCount(0)
    const noLinkPort = items.nth(1)
    await expect(noLinkPort.locator('.port-row-name')).toHaveText('GE1/0/2')
    await expect(noLinkPort.locator('.port-status')).toContainText('Нет связи')
    const adminDownPort = items.nth(2)
    await expect(adminDownPort.locator('.port-row-name')).toHaveText('GE1/0/3')
    await expect(adminDownPort.locator('.port-status')).toContainText('Отключён')
    await screenshot(page, 'monitoring-ports-disabled')
    await checkbox.uncheck()
    await expect(items).toHaveCount(3)

    const expandButton = section.getByRole('button', {
      name: 'Показать график скорости порта GE1/0/1',
      exact: true,
    })
    await expect(expandButton).toHaveAttribute('aria-expanded', 'false')
    const trafficResponse = page.waitForResponse(
      (response) =>
        response.url().includes('/api/monitoring/ports/1/traffic/') &&
        response.request().method() === 'GET',
    )
    await expandButton.click()
    expect((await trafficResponse).status()).toBe(200)
    expect(trafficRequests).toEqual([{ portId: 1, range: '1h' }])

    const panel = first.locator('.traffic-panel')
    await expect(panel.getByRole('heading', { name: 'Скорость порта', exact: true })).toBeVisible()
    await expect(panel.locator('.traffic-legend')).toContainText('Приём (RX)')
    await expect(panel.locator('.traffic-legend')).toContainText('Передача (TX)')
    await expect(panel.locator('canvas')).toBeVisible()
    await expect(panel.locator('canvas')).toHaveAttribute(
      'aria-label',
      /График скорости порта GE1\/0\/1 за последний час/,
    )
    const stats = panel.locator('.traffic-stats')
    await expect(stats).toContainText('Приём · среднее')
    await expect(stats).toContainText('212 Мбит/с')
    await expect(stats).toContainText('27,5 Мбит/с')
    await expect(stats).toContainText('954 МБ')
    await expect(stats).toContainText('124 МБ')

    const zoomIn = panel.getByRole('button', { name: 'Приблизить график скорости по времени' })
    const zoomOut = panel.getByRole('button', { name: 'Отдалить график скорости по времени' })
    const zoomReset = panel.getByRole('button', { name: 'Сбросить', exact: true })
    await expect(zoomIn).toBeEnabled()
    await expect(zoomOut).toBeDisabled()
    await expect(zoomReset).toBeDisabled()
    await zoomIn.click()
    await expect(zoomOut).toBeEnabled()
    await expect(zoomReset).toBeEnabled()
    await zoomReset.click()
    await expect(zoomOut).toBeDisabled()
    await expect(zoomReset).toBeDisabled()

    const range24 = panel.getByRole('button', { name: '24 часа', exact: true })
    await zoomIn.click()
    await expect(zoomReset).toBeEnabled()
    await range24.click()
    await expect.poll(() => trafficRequests.at(-1)).toEqual({ portId: 1, range: '24h' })
    await expect(range24).toHaveAttribute('aria-pressed', 'true')
    await expect(zoomReset).toBeDisabled()
    await expect(stats).toContainText('1,5 Гбит/с')
    await expect(stats).toContainText('66 ГБ')
    await expect(panel.locator('canvas')).toHaveAttribute(
      'aria-label',
      /График скорости порта GE1\/0\/1 за последние 24 часа/,
    )
    await zoomIn.click()
    await expect(zoomReset).toBeEnabled()

    tick = 1
    const beforeRefresh = trafficRequests.length
    await page.getByRole('button', { name: 'Обновить данные мониторинга', exact: true }).click()
    await expect.poll(() => metricsRequests).toBeGreaterThan(1)
    await expect.poll(() => trafficRequests.length).toBeGreaterThan(beforeRefresh)
    expect(trafficRequests.at(-1)).toEqual({ portId: 1, range: '24h' })
    await expect(first.locator('.port-util-value')).toHaveText('24,6%')
    await expect(stats).toContainText('1,6 Гбит/с')
    await expect(zoomReset).toBeEnabled()
    await zoomReset.click()
    await expect(zoomReset).toBeDisabled()
    await screenshot(page, 'monitoring-ports-expanded')

    await section
      .getByRole('button', { name: 'Скрыть график скорости порта GE1/0/1', exact: true })
      .click()
    await expect(first.locator('.traffic-panel')).toHaveCount(0)
  })

  test('показывает ошибку сбора, устаревшие данные и отсутствие SNMP', async ({ page }) => {
    portsMode = 'error'
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const section = page.locator('.ports-section')
    const empty = section.locator('.ports-empty.is-error')
    await expect(empty).toBeVisible()
    await expect(empty.getByRole('heading', { name: 'Не удалось получить данные о портах' })).toBeVisible()
    await expect(empty).toContainText('Роутер не ответил на SNMP-запрос вовремя.')
    await expect(section.locator('.ports-meta')).toContainText('Опрос каждые 30 с')

    portsMode = 'ok'
    const beforeRetry = metricsRequests
    await empty.getByRole('button', { name: 'Повторить', exact: true }).click()
    await expect.poll(() => metricsRequests).toBeGreaterThan(beforeRetry)
    await expect(section.locator('.port-item')).toHaveCount(3)
    await expect(section.locator('.ports-banner')).toHaveCount(0)

    portsMode = 'stale'
    await page.getByRole('button', { name: 'Обновить данные мониторинга', exact: true }).click()
    await expect(section.locator('.ports-banner')).toContainText('Данные о портах устарели')
    await expect(section.locator('.port-item')).toHaveCount(3)

    portsMode = 'ok'
    await page.getByRole('button', { name: 'Обновить данные мониторинга', exact: true }).click()
    await expect(section.locator('.ports-banner')).toHaveCount(0)

    portsMode = 'not-configured'
    await page.getByRole('button', { name: 'Обновить данные мониторинга', exact: true }).click()
    const snmpEmpty = section.locator('.ports-empty')
    await expect(snmpEmpty.getByRole('heading', { name: 'SNMP не настроен' })).toBeVisible()
    await expect(snmpEmpty.getByRole('link', { name: 'Проверить настройки' })).toBeVisible()
    await expect(section.locator('.port-item')).toHaveCount(0)

    portsMode = 'empty'
    await page.getByRole('button', { name: 'Обновить данные мониторинга', exact: true }).click()
    await expect(snmpEmpty.getByRole('heading', { name: 'Данные о портах ещё не собраны' })).toBeVisible()
  })

  test.describe('Мобильные порты', () => {
    test.use({ viewport: { width: 390, height: 844 } })

    test('порты помещаются в экран, фильтр и график доступны на телефоне', async ({ page }) => {
      await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
      const section = page.locator('.ports-section')
      await expect(section.getByRole('heading', { name: 'Сетевые порты', exact: true })).toBeVisible()
      const checkbox = section.getByRole('checkbox', {
        name: 'Показывать отключенные порты',
        exact: true,
      })
      await expect(checkbox).not.toBeChecked()
      await expect(section.locator('.port-item')).toHaveCount(3)
      await expect(section.locator('.port-row-desc').first()).toHaveText('ifIndex 1')
      await expect(section.locator('.ports-table-head')).toBeHidden()

      let overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      )
      expect(overflow).toBeLessThanOrEqual(1)

      await checkbox.check()
      await expect(section.locator('.port-item')).toHaveCount(4)
      overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      )
      expect(overflow).toBeLessThanOrEqual(1)
      await checkbox.uncheck()
      await expect(section.locator('.port-item')).toHaveCount(3)

      const first = section.locator('.port-item').first()
      await first
        .getByRole('button', { name: 'Показать график скорости порта GE1/0/1', exact: true })
        .click()
      const panel = first.locator('.traffic-panel')
      await expect(panel.locator('canvas')).toBeVisible()
      await expect(panel.locator('.traffic-range')).toHaveCount(4)
      await expect(panel.getByRole('button', { name: '6 часов', exact: true })).toBeVisible()
      await expect(panel.locator('.traffic-stats')).toContainText('Приём · среднее')
      const chartHeight = await panel
        .locator('.traffic-plot')
        .evaluate((element) => element.getBoundingClientRect().height)
      expect(Math.round(chartHeight)).toBe(170)
      const mobileOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      )
      expect(mobileOverflow).toBeLessThanOrEqual(1)
      await screenshot(page, 'monitoring-ports-mobile')
    })
  })

  test('скрывает все порты без связи и объясняет пустой список', async ({ page }) => {
    allPortsWithoutLink = true
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const section = page.locator('.ports-section')
    const checkbox = section.getByRole('checkbox', {
      name: 'Показывать отключенные порты',
      exact: true,
    })
    await expect(checkbox).not.toBeChecked()
    await expect(checkbox).toBeVisible()
    await expect(section.locator('.port-item')).toHaveCount(0)
    const filterEmpty = section.locator('.ports-filter-empty')
    await expect(filterEmpty.getByRole('heading', { name: 'Все порты без связи' })).toBeVisible()
    await expect(filterEmpty).toContainText('Установите флажок «Показывать отключенные порты»')
    await expect(section.locator('.ports-meta')).toContainText('Подключено: 0 из 4')
    await expect(section.locator('.ports-table')).toHaveCount(0)

    await checkbox.check()
    await expect(section.locator('.port-item')).toHaveCount(4)
    await expect(filterEmpty).toHaveCount(0)
    await expect(section.locator('.port-status').first()).toContainText('Нет связи')

    const first = section.locator('.port-item').first()
    await first
      .getByRole('button', { name: 'Показать график скорости порта GE1/0/1', exact: true })
      .click()
    await expect(first.locator('.traffic-panel')).toBeVisible()

    await checkbox.uncheck()
    await expect(section.locator('.port-item')).toHaveCount(0)
    await expect(filterEmpty).toBeVisible()
    await checkbox.check()
    await expect(section.locator('.port-item')).toHaveCount(4)
    await expect(section.locator('.port-item').first().locator('.traffic-panel')).toHaveCount(0)
  })

  test('показывает подсказку у курсора у обрезанных ячеек и применяет новые ширины колонок', async ({ page }) => {
    const longName = 'gigabitEthernet 1/0/1 — магистральный uplink к ядру сети'
    const longDescription =
      'Магистральный канал связи с центральным офисом и резервным ЦОД, обслуживает корпоративные сервисы и видеонаблюдение'
    portNames = { 1: longName }
    portDescriptions[1] = longDescription

    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const section = page.locator('.ports-section')
    const table = section.locator('.ports-table')
    const columns = await table.evaluate((element) =>
      getComputedStyle(element).getPropertyValue('--ports-columns').replace(/\s+/g, ' ').trim(),
    )
    expect(columns).toBe(
      'minmax(95px, 1fr) minmax(140px, 1fr) 88px 72px minmax(90px, .4fr) minmax(105px, 0fr) minmax(175px, 0fr) 34px',
    )

    const first = section.locator('.port-item').first()
    const name = first.locator('.port-row-name')
    await expect(name).toHaveText(longName)
    await expect(name.evaluate((element) => element.scrollWidth > element.clientWidth + 1)).resolves.toBe(true)

    const tooltip = page.locator('.port-cell-tooltip')
    const nameCell = first.locator('.port-identity')
    await nameCell.scrollIntoViewIfNeeded()
    const nameBox = await nameCell.boundingBox()
    expect(nameBox).not.toBeNull()
    const nameCursor = { x: nameBox!.x + nameBox!.width - 8, y: nameBox!.y + nameBox!.height / 2 }
    await page.mouse.move(nameCursor.x, nameCursor.y)
    await expect(tooltip).toBeVisible()
    await expect(tooltip).toContainText(longName.replace('—', '-'))
    await expect(tooltip).not.toContainText(/[—–]/)
    await expect(tooltip).toContainText('ifIndex 1')
    const tooltipBox = await tooltip.boundingBox()
    expect(tooltipBox).not.toBeNull()
    const gapX = Math.max(tooltipBox!.x - nameCursor.x, 0, nameCursor.x - (tooltipBox!.x + tooltipBox!.width))
    const gapY = Math.max(tooltipBox!.y - nameCursor.y, 0, nameCursor.y - (tooltipBox!.y + tooltipBox!.height))
    expect(Math.hypot(gapX, gapY)).toBeLessThan(40)
    await screenshot(page, 'monitoring-ports-tooltip', false)

    await first.scrollIntoViewIfNeeded()
    const description = first.locator('.port-description')
    const descriptionBox = await description.boundingBox()
    expect(descriptionBox).not.toBeNull()
    await page.mouse.move(descriptionBox!.x + descriptionBox!.width / 2, descriptionBox!.y + descriptionBox!.height / 2)
    await expect(tooltip).toBeVisible()
    await expect(tooltip).toHaveText(longDescription)

    const status = first.locator('.port-status-cell')
    await status.hover()
    await expect(tooltip).toHaveCount(0)

    await table.evaluate((element) => element.style.setProperty('--ports-columns', '70px 80px 50px 45px 55px 60px 75px 34px'))
    const cells = first.locator('.port-cell')
    await expect(cells).toHaveCount(7)
    for (let index = 0; index < 7; index += 1) {
      const cell = cells.nth(index)
      await cell.scrollIntoViewIfNeeded()
      const box = await cell.boundingBox()
      expect(box).not.toBeNull()
      await page.mouse.move(box!.x + Math.min(box!.width / 2, 20), box!.y + box!.height / 2)
      await expect(tooltip, `tooltip for cell ${index}`).toBeVisible()
    }
    await page.mouse.move(4, 4)
    await expect(tooltip).toHaveCount(0)
  })

  test('редактирует описание порта в ячейке и хранит его в Табло', async ({ page }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const section = page.locator('.ports-section')
    const rowFor = (name: string) => section.locator('.port-item').filter({ hasText: name })
    let row = rowFor('GE1/0/4')
    await expect(row.locator('.port-description-value')).toHaveText('Резервный линк')

    await row
      .getByRole('button', { name: 'Редактировать описание порта GE1/0/4', exact: true })
      .click()
    const input = row.getByRole('textbox', { name: 'Описание порта GE1/0/4', exact: true })
    await expect(input).toBeVisible()
    await expect(input).toBeFocused()
    await expect(input).toHaveValue('Резервный линк')

    await input.fill('  Резервный канал в ЦОД  ')
    await input.press('Enter')
    await expect.poll(() => descriptionRequests.length).toBe(1)
    expect(descriptionRequests[0]).toEqual({
      portId: 4,
      body: { custom_description: 'Резервный канал в ЦОД' },
    })
    await expect(row.locator('.port-description-value')).toHaveText('Резервный канал в ЦОД')
    await expect(row.getByRole('textbox')).toHaveCount(0)
    await expect(row.locator('.port-status')).toContainText('Подключён')
    await expect(page.locator('.toast').filter({ hasText: 'Описание порта GE1/0/4 сохранено.' })).toBeVisible()

    await page.reload()
    await expect(page.locator('.ports-section')).toBeVisible()
    row = rowFor('GE1/0/4')
    await expect(row.locator('.port-description-value')).toHaveText('Резервный канал в ЦОД')
    await row
      .getByRole('button', { name: 'Показать график скорости порта GE1/0/4', exact: true })
      .click()
    await expect(row.locator('.traffic-heading-copy')).toContainText(
      'GE1/0/4 · Резервный канал в ЦОД',
    )

    await row
      .getByRole('button', { name: 'Редактировать описание порта GE1/0/4', exact: true })
      .click()
    const cancelInput = row.getByRole('textbox', { name: 'Описание порта GE1/0/4', exact: true })
    await cancelInput.fill('Не сохранять это описание')
    await cancelInput.press('Escape')
    await expect(row.locator('.port-description-value')).toHaveText('Резервный канал в ЦОД')
    expect(descriptionRequests).toHaveLength(1)

    failDescriptionPatch = true
    await row
      .getByRole('button', { name: 'Редактировать описание порта GE1/0/4', exact: true })
      .click()
    const failedInput = row.getByRole('textbox', { name: 'Описание порта GE1/0/4', exact: true })
    await failedInput.fill('Описание с ошибкой')
    await row
      .getByRole('button', { name: 'Сохранить описание порта GE1/0/4', exact: true })
      .click()
    await expect(row.locator('.port-description-error')).toHaveText(
      'Не удалось сохранить описание порта. Попробуйте ещё раз.',
    )
    await expect(failedInput).toBeVisible()
    await expect(failedInput).toHaveValue('Описание с ошибкой')
    await expect(
      page.locator('.toast-error').filter({ hasText: 'Не удалось сохранить описание порта.' }),
    ).toBeVisible()

    await failedInput.press('Escape')
    await expect(row.locator('.port-description-value')).toHaveText('Резервный канал в ЦОД')
    expect(descriptionRequests).toHaveLength(2)

    failDescriptionPatch = false
    await row
      .getByRole('button', { name: 'Редактировать описание порта GE1/0/4', exact: true })
      .click()
    const retryInput = row.getByRole('textbox', { name: 'Описание порта GE1/0/4', exact: true })
    await retryInput.fill('Описание с ошибкой')
    await retryInput.press('Enter')
    await expect.poll(() => descriptionRequests.length).toBe(3)
    await expect(row.locator('.port-description-value')).toHaveText('Описание с ошибкой')

    await row
      .getByRole('button', { name: 'Редактировать описание порта GE1/0/4', exact: true })
      .click()
    const emptyInput = row.getByRole('textbox', { name: 'Описание порта GE1/0/4', exact: true })
    await emptyInput.fill('   ')
    await emptyInput.press('Enter')
    await expect.poll(() => descriptionRequests.length).toBe(4)
    expect(descriptionRequests[3]).toEqual({ portId: 4, body: { custom_description: '' } })
    await expect(row.locator('.port-description-edit')).toHaveClass(/is-empty/)
    await expect(row.locator('.port-description-value')).toHaveText('Добавить описание')
  })
})
