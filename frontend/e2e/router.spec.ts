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
  screenshot,
} from './support'

const ROUTER_URL = '/api/settings/router/'
const USER_PASSWORD = 'Tablo-QA-2026!'
const VIEWER_NAME = 'QA Просмотр роутера'
const VIEWER_EMAIL = `${QA_PREFIX}router-viewer@example.test`

let api: APIRequestContext
let originalAddress = ''

async function readAddress(apiContext: APIRequestContext): Promise<string> {
  const response = await apiContext.get(ROUTER_URL)
  expect(response.status(), await response.text()).toBe(200)
  return ((await response.json()) as { router: { address: string } }).router.address
}

async function saveAddress(apiContext: APIRequestContext, address: string): Promise<void> {
  const response = await apiContext.fetch(ROUTER_URL, {
    method: 'PATCH',
    data: { address },
    headers: { 'X-CSRFToken': await csrfToken(apiContext), Origin: BASE_URL },
  })
  expect(response.status(), await response.text()).toBe(200)
}

function saveButton(page: Page) {
  return page.getByRole('button', { name: 'Сохранить адрес', exact: true })
}

test.describe.configure({ mode: 'serial' })

test.describe('Настройки роутера', () => {
  test.beforeAll(async ({ playwright }) => {
    api = await playwright.request.newContext({ baseURL: BASE_URL })
    await cleanupTestUsers(api)
    originalAddress = await readAddress(api)
  })

  test.beforeEach(async () => {
    // Каждый сценарий начинается с исходного адреса, даже если предыдущий его изменил.
    await saveAddress(api, originalAddress)
  })

  test.afterAll(async () => {
    try {
      if (api) {
        // Возвращаем исходный адрес стенда, в том числе пустой.
        await saveAddress(api, originalAddress)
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
    await expect(settingsButton).toHaveAttribute('aria-expanded', 'true')
    await expect(routerLink).toHaveAttribute('aria-current', 'page')
    await expect(sidebar.getByRole('link', { name: 'Пользователи', exact: true })).not.toHaveAttribute(
      'aria-current',
      'page',
    )

    const input = page.getByLabel('Имя хоста или ip-адрес', { exact: true })
    await expect(input).toBeVisible()
    await expect(input).toHaveValue(originalAddress)
    await expect(input).toHaveAttribute('placeholder', '192.168.1.1 или router.local')
    await expect(saveButton(page)).toBeDisabled()
    await expect(page.locator('.card-loading')).toHaveCount(0)

    // Некорректный адрес отклоняет backend, ошибка показывается у поля.
    await input.fill('http://192.168.1.1')
    await expect(saveButton(page)).toBeEnabled()
    const invalidResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await invalidResponse).status()).toBe(400)
    const addressError = page.locator('#router-address-error')
    await expect(addressError).toContainText('Укажите корректное имя хоста или ip-адрес')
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
    await expect(page.locator('.toast-success').last()).toContainText('Адрес роутера сохранён.')
    await expect(input).toHaveValue('192.168.10.20')
    await expect(page.locator('.change-note')).toContainText('Адрес сохранён')
    await expect(saveButton(page)).toBeDisabled()
    expect(await readAddress(api)).toBe('192.168.10.20')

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
    await expect(saveButton(page)).toBeDisabled()
    expect(await readAddress(api)).toBe('esr-3250.lab.example')
    await screenshot(page, 'router-settings')

    // Пустое значение допустимо и сбрасывает настроенный адрес.
    await input.fill('')
    await expect(saveButton(page)).toBeEnabled()
    const clearResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(ROUTER_URL) && response.request().method() === 'PATCH',
    )
    await saveButton(page).click()
    expect((await clearResponse).status()).toBe(200)
    await expect(input).toHaveValue('')
    await expect(page.locator('.change-note')).toContainText('Адрес ещё не указан')
    await expect(saveButton(page)).toBeDisabled()
    expect(await readAddress(api)).toBe('')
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
      await expect(input).toBeVisible()
      await expect(input).toHaveValue(originalAddress)
      await expect(saveButton(page)).toBeVisible()
      await expect(sidebar).not.toHaveClass(/is-open/)

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      )
      expect(overflow).toBeLessThanOrEqual(1)
      await screenshot(page, 'router-settings-mobile')
    })
  })
})
