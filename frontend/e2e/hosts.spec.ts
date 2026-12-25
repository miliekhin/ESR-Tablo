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

let mode: HostsMode = 'ok'
let tick = 0
let requestCount = 0
let intervalSeconds = 30

function iso(ms: number): string {
  return new Date(ms).toISOString()
}

function formatMs(value: number): string {
  return value.toFixed(2)
}

function buckets(pattern: Array<'up' | 'down' | null>) {
  const hour = 60 * 60 * 1000
  const endHour = Math.floor(Date.now() / hour) * hour
  const startHour = endHour - 23 * hour
  return Array.from({ length: 24 }, (_, index) => {
    const state = pattern[index] ?? 'unknown'
    return {
      at: iso(startHour + index * hour),
      state,
      successful_checks: state === 'up' ? 2 : 0,
      failed_checks: state === 'down' ? 1 : 0,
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
  name: 'Ростов',
  description: 'Monitoring Rostov availability',
  status: 'up',
  status_code: 2,
  ip: '31.47.144.196',
  source: 'GE1/0/1',
  response_ms: 46.8,
  availability_24h: buckets(ROSTOV_PATTERN),
}

const DOWN_HOST = {
  id: 102,
  name: 'Филиал Москва',
  description: 'Monitoring Moscow availability',
  status: 'down',
  status_code: 1,
  ip: '10.10.0.5',
  source: 'GE1/0/2',
  response_ms: null,
  availability_24h: buckets([...Array.from({ length: 19 }, () => null), 'down', 'down', 'down', 'down', 'up']),
}

function buildPayload() {
  const now = Date.now()
  const lastSuccess = now - 5_000
  const address = mode === 'router-missing' ? '' : '192.168.10.20'
  const hasHosts = ['ok', 'multi', 'stale'].includes(mode)
  const hosts = hasHosts
    ? [
        { ...UP_HOST, response_ms: Number((UP_HOST.response_ms + tick * 1.1).toFixed(2)) },
        ...(mode === 'multi' ? [DOWN_HOST] : []),
      ]
    : []
  const isError = ['stale', 'auth-failed', 'test-missing', 'http-error'].includes(mode)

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
    hosts,
    collector: {
      status,
      reason,
      last_attempt_at: hasHosts || isError ? iso(now) : null,
      last_success_at: hasHosts ? iso(lastSuccess) : null,
      interval_seconds: intervalSeconds,
      stale: mode === 'stale',
    },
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
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify(buildPayload()),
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
    tick = 0
    requestCount = 0
    intervalSeconds = 30
    await installHostsRoute(page)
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
    await expect(summary).toContainText('IP SLA тест 101')
    await expect(summary).toContainText('каждые 30 с')

    const table = page.locator('.hosts-table')
    await expect(table.getByRole('columnheader')).toHaveText([
      'Статус',
      'IP',
      'Источник',
      'Ответ (мс)',
      'Доступность 24ч',
      'Id',
    ])
    const row = page.locator('.host-row[data-host-id="101"]')
    await expect(row).toHaveCount(1)
    await expect(row).toHaveAttribute('data-host-status', 'up')
    await expect(row.locator('.host-name')).toHaveText('Ростов')
    await expect(row.locator('.host-status-dot')).toHaveClass(/is-up/)
    await expect(row.locator('.host-ip')).toHaveText('31.47.144.196')
    await expect(row.locator('.source-pill')).toHaveText('GE1/0/1')
    await expect(row.locator('.host-response')).toHaveText('46,8')
    await expect(row.locator('.host-id')).toHaveText('101')
    await expect(row.getByText('Доступен', { exact: true })).toHaveCount(1)

    const bars = row.locator('.availability-hour')
    await expect(bars).toHaveCount(24)
    await expect(row.locator('.availability-hour.is-up')).toHaveCount(8)
    await expect(row.locator('.availability-hour.is-down')).toHaveCount(1)
    await expect(row.locator('.availability-hour.is-unknown')).toHaveCount(15)
    await expect(row.locator('.availability-bars')).toHaveAttribute(
      'aria-label',
      'Доступность за 24 часа: 8 ч без сбоев, 1 ч со сбоями, 15 ч без данных',
    )
    await expect(bars.nth(16)).toHaveAttribute('title', /недоступен/)
    await expect(page.locator('.hosts-legend')).toContainText('Каждый столбец — один час за последние 24 часа')

    await screenshot(page, 'hosts-desktop')

    tick = 1
    await refreshHosts(page)
    await expect(row.locator('.host-response')).toHaveText('47,9')
    await expect(page.locator('.hosts-inline-error')).toHaveCount(0)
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

  test('мобильная версия показывает карточки без горизонтальной прокрутки', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await goToHosts(page)

    await expect(page.locator('.hosts-table-wrap')).toBeHidden()
    await expect(page.locator('.hosts-legend')).toBeHidden()
    const card = page.locator('.host-card[data-host-id="101"]')
    await expect(card).toBeVisible()
    await expect(card).toHaveAttribute('data-host-status', 'up')
    await expect(card.getByRole('heading', { name: 'Ростов' })).toBeVisible()
    await expect(card).toContainText('31.47.144.196')
    await expect(card).toContainText('GE1/0/1')
    await expect(card).toContainText('46,8')
    await expect(card).toContainText('Доступен')
    await expect(card.locator('.availability-hour')).toHaveCount(24)
    await expect(card.locator('.host-card-id')).toHaveText('Id 101')
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    )
    expect(overflow).toBeLessThanOrEqual(0)
    await screenshot(page, 'hosts-mobile')
  })
})
