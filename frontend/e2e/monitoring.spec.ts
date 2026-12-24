import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

type MetricsRange = '1h' | '6h' | '24h' | '7d'
type MockMode = 'ok' | 'stale' | 'empty' | 'not-configured' | 'error'

const RANGE_CONFIG: Record<
  MetricsRange,
  { seconds: number; step: number; cpu: Array<number | null>; ram: Array<number | null> }
> = {
  '1h': {
    seconds: 3600,
    step: 300,
    cpu: [24, 29, 26, 34, 32, null, 38, 41, 37, 40, 36, 34.6],
    ram: [48, 49, 49.5, 50.2, 51, null, 52.4, 53.1, 52.6, 52.9, 52.4, 52.8],
  },
  '6h': {
    seconds: 21600,
    step: 1800,
    cpu: [19, 24, 28, 33, 30, null, 39, 45, 43, 42, 44, 41.3],
    ram: [46, 47.8, 48.5, 50.4, 51.1, null, 53, 54.2, 53.8, 54.7, 55, 55.1],
  },
  '24h': {
    seconds: 86400,
    step: 7200,
    cpu: [16, 20, 18, 27, 31, null, 48, 62, 58, 55, 52, 57.2],
    ram: [45, 47, 46, 48, 51, null, 55, 59, 60, 58, 62, 61.4],
  },
  '7d': {
    seconds: 604800,
    step: 50400,
    cpu: [12, 18, 22, 17, 25, null, 35, 44, 41, 33, 30, 28.7],
    ram: [43, 45, 46, 44, 48, null, 52, 56, 55, 51, 50, 49.5],
  },
}

let mode: MockMode = 'ok'
let tick = 0
let requestedRanges: string[] = []
let intervalSeconds = 30

function iso(ms: number): string {
  return new Date(ms).toISOString()
}

function buildPayload(rawRange: string) {
  const range: MetricsRange =
    rawRange in RANGE_CONFIG ? (rawRange as MetricsRange) : '1h'
  const config = RANGE_CONFIG[range]
  const stepMs = config.step * 1000
  const endMs = Math.floor(Date.now() / stepMs) * stepMs
  const startMs = endMs - config.seconds * 1000
  const points = config.cpu.map((cpu, index) => {
    const ram = config.ram[index]
    const isLast = index === config.cpu.length - 1
    return {
      t: iso(startMs + index * stepMs),
      cpu: cpu === null ? null : Number((cpu + (isLast ? tick * 0.1 : 0)).toFixed(1)),
      ram:
        ram === null
          ? null
          : Number((ram + (isLast ? tick * 0.1 : 0)).toFixed(1)),
    }
  })
  const last = points[points.length - 1]
  const isAddressless = mode === 'not-configured'
  const isEmpty = mode === 'empty'
  const isStale = mode === 'stale'
  const hasData = !isAddressless && !isEmpty

  return {
    range,
    step_seconds: config.step,
    from: iso(startMs),
    to: iso(endMs),
    generated_at: iso(Date.now()),
    router_address: isAddressless ? '' : '192.168.10.20',
    points: hasData ? points : [],
    latest: hasData
      ? {
          t: last.t,
          cpu: last.cpu,
          ram: last.ram,
          ram_used_kb: Math.round(((last.ram ?? 0) / 100) * 4194304),
          ram_total_kb: 4194304,
        }
      : null,
    collector: {
      status: isAddressless ? 'not_configured' : 'ok',
      reason: null,
      last_attempt_at: isAddressless ? null : iso(Date.now()),
      last_success_at: hasData ? last.t : null,
      interval_seconds: intervalSeconds,
      stale: !hasData || isStale,
    },
  }
}

async function installMonitoringRoute(page: Page): Promise<void> {
  await page.route('**/api/monitoring/metrics/**', async (route) => {
    const range = new URL(route.request().url()).searchParams.get('range') ?? '1h'
    requestedRanges.push(range)

    if (mode === 'error') {
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Сервис мониторинга временно недоступен.' }),
      })
      return
    }

    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify(buildPayload(range)),
    })
  })
}

test.describe.configure({ mode: 'serial' })

test.describe('Мониторинг CPU и RAM', () => {
  test.beforeEach(async ({ page }) => {
    mode = 'ok'
    tick = 0
    requestedRanges = []
    intervalSeconds = 30
    await installMonitoringRoute(page)
  })

  test('root видит два графика, статистику и переключает период без перезагрузки', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await expect(page).toHaveURL(/\/monitoring$/)
    await expect(page).toHaveTitle('Мониторинг — ESR-3250 Табло')

    const summary = page.locator('.monitor-summary')
    await expect(summary).toHaveClass(/is-ok/)
    await expect(summary).toContainText('Данные актуальны')
    await expect(summary).toContainText('обновление каждые 30 с')

    const cpu = page.locator('.metric-card[data-metric="cpu"]')
    const ram = page.locator('.metric-card[data-metric="ram"]')
    await expect(cpu.getByRole('heading', { level: 2, name: 'Загрузка CPU', exact: true })).toBeVisible()
    await expect(
      ram.getByRole('heading', { level: 2, name: 'Использование RAM', exact: true }),
    ).toBeVisible()
    await expect(cpu.locator('.metric-value')).toHaveText('34,6')
    await expect(cpu.locator('.metric-unit')).toHaveText('%')
    await expect(ram.locator('.metric-value')).toHaveText('52,8')
    await expect(ram.locator('.metric-unit')).toHaveText('%')
    await expect(cpu.locator('.metric-stats')).toContainText('Минимум')
    await expect(cpu.locator('.metric-stats')).toContainText('Среднее')
    await expect(cpu.locator('.metric-stats')).toContainText('Максимум')
    await expect(ram.locator('.metric-stats')).toContainText('Минимум')
    await expect(ram.locator('.metric-period')).toContainText('последний час')
    expect(requestedRanges).toEqual(['1h'])

    const cpuCanvas = cpu.locator('canvas')
    const ramCanvas = ram.locator('canvas')
    await expect(cpuCanvas).toBeVisible()
    await expect(ramCanvas).toBeVisible()
    await expect(cpuCanvas).toHaveAttribute('role', 'img')
    await expect(cpuCanvas).toHaveAttribute('aria-label', /График «Загрузка CPU»/)
    await expect(ramCanvas).toHaveAttribute('aria-label', /График «Использование RAM»/)

    // Canvas действительно отрисован Chart.js, а не просто присутствует в DOM.
    const drawnPixels = await cpuCanvas.evaluate((element) => {
      const canvas = element as HTMLCanvasElement
      const context = canvas.getContext('2d')
      if (!context) return 0
      const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data
      let count = 0
      for (let index = 3; index < pixels.length; index += 4) {
        if (pixels[index] > 0) count += 1
      }
      return count
    })
    expect(drawnPixels).toBeGreaterThan(1000)

    // Переключение периода запрашивает новый диапазон и обновляет данные обоих графиков.
    await page.getByRole('button', { name: '24 часа', exact: true }).click()
    await expect.poll(() => requestedRanges).toContain('24h')
    await expect(page.getByRole('button', { name: '24 часа', exact: true })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await expect(cpu.locator('.metric-value')).toHaveText('57,2')
    await expect(ram.locator('.metric-value')).toHaveText('61,4')
    await expect(cpu.locator('.metric-period')).toContainText('последние 24 часа')
    await expect(summary).toHaveClass(/is-ok/)
    await expect(cpu).not.toHaveAttribute('aria-busy', 'true')

    // Ручное обновление запрашивает текущий период и заменяет показания.
    tick = 1
    const beforeRefresh = requestedRanges.length
    await page.getByRole('button', { name: 'Обновить данные мониторинга' }).click()
    await expect.poll(() => requestedRanges.length).toBeGreaterThan(beforeRefresh)
    await expect(cpu.locator('.metric-value')).toHaveText('57,3')
    await expect(ram.locator('.metric-value')).toHaveText('61,5')
    expect(requestedRanges[requestedRanges.length - 1]).toBe('24h')
    await screenshot(page, 'monitoring-charts')
  })

  test('показывает ошибку загрузки, пустые данные и отсутствие адреса роутера', async ({
    page,
  }) => {
    mode = 'error'
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await expect(page).toHaveURL(/\/monitoring$/)

    const errorCard = page.locator('.monitor-empty.is-error')
    await expect(errorCard).toBeVisible()
    await expect(errorCard.getByRole('heading', { name: 'Не удалось загрузить метрики' })).toBeVisible()
    await expect(errorCard).toContainText('Сервис мониторинга временно недоступен.')
    await expect(page.locator('.metric-card')).toHaveCount(0)

    // Повтор после ошибки: сборщик ещё не успел сохранить первое измерение.
    mode = 'empty'
    await errorCard.getByRole('button', { name: 'Повторить', exact: true }).click()
    const noData = page.locator('.monitor-empty').filter({ hasText: 'Данные ещё не собраны' })
    await expect(noData).toBeVisible()
    await expect(noData).toContainText('Сборщик опрашивает роутер каждые 30 с')
    await expect(noData.getByRole('link')).toHaveCount(0)
    await expect(page.locator('.metric-card')).toHaveCount(0)

    // Адрес очищен в настройках: графики не показываем, предлагаем перейти в настройки.
    mode = 'not-configured'
    await page.getByRole('button', { name: 'Обновить данные мониторинга' }).click()
    const noAddress = page.locator('.monitor-empty').filter({ hasText: 'Адрес роутера не задан' })
    await expect(noAddress).toBeVisible()
    const settingsLink = noAddress.getByRole('link', { name: 'Перейти в настройки', exact: true })
    await expect(settingsLink).toBeVisible()
    await screenshot(page, 'monitoring-empty')
    await settingsLink.click()
    await expect(page).toHaveURL(/\/settings\/router$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Роутер' })).toBeVisible()
  })

  test.describe('Мобильный мониторинг и устаревшие данные', () => {
    test.use({ viewport: { width: 390, height: 844 } })
    test('графики помещаются в экран, устаревшие данные помечаются и обновляются', async ({
      page,
    }) => {
      mode = 'stale'
      await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
      await expect(page).toHaveURL(/\/monitoring$/)

      const summary = page.locator('.monitor-summary')
      await expect(summary).toHaveClass(/is-warning/)
      await expect(summary).toContainText('Данные устарели')
      await expect(summary).toContainText('Последнее успешное измерение')
      const cards = page.locator('.metric-card')
      await expect(cards).toHaveCount(2)
      await expect(cards.nth(0).locator('canvas')).toBeVisible()
      await expect(cards.nth(1).locator('canvas')).toBeVisible()

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      )
      expect(overflow).toBeLessThanOrEqual(1)
      await expect(page.getByRole('button', { name: 'Обновить данные мониторинга' })).toBeVisible()
      await expect(page.locator('.range-tabs')).toBeVisible()
      await screenshot(page, 'monitoring-mobile')

      // Роутер снова отвечает: ручное обновление снимает предупреждение.
      mode = 'ok'
      await page.getByRole('button', { name: 'Обновить данные мониторинга' }).click()
      await expect(summary).toHaveClass(/is-ok/)
      await expect(summary).toContainText('Данные актуальны')
    })
  })
})
