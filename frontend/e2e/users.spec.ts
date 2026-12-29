import { expect, test } from '@playwright/test'
import type { BrowserContext, Locator, Page, APIRequestContext } from '@playwright/test'

import {
  BASE_URL,
  QA_PREFIX,
  ROOT_LOGIN,
  ROOT_PASSWORD,
  cleanupTestUsers,
  loginAs,
  logoutViaUi,
  screenshot,
} from './support'

const USER_PASSWORD = 'Tablo-QA-2026!'
const ADMIN_PASSWORD = 'Tablo-QA-2026!'

const USER_NAME = `${'QA'} Пользователь`
const USER_NEW_NAME = `${'QA'} Сотрудник Обновлённый`
const USER_EMAIL = `${QA_PREFIX}user@example.test`
const USER_EMAIL_NEW = `${QA_PREFIX}user.updated@example.test`
const ADMIN_NAME = `${'QA'} Администратор`
const ADMIN_EMAIL = `${QA_PREFIX}admin@example.test`

let api: APIRequestContext
let browserContext: BrowserContext
let page: Page

function regularRow(target: Page, email: string): Locator {
  return target.locator('.users-table tbody tr').filter({ hasText: email })
}

async function openCreateDialog(target: Page): Promise<Locator> {
  await target
    .locator('.page-header')
    .getByRole('button', { name: 'Добавить пользователя', exact: true })
    .click()
  const dialog = target.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Новый пользователь', exact: true })).toBeVisible()
  return dialog
}

async function closeDialog(target: Page): Promise<void> {
  const dialog = target.getByRole('dialog')
  await expect(dialog).toHaveCount(0)
}

async function clickSection(dialog: Locator, title: string): Promise<void> {
  await dialog.locator('label.section-card').filter({ hasText: title }).click()
}

async function fillNewUser(
  dialog: Locator,
  name: string,
  email: string,
  password: string,
): Promise<void> {
  await dialog.locator('#user-full-name').fill(name)
  await dialog.locator('#user-email').fill(email)
  await dialog.locator('#user-password').fill(password)
}

async function searchUsers(target: Page, query: string): Promise<void> {
  const search = target.locator('#users-search')
  const responsePromise = target.waitForResponse((response) => {
    if (response.request().method() !== 'GET') return false
    const url = new URL(response.url())
    return (
      url.pathname === '/api/users/' &&
      url.searchParams.get('search') === query &&
      (url.searchParams.get('role') ?? '') === '' &&
      (url.searchParams.get('status') ?? '') === '' &&
      url.searchParams.get('page') === '1'
    )
  })
  await search.fill(query)
  await expect(search).toHaveValue(query)
  expect((await responsePromise).ok()).toBe(true)
  await expect(target.locator('.users-panel')).toHaveAttribute('aria-busy', 'false')
}

// The local stand may contain real accounts. Scope all assertions and screenshots
// to QA accounts created by this suite and never delete or capture user data.
async function scopeToQaUsers(target: Page): Promise<void> {
  await searchUsers(target, QA_PREFIX)
}

test.describe.configure({ mode: 'serial' })

test.describe('Пользователи: управление доступом', () => {
  test.beforeAll(async ({ playwright, browser }) => {
    api = await playwright.request.newContext({ baseURL: BASE_URL })
    await cleanupTestUsers(api)

    browserContext = await browser.newContext({
      baseURL: BASE_URL,
      viewport: { width: 1440, height: 1000 },
      locale: 'ru-RU',
      colorScheme: 'light',
    })
    page = await browserContext.newPage()
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
  })

  test.afterAll(async () => {
    try {
      if (api) await cleanupTestUsers(api)
    } finally {
      await browserContext?.close()
      await api?.dispose()
    }
  })

  test('список и валидация, создание пользователя и администратора, защита root', async () => {
    await page.goto('/settings/users')
    await expect(page.getByRole('heading', { level: 1, name: 'Пользователи' })).toBeVisible()
    await expect(page.locator('body')).not.toContainText('root@root.root')
    await expect(page.locator('body')).not.toContainText(/суперадмин/i)
    await expect(page.locator('.panel-note')).toHaveCount(0)
    await expect(page.locator('.page-header').getByRole('button', { name: 'Добавить пользователя' })).toBeVisible()

    // На локальном стенде могут быть реальные пользователи. Проверку пустого
    // состояния и его снимок выполняем только для действительно пустой базы.
    const emptyHeading = page.getByRole('heading', { name: 'Пока нет пользователей' })
    const anyUserRow = page.locator('.users-table tbody tr')
    await expect
      .poll(async () => (await anyUserRow.count()) > 0 || (await emptyHeading.isVisible()))
      .toBe(true)
    if (await emptyHeading.isVisible()) {
      await expect(page.locator('.users-table')).toHaveCount(0)
      await expect(page.locator('.users-panel')).toContainText('Список пользователей пуст')
      await expect(page.locator('.state-actions').getByRole('button', { name: 'Добавить пользователя' })).toBeVisible()
      await screenshot(page, 'users-empty')
    }

    // Дальше работаем только с тестовыми учётными записями: поиск по QA_PREFIX
    // исключает реальные аккаунты из проверок и скриншотов.
    await scopeToQaUsers(page)
    await expect(anyUserRow).toHaveCount(0)

    // Открытие пустой формы: фокус на первом поле.
    let dialog = await openCreateDialog(page)
    await expect(dialog.getByRole('heading', { name: 'Новый пользователь' })).toBeVisible()
    await expect(dialog.locator('#user-full-name')).toBeFocused()
    await dialog.getByRole('button', { name: 'Создать пользователя', exact: true }).click()
    await expect(dialog.locator('#user-full-name-error')).toContainText('Укажите ФИО пользователя.')
    await expect(dialog.locator('#user-email-error')).toContainText('Укажите email.')
    await expect(dialog.locator('#user-password-error')).toContainText('Придумайте пароль.')
    await expect(dialog.locator('#user-full-name')).toBeFocused()
    await expect(dialog.locator('#user-full-name')).toHaveAttribute('aria-invalid', 'true')
    await expect(dialog.locator('#user-email')).toHaveAttribute('aria-invalid', 'true')
    await expect(dialog.locator('#user-password')).toHaveAttribute('aria-invalid', 'true')

    // Ошибки формата email и длины пароля; невалидные данные не уходят на сервер.
    let userRequests = 0
    page.on('request', (request) => {
      if (request.method() === 'POST' && request.url().endsWith('/api/users/')) userRequests += 1
    })
    await dialog.locator('#user-full-name').fill(USER_NAME)
    await dialog.locator('#user-email').fill('not-an-email')
    await dialog.locator('#user-password').fill('short')
    await dialog.getByRole('button', { name: 'Создать пользователя', exact: true }).click()
    await expect(dialog.locator('#user-full-name-error')).toHaveCount(0)
    await expect(dialog.locator('#user-email-error')).toContainText('Введите корректный email')
    await expect(dialog.locator('#user-password-error')).toContainText('не менее 8 символов')
    expect(userRequests).toBe(0)

    // Escape закрывает окно и возвращает фокус на кнопку-открыватель.
    await page.keyboard.press('Escape')
    await closeDialog(page)
    await expect(
      page.locator('.page-header').getByRole('button', { name: 'Добавить пользователя', exact: true }),
    ).toBeFocused()

    // Создаём обычного пользователя с доступом к «Хосты» и «Маршруты».
    dialog = await openCreateDialog(page)
    await expect(dialog.locator('input[name="allowed_sections"]')).toHaveCount(4)
    await fillNewUser(dialog, USER_NAME, USER_EMAIL, USER_PASSWORD)
    await clickSection(dialog, 'Хосты')
    await clickSection(dialog, 'Маршруты')
    await expect(dialog.locator('input[name="allowed_sections"][value="hosts"]')).toBeChecked()
    await expect(dialog.locator('input[name="allowed_sections"][value="routes"]')).toBeChecked()
    const createUserResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/users/') && response.request().method() === 'POST',
    )
    await dialog.getByRole('button', { name: 'Создать пользователя', exact: true }).click()
    expect((await createUserResponse).status()).toBe(201)
    await closeDialog(page)

    const firstRow = regularRow(page, USER_EMAIL)
    await expect(firstRow).toBeVisible()
    await expect(firstRow.locator('td').nth(0)).toContainText(USER_NAME)
    await expect(firstRow.locator('td').nth(1)).toContainText('Пользователь')
    await expect(firstRow.locator('td').nth(1)).not.toContainText('Администратор')
    await expect(firstRow.locator('td').nth(2)).toContainText('Хосты')
    await expect(firstRow.locator('td').nth(2)).toContainText('Маршруты')
    await expect(firstRow.locator('td').nth(2)).not.toContainText('Туннели')
    await expect(firstRow.locator('td').nth(3)).toContainText('Активен')
    await expect(page.locator('.users-table tbody tr')).toHaveCount(1)
    await expect(page.locator('body')).not.toContainText('root@root.root')

    // Серверная проверка дубликата email: окно остаётся открытым, ошибка у поля.
    dialog = await openCreateDialog(page)
    await fillNewUser(dialog, 'QA Дубликат', USER_EMAIL, 'Duplicate-QA-77!')
    const duplicateResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/users/') && response.request().method() === 'POST',
    )
    await dialog.getByRole('button', { name: 'Создать пользователя', exact: true }).click()
    expect((await duplicateResponse).status()).toBe(400)
    await expect(dialog.locator('#user-email-error')).toContainText('уже существует')
    await expect(page.locator('.toast-error').last()).toContainText('уже существует')
    await expect(dialog).toBeVisible()
    await expect(dialog.locator('#user-email')).toHaveAttribute('aria-invalid', 'true')
    await expect(dialog.locator('.section-grid')).toBeVisible()

    // Меняем email на свободный, выбираем роль администратора: доступы скрываются.
    await dialog.locator('#user-email').fill(ADMIN_EMAIL)
    await dialog.locator('label.role-card').filter({ hasText: 'Администратор' }).click()
    await expect(dialog.locator('input[name="role"][value="admin"]')).toBeChecked()
    await expect(dialog.locator('input[name="allowed_sections"]')).toHaveCount(0)
    await expect(dialog.locator('.admin-note')).toContainText(
      'Администратор видит все разделы и может создавать, изменять и отключать пользователей.',
    )
    await expect(dialog.locator('.admin-note')).toBeVisible()
    await dialog.locator('#user-full-name').fill(ADMIN_NAME)
    await dialog.locator('#user-password').fill(ADMIN_PASSWORD)
    await expect(dialog.locator('#user-email-error')).toHaveCount(0)
    await expect(page.locator('.toast-error')).toHaveCount(0)
    await screenshot(page, 'user-form', false)
    const createAdminResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/users/') && response.request().method() === 'POST',
    )
    await dialog.getByRole('button', { name: 'Создать пользователя', exact: true }).click()
    expect((await createAdminResponse).status()).toBe(201)
    await closeDialog(page)

    const adminRow = regularRow(page, ADMIN_EMAIL)
    await expect(regularRow(page, USER_EMAIL)).toBeVisible()
    await expect(adminRow).toBeVisible()
    await expect(adminRow.locator('td').nth(1)).toContainText('Администратор')
    await expect(adminRow.locator('td').nth(2)).toContainText('Все разделы')
    await expect(adminRow.locator('td').nth(3)).toContainText('Активен')
    await expect(page.locator('.users-table tbody tr')).toHaveCount(2)
    await expect(page.locator('body')).not.toContainText('root@root.root')
    await expect(page.locator('.toast-error')).toHaveCount(0)
    await screenshot(page, 'users-list')
  })

  test('редактирование пользователя без смены пароля и назначение разделов', async () => {
    await page.goto('/settings/users')
    await scopeToQaUsers(page)
    await expect(page.locator('.users-table tbody tr')).toHaveCount(2)

    const row = regularRow(page, USER_EMAIL)
    await row
      .getByRole('button', { name: `Редактировать пользователя ${USER_NAME}`, exact: true })
      .click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('heading', { name: 'Редактирование пользователя' })).toBeVisible()
    await expect(dialog.locator('#user-full-name')).toHaveValue(USER_NAME)
    await expect(dialog.locator('#user-email')).toHaveValue(USER_EMAIL)
    await expect(dialog.locator('#user-password')).toHaveValue('')
    await expect(dialog.getByText('Новый пароль', { exact: true })).toBeVisible()
    await expect(dialog.locator('#user-password-hint')).toContainText('сохранить текущий пароль')
    await expect(dialog.locator('input[name="role"][value="user"]')).toBeChecked()
    await expect(dialog.locator('input[name="allowed_sections"][value="hosts"]')).toBeChecked()
    await expect(dialog.locator('input[name="allowed_sections"][value="routes"]')).toBeChecked()
    await expect(dialog.locator('input[name="allowed_sections"][value="tunnels"]')).not.toBeChecked()

    await dialog.locator('#user-full-name').fill(USER_NEW_NAME)
    await dialog.locator('#user-email').fill(USER_EMAIL_NEW)
    await clickSection(dialog, 'Маршруты') // снять
    await clickSection(dialog, 'Туннели') // добавить
    await expect(dialog.locator('input[name="allowed_sections"][value="routes"]')).not.toBeChecked()
    await expect(dialog.locator('input[name="allowed_sections"][value="tunnels"]')).toBeChecked()

    const updateResponse = page.waitForResponse(
      (response) =>
        response.url().includes('/api/users/') && response.request().method() === 'PATCH',
    )
    await dialog.getByRole('button', { name: 'Сохранить изменения', exact: true }).click()
    expect((await updateResponse).status()).toBe(200)
    await closeDialog(page)

    await expect(regularRow(page, USER_EMAIL)).toHaveCount(0)
    const updatedRow = regularRow(page, USER_EMAIL_NEW)
    await expect(updatedRow).toBeVisible()
    await expect(updatedRow.locator('td').nth(0)).toContainText(USER_NEW_NAME)
    await expect(updatedRow.locator('td').nth(0)).not.toContainText(USER_NAME)
    await expect(updatedRow.locator('td').nth(1)).toContainText('Пользователь')
    await expect(updatedRow.locator('td').nth(2)).toContainText('Хосты')
    await expect(updatedRow.locator('td').nth(2)).toContainText('Туннели')
    await expect(updatedRow.locator('td').nth(2)).not.toContainText('Маршруты')
    await expect(updatedRow.locator('td').nth(3)).toContainText('Активен')
    await expect(page.locator('.users-table tbody tr')).toHaveCount(2)
  })

  test('роль «Пользователь»: только разрешённые разделы, «Настройки» скрыты, API управления закрыт', async () => {
    await page.goto('/settings/users')
    await logoutViaUi(page)

    // Пароль не менялся при редактировании — вход со старым паролем.
    await loginAs(page, USER_EMAIL_NEW, USER_PASSWORD)
    await expect(page).toHaveURL(/\/hosts$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Хосты' })).toBeVisible()
    await expect(page.locator('.current-user')).toContainText(USER_NEW_NAME)

    const sidebar = page.locator('aside.sidebar')
    await expect(sidebar.getByRole('link', { name: 'Хосты', exact: true })).toBeVisible()
    await expect(sidebar.getByRole('link', { name: 'Туннели', exact: true })).toBeVisible()
    await expect(sidebar.getByRole('link', { name: 'Мониторинг', exact: true })).toHaveCount(0)
    await expect(sidebar.getByRole('link', { name: 'Маршруты', exact: true })).toHaveCount(0)
    await expect(sidebar.getByRole('button', { name: 'Настройки', exact: true })).toHaveCount(0)
    await expect(sidebar.getByRole('link', { name: 'Пользователи', exact: true })).toHaveCount(0)
    await expect(sidebar.getByRole('button', { name: 'Добавить пользователя' })).toHaveCount(0)

    // Прямые переходы по закрытым маршрутам возвращают в разрешённый раздел.
    await page.goto('/settings/users')
    await expect(page).toHaveURL(/\/hosts$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Хосты' })).toBeVisible()
    await page.goto('/monitoring')
    await expect(page).toHaveURL(/\/hosts$/)
    await page.goto('/routes')
    await expect(page).toHaveURL(/\/hosts$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Хосты' })).toBeVisible()

    // Интерфейс не даёт управлять пользователями, а API отвечает 403 даже в обход UI.
    const usersApiStatus = await page.evaluate(async () => {
      const response = await fetch('/api/users/', { credentials: 'include' })
      return response.status
    })
    expect(usersApiStatus).toBe(403)
    const createApiStatus = await page.evaluate(async () => {
      const csrf = document.cookie
        .split('; ')
        .find((part) => part.startsWith('csrftoken='))
        ?.split('=')[1]
      const response = await fetch('/api/users/', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf ?? '' },
        body: JSON.stringify({
          full_name: 'QA Запрещено',
          email: 'qa.tablo.forbidden@example.test',
          password: 'Forbidden-QA-77!',
          role: 'admin',
          allowed_sections: [],
        }),
      })
      return response.status
    })
    expect(createApiStatus).toBe(403)
    await page.goto('/tunnels')
    await expect(page).toHaveURL(/\/tunnels$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Туннели', exact: true })).toBeVisible()
    await expect(page.locator('.tunnels-page')).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Находится в разработке', exact: true })).toHaveCount(0)
  })

  test('администратор: самозащита, отключение и завершение сессии, поиск/фильтры, включение и удаление', async ({
    browser,
  }) => {
    await logoutViaUi(page)
    await loginAs(page, ADMIN_EMAIL, ADMIN_PASSWORD)
    await expect(page).toHaveURL(/\/monitoring$/)

    const sidebar = page.locator('aside.sidebar')
    for (const label of ['Мониторинг', 'Хосты', 'Туннели', 'Маршруты']) {
      await expect(sidebar.getByRole('link', { name: label, exact: true })).toBeVisible()
    }
    await expect(sidebar.getByRole('button', { name: 'Настройки', exact: true })).toBeVisible()
    await expect(sidebar.getByRole('link', { name: 'Пользователи', exact: true })).toBeVisible()
    await sidebar.getByRole('link', { name: 'Пользователи', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/users$/)
    await scopeToQaUsers(page)
    await expect(page.locator('.users-table tbody tr')).toHaveCount(2)

    // Собственную запись нельзя отключить или удалить, а роль — изменить.
    const ownRow = regularRow(page, ADMIN_EMAIL)
    await expect(ownRow.locator('.self-tag')).toHaveText('Вы')
    const ownDisable = ownRow.getByRole('button', { name: 'Нельзя отключить собственную учётную запись' })
    const ownDelete = ownRow.getByRole('button', { name: 'Нельзя удалить собственную учётную запись' })
    await expect(ownDisable).toBeDisabled()
    await expect(ownDelete).toBeDisabled()
    await ownRow
      .getByRole('button', { name: `Редактировать пользователя ${ADMIN_NAME}`, exact: true })
      .click()
    let dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    await expect(dialog.locator('input[name="role"][value="admin"]')).toBeChecked()
    await expect(dialog.locator('input[name="role"][value="admin"]')).toBeDisabled()
    await expect(dialog.locator('input[name="role"][value="user"]')).toBeDisabled()
    await expect(dialog.locator('#role-section-title')).toBeVisible()
    await expect(dialog.getByText('Нельзя изменить собственную роль')).toBeVisible()
    await expect(dialog.locator('input[name="allowed_sections"]')).toHaveCount(0)
    await dialog.getByRole('button', { name: 'Отмена', exact: true }).click()
    await closeDialog(page)

    // Отдельная сессия обычного пользователя — для проверки отключения доступа.
    const otherContext = await browser.newContext({
      baseURL: BASE_URL,
      viewport: { width: 1280, height: 900 },
      locale: 'ru-RU',
      colorScheme: 'light',
    })
    const otherPage = await otherContext.newPage()
    try {
      await loginAs(otherPage, USER_EMAIL_NEW, USER_PASSWORD)
      await expect(otherPage).toHaveURL(/\/hosts$/)

      const regular = regularRow(page, USER_EMAIL_NEW)
      await expect(regular.locator('td').nth(3)).toContainText('Активен')
      await regular.getByRole('button', { name: 'Отключить пользователя', exact: true }).click()
      dialog = page.getByRole('dialog')
      await expect(dialog.getByRole('heading', { name: 'Отключить пользователя?' })).toBeVisible()
      await expect(dialog).toContainText(USER_NEW_NAME)
      await expect(dialog).toContainText('все его активные сессии будут завершены')
      // Дожидаемся завершения анимации модального окна перед снимком для документации.
      await expect(dialog).toHaveCSS('opacity', '1')
      await page.waitForTimeout(260)
      await screenshot(page, 'user-disable-confirm', false)
      const disableResponse = page.waitForResponse(
        (response) =>
          response.url().endsWith('/disable/') && response.request().method() === 'POST',
      )
      await dialog.getByRole('button', { name: 'Отключить', exact: true }).click()
      expect((await disableResponse).status()).toBe(200)
      await closeDialog(page)
      await expect(regularRow(page, USER_EMAIL_NEW).locator('td').nth(3)).toContainText('Отключён')
      await expect(
        regularRow(page, USER_EMAIL_NEW).getByRole('button', { name: 'Включить пользователя', exact: true }),
      ).toBeVisible()

      // Ранее выданная сессия перестаёт работать, повторный вход с паролем отклоняется.
      await otherPage.reload()
      await expect(otherPage).toHaveURL(/\/login/)
      await expect(otherPage.locator('#login')).toBeVisible()
      await otherPage.locator('#login').fill(USER_EMAIL_NEW)
      await otherPage.locator('#password').fill(USER_PASSWORD)
      const deniedLogin = otherPage.waitForResponse(
        (response) =>
          response.url().endsWith('/api/auth/login/') && response.request().method() === 'POST',
      )
      await otherPage.getByRole('button', { name: 'Войти', exact: true }).click()
      expect((await deniedLogin).status()).toBe(401)
      await expect(otherPage.locator('.login-form .form-alert[role="alert"]')).toContainText(
        'Неверный логин или пароль.',
      )

      // Поиск и фильтры работают по списку.
      await searchUsers(page, 'Сотрудник')
      await expect(page.locator('.users-table tbody tr')).toHaveCount(1)
      await expect(regularRow(page, USER_EMAIL_NEW)).toBeVisible()
      await expect(page.locator('#users-search')).toHaveValue('Сотрудник')
      await page.getByRole('button', { name: 'Очистить поиск' }).click()
      await expect(page.locator('#users-search')).toHaveValue('')
      await expect(regularRow(page, USER_EMAIL_NEW)).toBeVisible()
      await scopeToQaUsers(page)
      await expect(page.locator('.users-table tbody tr')).toHaveCount(2)

      await page.locator('#filter-status').selectOption('inactive')
      await expect(page.locator('.users-table tbody tr')).toHaveCount(1)
      await expect(regularRow(page, USER_EMAIL_NEW).locator('td').nth(3)).toContainText('Отключён')
      await page.locator('#filter-role').selectOption('admin')
      await expect(page.locator('.users-table tbody tr')).toHaveCount(0)
      await expect(page.getByRole('heading', { name: 'Пользователи не найдены' })).toBeVisible()
      await page.getByRole('button', { name: 'Сбросить фильтры', exact: true }).click()
      await expect(page.locator('#users-search')).toHaveValue('')
      await expect(page.locator('#filter-status')).toHaveValue('')
      await expect(page.locator('#filter-role')).toHaveValue('')
      await expect(regularRow(page, USER_EMAIL_NEW)).toBeVisible()
      await scopeToQaUsers(page)
      await expect(page.locator('.users-table tbody tr')).toHaveCount(2)

      // Включение возвращает доступ с прежним паролем и разделами.
      await regularRow(page, USER_EMAIL_NEW)
        .getByRole('button', { name: 'Включить пользователя', exact: true })
        .click()
      dialog = page.getByRole('dialog')
      await expect(dialog.getByRole('heading', { name: 'Включить пользователя?' })).toBeVisible()
      const enableResponse = page.waitForResponse(
        (response) =>
          response.url().endsWith('/enable/') && response.request().method() === 'POST',
      )
      await dialog.getByRole('button', { name: 'Включить', exact: true }).click()
      expect((await enableResponse).status()).toBe(200)
      await closeDialog(page)
      await expect(regularRow(page, USER_EMAIL_NEW).locator('td').nth(3)).toContainText('Активен')
      await expect(regularRow(page, USER_EMAIL_NEW).locator('td').nth(2)).toContainText('Туннели')

      await loginAs(otherPage, USER_EMAIL_NEW, USER_PASSWORD)
      await expect(otherPage).toHaveURL(/\/hosts$/)
      await expect(otherPage.getByRole('heading', { level: 1, name: 'Хосты' })).toBeVisible()
      await expect(otherPage.locator('.hosts-page')).toBeVisible()
      await expect(
        otherPage.getByRole('heading', { name: 'Находится в разработке', exact: true }),
      ).toHaveCount(0)
    } finally {
      await otherContext.close()
    }

    // Удаление: подтверждение с email, запись исчезает, root по-прежнему не отображается.
    await regularRow(page, USER_EMAIL_NEW)
      .getByRole('button', { name: 'Удалить пользователя', exact: true })
      .click()
    dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('heading', { name: 'Удалить пользователя?' })).toBeVisible()
    await expect(dialog).toContainText(USER_EMAIL_NEW)
    await expect(dialog).toContainText('без возможности восстановления')
    const deleteResponse = page.waitForResponse(
      (response) =>
        response.url().includes('/api/users/') && response.request().method() === 'DELETE',
    )
    await dialog.getByRole('button', { name: 'Удалить', exact: true }).click()
    expect((await deleteResponse).status()).toBe(204)
    await closeDialog(page)
    await expect(regularRow(page, USER_EMAIL_NEW)).toHaveCount(0)
    await expect(page.locator('.users-table tbody tr')).toHaveCount(1)
    await expect(regularRow(page, ADMIN_EMAIL)).toBeVisible()
    await expect(page.locator('body')).not.toContainText('root@root.root')
  })
})
