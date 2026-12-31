import { expect, test } from '@playwright/test'
import type { APIRequestContext, Page } from '@playwright/test'

import {
  BASE_URL,
  QA_PREFIX,
  ROOT_LOGIN,
  ROOT_PASSWORD,
  apiLogin,
  cleanupTestUsers,
  csrfToken,
  loginAs,
  logoutViaUi,
  screenshot,
} from './support'

const ROUTER_URL = '/api/settings/router/'
const ROUTER_AVAILABILITY_URL = '/api/settings/router/availability/'
const SNMP_AVAILABILITY_URL = '/api/settings/router/snmp-availability/'
const SSH_AVAILABILITY_URL = '/api/settings/router/ssh-availability/'
const USER_PASSWORD = 'Tablo-QA-2026!'
const VIEWER_NAME = 'QA Просмотр роутера'
const VIEWER_EMAIL = `${QA_PREFIX}router-viewer@example.test`
const SNMP_USER = 'qa-snmp-user'
const SNMP_PASSWORD = 'Qa-Snmp-2026!'
const SSH_USER = 'qa-ssh-admin'
const SSH_PASSWORD = 'Qa-Ssh-2026!'
const CHECK_ADDRESS = '192.168.10.20'
const ADMIN_PASSWORD = 'Tablo-QA-Admin-2026!'
const ADMIN_NAME = 'QA Второй Администратор'
const ADMIN_EMAIL = `${QA_PREFIX}router-admin@example.test`
const ACCESS_CHECK_IDLE_TEXT = 'После ввода данных будет выполнена проверка доступа'

type RouterSettings = {
  address: string
  snmp_username: string
  snmp_password: string
  ssh_username: string
  ssh_password: string
  auto_sync_enabled: boolean
  auto_sync_interval_minutes: number
  updated_at: string
}
type SnmpCheckRequest = { address: string; snmp_username: string; snmp_password?: string }
type SshCheckRequest = { address: string; ssh_username: string; ssh_password?: string }

let api: APIRequestContext
let originalAddress = ''
let originalSettings: RouterSettings
let availabilityMode: 'available' | 'unavailable' = 'available'
let availabilityRequests: string[] = []
let snmpMode: 'available' | 'auth' | 'timeout' = 'available'
let snmpRequests: SnmpCheckRequest[] = []
let sshMode: 'available' | 'auth' | 'timeout' = 'available'
let sshRequests: SshCheckRequest[] = []

async function readRouterSettings(apiContext: APIRequestContext): Promise<RouterSettings> {
  const response = await apiContext.get(ROUTER_URL)
  expect(response.status(), await response.text()).toBe(200)
  return ((await response.json()) as { router: RouterSettings }).router
}

async function readAddress(apiContext: APIRequestContext): Promise<string> {
  return (await readRouterSettings(apiContext)).address
}

async function saveSettings(
  apiContext: APIRequestContext,
  data: {
    address: string
    snmp_username?: string
    snmp_password?: string
    ssh_username?: string
    ssh_password?: string
    auto_sync_enabled?: boolean
    auto_sync_interval_minutes?: number
  },
): Promise<void> {
  const response = await apiContext.fetch(ROUTER_URL, {
    method: 'PATCH',
    data,
    headers: { 'X-CSRFToken': await csrfToken(apiContext), Origin: BASE_URL },
  })
  expect(response.status(), await response.text()).toBe(200)
}

async function clearTestCredentials(apiContext: APIRequestContext): Promise<void> {
  // Сценарии ожидают пустые SNMP/SSH-данные; исходные значения возвращает afterAll.
  await saveSettings(apiContext, {
    address: originalAddress,
    snmp_username: '',
    snmp_password: '',
    ssh_username: '',
    ssh_password: '',
    auto_sync_enabled: originalSettings.auto_sync_enabled,
    auto_sync_interval_minutes: originalSettings.auto_sync_interval_minutes,
  })
}

async function restoreOriginalSettings(apiContext: APIRequestContext): Promise<void> {
  await saveSettings(apiContext, originalSettings)
}

function saveButton(page: Page) {
  return page.locator('header.topbar').getByRole('button', { name: 'Применить', exact: true })
}

function cancelButton(page: Page) {
  return page.locator('header.topbar').getByRole('button', { name: 'Отменить', exact: true })
}

function statusLine(page: Page) {
  return page.locator('.router-status')
}

function snmpStatusLine(page: Page) {
  return page.locator('.snmp-status')
}

function sshStatusLine(page: Page) {
  return page.locator('.ssh-status')
}

function normalizeMockAddress(value: string): string {
  return value.trim().replace(/\.$/, '').toLowerCase()
}

function looksInvalidMockAddress(value: string): boolean {
  const trimmed = value.trim()
  return trimmed.includes('://') || /[\s/]/.test(trimmed) || trimmed.length > 253
}

async function installAvailabilityRoute(page: Page): Promise<void> {
  await page.route('**/api/settings/router/availability/**', async (route) => {
    const raw = new URL(route.request().url()).searchParams.get('address') ?? ''
    availabilityRequests.push(raw)

    if (looksInvalidMockAddress(raw)) {
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ address: ['Укажите корректное имя хоста или ip-адрес.'] }),
      })
      return
    }

    const address = normalizeMockAddress(raw)
    const available = Boolean(address) && availabilityMode === 'available'
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify({
        available,
        router_address: address,
        ping_source: '172.18.0.2',
        reason: !address ? 'not_configured' : available ? 'reachable' : 'unreachable',
        checked_at: new Date().toISOString(),
      }),
    })
  })
}

async function installSnmpAvailabilityRoute(page: Page): Promise<void> {
  await page.route('**/api/settings/router/snmp-availability/**', async (route) => {
    const body = route.request().postDataJSON() as SnmpCheckRequest
    snmpRequests.push(body)

    const available = snmpMode === 'available'
    const reason = available
      ? 'reachable'
      : snmpMode === 'auth'
        ? 'authentication_failed'
        : 'timeout'
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        available,
        router_address: body.address,
        snmp_username: body.snmp_username,
        reason,
        checked_at: new Date().toISOString(),
      }),
    })
  })
}

async function installSshAvailabilityRoute(page: Page): Promise<void> {
  await page.route('**/api/settings/router/ssh-availability/**', async (route) => {
    const body = route.request().postDataJSON() as SshCheckRequest
    sshRequests.push(body)

    const available = sshMode === 'available'
    const reason = available
      ? 'reachable'
      : sshMode === 'auth'
        ? 'authentication_failed'
        : 'timeout'
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'Cache-Control': 'no-store' },
      body: JSON.stringify({
        available,
        router_address: body.address,
        ssh_username: body.ssh_username,
        reason,
        checked_at: new Date().toISOString(),
      }),
    })
  })
}

test.describe.configure({ mode: 'serial' })

test.describe('Настройки роутера', () => {
  test.beforeAll(async ({ playwright }) => {
    api = await playwright.request.newContext({ baseURL: BASE_URL })
    await cleanupTestUsers(api)
    const initial = await readRouterSettings(api)
    originalAddress = initial.address
    originalSettings = initial
  })

  test.beforeEach(async ({ page }) => {
    // Каждый сценарий начинается с исходного адреса и пустых SNMP/SSH-учётных данных.
    availabilityMode = 'available'
    availabilityRequests = []
    snmpMode = 'available'
    snmpRequests = []
    sshMode = 'available'
    sshRequests = []
    await installAvailabilityRoute(page)
    await installSnmpAvailabilityRoute(page)
    await installSshAvailabilityRoute(page)
    await clearTestCredentials(api)
  })

  test.afterAll(async () => {
    try {
      if (api) {
        await restoreOriginalSettings(api)
        await cleanupTestUsers(api)
      }
    } finally {
      await api?.dispose()
    }
  })

  test('администратор указывает адрес, видит ошибку сервера и сохраняет нормализованное значение', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const sidebar = page.locator('aside.sidebar')
    const settingsButton = sidebar.getByRole('button', { name: 'Настройки', exact: true })
    await expect(settingsButton).toHaveAttribute('aria-expanded', 'true')
    const routerLink = sidebar.getByRole('link', { name: 'Роутер', exact: true })
    await expect(routerLink).toBeVisible()
    await routerLink.click()

    await expect(page).toHaveURL(/\/settings\/router$/)
    await expect(page).toHaveTitle('Роутер — ESR-3250 Табло')
    await expect(page.getByRole('heading', { level: 1, name: 'Роутер' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Параметры подключения' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Доступ к SNMP-серверу' })).toBeVisible()
    await expect(
      page.getByRole('heading', { name: 'Административная учётная запись' }),
    ).toBeVisible()
    await expect(page.locator('.router-layout')).toHaveCSS('display', 'grid')
    for (const selector of ['.connection-card', '.snmp-block', '.ssh-block', '.sync-block']) {
      await expect(page.locator(`.router-layout > ${selector}`)).toBeVisible()
    }
    const connectionBox = await page.locator('.connection-card').boundingBox()
    const snmpBox = await page.locator('.snmp-block').boundingBox()
    const sshBox = await page.locator('.ssh-block').boundingBox()
    const syncBox = await page.locator('.sync-block').boundingBox()
    expect(connectionBox && snmpBox && sshBox && syncBox).toBeTruthy()
    expect(Math.abs(connectionBox!.x - sshBox!.x)).toBeLessThan(2)
    expect(Math.abs(snmpBox!.x - syncBox!.x)).toBeLessThan(2)
    expect(snmpBox!.x).toBeGreaterThan(connectionBox!.x + 100)
    expect(Math.abs(connectionBox!.y - snmpBox!.y)).toBeLessThan(2)
    expect(Math.abs(sshBox!.y - syncBox!.y)).toBeLessThan(2)
    expect(sshBox!.y).toBeGreaterThan(connectionBox!.y + 100)
    await expect(settingsButton).toHaveAttribute('aria-expanded', 'true')
    await expect(routerLink).toHaveAttribute('aria-current', 'page')
    await expect(sidebar.getByRole('link', { name: 'Пользователи', exact: true })).not.toHaveAttribute(
      'aria-current',
      'page',
    )

    const input = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
    const snmpUsername = page.getByLabel('Логин SNMP', { exact: true })
    const snmpPassword = page.getByLabel('Пароль SNMP', { exact: true })
    const sshUsername = page.getByLabel('Логин', { exact: true })
    const sshPassword = page.getByLabel('Пароль', { exact: true })
    await expect(input).toBeVisible()
    await expect(input).toHaveValue(originalAddress)
    await expect(input).toHaveAttribute('placeholder', '192.168.1.1 или router.local')
    await expect(snmpUsername).toHaveValue('')
    await expect(snmpPassword).toHaveValue('')
    await expect(snmpPassword).toHaveAttribute('type', 'password')
    await expect(snmpUsername).toHaveAttribute('placeholder', 'Введите логин')
    await expect(snmpPassword).toHaveAttribute('placeholder', 'Введите пароль')
    await expect(sshUsername).toHaveValue('')
    await expect(sshUsername).toHaveAttribute('placeholder', 'Введите логин')
    await expect(sshPassword).toHaveValue('')
    await expect(sshPassword).toHaveAttribute('type', 'password')
    await expect(sshPassword).toHaveAttribute('placeholder', 'Введите пароль')
    await expect(saveButton(page)).toHaveCount(0)
    await expect(cancelButton(page)).toHaveCount(0)
    await expect(page.locator('.card-loading')).toHaveCount(0)
    await expect(page.locator('.router-availability')).toHaveCount(0)
    await expect(page.locator('.router-art')).toHaveCount(0)
    await expect(page.getByRole('heading', { name: 'Проверка доступности' })).toHaveCount(0)
    await expect(snmpStatusLine(page)).toHaveAttribute('data-state', 'idle')
    await expect(sshStatusLine(page)).toHaveAttribute('data-state', 'idle')
    await expect(snmpStatusLine(page)).toContainText(ACCESS_CHECK_IDLE_TEXT)
    await expect(sshStatusLine(page)).toContainText(ACCESS_CHECK_IDLE_TEXT)
    await expect(page.locator('#router-snmp-password-hint')).toHaveText(
      'Один пароль используется для аутентификации и шифрования.',
    )
    await expect(page.locator('#router-ssh-password-hint')).toHaveText(
      'Пароль используется только для проверки SSH-доступа к роутеру.',
    )

    // Некорректный адрес отклоняет backend, ошибка показывается у поля.
    await input.fill('http://192.168.1.1')
    await expect(saveButton(page)).toBeVisible()
    await expect(cancelButton(page)).toBeVisible()
    const cancelBox = await cancelButton(page).boundingBox()
    const applyBox = await saveButton(page).boundingBox()
    expect(cancelBox!.y).toBe(applyBox!.y)
    expect(cancelBox!.x + cancelBox!.width).toBeLessThan(applyBox!.x)
    const invalidResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await invalidResponse).status()).toBe(400)
    const addressError = page.locator('#router-address-error')
    await expect(addressError).toContainText('Укажите корректное имя хоста или ip-адрес')
    await expect(page.locator('.toast-error').last()).toContainText(
      'Укажите корректное имя хоста или ip-адрес',
    )
    await expect(input).toHaveAttribute('aria-invalid', 'true')
    await expect(input).toHaveValue('http://192.168.1.1')
    expect(await readAddress(api)).toBe(originalAddress)

    // Успешное сохранение IPv4: значение остаётся после перезагрузки.
    await input.fill('192.168.10.20')
    await expect(addressError).toHaveCount(0)
    const ipv4Response = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await ipv4Response).status()).toBe(200)
    await expect(page.locator('.toast-info').last()).toContainText(
      'Настройки роутера сохранены.',
    )
    await expect(input).toHaveValue('192.168.10.20')
    await expect(page.locator('.change-note')).toContainText('Настройки сохранены')
    await expect(saveButton(page)).toHaveCount(0)
    await expect(cancelButton(page)).toHaveCount(0)
    expect(await readAddress(api)).toBe('192.168.10.20')
    const availabilityStatus = statusLine(page)
    await expect(availabilityStatus).toHaveAttribute('data-state', 'available')
    await expect(availabilityStatus).toContainText(
      'Роутер доступен: 192.168.10.20. Источник ping: 172.18.0.2',
    )

    await page.reload()
    await expect(input).toHaveValue('192.168.10.20')
    expect(await readAddress(api)).toBe('192.168.10.20')

    // Имя хоста приводится к нижнему регистру и сохраняется без конечной точки.
    await input.fill('  ESR-3250.Lab.Example.  ')
    const hostnameResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await hostnameResponse).status()).toBe(200)
    await expect(input).toHaveValue('esr-3250.lab.example')
    await expect(saveButton(page)).toHaveCount(0)
    expect(await readAddress(api)).toBe('esr-3250.lab.example')
    await expect(availabilityStatus).toHaveAttribute('data-state', 'available')
    await expect(availabilityStatus).toContainText(
      'Роутер доступен: esr-3250.lab.example. Источник ping: 172.18.0.2',
    )

    // Пустое значение допустимо и сбрасывает настроенный адрес.
    await input.fill('')
    await expect(saveButton(page)).toBeVisible()
    const clearResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await clearResponse).status()).toBe(200)
    await expect(input).toHaveValue('')
    await expect(page.locator('.change-note')).toContainText('Настройки ещё не заданы')
    await expect(saveButton(page)).toHaveCount(0)
    expect(await readAddress(api)).toBe('')
    await expect(availabilityStatus).toHaveCount(0)
    await expect(snmpStatusLine(page)).toContainText(
      'Укажите адрес роутера, чтобы проверить SNMP-сервер.',
    )
    await expect(sshStatusLine(page)).toContainText(
      'Укажите адрес роутера, чтобы проверить SSH-доступ.',
    )
    expect(availabilityRequests.every(Boolean)).toBe(true)
  })

  test('проверяет доступность введённого адреса до сохранения и обновляет статус по таймеру', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const sidebar = page.locator('aside.sidebar')
    await sidebar.getByRole('link', { name: 'Роутер', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/router$/)

    const input = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
    const availabilityStatus = statusLine(page)
    await expect(input).toHaveValue(originalAddress)
    if (originalAddress) {
      await expect(availabilityStatus).toHaveAttribute('data-state', 'available')
    } else {
      await expect(availabilityStatus).toHaveCount(0)
    }

    // Пустой адрес не проверяется.
    await input.fill('')
    await expect(availabilityStatus).toHaveCount(0)
    const requestsWithEmptyField = availabilityRequests.length
    await page.waitForTimeout(700)
    expect(availabilityRequests).toHaveLength(requestsWithEmptyField)

    // Проверяется именно введённый адрес, ещё до нажатия «Применить».
    availabilityMode = 'unavailable'
    await input.fill('192.168.10.20')
    await expect(availabilityStatus).toHaveAttribute('data-state', 'unavailable')
    await expect(availabilityStatus).toContainText(
      'Роутер недоступен: 192.168.10.20. Источник ping: 172.18.0.2',
    )
    await expect(saveButton(page)).toBeVisible()
    expect(await readAddress(api)).toBe(originalAddress)

    // Следующий автоматический опрос подхватывает смену состояния роутера.
    availabilityMode = 'available'
    await expect(availabilityStatus).toHaveAttribute('data-state', 'available', {
      timeout: 6000,
    })
    await expect(availabilityStatus).toContainText(
      'Роутер доступен: 192.168.10.20. Источник ping: 172.18.0.2',
    )
    expect(availabilityRequests.every(Boolean)).toBe(true)
    await screenshot(page, 'router-settings-availability')

    await input.fill('')
    await expect(availabilityStatus).toHaveCount(0)
    expect(availabilityRequests.every(Boolean)).toBe(true)
  })

  test('SNMP: показывает пароль, проверяет сервер и переиспользует сохранённый пароль после перезагрузки', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const sidebar = page.locator('aside.sidebar')
    await sidebar.getByRole('link', { name: 'Роутер', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/router$/)

    const address = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
    const username = page.getByLabel('Логин SNMP', { exact: true })
    const password = page.getByLabel('Пароль SNMP', { exact: true })
    const snmpStatus = snmpStatusLine(page)
    const toggle = page.getByRole('button', { name: 'Показать пароль SNMP', exact: true })

    await address.fill(CHECK_ADDRESS)
    await expect(snmpStatus).toHaveAttribute('data-state', 'idle')
    await expect(snmpStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)

    await username.fill(SNMP_USER)
    await expect(snmpStatus).toHaveAttribute('data-state', 'idle')
    await expect(snmpStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)

    await password.fill(SNMP_PASSWORD)
    await expect(password).toHaveAttribute('type', 'password')
    await expect(snmpStatus).toHaveAttribute('data-state', 'available')
    await expect(snmpStatus).toContainText(
      `SNMP-сервер доступен: ${CHECK_ADDRESS}, пользователь ${SNMP_USER}.`,
    )
    expect(snmpRequests.length).toBeGreaterThan(0)
    expect(
      snmpRequests.every(
        (request) =>
          request.address === CHECK_ADDRESS &&
          request.snmp_username === SNMP_USER &&
          request.snmp_password === SNMP_PASSWORD,
      ),
    ).toBe(true)
    expect((await readRouterSettings(api)).snmp_username).toBe('')

    // Пароль скрыт по умолчанию; кнопка-глаз показывает и снова скрывает его.
    await toggle.click()
    await expect(password).toHaveAttribute('type', 'text')
    await expect(password).toHaveValue(SNMP_PASSWORD)
    const hidePassword = page.getByRole('button', { name: 'Скрыть пароль SNMP', exact: true })
    await expect(hidePassword).toHaveAttribute('aria-pressed', 'true')
    await hidePassword.click()
    await expect(password).toHaveAttribute('type', 'password')

    const saveResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await saveResponse).status()).toBe(200)
    await expect(page.locator('.toast-info').last()).toContainText(
      'Настройки роутера сохранены.',
    )
    await expect(password).toHaveValue(SNMP_PASSWORD)
    await expect(password).toHaveAttribute('type', 'password')
    await expect(username).toHaveValue(SNMP_USER)
    await expect(page.locator('#router-snmp-password-hint')).toHaveText(
      'Один пароль используется для аутентификации и шифрования.',
    )
    await expect(password).toHaveAttribute('placeholder', 'Введите пароль')
    await expect(saveButton(page)).toHaveCount(0)
    expect(await readRouterSettings(api)).toMatchObject({
      address: CHECK_ADDRESS,
      snmp_username: SNMP_USER,
      snmp_password: SNMP_PASSWORD,
    })

    await expect(snmpStatus).toHaveAttribute('data-state', 'available', { timeout: 6000 })
    await expect.poll(() => snmpRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      snmp_username: SNMP_USER,
      snmp_password: SNMP_PASSWORD,
    })
    await expect(page.locator('body')).not.toContainText(SNMP_PASSWORD)
    await screenshot(page, 'router-settings')

    // Ошибочная аутентификация показывается без сохранения новых данных.
    snmpMode = 'auth'
    await expect(snmpStatus).toHaveAttribute('data-state', 'unavailable', { timeout: 6000 })
    await expect(snmpStatus).toContainText('SNMP-сервер недоступен: проверьте логин и пароль.')
    await screenshot(page, 'router-settings-snmp-unavailable')

    snmpMode = 'available'
    await expect(snmpStatus).toHaveAttribute('data-state', 'available', { timeout: 6000 })

    // После перезагрузки все администраторы видят заполненное поле пароля.
    const requestsBeforeReload = snmpRequests.length
    await page.reload()
    await expect(address).toHaveValue(CHECK_ADDRESS)
    await expect(username).toHaveValue(SNMP_USER)
    await expect(password).toHaveValue(SNMP_PASSWORD)
    await expect(password).toHaveAttribute('type', 'password')
    await expect(page.locator('#router-snmp-password-hint')).toHaveText(
      'Один пароль используется для аутентификации и шифрования.',
    )
    await expect(snmpStatus).toHaveAttribute('data-state', 'available')
    await expect(snmpStatus).toContainText(
      `SNMP-сервер доступен: ${CHECK_ADDRESS}, пользователь ${SNMP_USER}.`,
    )
    expect(snmpRequests.length).toBeGreaterThan(requestsBeforeReload)
    expect(snmpRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      snmp_username: SNMP_USER,
      snmp_password: SNMP_PASSWORD,
    })
    expect(await page.locator('#router-snmp-password').inputValue()).toBe(SNMP_PASSWORD)
  })

  test('SNMP: требует логин и пароль, проверяет введённые данные и обновляет статус до сохранения', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const sidebar = page.locator('aside.sidebar')
    await sidebar.getByRole('link', { name: 'Роутер', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/router$/)

    const address = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
    const username = page.getByLabel('Логин SNMP', { exact: true })
    const password = page.getByLabel('Пароль SNMP', { exact: true })
    const snmpStatus = snmpStatusLine(page)

    await address.fill(CHECK_ADDRESS)
    await expect(snmpStatus).toHaveAttribute('data-state', 'idle')
    await expect(snmpStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)

    // Пароль без логина не отправляется на проверку и даёт ошибку у логина.
    await password.fill(SNMP_PASSWORD)
    await expect(snmpStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)
    await page.waitForTimeout(700)
    expect(snmpRequests).toHaveLength(0)
    await saveButton(page).click()
    await expect(page.locator('#router-snmp-username-error')).toContainText('Укажите логин SNMP.')
    await expect(username).toHaveAttribute('aria-invalid', 'true')

    // Логин без пароля не проходит валидацию и не отправляется на проверку.
    await username.fill(SNMP_USER)
    await password.fill('')
    await expect(snmpStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)
    await saveButton(page).click()
    await expect(page.locator('#router-snmp-password-error')).toContainText('Укажите пароль SNMP.')
    await page.waitForTimeout(700)
    expect(snmpRequests).toHaveLength(0)

    // Слишком короткий пароль не проходит валидацию и не проверяется.
    await password.fill('1234567')
    await expect(snmpStatus).toHaveAttribute('data-state', 'idle')
    await page.waitForTimeout(700)
    expect(snmpRequests).toHaveLength(0)
    await saveButton(page).click()
    await expect(page.locator('#router-snmp-password-error')).toContainText(
      'Пароль SNMP должен содержать не менее 8 символов.',
    )

    // После ввода корректного пароля проверка запускается автоматически, без сохранения.
    snmpMode = 'auth'
    await password.fill(SNMP_PASSWORD)
    await expect(snmpStatus).toHaveAttribute('data-state', 'unavailable')
    await expect(snmpStatus).toContainText('SNMP-сервер недоступен: проверьте логин и пароль.')
    expect(snmpRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      snmp_username: SNMP_USER,
      snmp_password: SNMP_PASSWORD,
    })
    await expect(saveButton(page)).toBeVisible()
    expect(await readRouterSettings(api)).toMatchObject({
      address: originalAddress,
      snmp_username: '',
    })

    // Следующий автоматический опрос подхватывает восстановление SNMP-сервера.
    snmpMode = 'available'
    await expect(snmpStatus).toHaveAttribute('data-state', 'available', { timeout: 6000 })
    await expect(snmpStatus).toContainText(
      `SNMP-сервер доступен: ${CHECK_ADDRESS}, пользователь ${SNMP_USER}.`,
    )
    expect(snmpRequests.length).toBeGreaterThan(1)
    expect(
      snmpRequests.every(
        (request) =>
          request.address === CHECK_ADDRESS &&
          request.snmp_username === SNMP_USER &&
          request.snmp_password === SNMP_PASSWORD,
      ),
    ).toBe(true)
  })

  test('SSH: проверяет доступ до сохранения, показывает пароль и сохраняет его после перезагрузки', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const sidebar = page.locator('aside.sidebar')
    await sidebar.getByRole('link', { name: 'Роутер', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/router$/)

    const address = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
    const username = page.getByLabel('Логин', { exact: true })
    const password = page.getByLabel('Пароль', { exact: true })
    const sshStatus = sshStatusLine(page)
    const toggle = page.getByRole('button', { name: 'Показать пароль SSH', exact: true })

    await address.fill(CHECK_ADDRESS)
    await expect(sshStatus).toHaveAttribute('data-state', 'idle')
    await expect(sshStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)

    await username.fill(SSH_USER)
    await expect(sshStatus).toHaveAttribute('data-state', 'idle')
    await expect(sshStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)

    await password.fill(SSH_PASSWORD)
    await expect(password).toHaveAttribute('type', 'password')
    await expect(sshStatus).toHaveAttribute('data-state', 'available')
    await expect(sshStatus).toContainText(
      `SSH-доступ предоставлен: ${CHECK_ADDRESS}, пользователь ${SSH_USER}.`,
    )
    expect(sshRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      ssh_username: SSH_USER,
      ssh_password: SSH_PASSWORD,
    })
    expect((await readRouterSettings(api)).ssh_username).toBe('')

    await toggle.click()
    await expect(password).toHaveAttribute('type', 'text')
    await expect(password).toHaveValue(SSH_PASSWORD)
    const hidePassword = page.getByRole('button', { name: 'Скрыть пароль SSH', exact: true })
    await expect(hidePassword).toHaveAttribute('aria-pressed', 'true')
    await hidePassword.click()
    await expect(password).toHaveAttribute('type', 'password')

    const saveResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await saveResponse).status()).toBe(200)
    await expect(page.locator('.toast-info').last()).toContainText(
      'Настройки роутера сохранены.',
    )
    await expect(password).toHaveValue(SSH_PASSWORD)
    await expect(password).toHaveAttribute('type', 'password')
    await expect(username).toHaveValue(SSH_USER)
    await expect(page.locator('#router-ssh-password-hint')).toHaveText(
      'Пароль используется только для проверки SSH-доступа к роутеру.',
    )
    await expect(password).toHaveAttribute('placeholder', 'Введите пароль')
    await expect(saveButton(page)).toHaveCount(0)
    expect(await readRouterSettings(api)).toMatchObject({
      address: CHECK_ADDRESS,
      snmp_username: '',
      ssh_username: SSH_USER,
      ssh_password: SSH_PASSWORD,
    })

    // После сохранения проверка использует сохранённый пароль и не выводит его в текст страницы.
    await expect(sshStatus).toHaveAttribute('data-state', 'available', { timeout: 6000 })
    await expect.poll(() => sshRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      ssh_username: SSH_USER,
      ssh_password: SSH_PASSWORD,
    })
    await expect(page.locator('body')).not.toContainText(SSH_PASSWORD)
    await screenshot(page, 'router-settings-ssh')

    // Ошибочная аутентификация с введённым паролем показывается без сохранения.
    sshMode = 'auth'
    await password.fill('Wrong-Qa-Ssh-Password')
    await expect(sshStatus).toHaveAttribute('data-state', 'unavailable', { timeout: 6000 })
    await expect(sshStatus).toContainText('SSH-доступ недоступен: проверьте логин и пароль.')
    expect(sshRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      ssh_username: SSH_USER,
      ssh_password: 'Wrong-Qa-Ssh-Password',
    })
    expect((await readRouterSettings(api)).ssh_username).toBe(SSH_USER)

    sshMode = 'available'
    await password.fill(SSH_PASSWORD)
    await expect(sshStatus).toHaveAttribute('data-state', 'available', { timeout: 6000 })
    await expect.poll(() => sshRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      ssh_username: SSH_USER,
      ssh_password: SSH_PASSWORD,
    })

    // После перезагрузки поле пароля заполнено сохранённым значением.
    const requestsBeforeReload = sshRequests.length
    await page.reload()
    await expect(address).toHaveValue(CHECK_ADDRESS)
    await expect(username).toHaveValue(SSH_USER)
    await expect(password).toHaveValue(SSH_PASSWORD)
    await expect(password).toHaveAttribute('type', 'password')
    await expect(password).toHaveAttribute('placeholder', 'Введите пароль')
    await expect(page.locator('#router-ssh-password-hint')).toHaveText(
      'Пароль используется только для проверки SSH-доступа к роутеру.',
    )
    await expect(sshStatus).toHaveAttribute('data-state', 'available')
    await expect(sshStatus).toContainText(
      `SSH-доступ предоставлен: ${CHECK_ADDRESS}, пользователь ${SSH_USER}.`,
    )
    expect(sshRequests.length).toBeGreaterThan(requestsBeforeReload)
    expect(sshRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      ssh_username: SSH_USER,
      ssh_password: SSH_PASSWORD,
    })
    expect(await page.locator('#router-ssh-password').inputValue()).toBe(SSH_PASSWORD)
  })

  test('SSH: требует логин и пароль, проверяет введённые данные до сохранения', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const sidebar = page.locator('aside.sidebar')
    await sidebar.getByRole('link', { name: 'Роутер', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/router$/)

    const address = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
    const username = page.getByLabel('Логин', { exact: true })
    const password = page.getByLabel('Пароль', { exact: true })
    const sshStatus = sshStatusLine(page)

    await address.fill(CHECK_ADDRESS)
    await expect(sshStatus).toHaveAttribute('data-state', 'idle')
    await expect(sshStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)

    // Пароль без логина не отправляется на проверку и даёт ошибку у логина.
    await password.fill(SSH_PASSWORD)
    await expect(sshStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)
    await page.waitForTimeout(700)
    expect(sshRequests).toHaveLength(0)
    await saveButton(page).click()
    await expect(page.locator('#router-ssh-username-error')).toContainText('Укажите логин SSH.')
    await expect(username).toHaveAttribute('aria-invalid', 'true')

    // Логин без пароля не проходит валидацию и не отправляется на проверку.
    await username.fill(SSH_USER)
    await password.fill('')
    await expect(sshStatus).toContainText(ACCESS_CHECK_IDLE_TEXT)
    await saveButton(page).click()
    await expect(page.locator('#router-ssh-password-error')).toContainText('Укажите пароль SSH.')
    await page.waitForTimeout(700)
    expect(sshRequests).toHaveLength(0)

    // После ввода пароля проверка запускается автоматически, без сохранения.
    sshMode = 'auth'
    await password.fill(SSH_PASSWORD)
    await expect(sshStatus).toHaveAttribute('data-state', 'unavailable')
    await expect(sshStatus).toContainText('SSH-доступ недоступен: проверьте логин и пароль.')
    expect(sshRequests.at(-1)).toEqual({
      address: CHECK_ADDRESS,
      ssh_username: SSH_USER,
      ssh_password: SSH_PASSWORD,
    })
    await expect(saveButton(page)).toBeVisible()
    expect(await readRouterSettings(api)).toMatchObject({
      address: originalAddress,
      ssh_username: '',
    })

    // Следующий автоматический опрос подхватывает восстановление SSH-доступа.
    sshMode = 'available'
    await expect(sshStatus).toHaveAttribute('data-state', 'available', { timeout: 6000 })
    await expect(sshStatus).toContainText(
      `SSH-доступ предоставлен: ${CHECK_ADDRESS}, пользователь ${SSH_USER}.`,
    )
    expect(sshRequests.length).toBeGreaterThan(1)
    expect(
      sshRequests.every(
        (request) =>
          request.address === CHECK_ADDRESS &&
          request.ssh_username === SSH_USER &&
          request.ssh_password === SSH_PASSWORD,
      ),
    ).toBe(true)
  })

  test('логины и пароли общие: второй администратор видит их и его изменения видит root', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    const sidebar = page.locator('aside.sidebar')
    await sidebar.getByRole('link', { name: 'Роутер', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/router$/)

    const address = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
    const snmpUsername = page.getByLabel('Логин SNMP', { exact: true })
    const snmpPassword = page.getByLabel('Пароль SNMP', { exact: true })
    const sshUsername = page.getByLabel('Логин', { exact: true })
    const sshPassword = page.getByLabel('Пароль', { exact: true })

    await address.fill(CHECK_ADDRESS)
    await snmpUsername.fill(SNMP_USER)
    await snmpPassword.fill(SNMP_PASSWORD)
    await sshUsername.fill(SSH_USER)
    await sshPassword.fill(SSH_PASSWORD)
    await expect(snmpStatusLine(page)).toHaveAttribute('data-state', 'available')
    await expect(sshStatusLine(page)).toHaveAttribute('data-state', 'available')
    const saveResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await saveResponse).status()).toBe(200)
    await expect(page.locator('.toast-info').last()).toContainText(
      'Настройки роутера сохранены.',
    )
    await expect(snmpPassword).toHaveValue(SNMP_PASSWORD)
    await expect(sshPassword).toHaveValue(SSH_PASSWORD)
    await expect(saveButton(page)).toHaveCount(0)

    // Root может открыть пароли обеих учётных записей кнопками-глазами.
    await page.getByRole('button', { name: 'Показать пароль SNMP', exact: true }).click()
    await expect(snmpPassword).toHaveAttribute('type', 'text')
    await expect(snmpPassword).toHaveValue(SNMP_PASSWORD)
    await page.getByRole('button', { name: 'Показать пароль SSH', exact: true }).click()
    await expect(sshPassword).toHaveAttribute('type', 'text')
    await expect(sshPassword).toHaveValue(SSH_PASSWORD)

    const createResponse = await api.post('/api/users/', {
      data: {
        full_name: ADMIN_NAME,
        email: ADMIN_EMAIL,
        role: 'admin',
        allowed_sections: [],
        password: ADMIN_PASSWORD,
      },
      headers: { 'X-CSRFToken': await csrfToken(api), Origin: BASE_URL },
    })
    expect(createResponse.status(), await createResponse.text()).toBe(201)

    await logoutViaUi(page)
    await loginAs(page, ADMIN_EMAIL, ADMIN_PASSWORD)
    await page.locator('aside.sidebar').getByRole('link', { name: 'Роутер', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/router$/)
    await expect(address).toHaveValue(CHECK_ADDRESS)
    await expect(snmpUsername).toHaveValue(SNMP_USER)
    await expect(snmpPassword).toHaveValue(SNMP_PASSWORD)
    await expect(snmpPassword).toHaveAttribute('type', 'password')
    await expect(sshUsername).toHaveValue(SSH_USER)
    await expect(sshPassword).toHaveValue(SSH_PASSWORD)
    await expect(sshPassword).toHaveAttribute('type', 'password')
    await page.getByRole('button', { name: 'Показать пароль SNMP', exact: true }).click()
    await expect(snmpPassword).toHaveValue(SNMP_PASSWORD)
    await expect(snmpPassword).toHaveAttribute('type', 'text')

    // Изменения второго администратора сохраняются для всех администраторов.
    const nextSnmpUser = 'qa-snmp-second'
    const nextSnmpPassword = 'Qa-Snmp-Second-2026!'
    const nextSshUser = 'qa-ssh-second'
    const nextSshPassword = 'Qa-Ssh-Second-2026!'
    await snmpUsername.fill(nextSnmpUser)
    await snmpPassword.fill(nextSnmpPassword)
    await sshUsername.fill(nextSshUser)
    await sshPassword.fill(nextSshPassword)
    await expect(snmpStatusLine(page)).toHaveAttribute('data-state', 'available')
    await expect(sshStatusLine(page)).toHaveAttribute('data-state', 'available')
    const secondSaveResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await secondSaveResponse).status()).toBe(200)
    await expect(page.locator('.toast-info').last()).toContainText(
      'Настройки роутера сохранены.',
    )
    expect(await readRouterSettings(api)).toMatchObject({
      address: CHECK_ADDRESS,
      snmp_username: nextSnmpUser,
      snmp_password: nextSnmpPassword,
      ssh_username: nextSshUser,
      ssh_password: nextSshPassword,
    })

    await logoutViaUi(page)
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await page.locator('aside.sidebar').getByRole('link', { name: 'Роутер', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/router$/)
    await expect(snmpUsername).toHaveValue(nextSnmpUser)
    await expect(snmpPassword).toHaveValue(nextSnmpPassword)
    await expect(sshUsername).toHaveValue(nextSshUser)
    await expect(sshPassword).toHaveValue(nextSshPassword)
    await expect(saveButton(page)).toHaveCount(0)
  })

  test('раздел скрыт от обычного пользователя, прямой переход и API недоступны', async ({
    page,
    playwright,
  }) => {
    const createResponse = await api.post('/api/users/', {
      data: {
        full_name: VIEWER_NAME,
        email: VIEWER_EMAIL,
        role: 'user',
        allowed_sections: ['monitoring'],
        password: USER_PASSWORD,
      },
      headers: { 'X-CSRFToken': await csrfToken(api), Origin: BASE_URL },
    })
    expect(createResponse.status(), await createResponse.text()).toBe(201)

    await loginAs(page, VIEWER_EMAIL, USER_PASSWORD)
    const sidebar = page.locator('aside.sidebar')
    await expect(sidebar.getByRole('button', { name: 'Настройки', exact: true })).toHaveCount(0)
    await expect(sidebar.getByRole('link', { name: 'Роутер', exact: true })).toHaveCount(0)

    await page.goto('/settings/router')
    await expect(page).toHaveURL(/\/monitoring$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Мониторинг' })).toBeVisible()
    await expect(page.getByLabel('Имя хоста или ip-адрес', { exact: true })).toHaveCount(0)

    const viewerApi = await playwright.request.newContext({ baseURL: BASE_URL })
    try {
      await apiLogin(viewerApi, VIEWER_EMAIL, USER_PASSWORD)
      expect((await viewerApi.get(ROUTER_URL)).status()).toBe(403)
      expect((await viewerApi.get(ROUTER_AVAILABILITY_URL, { params: { address: '192.168.1.1' } })).status()).toBe(403)
      const snmpCheckResponse = await viewerApi.post(SNMP_AVAILABILITY_URL, {
        data: {
          address: '192.168.1.1',
          snmp_username: 'zabbix',
          snmp_password: SNMP_PASSWORD,
        },
        headers: { 'X-CSRFToken': await csrfToken(viewerApi), Origin: BASE_URL },
      })
      expect(snmpCheckResponse.status()).toBe(403)
      const sshCheckResponse = await viewerApi.post(SSH_AVAILABILITY_URL, {
        data: {
          address: '192.168.1.1',
          ssh_username: 'admin',
          ssh_password: SSH_PASSWORD,
        },
        headers: { 'X-CSRFToken': await csrfToken(viewerApi), Origin: BASE_URL },
      })
      expect(sshCheckResponse.status()).toBe(403)
      const updateResponse = await viewerApi.fetch(ROUTER_URL, {
        method: 'PATCH',
        data: { address: '10.10.10.10' },
        headers: { 'X-CSRFToken': await csrfToken(viewerApi), Origin: BASE_URL },
      })
      expect(updateResponse.status()).toBe(403)
      expect(await readAddress(api)).toBe(originalAddress)
    } finally {
      await viewerApi.dispose()
    }
  })

  test('блок синхронизации: запускает сканер, сохраняет расписание и валидирует интервал', async ({
    page,
  }) => {
    let syncEnabled = true
    let syncMinutes = 5
    let syncAdded = 0
    let syncedAt = '2026-12-25T12:00:00Z'
    const syncRequests: string[] = []
    await page.route('**/api/hosts/sync/', async (route) => {
      const method = route.request().method()
      syncRequests.push(method)
      if (method === 'POST') {
        syncAdded = 1
        syncedAt = new Date().toISOString()
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          scanner: {
            status: 'ok',
            reason: null,
            last_attempt_at: syncedAt,
            last_success_at: syncedAt,
            interval_seconds: syncMinutes * 60,
            stale: false,
            hosts_found: 2,
            added_count: syncAdded,
            removed_count: 0,
            auto_sync_enabled: syncEnabled,
          },
        }),
      })
    })

    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await page.goto('/settings/router')
    await expect(page).toHaveURL(/\/settings\/router$/)
    const block = page.locator('.sync-block')
    const checkbox = block.getByLabel('Выполнять автосинхронизацию каждые', { exact: true })
    const interval = block.getByLabel('Интервал автосинхронизации в минутах', { exact: true })
    const syncButton = block.getByRole('button', { name: 'Синхронизировать', exact: true })
    const syncStatus = block.locator('.sync-status')
    const syncDescription = block.locator('.card-heading p')

    await expect(syncDescription).toContainText('Добавляет новые IP SLA-хосты')
    await expect(
      block.getByRole('heading', { name: 'Синхронизация с конфигурацией роутера' }),
    ).toHaveCount(0)
    await expect.poll(() => syncRequests).toContain('GET')
    if (!(await checkbox.isChecked()) || (await interval.inputValue()) !== '5') {
      // Приведём исходные настройки к базовому состоянию теста; afterAll восстановит их.
      await checkbox.check()
      await interval.fill('5')
      const normalizeResponse = page.waitForResponse(
        (response) =>
          response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
      )
      await saveButton(page).click()
      expect((await normalizeResponse).status()).toBe(200)
      await expect.poll(async () => (await readRouterSettings(api)).auto_sync_enabled).toBe(true)
      await expect
        .poll(async () => (await readRouterSettings(api)).auto_sync_interval_minutes)
        .toBe(5)
      await page.reload()
      await expect(syncDescription).toContainText('Добавляет новые IP SLA-хосты')
    }
    await expect(checkbox).toBeChecked()
    await expect(interval).toHaveValue('5')
    await expect(syncStatus).toContainText('Синхронизировано')
    await expect(syncStatus).toContainText('найдено хостов — 2, добавлено — 0, убрано — 0')
    await expect(syncButton).toBeEnabled()

    await syncButton.click()
    await expect.poll(() => syncRequests.filter((method) => method === 'POST')).toHaveLength(1)
    await expect(syncStatus).toContainText('добавлено — 1')
    await expect(syncButton).toBeEnabled()

    await checkbox.uncheck()
    await interval.fill('15')
    await expect(syncButton).toBeDisabled()
    await expect(cancelButton(page)).toBeVisible()
    await cancelButton(page).click()
    await expect(cancelButton(page)).toHaveCount(0)
    await expect(checkbox).toBeChecked()
    await expect(interval).toHaveValue('5')
    await expect(syncButton).toBeEnabled()

    syncEnabled = false
    syncMinutes = 15
    await checkbox.uncheck()
    await interval.fill('15')
    const saveResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await saveResponse).status()).toBe(200)
    await expect.poll(async () => (await readRouterSettings(api)).auto_sync_enabled).toBe(false)
    await expect
      .poll(async () => (await readRouterSettings(api)).auto_sync_interval_minutes)
      .toBe(15)
    await expect(syncStatus).toContainText('Автосинхронизация отключена')
    await expect(syncButton).toBeEnabled()

    await page.reload()
    await expect(syncDescription).toContainText('Добавляет новые IP SLA-хосты')
    await expect(checkbox).not.toBeChecked()
    await expect(interval).toHaveValue('15')
    await expect(syncStatus).toContainText('Автосинхронизация отключена')

    const patchCalls: string[] = []
    page.on('request', (request) => {
      if (request.url().endsWith(ROUTER_URL) && request.method() === 'PATCH') {
        patchCalls.push(request.url())
      }
    })
    await checkbox.check()
    await interval.fill('0')
    await saveButton(page).click()
    await expect(block.locator('.sync-field-error')).toContainText(
      'Укажите целое число от 1 до 1440 минут.',
    )
    await expect(interval).toHaveAttribute('aria-invalid', 'true')
    await expect(interval).toBeFocused()
    expect(patchCalls).toHaveLength(0)
  })

  test('блок синхронизации не называет настроенными данными отсутствующие, а устаревший статус ждёт запуска', async ({
    page,
  }) => {
    const lastSuccessAt = '2026-12-26T13:11:11Z'
    await page.route('**/api/hosts/sync/', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          scanner: {
            status: 'unknown',
            reason: null,
            last_attempt_at: '2026-12-26T14:11:34Z',
            last_success_at: lastSuccessAt,
            interval_seconds: 300,
            stale: false,
            hosts_found: 2,
            added_count: 0,
            removed_count: 1,
            auto_sync_enabled: false,
          },
        }),
      })
    })

    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await page.goto('/settings/router')
    const syncStatus = page.locator('.sync-block .sync-status')
    await expect(syncStatus).toContainText('Синхронизация ожидает запуска')
    await expect(syncStatus).toContainText('Последний успешный список')
    await expect(syncStatus).toContainText('Автосинхронизация отключена')
    await expect(syncStatus).not.toContainText('Синхронизация не настроена')
  })

  test.describe('Настройки роутера на мобильном', () => {
    test.use({ viewport: { width: 390, height: 844 } })

    test('страница открывается из меню и помещается в экран', async ({ page }) => {
      await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
      const sidebar = page.locator('aside.sidebar')
      await page.getByRole('button', { name: 'Открыть меню' }).click()
      await expect(sidebar).toHaveClass(/is-open/)
      await expect
        .poll(async () => {
          const box = await sidebar.boundingBox()
          return box ? Math.round(box.x) : null
        })
        .toBe(0)
      await sidebar.getByRole('link', { name: 'Роутер', exact: true }).click()
      await expect(page).toHaveURL(/\/settings\/router$/)
      await expect(page.getByRole('heading', { level: 1, name: 'Роутер' })).toBeVisible()
      const input = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
      const username = page.getByLabel('Логин SNMP', { exact: true })
      const password = page.getByLabel('Пароль SNMP', { exact: true })
      const sshUsername = page.getByLabel('Логин', { exact: true })
      const sshPassword = page.getByLabel('Пароль', { exact: true })
      await expect(input).toBeVisible()
      await expect(input).toHaveValue(originalAddress)
      await expect(username).toBeVisible()
      await expect(password).toBeVisible()
      await expect(sshUsername).toBeVisible()
      await expect(sshPassword).toBeVisible()
      await expect(saveButton(page)).toHaveCount(0)
      await expect(cancelButton(page)).toHaveCount(0)
      await expect(sidebar).not.toHaveClass(/is-open/)
      if (originalAddress) {
        await expect(statusLine(page)).toHaveAttribute('data-state', 'available')
      } else {
        await expect(statusLine(page)).toHaveCount(0)
      }

      // Заполняем SNMP-поля, чтобы проверить их вёрстку и статус на узком экране.
      await input.fill(CHECK_ADDRESS)
      await expect(saveButton(page)).toBeVisible()
      await expect(cancelButton(page)).toBeVisible()
      await expect(page.locator('header.topbar')).toContainText('Применить')
      await expect(page.locator('header.topbar')).toContainText('Отменить')
      await username.fill(SNMP_USER)
      await password.fill(SNMP_PASSWORD)
      await expect(snmpStatusLine(page)).toHaveAttribute('data-state', 'available')
      await sshUsername.fill(SSH_USER)
      await sshPassword.fill(SSH_PASSWORD)
      await expect(sshStatusLine(page)).toHaveAttribute('data-state', 'available')

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      )
      expect(overflow).toBeLessThanOrEqual(1)
      await screenshot(page, 'router-settings-mobile')
    })
  })
})
