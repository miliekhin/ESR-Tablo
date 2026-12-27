<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue'

import { ApiError, apiRequest, errorMessage, fieldErrors } from '../api/http'
import { useErrorToasts } from '../utils/useErrorToasts'
import type { Role, SectionKey, User, UserPayload } from '../types'
import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'

const props = defineProps<{
  mode: 'create' | 'edit'
  user?: User | null
  isSelf?: boolean
}>()

const emit = defineEmits<{ close: []; saved: [user: User] }>()
const formToasts = useErrorToasts()

const SECTION_META: Array<{ key: SectionKey; title: string; description: string; icon: string }> = [
  { key: 'monitoring', title: 'Мониторинг', description: 'Состояние роутера и ключевые показатели', icon: 'activity' },
  { key: 'hosts', title: 'Хосты', description: 'Устройства и узлы локальной сети', icon: 'server' },
  { key: 'tunnels', title: 'Туннели', description: 'Соединения между сегментами сети', icon: 'tunnel' },
  { key: 'routes', title: 'Маршруты', description: 'Таблица маршрутизации и направления трафика', icon: 'route' },
]

const ROLE_META: Array<{ value: Role; title: string; description: string; icon: string }> = [
  { value: 'user', title: 'Пользователь', description: 'Только просмотр выбранных разделов', icon: 'users' },
  { value: 'admin', title: 'Администратор', description: 'Все разделы и управление пользователями', icon: 'shield-check' },
]

const isEdit = computed(() => props.mode === 'edit')
const isSelf = computed(() => Boolean(props.isSelf))
const submitting = ref(false)
const showPassword = ref(false)
const formEl = ref<HTMLFormElement | null>(null)

const initialSections = (): SectionKey[] => {
  if (!props.user || props.user.role !== 'user') return []
  return SECTION_META.map((item) => item.key).filter((key) => props.user?.allowed_sections.includes(key))
}

const form = reactive<{
  full_name: string
  email: string
  role: Role
  allowed_sections: SectionKey[]
  password: string
}>({
  full_name: props.user?.full_name ?? '',
  email: props.user?.email ?? '',
  role: props.user?.role ?? 'user',
  allowed_sections: initialSections(),
  password: '',
})

type FieldName = 'full_name' | 'email' | 'password' | 'role' | 'allowed_sections'

const errors = reactive<Record<FieldName | 'general', string>>({
  full_name: '',
  email: '',
  password: '',
  role: '',
  allowed_sections: '',
  general: '',
})

function clearError(field: FieldName | 'general'): void {
  errors[field] = ''
  if (field !== 'general') errors.general = ''
  formToasts.resolve('user-form')
}

function validate(): boolean {
  formToasts.resolve('user-form')
  errors.full_name = ''
  errors.email = ''
  errors.password = ''
  errors.role = ''
  errors.allowed_sections = ''
  errors.general = ''

  const fullName = form.full_name.trim()
  const email = form.email.trim()

  if (!fullName) {
    errors.full_name = 'Укажите ФИО пользователя.'
  } else if (fullName.length > 200) {
    errors.full_name = 'ФИО не должно превышать 200 символов.'
  }

  if (!email) {
    errors.email = 'Укажите email.'
  } else if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    errors.email = 'Введите корректный email, например name@example.com.'
  }

  const passwordLength = Array.from(form.password).length
  if (!isEdit.value && !form.password) {
    errors.password = 'Придумайте пароль.'
  } else if (form.password && passwordLength < 8) {
    errors.password = 'Пароль должен содержать не менее 8 символов.'
  } else if (passwordLength > 128) {
    errors.password = 'Пароль должен содержать не более 128 символов.'
  }

  return !errors.full_name && !errors.email && !errors.password && !errors.role && !errors.allowed_sections
}

async function focusFirstInvalid(): Promise<void> {
  await nextTick()
  const order: FieldName[] = ['full_name', 'email', 'password', 'role', 'allowed_sections']
  const first = order.find((field) => errors[field])
  if (first) {
    formEl.value?.querySelector<HTMLElement>(`[name="${first}"]`)?.focus()
  }
}

async function submit(): Promise<void> {
  if (submitting.value) return
  if (!validate()) {
    const message = [errors.full_name, errors.email, errors.password, errors.role, errors.allowed_sections]
      .filter(Boolean)
      .join(' ')
    if (message) formToasts.notify('user-form', message)
    await focusFirstInvalid()
    return
  }
  if (isEdit.value && !props.user) {
    errors.general = 'Не удалось определить редактируемого пользователя. Закройте окно и попробуйте снова.'
    formToasts.notify('user-form', errors.general)
    return
  }

  const payload: UserPayload = {
    full_name: form.full_name.trim(),
    email: form.email.trim().toLowerCase(),
    role: form.role,
    allowed_sections: form.role === 'user' ? [...form.allowed_sections] : [],
  }
  if (form.password) payload.password = form.password

  submitting.value = true
  try {
    let result: { user: User }
    if (isEdit.value && props.user) {
      result = await apiRequest<{ user: User }>(`/users/${props.user.id}/`, { method: 'PATCH', body: payload })
    } else {
      result = await apiRequest<{ user: User }>('/users/', { method: 'POST', body: payload })
    }
    emit('saved', result.user)
  } catch (error) {
    const mapped = fieldErrors(error)
    const known: FieldName[] = ['full_name', 'email', 'password', 'role', 'allowed_sections']
    let hasFieldError = false

    for (const field of known) {
      if (mapped[field]) {
        errors[field] = mapped[field]
        hasFieldError = true
      }
    }

    const general =
      mapped.non_field_errors ??
      mapped.detail ??
      (hasFieldError ? '' : errorMessage(error, 'Не удалось сохранить пользователя. Попробуйте ещё раз.'))
    if (general) errors.general = general

    if (error instanceof ApiError && error.status === 401) {
      // Сессия истекла — глобальный обработчик уже перенаправил на страницу входа.
      return
    }
    const message = [general, ...known.map((field) => errors[field])].filter(Boolean).join(' ')
    if (message) formToasts.notify('user-form', message)
    await focusFirstInvalid()
  } finally {
    submitting.value = false
  }
}

const modalTitle = computed(() => (isEdit.value ? 'Редактирование пользователя' : 'Новый пользователь'))
const submitLabel = computed(() => (isEdit.value ? 'Сохранить изменения' : 'Создать пользователя'))
const autocompletePassword = computed(() => 'new-password')

onBeforeUnmount(() => {
  formToasts.resolve('user-form')
})
</script>

<template>
  <BaseModal
    :title="modalTitle"
    :kicker="isEdit ? 'Управление доступом' : 'Добавление в систему'"
    size="lg"
    :busy="submitting"
    @close="emit('close')"
  >
    <form ref="formEl" class="user-form" novalidate @submit.prevent="submit">
      <div class="form-scroll">
        <div v-if="errors.general" class="form-alert" role="alert">
          <AppIcon name="alert-circle" :size="18" />
          <span>{{ errors.general }}</span>
        </div>

        <section class="form-section" aria-labelledby="account-section-title">
          <div class="section-heading">
            <h3 id="account-section-title">Учётная запись</h3>
            <p>Данные для входа и отображения в системе.</p>
          </div>

          <div class="field">
            <label class="field-label" for="user-full-name">
              ФИО <span class="field-required" aria-hidden="true">*</span>
            </label>
            <input
              id="user-full-name"
              v-model="form.full_name"
              class="input"
              type="text"
              name="full_name"
              placeholder="Например, Иванов Иван Иванович"
              autocomplete="name"
              maxlength="200"
              required
              :disabled="submitting"
              :aria-invalid="errors.full_name ? 'true' : undefined"
              :aria-describedby="errors.full_name ? 'user-full-name-error' : undefined"
              data-autofocus
              @input="clearError('full_name')"
            />
            <p v-if="errors.full_name" id="user-full-name-error" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />
              <span>{{ errors.full_name }}</span>
            </p>
          </div>

          <div class="field">
            <label class="field-label" for="user-email">
              Email <span class="field-required" aria-hidden="true">*</span>
            </label>
            <input
              id="user-email"
              v-model="form.email"
              class="input"
              type="email"
              name="email"
              placeholder="name@example.com"
              autocomplete="email"
              inputmode="email"
              maxlength="254"
              autocapitalize="none"
              spellcheck="false"
              required
              :disabled="submitting"
              :aria-invalid="errors.email ? 'true' : undefined"
              :aria-describedby="errors.email ? 'user-email-error' : 'user-email-hint'"
              @input="clearError('email')"
            />
            <p v-if="errors.email" id="user-email-error" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />
              <span>{{ errors.email }}</span>
            </p>
            <p v-else id="user-email-hint" class="field-hint">Используется как логин для входа в систему.</p>
          </div>

          <div class="field">
            <label class="field-label" for="user-password">
              {{ isEdit ? 'Новый пароль' : 'Пароль' }}
              <span v-if="!isEdit" class="field-required" aria-hidden="true">*</span>
            </label>
            <div class="input-wrapper">
              <input
                id="user-password"
                v-model="form.password"
                class="input"
                :type="showPassword ? 'text' : 'password'"
                name="password"
                :placeholder="isEdit ? 'Оставьте пустым, чтобы не менять' : 'Не менее 8 символов'"
                :autocomplete="autocompletePassword"
                maxlength="128"
                :required="!isEdit"
                :disabled="submitting"
                :aria-invalid="errors.password ? 'true' : undefined"
                :aria-describedby="errors.password ? 'user-password-error' : 'user-password-hint'"
                @input="clearError('password')"
              />
              <button
                type="button"
                class="input-affix"
                :aria-label="showPassword ? 'Скрыть пароль' : 'Показать пароль'"
                :title="showPassword ? 'Скрыть пароль' : 'Показать пароль'"
                :aria-pressed="showPassword"
                tabindex="-1"
                @click="showPassword = !showPassword"
              >
                <AppIcon :name="showPassword ? 'eye-off' : 'eye'" :size="18" />
              </button>
            </div>
            <p v-if="errors.password" id="user-password-error" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />
              <span>{{ errors.password }}</span>
            </p>
            <p v-else id="user-password-hint" class="field-hint">
              {{ isEdit ? 'Оставьте поле пустым, чтобы сохранить текущий пароль.' : 'От 8 до 128 символов.' }}
            </p>
          </div>
        </section>

        <section class="form-section" aria-labelledby="role-section-title">
          <div class="section-heading">
            <h3 id="role-section-title">Роль и доступ</h3>
            <p>Определите, что пользователь сможет видеть в системе.</p>
          </div>

          <div class="field">
            <span id="user-role-label" class="field-label">Роль</span>
            <div class="role-grid" role="radiogroup" aria-labelledby="user-role-label">
              <label
                v-for="roleOption in ROLE_META"
                :key="roleOption.value"
                class="role-card"
                :class="{ 'is-checked': form.role === roleOption.value, 'is-disabled': isSelf || submitting }"
              >
                <input
                  v-model="form.role"
                  class="sr-only"
                  type="radio"
                  name="role"
                  :value="roleOption.value"
                  :disabled="isSelf || submitting"
                  @change="clearError('role')"
                />
                <span class="role-icon">
                  <AppIcon :name="roleOption.icon" :size="19" />
                </span>
                <span class="role-copy">
                  <strong>{{ roleOption.title }}</strong>
                  <small>{{ roleOption.description }}</small>
                </span>
                <span class="radio-mark" aria-hidden="true"></span>
              </label>
            </div>
            <p v-if="errors.role" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />
              <span>{{ errors.role }}</span>
            </p>
            <p v-if="isSelf" class="field-hint">Нельзя изменить собственную роль.</p>
          </div>

          <div v-if="form.role === 'user'" class="field">
            <span id="sections-label" class="field-label">Доступные разделы</span>
            <div class="section-grid" role="group" aria-labelledby="sections-label">
              <label
                v-for="item in SECTION_META"
                :key="item.key"
                class="section-card"
                :class="{ 'is-checked': form.allowed_sections.includes(item.key) }"
              >
                <input
                  v-model="form.allowed_sections"
                  class="sr-only"
                  type="checkbox"
                  name="allowed_sections"
                  :value="item.key"
                  :disabled="submitting"
                  @change="clearError('allowed_sections')"
                />
                <span class="section-icon">
                  <AppIcon :name="item.icon" :size="18" />
                </span>
                <span class="section-copy">
                  <strong>{{ item.title }}</strong>
                  <small>{{ item.description }}</small>
                </span>
                <span class="check-mark" aria-hidden="true">
                  <AppIcon v-if="form.allowed_sections.includes(item.key)" name="check" :size="12" />
                </span>
              </label>
            </div>
            <p v-if="errors.allowed_sections" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />
              <span>{{ errors.allowed_sections }}</span>
            </p>
            <p class="field-hint">
              Можно выбрать один или несколько разделов. Настройки для роли «Пользователь» всегда скрыты.
            </p>
          </div>
          <div v-else class="admin-note">
            <AppIcon name="shield-check" :size="18" />
            <p>Администратор видит все разделы и может создавать, изменять и отключать пользователей.</p>
          </div>
        </section>
      </div>

      <footer class="form-footer">
        <button type="button" class="btn btn-secondary" :disabled="submitting" @click="emit('close')">Отмена</button>
        <button type="submit" class="btn btn-primary" :disabled="submitting">
          <span v-if="submitting" class="spinner spinner-sm" aria-hidden="true"></span>
          {{ submitLabel }}
        </button>
      </footer>
    </form>
  </BaseModal>
</template>

<style scoped>
.user-form {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
}

.form-scroll {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 26px;
  min-height: 0;
  overflow-y: auto;
  padding: 18px 26px 26px;
  overscroll-behavior: contain;
}

.form-alert {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 11px 13px;
  border: 1px solid var(--danger-border);
  border-radius: var(--radius-md);
  background: var(--danger-soft);
  color: var(--danger-text);
  font-size: 13px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.form-alert svg {
  margin-top: 1px;
}

.form-section {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}

.form-section + .form-section {
  padding-top: 23px;
  border-top: 1px solid var(--border);
}

.section-heading {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.section-heading h3 {
  margin: 0;
  color: var(--text);
  font-size: 14.5px;
  font-weight: 700;
  letter-spacing: -0.01em;
}

.section-heading p {
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.5;
}

.role-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.role-card,
.section-card {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
  border: 1px solid var(--border);
  background: var(--surface-2);
  cursor: pointer;
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease),
    box-shadow var(--dur) var(--ease);
}

.role-card {
  padding: 12px 11px;
  border-radius: 14px;
}

.role-card:hover:not(.is-disabled),
.section-card:hover {
  border-color: var(--border-strong);
  background: var(--surface);
}

.role-card.is-checked,
.section-card.is-checked {
  border-color: var(--accent);
  background: var(--accent-soft);
  box-shadow: 0 0 0 3px rgb(var(--accent-rgb) / 0.08);
}

.role-card.is-disabled {
  cursor: default;
  opacity: 0.72;
}

.role-card:focus-within,
.section-card:focus-within {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.role-icon,
.section-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  color: var(--text-2);
}

.role-icon {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  background: var(--surface);
  border: 1px solid var(--border);
}

.role-card.is-checked .role-icon,
.section-card.is-checked .section-icon {
  color: var(--accent-text);
}

.role-icon svg,
.section-icon svg {
  flex: none;
}

.role-copy,
.section-copy {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.role-copy strong,
.section-copy strong {
  color: var(--text);
  font-size: 13px;
  font-weight: 650;
  line-height: 1.35;
}

.role-copy small,
.section-copy small {
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.radio-mark {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 17px;
  height: 17px;
  margin-top: 1px;
  border: 1.5px solid var(--border-strong);
  border-radius: 50%;
  background: var(--surface);
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease);
}

.radio-mark::after {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--on-accent);
  content: '';
  opacity: 0;
  transform: scale(0.4);
  transition:
    opacity var(--dur) var(--ease),
    transform var(--dur) var(--ease);
}

.role-card.is-checked .radio-mark {
  border-color: var(--accent-solid);
  background: var(--accent-solid);
}

.role-card.is-checked .radio-mark::after {
  opacity: 1;
  transform: scale(1);
}

.section-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.section-card {
  align-items: center;
  padding: 11px 12px;
  border-radius: var(--radius-md);
}

.section-icon {
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: var(--surface);
}

.section-card.is-checked .section-icon {
  background: var(--accent-soft-hover);
}

.check-mark {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border: 1.5px solid var(--border-strong);
  border-radius: 6px;
  background: var(--surface);
  color: var(--on-accent);
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease);
}

.section-card.is-checked .check-mark {
  border-color: var(--accent-solid);
  background: var(--accent-solid);
}

.admin-note {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 13px 14px;
  border: 1px solid var(--accent-border);
  border-radius: var(--radius-md);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.admin-note svg {
  margin-top: 1px;
}

.admin-note p {
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.55;
}

.form-footer {
  display: flex;
  flex: none;
  justify-content: flex-end;
  gap: 10px;
  padding: 16px 26px;
  border-top: 1px solid var(--border);
  background: var(--surface);
}

@media (max-width: 640px) {
  .form-scroll {
    padding: 16px 20px 22px;
    gap: 22px;
  }

  .role-grid,
  .section-grid {
    grid-template-columns: 1fr;
  }

  .role-card {
    padding: 11px 12px;
  }

  .form-footer {
    padding: 12px 20px calc(12px + env(safe-area-inset-bottom, 0px));
  }

  .form-footer .btn {
    flex: 1;
    padding-right: 12px;
    padding-left: 12px;
  }
}

@media (max-width: 380px) {
  .form-footer {
    flex-direction: column-reverse;
  }
}
</style>
