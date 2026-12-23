<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import { apiRequest, errorMessage, fieldErrors } from '../api/http'
import AppIcon from '../components/AppIcon.vue'
import PageHeader from '../components/PageHeader.vue'
import { useToastStore } from '../stores/toast'
import type { RouterSettingsResponse } from '../types'

const toast = useToastStore()

const savedAddress = ref('')
const form = reactive({ address: '' })
const loading = ref(true)
const saving = ref(false)
const loadError = ref('')
const generalError = ref('')
const addressError = ref('')

const dirty = computed(() => form.address.trim() !== savedAddress.value)

let isMounted = true
let activeRequest: AbortController | null = null

watch(
  () => form.address,
  () => {
    addressError.value = ''
    generalError.value = ''
  },
)

function focusAddress(): void {
  void nextTick(() => document.getElementById('router-address')?.focus())
}

async function load(): Promise<void> {
  activeRequest?.abort()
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
  try {
    const response = await apiRequest<RouterSettingsResponse>('/settings/router/', {
      method: 'PATCH',
      body: { address },
    })
    if (!isMounted) return
    savedAddress.value = response.router.address
    form.address = response.router.address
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
    if (isMounted) saving.value = false
  }
}

onMounted(() => {
  void load()
})

onBeforeUnmount(() => {
  isMounted = false
  activeRequest?.abort()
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
            <h2>Проверка подключения</h2>
            <p>
              Сейчас адрес только сохраняется в настройках. Система пока не подключается к
              роутеру и не проверяет доступность адреса.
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
