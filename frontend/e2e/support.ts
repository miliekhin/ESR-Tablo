import { expect } from '@playwright/test'
import type { APIRequestContext, Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = fileURLToPath(new URL('../../', import.meta.url))

function readDotEnv(): Record<string, string> {
  let content = ''
  try {
    content = readFileSync(resolve(projectRoot, '.env'), 'utf8')
  } catch {
    return {}
  }
  return Object.fromEntries(
    content
      .split(/\r?\n/)
      .filter((line) => line.trim() && !line.trim().startsWith('#'))
      .map((line) => {
        const index = line.indexOf('=')
        return [
          line.slice(0, index).trim(),
          line.slice(index + 1).trim().replace(/^["']|["']$/g, ''),
        ]
      }),
  )
}

const dotenv = readDotEnv()

export const BASE_URL = process.env.E2E_BASE_URL || 'http://127.0.0.1:8080'
export const ROOT_LOGIN = process.env.ROOT_USERNAME || dotenv.ROOT_USERNAME || 'root'
export const ROOT_PASSWORD = process.env.ROOT_PASSWORD || dotenv.ROOT_PASSWORD || ''
export const QA_PREFIX = 'qa.tablo.'

/** Вход через интерфейс. После успеха ожидает любой защищённый экран. */
export async function loginAs(page: Page, login: string, password: string): Promise<void> {
  await page.goto('/login')
  await page.locator('#login').fill(login)
  await page.locator('#password').fill(password)
  const response = page.waitForResponse(
    (r) => r.url().endsWith('/api/auth/login/') && r.request().method() === 'POST',
  )
  await page.getByRole('button', { name: 'Войти', exact: true }).click()
  expect((await response).status()).toBe(200)
  await expect(page).not.toHaveURL(/\/login(?:\?|$)/)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
}

export async function logoutViaUi(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Выйти из системы' }).click()
  await expect(page).toHaveURL(/\/login(?:\?|$)/)
}

export async function screenshot(page: Page, name: string, fullPage = true): Promise<void> {
  const dir = resolve(projectRoot, 'artifacts', 'screenshots')
  await mkdir(dir, { recursive: true })
  if (fullPage) {
    // Возвращаем страницу к началу: прокрутка от кнопки сохранения иначе
    // оставляет sticky-шапку и сайдбар на смещённых позициях в fullPage-снимке.
    await page.evaluate(() => window.scrollTo(0, 0))
    await page.waitForTimeout(50)
  }
  await page.screenshot({ path: resolve(dir, `${name}.png`), fullPage })
}

export async function csrfToken(api: APIRequestContext): Promise<string> {
  const state = await api.storageState()
  const cookie = state.cookies.find((item) => item.name === 'csrftoken')
  if (!cookie) throw new Error('CSRF-cookie не получена')
  return cookie.value
}

export async function apiLogin(
  api: APIRequestContext,
  login: string,
  password: string,
): Promise<void> {
  await api.get('/api/auth/me/')
  const response = await api.post('/api/auth/login/', {
    data: { login, password },
    headers: { 'X-CSRFToken': await csrfToken(api), Origin: BASE_URL },
  })
  expect(response.status(), await response.text()).toBe(200)
}

/**
 * Удаляет только учётные записи с префиксом qa.tablo., созданные E2E-тестами.
 * Выполняется от root через отдельный API-контекст, поэтому не зависит от того,
 * на каком экране остановился браузерный сценарий.
 */
export async function cleanupTestUsers(api: APIRequestContext): Promise<void> {
  await apiLogin(api, ROOT_LOGIN, ROOT_PASSWORD)
  const listResponse = await api.get(`/api/users/?search=${encodeURIComponent(QA_PREFIX)}&page_size=100`)
  expect(listResponse.status(), await listResponse.text()).toBe(200)
  const body = (await listResponse.json()) as { results: Array<{ id: string; email: string }> }
  for (const user of body.results) {
    if (!user.email.startsWith(QA_PREFIX)) continue
    const response = await api.delete(`/api/users/${user.id}/`, {
      headers: { 'X-CSRFToken': await csrfToken(api), Origin: BASE_URL },
    })
    expect([204, 404], `Не удалось удалить тестового пользователя ${user.email}`).toContain(
      response.status(),
    )
  }
}
