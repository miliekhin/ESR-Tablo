import { expect, test } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

test.describe('Аутентификация, макет и темы', () => {
  test('защищённый маршрут ведёт на вход, неверный пароль отклоняется, после входа открывается запрошенный раздел', async ({
    page,
  }) => {
    let routerAvailable = true
    await page.route('**/api/router/availability/', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          available: routerAvailable,
          router_address: '10.7.33.254',
          ping_source: '172.18.0.2',
          reason: routerAvailable ? 'reachable' : 'unreachable',
          checked_at: new Date().toISOString(),
        }),
      })
    })

    await page.goto('/hosts')
    await expect(page).toHaveURL(/\/login\?/)
    expect(new URL(page.url()).searchParams.get('redirect')).toBe('/hosts')
    await expect(page.getByRole('heading', { name: 'С возвращением' })).toBeVisible()
    const showcase = page.locator('.showcase')
    await expect(showcase.getByRole('heading', { level: 1 })).toHaveText('ESR-3250 Табло')
    await expect(showcase).toContainText(
      '— единое веб-пространство для мониторинга и управления маршрутизатором Eltex ESR-3250',
    )
    await expect(showcase.locator('.stage-chip, .showcase-points')).toHaveCount(0)
    await expect(showcase).not.toContainText('Этап 1 · Базовый интерфейс')
    await expect(showcase).not.toContainText('Доступ по ролям')
    await expect(showcase).not.toContainText('Светлая и тёмная темы')
    await expect(showcase).not.toContainText('Адаптивный интерфейс')
    const routerPing = page.locator('.router-ping')
    await expect(routerPing).toHaveAttribute('data-state', 'available')
    await expect(routerPing).toContainText(
      'Роутер доступен: 10.7.33.254. Источник ping: 172.18.0.2',
    )
    await expect(page.locator('.router-art')).toHaveAttribute(
      'aria-label',
      /левый маленький индикатор мигает зелёным, правый — жёлтым/,
    )
    const portFrames = page.locator('.router-art .ra-port-frame')
    const leds = page.locator('.router-art .ra-led')
    await expect(page.locator('.router-art .ra-port')).toHaveCount(8)
    await expect(portFrames).toHaveCount(8)
    await expect(leds).toHaveCount(16)

    // Восемь контурных разъёмов 20×20 собраны в матрицу 2×4 с шагом 25 px.
    // Внутри каждого — два маленьких индикатора 5×5: зелёный слева, жёлтый справа.
    // У верхнего ряда они у верхних углов, у нижнего — у нижних.
    // Контуры корпуса — 3 px, заливки плоские, без градиентов.
    const portGeometry = await portFrames.evaluateAll((nodes) =>
      nodes.map((node) => ({
        x: Number(node.getAttribute('x')),
        y: Number(node.getAttribute('y')),
        width: node.getAttribute('width'),
        height: node.getAttribute('height'),
      })),
    )
    expect(portGeometry).toHaveLength(8)
    for (const port of portGeometry) {
      expect(port.width).toBe('20')
      expect(port.height).toBe('20')
    }
    expect(portGeometry.map((port) => port.x)).toEqual([272, 297, 322, 347, 272, 297, 322, 347])
    expect(portGeometry.map((port) => port.y)).toEqual([96, 96, 96, 96, 121, 121, 121, 121])
    const portFills = await portFrames.evaluateAll((nodes) =>
      nodes.map((node) => getComputedStyle(node).fill),
    )
    expect(portFills).toEqual(Array(8).fill('rgb(10, 33, 58)'))

    const ledGeometry = await leds.evaluateAll((nodes) =>
      nodes.map((node) => ({
        x: Number(node.getAttribute('x')),
        y: Number(node.getAttribute('y')),
        width: node.getAttribute('width'),
        height: node.getAttribute('height'),
        green: node.classList.contains('ra-led--green'),
        yellow: node.classList.contains('ra-led--yellow'),
      })),
    )
    expect(ledGeometry).toHaveLength(16)
    for (let index = 0; index < portGeometry.length; index++) {
      const port = portGeometry[index]
      const left = ledGeometry[index * 2]
      const right = ledGeometry[index * 2 + 1]
      const lightY = port.y + (index < 4 ? 3 : 12)

      expect([left.width, left.height, right.width, right.height]).toEqual(['5', '5', '5', '5'])
      expect(left.green).toBe(true)
      expect(left.yellow).toBe(false)
      expect(right.green).toBe(false)
      expect(right.yellow).toBe(true)
      expect(left.x).toBe(port.x + 3)
      expect(right.x).toBe(port.x + 12)
      expect(left.y).toBe(lightY)
      expect(right.y).toBe(lightY)
    }
    await expect(page.locator('.router-art .ra-detail')).toHaveCount(7)
    const power = page.locator('.router-art .ra-power')
    await expect(power).toHaveCount(1)
    expect(await power.evaluate((node) => getComputedStyle(node).fill)).toBe('rgb(78, 229, 159)')
    expect(await power.evaluate((node) => getComputedStyle(node).filter)).toMatch(/drop-shadow/)
    const contours = page.locator('.router-art .ra-contour')
    await expect(contours).toHaveCount(2)
    expect(
      await contours.evaluateAll((nodes) => nodes.map((node) => getComputedStyle(node).strokeWidth)),
    ).toEqual(['3px', '3px'])
    await expect(
      page.locator('.router-art linearGradient, .router-art radialGradient'),
    ).toHaveCount(0)
    await expect(page.locator('.router-art [fill^="url("]')).toHaveCount(0)

    // Во время наблюдения каждый маленький индикатор несколько раз меняет состояние:
    // левый — между зелёным и тёмным, правый — между жёлтым и тёмным.
    // Заданный диапазон задержек 200–300 мс проверяется по коду компонента;
    // здесь не ограничиваем верхнюю границу фактической доставки таймеров,
    // потому что она зависит от нагрузки на главный поток браузера.
    const blinkStats = await page.evaluate(
      () =>
        new Promise<Array<{ fixedColor: string; colors: string[]; intervals: number[] }>>((resolve) => {
          const nodes = Array.from(document.querySelectorAll('.router-art .ra-led'))
          const fixedColors = nodes.map((node) =>
            node.classList.contains('ra-led--green') ? 'rgb(78, 229, 159)' : 'rgb(255, 209, 92)',
          )
          const observations: Array<Array<{ at: number; color: string }>> = nodes.map(() => [])
          const observers = nodes.map((node, index) => {
            const observer = new MutationObserver(() => {
              observations[index].push({
                at: performance.now(),
                color: getComputedStyle(node).fill,
              })
            })
            observer.observe(node, { attributes: true, attributeFilter: ['class'] })
            return observer
          })
          window.setTimeout(() => {
            observers.forEach((observer) => observer.disconnect())
            resolve(
              observations.map((events, index) => ({
                fixedColor: fixedColors[index],
                colors: events.map((event) => event.color),
                intervals: events
                  .slice(1)
                  .map((event, index) => Math.round(event.at - events[index].at)),
              })),
            )
          // Анимированный фон использует тот же главный поток, поэтому при
          // замедлении таймеров окно наблюдения с запасом покрывает несколько миганий.
          }, 2500)
        }),
    )
    const offLedColor = 'rgb(10, 33, 58)'
    const greenLedColor = 'rgb(78, 229, 159)'
    const yellowLedColor = 'rgb(255, 209, 92)'
    const allIntervals: number[] = []
    let greenLeds = 0
    let yellowLeds = 0
    for (const led of blinkStats) {
      expect(led.colors.length).toBeGreaterThanOrEqual(4)
      for (const color of led.colors) expect([offLedColor, led.fixedColor]).toContain(color)
      expect(led.colors).toContain(led.fixedColor)
      expect(led.colors).toContain(offLedColor)
      for (let index = 1; index < led.colors.length; index++) {
        expect(led.colors[index]).not.toBe(led.colors[index - 1])
      }
      expect(led.intervals.length).toBeGreaterThanOrEqual(3)
      for (const interval of led.intervals) {
        expect(interval).toBeGreaterThanOrEqual(150)
      }
      allIntervals.push(...led.intervals)
      if (led.fixedColor === greenLedColor) greenLeds += 1
      if (led.fixedColor === yellowLedColor) yellowLeds += 1
    }
    expect(greenLeds).toBe(8)
    expect(yellowLeds).toBe(8)
    expect(new Set(allIntervals).size).toBeGreaterThan(2)

    await expect(page.locator('body')).not.toContainText(/суперадмин/i)
    await expect(page.locator('#login-hint')).toHaveCount(0)
    await screenshot(page, 'login-desktop')

    // Как только ping сообщает о недоступности, круглый индикатор краснеет,
    // а все шестнадцать маленьких индикаторов гаснут и перестают мигать.
    routerAvailable = false
    await expect(routerPing).toHaveAttribute('data-state', 'unavailable', { timeout: 10_000 })
    await expect(routerPing).toContainText(
      'Роутер недоступен: 10.7.33.254. Источник ping: 172.18.0.2',
    )
    expect(await power.evaluate((node) => getComputedStyle(node).fill)).toBe('rgb(255, 93, 93)')
    expect(await power.evaluate((node) => getComputedStyle(node).filter)).toMatch(/drop-shadow/)
    await expect(page.locator('.router-art')).toHaveAttribute(
      'aria-label',
      /круглый индикатор светится красным, маленькие индикаторы погашены и не мигают/,
    )
    await expect(page.locator('.router-art .ra-led.is-on')).toHaveCount(0)
    const unavailableFills = await leds.evaluateAll((nodes) =>
      nodes.map((node) => getComputedStyle(node).fill),
    )
    expect(unavailableFills).toEqual(Array(16).fill('rgb(10, 33, 58)'))
    await page.waitForTimeout(700)
    await expect(page.locator('.router-art .ra-led.is-on')).toHaveCount(0)
    await screenshot(page, 'login-router-unavailable')

    // После восстановления доступности индикаторы снова начинают мигать.
    routerAvailable = true
    await expect(routerPing).toHaveAttribute('data-state', 'available', { timeout: 10_000 })
    await expect(routerPing).toContainText(
      'Роутер доступен: 10.7.33.254. Источник ping: 172.18.0.2',
    )
    expect(await power.evaluate((node) => getComputedStyle(node).fill)).toBe('rgb(78, 229, 159)')
    await expect
      .poll(() => page.locator('.router-art .ra-led.is-on').count(), { timeout: 5_000 })
      .toBeGreaterThan(0)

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
    await expect(sidebar.locator('.sidebar-nav')).not.toContainText('Разделы')
    await expect(sidebar.locator('.nav-caption')).toHaveCount(0)
    await expect(page.locator('body')).not.toContainText(/суперадмин/i)

    // В верхней панели пользователь слева, а кнопка выхода перенесена вниз боковой панели.
    const topbarBox = await topbar.boundingBox()
    const userBox = await page.locator('.current-user').boundingBox()
    expect(topbarBox && userBox).toBeTruthy()
    expect(userBox!.x).toBeLessThan(topbarBox!.x + topbarBox!.width / 2)
    await expect(topbar.getByRole('button', { name: 'Выйти из системы' })).toHaveCount(0)
    // Заглушка осталась только у раздела, который ещё не реализован.
    const pages: Array<{ link: string; path: string; heading: string }> = [
      { link: 'Туннели', path: '/tunnels', heading: 'Туннели' },
    ]
    for (const item of pages) {
      await sidebar.getByRole('link', { name: item.link, exact: true }).click()
      await expect(page).toHaveURL(new RegExp(`${item.path}$`))
      await expect(page.getByRole('heading', { level: 1, name: item.heading })).toBeVisible()
      await expect(
        page.getByRole('heading', { name: 'Находится в разработке', exact: true }),
      ).toBeVisible()
    }

    // «Маршруты» уже показывают статические маршруты из конфигурации роутера.
    await sidebar.getByRole('link', { name: 'Маршруты', exact: true }).click()
    await expect(page).toHaveURL(/\/routes$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Маршруты' })).toBeVisible()
    await expect(page.locator('.routes-page')).toBeVisible()
    await expect(
      page.getByRole('heading', { name: 'Находится в разработке', exact: true }),
    ).toHaveCount(0)

    // «Хосты» уже используют данные IP SLA, а не заглушку.
    await sidebar.getByRole('link', { name: 'Хосты', exact: true }).click()
    await expect(page).toHaveURL(/\/hosts$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Хосты' })).toBeVisible()
    await expect(page.locator('.hosts-page')).toBeVisible()
    await expect(
      page.getByRole('heading', { name: 'Находится в разработке', exact: true }),
    ).toHaveCount(0)

    // «Мониторинг» уже показывает рабочие показатели, а не заглушку.
    await sidebar.getByRole('link', { name: 'Мониторинг', exact: true }).click()
    await expect(page).toHaveURL(/\/monitoring$/)
    await expect(page.getByRole('heading', { level: 1, name: 'Мониторинг' })).toBeVisible()
    await expect(
      page.getByRole('heading', { name: 'Находится в разработке', exact: true }),
    ).toHaveCount(0)

    // Кнопка выхода — с видимой подписью «Выйти» под переключателем темы.
    const logoutButton = sidebar.getByRole('button', { name: 'Выйти из системы' })
    await expect(sidebar.locator('.sidebar-footer .logout-button')).toBeVisible()
    await expect(logoutButton.locator('.logout-label')).toHaveText('Выйти')
    await expect(logoutButton.locator('.logout-label')).toBeVisible()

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
    const logoutBox = await logoutButton.boundingBox()
    const themeBox = await themeToggle.boundingBox()
    expect(logoutBox && themeBox).toBeTruthy()
    expect(themeBox!.y + themeBox!.height).toBeLessThanOrEqual(logoutBox!.y)
    expect(themeBox!.y).toBeGreaterThan(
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
    await expect(logoutButton.locator('.logout-label')).toBeHidden()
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
    await expect(logoutButton.locator('.logout-label')).toBeVisible()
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
    await expect(page.locator('.topbar-right').getByRole('button', { name: 'Выйти из системы' })).toHaveCount(0)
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
    const mobileLogout = sidebar.locator('.sidebar-footer .logout-button')
    await expect(mobileLogout).toBeVisible()
    await expect(mobileLogout).toHaveAccessibleName('Выйти из системы')
    await expect(mobileLogout.locator('.logout-label')).toHaveText('Выйти')
    await expect(mobileLogout.locator('.logout-label')).toBeVisible()
    const mobileLogoutBox = await mobileLogout.boundingBox()
    const mobileThemeBox = await sidebar.locator('.theme-toggle').boundingBox()
    expect(mobileLogoutBox && mobileThemeBox).toBeTruthy()
    expect(mobileThemeBox!.y + mobileThemeBox!.height).toBeLessThanOrEqual(mobileLogoutBox!.y)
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
