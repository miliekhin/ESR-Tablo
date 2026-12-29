import { expect, test } from '@playwright/test'
import type { Page, Route } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

type RouteRow = {
  id: number
  address_family: 'ipv4' | 'ipv6'
  destination: string
  vrf: string
  route_type:
    | 'gateway'
    | 'interface'
    | 'tunnel'
    | 'blackhole'
    | 'unreachable'
    | 'prohibit'
    | 'load_balance'
  gateway: string
  interface: string
  tunnel: string
  metric: number | null
  track_id: number | null
  name: string
  flags: string[]
  raw: string
  last_seen_at: string
}

type RoutesPayload = {
  router_address: string
  routes: RouteRow[]
  total: number
  scanner: {
    status: 'ok' | 'error' | 'not_configured' | 'unknown'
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
}

const seen = '2026-12-29T10:40:00Z'

const ROUTES: RouteRow[] = [
  {
    id: 1,
    address_family: 'ipv4',
    destination: '0.0.0.0/0',
    vrf: '',
    route_type: 'gateway',
    gateway: '10.7.17.17',
    interface: '',
    tunnel: '',
    metric: null,
    track_id: null,
    name: '',
    flags: [],
    raw: 'ip route 0.0.0.0/0 10.7.17.17',
    last_seen_at: seen,
  },
  {
    id: 2,
    address_family: 'ipv4',
    destination: '10.7.27.0/24',
    vrf: '',
    route_type: 'gateway',
    gateway: '10.7.17.17',
    interface: '',
    tunnel: '',
    metric: 10,
    track_id: 7,
    name: 'office',
    flags: ['resolve', 'bfd'],
    raw: 'ip route 10.7.27.0/24 10.7.17.17 resolve bfd track 7 name office 10',
    last_seen_at: seen,
  },
  {
    id: 3,
    address_family: 'ipv6',
    destination: '2001:db8:10::/48',
    vrf: 'CORE',
    route_type: 'interface',
    gateway: '',
    interface: 'gigabitethernet',
    tunnel: '',
    metric: null,
    track_id: null,
    name: '',
    flags: ['1/0/1'],
    raw: 'ipv6 route vrf CORE 2001:db8:10::/48 interface gigabitethernet 1/0/1',
    last_seen_at: seen,
  },
  {
    id: 4,
    address_family: 'ipv4',
    destination: '192.168.60.0/24',
    vrf: '',
    route_type: 'tunnel',
    gateway: '',
    interface: '',
    tunnel: '3',
    metric: null,
    track_id: null,
    name: '',
    flags: [],
    raw: 'ip route 192.168.60.0/24 tunnel 3',
    last_seen_at: seen,
  },
  {
    id: 5,
    address_family: 'ipv4',
    destination: '198.51.100.0/24',
    vrf: '',
    route_type: 'blackhole',
    gateway: '',
    interface: '',
    tunnel: '',
    metric: null,
    track_id: null,
    name: '',
    flags: [],
    raw: 'ip route 198.51.100.0/24 blackhole',
    last_seen_at: seen,
  },
  {
    id: 6,
    address_family: 'ipv4',
    destination: '192.0.2.0/24',
    vrf: '',
    route_type: 'load_balance',
    gateway: '7',
    interface: '',
    tunnel: '',
    metric: 100,
    track_id: null,
    name: '',
    flags: ['resolve'],
    raw: 'ip route 192.0.2.0/24 wan load-balance rule 7 100',
    last_seen_at: seen,
  },
]

function payload(
  overrides: Partial<RoutesPayload> = {},
  scanner: Partial<RoutesPayload['scanner']> = {},
): RoutesPayload {
  const routes = overrides.routes ?? ROUTES
  return {
    router_address: '10.7.33.254',
    routes,
    total: routes.length,
    scanner: {
      status: 'ok',
      reason: null,
      detail: '',
      last_attempt_at: seen,
      last_success_at: seen,
      interval_seconds: 300,
      auto_sync_enabled: true,
      stale: false,
      routes_found: routes.length,
      added_count: routes.length,
      removed_count: 0,
      ...scanner,
    },
    ...overrides,
  }
}

async function mockRoutes(
  page: Page,
  overview: () => RoutesPayload | 'error',
  onSync?: () => RoutesPayload | 'error',
): Promise<{ overviewCalls: () => number; syncCalls: () => number }> {
  let overviewCalls = 0
  let syncCalls = 0
  await page.route(/\/api\/routes\/overview\/$/, async (route: Route) => {
    overviewCalls += 1
    const result = overview()
    if (result === 'error') {
      await route.fulfill({ status: 500, json: { detail: 'Сервер временно недоступен.' } })
    } else {
      await route.fulfill({ status: 200, json: result })
    }
  })
  await page.route(/\/api\/routes\/sync\/$/, async (route: Route) => {
    syncCalls += 1
    if (route.request().method() !== 'POST') {
      await route.fulfill({ status: 405 })
      return
    }
    const result = onSync ? onSync() : payload()
    if (result === 'error') {
      await route.fulfill({ status: 502, json: { detail: 'Роутер не ответил.' } })
    } else {
      await route.fulfill({ status: 200, json: result })
    }
  })
  return { overviewCalls: () => overviewCalls, syncCalls: () => syncCalls }
}

async function openRoutes(page: Page): Promise<void> {
  await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
  await page.getByRole('link', { name: 'Маршруты', exact: true }).click()
  await expect(page).toHaveURL(/\/routes$/)
  await expect(page.getByRole('heading', { level: 1, name: 'Маршруты' })).toBeVisible()
}

test.describe('Маршруты', () => {
  test('показывает статические IPv4/IPv6-маршруты, их типы и адаптивные карточки', async ({
    page,
  }) => {
    await mockRoutes(page, () => payload())
    await openRoutes(page)

    await expect(page.getByText('Маршруты актуальны')).toBeVisible()
    await expect(page.getByText('Маршрутов: 6')).toBeVisible()
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(6)
    await expect(page.locator('.routes-table tbody')).toContainText('0.0.0.0/0')
    await expect(page.locator('.routes-table tbody')).toContainText('10.7.27.0/24')
    await expect(page.locator('.routes-table tbody')).toContainText('2001:db8:10::/48')
    await expect(page.locator('.routes-table tbody')).toContainText('gigabitethernet 1/0/1')
    await expect(page.locator('.routes-table tbody')).toContainText('туннель 3')
    await expect(page.locator('.routes-table tbody')).toContainText('Балансировка')
    await expect(page.locator('.routes-table tbody')).toContainText('track 7')
    await expect(page.locator('.routes-table tbody')).toContainText('CORE')
    await expect(page.locator('.routes-table tbody')).toContainText('Blackhole')
    await screenshot(page, 'routes-desktop')

    await page.setViewportSize({ width: 390, height: 844 })
    await expect(page.locator('.routes-table-wrap')).toBeHidden()
    await expect(page.locator('.routes-mobile-list .route-mobile-card')).toHaveCount(6)
    await expect(page.locator('.routes-mobile-list')).toContainText('2001:db8:10::/48')
    await expect(page.locator('.routes-mobile-list')).toContainText('CORE')
    await expect
      .poll(() =>
        page.evaluate(() => {
          const content = document.querySelector<HTMLElement>('.routes-page')
          return content ? content.scrollWidth - content.clientWidth : 0
        }),
      )
      .toBeLessThanOrEqual(1)
    await screenshot(page, 'routes-mobile')
  })

  test('показывает предупреждение об устаревшем снимке, не скрывая маршруты', async ({
    page,
  }) => {
    await mockRoutes(page, () => payload({}, { stale: true }))
    await openRoutes(page)

    await expect(page.getByText('Данные о маршрутах устарели')).toBeVisible()
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(6)
    await expect(page.locator('.routes-summary')).toHaveClass(/is-warning/)
  })

  test('показывает ошибку SSH и пустое состояние с переходом в настройки', async ({ page }) => {
    await mockRoutes(page, () =>
      payload(
        { routes: [], total: 0 },
        {
          status: 'not_configured',
          reason: 'ssh_not_configured',
          last_success_at: null,
          last_attempt_at: null,
        },
      ),
    )
    await openRoutes(page)

    await expect(page.getByRole('heading', { name: 'SSH-доступ не настроен' })).toBeVisible()
    await expect(page.locator('.routes-summary')).toHaveClass(/is-warning/)
    await expect(page.getByRole('link', { name: 'Настроить SSH-доступ' })).toHaveAttribute(
      'href',
      '/settings/router',
    )
    await screenshot(page, 'routes-empty')
  })

  test('показывает ошибку загрузки и восстанавливается после повтора', async ({ page }) => {
    let fail = true
    await mockRoutes(page, () => (fail ? 'error' : payload()))
    await openRoutes(page)

    await expect(page.getByRole('heading', { name: 'Не удалось загрузить маршруты' })).toBeVisible()
    await expect(page.locator('.routes-empty.is-error')).toContainText(
      'Сервер временно недоступен.',
    )
    fail = false
    await page.getByRole('button', { name: 'Повторить' }).click()
    await expect(page.getByText('Маршруты актуальны')).toBeVisible()
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(6)
  })

  test('сохраняет маршруты при ошибке фонового обновления и обновляет снимок по кнопке', async ({
    page,
  }) => {
    let call = 0
    const mock = await mockRoutes(page, () => {
      call += 1
      return payload({}, call === 1 ? {} : { stale: true })
    })
    await openRoutes(page)
    await expect(page.getByText('Маршруты актуальны')).toBeVisible()

    await page.getByRole('button', { name: 'Обновить данные о маршрутах', exact: true }).click()
    await expect.poll(() => mock.overviewCalls()).toBeGreaterThanOrEqual(2)
    await expect(page.getByText('Данные о маршрутах устарели')).toBeVisible()
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(6)
  })

  test('администратор синхронизирует маршруты и видит обновлённую таблицу', async ({ page }) => {
    let synced = false
    const mock = await mockRoutes(
      page,
      () =>
        synced
          ? payload(
              {
                routes: [ROUTES[0], { ...ROUTES[1], gateway: '10.7.17.18', raw: 'ip route 10.7.27.0/24 10.7.17.18' }],
                total: 2,
              },
              { added_count: 2, removed_count: 0 },
            )
          : payload({ routes: [], total: 0 }, { status: 'unknown', last_success_at: null }),
      () => {
        synced = true
        return payload({ total: 2, routes: [ROUTES[0], { ...ROUTES[1], gateway: '10.7.17.18' }] })
      },
    )
    await openRoutes(page)
    await expect(page.getByRole('heading', { name: 'Маршруты ещё не загружены' })).toBeVisible()

    const button = page.getByRole('button', { name: 'Синхронизировать', exact: true })
    await button.click()
    await expect(page.getByText('Маршруты синхронизированы. Найдено маршрутов: 2.')).toBeVisible()
    expect(mock.syncCalls()).toBe(1)
    await expect(page.getByText('Маршруты актуальны')).toBeVisible()
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(2)
    await expect(page.locator('.routes-table tbody')).toContainText('10.7.17.18')
  })
})
