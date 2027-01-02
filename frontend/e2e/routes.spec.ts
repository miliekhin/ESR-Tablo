import { expect, test } from '@playwright/test'
import type { Page, Route } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

type RouteRow = {
  id: number
  address_family: 'ipv4' | 'ipv6'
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
    route_code: 'S',
    fib: true,
    admin_distance: 1,
    metrics: [0],
    protocol: 'static',
    origin_updated: '2026-12-26',
    origin_from: '',
    origin_peer: '',
    gateway: '92.242.126.129',
    interface: 'gi1/0/1',
    description: 'Основной маршрут в интернет',
    is_static: true,
    raw: 'S * 0.0.0.0/0 [1/0] via 92.242.126.129 on gi1/0/1 [static 2026-12-26]',
    last_seen_at: seen,
  },
  {
    id: 2,
    address_family: 'ipv4',
    destination: '172.18.1.0/30',
    vrf: '',
    route_code: 'O E2',
    fib: true,
    admin_distance: 150,
    metrics: [1000, 10000],
    protocol: 'ospf120',
    origin_updated: '2026-12-23',
    origin_from: '1.1.1.1',
    origin_peer: '1.1.1.1',
    gateway: '10.1.0.6',
    interface: 'gre 1',
    description: '',
    is_static: false,
    raw: 'O E2 * 172.18.1.0/30 [150/1000/10000] via 10.1.0.6 on gre 1 [ospf120 2026-12-23 from 1.1.1.1] (1.1.1.1)',
    last_seen_at: seen,
  },
  {
    id: 3,
    address_family: 'ipv4',
    destination: '10.255.255.13/32',
    vrf: '',
    route_code: 'H',
    fib: true,
    admin_distance: 20,
    metrics: [0],
    protocol: 'nhrp',
    origin_updated: '2026-12-22',
    origin_from: '',
    origin_peer: '',
    gateway: '',
    interface: 'gre 2',
    description: '',
    is_static: false,
    raw: 'H * 10.255.255.13/32 [20/0] dev gre 2 [nhrp 2026-12-22]',
    last_seen_at: seen,
  },
  {
    id: 4,
    address_family: 'ipv4',
    destination: '91.201.177.88/30',
    vrf: '',
    route_code: 'C',
    fib: true,
    admin_distance: 0,
    metrics: [0],
    protocol: 'direct',
    origin_updated: '2026-12-21',
    origin_from: '',
    origin_peer: '',
    gateway: '',
    interface: 'gi1/0/3.4',
    description: '',
    is_static: false,
    raw: 'C * 91.201.177.88/30 [0/0] dev gi1/0/3.4 [direct 2026-12-21]',
    last_seen_at: seen,
  },
  {
    id: 5,
    address_family: 'ipv4',
    destination: '10.7.33.0/24',
    vrf: '',
    route_code: 'S',
    fib: false,
    admin_distance: 1,
    metrics: [0],
    protocol: 'static',
    origin_updated: '07:45:35',
    origin_from: '',
    origin_peer: '',
    gateway: '',
    interface: 'l2tp_0_0',
    description: 'Резервный маршрут',
    is_static: true,
    raw: 'S 10.7.33.0/24 [1/0] dev l2tp_0_0 [static 07:45:35]',
    last_seen_at: seen,
  },
  {
    id: 6,
    address_family: 'ipv4',
    destination: '10.7.28.112/28',
    vrf: '',
    route_code: 'S',
    fib: true,
    admin_distance: 1,
    metrics: [0],
    protocol: 'static',
    origin_updated: '2026-12-26',
    origin_from: '',
    origin_peer: '',
    gateway: '10.255.255.18',
    interface: 'gre 2',
    description: '',
    is_static: true,
    raw: 'S * 10.7.28.112/28 [1/0] via 10.255.255.18 on gre 2 [static 2026-12-26]',
    last_seen_at: seen,
  },
  {
    id: 7,
    address_family: 'ipv6',
    destination: '2001:db8:10::/48',
    vrf: '',
    route_code: 'S',
    fib: true,
    admin_distance: 1,
    metrics: [0],
    protocol: 'static',
    origin_updated: '2026-12-26',
    origin_from: '',
    origin_peer: '',
    gateway: '2001:db8::1',
    interface: 'gi1/0/1',
    description: '',
    is_static: true,
    raw: 'S * 2001:db8:10::/48 [1/0] via 2001:db8::1 on gi1/0/1 [static 2026-12-26]',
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
  test('показывает все поля маршрутов из show ip route all и адаптивные карточки', async ({
    page,
  }) => {
    await mockRoutes(page, () => payload())
    await openRoutes(page)

    await expect(page.getByText('Маршруты актуальны')).toBeVisible()
    await expect(page.getByText('Показано: 7 из 7')).toBeVisible()
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(7)
    await expect(page.locator('.routes-table thead th')).toHaveCount(10)
    await expect(page.locator('.routes-table thead')).toContainText('Действия')
    const headerActions = page.locator('.page-actions')
    await expect(headerActions.getByRole('button')).toHaveCount(1)
    await expect(
      headerActions.getByRole('button', { name: 'Обновить', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Синхронизировать', exact: true }),
    ).toHaveCount(0)
    const table = page.locator('.routes-table tbody')
    await expect(table).toContainText('0.0.0.0/0')
    await expect(table).toContainText('172.18.1.0/30')
    await expect(table).toContainText('2001:db8:10::/48')
    await expect(table).toContainText('O E2')
    await expect(table).toContainText('ospf120')
    await expect(table).toContainText('from 1.1.1.1 (1.1.1.1)')
    await expect(table).toContainText('1000 / 10000')
    await expect(table).toContainText('150')
    await expect(table).toContainText('07:45:35')
    await expect(table).toContainText('l2tp_0_0')
    await expect(table).toContainText('gi1/0/3.4')
    await expect(table).toContainText('Основной маршрут в интернет')
    await expect(table.locator('.fib-mark.is-on')).toHaveCount(6)
    await expect(table.locator('.fib-mark.is-off')).toHaveCount(1)
    await expect(table.locator('.fib-mark.is-on svg')).toHaveCount(6)
    await expect(table.locator('.fib-mark.is-off svg')).toHaveCount(0)
    await expect(table.locator('.fib-mark.is-off')).toHaveText('—')
    await expect(table.locator('.fib-mark.is-on').first()).toHaveAttribute(
      'aria-label',
      'Маршрут установлен в FIB',
    )
    await expect(table.locator('.fib-mark.is-off')).toHaveAttribute(
      'aria-label',
      'Маршрут не установлен в FIB',
    )
    const tableTextColor = await table.locator('tr').first().locator('td').nth(1).evaluate(
      (element) => getComputedStyle(element).color,
    )
    for (const state of ['is-on', 'is-off']) {
      const markStyle = await table.locator(`.fib-mark.${state}`).first().evaluate((element) => {
        const style = getComputedStyle(element)
        return {
          color: style.color,
          background: style.backgroundColor,
          borderWidth: style.borderTopWidth,
        }
      })
      expect(markStyle.color).toBe(tableTextColor)
      expect(markStyle.background).toBe('rgba(0, 0, 0, 0)')
      expect(markStyle.borderWidth).toBe('0px')
    }
    await screenshot(page, 'routes-desktop')

    await page.setViewportSize({ width: 390, height: 844 })
    await expect(page.locator('.routes-table-wrap')).toBeHidden()
    await expect(page.locator('.routes-mobile-list .route-mobile-card')).toHaveCount(7)
    await expect(page.locator('.routes-mobile-list')).toContainText('2001:db8:10::/48')
    await expect(page.locator('.routes-mobile-list')).toContainText('ospf120')
    await expect(page.locator('.routes-mobile-list')).toContainText('1000 / 10000')
    await expect(page.locator('.routes-mobile-list')).toContainText('Основной маршрут в интернет')
    await expect(page.locator('.routes-mobile-list .fib-inline.is-on')).toHaveCount(6)
    await expect(page.locator('.routes-mobile-list .fib-inline.is-off')).toHaveCount(1)
    await expect(page.locator('.routes-mobile-list .fib-inline.is-off')).toHaveText('—')
    await expect(page.locator('.routes-mobile-list .fib-inline.is-off svg')).toHaveCount(0)
    await expect(page.locator('.routes-mobile-list .fib-inline.is-on').first()).toContainText('Да')
    const mobileTextColor = await page
      .locator('.routes-mobile-list .route-mobile-grid dd')
      .first()
      .evaluate((element) => getComputedStyle(element).color)
    for (const state of ['is-on', 'is-off']) {
      const markColor = await page
        .locator(`.routes-mobile-list .fib-inline.${state}`)
        .first()
        .evaluate((element) => getComputedStyle(element).color)
      expect(markColor).toBe(mobileTextColor)
    }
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

  test('переносит длинное описание по словам в первой колонке', async ({ page }) => {
    const longDescription =
      'Основной маршрут в интернет через резервного провайдера для офисов и удалённых сотрудников'
    const routes = ROUTES.map((route) =>
      route.id === 1 ? { ...route, description: longDescription } : route,
    )
    await mockRoutes(page, () => payload({ routes }))
    await openRoutes(page)

    const description = page.locator('.routes-table tbody tr').first().locator('.route-description')
    await expect(description).toHaveText(longDescription)
    const layout = await description.evaluate((element) => {
      const style = getComputedStyle(element)
      const range = document.createRange()
      range.selectNodeContents(element)
      const lines = new Set(
        Array.from(range.getClientRects()).map((rect) => Math.round(rect.top)),
      ).size
      return {
        whiteSpace: style.whiteSpace,
        overflowWrap: style.overflowWrap,
        wordBreak: style.wordBreak,
        lines,
        scrollWidth: element.scrollWidth,
        clientWidth: element.clientWidth,
      }
    })
    expect(layout.whiteSpace).toBe('normal')
    expect(layout.overflowWrap).toBe('break-word')
    expect(layout.wordBreak).toBe('normal')
    expect(layout.lines).toBeGreaterThan(1)
    expect(layout.scrollWidth).toBeLessThanOrEqual(layout.clientWidth + 1)
  })

  test('сортирует таблицу по столбцам и показывает направление сортировки', async ({ page }) => {
    await mockRoutes(page, () => payload())
    await openRoutes(page)

    const firstDestination = page.locator('.routes-table tbody tr').first().locator('.route-destination-value')
    const adButton = page.getByRole('button', { name: 'Сортировать по столбцу «AD»', exact: true })
    const adHeader = page.locator('.routes-table thead th.route-col-admin')

    await adButton.click()
    await expect(adHeader).toHaveAttribute('aria-sort', 'ascending')
    await expect(firstDestination).toHaveText('91.201.177.88/30')

    await adButton.click()
    await expect(adHeader).toHaveAttribute('aria-sort', 'descending')
    await expect(firstDestination).toHaveText('172.18.1.0/30')

    await page.getByRole('button', { name: 'Сортировать по столбцу «FIB»', exact: true }).click()
    await expect(firstDestination).toHaveText('10.7.33.0/24')

    await page.getByRole('button', { name: 'Сортировать по столбцу «Протокол»', exact: true }).click()
    await expect(firstDestination).toHaveText('91.201.177.88/30')
  })

  test('показывает предупреждение об устаревшем снимке, не скрывая маршруты', async ({
    page,
  }) => {
    await mockRoutes(page, () => payload({}, { stale: true }))
    await openRoutes(page)

    await expect(page.getByText('Данные о маршрутах устарели')).toBeVisible()
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(7)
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
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(7)
  })

  test('кнопка «Обновить» в шапке синхронизирует конфигурацию роутера', async ({ page }) => {
    const mock = await mockRoutes(
      page,
      () => payload(),
      () => payload({}, { added_count: 1, removed_count: 0 }),
    )
    await openRoutes(page)

    const headerActions = page.locator('.page-actions')
    await expect(headerActions.getByRole('button')).toHaveCount(1)
    const button = headerActions.getByRole('button', { name: 'Обновить', exact: true })
    await expect(button).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Синхронизировать', exact: true }),
    ).toHaveCount(0)
    const overviewBefore = mock.overviewCalls()

    await button.click()
    await expect(
      page.getByText('Маршруты синхронизированы. Найдено маршрутов: 7.'),
    ).toBeVisible()
    expect(mock.syncCalls()).toBe(1)
    expect(mock.overviewCalls()).toBe(overviewBefore)
    await expect(button).toContainText('Обновить')
  })

  test('администратор синхронизирует маршруты и видит обновлённую таблицу', async ({ page }) => {
    let synced = false
    const mock = await mockRoutes(
      page,
      () =>
        synced
          ? payload(
              {
                routes: [ROUTES[0], { ...ROUTES[1], gateway: '10.1.0.7', raw: 'O E2 * 172.18.1.0/30 [150/1000/10000] via 10.1.0.7 on gre 1 [ospf120 2026-12-23 from 1.1.1.1] (1.1.1.1)' }],
                total: 2,
              },
              { added_count: 2, removed_count: 0 },
            )
          : payload({ routes: [], total: 0 }, { status: 'unknown', last_success_at: null }),
      () => {
        synced = true
        return payload({ total: 2, routes: [ROUTES[0], { ...ROUTES[1], gateway: '10.1.0.7' }] })
      },
    )
    await openRoutes(page)
    await expect(page.getByRole('heading', { name: 'Маршруты ещё не загружены' })).toBeVisible()

    const button = page.getByRole('button', { name: 'Обновить', exact: true })
    await button.click()
    await expect(page.getByText('Маршруты синхронизированы. Найдено маршрутов: 2.')).toBeVisible()
    expect(mock.syncCalls()).toBe(1)
    await expect(page.getByText('Маршруты актуальны')).toBeVisible()
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(2)
    await expect(page.locator('.routes-table tbody')).toContainText('10.1.0.7')
  })

  test('редактирует описание только у статических маршрутов', async ({ page }) => {
    const routes = ROUTES.map((route) => ({ ...route }))
    let patched: { id: number; description: string } | null = null
    await mockRoutes(page, () => payload({ routes }))
    await page.route(/\/api\/routes\/\d+\/$/, async (route) => {
      const request = route.request()
      const id = Number(new URL(request.url()).pathname.split('/').filter(Boolean).pop())
      if (request.method() !== 'PATCH') {
        await route.fulfill({ status: 405 })
        return
      }
      const body = request.postDataJSON() as { description: string }
      patched = { id, description: body.description }
      const target = routes.find((item) => item.id === id)
      if (target) target.description = body.description
      await route.fulfill({ status: 200, json: { id, description: body.description } })
    })

    await openRoutes(page)
    await expect(page.getByRole('button', { name: /Редактировать описание маршрута/ })).toHaveCount(4)
    await expect(page.getByRole('button', { name: /Удалить статический маршрут/ })).toHaveCount(4)
    await expect(
      page.getByRole('button', { name: 'Редактировать описание маршрута 172.18.1.0/30' }),
    ).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: 'Удалить статический маршрут 172.18.1.0/30' }),
    ).toHaveCount(0)

    const editButton = page.getByRole('button', {
      name: 'Редактировать описание маршрута 0.0.0.0/0',
    })
    const placement = await editButton.evaluate((button) => {
      const cell = button.closest('td')!
      const row = cell.parentElement!
      const actionCell = row.querySelector('.route-actions-cell')
      const cellRect = cell.getBoundingClientRect()
      const buttonRect = button.getBoundingClientRect()
      return {
        isFirstCell: cell === row.querySelector('td'),
        inActionCell: actionCell?.contains(button) ?? false,
        actionEditButtons:
          actionCell?.querySelectorAll('button[aria-label^="Редактировать описание"]').length ?? 0,
        rightGap: cellRect.right - buttonRect.right,
      }
    })
    expect(placement.isFirstCell).toBe(true)
    expect(placement.inActionCell).toBe(false)
    expect(placement.actionEditButtons).toBe(0)
    expect(placement.rightGap).toBeGreaterThanOrEqual(0)
    expect(placement.rightGap).toBeLessThanOrEqual(30)

    await editButton.click()
    const dialog = page.getByRole('dialog', { name: 'Описание маршрута' })
    await expect(dialog).toBeVisible()
    const input = dialog.locator('#route-description')
    await expect(input).toHaveValue('Основной маршрут в интернет')
    await expect(input).toBeFocused()
    await input.fill('  Главный шлюз в интернет  ')
    await screenshot(page, 'routes-description-edit')
    await dialog.getByRole('button', { name: 'Сохранить', exact: true }).click()

    await expect(dialog).toBeHidden()
    expect(patched).toEqual({ id: 1, description: 'Главный шлюз в интернет' })
    await expect(page.locator('.routes-table tbody tr').first()).toContainText(
      'Главный шлюз в интернет',
    )
    await expect(page.getByText('Описание маршрута 0.0.0.0/0 сохранено.')).toBeVisible()
  })

  test('оставляет окно описания открытым при ошибке сохранения', async ({ page }) => {
    await mockRoutes(page, () => payload())
    await page.route(/\/api\/routes\/\d+\/$/, async (route) => {
      await route.fulfill({
        status: 502,
        json: { detail: 'Роутер отклонил изменения.' },
      })
    })
    await openRoutes(page)
    await page
      .getByRole('button', { name: 'Редактировать описание маршрута 10.7.28.112/28' })
      .click()
    const dialog = page.getByRole('dialog', { name: 'Описание маршрута' })
    await dialog.locator('#route-description').fill('Новое описание')
    await dialog.getByRole('button', { name: 'Сохранить', exact: true }).click()

    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('alert')).toContainText('Роутер отклонил изменения.')
    await expect(dialog.locator('#route-description')).toHaveValue('Новое описание')
    await expect(page.locator('.routes-table tbody')).not.toContainText('Новое описание')
  })

  test('удаляет статический маршрут только после подтверждения', async ({ page }) => {
    const routes = ROUTES.map((route) => ({ ...route }))
    let deleteCalls = 0
    await mockRoutes(page, () => payload({ routes }))
    await page.route(/\/api\/routes\/\d+\/$/, async (route) => {
      const request = route.request()
      if (request.method() !== 'DELETE') {
        await route.fulfill({ status: 405 })
        return
      }
      deleteCalls += 1
      const id = Number(new URL(request.url()).pathname.split('/').filter(Boolean).pop())
      const at = routes.findIndex((item) => item.id === id)
      if (at >= 0) routes.splice(at, 1)
      await route.fulfill({ status: 200, json: payload({ routes, total: routes.length }) })
    })

    await openRoutes(page)
    await page
      .getByRole('button', { name: 'Удалить статический маршрут 10.7.33.0/24' })
      .click()
    const confirm = page.getByRole('dialog', { name: 'Удалить статический маршрут?' })
    await expect(confirm).toContainText('10.7.33.0/24')
    await expect(confirm).toContainText('удалён из running-config')
    expect(deleteCalls).toBe(0)
    await screenshot(page, 'routes-delete-confirm')
    await confirm.getByRole('button', { name: 'Удалить маршрут', exact: true }).click()

    await expect(confirm).toBeHidden()
    expect(deleteCalls).toBe(1)
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(6)
    await expect(page.locator('.routes-table tbody')).not.toContainText('10.7.33.0/24')
    await expect(page.getByText('Статический маршрут 10.7.33.0/24 удалён.')).toBeVisible()
  })

  test('показывает ошибку удаления и оставляет маршрут в таблице', async ({ page }) => {
    await mockRoutes(page, () => payload())
    await page.route(/\/api\/routes\/\d+\/$/, async (route) => {
      await route.fulfill({
        status: 502,
        json: { detail: 'Команда отклонена роутером.' },
      })
    })
    await openRoutes(page)
    await page
      .getByRole('button', { name: 'Удалить статический маршрут 10.7.28.112/28' })
      .click()
    const confirm = page.getByRole('dialog', { name: 'Удалить статический маршрут?' })
    await confirm.getByRole('button', { name: 'Удалить маршрут', exact: true }).click()

    await expect(confirm).toBeVisible()
    await expect(confirm.getByRole('alert')).toContainText('Команда отклонена роутером.')
    await expect(page.locator('.routes-table tbody tr')).toHaveCount(7)
    await expect(page.locator('.routes-table tbody')).toContainText('10.7.28.112/28')
  })
})
