<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { apiRequest, errorMessage } from '../api/http'
import AddHostModal from '../components/AddHostModal.vue'
import AppIcon from '../components/AppIcon.vue'
import HostAvailability24h from '../components/HostAvailability24h.vue'
import HostGroupsEditorModal from '../components/HostGroupsEditorModal.vue'
import HostLatencyPanel from '../components/HostLatencyPanel.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'
import type {
  HostAvailabilityScale,
  HostGroup,
  HostRow,
  HostStatus,
  HostsOverview,
} from '../types'
import {
  DEFAULT_HOST_AVAILABILITY_SCALE,
  HOST_AVAILABILITY_SCALE_OPTIONS,
  getHostAvailabilityScaleOption,
  getHostAvailabilityWindowShortLabel,
} from '../utils/availability'
import { hostTypeCode, hostTypeHint } from '../utils/hostTypes'
import { formatDayTime } from '../utils/metrics'
import { useErrorToasts } from '../utils/useErrorToasts'

type LoadingKind = 'initial' | 'refresh' | 'poll' | 'scale'
type SummaryTone = 'ok' | 'warning' | 'error' | 'neutral'

const auth = useAuthStore()
const toast = useToastStore()
const errorToasts = useErrorToasts()
const data = ref<HostsOverview | null>(null)
const error = ref('')
const activeRequest = ref<LoadingKind | null>(null)
const expandedHostId = ref<number | null>(null)
const overviewVersion = ref(0)
const isMobile = ref(false)
const groupsEditorOpen = ref(false)
const addHostOpen = ref(false)
const editingHost = ref<HostRow | null>(null)
const addHostGroupId = ref<number | null>(null)
const addHostGroupName = ref('')
const collapsedGroupIds = ref<number[]>([])
const availabilityScale = ref<HostAvailabilityScale>(DEFAULT_HOST_AVAILABILITY_SCALE)
const availabilityScaleOption = computed(() =>
  getHostAvailabilityScaleOption(availabilityScale.value),
)
const availabilityWindowShortLabel = computed(() =>
  getHostAvailabilityWindowShortLabel(availabilityScale.value),
)

let mounted = false
let pollTimer: number | undefined
let requestSeq = 0
let controller: AbortController | null = null
let mobileQuery: MediaQueryList | null = null

const loading = computed(() => activeRequest.value !== null)
const showRefreshing = computed(() => activeRequest.value === 'refresh')
const hosts = computed(() => data.value?.hosts ?? [])
const groups = computed<HostGroup[]>(() => {
  const current = data.value
  if (!current) return []
  if (current.groups?.length) return current.groups
  return [
    {
      id: 0,
      name: 'Общая группа',
      description: 'Все хосты',
      position: 0,
      is_default: true,
      hosts: current.hosts,
    },
  ]
})
const testIds = computed(() => data.value?.test_ids ?? [])
const statusLabels: Record<HostStatus, string> = {
  up: 'Доступен',
  down: 'Недоступен',
  unknown: 'Статус неизвестен',
  disabled: 'Мониторинг отключен',
}

const reasonMessages: Record<string, string> = {
  router_not_configured: 'Адрес роутера не указан.',
  snmp_not_configured: 'В настройках не заданы логин или пароль SNMP.',
  authentication_failed: 'SNMP-сервер отклонил логин или пароль.',
  timeout: 'Роутер не ответил на SNMP-запрос вовремя.',
  unreachable: 'Роутер недоступен по сети.',
  test_not_found: 'На роутере не настроен IP SLA тест.',
  invalid_response: 'Роутер вернул неполные данные IP SLA.',
  snmp_error: 'При получении данных IP SLA произошла ошибка.',
}

function reasonMessage(reason: string | null): string {
  return (
    (reason && reasonMessages[reason]) ||
    'Проверьте доступность роутера и параметры доступа к SNMP-серверу.'
  )
}

function statusLabel(status: HostStatus): string {
  return statusLabels[status] ?? statusLabels.unknown
}

const responseFormatter = new Intl.NumberFormat('ru-RU', {
  maximumFractionDigits: 2,
})

const autoSyncEnabled = computed(() => data.value?.scanner?.auto_sync_enabled ?? true)

function formatResponse(value: number | null): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return responseFormatter.format(value)
}

function formatInterval(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '—'
  if (seconds % 60 === 0) return `${seconds / 60} мин`
  return `${seconds} с`
}

const emptyState = computed<{
  icon: string
  title: string
  detail: string
  settings: boolean
  actionLabel: string
  tone: SummaryTone
}>(() => {
  const current = data.value
  const collector = current?.collector
  const scanner = current?.scanner
  const reason = collector?.reason ?? null
  const scannerReason = scanner?.reason ?? null
  const interval = collector?.interval_seconds ?? 30
  const scanInterval = formatInterval(scanner?.interval_seconds ?? 300)
  const lastAttempt = collector?.last_attempt_at
    ? ` Последняя попытка: ${formatDayTime(collector.last_attempt_at)}.`
    : ''

  if (
    current?.router_address &&
    !testIds.value.length &&
    scanner?.last_success_at
  ) {
    if (scanner.status === 'error' || scanner.reason) {
      return {
        icon: 'alert-circle',
        title: 'Не удалось обновить список IP SLA тестов',
        detail: `${reasonMessage(scannerReason)} Последняя успешная синхронизация: ${formatDayTime(scanner.last_success_at)}.`,
        settings: true,
        actionLabel: 'Проверить настройки',
        tone: 'error',
      }
    }
    if (!autoSyncEnabled.value) {
      return {
        icon: 'server',
        title: 'Хосты ещё не добавлены',
        detail:
          'На роутере нет IP SLA-тестов. Добавьте хост вручную или запустите синхронизацию в настройках роутера.',
        settings: true,
        actionLabel: 'Настроить синхронизацию',
        tone: 'neutral',
      }
    }
    return {
      icon: 'server',
      title: 'Хосты ещё не добавлены',
      detail: `На роутере нет IP SLA-тестов. Добавьте хост вручную или дождитесь синхронизации: конфигурация проверяется каждые ${scanInterval}.`,
      settings: false,
      actionLabel: '',
      tone: 'neutral',
    }
  }

  if (reason === 'snmp_not_configured') {
    return {
      icon: 'shield',
      title: 'SNMP не настроен',
      detail:
        'Укажите логин и пароль SNMP-сервера в настройках роутера, чтобы собирать данные IP SLA, или добавьте хост с методом PING.',
      settings: true,
      actionLabel: 'Настроить SNMP',
      tone: 'error',
    }
  }
  if (reason === 'authentication_failed') {
    return {
      icon: 'shield',
      title: 'SNMP-сервер отклонил вход',
      detail:
        'Проверьте логин и пароль пользователя SNMP. Пользователь должен иметь доступ read-only, а пароль — использоваться для аутентификации и шифрования.',
      settings: true,
      actionLabel: 'Проверить доступ',
      tone: 'error',
    }
  }
  if (reason === 'test_not_found') {
    const missingTest = current?.test_ids?.[0] ?? current?.test_id ?? 101
    return {
      icon: 'server',
      title: 'IP SLA тест не настроен',
      detail: `На роутере не найден IP SLA тест ${missingTest}. Настройте тест на роутере или проверьте подключение к SNMP-серверу.`,
      settings: true,
      actionLabel: 'Проверить настройки',
      tone: 'error',
    }
  }
  if (collector?.status === 'error' || reason) {
    return {
      icon: 'alert-circle',
      title: 'Не удалось получить данные о хостах',
      detail: `${reasonMessage(reason)}${lastAttempt}`,
      settings: true,
      actionLabel: 'Проверить настройки',
      tone: 'error',
    }
  }
  return {
    icon: 'server',
    title: 'Данные о хостах ещё не собраны',
    detail: `IP SLA-хосты опрашиваются каждые ${interval} с, PING-хосты — с выбранным интервалом. Первая строка таблицы появится после успешной проверки.`,
    settings: false,
    actionLabel: '',
    tone: 'neutral',
  }
})

const overview = computed<{
  tone: SummaryTone
  icon: string
  title: string
  detail: string
}>(() => {
  const current = data.value
  if (!current) {
    return { tone: 'neutral', icon: 'server', title: 'Хосты', detail: 'Загружаем данные…' }
  }
  if (!current.router_address) {
    return {
      tone: 'neutral',
      icon: 'router',
      title: 'Адрес роутера не задан',
      detail: 'Укажите адрес ESR-3250 в настройках, чтобы начать сбор данных IP SLA и PING.',
    }
  }
  const collector = current.collector
  const interval = collector.interval_seconds
  const lastCheck = formatDayTime(collector.last_success_at)
  if (!hosts.value.length) {
    return {
      tone: emptyState.value.tone,
      icon: emptyState.value.icon,
      title: emptyState.value.title,
      detail: emptyState.value.detail,
    }
  }
  const disabledCount = hosts.value.filter((host) => host.status === 'disabled').length
  const monitoredHosts = hosts.value.filter((host) => host.status !== 'disabled')
  if (!monitoredHosts.length) {
    return {
      tone: 'neutral',
      icon: 'pause-circle',
      title: 'Мониторинг хостов отключен',
      detail: `Мониторинг отключен для всех хостов: ${disabledCount}. Включите IP SLA тесты на роутере и дождитесь синхронизации.`,
    }
  }
  const disabledNote = disabledCount ? ` · отключено: ${disabledCount}` : ''
  if (collector.stale) {
    const reason = collector.reason ? `${reasonMessage(collector.reason)} ` : ''
    return {
      tone: 'warning',
      icon: 'alert-circle',
      title: 'Данные устарели',
      detail: `${reason}Последняя успешная проверка: ${lastCheck} · обновление каждые ${interval} с.`,
    }
  }
  const downCount = monitoredHosts.filter((host) => host.status === 'down').length
  const unknownCount = monitoredHosts.filter((host) => host.status === 'unknown').length
  if (downCount > 0) {
    return {
      tone: 'error',
      icon: 'alert-circle',
      title: downCount === monitoredHosts.length ? 'Хосты недоступны' : 'Есть недоступные хосты',
      detail: `Недоступных хостов: ${downCount} из ${monitoredHosts.length}${disabledNote} · последняя проверка: ${lastCheck} · обновление каждые ${interval} с.`,
    }
  }
  if (unknownCount > 0) {
    return {
      tone: 'warning',
      icon: 'alert-circle',
      title: 'Статус хостов неизвестен',
      detail: `Последняя проверка: ${lastCheck}${disabledNote} · обновление каждые ${interval} с.`,
    }
  }
  return {
    tone: 'ok',
    icon: 'shield-check',
    title: 'Хосты доступны',
    detail: `Последняя проверка: ${lastCheck}${disabledNote} · обновление каждые ${interval} с.`,
  }
})

const scannerNotice = computed<{ text: string } | null>(() => {
  const current = data.value
  if (!current?.router_address || !hosts.value.length) return null
  const scanner = current.scanner
  if (!scanner) return null
  if (scanner.status === 'not_configured') {
    return {
      text: scanner.last_success_at
        ? `Список IP SLA тестов не синхронизируется: укажите данные SNMP в настройках роутера. Показан список от ${formatDayTime(scanner.last_success_at)}.`
        : 'Список IP SLA тестов не синхронизируется: укажите данные SNMP в настройках роутера.',
    }
  }
  if (scanner.status === 'error' || scanner.reason) {
    const since = scanner.last_success_at
      ? ` Показан список от ${formatDayTime(scanner.last_success_at)}.`
      : ''
    return {
      text: `Не удалось обновить список IP SLA тестов: ${reasonMessage(scanner.reason)}${since}`,
    }
  }
  if (scanner.stale) {
    const lastSync = scanner.last_success_at
      ? formatDayTime(scanner.last_success_at)
      : '—'
    return {
      text: `Список IP SLA тестов давно не обновлялся. Последняя синхронизация: ${lastSync}.`,
    }
  }
  return null
})

let lastScannerNotice = ''
watch(scannerNotice, (notice) => {
  const text = notice?.text ?? ''
  if (!text) {
    lastScannerNotice = ''
    errorToasts.resolve('scanner-notice')
    return
  }
  if (text === lastScannerNotice) return
  lastScannerNotice = text
  const scanner = data.value?.scanner
  if (scanner?.status === 'error' || scanner?.reason) {
    errorToasts.notify('scanner-notice', text)
  } else {
    errorToasts.resolve('scanner-notice')
    toast.warning(text)
  }
})

function schedulePoll(): void {
  if (pollTimer !== undefined) window.clearTimeout(pollTimer)
  if (!mounted) return
  const seconds = Math.max(5, data.value?.collector.interval_seconds ?? 30)
  pollTimer = window.setTimeout(() => {
    pollTimer = undefined
    if (!mounted) return
    if (document.visibilityState !== 'visible') return
    if (activeRequest.value !== null) {
      schedulePoll()
      return
    }
    void loadHosts('poll')
  }, seconds * 1000)
}

async function loadHosts(
  kind: LoadingKind,
  scale: HostAvailabilityScale = availabilityScale.value,
): Promise<void> {
  const seq = ++requestSeq
  controller?.abort()
  const nextController = new AbortController()
  controller = nextController
  activeRequest.value = kind
  if (kind === 'refresh') error.value = ''
  const previousScale = data.value?.availability_scale ?? availabilityScale.value
  if (kind === 'scale') availabilityScale.value = scale

  try {
    const payload = await apiRequest<HostsOverview>(
      `/hosts/overview/?availability_scale=${encodeURIComponent(scale)}`,
      { signal: nextController.signal },
    )
    if (!mounted || seq !== requestSeq) return
    data.value = payload
    if (kind === 'scale') {
      availabilityScale.value = payload.availability_scale ?? scale
    }
    error.value = ''
    errorToasts.resolve('overview')
    if (expandedHostId.value !== null) {
      const expandedHost = payload.hosts.find((host) => host.id === expandedHostId.value)
      if (!expandedHost || expandedHost.status === 'disabled') {
        expandedHostId.value = null
      }
    }
    overviewVersion.value += 1
  } catch (caught) {
    if (!mounted || seq !== requestSeq || nextController.signal.aborted) return
    if (kind === 'scale') availabilityScale.value = previousScale
    const message = errorMessage(
      caught,
      'Не удалось загрузить данные о хостах. Проверьте соединение и попробуйте ещё раз.',
    )
    error.value = message
    errorToasts.notify('overview', message)
  } finally {
    if (mounted && seq === requestSeq) {
      activeRequest.value = null
      controller = null
      schedulePoll()
    }
  }
}

function selectAvailabilityScale(scale: HostAvailabilityScale): void {
  if (scale === availabilityScale.value || loading.value) return
  availabilityScale.value = scale
  void loadHosts('scale', scale)
}

function refreshNow(): void {
  if (loading.value) return
  void loadHosts(data.value ? 'refresh' : 'initial')
}

function groupsWithPreservedAvailability(groups: HostGroup[]): HostGroup[] {
  const previousById = new Map(hosts.value.map((host) => [host.id, host]))
  return groups.map((group) => ({
    ...group,
    hosts: group.hosts.map((host) => {
      const previous = previousById.get(host.id)
      if (previous) {
        return { ...host, availability_24h: previous.availability_24h }
      }
      return {
        ...host,
        availability_24h:
          availabilityScale.value === DEFAULT_HOST_AVAILABILITY_SCALE
            ? host.availability_24h
            : [],
      }
    }),
  }))
}

function toggleHost(hostId: number): void {
  const host = hosts.value.find((item) => item.id === hostId)
  if (!host || host.status === 'disabled') return
  expandedHostId.value = expandedHostId.value === hostId ? null : hostId
}

function isGroupCollapsed(groupId: number): boolean {
  return collapsedGroupIds.value.includes(groupId)
}

function groupCounts(group: HostGroup): { up: number; down: number; unknown: number; disabled: number } {
  return {
    up: group.hosts.filter((host) => host.status === 'up').length,
    down: group.hosts.filter((host) => host.status === 'down').length,
    unknown: group.hosts.filter((host) => host.status === 'unknown').length,
    disabled: group.hosts.filter((host) => host.status === 'disabled').length,
  }
}

function toggleGroup(group: HostGroup): void {
  if (isGroupCollapsed(group.id)) {
    collapsedGroupIds.value = collapsedGroupIds.value.filter((id) => id !== group.id)
    return
  }
  if (group.hosts.some((host) => host.id === expandedHostId.value)) {
    expandedHostId.value = null
  }
  collapsedGroupIds.value = [...collapsedGroupIds.value, group.id]
}

function openGroupsEditor(): void {
  if (!data.value) return
  groupsEditorOpen.value = true
}

function openAddHost(group?: HostGroup): void {
  const target = group ?? groups.value[0]
  editingHost.value = null
  addHostGroupId.value = target?.id ?? null
  addHostGroupName.value = target?.name || 'Общая группа'
  addHostOpen.value = true
}

function openEditHost(host: HostRow): void {
  const group = groups.value.find((item) =>
    item.hosts.some((itemHost) => itemHost.id === host.id),
  )
  editingHost.value = host
  addHostGroupId.value = group?.id ?? null
  addHostGroupName.value = group?.name || 'Общая группа'
  addHostOpen.value = true
}

function closeHostModal(): void {
  addHostOpen.value = false
  editingHost.value = null
}

interface HostCreateResult {
  id: number
  host: HostRow | null
  groups: HostGroup[]
}

function handleHostCreated(result: HostCreateResult): void {
  addHostOpen.value = false
  editingHost.value = null
  const current = data.value
  if (current && result.groups?.length) {
    const nextGroups = groupsWithPreservedAvailability(result.groups)
    const groupWithHost = result.groups.find((group) =>
      group.hosts.some((host) => host.id === result.id),
    )
    if (groupWithHost) {
      collapsedGroupIds.value = collapsedGroupIds.value.filter((id) => id !== groupWithHost.id)
    }
    const nextTestIds = [...current.test_ids]
    if (
      result.host?.method === 'ip_sla' &&
      !nextTestIds.includes(result.id)
    ) {
      nextTestIds.push(result.id)
      nextTestIds.sort((left, right) => left - right)
    }
    data.value = {
      ...current,
      groups: nextGroups,
      hosts: nextGroups.flatMap((group) => group.hosts),
      test_ids: nextTestIds,
    }
  }
  toast.success(`Хост «${result.host?.name || 'Новый хост'}» добавлен.`)
  void loadHosts('refresh')
}

function handleHostUpdated(result: HostCreateResult): void {
  closeHostModal()
  expandedHostId.value = null
  const current = data.value
  if (current && result.groups?.length) {
    const nextGroups = groupsWithPreservedAvailability(result.groups)
    const nextTestIds = result.groups
      .flatMap((group) => group.hosts)
      .filter((host) => host.method === 'ip_sla')
      .map((host) => host.id)
      .sort((left, right) => left - right)
    data.value = {
      ...current,
      groups: nextGroups,
      hosts: nextGroups.flatMap((group) => group.hosts),
      test_ids: nextTestIds,
    }
  }
  toast.success(`Хост «${result.host?.name || 'Хост'}» сохранён.`)
  void loadHosts('refresh')
}

function handleGroupsSaved(savedGroups: HostGroup[]): void {
  groupsEditorOpen.value = false
  const current = data.value
  if (current) {
    const mergedGroups = groupsWithPreservedAvailability(savedGroups)
    data.value = {
      ...current,
      groups: mergedGroups,
      hosts: mergedGroups.flatMap((group) => group.hosts),
    }
  }
  const savedIds = new Set(savedGroups.map((group) => group.id))
  collapsedGroupIds.value = collapsedGroupIds.value.filter((id) => savedIds.has(id))
  if (expandedHostId.value !== null) {
    const expandedHost = savedGroups
      .flatMap((group) => group.hosts)
      .find((host) => host.id === expandedHostId.value)
    if (!expandedHost || expandedHost.status === 'disabled') {
      expandedHostId.value = null
    }
  }
  toast.success('Группы хостов сохранены.')
  void loadHosts('refresh')
}

function handleMobileChange(event: MediaQueryListEvent): void {
  isMobile.value = event.matches
}

function handleVisibilityChange(): void {
  if (document.visibilityState === 'visible' && mounted && !loading.value) {
    void loadHosts('poll')
  }
}

onMounted(() => {
  mounted = true
  mobileQuery = window.matchMedia('(max-width: 760px)')
  isMobile.value = mobileQuery.matches
  mobileQuery.addEventListener('change', handleMobileChange)
  void loadHosts('initial')
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onBeforeUnmount(() => {
  mounted = false
  requestSeq += 1
  controller?.abort()
  if (pollTimer !== undefined) window.clearTimeout(pollTimer)
  mobileQuery?.removeEventListener('change', handleMobileChange)
  mobileQuery = null
  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>

<template>
  <div class="hosts-page">
    <PageHeader
      title="Хосты"
      description="Доступность удалённых узлов по данным IP SLA и PING-проверок Eltex ESR-3250."
    >
      <template #actions>
        <button
          type="button"
          class="btn btn-secondary refresh-button"
          aria-label="Обновить данные о хостах"
          :disabled="loading"
          @click="refreshNow"
        >
          <span v-if="loading" class="spinner spinner-sm" aria-hidden="true"></span>
          <AppIcon v-else name="refresh" :size="17" />
          <span>{{ showRefreshing ? 'Обновляем…' : 'Обновить' }}</span>
        </button>
        <button
          v-if="auth.isAdmin && data"
          type="button"
          class="btn btn-secondary edit-hosts-button"
          @click="openGroupsEditor"
        >
          <AppIcon name="edit" :size="17" />
          Изменить
        </button>
      </template>
    </PageHeader>

    <section v-if="error && !data" class="hosts-empty is-error" role="alert">
      <span class="empty-icon" aria-hidden="true">
        <AppIcon name="alert-circle" :size="30" />
      </span>
      <h2>Не удалось загрузить данные о хостах</h2>
      <p>{{ error }}</p>
      <button type="button" class="btn btn-primary" :disabled="loading" @click="refreshNow">
        <AppIcon name="refresh" :size="17" />
        Повторить
      </button>
    </section>

    <div v-else-if="!data" class="hosts-skeleton" role="status" aria-label="Загружаем данные о хостах">
      <div class="skeleton-summary skeleton-shimmer"></div>
      <div class="skeleton-table skeleton-shimmer"></div>
    </div>

    <template v-else>
      <div v-if="error" class="hosts-inline-error" role="alert">
        <AppIcon name="alert-circle" :size="18" />
        <span>{{ error }}</span>
        <button type="button" class="inline-retry" :disabled="loading" @click="refreshNow">
          Повторить
        </button>
      </div>

      <section class="hosts-summary" :class="`is-${overview.tone}`" aria-live="polite">
        <div class="summary-main">
          <span class="summary-icon" aria-hidden="true">
            <AppIcon :name="overview.icon" :size="21" />
          </span>
          <div class="summary-copy">
            <p class="summary-title">{{ overview.title }}</p>
            <p class="summary-detail">{{ overview.detail }}</p>
          </div>
        </div>
        <div v-if="data.router_address" class="summary-controls">
          <span
            class="auto-refresh-note"
            :title="
              autoSyncEnabled
                ? `Данные IP SLA обновляются каждые ${data.collector.interval_seconds} с, список тестов - каждые ${formatInterval(data.scanner?.interval_seconds ?? 300)}`
                : `Данные IP SLA обновляются каждые ${data.collector.interval_seconds} с. Автосинхронизация списка отключена.`
            "
          >
            <span class="auto-refresh-dot" aria-hidden="true"></span>
            данные каждые {{ data.collector.interval_seconds }} с
            <template v-if="autoSyncEnabled">
              <span class="auto-refresh-sep" aria-hidden="true">·</span>
              список каждые {{ formatInterval(data.scanner?.interval_seconds ?? 300) }}
            </template>
            <template v-else>
              <span class="auto-refresh-sep" aria-hidden="true">·</span>
              список вручную
            </template>
          </span>
          <div class="availability-scale-picker" role="group" aria-labelledby="availability-scale-label">
            <span id="availability-scale-label" class="availability-scale-label">
              Масштаб индикации доступности:
            </span>
            <div class="availability-scale-buttons">
              <button
                v-for="option in HOST_AVAILABILITY_SCALE_OPTIONS"
                :key="option.value"
                type="button"
                class="availability-scale-button"
                :class="{ 'is-active': availabilityScale === option.value }"
                :aria-pressed="availabilityScale === option.value"
                :aria-label="`${option.label}: одна ячейка - ${option.tooltipLabel}`"
                :title="`Одна ячейка - ${option.tooltipLabel}`"
                :disabled="activeRequest === 'scale'"
                @click="selectAvailabilityScale(option.value)"
              >
                {{ option.label }}
              </button>
            </div>
          </div>
        </div>
      </section>

      <div v-if="scannerNotice" class="hosts-scanner-notice" role="status">
        <AppIcon name="alert-circle" :size="18" />
        <span>{{ scannerNotice.text }}</span>
      </div>

      <section v-if="!data.router_address" class="hosts-empty">
        <span class="empty-icon" aria-hidden="true">
          <AppIcon name="router" :size="30" />
        </span>
        <h2>Адрес роутера не задан</h2>
        <p>
          Укажите адрес Eltex ESR-3250 в настройках роутера — после этого сборщик начнёт
          проверять IP SLA, PING и показывать доступность хостов.
        </p>
        <div v-if="auth.isAdmin" class="hosts-empty-actions">
          <button type="button" class="btn btn-primary" @click="openAddHost()">
            <AppIcon name="plus" :size="17" />
            Добавить хост
          </button>
          <RouterLink :to="{ name: 'settings-router' }" class="btn btn-secondary">
            <AppIcon name="settings" :size="17" />
            Перейти в настройки
          </RouterLink>
        </div>
      </section>

      <section v-else-if="!hosts.length" class="hosts-empty">
        <span class="empty-icon" aria-hidden="true">
          <AppIcon :name="emptyState.icon" :size="30" />
        </span>
        <h2>{{ emptyState.title }}</h2>
        <p>{{ emptyState.detail }}</p>
        <div v-if="auth.isAdmin" class="hosts-empty-actions">
          <button type="button" class="btn btn-primary" @click="openAddHost()">
            <AppIcon name="plus" :size="17" />
            Добавить хост
          </button>
          <RouterLink
            v-if="emptyState.settings"
            :to="{ name: 'settings-router' }"
            class="btn btn-secondary"
          >
            <AppIcon name="settings" :size="17" />
            {{ emptyState.actionLabel }}
          </RouterLink>
        </div>
      </section>

      <HostGroupsEditorModal
        v-if="groupsEditorOpen && data"
        :groups="groups"
        @close="groupsEditorOpen = false"
        @saved="handleGroupsSaved"
      />
      <AddHostModal
        v-if="addHostOpen && data"
        :group-id="addHostGroupId"
        :group-name="addHostGroupName"
        :host="editingHost"
        @close="closeHostModal"
        @created="handleHostCreated"
        @updated="handleHostUpdated"
      />

      <div class="hosts-groups">
        <section
          v-for="group in groups"
          :key="group.id"
          class="hosts-card host-group-card"
          :class="{ 'is-collapsed': isGroupCollapsed(group.id) }"
          :data-group-id="group.id"
          :aria-labelledby="`host-group-title-${group.id}`"
        >
          <header class="hosts-card-header">
            <div class="hosts-heading">
              <span class="hosts-icon" aria-hidden="true">
                <AppIcon name="server" :size="21" />
              </span>
              <div>
                <h2 :id="`host-group-title-${group.id}`">{{ group.name || 'Общая группа' }}</h2>
                <p v-if="group.description">{{ group.description }}</p>
              </div>
            </div>
            <div class="hosts-card-tools">
              <p v-if="data.collector.last_success_at" class="hosts-meta">
                <span>обновлено {{ formatDayTime(data.collector.last_success_at) }}</span>
              </p>
              <button
                v-if="auth.isAdmin"
                type="button"
                class="add-host-button"
                :aria-label="`Добавить хост в группу ${group.name || 'Общая группа'}`"
                title="Добавить хост"
                @click="openAddHost(group)"
              >
                <AppIcon name="plus" :size="18" />
                <span>Добавить хост</span>
              </button>
              <button
                type="button"
                class="icon-button group-toggle-button"
                :aria-label="`${isGroupCollapsed(group.id) ? 'Развернуть' : 'Свернуть'} группу ${group.name || 'Общая группа'}`"
                :title="isGroupCollapsed(group.id) ? 'Развернуть группу' : 'Свернуть группу'"
                :aria-expanded="!isGroupCollapsed(group.id)"
                :aria-controls="`host-group-panel-${group.id}`"
                @click="toggleGroup(group)"
              >
                <AppIcon
                  :name="isGroupCollapsed(group.id) ? 'chevron-down' : 'chevron-up'"
                  :size="18"
                />
              </button>
            </div>
          </header>

          <div :id="`host-group-panel-${group.id}`">
            <div
              v-if="isGroupCollapsed(group.id)"
              class="host-group-collapsed"
              role="status"
              aria-live="polite"
            >
              <span class="collapsed-stat is-up">
                Доступны: <strong>{{ groupCounts(group).up }}</strong>
              </span>
              <span class="collapsed-stat is-down">
                Недоступны: <strong>{{ groupCounts(group).down }}</strong>
              </span>
              <span class="collapsed-stat is-unknown">
                Нет данных: <strong>{{ groupCounts(group).unknown }}</strong>
              </span>
              <span class="collapsed-stat is-disabled">
                Отключены: <strong>{{ groupCounts(group).disabled }}</strong>
              </span>
            </div>
            <template v-else>
              <p v-if="!group.hosts.length" class="host-group-empty">
                В этой группе пока нет хостов.
              </p>
              <template v-else>
                <div
                  class="hosts-table-wrap"
                  role="region"
                  :aria-label="`Таблица доступности хостов группы ${group.name || 'Общая группа'}, прокручивается по горизонтали`"
                  tabindex="0"
                >
                  <table class="hosts-table">
                    <caption class="sr-only">
                      Доступность хостов группы {{ group.name || 'Общая группа' }} по данным IP SLA
                      и PING-проверок роутера {{ data.router_address }}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Статус</th>
                        <th scope="col">IP</th>
                        <th scope="col">Источник</th>
                        <th scope="col" class="col-response">Ответ (мс)</th>
                        <th scope="col" class="col-availability">Доступность {{ availabilityWindowShortLabel }}</th>
                        <th scope="col" class="col-interval">Интервал</th>
                        <th scope="col" class="col-id">Тип</th>
                        <th scope="col" class="col-expand">
                          <span class="sr-only">График задержки ответов</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      <template v-for="host in group.hosts" :key="host.id">
                        <tr
                          class="host-row"
                          :class="{ 'is-expanded': expandedHostId === host.id }"
                          :data-host-id="host.id"
                          :data-host-status="host.status"
                        >
                          <td>
                            <div class="host-identity" :title="statusLabel(host.status)">
                              <span
                                v-if="host.status === 'disabled'"
                                class="host-status-icon is-disabled"
                                aria-hidden="true"
                              >
                                <AppIcon name="pause-circle" :size="18" />
                              </span>
                              <span
                                v-else
                                class="host-status-dot"
                                :class="`is-${host.status}`"
                                aria-hidden="true"
                              ></span>
                              <span class="host-name">{{ host.name }}</span>
                              <span class="sr-only">{{ statusLabel(host.status) }}</span>
                            </div>
                          </td>
                          <td class="host-ip">{{ host.ip || '—' }}</td>
                          <td>
                            <span v-if="host.source" class="source-pill">{{ host.source }}</span>
                            <span v-else class="host-empty-value">—</span>
                          </td>
                          <td class="host-response">{{ formatResponse(host.response_ms) }}</td>
                          <td class="host-availability-cell">
                            <HostAvailability24h
                              :buckets="host.availability_24h"
                              :scale="availabilityScale"
                            />
                          </td>
                          <td class="host-interval">{{ formatInterval(host.interval_seconds) }}</td>
                          <td class="host-id" :title="hostTypeHint(host)">
                            {{ hostTypeCode(host) }}
                          </td>
                          <td class="host-expand-cell">
                            <div class="host-row-actions">
                              <button
                                v-if="auth.isAdmin"
                                type="button"
                                class="expand-button edit-host-button"
                                :aria-label="`Редактировать хост ${host.name}`"
                                title="Редактировать хост"
                                @click.stop="openEditHost(host)"
                              >
                                <AppIcon name="edit" :size="16" />
                              </button>
                              <button
                                v-if="host.status !== 'disabled'"
                                type="button"
                                class="expand-button"
                                :aria-label="`${expandedHostId === host.id ? 'Скрыть' : 'Показать'} график задержки для ${host.name}`"
                                :title="expandedHostId === host.id ? 'Скрыть график' : 'Показать график задержки'"
                                :aria-expanded="expandedHostId === host.id"
                                :aria-controls="`host-latency-${host.id}`"
                                @click.stop="toggleHost(host.id)"
                              >
                                <AppIcon
                                  :name="expandedHostId === host.id ? 'chevron-up' : 'chevron-down'"
                                  :size="17"
                                />
                              </button>
                            </div>
                          </td>
                        </tr>
                        <tr
                          v-if="!isMobile && host.status !== 'disabled' && expandedHostId === host.id"
                          class="host-latency-row"
                        >
                          <td colspan="8">
                            <HostLatencyPanel
                              :key="`host-latency-${host.id}`"
                              :host-id="host.id"
                              :host-name="host.name"
                              :refresh-token="overviewVersion"
                            />
                          </td>
                        </tr>
                      </template>
                    </tbody>
                  </table>
                </div>

                <div class="hosts-mobile-list">
                  <template v-for="host in group.hosts" :key="host.id">
                    <article
                      class="host-card"
                      :class="{ 'is-expanded': expandedHostId === host.id }"
                      :data-host-id="host.id"
                      :data-host-status="host.status"
                    >
                      <header class="host-card-header">
                        <div class="host-identity">
                          <span
                            v-if="host.status === 'disabled'"
                            class="host-status-icon is-disabled"
                            aria-hidden="true"
                          >
                            <AppIcon name="pause-circle" :size="18" />
                          </span>
                          <span
                            v-else
                            class="host-status-dot"
                            :class="`is-${host.status}`"
                            aria-hidden="true"
                          ></span>
                          <h3>{{ host.name }}</h3>
                          <span class="sr-only">{{ statusLabel(host.status) }}</span>
                        </div>
                        <div class="host-card-tools">
                          <span class="host-card-id" :title="hostTypeHint(host)">
                            {{ hostTypeCode(host) }}
                          </span>
                          <button
                            v-if="auth.isAdmin"
                            type="button"
                            class="expand-button edit-host-button"
                            :aria-label="`Редактировать хост ${host.name}`"
                            title="Редактировать хост"
                            @click.stop="openEditHost(host)"
                          >
                            <AppIcon name="edit" :size="16" />
                          </button>
                          <button
                            v-if="host.status !== 'disabled'"
                            type="button"
                            class="expand-button"
                            :aria-label="`${expandedHostId === host.id ? 'Скрыть' : 'Показать'} график задержки для ${host.name}`"
                            :title="expandedHostId === host.id ? 'Скрыть график' : 'Показать график задержки'"
                            :aria-expanded="expandedHostId === host.id"
                            :aria-controls="`host-latency-${host.id}`"
                            @click.stop="toggleHost(host.id)"
                          >
                            <AppIcon
                              :name="expandedHostId === host.id ? 'chevron-up' : 'chevron-down'"
                              :size="17"
                            />
                          </button>
                        </div>
                      </header>

                      <dl class="host-facts">
                        <div>
                          <dt>Статус</dt>
                          <dd :class="`status-text is-${host.status}`">{{ statusLabel(host.status) }}</dd>
                        </div>
                        <div>
                          <dt>IP</dt>
                          <dd class="host-ip">{{ host.ip || '—' }}</dd>
                        </div>
                        <div>
                          <dt>Источник</dt>
                          <dd>
                            <span v-if="host.source" class="source-pill">{{ host.source }}</span>
                            <span v-else class="host-empty-value">—</span>
                          </dd>
                        </div>
                        <div>
                          <dt>Ответ</dt>
                          <dd class="host-response">
                            {{ formatResponse(host.response_ms) }}
                            <span v-if="host.response_ms !== null" class="response-unit">мс</span>
                          </dd>
                        </div>
                        <div>
                          <dt>Интервал</dt>
                          <dd>{{ formatInterval(host.interval_seconds) }}</dd>
                        </div>
                      </dl>

                      <div class="host-card-availability">
                        <div class="host-card-availability-head">
                          <span>Доступность {{ availabilityWindowShortLabel }}</span>
                          <span>последние {{ availabilityScaleOption.windowLabel }}</span>
                        </div>
                        <HostAvailability24h
                          :buckets="host.availability_24h"
                          :scale="availabilityScale"
                        />
                      </div>
                    </article>

                    <HostLatencyPanel
                      v-if="isMobile && host.status !== 'disabled' && expandedHostId === host.id"
                      :key="`host-latency-${host.id}`"
                      :host-id="host.id"
                      :host-name="host.name"
                      :refresh-token="overviewVersion"
                    />
                  </template>
                </div>
              </template>
            </template>
          </div>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.hosts-page {
  min-width: 0;
}

.refresh-button {
  min-width: 122px;
}

.hosts-summary {
  --overview-color: var(--accent-text);
  --overview-soft: var(--accent-soft);
  --overview-border: var(--accent-border);

  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 16px 24px;
  padding: 18px 22px;
  border: 1px solid var(--overview-border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.hosts-summary.is-ok {
  --overview-color: var(--success);
  --overview-soft: var(--success-soft);
  --overview-border: var(--success-border);
}

.hosts-summary.is-warning {
  --overview-color: var(--warning);
  --overview-soft: var(--warning-soft);
  --overview-border: var(--warning-border);
}

.hosts-summary.is-error {
  --overview-color: var(--danger);
  --overview-soft: var(--danger-soft);
  --overview-border: var(--danger-border);
}

.summary-main {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  min-width: 0;
  flex: 1 1 330px;
}

.summary-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  flex: none;
  border: 1px solid var(--overview-border);
  border-radius: 12px;
  background: var(--overview-soft);
  color: var(--overview-color);
}

.summary-copy {
  min-width: 0;
  padding-top: 1px;
}

.summary-title {
  color: var(--text);
  font-size: 13.5px;
  font-weight: 700;
  letter-spacing: -0.005em;
  line-height: 1.4;
}

.summary-detail {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.5;
}

.summary-controls {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 6px;
}

.summary-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 4px 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.auto-refresh-note {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.4;
  white-space: nowrap;
}

.auto-refresh-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--success);
  box-shadow: 0 0 0 3px var(--success-soft);
}

.auto-refresh-sep {
  color: var(--text-3);
  opacity: 0.65;
}

.availability-scale-picker {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
}

.availability-scale-label {
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.4;
  white-space: nowrap;
}

.availability-scale-buttons {
  display: inline-flex;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--surface-2);
}

.availability-scale-button {
  min-width: 32px;
  min-height: 26px;
  padding: 2px 7px;
  border: 0;
  border-left: 1px solid var(--border);
  background: transparent;
  color: var(--text-2);
  font: inherit;
  font-size: 11.5px;
  font-weight: 700;
  line-height: 1;
  cursor: pointer;
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.availability-scale-button:first-child {
  border-left: 0;
}

.availability-scale-button:hover:not(:disabled):not(.is-active) {
  background: var(--surface-hover);
  color: var(--text);
}

.availability-scale-button.is-active {
  background: var(--accent);
  color: #fff;
}

.availability-scale-button:focus-visible {
  position: relative;
  z-index: 1;
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.availability-scale-button:disabled {
  cursor: default;
  opacity: 0.7;
}

.hosts-card {
  position: relative;
  margin-top: 20px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background:
    radial-gradient(520px 240px at 100% 0%, rgb(var(--accent-rgb) / 0.055), transparent 72%),
    var(--surface);
  box-shadow: var(--shadow-sm);
}

.hosts-card::before {
  position: absolute;
  top: 0;
  left: 22px;
  width: 52px;
  height: 3px;
  border-radius: 0 0 4px 4px;
  background: var(--accent);
  content: '';
  opacity: 0.85;
}

.hosts-card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 20px;
  padding: 22px 22px 19px;
}

.hosts-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.hosts-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  flex: none;
  border: 1px solid var(--accent-border);
  border-radius: 13px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.hosts-heading h2 {
  color: var(--text);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.35;
}

.hosts-heading p {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.5;
}

.hosts-meta {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding-top: 4px;
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.45;
}

.hosts-meta-dot {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: var(--text-3);
}

.hosts-table-wrap {
  overflow-x: auto;
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  background: var(--surface);
  scrollbar-color: var(--border-strong) transparent;
  scrollbar-width: thin;
}

.hosts-table-wrap:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.hosts-table {
  width: 100%;
  min-width: 1094px;
  border-collapse: collapse;
  table-layout: fixed;
}

.hosts-table th {
  padding: 10px 8px;
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.08em;
  line-height: 1.4;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}

.hosts-table th:first-child,
.hosts-table td:first-child {
  width: 210px;
  max-width: 210px;
  padding-left: 22px;
  padding-right: 8px;
  white-space: normal;
  overflow-wrap: anywhere;
  word-break: normal;
}

.hosts-table th:nth-child(2) {
  width: 116px;
}

.hosts-table th:nth-child(3) {
  width: 140px;
}

.hosts-table th:nth-child(4) {
  width: 84px;
}

.hosts-table th:nth-child(5) {
  width: 310px;
}

.hosts-table th:nth-child(5),
.hosts-table td:nth-child(5) {
  padding-right: 18px;
  padding-left: 18px;
}

.hosts-table th:nth-child(6) {
  width: 80px;
}

.hosts-table th:nth-child(7) {
  width: 68px;
}

.hosts-table th:nth-child(8) {
  width: 86px;
}

.hosts-table th:last-child,
.hosts-table td:last-child {
  padding-right: 8px;
  padding-left: 4px;
}

.hosts-table td {
  padding: 15px 8px;
  border-top: 1px solid var(--border);
  color: var(--text-2);
  font-size: 13px;
  line-height: 1.45;
  vertical-align: middle;
  white-space: nowrap;
}

.hosts-table tbody tr {
  transition: background-color var(--dur) var(--ease);
}

.hosts-table tbody tr:hover {
  background: var(--surface-hover);
}

.hosts-table tbody tr.host-row.is-expanded,
.hosts-table tbody tr.host-row.is-expanded:hover {
  background: rgb(var(--accent-rgb) / 0.06);
}

.host-identity {
  display: inline-flex;
  align-items: flex-start;
  gap: 9px;
  max-width: 100%;
  min-width: 0;
}

.host-status-dot {
  width: 13px;
  height: 13px;
  flex: none;
  border-radius: 50%;
  background: var(--text-3);
  box-shadow: 0 0 0 3px var(--surface-hover);
}

.host-status-dot.is-up {
  background: var(--success);
  box-shadow: 0 0 0 3px var(--success-soft);
}

.host-status-dot.is-down {
  background: var(--danger);
  box-shadow: 0 0 0 3px var(--danger-soft);
}

.host-status-dot.is-unknown {
  background: var(--text-3);
}

.host-status-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  flex: none;
  color: var(--text-3);
}

.host-status-icon.is-disabled {
  color: var(--text-3);
}

.host-name {
  color: var(--text);
  font-size: 14px;
  font-weight: 700;
  letter-spacing: -0.01em;
  min-width: 0;
  overflow-wrap: anywhere;
  word-break: normal;
}

.host-ip {
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
}

.source-pill {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  min-height: 24px;
  padding: 2px 9px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
  line-height: 1.35;
  white-space: normal;
  overflow-wrap: anywhere;
}

.host-empty-value {
  color: var(--text-3);
}

.host-response {
  color: var(--text);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}

.host-availability-cell {
  width: 310px;
  min-width: 310px;
  max-width: 310px;
}

.host-id {
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
  font-size: 12px;
}

.hosts-table .col-expand,
.hosts-table .host-expand-cell {
  width: 86px;
  padding-left: 4px;
  padding-right: 8px;
  text-align: right;
}

.host-row-actions {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}

.expand-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: var(--surface);
  color: var(--text-2);
  cursor: pointer;
  transition: color var(--dur) var(--ease), border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease);
}

.expand-button:hover {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.expand-button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.host-row.is-expanded .expand-button {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.hosts-table tbody tr.host-latency-row {
  background: var(--surface);
}

.hosts-table tbody tr.host-latency-row:hover {
  background: var(--surface);
}

.hosts-table tbody tr.host-latency-row td {
  padding: 8px;
  border-top: 0;
  background: transparent;
  white-space: normal;
  vertical-align: top;
}

.hosts-legend {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 18px;
  padding: 13px 22px;
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.45;
}

.legend-items {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px 16px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}

.legend-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text-3);
}

.legend-dot.is-up {
  background: var(--success);
}

.legend-dot.is-down {
  background: var(--danger);
}

.legend-dot.is-unknown {
  background: var(--border-strong);
}

.hosts-mobile-list {
  display: none;
}

.hosts-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  max-width: 560px;
  margin: 22px auto 0;
  padding: clamp(32px, 5vw, 56px) clamp(20px, 4vw, 46px);
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background:
    radial-gradient(420px 250px at 50% 0%, rgb(var(--accent-rgb) / 0.075), transparent 72%),
    var(--surface);
  box-shadow: var(--shadow-sm);
  text-align: center;
}

.hosts-empty.is-error {
  margin-top: 0;
}

.empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  border: 1px solid var(--accent-border);
  border-radius: 19px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.hosts-empty.is-error .empty-icon {
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger-text);
}

.hosts-empty h2 {
  margin-top: 18px;
  color: var(--text);
  font-size: clamp(19px, 2.2vw, 24px);
  font-weight: 700;
  letter-spacing: -0.025em;
  line-height: 1.25;
}

.hosts-empty p {
  max-width: 450px;
  margin-top: 9px;
  color: var(--text-2);
  font-size: 13.5px;
  line-height: 1.65;
}

.hosts-empty .btn {
  margin-top: 22px;
}

.hosts-inline-error {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 16px;
  padding: 11px 14px;
  border: 1px solid var(--danger-border);
  border-radius: var(--radius-md);
  background: var(--danger-soft);
  color: var(--danger-text);
  font-size: 12.5px;
  line-height: 1.5;
}

.hosts-inline-error span {
  min-width: 0;
  flex: 1;
}

.hosts-scanner-notice {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 14px;
  padding: 11px 14px;
  border: 1px solid var(--warning-border);
  border-radius: var(--radius-md);
  background: var(--warning-soft);
  color: rgb(var(--warning-rgb));
  font-size: 12.5px;
  line-height: 1.5;
}

.hosts-scanner-notice :deep(svg) {
  flex: none;
  margin-top: 1px;
}

.hosts-scanner-notice span {
  min-width: 0;
  flex: 1;
}

.inline-retry {
  flex: none;
  padding: 3px 7px;
  border-radius: 6px;
  color: inherit;
  font-weight: 700;
  text-decoration: underline;
  text-underline-offset: 2px;
}

.hosts-skeleton .skeleton-summary {
  height: 78px;
  border-radius: var(--radius-lg);
}

.skeleton-table {
  height: 232px;
  margin-top: 20px;
  border-radius: var(--radius-xl);
}

.skeleton-shimmer {
  border: 1px solid var(--border);
  background: linear-gradient(
    100deg,
    var(--surface-2) 25%,
    var(--surface-hover) 45%,
    var(--surface-2) 65%
  );
  background-size: 400% 100%;
  animation: hosts-shimmer 1.5s ease infinite;
}

@keyframes hosts-shimmer {
  from {
    background-position: 100% 0;
  }
  to {
    background-position: 0% 0;
  }
}

.hosts-groups {
  display: flex;
  flex-direction: column;
  gap: 20px;
  margin-top: 20px;
}

.hosts-groups .hosts-card {
  margin-top: 0;
}

.hosts-card-tools {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 10px 12px;
  margin-left: auto;
}

.hosts-card-tools .hosts-meta {
  padding-top: 0;
}

.add-host-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
  line-height: 1;
  white-space: nowrap;
  transition:
    background-color var(--dur) var(--ease),
    border-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.add-host-button:hover {
  border-color: var(--border-strong);
  background: var(--surface-hover);
  color: var(--text);
}

.add-host-button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.add-host-button > span {
  transform: translateY(-1px);
}

.group-toggle-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  color: var(--text-2);
  transition:
    background-color var(--dur) var(--ease),
    border-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.group-toggle-button:hover {
  border-color: var(--border-strong);
  background: var(--surface-hover);
  color: var(--text);
}

.group-toggle-button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.host-group-collapsed {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 0 22px 20px;
}

.collapsed-stat {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 11.5px;
  line-height: 1.35;
}

.collapsed-stat strong {
  color: var(--text);
  font-size: 12px;
}

.collapsed-stat.is-up strong {
  color: var(--success-text);
}

.collapsed-stat.is-down strong {
  color: var(--danger-text);
}

.collapsed-stat.is-disabled strong {
  color: var(--text-2);
}

.host-group-empty {
  padding: 18px 22px 22px;
  border-top: 1px solid var(--border);
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.5;
}

.edit-hosts-button {
  min-width: 108px;
}

@media (max-width: 760px) {
  .hosts-summary {
    align-items: flex-start;
    padding: 15px 16px;
  }

  .summary-controls {
    align-items: flex-start;
    width: 100%;
    justify-content: flex-start;
  }

  .availability-scale-picker {
    justify-content: flex-start;
  }

  .hosts-card {
    margin-top: 16px;
    border-radius: var(--radius-lg);
  }

  .hosts-groups {
    gap: 16px;
    margin-top: 16px;
  }

  .hosts-groups .hosts-card {
    margin-top: 0;
  }

  .hosts-card-tools {
    justify-content: space-between;
    width: 100%;
    margin-left: 0;
  }

  .host-group-collapsed {
    padding: 0 16px 16px;
  }

  .host-group-empty {
    padding: 16px 16px 18px;
  }

  .hosts-card::before {
    left: 16px;
  }

  .hosts-card-header {
    padding: 19px 16px 16px;
  }

  .hosts-meta {
    padding-top: 0;
  }

  .hosts-table-wrap,
  .hosts-legend {
    display: none;
  }

  .hosts-mobile-list {
    display: grid;
    gap: 12px;
    padding: 0 12px 12px;
  }

  .host-card {
    padding: 16px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-2);
    transition: border-color var(--dur) var(--ease), background-color var(--dur) var(--ease);
  }

  .host-card.is-expanded {
    border-color: var(--accent-border);
    background: var(--surface);
  }

  .host-card-tools {
    display: inline-flex;
    align-items: center;
    flex: none;
    gap: 10px;
  }

  .host-card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }

  .host-card-header h3 {
    color: var(--text);
    font-size: 15px;
    font-weight: 700;
    letter-spacing: -0.015em;
    line-height: 1.35;
  }

  .host-card-id {
    flex: none;
    color: var(--text-3);
    font-size: 11.5px;
    font-variant-numeric: tabular-nums;
  }

  .host-facts {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 13px 16px;
    margin-top: 16px;
    padding-top: 15px;
    border-top: 1px solid var(--border);
  }

  .host-facts dt {
    margin-bottom: 3px;
    color: var(--text-3);
    font-size: 10.5px;
    font-weight: 600;
    letter-spacing: 0.06em;
    line-height: 1.4;
    text-transform: uppercase;
  }

  .host-facts dd {
    margin: 0;
    font-size: 13px;
    line-height: 1.45;
  }

  .host-facts .host-ip {
    font-size: 12px;
  }

  .status-text.is-up {
    color: var(--success-text);
  }

  .status-text.is-down {
    color: var(--danger-text);
  }

  .status-text.is-unknown {
    color: var(--text-2);
  }

  .status-text.is-disabled {
    color: var(--text-2);
  }

  .response-unit {
    margin-left: 2px;
    color: var(--text-3);
    font-size: 11.5px;
    font-weight: 500;
  }

  .host-card-availability {
    margin-top: 15px;
    padding-top: 13px;
    border-top: 1px solid var(--border);
  }

  .host-card-availability-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 8px;
    color: var(--text-2);
    font-size: 11.5px;
    font-weight: 600;
    line-height: 1.4;
  }

  .host-card-availability-head span:last-child {
    color: var(--text-3);
    font-weight: 400;
  }

  .hosts-empty {
    margin-top: 16px;
    border-radius: var(--radius-lg);
  }

  .hosts-inline-error {
    align-items: flex-start;
    flex-wrap: wrap;
  }
}

@media (max-width: 420px) {
  .hosts-card-header {
    align-items: flex-start;
  }

  .hosts-heading {
    align-items: flex-start;
  }
}

@media (prefers-reduced-motion: reduce) {
  .skeleton-shimmer {
    animation: none;
  }
}
</style>
