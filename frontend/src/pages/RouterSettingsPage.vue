<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import { apiRequest, errorMessage, fieldErrors } from '../api/http'
import AppIcon from '../components/AppIcon.vue'
import PageHeader from '../components/PageHeader.vue'
import { useToastStore } from '../stores/toast'
import type {
  HostsScannerInfo,
  HostsSyncResponse,
  RouterAvailability,
  RouterSettingsResponse,
  SnmpAvailability,
  SshAvailability,
} from '../types'
import { useErrorToasts } from '../utils/useErrorToasts'

const toast = useToastStore()
const errorToasts = useErrorToasts()
const formToasts = useErrorToasts()

const savedAddress = ref('')
const savedSnmpUsername = ref('')
const savedSnmpPassword = ref('')
const savedSshUsername = ref('')
const savedSshPassword = ref('')
const savedAutoSyncEnabled = ref(true)
const savedAutoSyncIntervalMinutes = ref(5)
const form = reactive({
  address: '',
  snmp_username: '',
  snmp_password: '',
  ssh_username: '',
  ssh_password: '',
  auto_sync_enabled: true,
  auto_sync_interval_minutes: 5,
})
const loading = ref(true)
const saving = ref(false)
const loadError = ref('')
const generalError = ref('')
const addressError = ref('')
const snmpUsernameError = ref('')
const snmpPasswordError = ref('')
const showSnmpPassword = ref(false)
const sshUsernameError = ref('')
const sshPasswordError = ref('')
const showSshPassword = ref(false)
const autoSyncIntervalError = ref('')
const topbarReady = ref(false)

const scannerInfo = ref<HostsScannerInfo | null>(null)
const scannerLoading = ref(false)
const syncing = ref(false)
const scannerActionError = ref('')
let scannerRequest: AbortController | null = null
let scannerSequence = 0

const ROUTER_AVAILABILITY_POLL_MS = 3000
const ROUTER_AVAILABILITY_DEBOUNCE_MS = 450
const ACCESS_CHECK_IDLE_TEXT = 'После ввода данных будет выполнена проверка доступа'

const availability = ref<RouterAvailability | null>(null)
const availabilityError = ref('')
let availabilityAbort: AbortController | null = null
let availabilityDebounce: number | undefined
let availabilityPoll: number | undefined
let availabilitySequence = 0
let availabilityRejected = false

const snmpAvailability = ref<SnmpAvailability | null>(null)
const snmpAvailabilityError = ref('')
let snmpAvailabilityAbort: AbortController | null = null
let snmpAvailabilityDebounce: number | undefined
let snmpAvailabilitySequence = 0
let snmpAvailabilityRejected = false

const sshAvailability = ref<SshAvailability | null>(null)
const sshAvailabilityError = ref('')
let sshAvailabilityAbort: AbortController | null = null
let sshAvailabilityDebounce: number | undefined
let sshAvailabilitySequence = 0
let sshAvailabilityRejected = false

type AvailabilityPhase = 'idle' | 'checking' | 'available' | 'unavailable' | 'error'
type SnmpAvailabilityPhase = 'idle' | 'checking' | 'available' | 'unavailable' | 'error'
type SshAvailabilityPhase = 'idle' | 'checking' | 'available' | 'unavailable' | 'error'

const dirty = computed(
  () =>
    form.address.trim() !== savedAddress.value ||
    form.snmp_username.trim() !== savedSnmpUsername.value ||
    form.snmp_password !== savedSnmpPassword.value ||
    form.ssh_username.trim() !== savedSshUsername.value ||
    form.ssh_password !== savedSshPassword.value ||
    form.auto_sync_enabled !== savedAutoSyncEnabled.value ||
    Number(form.auto_sync_interval_minutes) !== savedAutoSyncIntervalMinutes.value,
)
const hasSavedSettings = computed(() =>
  Boolean(savedAddress.value || savedSnmpUsername.value || savedSshUsername.value),
)
const checkedAddress = computed(() => form.address.trim())
const checkedSnmpUsername = computed(() => form.snmp_username.trim())
const checkedSshUsername = computed(() => form.ssh_username.trim())
const snmpCheckable = computed(
  () =>
    Boolean(checkedAddress.value && checkedSnmpUsername.value) &&
    form.snmp_password.length >= 8,
)
const sshCheckable = computed(
  () =>
    Boolean(checkedAddress.value && checkedSshUsername.value) &&
    form.ssh_password.length > 0,
)

const availabilityPhase = computed<AvailabilityPhase>(() => {
  if (!checkedAddress.value) return 'idle'
  if (availabilityError.value) return 'error'
  if (!availability.value) return 'checking'
  return availability.value.available ? 'available' : 'unavailable'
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

const snmpAvailabilityPhase = computed<SnmpAvailabilityPhase>(() => {
  if (!snmpCheckable.value) return 'idle'
  if (snmpAvailabilityError.value) return 'error'
  if (!snmpAvailability.value) return 'checking'
  return snmpAvailability.value.available ? 'available' : 'unavailable'
})

const snmpAvailabilityText = computed(() => {
  if (!form.address.trim()) return 'Укажите адрес роутера, чтобы проверить SNMP-сервер.'
  if (snmpAvailabilityPhase.value === 'idle') return ACCESS_CHECK_IDLE_TEXT
  if (snmpAvailabilityPhase.value === 'checking') return 'Проверяем SNMP-сервер…'
  if (snmpAvailabilityPhase.value === 'error') {
    return snmpAvailabilityError.value || 'Не удалось проверить SNMP-сервер.'
  }

  const status = snmpAvailability.value
  if (!status) return 'Проверяем SNMP-сервер…'
  if (status.available) {
    const address = status.router_address || checkedAddress.value
    const username = status.snmp_username || checkedSnmpUsername.value
    return `SNMP-сервер доступен: ${address}, пользователь ${username}.`
  }
  if (status.reason === 'authentication_failed') {
    return 'SNMP-сервер недоступен: проверьте логин и пароль.'
  }
  if (status.reason === 'timeout' || status.reason === 'unreachable') {
    return 'SNMP-сервер недоступен: адрес не отвечает.'
  }
  return 'SNMP-сервер недоступен: ошибка проверки.'
})

const snmpPasswordHint = 'Один пароль используется для аутентификации и шифрования.'

const sshAvailabilityPhase = computed<SshAvailabilityPhase>(() => {
  if (!sshCheckable.value) return 'idle'
  if (sshAvailabilityError.value) return 'error'
  if (!sshAvailability.value) return 'checking'
  return sshAvailability.value.available ? 'available' : 'unavailable'
})

const sshAvailabilityText = computed(() => {
  if (!form.address.trim()) return 'Укажите адрес роутера, чтобы проверить SSH-доступ.'
  if (sshAvailabilityPhase.value === 'idle') return ACCESS_CHECK_IDLE_TEXT
  if (sshAvailabilityPhase.value === 'checking') return 'Проверяем SSH-доступ к роутеру…'
  if (sshAvailabilityPhase.value === 'error') {
    return sshAvailabilityError.value || 'Не удалось проверить SSH-доступ.'
  }

  const status = sshAvailability.value
  if (!status) return 'Проверяем SSH-доступ к роутеру…'
  if (status.available) {
    const address = status.router_address || checkedAddress.value
    const username = status.ssh_username || checkedSshUsername.value
    return `SSH-доступ предоставлен: ${address}, пользователь ${username}.`
  }
  if (status.reason === 'authentication_failed') {
    return 'SSH-доступ недоступен: проверьте логин и пароль.'
  }
  if (status.reason === 'timeout' || status.reason === 'unreachable') {
    return 'SSH-доступ недоступен: адрес не отвечает.'
  }
  return 'SSH-доступ недоступен: ошибка проверки.'
})

const sshPasswordHint = 'Пароль используется только для проверки SSH-доступа к роутеру.'

const SCANNER_ERROR_REASONS: Record<string, string> = {
  timeout: 'роутер не ответил по SNMP',
  authentication_failed: 'SNMP отклонил логин или пароль',
  snmp_not_configured: 'не указаны данные доступа SNMP',
  test_not_found: 'на роутере не найдены IP SLA-тесты',
  invalid_response: 'роутер вернул неполные данные IP SLA',
  snmp_error: 'ошибка SNMP-запроса',
}

function formatSyncTime(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat('ru-RU', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function scannerErrorText(reason: string | null): string {
  if (!reason) return 'не удалось получить конфигурацию роутера'
  return SCANNER_ERROR_REASONS[reason] ?? 'не удалось получить конфигурацию роутера'
}

const scannerStatusText = computed(() => {
  if (scannerLoading.value && !scannerInfo.value) {
    return 'Проверяем состояние синхронизации…'
  }
  const info = scannerInfo.value
  if (!info) return 'Состояние синхронизации пока неизвестно.'
  if (info.status === 'ok') {
    let text = `Синхронизировано ${formatSyncTime(info.last_success_at)}: найдено хостов — ${info.hosts_found}, добавлено — ${info.added_count}, убрано — ${info.removed_count}.`
    if (!info.auto_sync_enabled) {
      text += ' Автосинхронизация отключена.'
    } else if (info.stale) {
      text += ` Автосинхронизация не выполнялась дольше ${Math.round(info.interval_seconds / 60)} мин.`
    }
    return text
  }
  if (info.status === 'error') {
    let text = `Ошибка синхронизации: ${scannerErrorText(info.reason)}.`
    if (info.last_success_at) {
      text += ` Последний успешный список — ${formatSyncTime(info.last_success_at)}.`
    }
    return text
  }
  if (info.status === 'not_configured') {
    return 'Синхронизация не настроена: укажите адрес роутера и данные SNMP, затем сохраните настройки.'
  }
  if (info.status === 'unknown' && info.last_success_at) {
    let text = `Синхронизация ожидает запуска. Последний успешный список — ${formatSyncTime(info.last_success_at)}.`
    if (!info.auto_sync_enabled) text += ' Автосинхронизация отключена.'
    return text
  }
  return 'Синхронизация ещё не выполнялась.'
})

const scannerStatusClass = computed(() => {
  if (syncing.value || (scannerLoading.value && !scannerInfo.value)) return 'is-checking'
  if (scannerActionError.value) return 'is-error'
  const info = scannerInfo.value
  if (!info || info.status === 'unknown') return 'is-idle'
  if (info.status === 'error' || info.status === 'not_configured') return 'is-error'
  if (info.stale && info.auto_sync_enabled) return 'is-warning'
  return 'is-available'
})

const syncDisabled = computed(() => syncing.value || saving.value || dirty.value)

let isMounted = true
let activeRequest: AbortController | null = null

watch(
  () => form.address,
  () => {
    addressError.value = ''
    generalError.value = ''
    scheduleAvailabilityCheck()
    scheduleSnmpAvailabilityCheck()
    scheduleSshAvailabilityCheck()
  },
)

watch(
  () => form.snmp_username,
  () => {
    snmpUsernameError.value = ''
    generalError.value = ''
    scheduleSnmpAvailabilityCheck()
  },
)

watch(
  () => form.snmp_password,
  () => {
    snmpPasswordError.value = ''
    generalError.value = ''
    scheduleSnmpAvailabilityCheck()
  },
)

watch(
  () => form.ssh_username,
  () => {
    sshUsernameError.value = ''
    generalError.value = ''
    scheduleSshAvailabilityCheck()
  },
)

watch(
  () => form.ssh_password,
  () => {
    sshPasswordError.value = ''
    generalError.value = ''
    scheduleSshAvailabilityCheck()
  },
)

watch(
  () => form.auto_sync_interval_minutes,
  () => {
    autoSyncIntervalError.value = ''
    scannerActionError.value = ''
  },
)

function focusAddress(): void {
  void nextTick(() => document.getElementById('router-address')?.focus())
}

function focusSnmpUsername(): void {
  void nextTick(() => document.getElementById('router-snmp-username')?.focus())
}

function focusSnmpPassword(): void {
  void nextTick(() => document.getElementById('router-snmp-password')?.focus())
}

function focusSshUsername(): void {
  void nextTick(() => document.getElementById('router-ssh-username')?.focus())
}

function focusSshPassword(): void {
  void nextTick(() => document.getElementById('router-ssh-password')?.focus())
}

function focusSyncInterval(): void {
  void nextTick(() => document.getElementById('router-sync-interval')?.focus())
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
  errorToasts.resolve('availability')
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
    errorToasts.resolve('availability')
    availabilityRejected = false
  } catch (error) {
    if (!isMounted || sequence !== availabilitySequence || controller.signal.aborted) return
    availability.value = null
    const fields = fieldErrors(error)
    const message =
      fields.address ?? errorMessage(error, 'Не удалось проверить доступность роутера.')
    availabilityError.value = message
    errorToasts.notify('availability', message)
    availabilityRejected = Boolean(fields.address)
  } finally {
    if (availabilityAbort === controller) availabilityAbort = null
  }
}

function cancelSnmpAvailabilityCheck(): void {
  snmpAvailabilitySequence += 1
  snmpAvailabilityAbort?.abort()
  snmpAvailabilityAbort = null
  if (snmpAvailabilityDebounce !== undefined) {
    window.clearTimeout(snmpAvailabilityDebounce)
    snmpAvailabilityDebounce = undefined
  }
}

function scheduleSnmpAvailabilityCheck(): void {
  cancelSnmpAvailabilityCheck()
  snmpAvailability.value = null
  snmpAvailabilityError.value = ''
  errorToasts.resolve('snmp-availability')
  snmpAvailabilityRejected = false
  if (loading.value || !snmpCheckable.value) return

  snmpAvailabilityDebounce = window.setTimeout(() => {
    snmpAvailabilityDebounce = undefined
    void checkSnmpAvailability()
  }, ROUTER_AVAILABILITY_DEBOUNCE_MS)
}

async function checkSnmpAvailability(): Promise<void> {
  const address = checkedAddress.value
  const username = checkedSnmpUsername.value
  const password = form.snmp_password
  if (
    !isMounted ||
    loading.value ||
    saving.value ||
    !address ||
    !username ||
    password.length < 8 ||
    snmpAvailabilityRejected
  ) {
    return
  }

  snmpAvailabilityAbort?.abort()
  const controller = new AbortController()
  const sequence = ++snmpAvailabilitySequence
  snmpAvailabilityAbort = controller

  try {
    const status = await apiRequest<SnmpAvailability>('/settings/router/snmp-availability/', {
      method: 'POST',
      body: {
        address,
        snmp_username: username,
        ...(password ? { snmp_password: password } : {}),
      },
      signal: controller.signal,
    })
    if (!isMounted || sequence !== snmpAvailabilitySequence || controller.signal.aborted) return
    snmpAvailability.value = status
    snmpAvailabilityError.value = ''
    errorToasts.resolve('snmp-availability')
    snmpAvailabilityRejected = false
  } catch (error) {
    if (!isMounted || sequence !== snmpAvailabilitySequence || controller.signal.aborted) return
    snmpAvailability.value = null
    const fields = fieldErrors(error)
    const message =
      fields.address ??
      fields.snmp_username ??
      fields.snmp_password ??
      errorMessage(error, 'Не удалось проверить SNMP-сервер.')
    snmpAvailabilityError.value = message
    errorToasts.notify('snmp-availability', message)
    snmpAvailabilityRejected = Boolean(fields.address || fields.snmp_username || fields.snmp_password)
  } finally {
    if (snmpAvailabilityAbort === controller) snmpAvailabilityAbort = null
  }
}

function cancelSshAvailabilityCheck(): void {
  sshAvailabilitySequence += 1
  sshAvailabilityAbort?.abort()
  sshAvailabilityAbort = null
  if (sshAvailabilityDebounce !== undefined) {
    window.clearTimeout(sshAvailabilityDebounce)
    sshAvailabilityDebounce = undefined
  }
}

function scheduleSshAvailabilityCheck(): void {
  cancelSshAvailabilityCheck()
  sshAvailability.value = null
  sshAvailabilityError.value = ''
  errorToasts.resolve('ssh-availability')
  sshAvailabilityRejected = false
  if (loading.value || !sshCheckable.value) return

  sshAvailabilityDebounce = window.setTimeout(() => {
    sshAvailabilityDebounce = undefined
    void checkSshAvailability()
  }, ROUTER_AVAILABILITY_DEBOUNCE_MS)
}

async function checkSshAvailability(): Promise<void> {
  const address = checkedAddress.value
  const username = checkedSshUsername.value
  const password = form.ssh_password
  if (
    !isMounted ||
    loading.value ||
    saving.value ||
    !address ||
    !username ||
    !password ||
    sshAvailabilityRejected
  ) {
    return
  }

  sshAvailabilityAbort?.abort()
  const controller = new AbortController()
  const sequence = ++sshAvailabilitySequence
  sshAvailabilityAbort = controller

  try {
    const status = await apiRequest<SshAvailability>('/settings/router/ssh-availability/', {
      method: 'POST',
      body: {
        address,
        ssh_username: username,
        ...(password ? { ssh_password: password } : {}),
      },
      signal: controller.signal,
    })
    if (!isMounted || sequence !== sshAvailabilitySequence || controller.signal.aborted) return
    sshAvailability.value = status
    sshAvailabilityError.value = ''
    errorToasts.resolve('ssh-availability')
    sshAvailabilityRejected = false
  } catch (error) {
    if (!isMounted || sequence !== sshAvailabilitySequence || controller.signal.aborted) return
    sshAvailability.value = null
    const fields = fieldErrors(error)
    const message =
      fields.address ??
      fields.ssh_username ??
      fields.ssh_password ??
      errorMessage(error, 'Не удалось проверить SSH-доступ.')
    sshAvailabilityError.value = message
    errorToasts.notify('ssh-availability', message)
    sshAvailabilityRejected = Boolean(fields.address || fields.ssh_username || fields.ssh_password)
  } finally {
    if (sshAvailabilityAbort === controller) sshAvailabilityAbort = null
  }
}

function handleAvailabilityVisibilityChange(): void {
  if (document.visibilityState === 'visible' && !saving.value) {
    void checkAvailability()
    void checkSnmpAvailability()
    void checkSshAvailability()
  }
}

async function load(): Promise<void> {
  activeRequest?.abort()
  scannerRequest?.abort()
  scannerRequest = null
  scannerSequence += 1
  cancelAvailabilityCheck()
  cancelSnmpAvailabilityCheck()
  cancelSshAvailabilityCheck()
  availability.value = null
  availabilityError.value = ''
  availabilityRejected = false
  snmpAvailability.value = null
  snmpAvailabilityError.value = ''
  snmpAvailabilityRejected = false
  sshAvailability.value = null
  sshAvailabilityError.value = ''
  sshAvailabilityRejected = false
  scannerInfo.value = null
  scannerLoading.value = false
  scannerActionError.value = ''
  const controller = new AbortController()
  activeRequest = controller
  loading.value = true
  loadError.value = ''
  generalError.value = ''
  addressError.value = ''
  snmpUsernameError.value = ''
  snmpPasswordError.value = ''
  sshUsernameError.value = ''
  sshPasswordError.value = ''
  autoSyncIntervalError.value = ''

  try {
    const response = await apiRequest<RouterSettingsResponse>('/settings/router/', {
      signal: controller.signal,
    })
    if (!isMounted || controller.signal.aborted) return
    savedAddress.value = response.router.address
    savedSnmpUsername.value = response.router.snmp_username
    savedSnmpPassword.value = response.router.snmp_password ?? ''
    savedSshUsername.value = response.router.ssh_username
    savedSshPassword.value = response.router.ssh_password ?? ''
    form.address = response.router.address
    form.snmp_username = response.router.snmp_username
    form.snmp_password = savedSnmpPassword.value
    showSnmpPassword.value = false
    form.ssh_username = response.router.ssh_username
    form.ssh_password = savedSshPassword.value
    showSshPassword.value = false
    savedAutoSyncEnabled.value = response.router.auto_sync_enabled ?? true
    savedAutoSyncIntervalMinutes.value = response.router.auto_sync_interval_minutes ?? 5
    form.auto_sync_enabled = savedAutoSyncEnabled.value
    form.auto_sync_interval_minutes = savedAutoSyncIntervalMinutes.value
    errorToasts.resolve('load')
  } catch (error) {
    if (!isMounted || controller.signal.aborted) return
    const message = errorMessage(error, 'Не удалось загрузить настройки роутера.')
    loadError.value = message
    errorToasts.notify('load', message)
  } finally {
    if (isMounted && activeRequest === controller) {
      loading.value = false
      if (!loadError.value) {
        scheduleAvailabilityCheck()
        scheduleSnmpAvailabilityCheck()
        scheduleSshAvailabilityCheck()
        void loadScannerStatus()
      }
    }
  }
}

async function loadScannerStatus(): Promise<void> {
  scannerRequest?.abort()
  const controller = new AbortController()
  const sequence = ++scannerSequence
  scannerRequest = controller
  scannerLoading.value = true
  try {
    const response = await apiRequest<HostsSyncResponse>('/hosts/sync/', {
      signal: controller.signal,
    })
    if (!isMounted || sequence !== scannerSequence || controller.signal.aborted) return
    scannerInfo.value = response.scanner
    if (response.scanner.status === 'error') {
      errorToasts.notify('scanner', scannerStatusText.value)
    } else {
      errorToasts.resolve('scanner')
    }
  } catch (error) {
    if (!isMounted || sequence !== scannerSequence || controller.signal.aborted) return
    const message = errorMessage(
      error,
      'Не удалось получить состояние синхронизации.',
    )
    scannerActionError.value = message
    errorToasts.notify('scanner', message)
  } finally {
    if (scannerRequest === controller) scannerRequest = null
    if (isMounted && sequence === scannerSequence) scannerLoading.value = false
  }
}

async function syncConfig(): Promise<void> {
  if (syncDisabled.value) return
  syncing.value = true
  scannerActionError.value = ''
  errorToasts.resolve('scanner-sync')
  try {
    const response = await apiRequest<HostsSyncResponse>('/hosts/sync/', {
      method: 'POST',
      body: {},
    })
    if (!isMounted) return
    scannerInfo.value = response.scanner
    if (response.scanner.status === 'ok') {
      toast.success(
        `Синхронизация выполнена: найдено ${response.scanner.hosts_found}, добавлено ${response.scanner.added_count}, убрано ${response.scanner.removed_count}.`,
      )
    } else {
      toast.warning(scannerStatusText.value)
    }
  } catch (error) {
    if (!isMounted) return
    const message = errorMessage(
      error,
      'Не удалось синхронизировать список хостов.',
    )
    scannerActionError.value = message
    errorToasts.notify('scanner-sync', message)
  } finally {
    if (isMounted) syncing.value = false
  }
}

function resetForm(): void {
  formToasts.resolve('router-form')
  form.address = savedAddress.value
  form.snmp_username = savedSnmpUsername.value
  form.snmp_password = savedSnmpPassword.value
  showSnmpPassword.value = false
  form.ssh_username = savedSshUsername.value
  form.ssh_password = savedSshPassword.value
  showSshPassword.value = false
  form.auto_sync_enabled = savedAutoSyncEnabled.value
  form.auto_sync_interval_minutes = savedAutoSyncIntervalMinutes.value
  addressError.value = ''
  snmpUsernameError.value = ''
  snmpPasswordError.value = ''
  sshUsernameError.value = ''
  sshPasswordError.value = ''
  autoSyncIntervalError.value = ''
  scannerActionError.value = ''
  generalError.value = ''
  focusAddress()
}

async function save(): Promise<void> {
  if (saving.value) return
  formToasts.resolve('router-form')
  addressError.value = ''
  snmpUsernameError.value = ''
  snmpPasswordError.value = ''
  sshUsernameError.value = ''
  sshPasswordError.value = ''
  autoSyncIntervalError.value = ''
  scannerActionError.value = ''
  generalError.value = ''

  const address = form.address.trim()
  if (address.length > 253) {
    addressError.value = 'Адрес не должен превышать 253 символа.'
    formToasts.notify('router-form', addressError.value)
    focusAddress()
    return
  }

  const snmpUsername = form.snmp_username.trim()
  const snmpPassword = form.snmp_password
  let snmpUsernameInvalid = false
  let snmpPasswordInvalid = false

  if (!snmpUsername && snmpPassword) {
    snmpUsernameError.value = 'Укажите логин SNMP.'
    snmpUsernameInvalid = true
  } else if (snmpUsername.length > 32) {
    snmpUsernameError.value = 'Логин SNMP не должен превышать 32 символа.'
    snmpUsernameInvalid = true
  } else if (snmpUsername && /\s/.test(snmpUsername)) {
    snmpUsernameError.value = 'Логин SNMP не должен содержать пробелы.'
    snmpUsernameInvalid = true
  }

  if (snmpUsername && !snmpPassword) {
    snmpPasswordError.value = 'Укажите пароль SNMP.'
    snmpPasswordInvalid = true
  } else if (snmpPassword && snmpPassword.length < 8) {
    snmpPasswordError.value = 'Пароль SNMP должен содержать не менее 8 символов.'
    snmpPasswordInvalid = true
  }

  if (snmpUsernameInvalid || snmpPasswordInvalid) {
    formToasts.notify(
      'router-form',
      snmpUsernameInvalid ? snmpUsernameError.value : snmpPasswordError.value,
    )
    if (snmpUsernameInvalid) focusSnmpUsername()
    else focusSnmpPassword()
    return
  }

  const sshUsername = form.ssh_username.trim()
  const sshPassword = form.ssh_password
  let sshUsernameInvalid = false
  let sshPasswordInvalid = false

  if (!sshUsername && sshPassword) {
    sshUsernameError.value = 'Укажите логин SSH.'
    sshUsernameInvalid = true
  } else if (sshUsername.length > 64) {
    sshUsernameError.value = 'Логин SSH не должен превышать 64 символа.'
    sshUsernameInvalid = true
  } else if (sshUsername && /\s/.test(sshUsername)) {
    sshUsernameError.value = 'Логин SSH не должен содержать пробелы.'
    sshUsernameInvalid = true
  }

  if (sshUsername && !sshPassword) {
    sshPasswordError.value = 'Укажите пароль SSH.'
    sshPasswordInvalid = true
  } else if (sshPassword.length > 128) {
    sshPasswordError.value = 'Пароль SSH не должен превышать 128 символов.'
    sshPasswordInvalid = true
  }

  if (sshUsernameInvalid || sshPasswordInvalid) {
    formToasts.notify(
      'router-form',
      sshUsernameInvalid ? sshUsernameError.value : sshPasswordError.value,
    )
    if (sshUsernameInvalid) focusSshUsername()
    else focusSshPassword()
    return
  }

  const autoSyncInterval = Number(form.auto_sync_interval_minutes)
  if (
    !Number.isInteger(autoSyncInterval) ||
    autoSyncInterval < 1 ||
    autoSyncInterval > 1440
  ) {
    autoSyncIntervalError.value = 'Укажите целое число от 1 до 1440 минут.'
    formToasts.notify('router-form', autoSyncIntervalError.value)
    focusSyncInterval()
    return
  }

  const payload: {
    address: string
    snmp_username: string
    snmp_password?: string
    ssh_username: string
    ssh_password?: string
    auto_sync_enabled: boolean
    auto_sync_interval_minutes: number
  } = {
    address,
    snmp_username: snmpUsername,
    ssh_username: sshUsername,
    auto_sync_enabled: form.auto_sync_enabled,
    auto_sync_interval_minutes: autoSyncInterval,
  }
  if (snmpPassword) payload.snmp_password = snmpPassword
  else if (!snmpUsername) payload.snmp_password = ''
  if (sshPassword) payload.ssh_password = sshPassword
  else if (!sshUsername) payload.ssh_password = ''

  saving.value = true
  let saved = false
  try {
    const response = await apiRequest<RouterSettingsResponse>('/settings/router/', {
      method: 'PATCH',
      body: payload,
    })
    if (!isMounted) return
    savedAddress.value = response.router.address
    savedSnmpUsername.value = response.router.snmp_username
    savedSnmpPassword.value = response.router.snmp_password ?? ''
    savedSshUsername.value = response.router.ssh_username
    savedSshPassword.value = response.router.ssh_password ?? ''
    form.address = response.router.address
    form.snmp_username = response.router.snmp_username
    form.snmp_password = savedSnmpPassword.value
    showSnmpPassword.value = false
    form.ssh_username = response.router.ssh_username
    form.ssh_password = savedSshPassword.value
    showSshPassword.value = false
    savedAutoSyncEnabled.value = response.router.auto_sync_enabled ?? true
    savedAutoSyncIntervalMinutes.value = response.router.auto_sync_interval_minutes ?? 5
    form.auto_sync_enabled = savedAutoSyncEnabled.value
    form.auto_sync_interval_minutes = savedAutoSyncIntervalMinutes.value
    saved = true
    toast.success('Настройки роутера сохранены.')
  } catch (error) {
    if (!isMounted) return
    const fields = fieldErrors(error)
    let handled = false
    if (fields.address) {
      addressError.value = fields.address
      handled = true
    }
    if (fields.snmp_username) {
      snmpUsernameError.value = fields.snmp_username
      handled = true
    }
    if (fields.snmp_password) {
      snmpPasswordError.value = fields.snmp_password
      handled = true
    }
    if (fields.ssh_username) {
      sshUsernameError.value = fields.ssh_username
      handled = true
    }
    if (fields.ssh_password) {
      sshPasswordError.value = fields.ssh_password
      handled = true
    }
    if (fields.auto_sync_interval_minutes) {
      autoSyncIntervalError.value = fields.auto_sync_interval_minutes
      handled = true
    }
    if (handled) {
      const messages = [
        fields.address,
        fields.snmp_username,
        fields.snmp_password,
        fields.ssh_username,
        fields.ssh_password,
        fields.auto_sync_interval_minutes,
      ].filter(Boolean)
      if (messages.length) formToasts.notify('router-form', messages.join(' '))
      if (fields.address) focusAddress()
      else if (fields.snmp_username) focusSnmpUsername()
      else if (fields.snmp_password) focusSnmpPassword()
      else if (fields.ssh_username) focusSshUsername()
      else if (fields.auto_sync_interval_minutes) focusSyncInterval()
      else focusSshPassword()
    } else {
      generalError.value = errorMessage(error, 'Не удалось сохранить настройки роутера.')
      formToasts.notify('router-form', generalError.value)
    }
  } finally {
    if (isMounted) {
      saving.value = false
      if (saved) {
        scheduleAvailabilityCheck()
        scheduleSnmpAvailabilityCheck()
        scheduleSshAvailabilityCheck()
        void loadScannerStatus()
      }
    }
  }
}

onMounted(() => {
  topbarReady.value = true
  void load()
  availabilityPoll = window.setInterval(() => {
    if (document.visibilityState !== 'visible' || saving.value) return
    if (!availabilityAbort) void checkAvailability()
    if (!snmpAvailabilityAbort) void checkSnmpAvailability()
    if (!sshAvailabilityAbort) void checkSshAvailability()
  }, ROUTER_AVAILABILITY_POLL_MS)
  document.addEventListener('visibilitychange', handleAvailabilityVisibilityChange)
})

onBeforeUnmount(() => {
  isMounted = false
  activeRequest?.abort()
  scannerRequest?.abort()
  scannerRequest = null
  scannerSequence += 1
  cancelAvailabilityCheck()
  cancelSnmpAvailabilityCheck()
  cancelSshAvailabilityCheck()
  if (availabilityPoll !== undefined) window.clearInterval(availabilityPoll)
  document.removeEventListener('visibilitychange', handleAvailabilityVisibilityChange)
  formToasts.resolve('router-form')
  errorToasts.resolve('load')
  errorToasts.resolve('scanner')
  errorToasts.resolve('scanner-sync')
  errorToasts.resolve('availability')
  errorToasts.resolve('snmp-availability')
  errorToasts.resolve('ssh-availability')
})
</script>

<template>
  <div class="router-settings-page">
    <PageHeader
      kicker="Настройки · Сеть"
      title="Роутер"
      description="Укажите адрес ESR-3250 и параметры доступа к устройству по SNMP и SSH."
    />

    <Teleport v-if="topbarReady" to="#topbar-actions">
      <template v-if="dirty">
        <button
          type="button"
          class="btn btn-secondary btn-sm topbar-cancel"
          :disabled="saving"
          @click="resetForm"
        >
          Отменить
        </button>
        <button
          type="submit"
          form="router-settings-form"
          class="btn btn-primary btn-sm apply-button"
          :disabled="saving"
        >
          <span v-if="saving" class="spinner spinner-sm" aria-hidden="true"></span>
          <AppIcon v-else name="check" :size="17" />
          Применить
        </button>
      </template>
    </Teleport>

    <div v-if="loading" class="router-card settings-state" role="status">
      <div class="card-loading">
        <span class="spinner" aria-hidden="true"></span>
        <span>Загружаем настройки…</span>
      </div>
    </div>

    <div v-else-if="loadError" class="router-card settings-state">
      <div class="load-error">
        <div class="form-alert" role="alert">
          <AppIcon name="alert-circle" :size="18" />
          <span>{{ loadError }}</span>
        </div>
        <button type="button" class="btn btn-secondary" @click="load">
          <AppIcon name="refresh" :size="16" />
          Повторить
        </button>
      </div>
    </div>

    <form
      v-else
      id="router-settings-form"
      class="router-layout"
      novalidate
      @submit.prevent="save"
    >
      <div v-if="generalError" class="form-alert settings-alert" role="alert">
        <AppIcon name="alert-circle" :size="18" />
        <span>{{ generalError }}</span>
      </div>

      <section class="router-card connection-card" aria-labelledby="router-card-title">
        <header class="card-header">
          <span class="card-icon" aria-hidden="true">
            <AppIcon name="router" :size="23" />
          </span>
          <div class="card-heading">
            <h2 id="router-card-title">Параметры подключения</h2>
            <p>Адрес роутера для проверки доступности и сбора показателей.</p>
          </div>
        </header>

        <div class="card-body">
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
              Без http://, порта и пути. Например: 192.168.1.1 или router.local.
            </p>
          </div>
        </div>

        <div
          v-if="checkedAddress"
          class="router-status"
          :class="`is-${availabilityPhase}`"
          :data-state="availabilityPhase"
          role="status"
          aria-live="polite"
        >
          <span
            v-if="availabilityPhase === 'checking'"
            class="spinner router-status-spinner"
            aria-hidden="true"
          ></span>
          <span v-else class="router-status-dot" aria-hidden="true"></span>
          <p>{{ availabilityText }}</p>
        </div>
      </section>

      <section class="router-card snmp-block" aria-labelledby="router-snmp-title">
        <header class="card-header">
          <span class="card-icon" aria-hidden="true">
            <AppIcon name="shield" :size="23" />
          </span>
          <div class="card-heading">
            <h2 id="router-snmp-title">Доступ к SNMP-серверу</h2>
            <p>SNMPv3 · аутентификация SHA-1 · шифрование AES-256</p>
          </div>
        </header>

        <div class="card-body">
          <div class="snmp-fields">
            <div class="field">
              <label class="field-label" for="router-snmp-username">Логин SNMP</label>
              <input
                id="router-snmp-username"
                v-model="form.snmp_username"
                class="input"
                type="text"
                name="snmp_username"
                autocomplete="off"
                autocapitalize="off"
                spellcheck="false"
                maxlength="32"
                placeholder="Введите логин"
                :disabled="saving"
                :aria-invalid="snmpUsernameError ? 'true' : undefined"
                :aria-describedby="snmpUsernameError ? 'router-snmp-username-error' : undefined"
              />
              <p
                v-if="snmpUsernameError"
                id="router-snmp-username-error"
                class="field-error"
                role="alert"
              >
                <AppIcon name="alert-circle" :size="15" />
                <span>{{ snmpUsernameError }}</span>
              </p>
              <p v-else class="field-hint">Пользователь с доступом read-only.</p>
            </div>

            <div class="field">
              <label class="field-label" for="router-snmp-password">Пароль SNMP</label>
              <div class="password-input">
                <input
                  id="router-snmp-password"
                  v-model="form.snmp_password"
                  class="input"
                  :type="showSnmpPassword ? 'text' : 'password'"
                  name="snmp_password"
                  autocomplete="new-password"
                  autocapitalize="off"
                  spellcheck="false"
                  maxlength="128"
                  placeholder="Введите пароль"
                  :disabled="saving"
                  :aria-invalid="snmpPasswordError ? 'true' : undefined"
                  :aria-describedby="
                    snmpPasswordError ? 'router-snmp-password-error' : 'router-snmp-password-hint'
                  "
                />
                <button
                  type="button"
                  class="password-toggle"
                  :aria-label="showSnmpPassword ? 'Скрыть пароль SNMP' : 'Показать пароль SNMP'"
                  :aria-pressed="showSnmpPassword"
                  :disabled="saving"
                  @click="showSnmpPassword = !showSnmpPassword"
                >
                  <AppIcon :name="showSnmpPassword ? 'eye-off' : 'eye'" :size="18" />
                </button>
              </div>
              <p
                v-if="snmpPasswordError"
                id="router-snmp-password-error"
                class="field-error"
                role="alert"
              >
                <AppIcon name="alert-circle" :size="15" />
                <span>{{ snmpPasswordError }}</span>
              </p>
              <p v-else id="router-snmp-password-hint" class="field-hint">
                {{ snmpPasswordHint }}
              </p>
            </div>
          </div>

          <div
            class="snmp-status"
            :class="`is-${snmpAvailabilityPhase}`"
            :data-state="snmpAvailabilityPhase"
            role="status"
            aria-live="polite"
          >
            <span
              v-if="snmpAvailabilityPhase === 'checking'"
              class="spinner router-status-spinner"
              aria-hidden="true"
            ></span>
            <span v-else class="snmp-status-dot" aria-hidden="true"></span>
            <p>{{ snmpAvailabilityText }}</p>
          </div>
        </div>
      </section>

      <section class="router-card ssh-block" aria-labelledby="router-ssh-title">
        <header class="card-header">
          <span class="card-icon" aria-hidden="true">
            <AppIcon name="terminal" :size="23" />
          </span>
          <div class="card-heading">
            <h2 id="router-ssh-title">Административная учётная запись</h2>
            <p>Проверка SSH-доступа к командной строке роутера</p>
          </div>
        </header>

        <div class="card-body">
          <div class="ssh-fields">
            <div class="field">
              <label class="field-label" for="router-ssh-username">Логин</label>
              <input
                id="router-ssh-username"
                v-model="form.ssh_username"
                class="input"
                type="text"
                name="ssh_username"
                autocomplete="off"
                autocapitalize="off"
                spellcheck="false"
                maxlength="64"
                placeholder="Введите логин"
                :disabled="saving"
                :aria-invalid="sshUsernameError ? 'true' : undefined"
                :aria-describedby="
                  sshUsernameError ? 'router-ssh-username-error' : 'router-ssh-username-hint'
                "
              />
              <p
                v-if="sshUsernameError"
                id="router-ssh-username-error"
                class="field-error"
                role="alert"
              >
                <AppIcon name="alert-circle" :size="15" />
                <span>{{ sshUsernameError }}</span>
              </p>
              <p v-else id="router-ssh-username-hint" class="field-hint">
                Логин административной учётной записи роутера.
              </p>
            </div>

            <div class="field">
              <label class="field-label" for="router-ssh-password">Пароль</label>
              <div class="password-input">
                <input
                  id="router-ssh-password"
                  v-model="form.ssh_password"
                  class="input"
                  :type="showSshPassword ? 'text' : 'password'"
                  name="ssh_password"
                  autocomplete="new-password"
                  autocapitalize="off"
                  spellcheck="false"
                  maxlength="128"
                  placeholder="Введите пароль"
                  :disabled="saving"
                  :aria-invalid="sshPasswordError ? 'true' : undefined"
                  :aria-describedby="
                    sshPasswordError ? 'router-ssh-password-error' : 'router-ssh-password-hint'
                  "
                />
                <button
                  type="button"
                  class="password-toggle"
                  :aria-label="showSshPassword ? 'Скрыть пароль SSH' : 'Показать пароль SSH'"
                  :aria-pressed="showSshPassword"
                  :disabled="saving"
                  @click="showSshPassword = !showSshPassword"
                >
                  <AppIcon :name="showSshPassword ? 'eye-off' : 'eye'" :size="18" />
                </button>
              </div>
              <p
                v-if="sshPasswordError"
                id="router-ssh-password-error"
                class="field-error"
                role="alert"
              >
                <AppIcon name="alert-circle" :size="15" />
                <span>{{ sshPasswordError }}</span>
              </p>
              <p v-else id="router-ssh-password-hint" class="field-hint">
                {{ sshPasswordHint }}
              </p>
            </div>
          </div>

          <div
            class="ssh-status"
            :class="`is-${sshAvailabilityPhase}`"
            :data-state="sshAvailabilityPhase"
            role="status"
            aria-live="polite"
          >
            <span
              v-if="sshAvailabilityPhase === 'checking'"
              class="spinner router-status-spinner"
              aria-hidden="true"
            ></span>
            <span v-else class="ssh-status-dot" aria-hidden="true"></span>
            <p>{{ sshAvailabilityText }}</p>
          </div>
        </div>
      </section>

      <section
        class="router-card sync-block"
        aria-labelledby="router-sync-title"
        :aria-busy="syncing ? 'true' : 'false'"
      >
        <header class="card-header">
          <span class="card-icon" aria-hidden="true">
            <AppIcon name="refresh" :size="23" />
          </span>
          <div class="card-heading">
            <h2 id="router-sync-title">Синхронизация с конфигурацией роутера</h2>
            <p>
              Добавляет новые IP SLA-хосты и убирает из «Табло» тесты, которых больше
              нет в конфигурации роутера.
            </p>
          </div>
        </header>

        <div class="card-body">
          <div class="sync-schedule">
            <label class="sync-checkbox" for="router-sync-enabled">
              <input
                id="router-sync-enabled"
                v-model="form.auto_sync_enabled"
                type="checkbox"
                name="auto_sync_enabled"
                :disabled="saving"
              />
              <span>Выполнять автосинхронизацию каждые</span>
            </label>
            <div class="sync-interval" :class="{ 'has-error': !!autoSyncIntervalError }">
              <input
                id="router-sync-interval"
                v-model.number="form.auto_sync_interval_minutes"
                class="input sync-interval-input"
                type="number"
                name="auto_sync_interval_minutes"
                min="1"
                max="1440"
                step="1"
                inputmode="numeric"
                aria-label="Интервал автосинхронизации в минутах"
                :disabled="saving"
                :aria-invalid="autoSyncIntervalError ? 'true' : 'false'"
                :aria-describedby="
                  autoSyncIntervalError
                    ? 'router-sync-interval-error'
                    : 'router-sync-interval-hint'
                "
              />
              <span>мин.</span>
            </div>
          </div>
          <p
            v-if="autoSyncIntervalError"
            id="router-sync-interval-error"
            class="field-error sync-field-error"
            role="alert"
          >
            <AppIcon name="alert-circle" :size="15" />
            <span>{{ autoSyncIntervalError }}</span>
          </p>
          <p v-else id="router-sync-interval-hint" class="field-hint">
            Целое число от 1 до 1440. По умолчанию — 5 минут. Синхронизация использует
            сохранённые настройки.
          </p>

          <div class="sync-actions">
            <div
              class="sync-status"
              :class="scannerStatusClass"
              role="status"
              aria-live="polite"
            >
              <span
                v-if="scannerStatusClass === 'is-checking'"
                class="spinner router-status-spinner"
                aria-hidden="true"
              ></span>
              <span v-else class="sync-status-dot" aria-hidden="true"></span>
              <p>{{ scannerStatusText }}</p>
            </div>
            <button
              type="button"
              class="btn btn-primary sync-button"
              :disabled="syncDisabled"
              :title="dirty ? 'Сначала сохраните изменения настроек' : undefined"
              @click="syncConfig"
            >
              <span v-if="syncing" class="spinner spinner-sm" aria-hidden="true"></span>
              <AppIcon v-else name="refresh" :size="16" />
              {{ syncing ? 'Синхронизируем…' : 'Синхронизировать' }}
            </button>
          </div>

          <div v-if="scannerActionError" class="form-alert" role="alert">
            <AppIcon name="alert-circle" :size="18" />
            <span>{{ scannerActionError }}</span>
          </div>
        </div>
      </section>

      <div class="form-actions">
        <p class="change-note" aria-live="polite">
          <span
            class="status-dot"
            :class="{ saved: !dirty && hasSavedSettings, dirty }"
            aria-hidden="true"
          ></span>
          <span v-if="dirty">Есть несохранённые изменения</span>
          <span v-else-if="hasSavedSettings">Настройки сохранены</span>
          <span v-else>Настройки ещё не заданы</span>
        </p>
      </div>
    </form>
  </div>
</template>

<style scoped>
.router-layout {
  width: 100%;
  max-width: 960px;
}

.router-card {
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

.snmp-block {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 20px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
}

.snmp-header {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}

.snmp-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex: none;
  border: 1px solid var(--accent-border);
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.snmp-header h3 {
  color: var(--text);
  font-size: 14px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.35;
}

.snmp-header p {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.5;
}

.snmp-fields {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.snmp-fields .field {
  min-width: 0;
}

.password-input {
  position: relative;
}

.password-input .input {
  width: 100%;
  height: 44px;
  padding-right: 44px;
  font-size: 13.5px;
}

.password-toggle {
  position: absolute;
  top: 50%;
  right: 5px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  color: var(--text-3);
  transform: translateY(-50%);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.password-toggle:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}

.password-toggle:disabled {
  opacity: 0.5;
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

.router-status {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: -2px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.55;
}

.router-status p {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
}

.router-status-dot {
  width: 7px;
  height: 7px;
  flex: none;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--text-3);
}

.router-status.is-available .router-status-dot {
  background: var(--success);
  box-shadow: 0 0 0 3px var(--success-soft);
}

.router-status.is-unavailable .router-status-dot,
.router-status.is-error .router-status-dot {
  background: var(--danger);
  box-shadow: 0 0 0 3px var(--danger-soft);
}

.router-status.is-error p {
  color: var(--danger-text);
}

.router-status-spinner {
  width: 14px;
  height: 14px;
  flex: none;
  margin-top: 1px;
  color: var(--accent-text);
}

.snmp-status {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding-top: 15px;
  border-top: 1px solid var(--border);
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.55;
}

.snmp-status p {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
}

.snmp-status-dot {
  width: 7px;
  height: 7px;
  flex: none;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--text-3);
}

.snmp-status.is-available .snmp-status-dot {
  background: var(--success);
  box-shadow: 0 0 0 3px var(--success-soft);
}

.snmp-status.is-unavailable .snmp-status-dot,
.snmp-status.is-error .snmp-status-dot {
  background: var(--danger);
  box-shadow: 0 0 0 3px var(--danger-soft);
}

.snmp-status.is-error p {
  color: var(--danger-text);
}

.ssh-block {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 20px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
}

.ssh-header {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}

.ssh-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex: none;
  border: 1px solid var(--accent-border);
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.ssh-header h3 {
  color: var(--text);
  font-size: 14px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.35;
}

.ssh-header p {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.5;
}

.ssh-fields {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.ssh-fields .field {
  min-width: 0;
}

.ssh-status {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding-top: 15px;
  border-top: 1px solid var(--border);
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.55;
}

.ssh-status p {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
}

.ssh-status-dot {
  width: 7px;
  height: 7px;
  flex: none;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--text-3);
}

.ssh-status.is-available .ssh-status-dot {
  background: var(--success);
  box-shadow: 0 0 0 3px var(--success-soft);
}

.ssh-status.is-unavailable .ssh-status-dot,
.ssh-status.is-error .ssh-status-dot {
  background: var(--danger);
  box-shadow: 0 0 0 3px var(--danger-soft);
}

.ssh-status.is-error p {
  color: var(--danger-text);
}

.sync-block {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 20px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
}

.sync-header {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}

.sync-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex: none;
  border: 1px solid var(--accent-border);
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.sync-heading {
  min-width: 0;
}

.sync-header h3 {
  color: var(--text);
  font-size: 14px;
  font-weight: 700;
  letter-spacing: -0.01em;
  line-height: 1.35;
}

.sync-header p {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.5;
}

.sync-schedule {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 12px;
}

.sync-checkbox {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  color: var(--text);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.45;
  cursor: pointer;
  user-select: none;
}

.sync-checkbox input {
  width: 16px;
  height: 16px;
  margin: 0;
  flex: none;
  accent-color: var(--accent);
  cursor: pointer;
}

.sync-checkbox input:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.sync-interval {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--text-2);
  font-size: 13px;
}

.sync-interval-input {
  width: 82px;
  height: 38px;
  min-height: 38px;
  padding: 0 8px;
  text-align: center;
  font-weight: 700;
  color: var(--text);
}

.sync-interval.has-error .sync-interval-input {
  border-color: var(--danger);
}

.sync-field-error {
  margin-top: -8px;
}

.sync-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px 16px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}

.sync-status {
  display: flex;
  flex: 1 1 280px;
  align-items: flex-start;
  gap: 9px;
  min-width: 0;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.55;
}

.sync-status p {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
}

.sync-status-dot {
  width: 7px;
  height: 7px;
  flex: none;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--text-3);
}

.sync-status.is-available .sync-status-dot {
  background: var(--success);
  box-shadow: 0 0 0 3px var(--success-soft);
}

.sync-status.is-warning .sync-status-dot {
  background: var(--warning);
  box-shadow: 0 0 0 3px var(--warning-soft);
}

.sync-status.is-warning p {
  color: var(--warning);
}

.sync-status.is-error .sync-status-dot {
  background: var(--danger);
  box-shadow: 0 0 0 3px var(--danger-soft);
}

.sync-status.is-error p {
  color: var(--danger-text);
}

.sync-button {
  flex: none;
  min-width: 170px;
}

.action-buttons {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 10px;
  margin-left: auto;
}

@media (max-width: 720px) {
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

  .snmp-block {
    gap: 15px;
    padding: 16px;
    border-radius: 14px;
  }

  .ssh-block {
    gap: 15px;
    padding: 16px;
    border-radius: 14px;
  }

  .sync-block {
    gap: 15px;
    padding: 16px;
    border-radius: 14px;
  }

  .sync-actions {
    align-items: stretch;
    flex-direction: column;
  }

  .sync-status {
    flex: none;
  }

  .sync-button {
    width: 100%;
  }

  .snmp-fields {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }

  .ssh-fields {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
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

/* Карточки настроек: четыре самостоятельных блока в две колонки. */
.router-layout {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: 22px;
  width: 100%;
  max-width: none;
}

.settings-alert,
.form-actions {
  grid-column: 1 / -1;
}

.router-card.snmp-block,
.router-card.ssh-block,
.router-card.sync-block {
  display: block;
  gap: normal;
  padding: clamp(22px, 2.2vw, 30px);
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background:
    radial-gradient(420px 240px at 100% 0%, rgb(var(--accent-rgb) / 0.065), transparent 72%),
    var(--surface);
}

.card-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding-top: 24px;
}

.connection-card .card-body {
  padding-top: 24px;
}

.connection-card .router-status {
  margin-top: 20px;
}

.sync-block .sync-actions {
  margin-top: 2px;
}

.settings-state .load-error {
  padding-top: 0;
}

.form-actions {
  padding: 2px 2px 0;
}

.apply-button {
  min-width: 118px;
  height: 38px;
  padding: 0 16px;
  border-radius: var(--radius-md);
  font-size: 13px;
}

.topbar-cancel {
  height: 38px;
  padding: 0 16px;
  border-radius: var(--radius-md);
  font-size: 13px;
}

@media (max-width: 1180px) {
  .router-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 720px) {
  .router-card.snmp-block,
  .router-card.ssh-block,
  .router-card.sync-block {
    gap: normal;
    padding: 20px;
    border-radius: var(--radius-lg);
  }

  .card-body {
    gap: 16px;
    padding-top: 20px;
  }
}
</style>
