<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'

import { ApiError, apiRequest, errorMessage } from '../api/http'
import { useToastStore } from '../stores/toast'
import type {
  HostCreateOptions,
  HostGroup,
  HostMethod,
  HostRow,
} from '../types'
import { useErrorToasts } from '../utils/useErrorToasts'
import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'

interface HostCreateResult {
  id: number
  host: HostRow | null
  groups: HostGroup[]
}

interface HostCreateErrorData {
  detail?: string
  error_code?: string
  config_lines?: string[]
  rollback_succeeded?: boolean
}

const props = defineProps<{
  groupId?: number | null
  groupName?: string
  host?: HostRow | null
}>()

const emit = defineEmits<{ close: []; created: [result: HostCreateResult]; updated: [result: HostCreateResult] }>()
const toast = useToastStore()
const formToasts = useErrorToasts()
const isEditing = computed(() => Boolean(props.host))
const originalWasIpSla = computed(() => props.host?.method === 'ip_sla')
const editingSlaId = computed(() => props.host?.sla_id ?? props.host?.id ?? '')
const modalTitle = computed(() => (isEditing.value ? 'Редактировать хост' : 'Добавить хост'))
const modalKicker = computed(() => (isEditing.value ? 'ХОСТЫ · РЕДАКТИРОВАНИЕ ХОСТА' : 'ХОСТЫ · НОВЫЙ ХОСТ'))
const submitLabel = computed(() => {
  if (isEditing.value) return submitting.value ? 'Применяем…' : 'Применить'
  return submitting.value ? 'Добавляем…' : 'Добавить хост'
})

const METHODS: Array<{
  value: HostMethod
  title: string
  description: string
  icon: string
}> = [
  {
    value: 'ip_sla',
    title: 'IP SLA на роутере',
    description: 'ICMP-эхо на ESR-3250. Интервал проверки — 30 секунд.',
    icon: 'activity',
  },
  {
    value: 'ping_router',
    title: 'PING на роутере',
    description: 'Периодический PING с ESR-3250 через выбранный источник.',
    icon: 'router',
  },
  {
    value: 'ping_server',
    title: 'PING на текущем сервере',
    description: 'PING с сервера Табло. Конфигурация роутера не изменяется.',
    icon: 'server',
  },
]

const formEl = ref<HTMLFormElement | null>(null)
const options = ref<HostCreateOptions | null>(null)
const optionsLoading = ref(false)
const optionsError = ref('')
const submitting = ref(false)
const configLines = ref<string[]>([])

const form = reactive<{
  method: HostMethod
  name: string
  destination: string
  source_interface: string
  interval_seconds: string
}>({
  method: props.host?.method ?? 'ip_sla',
  name: props.host?.name ?? '',
  destination: props.host?.ip ?? '',
  source_interface: props.host?.source_interface_cli || props.host?.source || '',
  interval_seconds: String(
    props.host?.interval_seconds ??
      (props.host?.method === 'ip_sla' || !props.host ? 30 : 180),
  ),
})

type FieldName = 'method' | 'name' | 'destination' | 'source_interface' | 'interval_seconds'

const errors = reactive<Record<FieldName | 'general', string>>({
  method: '',
  name: '',
  destination: '',
  source_interface: '',
  interval_seconds: '',
  general: '',
})

const needsSource = computed(() => form.method !== 'ping_server')
const needsInterval = computed(() => form.method !== 'ip_sla')
const availableSourceGroups = computed(() =>
  (options.value?.source_groups ?? []).filter(
    (group) => group.key !== 'object_group' || form.method === 'ip_sla',
  ),
)
const groupLabel = computed(() => props.groupName || 'Общая группа')
const formIntro = computed(() =>
  isEditing.value
    ? 'Измените параметры хоста. Поля, отмеченные *, обязательны.'
    : `Новый хост появится в группе «${groupLabel.value}». Поля, отмеченные *, обязательны.`,
)

function clearError(field: FieldName | 'general'): void {
  errors[field] = ''
  if (field !== 'general') errors.general = ''
  if (field !== 'destination') errors.destination = ''
  configLines.value = []
  formToasts.resolve('add-host')
}

function clearAllErrors(): void {
  for (const key of ['method', 'name', 'destination', 'source_interface', 'interval_seconds', 'general'] as const) {
    errors[key] = ''
  }
  configLines.value = []
}

function validateIPv4(value: string): boolean {
  if (!/^(?:\d{1,3}\.){3}\d{1,3}$/.test(value)) return false
  const octets = value.split('.').map(Number)
  if (octets.some((octet) => octet < 0 || octet > 255)) return false
  return value !== '0.0.0.0' && value !== '255.255.255.255'
}

function validate(): boolean {
  formToasts.resolve('add-host')
  clearAllErrors()

  const name = form.name.trim()
  const destination = form.destination.trim()
  if (!name) {
    errors.name = 'Укажите название хоста.'
  } else if (name.length > 128) {
    errors.name = 'Название хоста не должно превышать 128 символов.'
  }

  if (!destination) {
    errors.destination = 'Укажите IPv4-адрес назначения.'
  } else if (!validateIPv4(destination)) {
    errors.destination = 'Введите корректный IPv4-адрес, например 10.10.10.15.'
  }

  if (needsSource.value) {
    const values = availableSourceGroups.value.flatMap((group) =>
      group.options.map((option) => option.value),
    )
    if (!form.source_interface) {
      errors.source_interface =
        form.method === 'ping_router'
          ? 'Выберите источник PING.'
          : 'Выберите источник для IP SLA.'
    } else if (!values.includes(form.source_interface)) {
      errors.source_interface = 'Выбранный источник отсутствует в актуальной конфигурации роутера.'
    }
  }

  if (needsInterval.value) {
    const rawInterval = String(form.interval_seconds).trim()
    const interval = Number(rawInterval)
    if (!/^\d+$/.test(rawInterval) || !Number.isSafeInteger(interval)) {
      errors.interval_seconds = 'Введите интервал целым числом секунд.'
    } else if (interval < 5 || interval > 86400) {
      errors.interval_seconds = 'Интервал PING должен быть от 5 до 86400 секунд.'
    }
  }

  const firstError = ['name', 'destination', 'source_interface', 'interval_seconds']
    .map((key) => errors[key as FieldName])
    .find(Boolean)
  if (firstError) {
    formToasts.notify('add-host', firstError)
    void focusFirstInvalid()
    return false
  }
  return true
}

async function focusFirstInvalid(): Promise<void> {
  await nextTick()
  const field = formEl.value?.querySelector<HTMLElement>('[aria-invalid="true"]')
  field?.focus()
}

function serverError(caught: unknown): { message: string; lines: string[] } {
  const fallback = isEditing.value
    ? 'Не удалось сохранить хост. Проверьте соединение с роутером и повторите попытку.'
    : 'Не удалось добавить хост. Проверьте соединение с роутером и повторите попытку.'
  const message = errorMessage(caught, fallback)
  let lines: string[] = []
  if (caught instanceof ApiError && caught.data && typeof caught.data === 'object') {
    const payload = caught.data as HostCreateErrorData
    if (payload.detail) {
      const detail = payload.detail
      const descriptions: Record<string, string> = {
        ssh_not_configured: 'Настройте SSH-доступ к роутеру в настройках.',
        router_not_configured: 'Укажите адрес роутера в настройках.',
      }
      return {
        message: descriptions[payload.error_code ?? ''] ?? detail,
        lines: Array.isArray(payload.config_lines)
          ? payload.config_lines.filter((line): line is string => typeof line === 'string')
          : [],
      }
    }
    if (Array.isArray(payload.config_lines)) {
      lines = payload.config_lines.filter((line): line is string => typeof line === 'string')
    }
  }
  return { message, lines }
}

async function loadOptions(): Promise<void> {
  optionsLoading.value = true
  optionsError.value = ''
  try {
    options.value = await apiRequest<HostCreateOptions>('/hosts/create-options/')
    if (form.source_interface) {
      const values = availableSourceGroups.value.flatMap((group) =>
        group.options.map((option) => option.value),
      )
      const current = form.source_interface
      const match =
        values.find((value) => value === current) ??
        values.find((value) => value.toLocaleLowerCase() === current.toLocaleLowerCase())
      form.source_interface = match ?? ''
    }
  } catch (caught) {
    options.value = null
    optionsError.value = errorMessage(
      caught,
      'Не удалось получить список источников проверки с роутера. Проверьте SSH-доступ в настройках.',
    )
    toast.error(optionsError.value)
  } finally {
    optionsLoading.value = false
  }
}

function methodChanged(): void {
  if (form.method === 'ip_sla') {
    form.interval_seconds = '30'
  } else if (form.interval_seconds === '30' || !form.interval_seconds) {
    form.interval_seconds = '180'
  }
  if (
    form.method !== 'ip_sla' &&
    form.source_interface.startsWith('source-ip object-group ')
  ) {
    form.source_interface = ''
  }
  clearError('method')
  errors.source_interface = ''
  errors.interval_seconds = ''
  formToasts.resolve('add-host')
}

watch(
  () => form.method,
  (method, previous) => {
    if (method !== previous) methodChanged()
  },
)

async function submit(): Promise<void> {
  if (submitting.value) return
  if (!validate()) return

  formToasts.resolve('add-host')
  submitting.value = true
  try {
    const payload: Record<string, unknown> = {
      method: form.method,
      name: form.name.trim(),
      destination: form.destination.trim(),
      interval_seconds: form.method === 'ip_sla' ? 30 : Number(form.interval_seconds),
    }
    if (needsSource.value) payload.source_interface = form.source_interface
    if (props.groupId !== null && props.groupId !== undefined) payload.group_id = props.groupId

    const result = isEditing.value && props.host
      ? await apiRequest<HostCreateResult>(`/hosts/${props.host.id}/`, { method: 'PATCH', body: payload })
      : await apiRequest<HostCreateResult>('/hosts/create/', { method: 'POST', body: payload })
    if (isEditing.value) emit('updated', result)
    else emit('created', result)
  } catch (caught) {
    const problem = serverError(caught)
    errors.general = problem.message
    configLines.value = problem.lines
    formToasts.notify('add-host', problem.message)
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  void loadOptions()
})
</script>

<template>
  <BaseModal
    :title="modalTitle"
    :kicker="modalKicker"
    size="lg"
    :busy="submitting"
    @close="emit('close')"
  >
    <form ref="formEl" class="host-form" novalidate @submit.prevent="submit">
      <div class="host-form-scroll">
        <p class="host-form-intro">
          {{ formIntro }}
        </p>

        <p v-if="errors.general" class="form-alert" role="alert">
          <AppIcon name="alert-circle" :size="18" />
          <span>{{ errors.general }}</span>
        </p>
        <pre v-if="configLines.length" class="host-form-commands" aria-label="Команды на роутере">{{ configLines.join('\n') }}</pre>

        <div class="field">
          <span id="host-method-label" class="field-label">Способ проверки</span>
          <div class="method-grid" role="radiogroup" aria-labelledby="host-method-label">
            <label
              v-for="method in METHODS"
              :key="method.value"
              class="method-card"
              :class="{ 'is-checked': form.method === method.value, 'is-disabled': submitting }"
            >
              <input
                v-model="form.method"
                class="sr-only"
                type="radio"
                name="method"
                :value="method.value"
                :disabled="submitting"
                @change="clearError('method')"
              />
              <span class="method-icon">
                <AppIcon :name="method.icon" :size="18" />
              </span>
              <span class="method-copy">
                <strong>{{ method.title }}</strong>
                <small>{{ method.description }}</small>
              </span>
              <span class="method-radio" aria-hidden="true"></span>
            </label>
          </div>
          <p v-if="errors.method" class="field-error" role="alert">
            <AppIcon name="alert-circle" :size="14" />
            <span>{{ errors.method }}</span>
          </p>
        </div>

        <div class="host-form-grid">
          <div class="field">
            <label class="field-label" for="host-name">
              Название <span class="field-required" aria-hidden="true">*</span>
            </label>
            <input
              id="host-name"
              v-model="form.name"
              class="input"
              type="text"
              name="name"
              placeholder="Например, Сервер 1С"
              maxlength="128"
              autocomplete="off"
              required
              :disabled="submitting"
              :aria-invalid="errors.name ? 'true' : undefined"
              :aria-describedby="errors.name ? 'host-name-error' : undefined"
              @input="clearError('name')"
            />
            <p v-if="errors.name" id="host-name-error" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />
              <span>{{ errors.name }}</span>
            </p>
          </div>

          <div class="field">
            <label class="field-label" for="host-destination">
              IPv4 адрес назначения <span class="field-required" aria-hidden="true">*</span>
            </label>
            <input
              id="host-destination"
              v-model="form.destination"
              class="input"
              type="text"
              name="destination"
              placeholder="192.168.1.10"
              inputmode="decimal"
              maxlength="15"
              autocomplete="off"
              spellcheck="false"
              required
              :disabled="submitting"
              :aria-invalid="errors.destination ? 'true' : undefined"
              :aria-describedby="errors.destination ? 'host-destination-error' : 'host-destination-hint'"
              @input="clearError('destination')"
            />
            <p v-if="errors.destination" id="host-destination-error" class="field-error" role="alert">
              <AppIcon name="alert-circle" :size="14" />
              <span>{{ errors.destination }}</span>
            </p>
          <p v-else id="host-destination-hint" class="field-hint">IPv4 проверяемого узла.</p>
          </div>
        </div>

        <div v-if="needsSource" class="field">
          <label class="field-label" for="host-source">
            Источник PING <span class="field-required" aria-hidden="true">*</span>
          </label>
          <p v-if="optionsLoading" class="source-status" role="status">
            <span class="spinner spinner-sm" aria-hidden="true"></span>
            Загружаем источники проверки с роутера…
          </p>
          <p v-else-if="optionsError" class="source-error" role="alert">
            <AppIcon name="alert-circle" :size="16" />
            <span>{{ optionsError }}</span>
            <button type="button" class="btn btn-secondary retry-options" @click="loadOptions">
              <AppIcon name="refresh" :size="15" />
              Повторить
            </button>
          </p>
          <select
            v-else
            id="host-source"
            v-model="form.source_interface"
            class="select"
            name="source_interface"
            required
            :disabled="submitting"
            :aria-invalid="errors.source_interface ? 'true' : undefined"
            :aria-describedby="errors.source_interface ? 'host-source-error' : 'host-source-hint'"
            @change="clearError('source_interface')"
          >
            <option value="" disabled>Выберите источник проверки</option>
            <optgroup v-for="group in availableSourceGroups" :key="group.key" :label="group.label">
              <option v-for="option in group.options" :key="option.value" :value="option.value">
                {{ '\u00A0\u00A0'.repeat(option.depth) + option.label }}
              </option>
            </optgroup>
          </select>
          <p v-if="errors.source_interface" id="host-source-error" class="field-error" role="alert">
            <AppIcon name="alert-circle" :size="14" />
            <span>{{ errors.source_interface }}</span>
          </p>
          <p v-else id="host-source-hint" class="field-hint">
            {{
              form.method === 'ip_sla'
                ? 'Интерфейс, IP-адрес или группа объектов роутера, с которых выполняется проверка.'
                : 'Интерфейс или IP-адрес роутера, с которого выполняется проверка.'
            }}
          </p>
        </div>

        <div v-if="needsInterval" class="field">
          <label class="field-label" for="host-interval">
            Периодичность PING <span class="field-required" aria-hidden="true">*</span>
          </label>
          <div class="interval-input">
            <input
              id="host-interval"
              v-model="form.interval_seconds"
              class="input"
              type="number"
              name="interval_seconds"
              inputmode="numeric"
              min="5"
              max="86400"
              step="1"
              required
              :disabled="submitting"
              :aria-invalid="errors.interval_seconds ? 'true' : undefined"
              :aria-describedby="errors.interval_seconds ? 'host-interval-error' : 'host-interval-hint'"
              @input="clearError('interval_seconds')"
            />
            <span>секунд</span>
          </div>
          <p v-if="errors.interval_seconds" id="host-interval-error" class="field-error" role="alert">
            <AppIcon name="alert-circle" :size="14" />
            <span>{{ errors.interval_seconds }}</span>
          </p>
          <p v-else id="host-interval-hint" class="field-hint">
            Целое число от 5 до 86400 секунд. По умолчанию — 180 секунд (3 минуты).
          </p>
        </div>

        <div class="method-note" :class="`is-${form.method}`">
          <AppIcon :name="form.method === 'ping_server' ? 'server' : form.method === 'ip_sla' ? 'activity' : 'terminal'" :size="17" />
          <p v-if="form.method === 'ip_sla'">
            <template v-if="isEditing && originalWasIpSla">
              IP SLA-тест № {{ editingSlaId }} уже настроен на роутере. При изменении адреса или источника тест будет пересоздан с тем же номером.
            </template>
            <template v-else>
              На роутере будет создан IP SLA-тест
              <template v-if="options?.next_sla_id"> № {{ options.next_sla_id }}</template>
              с интервалом 30 секунд. Для изменения конфигурации используются SSH-доступ и сохранённые настройки.
            </template>
          </p>
          <p v-else-if="form.method === 'ping_router'">
            <template v-if="isEditing && originalWasIpSla">
              После применения IP SLA-тест № {{ editingSlaId }} на роутере будет удалён.
            </template>
            Проверка выполняется по SSH с ESR-3250. Конфигурация роутера не изменяется.
          </p>
          <p v-else>
            <template v-if="isEditing && originalWasIpSla">
              После применения IP SLA-тест № {{ editingSlaId }} на роутере будет удалён.
            </template>
            Проверка выполняется командой PING с текущего сервера Табло. Конфигурация роутера не изменяется.
          </p>
        </div>
      </div>

      <footer class="host-form-footer">
        <button type="button" class="btn btn-secondary" :disabled="submitting" @click="emit('close')">Отмена</button>
        <button type="submit" class="btn btn-primary" :disabled="submitting || optionsLoading">
          <span v-if="submitting" class="spinner spinner-sm" aria-hidden="true"></span>
          {{ submitLabel }}
        </button>
      </footer>
    </form>
  </BaseModal>
</template>

<style scoped>
.host-form {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
}

.host-form-scroll {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 20px;
  min-height: 0;
  padding: 18px 26px 24px;
  overflow-y: auto;
  overscroll-behavior: contain;
}

.host-form-intro {
  color: var(--text-2);
  font-size: 13px;
  line-height: 1.55;
}

.host-form-commands {
  max-height: 150px;
  margin: 0;
  padding: 10px 12px;
  overflow: auto;
  border: 1px solid var(--danger-border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  color: var(--text-2);
  font-family: 'Cascadia Code', Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.method-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
}

.method-card {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  min-width: 0;
  padding: 12px 12px 11px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  cursor: pointer;
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease),
    box-shadow var(--dur) var(--ease);
}

.method-card:hover:not(.is-disabled) {
  border-color: var(--border-strong);
  background: var(--surface);
}

.method-card.is-checked {
  border-color: var(--accent);
  background: var(--accent-soft);
  box-shadow: 0 0 0 3px rgb(var(--accent-rgb) / 0.08);
}

.method-card.is-disabled {
  cursor: default;
  opacity: 0.72;
}

.method-card:focus-within {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.method-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: var(--surface);
  color: var(--text-2);
}

.method-card.is-checked .method-icon {
  background: var(--accent-soft-hover);
  color: var(--accent-text);
}

.method-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.method-copy strong {
  color: var(--text);
  font-size: 12.5px;
  font-weight: 650;
  line-height: 1.35;
}

.method-copy small {
  color: var(--text-3);
  font-size: 11px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.method-radio {
  position: absolute;
  top: 12px;
  right: 11px;
  display: inline-flex;
  width: 16px;
  height: 16px;
  align-items: center;
  justify-content: center;
  border: 1.5px solid var(--border-strong);
  border-radius: 50%;
  background: var(--surface);
}

.method-radio::after {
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

.method-card.is-checked .method-radio {
  border-color: var(--accent-solid);
  background: var(--accent-solid);
}

.method-card.is-checked .method-radio::after {
  opacity: 1;
  transform: scale(1);
}

.host-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.source-status,
.source-error {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 46px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.45;
}

.source-error {
  align-items: flex-start;
  flex-wrap: wrap;
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger-text);
}

.source-error > span {
  flex: 1 1 180px;
  min-width: 0;
}

.source-error svg {
  flex: none;
  margin-top: 1px;
}

.retry-options {
  flex: none;
  min-height: 30px;
  padding: 4px 10px;
  font-size: 12px;
}

.interval-input {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--text-2);
  font-size: 13px;
}

.interval-input .input {
  max-width: 160px;
}

.method-note {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 11px 13px;
  border: 1px solid var(--accent-border);
  border-radius: var(--radius-md);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.method-note svg {
  flex: none;
  margin-top: 1px;
}

.method-note p {
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.55;
}

.host-form-footer {
  display: flex;
  flex: none;
  justify-content: flex-end;
  gap: 10px;
  padding: 16px 26px;
  border-top: 1px solid var(--border);
  background: var(--surface);
}

@media (max-width: 640px) {
  .host-form-scroll {
    gap: 17px;
    padding: 16px 20px 22px;
  }

  .method-grid {
    grid-template-columns: 1fr;
  }

  .method-card {
    flex-direction: row;
    align-items: center;
    gap: 10px;
    padding: 11px 36px 11px 12px;
  }

  .method-copy {
    flex: 1;
  }

  .method-radio {
    top: 50%;
    right: 13px;
    transform: translateY(-50%);
  }

  .host-form-grid {
    grid-template-columns: 1fr;
    gap: 16px;
  }

  .host-form-footer {
    padding: 12px 20px calc(12px + env(safe-area-inset-bottom, 0px));
  }

  .host-form-footer .btn {
    flex: 1;
    padding-right: 12px;
    padding-left: 12px;
  }
}

@media (max-width: 380px) {
  .host-form-footer {
    flex-direction: column-reverse;
  }
}

@media (prefers-reduced-motion: reduce) {
  .method-card,
  .method-radio::after {
    transition: none;
  }
}
</style>
