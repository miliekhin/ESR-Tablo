import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

type MetricsRange = '1h' | '6h' | '24h' | '7d'
type MockMode = 'ok' | 'stale' | 'empty' | 'not-configured' | 'error' | 'fresh-error'

const RANGE_CONFIG: Record<
  MetricsRange,
  {
    seconds: number
    step: number
    cpu: Array<number | null>
    ram: Array<number | null>
    cpu_temperature: Array<number | null>
  }
> = {
  '1h': {
    seconds: 3600,
    step: 300,
    cpu: [24, 29, 26, 34, 32, null, 38, 41, 37, 40, 36, 34.6],
    ram: [48, 49, 49.5, 50.2, 51, null, 52.4, 53.1, 52.6, 52.9, 52.4, 52.8],
    cpu_temperature: [37, 38, 37.5, 39, 38, null, 40, 42, 41, 40.5, 40, 39.2],
  },
  '6h': {
    seconds: 21600,
    step: 1800,
    cpu: [19, 24, 28, 33, 30, null, 39, 45, 43, 42, 44, 41.3],
    ram: [46, 47.8, 48.5, 50.4, 51.1, null, 53, 54.2, 53.8, 54.7, 55, 55.1],
    cpu_temperature: [36, 37, 38, 37.5, 39, null, 40, 42, 41.5, 41, 40.5, 41.2],
  },
  '24h': {
    seconds: 86400,
    step: 7200,
    cpu: [16, 20, 18, 27, 31, null, 48, 62, 58, 55, 52, 57.2],
    ram: [45, 47, 46, 48, 51, null, 55, 59, 60, 58, 62, 61.4],
    cpu_temperature: [35, 36, 37, 39, 40, null, 43, 46, 45, 44, 43, 42.8],
  },
  '7d': {
    seconds: 604800,
    step: 50400,
    cpu: [12, 18, 22, 17, 25, null, 35, 44, 41, 33, 30, 28.7],
    ram: [43, 45, 46, 44, 48, null, 52, 56, 55, 51, 50, 49.5],
    cpu_temperature: [34, 35, 36, 35, 37, null, 40, 42, 41, 39, 38, 37.4],
  },
}

let mode: MockMode = 'ok'
let tick = 0
let requestedRanges: string[] = []
let intervalSeconds = 30

const MOCK_FANS = [
  { index: 1, status: 'normal', status_code: 1 },
  { index: 2, status: 'warning', status_code: 2 },
  { index: 3, status: 'critical', status_code: 3 },
  { index: 4, status: 'shutdown', status_code: 4 },
  { index: 5, status: 'not_present', status_code: 5 },
  { index: 6, status: 'not_functioning', status_code: 6 },
]

function buildPorts(updatedAt: string) {
  const seenAt = iso(Date.now() - 24 * 60 * 60 * 1000)
  const rxMbps = 245 + tick
  const txMbps = 32 + tick * 0.25
  return [
    {
      id: 1,
      if_index: 1,
      name: 'GE1/0/1',
      description: 'Магистраль к ядру',
      custom_description: 'Магистраль к ядру',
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
      name: 'GE1/0/2',
      description: 'Доступ к офису',
      custom_description: 'Доступ к офису',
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
      name: 'GE1/0/3',
      description: 'Камера наблюдения',
      custom_description: 'Камера наблюдения',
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
      name: 'GE1/0/4',
      description: 'Резервный линк',
      custom_description: 'Резервный линк',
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
}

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
    const temperature = config.cpu_temperature[index]
    const isLast = index === config.cpu.length - 1
    return {
      t: iso(startMs + index * stepMs),
      cpu: cpu === null ? null : Number((cpu + (isLast ? tick * 0.1 : 0)).toFixed(1)),
      ram:
        ram === null
          ? null
          : Number((ram + (isLast ? tick * 0.1 : 0)).toFixed(1)),
      cpu_temperature:
        temperature === null
          ? null
          : Number((temperature + (isLast ? tick * 0.1 : 0)).toFixed(1)),
    }
  })
  const last = points[points.length - 1]
  const isAddressless = mode === 'not-configured'
  const isEmpty = mode === 'empty'
  const isStale = mode === 'stale'
  const isFreshError = mode === 'fresh-error'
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
          cpu_temperature: last.cpu_temperature,
          ram_used_kb: Math.round(((last.ram ?? 0) / 100) * 4194304),
          ram_total_kb: 4194304,
          fans: hasData ? MOCK_FANS : [],
        }
      : null,
    collector: {
      status: isAddressless ? 'not_configured' : isFreshError ? 'error' : 'ok',
      reason: isFreshError ? 'timeout' : null,
      last_attempt_at: isAddressless ? null : iso(Date.now()),
      last_success_at: hasData ? last.t : null,
      interval_seconds: intervalSeconds,
      stale: !hasData || isStale,
    },
    ports: hasData ? buildPorts(last.t) : [],
    ports_collector: {
      status: isAddressless
        ? 'not_configured'
        : isEmpty
          ? 'unknown'
          : isFreshError
            ? 'error'
            : 'ok',
      reason: isAddressless
        ? 'router_not_configured'
        : isFreshError
          ? 'timeout'
          : null,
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

test.describe('Мониторинг CPU, RAM и температуры', () => {
  test.beforeEach(async ({ page }) => {
    mode = 'ok'
    tick = 0
    requestedRanges = []
    intervalSeconds = 30
    await installMonitoringRoute(page)
  })

  test('root видит три графика, статистику и переключает период без перезагрузки', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await expect(page).toHaveURL(/\/monitoring$/)
    await expect(page).toHaveTitle('Мониторинг — ESR-3250 Табло')
    await expect(page.locator('.page-header .page-kicker')).toHaveCount(0)
    await expect(page.locator('.page-header .page-description')).toHaveCount(0)
    for (const removedText of [
      'Состояние системы',
      'Загрузка процессора, оперативной памяти и температура CPU Eltex ESR-3250 по данным SNMP',
      'Процессор Eltex ESR-3250',
      'Оперативная память Eltex ESR-3250',
      'Температура процессора Eltex ESR-3250',
    ]) {
      await expect(page.locator('.monitoring-page')).not.toContainText(removedText)
    }

    const summary = page.locator('.monitor-summary')
    await expect(summary).toHaveClass(/is-ok/)
    await expect(summary).toContainText('Данные актуальны')
    await expect(summary).toContainText('обновление каждые 30 с')

    const cpu = page.locator('.metric-card[data-metric="cpu"]')
    const ram = page.locator('.metric-card[data-metric="ram"]')
    const temperature = page.locator('.metric-card[data-metric="cpu_temperature"]')
    await expect(page.locator('.metric-card')).toHaveCount(3)
    await expect(page.locator('.metric-heading p')).toHaveCount(0)
    await expect(cpu.getByRole('heading', { level: 2, name: 'Загрузка CPU', exact: true })).toBeVisible()
    await expect(
      ram.getByRole('heading', { level: 2, name: 'Использование RAM', exact: true }),
    ).toBeVisible()
    await expect(
      temperature.getByRole('heading', { level: 2, name: 'Температура CPU', exact: true }),
    ).toBeVisible()
    await expect(cpu.locator('.metric-value')).toHaveText('34,6')
    await expect(cpu.locator('.metric-unit')).toHaveText('%')
    await expect(ram.locator('.metric-value')).toHaveText('52,8')
    await expect(ram.locator('.metric-unit')).toHaveText('%')
    await expect(temperature.locator('.metric-value')).toHaveText('39,2')
    await expect(temperature.locator('.metric-unit')).toHaveText('°C')
    await expect(temperature.locator('.metric-stats')).toContainText('Минимум')
    await expect(temperature.locator('.metric-stats')).toContainText('37,0 °C')
    await expect(temperature.locator('.metric-stats')).toContainText('39,3 °C')
    await expect(temperature.locator('.metric-stats')).toContainText('42,0 °C')
    await expect(cpu.locator('.metric-stats')).toContainText('Минимум')
    await expect(cpu.locator('.metric-stats')).toContainText('Среднее')
    await expect(cpu.locator('.metric-stats')).toContainText('Максимум')
    await expect(ram.locator('.metric-stats')).toContainText('Минимум')
    await expect(ram.locator('.metric-period')).toContainText('последний час')
    expect(requestedRanges).toEqual(['1h'])

    // Вентиляторы: один блок с текущими статусами без графиков.
    const fansSection = page.locator('.fans-section')
    await expect(fansSection.getByRole('heading', { name: 'Вентиляторы', exact: true })).toBeVisible()
    await expect(fansSection.locator('.fans-heading p')).toHaveCount(0)
    await expect(page.locator('.monitoring-page')).not.toContainText(
      'Текущие статусы вентиляторов Eltex ESR-3250',
    )
    await expect(page.locator('.monitoring-page')).not.toContainText('Оборудование')
    await expect(fansSection.locator('.fans-kicker')).toHaveCount(0)
    const [cpuBox, ramBox, temperatureBox, fansBox] = await Promise.all([
      cpu.boundingBox(),
      ram.boundingBox(),
      temperature.boundingBox(),
      fansSection.boundingBox(),
    ])
    expect(cpuBox && ramBox && temperatureBox && fansBox).toBeTruthy()
    expect(Math.abs(cpuBox!.y - ramBox!.y)).toBeLessThanOrEqual(2)
    expect(ramBox!.x).toBeGreaterThanOrEqual(cpuBox!.x + cpuBox!.width + 8)
    expect(Math.abs(temperatureBox!.y - fansBox!.y)).toBeLessThanOrEqual(2)
    expect(Math.abs(temperatureBox!.width - fansBox!.width)).toBeLessThanOrEqual(2)
    expect(fansBox!.x).toBeGreaterThanOrEqual(temperatureBox!.x + temperatureBox!.width + 8)
    expect(temperatureBox!.y).toBeGreaterThan(cpuBox!.y + cpuBox!.height)
    const desktopChartHeight = await cpu
      .locator('.metric-chart')
      .evaluate((element) => element.getBoundingClientRect().height)
    expect(desktopChartHeight).toBeCloseTo(195, 1)
    expect(Math.abs(cpuBox!.height - 364)).toBeLessThanOrEqual(1)
    for (const box of [ramBox!, temperatureBox!, fansBox!]) {
      expect(Math.abs(box.height - cpuBox!.height)).toBeLessThanOrEqual(1)
    }
    await page.setViewportSize({ width: 1920, height: 1000 })
    const [mainBox, containerBox] = await Promise.all([
      page.locator('#main-content').boundingBox(),
      page.locator('.page-container').boundingBox(),
    ])
    expect(mainBox && containerBox).toBeTruthy()
    expect(Math.abs(containerBox!.x - mainBox!.x)).toBeLessThanOrEqual(1)
    expect(Math.abs(containerBox!.width - mainBox!.width)).toBeLessThanOrEqual(1)
    await page.setViewportSize({ width: 1440, height: 1000 })
    const fanPanel = fansSection.locator('.fans-panel')
    await expect(fanPanel).toHaveCount(1)
    await expect(fanPanel).toHaveAttribute('role', 'list')
    await expect(fansSection.locator('.fan-card')).toHaveCount(0)
    const fanRows = fanPanel.locator('.fan-row')
    await expect(fanRows).toHaveCount(5)
    await expect(fansSection.locator('[data-status="not_present"]')).toHaveCount(0)
    await expect(fanPanel.locator('canvas')).toHaveCount(0)
    await expect(fanRows.locator('.fan-name')).toHaveText([
      'Вентилятор 1',
      'Вентилятор 2',
      'Вентилятор 3',
      'Вентилятор 4',
      'Вентилятор 6',
    ])
    await expect(fanRows.nth(0)).toHaveAttribute('aria-label', 'Вентилятор 1: Норма (normal)')
    const fanRowParts = await fanRows
      .first()
      .locator('.fan-icon, .fan-name')
      .evaluateAll((elements) => elements.map((element) => element.className))
    expect(fanRowParts).toEqual(['fan-icon', 'fan-name'])
    await expect(fanRows.first().locator('.fan-icon')).toBeVisible()
    await expect(fansSection.locator('.fan-lamp')).toHaveCount(0)
    await expect(fansSection).not.toContainText('Статус SNMP')
    await expect(fanRows.nth(0)).toContainText('Норма')
    await expect(fanRows.nth(1)).toContainText('Предупреждение')
    await expect(fanRows.nth(2)).toContainText('Критическое состояние')
    await expect(fanRows.nth(3)).toContainText('Остановлен')
    await expect(fanRows.nth(4)).toContainText('Неисправен')
    await expect(fanRows.nth(0)).toHaveClass(/is-ok/)
    await expect(fanRows.nth(1)).toHaveClass(/is-warning/)
    for (const index of [2, 3, 4]) {
      await expect(fanRows.nth(index)).toHaveClass(/is-danger/)
    }
    const statusColor = (index: number) =>
      fanRows.nth(index).locator('.fan-status').evaluate((element) => getComputedStyle(element).color)
    expect(await statusColor(0)).toBe('rgb(11, 143, 97)')
    expect(await statusColor(1)).toBe('rgb(164, 93, 7)')
    expect(await statusColor(2)).toBe('rgb(201, 36, 63)')
    expect(await statusColor(4)).toBe('rgb(201, 36, 63)')

    const cpuCanvas = cpu.locator('canvas')
    const ramCanvas = ram.locator('canvas')
    const temperatureCanvas = temperature.locator('canvas')
    await expect(cpuCanvas).toBeVisible()
    await expect(ramCanvas).toBeVisible()
    await expect(temperatureCanvas).toBeVisible()
    await expect(cpuCanvas).toHaveAttribute('role', 'img')
    await expect(cpuCanvas).toHaveAttribute('aria-label', /График «Загрузка CPU»/)
    await expect(ramCanvas).toHaveAttribute('aria-label', /График «Использование RAM»/)
    await expect(temperatureCanvas).toHaveAttribute('aria-label', /График «Температура CPU»/)
    await expect
      .poll(() =>
        temperatureCanvas.evaluate((element) => {
          const context = (element as HTMLCanvasElement).getContext('2d')
          if (!context) return 0
          const pixels = context.getImageData(
            0,
            0,
            (element as HTMLCanvasElement).width,
            (element as HTMLCanvasElement).height,
          ).data
          let count = 0
          for (let index = 3; index < pixels.length; index += 4) {
            if (pixels[index] > 0) count += 1
          }
          return count
        }),
      )
      .toBeGreaterThan(1000)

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
    await expect(temperature.locator('.metric-value')).toHaveText('42,8')
    await expect(temperature.locator('.metric-unit')).toHaveText('°C')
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
    await expect(temperature.locator('.metric-value')).toHaveText('42,9')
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
    await expect(page.locator('.toast-error').last()).toContainText(
      'Сервис мониторинга временно недоступен.',
    )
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

  test('ошибка последнего опроса не скрывает свежие показания и не делает их устаревшими', async ({
    page,
  }) => {
    mode = 'fresh-error'
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await expect(page).toHaveURL(/\/monitoring$/)

    const summary = page.locator('.monitor-summary')
    await expect(summary).toHaveClass(/is-ok/)
    await expect(summary).toContainText('Данные актуальны')
    await expect(summary).not.toContainText('Роутер не отвечает')
    await expect(summary).not.toContainText('Данные устарели')
    await expect(page.locator('.metric-card')).toHaveCount(3)
    await expect(
      page.locator('.metric-card[data-metric="cpu_temperature"] .metric-value'),
    ).toHaveText('39,2')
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
      await expect(cards).toHaveCount(3)
      for (let index = 0; index < 3; index += 1) {
        await expect(cards.nth(index).locator('canvas')).toBeVisible()
      }
      const mobileChartHeight = await cards
        .first()
        .locator('.metric-chart')
        .evaluate((element) => element.getBoundingClientRect().height)
      expect(mobileChartHeight).toBeCloseTo(155, 1)

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      )
      expect(overflow).toBeLessThanOrEqual(1)
      await expect(page.getByRole('button', { name: 'Обновить данные мониторинга' })).toBeVisible()
      await expect(page.locator('.range-tabs')).toBeVisible()
      await expect(page.locator('.fans-panel')).toHaveCount(1)
      await expect(page.locator('.fan-row')).toHaveCount(5)
      await screenshot(page, 'monitoring-mobile')

      // Роутер снова отвечает: ручное обновление снимает предупреждение.
      mode = 'ok'
      await page.getByRole('button', { name: 'Обновить данные мониторинга' }).click()
      await expect(summary).toHaveClass(/is-ok/)
      await expect(summary).toContainText('Данные актуальны')
    })
  })
})
