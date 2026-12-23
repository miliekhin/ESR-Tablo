<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import { apiRequest, errorMessage, fieldErrors } from '../api/http'
import AppIcon from '../components/AppIcon.vue'
import PageHeader from '../components/PageHeader.vue'
import RouterAvailabilityBadge from '../components/RouterAvailabilityBadge.vue'
import RouterFrontArt from '../components/RouterFrontArt.vue'
import { useToastStore } from '../stores/toast'
import type { RouterAvailability, RouterSettingsResponse } from '../types'

const toast = useToastStore()

const savedAddress = ref('')
const form = reactive({ address: '' })
const loading = ref(true)
const saving = ref(false)
const loadError = ref('')
const generalError = ref('')
const addressError = ref('')

const ROUTER_AVAILABILITY_POLL_MS = 3000
const ROUTER_AVAILABILITY_DEBOUNCE_MS = 450

const availability = ref<RouterAvailability | null>(null)
const availabilityError = ref('')
let availabilityAbort: AbortController | null = null
let availabilityDebounce: number | undefined
let availabilityPoll: number | undefined
let availabilitySequence = 0
let availabilityRejected = false

type AvailabilityPhase = 'idle' | 'checking' | 'available' | 'unavailable' | 'error'

const dirty = computed(() => form.address.trim() !== savedAddress.value)
const checkedAddress = computed(() => form.address.trim())

const availabilityPhase = computed<AvailabilityPhase>(() => {
  if (!checkedAddress.value) return 'idle'
  if (availabilityError.value) return 'error'
  if (!availability.value) return 'checking'
  return availability.value.available ? 'available' : 'unavailable'
})

const availabilityArtState = computed<boolean | null>(() => {
  if (availabilityPhase.value === 'available') return true
  if (availabilityPhase.value === 'unavailable') return false
  return null
})

const availabilityText = computed(() => {
  if (availabilityPhase.value === 'idle') {
    return 'Введите адрес роутера, чтобы проверить доступность.'
  }
  if (availabilityPhase.value === 'checking') {
    return 'Проверяем доступность роутера…'
  }
  if (availabilityPhase.value === 'error') {
    return availabilityError.value || 'Не удалось проверить доступность роутера.'
  }

  const status = availability.value
  if (!status) return 'Проверяем доступность роутера…'
  const address = status.router_address || checkedAddress.value
  const source = status.ping_source || 'не определён'
  return `Роутер ${status.available ? 'доступен' : 'недоступен'}: ${address}. Источник ping: ${source}`
})

let isMounted = true
let activeRequest: AbortController | null = null

watch(
  () => form.address,
  () => {
    addressError.value = ''
    generalError.value = ''
    scheduleAvailabilityCheck()
  },
)

function focusAddress(): void {
  void nextTick(() => document.getElementById('router-address')?.focus())
}

function cancelAvailabilityCheck(): void {
  availabilitySequence += 1
  availabilityAbort?.abort()
  availabilityAbort = null
  if (availabilityDebounce !== undefined) {
    window.clearTimeout(availabilityDebounce)
    availabilityDebounce = undefined
  }
}

function scheduleAvailabilityCheck(): void {
  cancelAvailabilityCheck()
  availability.value = null
  availabilityError.value = ''
  availabilityRejected = false
  if (loading.value || !checkedAddress.value) return

  availabilityDebounce = window.setTimeout(() => {
    availabilityDebounce = undefined
    void checkAvailability()
  }, ROUTER_AVAILABILITY_DEBOUNCE_MS)
}

async function checkAvailability(): Promise<void> {
  const address = checkedAddress.value
  if (!isMounted || loading.value || saving.value || !address || availabilityRejected) return

  availabilityAbort?.abort()
  const controller = new AbortController()
  const sequence = ++availabilitySequence
  availabilityAbort = controller

  try {
    const status = await apiRequest<RouterAvailability>('/settings/router/availability/', {
      query: { address },
      signal: controller.signal,
    })
    if (!isMounted || sequence !== availabilitySequence || controller.signal.aborted) return
    availability.value = status
    availabilityError.value = ''
    availabilityRejected = false
  } catch (error) {
    if (!isMounted || sequence !== availabilitySequence || controller.signal.aborted) return
    availability.value = null
    const fields = fieldErrors(error)
    availabilityError.value =
      fields.address ?? errorMessage(error, 'Не удалось проверить доступность роутера.')
    availabilityRejected = Boolean(fields.address)
  } finally {
    if (availabilityAbort === controller) availabilityAbort = null
  }
}

function handleAvailabilityVisibilityChange(): void {
  if (document.visibilityState === 'visible' && !saving.value) void checkAvailability()
}

async function load(): Promise<void> {
  activeRequest?.abort()
  cancelAvailabilityCheck()
  availability.value = null
  availabilityError.value = ''
  availabilityRejected = false
  const controller = new AbortController()
  activeRequest = controller
  loading.value = true
  loadError.value = ''
  generalError.value = ''
  addressError.value = ''

  try {
    const response = await apiRequest<RouterSettingsResponse>('/settings/router/', {
      signal: controller.signal,
    })
    if (!isMounted || controller.signal.aborted) return
    savedAddress.value = response.router.address
    form.address = response.router.address
  } catch (error) {
    if (!isMounted || controller.signal.aborted) return
    loadError.value = errorMessage(error, 'Не удалось загрузить настройки роутера.')
  } finally {
    if (isMounted && activeRequest === controller) loading.value = false
  }
}

function resetForm(): void {
  form.address = savedAddress.value
  addressError.value = ''
  generalError.value = ''
  focusAddress()
}

async function save(): Promise<void> {
  if (saving.value) return
  addressError.value = ''
  generalError.value = ''

  const address = form.address.trim()
  if (address.length > 253) {
    addressError.value = 'Адрес не должен превышать 253 символа.'
    focusAddress()
    return
  }

  saving.value = true
  let saved = false
  try {
    const response = await apiRequest<RouterSettingsResponse>('/settings/router/', {
      method: 'PATCH',
      body: { address },
    })
    if (!isMounted) return
    savedAddress.value = response.router.address
    form.address = response.router.address
    saved = true
    toast.success('Адрес роутера сохранён.')
  } catch (error) {
    if (!isMounted) return
    const fields = fieldErrors(error)
    if (fields.address) {
      addressError.value = fields.address
      focusAddress()
    } else {
      generalError.value = errorMessage(error, 'Не удалось сохранить адрес роутера.')
    }
  } finally {
    if (isMounted) {
      saving.value = false
      if (saved) scheduleAvailabilityCheck()
    }
  }
}

onMounted(() => {
  void load()
  availabilityPoll = window.setInterval(() => {
    if (document.visibilityState === 'visible' && !availabilityAbort) void checkAvailability()
  }, ROUTER_AVAILABILITY_POLL_MS)
  document.addEventListener('visibilitychange', handleAvailabilityVisibilityChange)
})

onBeforeUnmount(() => {
  isMounted = false
  activeRequest?.abort()
  cancelAvailabilityCheck()
  if (availabilityPoll !== undefined) window.clearInterval(availabilityPoll)
  document.removeEventListener('visibilitychange', handleAvailabilityVisibilityChange)
})
</script>

<template>
  <div class="router-settings-page">
    <PageHeader
      kicker="Настройки · Сеть"
      title="Роутер"
      description="Укажите адрес ESR-3250, по которому система будет обращаться к устройству."
    />

    <div class="router-layout">
      <div class="router-main">
        <section
          class="router-card"
          aria-labelledby="router-card-title"
          :aria-busy="loading ? 'true' : 'false'"
        >
        <header class="card-header">
          <span class="card-icon" aria-hidden="true">
            <AppIcon name="router" :size="23" />
          </span>
          <div class="card-heading">
            <h2 id="router-card-title">Адрес устройства</h2>
            <p>Одно поле — имя хоста или ip-адрес вашего роутера.</p>
          </div>
        </header>

        <div v-if="loading" class="card-loading" role="status">
          <span class="spinner" aria-hidden="true"></span>
          <span>Загружаем настройки…</span>
        </div>

        <div v-else-if="loadError" class="load-error">
          <div class="form-alert" role="alert">
            <AppIcon name="alert-circle" :size="18" />
            <span>{{ loadError }}</span>
          </div>
          <button type="button" class="btn btn-secondary" @click="load">
            <AppIcon name="refresh" :size="16" />
            Повторить
          </button>
        </div>

        <form v-else class="router-form" novalidate @submit.prevent="save">
          <div v-if="generalError" class="form-alert" role="alert">
            <AppIcon name="alert-circle" :size="18" />
            <span>{{ generalError }}</span>
          </div>

          <div class="field">
            <label class="field-label" for="router-address">
              Имя хоста или ip-адрес
            </label>
            <div class="address-input" :class="{ 'has-error': !!addressError }">
              <span class="address-icon" aria-hidden="true">
                <AppIcon name="router" :size="19" />
              </span>
              <input
                id="router-address"
                v-model="form.address"
                class="input"
                type="text"
                name="address"
                autocomplete="off"
                autocapitalize="off"
                spellcheck="false"
                maxlength="253"
                placeholder="192.168.1.1 или router.local"
                :disabled="saving"
                :aria-invalid="addressError ? 'true' : undefined"
                :aria-describedby="addressError ? 'router-address-error' : 'router-address-hint'"
              />
            </div>
            <p v-if="addressError" id="router-address-error" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="15" />
              <span>{{ addressError }}</span>
            </p>
            <p v-else id="router-address-hint" class="field-hint">
              Без http://, порта и пути. Например: 192.168.1.1 или router.local. Оставьте поле
              пустым, чтобы не указывать адрес.
            </p>
          </div>

          <div class="form-actions">
            <p class="change-note" aria-live="polite">
              <span
                class="status-dot"
                :class="{ saved: !dirty && savedAddress, dirty }"
                aria-hidden="true"
              ></span>
              <span v-if="dirty">Есть несохранённые изменения</span>
              <span v-else-if="savedAddress">Адрес сохранён</span>
              <span v-else>Адрес ещё не указан</span>
            </p>
            <div class="action-buttons">
              <button
                v-if="dirty"
                type="button"
                class="btn btn-secondary"
                :disabled="saving"
                @click="resetForm"
              >
                Отменить
              </button>
              <button type="submit" class="btn btn-primary" :disabled="saving || !dirty">
                <span v-if="saving" class="spinner spinner-sm" aria-hidden="true"></span>
                <AppIcon v-else name="check" :size="17" />
                {{ saving ? 'Сохраняем…' : 'Сохранить адрес' }}
              </button>
            </div>
          </div>
        </form>
        </section>

        <section
          v-if="!loading && !loadError"
          class="router-availability"
          aria-labelledby="router-availability-title"
        >
          <div class="availability-heading">
            <p class="availability-kicker">Проверка доступности</p>
            <h2 id="router-availability-title">Состояние роутера</h2>
          </div>

          <RouterFrontArt class="availability-art" :available="availabilityArtState" />
          <RouterAvailabilityBadge
            class="availability-pill"
            :state="availabilityPhase"
            :message="availabilityText"
          />
          <p class="availability-hint">
            Проверка запускается автоматически, только когда адрес введён, и повторяется
            каждые 3 секунды. Адрес сохраняется отдельно.
          </p>
        </section>
      </div>

      <aside class="router-aside" aria-label="Подсказки по адресу роутера">
        <section class="aside-card">
          <h2>Форматы адреса</h2>
          <ul class="format-list">
            <li>
              <span class="format-badge">IPv4</span>
              <span class="format-copy">
                <strong>192.168.1.1</strong>
                <small>IP-адрес версии 4</small>
              </span>
            </li>
            <li>
              <span class="format-badge">IPv6</span>
              <span class="format-copy">
                <strong>2001:db8::1</strong>
                <small>IP-адрес версии 6</small>
              </span>
            </li>
            <li>
              <span class="format-badge">Домен</span>
              <span class="format-copy">
                <strong>router.local</strong>
                <small>Имя хоста в сети</small>
              </span>
            </li>
          </ul>
        </section>

        <section class="aside-card aside-note">
          <span class="note-icon" aria-hidden="true">
            <AppIcon name="info" :size="18" />
          </span>
          <div>
            <h2>Проверка доступности</h2>
            <p>
              Табло отправляет ICMP ping на введённый адрес. Проверка запускается автоматически
              и повторяется каждые 3 секунды. Сохранение адреса происходит отдельно — кнопкой
              «Сохранить адрес».
            </p>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.router-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 326px;
  gap: 20px;
  align-items: start;
}

.router-main {
  display: flex;
  flex-direction: column;
  gap: 20px;
  min-width: 0;
}

.router-card,
.aside-card {
  border: 1px solid var(--border);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.router-card {
  position: relative;
  padding: clamp(22px, 2.8vw, 32px);
  overflow: hidden;
  border-radius: var(--radius-xl);
  background:
    radial-gradient(420px 240px at 100% 0%, rgb(var(--accent-rgb) / 0.065), transparent 72%),
    var(--surface);
}

.card-header {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding-bottom: 23px;
  border-bottom: 1px solid var(--border);
}

.card-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  flex: none;
  border: 1px solid var(--accent-border);
  border-radius: 14px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.card-heading {
  min-width: 0;
  padding-top: 1px;
}

.card-heading h2,
.aside-card h2 {
  color: var(--text);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.35;
}

.card-heading p {
  margin-top: 4px;
  color: var(--text-2);
  font-size: 13.5px;
  line-height: 1.55;
}

.card-loading {
  display: flex;
  align-items: center;
  gap: 11px;
  min-height: 190px;
  padding: 28px 2px;
  color: var(--text-2);
  font-size: 13.5px;
}

.card-loading .spinner {
  color: var(--accent-text);
}

.load-error {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 16px;
  padding-top: 24px;
}

.load-error .form-alert {
  width: 100%;
}

.router-form {
  display: flex;
  flex-direction: column;
  gap: 22px;
  padding-top: 25px;
}

.address-input {
  position: relative;
}

.address-input .input {
  height: 48px;
  padding-right: 14px;
  padding-left: 44px;
  font-size: 15px;
}

.address-icon {
  position: absolute;
  top: 50%;
  left: 14px;
  z-index: 1;
  display: inline-flex;
  color: var(--text-3);
  transform: translateY(-50%);
  pointer-events: none;
  transition: color var(--dur) var(--ease);
}

.address-input:focus-within .address-icon {
  color: var(--accent-text);
}

.address-input.has-error .address-icon {
  color: var(--danger-text);
}

.form-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 14px 20px;
  padding-top: 2px;
}

.change-note {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.45;
}

.change-note .status-dot {
  color: var(--text-3);
  background: currentColor;
}

.change-note .status-dot.saved {
  color: var(--success);
}

.change-note .status-dot.dirty {
  color: var(--warning);
}

.action-buttons {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 10px;
  margin-left: auto;
}

.router-aside {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.router-availability {
  position: relative;
  overflow: hidden;
  padding: 22px clamp(20px, 2.4vw, 26px);
  border: 1px solid rgb(141 184 255 / 0.14);
  border-radius: var(--radius-xl);
  background:
    linear-gradient(rgb(168 198 227 / 0.055) 1px, transparent 1px) 0 0 / 42px 42px,
    linear-gradient(90deg, rgb(168 198 227 / 0.055) 1px, transparent 1px) 0 0 / 42px 42px,
    radial-gradient(440px 220px at 90% 0%, rgb(47 110 230 / 0.34), transparent 70%),
    linear-gradient(155deg, #07162d 0%, #0b2142 48%, #07142a 100%);
  box-shadow: 0 18px 42px rgb(6 20 42 / 0.14);
  color: #eaf3ff;
}

.availability-heading {
  margin-bottom: 8px;
}

.availability-kicker {
  margin-bottom: 4px;
  color: #91b9ff;
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.11em;
  text-transform: uppercase;
}

.availability-heading h2 {
  color: #f4f8ff;
  font-size: 19px;
  font-weight: 700;
  letter-spacing: -0.02em;
  line-height: 1.3;
}

.availability-art {
  width: 100%;
  max-width: 640px;
  margin: 0 auto 2px;
}

.availability-pill {
  margin-top: 2px;
}

.availability-hint {
  max-width: 560px;
  margin: 9px 0 0;
  color: #8ea9ce;
  font-size: 12px;
  line-height: 1.55;
}

.aside-card {
  padding: 22px;
  border-radius: var(--radius-lg);
}

.aside-card h2 {
  font-size: 14px;
}

.format-list {
  display: flex;
  flex-direction: column;
  gap: 15px;
  margin-top: 17px;
  list-style: none;
}

.format-list li {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}

.format-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  min-height: 26px;
  flex: none;
  padding: 2px 6px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--text-2);
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.format-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.format-copy strong {
  overflow-wrap: anywhere;
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.45;
}

.format-copy small {
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.4;
}

.aside-note {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  border-color: var(--accent-border);
  background: var(--accent-soft);
}

.note-icon {
  display: inline-flex;
  flex: none;
  margin-top: 1px;
  color: var(--accent-text);
}

.aside-note h2 {
  color: var(--text);
}

.aside-note p {
  margin-top: 6px;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.6;
}

@media (max-width: 1180px) {
  .router-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .router-aside {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    align-items: start;
  }
}

@media (max-width: 720px) {
  .router-aside {
    display: flex;
    align-items: stretch;
  }

  .router-card {
    border-radius: var(--radius-lg);
  }

  .router-availability {
    padding: 18px;
    border-radius: var(--radius-lg);
  }

  .availability-heading h2 {
    font-size: 17px;
  }

  .availability-art {
    margin-right: -6px;
    margin-left: -6px;
    width: calc(100% + 12px);
  }

  .card-header {
    gap: 12px;
    padding-bottom: 19px;
  }

  .card-icon {
    width: 42px;
    height: 42px;
    border-radius: 12px;
  }

  .form-actions {
    align-items: stretch;
    flex-direction: column;
  }

  .action-buttons {
    width: 100%;
    margin-left: 0;
  }

  .action-buttons .btn {
    flex: 1;
  }
}
</style>
