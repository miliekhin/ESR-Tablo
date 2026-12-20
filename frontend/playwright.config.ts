import { defineConfig } from '@playwright/test'

/**
 * E2E-тесты запускаются против уже поднятого стека (`docker compose up -d --build`).
 * Локально на Windows удобно использовать установленный Microsoft Edge:
 *   $env:PW_CHANNEL = 'msedge'
 * В CI без Edge не задавайте PW_CHANNEL — Playwright возьмёт свой Chromium.
 */
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [
    ['list'],
    ['html', { outputFolder: 'playwright-report', open: 'never' }],
  ],
  use: {
    baseURL: process.env.E2E_BASE_URL || 'http://127.0.0.1:8080',
    channel: process.env.PW_CHANNEL || undefined,
    locale: 'ru-RU',
    colorScheme: 'light',
    viewport: { width: 1440, height: 1000 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  outputDir: 'test-results',
})
