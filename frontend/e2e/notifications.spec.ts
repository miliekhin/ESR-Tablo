import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

import { ROOT_LOGIN, ROOT_PASSWORD, loginAs, screenshot } from './support'

type ToastKind = 'info' | 'warning' | 'error'

interface ToastStoreBridge {
  show: (kind: ToastKind, message: string) => number
  items: Array<{ id: number }>
  dismiss: (id: number) => void
}

async function notify(page: Page, kind: ToastKind, message: string): Promise<void> {
  await page.evaluate(
    ({ kind, message }) => {
      const app = document.querySelector('#app') as unknown as {
        __vue_app__: {
          config: {
            globalProperties: {
              $pinia: { _s: Map<string, ToastStoreBridge> }
            }
          }
        }
      }
      const toast = app.__vue_app__.config.globalProperties.$pinia._s.get('toast')
      if (!toast) throw new Error('Хранилище уведомлений недоступно')
      toast.show(kind, message)
    },
    { kind, message },
  )
}

async function dismissActiveToasts(page: Page): Promise<void> {
  await page.evaluate(() => {
    const app = document.querySelector('#app') as unknown as {
      __vue_app__: {
        config: {
          globalProperties: {
            $pinia: { _s: Map<string, ToastStoreBridge> }
          }
        }
      }
    }
    const toast = app.__vue_app__.config.globalProperties.$pinia._s.get('toast')
    if (!toast) return
    for (const item of [...toast.items]) toast.dismiss(item.id)
  })
}

test.describe('Центр уведомлений', () => {
  test.beforeEach(async ({ page }) => {
    await loginAs(page, ROOT_LOGIN, ROOT_PASSWORD)
  })

  test('панель сообщений: категории, дата и время, лимит 32, закрытие и полный текст', async ({
    page,
  }) => {
    const kinds: ToastKind[] = ['info', 'warning', 'error']
    for (let index = 1; index <= 34; index += 1) {
      const kind = kinds[(index - 1) % kinds.length]
      await notify(page, kind, `Уведомление ${index}. Проверка длинного текста сообщения в истории.`)
    }

    const trigger = page.locator('.notifications-trigger')
    await expect(trigger).toHaveAttribute('aria-label', 'Открыть сообщения')
    await expect(trigger.locator('.notifications-badge')).toHaveCount(0)
    expect((await trigger.innerText()).trim()).toBe('')
    await expect(page.locator('.toast-region .toast')).toHaveCount(32)

    // Кликабельность панели важнее активных тостов: после проверки лимита убираем их из стека.
    await dismissActiveToasts(page)
    await expect(page.locator('.toast-region .toast')).toHaveCount(0)

    // История сообщений сохраняется после перезагрузки страницы.
    await page.reload()
    await expect(page.locator('.notifications-badge')).toHaveCount(0)
    await trigger.click()

    const panel = page.locator('#notifications-panel')
    await expect(panel).toBeVisible()
    await expect.poll(() => panel.evaluate((element) => getComputedStyle(element).transform)).toBe('none')
    const panelBox = await panel.boundingBox()
    const viewport = page.viewportSize()
    expect(panelBox).not.toBeNull()
    expect(viewport).not.toBeNull()
    expect(Math.abs((panelBox?.width ?? 0) - 300)).toBeLessThan(1)
    expect(Math.abs((panelBox?.height ?? 0) - (viewport?.height ?? 0))).toBeLessThan(1)
    expect(Math.abs((panelBox?.x ?? 0) + (panelBox?.width ?? 0) - (viewport?.width ?? 0))).toBeLessThan(1)
    expect(await panel.evaluate((element) => Number(getComputedStyle(element.parentElement as HTMLElement).zIndex))).toBe(2500)
    await expect(panel).not.toContainText('Все события системы Табло')
    await expect(panel).not.toContainText('32 / 32')
    await expect(panel).not.toContainText('Хранятся последние 32 сообщения.')
    await expect(panel.locator('.notifications-heading')).toHaveText('Центр уведомлений')
    await expect(panel.getByRole('heading', { name: 'Сообщения', exact: true })).toHaveCount(0)
    await expect(panel.locator('h2')).toHaveCount(0)
    await expect(panel.locator('.notifications-meta')).toHaveCount(0)

    const cards = panel.locator('.notice-card')
    await expect(cards).toHaveCount(32)
    await expect(cards.first()).toContainText('Уведомление 34')
    await expect(cards.first()).toContainText(/\d{2}\.\d{2}\.\d{4}, \d{2}:\d{2}/)
    await expect(cards.first().locator('.notice-card-time')).toHaveAttribute('datetime', /^\d{4}-\d{2}-\d{2}T/)
    await expect(panel.locator('.notice-card--info')).toHaveCount(11)
    await expect(panel.locator('.notice-card--warning')).toHaveCount(10)
    await expect(panel.locator('.notice-card--error')).toHaveCount(11)
    expect(
      await cards.evaluateAll((nodes) => nodes.every((node) => parseFloat(getComputedStyle(node).maxHeight) <= 140)),
    ).toBe(true)

    await screenshot(page, 'notifications-panel')

    // Закрытие карточки удаляет её из истории; счётчик на кнопке не выводится.
    await cards.first().locator('.notice-card-close').click()
    await expect(cards).toHaveCount(31)
    await expect(cards.first()).toContainText('Уведомление 33')
    await expect(trigger.locator('.notifications-badge')).toHaveCount(0)

    // Карточка раскрывается в модальное окно с полным текстом.
    await cards.first().locator('.notice-card-open').click()
    const detail = page.locator('.notice-detail')
    await expect(detail).toBeVisible()
    await expect(detail.locator('.notice-detail-message')).toHaveText(
      'Уведомление 33. Проверка длинного текста сообщения в истории.',
    )
    await expect(detail.locator('.notice-detail-time')).toHaveText(/\d{2}\.\d{2}\.\d{4}, \d{2}:\d{2}/)
    await screenshot(page, 'notifications-detail')
    await page.keyboard.press('Escape')
    await expect(page.locator('.modal-overlay')).toHaveCount(0)
    await expect(panel).toBeVisible()
  })

  test('тосты: стек, размеры, пауза под курсором и пять секунд после ухода курсора', async ({
    page,
  }) => {
    await notify(page, 'info', 'Информационное сообщение для проверки')
    await notify(page, 'warning', 'Предупреждение для проверки')
    await notify(page, 'error', 'Ошибка для проверки')

    const toasts = page.locator('.toast-region .toast')
    await expect(toasts).toHaveCount(3)
    await expect(toasts.last()).toHaveCSS('transform', 'none')
    await expect(page.locator('.toast-region .toast-kind')).toHaveText([
      'Информация',
      'Предупреждение',
      'Ошибка',
    ])
    await expect(page.locator('.toast-region time')).toHaveCount(0)
    expect(await page.locator('.toast-region').evaluate((el) => Number(getComputedStyle(el).zIndex))).toBe(4000)

    const boxes = await toasts.evaluateAll((nodes) =>
      nodes.map((node) => {
        const rect = node.getBoundingClientRect()
        return { top: rect.top, bottom: rect.bottom, right: rect.right, width: rect.width, height: rect.height }
      }),
    )
    for (const box of boxes) {
      expect(box.width).toBeLessThanOrEqual(400)
      expect(box.height).toBeLessThanOrEqual(140)
    }
    expect(boxes[0].bottom).toBeLessThanOrEqual(boxes[1].top)
    expect(boxes[1].bottom).toBeLessThanOrEqual(boxes[2].top)
    expect(Math.abs(boxes[2].right - (page.viewportSize()?.width ?? 0) + 20)).toBeLessThan(1)
    expect(Math.abs(boxes[2].bottom - (page.viewportSize()?.height ?? 0) + 18)).toBeLessThan(1)

    // Курсор на последнем тосте: он не исчезает, пока курсор внутри.
    await toasts.last().hover()
    await page.waitForTimeout(5400)
    await expect(page.locator('.toast-error')).toHaveCount(1)
    await expect(toasts).toHaveCount(1)

    // После ухода курсора тост живёт свои пять секунд и закрывается.
    await page.mouse.move(200, 200)
    await page.waitForTimeout(2200)
    await expect(page.locator('.toast-error')).toHaveCount(1)
    await expect(page.locator('.toast-region .toast')).toHaveCount(0, { timeout: 4500 })
  })

  test('модальное окно сообщения и тосты перекрывают другие модальные окна', async ({ page }) => {
    await page.goto('/settings/users')
    await page.locator('.notifications-trigger').click()
    const emptyPanel = page.locator('#notifications-panel')
    await expect(emptyPanel.locator('.notifications-empty')).toBeVisible()
    await expect(emptyPanel).toContainText('Сообщений пока нет')
    await expect(emptyPanel).not.toContainText('Все события системы Табло')
    await expect(emptyPanel).not.toContainText('Хранятся последние 32 сообщения.')
    await expect(emptyPanel.locator('h2')).toHaveCount(0)
    await page.keyboard.press('Escape')
    await expect(emptyPanel).toHaveCount(0)

    const addUser = page.getByRole('button', { name: 'Добавить пользователя' }).first()
    await addUser.click()
    const overlays = page.locator('.modal-overlay')
    await expect(overlays).toHaveCount(1)
    await expect(overlays.first()).toHaveCSS('z-index', '1000')

    await notify(page, 'warning', 'Предупреждение поверх открытого редактора пользователя')
    const toast = page.locator('.toast-warning')
    await expect(toast).toBeVisible()
    expect(await toast.locator('.toast-open').evaluate((el) => Number(getComputedStyle(el.closest('.toast-region') as HTMLElement).zIndex))).toBe(4000)

    await toast.locator('.toast-open').click()
    await expect(overlays).toHaveCount(2)
    await expect(overlays.nth(0)).toHaveCSS('z-index', '1000')
    await expect(overlays.nth(1)).toHaveCSS('z-index', '3000')
    await expect(overlays.nth(1).locator('.notice-detail')).toContainText(
      'Предупреждение поверх открытого редактора пользователя',
    )

    // В центре базового окна находится уже верхнее окно сообщения, а не редактор под ним.
    const baseBox = await overlays.nth(0).locator('.modal-panel').boundingBox()
    expect(baseBox).not.toBeNull()
    const zAtBaseCenter = await page.evaluate(
      ({ x, y }) => {
        const element = document.elementFromPoint(x, y)
        const overlay = element?.closest('.modal-overlay')
        return overlay ? Number(getComputedStyle(overlay).zIndex) : null
      },
      { x: (baseBox?.x ?? 0) + (baseBox?.width ?? 0) / 2, y: (baseBox?.y ?? 0) + (baseBox?.height ?? 0) / 2 },
    )
    expect(zAtBaseCenter).toBe(3000)
    await screenshot(page, 'notifications-over-modal')

    // Escape закрывает только верхнее окно сообщения, редактор остаётся открыт.
    await page.keyboard.press('Escape')
    await expect(overlays).toHaveCount(1)
    await expect(overlays.first().locator('form')).toBeVisible()
    await expect(page.locator('.notice-detail')).toHaveCount(0)

    await page.keyboard.press('Escape')
    await expect(overlays).toHaveCount(0)
  })

  test('кнопка Очистить внизу панели удаляет историю и активные уведомления', async ({ page }) => {
    const trigger = page.locator('.notifications-trigger')
    const panel = page.locator('#notifications-panel')
    const clearButton = panel.getByRole('button', { name: 'Очистить', exact: true })

    await trigger.click()
    await expect(panel).toBeVisible()
    await expect(clearButton).toBeVisible()
    await expect(clearButton).toBeDisabled()
    const emptyLayout = await panel.evaluate((element) => {
      const panelRect = element.getBoundingClientRect()
      const footer = element.querySelector('.notifications-foot')?.getBoundingClientRect()
      return {
        isLast: element.lastElementChild?.classList.contains('notifications-foot') ?? false,
        bottomGap: footer ? Math.abs(panelRect.bottom - footer.bottom) : null,
      }
    })
    expect(emptyLayout.isLast).toBe(true)
    expect(emptyLayout.bottomGap).not.toBeNull()
    expect(emptyLayout.bottomGap ?? 99).toBeLessThan(1)
    await page.keyboard.press('Escape')
    await expect(panel).toHaveCount(0)

    await notify(page, 'info', 'Информация до очистки')
    await notify(page, 'warning', 'Предупреждение до очистки')
    await notify(page, 'error', 'Ошибка до очистки')
    await expect(page.locator('.toast-region .toast')).toHaveCount(3)

    await trigger.click()
    await expect(panel).toBeVisible()
    await expect(panel.locator('.notice-card')).toHaveCount(3)
    await expect(clearButton).toBeEnabled()
    // Пока открыта панель, тосты не дублируются поверх неё и не перекрывают кнопку.
    await expect(page.locator('.toast-region')).toHaveCount(0)

    await clearButton.click()
    await expect(panel).toBeVisible()
    await expect(panel.locator('.notice-card')).toHaveCount(0)
    await expect(panel.locator('.notifications-empty')).toBeVisible()
    await expect(clearButton).toBeDisabled()
    await expect(panel).toBeFocused()
    await expect(page.locator('.toast-region')).toHaveCount(0)

    const clearedLayout = await panel.evaluate((element) => {
      const panelRect = element.getBoundingClientRect()
      const footer = element.querySelector('.notifications-foot')?.getBoundingClientRect()
      return footer ? Math.abs(panelRect.bottom - footer.bottom) : null
    })
    expect(clearedLayout).not.toBeNull()
    expect(clearedLayout ?? 99).toBeLessThan(1)

    await page.reload()
    await expect(page.locator('#notifications-panel')).toHaveCount(0)
    await trigger.click()
    const reloadedPanel = page.locator('#notifications-panel')
    await expect(reloadedPanel.locator('.notifications-empty')).toBeVisible()
    await expect(reloadedPanel.locator('.notice-card')).toHaveCount(0)
    await expect(
      reloadedPanel.getByRole('button', { name: 'Очистить', exact: true }),
    ).toBeDisabled()

    await notify(page, 'info', 'Сообщение после очистки')
    await expect(reloadedPanel.locator('.notice-card')).toHaveCount(1)
    await expect(
      reloadedPanel.getByRole('button', { name: 'Очистить', exact: true }),
    ).toBeEnabled()
  })
})
