<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AppIcon from '../components/AppIcon.vue'
import BrandMark from '../components/BrandMark.vue'
import RouterFrontArt from '../components/RouterFrontArt.vue'
import { ApiError, apiRequest, errorMessage, fieldErrors } from '../api/http'
import { useAuthStore } from '../stores/auth'
import type { RouterAvailability } from '../types'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const login = ref('')
const password = ref('')
const showPassword = ref(false)
const submitting = ref(false)
const serverError = ref('')
const errors = reactive({ login: '', password: '' })
const loginInput = ref<HTMLInputElement | null>(null)
const passwordInput = ref<HTMLInputElement | null>(null)

const sessionExpired = route.query.expired === '1'

const ROUTER_POLL_INTERVAL_MS = 3000

const routerAvailability = ref<RouterAvailability | null>(null)
const routerRequestFailed = ref(false)
let routerPollTimer: number | undefined
let routerAbortController: AbortController | null = null
let routerRequestInFlight = false
let loginPageDisposed = false

type RouterPhase = 'checking' | 'available' | 'unavailable' | 'error'

const routerPhase = computed<RouterPhase>(() => {
  if (routerRequestFailed.value) return 'error'
  if (!routerAvailability.value) return 'checking'
  return routerAvailability.value.available ? 'available' : 'unavailable'
})

const routerArtState = computed<boolean | null>(() => {
  if (routerPhase.value === 'checking') return null
  return routerPhase.value === 'available'
})

const routerStatusText = computed(() => {
  if (routerPhase.value === 'checking') return 'Проверяем доступность роутера…'
  if (routerPhase.value === 'error') return 'Не удалось проверить доступность роутера. Повторяем попытку…'

  const status = routerAvailability.value
  if (!status) return 'Проверяем доступность роутера…'
  const address = status.router_address || 'не указан'
  const source = status.ping_source || 'не определён'
  return `Роутер ${status.available ? 'доступен' : 'недоступен'}: ${address}. Источник ping: ${source}`
})

async function loadRouterAvailability(): Promise<void> {
  if (routerRequestInFlight) return
  routerRequestInFlight = true
  const controller = new AbortController()
  routerAbortController = controller

  try {
    const status = await apiRequest<RouterAvailability>('/router/availability/', {
      signal: controller.signal,
      skipUnauthorizedHandler: true,
    })
    if (loginPageDisposed || controller.signal.aborted) return
    routerAvailability.value = status
    routerRequestFailed.value = false
  } catch {
    if (loginPageDisposed || controller.signal.aborted) return
    routerRequestFailed.value = true
  } finally {
    if (routerAbortController === controller) routerAbortController = null
    routerRequestInFlight = false
  }
}

function handleRouterVisibilityChange(): void {
  if (document.visibilityState === 'visible') void loadRouterAvailability()
}

onMounted(() => {
  void loadRouterAvailability()
  routerPollTimer = window.setInterval(() => {
    if (document.visibilityState === 'visible') void loadRouterAvailability()
  }, ROUTER_POLL_INTERVAL_MS)
  document.addEventListener('visibilitychange', handleRouterVisibilityChange)
})

onBeforeUnmount(() => {
  loginPageDisposed = true
  if (routerPollTimer !== undefined) window.clearInterval(routerPollTimer)
  routerAbortController?.abort()
  document.removeEventListener('visibilitychange', handleRouterVisibilityChange)
})

function validateLogin(): boolean {
  const value = login.value.trim()
  if (!value) {
    errors.login = 'Введите логин.'
    return false
  }
  if (value.length > 254) {
    errors.login = 'Логин слишком длинный.'
    return false
  }
  errors.login = ''
  return true
}

function validatePassword(): boolean {
  if (!password.value) {
    errors.password = 'Введите пароль.'
    return false
  }
  if (password.value.length > 128) {
    errors.password = 'Пароль слишком длинный.'
    return false
  }
  errors.password = ''
  return true
}

function clearServerError(): void {
  serverError.value = ''
}

async function submit(): Promise<void> {
  if (submitting.value) return
  serverError.value = ''
  const loginOk = validateLogin()
  const passwordOk = validatePassword()
  if (!loginOk || !passwordOk) {
    await nextTick()
    ;(loginOk ? passwordInput.value : loginInput.value)?.focus()
    return
  }

  submitting.value = true
  try {
    await auth.login(login.value.trim(), password.value)
    const requested = typeof route.query.redirect === 'string' ? route.query.redirect : null
    const isSafeRedirect =
      requested !== null &&
      requested.startsWith('/') &&
      !requested.startsWith('//') &&
      requested !== '/login' &&
      requested !== '/'
    await router.replace(isSafeRedirect ? requested : auth.homeRoute())
  } catch (error) {
    const mapped = error instanceof ApiError ? fieldErrors(error) : {}
    if (mapped.login) errors.login = mapped.login
    if (mapped.password) errors.password = mapped.password
    if (mapped.login || mapped.password) {
      await nextTick()
      ;(mapped.login ? loginInput.value : passwordInput.value)?.focus()
    } else {
      serverError.value =
        error instanceof ApiError && error.status === 401
          ? error.message
          : errorMessage(error, 'Не удалось войти. Попробуйте ещё раз.')
    }
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <section class="showcase" aria-label="О системе ESR-3250 Табло">
      <div class="showcase-grid" aria-hidden="true"></div>
      <div class="showcase-glow showcase-glow-a" aria-hidden="true"></div>
      <div class="showcase-glow showcase-glow-b" aria-hidden="true"></div>

      <header class="showcase-header">
        <div class="showcase-brand">
          <BrandMark :size="42" />
          <div class="showcase-brand-copy">
            <strong>ESR-3250</strong>
            <span>Табло</span>
          </div>
        </div>
        <span class="stage-chip">Этап 1 · Базовый интерфейс</span>
      </header>

      <div class="showcase-body">
        <p class="showcase-eyebrow"><span></span>Панель управления и мониторинга</p>
        <h1>Роутер ESR-3250<br />под контролем.<br /><em>В одном окне.</em></h1>
        <p class="showcase-lead">
          ESR-3250 Табло — единое веб-пространство для мониторинга и управления
          маршрутизатором Eltex ESR-3250.
        </p>

        <RouterFrontArt class="showcase-router" :available="routerArtState" />

        <div
          class="router-ping"
          :class="`is-${routerPhase}`"
          :data-state="routerPhase"
          role="status"
        >
          <span class="router-ping-icon" aria-hidden="true">
            <span v-if="routerPhase === 'checking'" class="spinner spinner-sm"></span>
            <AppIcon
              v-else
              :name="routerPhase === 'available' ? 'check' : 'alert-circle'"
              :size="15"
            />
          </span>
          <p>{{ routerStatusText }}</p>
        </div>

        <ul class="showcase-points">
          <li><AppIcon name="shield-check" :size="16" /><span>Доступ по ролям</span></li>
          <li><AppIcon name="sun" :size="16" /><span>Светлая и тёмная темы</span></li>
          <li><AppIcon name="server" :size="16" /><span>Адаптивный интерфейс</span></li>
        </ul>
      </div>

      <footer class="showcase-footer">
        <span>Eltex ESR-3250</span>
        <span class="footer-dot"></span>
        <span>Веб-интерфейс Табло</span>
      </footer>
    </section>

    <main class="login-panel">
      <div class="login-box">
        <div class="mobile-brand">
          <BrandMark :size="38" />
          <div class="mobile-brand-copy">
            <strong>ESR-3250</strong>
            <span>Табло</span>
          </div>
        </div>

        <div class="login-heading">
          <span class="login-kicker">Вход в систему</span>
          <h2>С возвращением</h2>
          <p>Войдите, чтобы перейти к работе с ESR-3250 Табло.</p>
        </div>

        <div v-if="sessionExpired && !serverError" class="form-alert info login-notice" role="status">
          <AppIcon name="info" :size="17" />
          <span>Сессия завершена. Войдите снова, чтобы продолжить работу.</span>
        </div>

        <form class="login-form" novalidate @submit.prevent="submit">
          <div class="field">
            <label class="field-label" for="login">
              Логин <span class="field-required" aria-hidden="true">*</span>
            </label>
            <input
              id="login"
              ref="loginInput"
              v-model="login"
              class="input login-input"
              type="text"
              name="login"
              inputmode="email"
              autocomplete="username"
              autocapitalize="none"
              spellcheck="false"
              maxlength="254"
              placeholder="Email или логин"
              required
              autofocus
              :aria-invalid="Boolean(errors.login)"
              :aria-describedby="errors.login ? 'login-error' : undefined"
              :disabled="submitting"
              @blur="validateLogin"
              @input="errors.login = ''; clearServerError()"
            />
            <p v-if="errors.login" id="login-error" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />{{ errors.login }}
            </p>
          </div>

          <div class="field">
            <label class="field-label" for="password">
              Пароль <span class="field-required" aria-hidden="true">*</span>
            </label>
            <div class="input-wrapper">
              <input
                id="password"
                ref="passwordInput"
                v-model="password"
                class="input"
                :type="showPassword ? 'text' : 'password'"
                name="password"
                autocomplete="current-password"
                maxlength="128"
                placeholder="Введите пароль"
                required
                :aria-invalid="Boolean(errors.password)"
                :aria-describedby="errors.password ? 'password-error' : undefined"
                :disabled="submitting"
                @blur="validatePassword"
                @input="errors.password = ''; clearServerError()"
              />
              <button
                type="button"
                class="input-affix"
                :aria-label="showPassword ? 'Скрыть пароль' : 'Показать пароль'"
                :title="showPassword ? 'Скрыть пароль' : 'Показать пароль'"
                :aria-pressed="showPassword"
                :disabled="submitting"
                @click="showPassword = !showPassword"
              >
                <AppIcon :name="showPassword ? 'eye-off' : 'eye'" :size="18" />
              </button>
            </div>
            <p v-if="errors.password" id="password-error" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />{{ errors.password }}
            </p>
          </div>

          <div v-if="serverError" class="form-alert" role="alert">
            <AppIcon name="alert-circle" :size="17" />
            <span>{{ serverError }}</span>
          </div>

          <button type="submit" class="btn btn-primary btn-lg btn-block login-submit" :disabled="submitting">
            <span v-if="submitting" class="spinner" aria-hidden="true"></span>
            <span>{{ submitting ? 'Входим…' : 'Войти' }}</span>
            <AppIcon v-if="!submitting" name="arrow-right" :size="18" />
          </button>
        </form>

        <p class="login-help">
          Доступ к системе выдаёт администратор Табло. Если вы забыли пароль, обратитесь к нему.
        </p>
      </div>

      <footer class="login-footer">
        <AppIcon name="lock" :size="13" />
        <span>ESR-3250 Табло · Безопасный вход</span>
      </footer>
    </main>
  </div>
</template>

<style scoped>
.login-page {
  display: grid;
  grid-template-columns: minmax(0, 1.04fr) minmax(0, 0.96fr);
  min-height: 100vh;
  min-height: 100dvh;
  background: var(--bg);
}

/* ---------- Левая витрина ---------- */

.showcase {
  position: relative;
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  min-height: 100dvh;
  padding: 38px 46px 28px;
  overflow: hidden;
  background:
    radial-gradient(900px 600px at 82% 8%, rgb(59 130 246 / 0.36), transparent 62%),
    linear-gradient(155deg, #08172f 0%, #0a1b38 45%, #071329 100%);
  color: #f4f8ff;
  isolation: isolate;
}

.showcase-grid {
  position: absolute;
  inset: 0;
  z-index: -1;
  background-image:
    linear-gradient(rgb(255 255 255 / 0.045) 1px, transparent 1px),
    linear-gradient(90deg, rgb(255 255 255 / 0.045) 1px, transparent 1px);
  background-size: 54px 54px;
  mask-image: linear-gradient(180deg, rgb(0 0 0 / 0.8), transparent 72%);
  -webkit-mask-image: linear-gradient(180deg, rgb(0 0 0 / 0.8), transparent 72%);
}

.showcase-glow {
  position: absolute;
  z-index: -1;
  border-radius: 50%;
  filter: blur(10px);
  pointer-events: none;
}

.showcase-glow-a {
  top: -170px;
  right: -130px;
  width: 480px;
  height: 480px;
  background: radial-gradient(circle, rgb(55 131 255 / 0.28), transparent 68%);
}

.showcase-glow-b {
  bottom: -230px;
  left: -140px;
  width: 560px;
  height: 560px;
  background: radial-gradient(circle, rgb(56 189 248 / 0.13), transparent 68%);
}

.showcase-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex: none;
}

.showcase-brand {
  display: flex;
  align-items: center;
  gap: 12px;
}

.showcase-brand-copy {
  display: flex;
  flex-direction: column;
  line-height: 1.12;
}

.showcase-brand-copy strong {
  font-size: 18px;
  font-weight: 800;
  letter-spacing: 0.015em;
}

.showcase-brand-copy span {
  margin-top: 2px;
  color: #a8c4ee;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.stage-chip {
  display: inline-flex;
  align-items: center;
  min-height: 28px;
  padding: 4px 11px;
  border: 1px solid rgb(255 255 255 / 0.14);
  border-radius: var(--radius-pill);
  background: rgb(255 255 255 / 0.055);
  color: #b9d0f2;
  font-size: 11.5px;
  font-weight: 500;
  letter-spacing: 0.01em;
  white-space: nowrap;
}

.showcase-body {
  display: flex;
  flex: 1;
  flex-direction: column;
  justify-content: center;
  width: 100%;
  max-width: 680px;
  margin: 0 auto;
  padding: 32px 0 18px;
}

.showcase-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  margin: 0 0 18px;
  color: #9fc4ff;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.11em;
  text-transform: uppercase;
}

.showcase-eyebrow span {
  width: 24px;
  height: 1px;
  background: #70a9ff;
}

.showcase-body h1 {
  margin: 0;
  font-size: clamp(34px, 3.55vw, 54px);
  font-weight: 700;
  letter-spacing: -0.035em;
  line-height: 1.06;
}

.showcase-body h1 em {
  color: #8db8ff;
  font-style: normal;
  background: linear-gradient(95deg, #9cc6ff, #6aa8ff 60%, #93ddff);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

.showcase-lead {
  max-width: 520px;
  margin: 19px 0 0;
  color: #a9bddc;
  font-size: 14.5px;
  line-height: 1.65;
}

figure.showcase-router {
  width: calc(100% + 56px);
  max-width: 736px;
  margin: 10px -28px 2px;
}

.router-ping {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  gap: 8px;
  max-width: 100%;
  min-height: 31px;
  margin-top: 2px;
  padding: 6px 13px 6px 10px;
  border: 1px solid rgb(168 198 227 / 0.2);
  border-radius: var(--radius-pill);
  background: rgb(10 32 58 / 0.72);
  color: #c4d5eb;
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.35;
  text-align: left;
  transition:
    border-color 240ms var(--ease),
    background-color 240ms var(--ease),
    color 240ms var(--ease);
}

.router-ping p {
  margin: 0;
  overflow-wrap: anywhere;
}

.router-ping-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  flex: none;
  color: #a8c6e3;
}

.router-ping.is-available {
  border-color: rgb(78 229 159 / 0.28);
  background: rgb(10 43 50 / 0.62);
  color: #b8f0d5;
}

.router-ping.is-available .router-ping-icon {
  color: #4ee59f;
}

.router-ping.is-unavailable,
.router-ping.is-error {
  border-color: rgb(255 93 93 / 0.28);
  background: rgb(55 21 36 / 0.62);
  color: #ffc0c0;
}

.router-ping.is-unavailable .router-ping-icon,
.router-ping.is-error .router-ping-icon {
  color: #ff6b6b;
}

.router-ping-icon .spinner {
  width: 14px;
  height: 14px;
  border-width: 2px;
}

.showcase-points {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 24px;
  margin-top: 8px;
  color: #9cb4d6;
  font-size: 12.5px;
}

.showcase-points li {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  white-space: nowrap;
}

.showcase-points svg {
  color: #7ea9ec;
}

.showcase-footer {
  display: flex;
  align-items: center;
  gap: 9px;
  flex: none;
  color: #7691b8;
  font-size: 11.5px;
  letter-spacing: 0.02em;
}

.footer-dot {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: currentColor;
}

/* ---------- Правая панель с формой ---------- */

.login-panel {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  min-height: 100dvh;
  padding: 40px 32px 26px;
  background:
    radial-gradient(700px 420px at 85% 100%, rgb(var(--accent-rgb) / 0.07), transparent 68%),
    var(--bg);
}

.login-box {
  width: 100%;
  max-width: 392px;
  margin: auto;
}

.mobile-brand {
  display: none;
  align-items: center;
  gap: 11px;
  margin-bottom: 38px;
}

.mobile-brand-copy {
  display: flex;
  flex-direction: column;
  line-height: 1.12;
}

.mobile-brand-copy strong {
  color: var(--text);
  font-size: 17px;
  font-weight: 800;
  letter-spacing: 0.015em;
}

.mobile-brand-copy span {
  margin-top: 2px;
  color: var(--text-3);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.login-heading {
  margin-bottom: 28px;
}

.login-kicker {
  display: inline-block;
  margin-bottom: 12px;
  color: var(--accent-text);
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.13em;
  text-transform: uppercase;
}

.login-heading h2 {
  color: var(--text);
  font-size: 31px;
  font-weight: 700;
  letter-spacing: -0.03em;
  line-height: 1.15;
}

.login-heading p {
  margin-top: 9px;
  color: var(--text-2);
  font-size: 14px;
  line-height: 1.55;
}

.login-notice {
  margin-bottom: 20px;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.login-input {
  height: 46px;
  padding-left: 14px;
  font-size: 14.5px;
}

.login-form .input {
  height: 46px;
}

.login-submit {
  height: 48px;
  margin-top: 4px;
}

.login-submit svg {
  transition: transform var(--dur) var(--ease);
}

.login-submit:hover:not(:disabled) svg {
  transform: translateX(3px);
}

.login-help {
  margin-top: 24px;
  padding-top: 20px;
  border-top: 1px solid var(--border);
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.65;
}

.login-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  flex: none;
  margin-top: 32px;
  color: var(--text-3);
  font-size: 11.5px;
}

/* ---------- Адаптивность ---------- */

@media (max-width: 1180px) {
  .showcase {
    padding-left: 34px;
    padding-right: 34px;
  }
}

@media (max-height: 820px) and (min-width: 861px) {
  .showcase {
    padding-top: 28px;
    padding-bottom: 20px;
  }

  .showcase-body {
    padding-top: 20px;
    padding-bottom: 8px;
  }

  .showcase-body h1 {
    font-size: clamp(32px, 3.1vw, 46px);
  }

  .showcase-lead {
    margin-top: 13px;
  }

  figure.showcase-router {
    margin-top: 2px;
    margin-bottom: 0;
  }

  .router-ping {
    margin: 6px 0 4px;
  }

  .showcase-points {
    margin-top: 0;
  }
}

@media (max-width: 860px) {
  .login-page {
    display: block;
    background:
      radial-gradient(720px 460px at 100% 0%, rgb(var(--accent-rgb) / 0.1), transparent 65%),
      var(--bg);
  }

  .showcase {
    display: none;
  }

  .login-panel {
    min-height: 100vh;
    min-height: 100dvh;
    padding: 32px 24px 24px;
    background: transparent;
  }

  .mobile-brand {
    display: flex;
  }

  .login-box {
    max-width: 420px;
    margin-top: auto;
    margin-bottom: auto;
    padding: 30px 30px 28px;
    border: 1px solid var(--border);
    border-radius: var(--radius-xl);
    background: var(--surface);
    box-shadow: var(--shadow-md);
  }
}

@media (max-width: 480px) {
  .login-panel {
    padding: 22px 16px 18px;
    justify-content: flex-start;
  }

  .login-box {
    margin-top: 16px;
    padding: 24px 20px 22px;
    border: none;
    background: transparent;
    box-shadow: none;
  }

  .mobile-brand {
    margin-bottom: 30px;
  }

  .login-heading {
    margin-bottom: 24px;
  }

  .login-heading h2 {
    font-size: 27px;
  }

  .login-footer {
    margin-top: 26px;
  }
}
</style>
