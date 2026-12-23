import { expect, test } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

test.describe('Аутентификация, макет и темы', () => {
  test('защищённый маршрут ведёт на вход, неверный пароль отклоняется, после входа открывается запрошенный раздел', async ({
    page,
  }) => {
    await page.goto('/hosts')
    await expect(page).toHaveURL(/\/login\?/)
    expect(new URL(page.url()).searchParams.get('redirect')).toBe('/hosts')
    await expect(page.getByRole('heading', { name: 'С возвращением' })).toBeVisible()
    await expect(page.locator('.showcase')).toContainText('ESR-3250')
    await expect(page.locator('.router-art')).toHaveAttribute(
      'aria-label',
      /индикаторов одновременно мигают жёлтым и красным/,
    )
    const leds = page.locator('.router-art .ra-led')
    await expect(leds).toHaveCount(8)
    const readLedColors = () =>
      leds.evaluateAll((nodes) => nodes.map((node) => getComputedStyle(node).fill))
    const firstColors = await readLedColors()
    expect(new Set(firstColors).size).toBe(1)
    expect(['rgb(255, 209, 92)', 'rgb(255, 98, 98)']).toContain(firstColors[0])
    await expect
      .poll(async () => (await readLedColors())[0], { timeout: 2_000 })
      .not.toBe(firstColors[0])
    const nextColors = await readLedColors()
    expect(new Set(nextColors).size).toBe(1)
    expect(['rgb(255, 209, 92)', 'rgb(255, 98, 98)']).toContain(nextColors[0])
    expect(nextColors[0]).not.toBe(firstColors[0])
    await expect(page.locator('body')).not.toContainText(/суперадмин/i)
    await expect(page.locator('#login-hint')).toHaveCount(0)
    await screenshot(page, 'login-desktop')

    // Пустая форма не отправляется: оба поля подсвечиваются, фокус — на первом.
    let loginRequests = 0
    page.on('request', (request) => {
      if (request.url().endsWith('/api/auth/login/')) loginRequests += 1
    })
    await page.getByRole('button', { name: 'Войти', exact: true }).click()
    await expect(page.locator('#login-error')).toHaveText('Введите логин.')
    await expect(page.locator('#password-error')).toHaveText('Введите пароль.')
    await expect(page.locator('#login')).toBeFocused()
    expect(loginRequests).toBe(0)

    // Неверные данные: понятная ошибка API, без перехода в приложение.
    await page.locator('#login').fill(ROOT_LOGIN)
    await page.locator('#password').fill('definitely-wrong-password')
    await page.getByRole('button', { name: 'Показать пароль' }).click()
    await expect(page.locator('#password')).toHaveAttribute('type', 'text')
    await page.getByRole('button', { name: 'Скрыть пароль' }).click()
    await expect(page.locator('#password')).toHaveAttribute('type', 'password')
    const invalidResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/auth/login/') && response.request().method() === 'POST',
    )
    await page.getByRole('button', { name: 'Войти', exact: true }).click()
    expect((await invalidResponse).status()).toBe(401)
    await expect(page.locator('.login-form .form-alert[role="alert"]')).toContainText(
      'Неверный логин или пароль.',
    )
    await expect(page).toHaveURL(/\/login\?/)
    await expect(page.locator('#login-error')).toHaveCount(0)

    // Успешный вход возвращает на исходно запрошенный защищённый маршрут.
    await page.locator('#password').fill(ROOT_PASSWORD)
    const successResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith('/api/auth/login/') && response.request().method() === 'POST',
    )
    await page.getByRole('button', { name: 'Войти', exact: true }).click()
    expect((await successResponse).status()).toBe(200)
    await expect(page).toHaveURL(/\/hosts$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Хосты' })).toBeVisible()
  })

  test('root видит разделы, заглушки, темы, сворачивание меню и выходит из системы', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await expect(page).toHaveURL(/\/monitoring$/)

    const sidebar = page.locator('aside.sidebar')
    const topbar = page.locator('header.topbar')
    await expect(sidebar).toBeVisible()
    await expect(sidebar).toHaveAttribute('aria-label', 'Боковая панель')
    await expect(page.getByRole('heading', { level: 1, name: 'Мониторинг' })).toBeVisible()
    await expect(page.locator('.project-title')).toHaveCount(0)
    await expect(page.locator('.current-user')).toContainText('root')
    await expect(sidebar).not.toContainText('Этап 1')
    await expect(page.locator('.sidebar-version')).toHaveCount(0)
    await expect(page.locator('body')).not.toContainText(/суперадмин/i)

    // В верхней панели пользователь слева, кнопка выхода — справа.
    const topbarBox = await topbar.boundingBox()
    const userBox = await page.locator('.current-user').boundingBox()
    const logoutBox = await topbar.getByRole('button', { name: 'Выйти из системы' }).boundingBox()
    expect(topbarBox && userBox && logoutBox).toBeTruthy()
    expect(userBox!.x).toBeLessThan(logoutBox!.x)
    expect(logoutBox!.x + logoutBox!.width).toBeGreaterThan(topbarBox!.x + topbarBox!.width * 0.9)
    await screenshot(page, 'monitoring-desktop')

    // Навигация по всем разделам и заглушки «Находится в разработке».
    const pages: Array<{ link: string; path: string; heading: string }> = [
      { link: 'Хосты', path: '/hosts', heading: 'Хосты' },
      { link: 'Туннели', path: '/tunnels', heading: 'Туннели' },
      { link: 'Маршруты', path: '/routes', heading: 'Маршруты' },
      { link: 'Мониторинг', path: '/monitoring', heading: 'Мониторинг' },
    ]
    for (const item of pages) {
      await sidebar.getByRole('link', { name: item.link, exact: true }).click()
      await expect(page).toHaveURL(new RegExp(`${item.path}$`))
      await expect(page.getByRole('heading', { level: 1, name: item.heading })).toBeVisible()
      await expect(
        page.getByRole('heading', { name: 'Находится в разработке', exact: true }),
      ).toBeVisible()
    }

    // Кнопка выхода — только иконка, без видимой подписи.
    const logoutButton = page.getByRole('button', { name: 'Выйти из системы' })
    expect((await logoutButton.innerText()).trim()).toBe('')

    // Настройки — раскрывающийся подраздел с «Пользователями».
    const settingsButton = sidebar.getByRole('button', { name: 'Настройки', exact: true })
    await expect(settingsButton).toBeVisible()
    await settingsButton.click()
    await expect(settingsButton).toHaveAttribute('aria-expanded', 'false')
    await expect(sidebar.locator('#settings-submenu')).toBeHidden()
    await settingsButton.click()
    await expect(settingsButton).toHaveAttribute('aria-expanded', 'true')
    const usersLink = sidebar.getByRole('link', { name: 'Пользователи', exact: true })
    await expect(usersLink).toBeVisible()
    await usersLink.click()
    await expect(page).toHaveURL(/\/settings\/users$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Пользователи' })).toBeVisible()

    // Смена темы находится внизу боковой панели, применяется и запоминается.
    const themeToggle = sidebar.locator('.theme-toggle')
    await expect(themeToggle).toBeVisible()
    await expect(themeToggle).toHaveText('')
    await expect(themeToggle.locator('.theme-icon')).toBeVisible()
    await expect(themeToggle.locator('.theme-switch')).toBeVisible()
    await expect(themeToggle.locator('.theme-copy, .theme-label, .theme-hint')).toHaveCount(0)
    expect((await themeToggle.boundingBox())!.y).toBeGreaterThan(
      (await usersLink.boundingBox())!.y + 100,
    )
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await themeToggle.click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    await expect(sidebar.getByRole('button', { name: 'Включить светлую тему' })).toBeVisible()
    expect(await page.evaluate(() => localStorage.getItem('tablo-theme'))).toBe('dark')
    await page.goto('/monitoring')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    await screenshot(page, 'theme-dark-desktop')
    await sidebar.locator('.theme-toggle').click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    expect(await page.evaluate(() => localStorage.getItem('tablo-theme'))).toBe('light')

    // Сворачивание сайдбара сохраняется после перезагрузки и восстанавливается.
    await sidebar.getByRole('button', { name: 'Свернуть боковую панель' }).click()
    await expect(sidebar).toHaveClass(/is-collapsed/)
    await expect(sidebar.getByRole('button', { name: 'Развернуть боковую панель' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(await page.evaluate(() => localStorage.getItem('tablo-sidebar-collapsed'))).toBe('1')
    await page.reload()
    await expect(sidebar).toHaveClass(/is-collapsed/)
    await expect(sidebar.getByRole('button', { name: 'Развернуть боковую панель' })).toBeVisible()
    await sidebar.getByRole('button', { name: 'Развернуть боковую панель' }).click()
    await expect(sidebar).not.toHaveClass(/is-collapsed/)
    expect(await page.evaluate(() => localStorage.getItem('tablo-sidebar-collapsed'))).toBe('0')

    await logoutButton.click()
    await expect(page).toHaveURL(/\/login$/)
    await expect(page.locator('#login')).toBeVisible()
    await expect(page.locator('.showcase')).toContainText('ESR-3250')
  })
})

test.describe('Мобильная версия', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  test('меню открывается как выдвижная панель, форма пользователя — как bottom sheet', async ({
    page,
  }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
    await expect(page).toHaveURL(/\/monitoring$/)

    const sidebar = page.locator('aside.sidebar')
    await expect(page.getByRole('button', { name: 'Открыть меню' })).toBeVisible()
    await expect(page.locator('.project-title')).toHaveCount(0)
    await expect(page.locator('.current-user')).toContainText('root')
    await expect(page.locator('.topbar-right').getByRole('button', { name: 'Выйти из системы' })).toBeVisible()
    await expect(sidebar).not.toBeInViewport()
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    expect(overflow).toBeLessThanOrEqual(1)

    await page.getByRole('button', { name: 'Открыть меню' }).click()
    await expect(sidebar).toHaveClass(/is-open/)
    await expect(sidebar).toBeInViewport()
    // Ждём завершения CSS-перехода, чтобы скриншот и дальнейшие проверки
    // выполнялись для полностью раскрытой панели.
    await expect
      .poll(async () => {
        const box = await sidebar.boundingBox()
        return box ? Math.round(box.x) : null
      })
      .toBe(0)
    await screenshot(page, 'mobile-navigation', false)

    await sidebar.getByRole('link', { name: 'Маршруты', exact: true }).click()
    await expect(page).toHaveURL(/\/routes$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Маршруты' })).toBeVisible()
    await expect(sidebar).not.toHaveClass(/is-open/)

    // Переход в «Пользователи» доступен и на телефоне.
    await page.getByRole('button', { name: 'Открыть меню' }).click()
    await expect(sidebar).toHaveClass(/is-open/)
    await expect(
      sidebar.getByRole('button', { name: 'Настройки', exact: true }),
    ).toHaveAttribute('aria-expanded', 'true')
    await sidebar.getByRole('link', { name: 'Пользователи', exact: true }).click()
    await expect(page).toHaveURL(/\/settings\/users$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Пользователи' })).toBeVisible()
    await expect(page.locator('.users-panel')).toBeVisible()
    await expect(sidebar).not.toHaveClass(/is-open/)

    const mobileOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    )
    expect(mobileOverflow).toBeLessThanOrEqual(1)

    // Форма добавления открывается нижним листом и помещается в экран.
    await page
      .locator('.page-header')
      .getByRole('button', { name: 'Добавить пользователя', exact: true })
      .click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('heading', { name: 'Новый пользователь' })).toBeVisible()
    await expect(page.locator('body')).toHaveClass(/no-scroll/)
    await expect
      .poll(async () => {
        const box = await dialog.boundingBox()
        return box ? Math.round(box.x) >= 0 && Math.round(box.x + box.width) <= 390 && Math.round(box.y + box.height) <= 844 : false
      })
      .toBe(true)
    await screenshot(page, 'user-form-mobile', false)
    await dialog.getByRole('button', { name: 'Закрыть окно' }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('body')).not.toHaveClass(/no-scroll/)
    await expect(
      page.locator('.page-header').getByRole('button', { name: 'Добавить пользователя', exact: true }),
    ).toBeFocused()
  })
})
