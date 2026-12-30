<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { apiRequest, errorMessage } from '../api/http'
import AppIcon from '../components/AppIcon.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'
import type {
  RoutesOverview,
  RoutesScannerInfo,
  StaticRouteRow,
} from '../types'
import { formatDayTime } from '../utils/metrics'
import { useErrorToasts } from '../utils/useErrorToasts'

type LoadingKind = 'initial' | 'refresh' | 'poll' | 'sync'
type Tone = 'ok' | 'warning' | 'error' | 'neutral'
type RouteSortKey =
  | 'destination'
  | 'code'
  | 'protocol'
  | 'gateway'
  | 'interface'
  | 'admin'
  | 'metrics'
  | 'updated'
  | 'fib'
type SortDirection = 'asc' | 'desc'

const POLL_INTERVAL_MS = 30_000

const auth = useAuthStore()
const toast = useToastStore()
const errorToasts = useErrorToasts()

const data = ref<RoutesOverview | null>(null)
const error = ref('')
const activeRequest = ref<LoadingKind | null>(null)

let mounted = false
let pollTimer: number | undefined
let requestSeq = 0
let controller: AbortController | null = null

const loading = computed(() => activeRequest.value !== null)
const syncing = computed(() => activeRequest.value === 'sync')
const showRefreshing = computed(
  () => activeRequest.value === 'refresh' || activeRequest.value === 'poll',
)
const routes = computed(() => data.value?.routes ?? [])
const hasAutoSync = computed(() => data.value?.scanner?.auto_sync_enabled ?? false)

const sortKey = ref<RouteSortKey | null>(null)
const sortDirection = ref<SortDirection>('asc')

const columns: ReadonlyArray<{ key: RouteSortKey; label: string }> = [
  { key: 'destination', label: 'Маршрут' },
  { key: 'code', label: 'Код' },
  { key: 'protocol', label: 'Протокол' },
  { key: 'gateway', label: 'Шлюз' },
  { key: 'interface', label: 'Интерфейс' },
  { key: 'admin', label: 'AD' },
  { key: 'metrics', label: 'Метрика' },
  { key: 'updated', label: 'Обновлён' },
  { key: 'fib', label: 'FIB' },
]

const codeDescriptions: Record<string, string> = {
  C: 'Connected — непосредственно подключённая сеть',
  S: 'Static — статический маршрут',
  R: 'RIP derived — маршрут из RIP',
  O: 'OSPF derived — маршрут OSPF',
  'O IA': 'OSPF inter area — межобластной маршрут OSPF',
  'O E1': 'OSPF external type 1 — внешний маршрут OSPF',
  'O E2': 'OSPF external type 2 — внешний маршрут OSPF',
  B: 'BGP derived — маршрут из BGP',
  D: 'DHCP derived — маршрут из DHCP',
  K: 'Kernel route — маршрут ядра',
  V: 'VRRP route — маршрут VRRP',
  i: 'IS-IS — маршрут IS-IS',
  L1: 'IS-IS level-1',
  L2: 'IS-IS level-2',
  ia: 'IS-IS inter area',
  H: 'NHRP — маршрут NHRP',
}

function routeCode(route: StaticRouteRow): string {
  return route.route_code || '—'
}

function codeDescription(route: StaticRouteRow): string {
  return codeDescriptions[route.route_code] ?? 'Код маршрута из show ip route all'
}

function protocolLabel(route: StaticRouteRow): string {
  return route.protocol || '—'
}

function metricsLabel(route: StaticRouteRow): string {
  return route.metrics?.length ? route.metrics.join(' / ') : '—'
}

function sourceDetails(route: StaticRouteRow): string {
  const parts: string[] = []
  if (route.origin_from) parts.push(`from ${route.origin_from}`)
  if (route.origin_peer) parts.push(`(${route.origin_peer})`)
  return parts.join(' ')
}

function updatedLabel(route: StaticRouteRow): string {
  return route.origin_updated || '—'
}

function destinationParts(value: string): [number, bigint, number] {
  const slash = value.lastIndexOf('/')
  if (slash < 0) return [99, 0n, 0]
  const address = value.slice(0, slash)
  const prefix = Number(value.slice(slash + 1))
  if (address.includes(':')) {
    let number = 0n
    for (const part of address.split(':')) {
      number = (number << 16n) + BigInt(parseInt(part || '0', 16) || 0)
    }
    return [6, number, prefix]
  }
  const octets = address.split('.').map((part) => Number(part))
  if (octets.length !== 4 || octets.some((part) => !Number.isInteger(part))) return [99, 0n, 0]
  const number = octets.reduce((total, octet) => (total << 8n) + BigInt(octet || 0), 0n)
  return [4, number, prefix]
}

function textCompare(a: string, b: string): number {
  return a.localeCompare(b, 'ru', { numeric: true, sensitivity: 'base' })
}

function optionalNumberCompare(a: number | null, b: number | null): number {
  if (a === null && b === null) return 0
  if (a === null) return 1
  if (b === null) return -1
  return a - b
}

function compareRoutes(a: StaticRouteRow, b: StaticRouteRow, key: RouteSortKey): number {
  switch (key) {
    case 'destination': {
      const left = destinationParts(a.destination)
      const right = destinationParts(b.destination)
      if (left[0] !== right[0]) return left[0] - right[0]
      if (left[1] !== right[1]) return left[1] < right[1] ? -1 : 1
      return left[2] - right[2]
    }
    case 'code':
      return textCompare(codeDescription(a), codeDescription(b)) || textCompare(routeCode(a), routeCode(b))
    case 'protocol':
      return textCompare(protocolLabel(a), protocolLabel(b))
    case 'gateway':
      return textCompare(a.gateway || '', b.gateway || '')
    case 'interface':
      return textCompare(a.interface || '', b.interface || '')
    case 'admin':
      return optionalNumberCompare(a.admin_distance, b.admin_distance)
    case 'metrics': {
      const first = a.metrics?.[0] ?? null
      const second = b.metrics?.[0] ?? null
      return optionalNumberCompare(first, second) || optionalNumberCompare(a.admin_distance, b.admin_distance)
    }
    case 'updated':
      return textCompare(updatedLabel(a), updatedLabel(b))
    case 'fib':
      return Number(a.fib) - Number(b.fib)
  }
}

const sortedRoutes = computed<StaticRouteRow[]>(() => {
  const key = sortKey.value
  if (!key) return routes.value
  const factor = sortDirection.value === 'asc' ? 1 : -1
  return [...routes.value].sort((a, b) => compareRoutes(a, b, key) * factor)
})

function ariaSort(key: RouteSortKey): 'ascending' | 'descending' | 'none' {
  if (sortKey.value !== key) return 'none'
  return sortDirection.value === 'asc' ? 'ascending' : 'descending'
}

function toggleSort(key: RouteSortKey): void {
  if (sortKey.value === key) {
    sortDirection.value = sortDirection.value === 'asc' ? 'desc' : 'asc'
    return
  }
  sortKey.value = key
  sortDirection.value = 'asc'
}

function sortIndicator(key: RouteSortKey): string {
  if (sortKey.value !== key) return ''
  return sortDirection.value === 'asc' ? '↑' : '↓'
}

function formatInterval(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '—'
  if (seconds % 60 === 0) return `${seconds / 60} мин`
  return `${seconds} сек`
}

const reasonMessages: Record<string, string> = {
  router_not_configured: 'Адрес роутера не указан.',
  ssh_not_configured: 'В настройках не заданы логин или пароль административной учётной записи.',
  authentication_failed: 'SSH-сервер отклонил логин или пароль административной учётной записи.',
  timeout: 'Роутер не ответил вовремя.',
  unreachable: 'Роутер недоступен по сети.',
  router_error: 'Роутер вернул ошибку при чтении конфигурации.',
  ssh_unreachable: 'SSH-соединение с роутером недоступно.',
  ssh_error: 'Не удалось прочитать конфигурацию роутера по SSH.',
}

function reasonMessage(reason: string | null): string {
  return (
    (reason && reasonMessages[reason]) ||
    'Проверьте доступность роутера и параметры административной учётной записи.'
  )
}

const overview = computed<{ tone: Tone; icon: string; title: string; detail: string }>(() => {
  const current = data.value
  if (!current) {
    return { tone: 'neutral', icon: 'route', title: 'Маршруты', detail: 'Загружаем данные…' }
  }
  if (!current.router_address) {
    return {
      tone: 'neutral',
      icon: 'router',
      title: 'Адрес роутера не задан',
      detail: 'Укажите адрес ESR-3250 в настройках роутера, чтобы читать таблицу маршрутов.',
    }
  }

  const scanner = current.scanner
  if (scanner.reason === 'ssh_not_configured' || scanner.status === 'not_configured') {
    return {
      tone: 'warning',
      icon: 'shield',
      title: 'SSH-доступ не настроен',
      detail:
        'Укажите логин и пароль административной учётной записи роутера в настройках. Маршруты считываются по SSH.',
    }
  }
  if (scanner.status === 'error' || scanner.reason) {
    const since = scanner.last_success_at
      ? ` Показаны данные от ${formatDayTime(scanner.last_success_at)}.`
      : ''
    return {
      tone: 'error',
      icon: 'alert-circle',
      title: 'Не удалось получить маршруты',
      detail: `${reasonMessage(scanner.reason)}${since}`,
    }
  }
  if (scanner.stale) {
    const lastSync = scanner.last_success_at ? formatDayTime(scanner.last_success_at) : '—'
    return {
      tone: 'warning',
      icon: 'alert-triangle',
      title: 'Данные о маршрутах устарели',
      detail: `Последняя успешная синхронизация: ${lastSync}. Автосинхронизация выполняется каждые ${formatInterval(scanner.interval_seconds)}.`,
    }
  }
  if (scanner.status === 'ok') {
    const successAt = scanner.last_success_at ? formatDayTime(scanner.last_success_at) : '—'
    const syncText = scanner.auto_sync_enabled
      ? `автосинхронизация каждые ${formatInterval(scanner.interval_seconds)}`
      : 'автосинхронизация отключена'
    return {
      tone: 'ok',
      icon: 'route',
      title: current.total ? 'Маршруты актуальны' : 'Конфигурация прочитана',
      detail: `Последняя синхронизация: ${successAt} · ${syncText}.`,
    }
  }
  return {
    tone: 'neutral',
    icon: 'activity',
    title: 'Маршруты ещё не загружены',
    detail: scanner.auto_sync_enabled
      ? 'Данные появятся после ближайшей автоматической синхронизации таблицы маршрутов роутера.'
      : 'Автосинхронизация отключена. Запустите синхронизацию вручную.',
  }
})

const emptyState = computed<{
  tone: Tone
  icon: string
  title: string
  detail: string
  action: 'settings' | 'sync' | 'refresh' | ''
  actionLabel: string
}>(() => {
  const current = data.value
  if (!current) {
    return { tone: 'neutral', icon: 'route', title: '', detail: '', action: '', actionLabel: '' }
  }
  if (!current.router_address) {
    return {
      tone: 'neutral',
      icon: 'router',
      title: 'Адрес роутера не задан',
      detail:
        'Укажите адрес Eltex ESR-3250 в настройках роутера. После этого «Табло» сможет прочитать таблицу маршрутов по SSH.',
      action: auth.isAdmin ? 'settings' : '',
      actionLabel: 'Перейти в настройки',
    }
  }
  const scanner = current.scanner
  if (scanner.reason === 'ssh_not_configured' || scanner.status === 'not_configured') {
    return {
      tone: 'warning',
      icon: 'shield',
      title: 'SSH-доступ не настроен',
      detail:
        'Укажите административную учётную запись роутера в настройках — без неё синхронизация маршрутов недоступна.',
      action: auth.isAdmin ? 'settings' : '',
      actionLabel: 'Настроить SSH-доступ',
    }
  }
  if (scanner.status === 'error' || scanner.reason) {
    return {
      tone: 'error',
      icon: 'alert-circle',
      title: 'Не удалось получить маршруты',
      detail: reasonMessage(scanner.reason),
      action: 'sync',
      actionLabel: auth.isAdmin ? 'Синхронизировать' : 'Обновить',
    }
  }
  if (scanner.status === 'ok') {
    return {
      tone: 'neutral',
      icon: 'route',
      title: 'Маршрутов нет',
      detail:
        'В текущей таблице маршрутизации роутера не найдено активных маршрутов IPv4 или IPv6.',
      action: '',
      actionLabel: '',
    }
  }
  return {
    tone: 'neutral',
    icon: 'route',
    title: 'Маршруты ещё не загружены',
    detail: scanner.auto_sync_enabled
      ? 'Данные появятся после ближайшей автоматической синхронизации с роутером.'
      : 'Автосинхронизация отключена. Запустите синхронизацию, чтобы прочитать маршруты с роутера.',
    action: 'sync',
    actionLabel: auth.isAdmin ? 'Синхронизировать' : 'Обновить',
  }
})

const scannerNotice = computed(() => {
  const scanner = data.value?.scanner
  if (!scanner || !data.value?.router_address) return null
  if (scanner.reason === 'ssh_not_configured' || scanner.status === 'not_configured') return null
  if (scanner.status === 'error' || scanner.reason) {
    const since = scanner.last_success_at
      ? ` Показаны данные от ${formatDayTime(scanner.last_success_at)}.`
      : ''
    return `Не удалось обновить маршруты: ${reasonMessage(scanner.reason)}${since}`
  }
  if (scanner.stale) {
    const lastSync = scanner.last_success_at ? formatDayTime(scanner.last_success_at) : '—'
    return `Данные о маршрутах давно не обновлялись. Последняя синхронизация: ${lastSync}.`
  }
  return null
})

let lastScannerNotice = ''
watch(scannerNotice, (notice) => {
  if (!notice) {
    lastScannerNotice = ''
    errorToasts.resolve('routes-scanner')
    return
  }
  if (notice === lastScannerNotice) return
  lastScannerNotice = notice
  const scanner = data.value?.scanner
  if (scanner?.status === 'error' || scanner?.reason) {
    errorToasts.notify('routes-scanner', notice)
  } else {
    errorToasts.resolve('routes-scanner')
    toast.warning(notice)
  }
})

function handleVisibilityChange(): void {
  if (document.visibilityState === 'visible' && mounted && !loading.value) {
    void loadRoutes('poll')
  }
}

function schedulePoll(): void {
  if (pollTimer !== undefined) window.clearTimeout(pollTimer)
  if (!mounted) return
  pollTimer = window.setTimeout(() => {
    pollTimer = undefined
    if (!mounted) return
    if (document.visibilityState !== 'visible') {
      schedulePoll()
      return
    }
    if (loading.value) {
      schedulePoll()
      return
    }
    void loadRoutes('poll')
  }, POLL_INTERVAL_MS)
}

async function loadRoutes(kind: Exclude<LoadingKind, 'sync'>): Promise<void> {
  const seq = ++requestSeq
  controller?.abort()
  const nextController = new AbortController()
  controller = nextController
  activeRequest.value = kind
  if (kind !== 'poll') error.value = ''

  try {
    const payload = await apiRequest<RoutesOverview>('/routes/overview/', {
      signal: nextController.signal,
    })
    if (!mounted || seq !== requestSeq) return
    data.value = payload
    error.value = ''
    errorToasts.resolve('routes-overview')
  } catch (caught) {
    if (!mounted || seq !== requestSeq || nextController.signal.aborted) return
    const message = errorMessage(
      caught,
      'Не удалось загрузить маршруты. Проверьте соединение и попробуйте ещё раз.',
    )
    error.value = message
    errorToasts.notify('routes-overview', message)
  } finally {
    if (mounted && seq === requestSeq) {
      activeRequest.value = null
      controller = null
      schedulePoll()
    }
  }
}

function refreshNow(): void {
  if (loading.value) return
  void loadRoutes(data.value ? 'refresh' : 'initial')
}

function reportSyncResult(payload: RoutesOverview): void {
  const scanner: RoutesScannerInfo = payload.scanner
  if (scanner.status === 'ok') {
    if (payload.total > 0) {
      toast.success(`Маршруты синхронизированы. Найдено маршрутов: ${payload.total}.`)
    } else {
      toast.info('Синхронизация завершена. Маршрутов на роутере нет.')
    }
    return
  }
  if (scanner.reason === 'ssh_not_configured' || scanner.status === 'not_configured') {
    toast.warning('SSH-доступ не настроен. Укажите административную учётную запись роутера.')
    return
  }
  if (scanner.status === 'error' || scanner.reason) {
    toast.error(`Не удалось синхронизировать маршруты: ${reasonMessage(scanner.reason)}`)
    return
  }
  toast.info('Синхронизация запущена. Данные обновятся после ответа роутера.')
}

async function syncNow(): Promise<void> {
  if (loading.value) return
  const seq = ++requestSeq
  controller?.abort()
  const nextController = new AbortController()
  controller = nextController
  activeRequest.value = 'sync'
  error.value = ''
  try {
    const payload = await apiRequest<RoutesOverview>('/routes/sync/', {
      method: 'POST',
      signal: nextController.signal,
    })
    if (!mounted || seq !== requestSeq) return
    data.value = payload
    error.value = ''
    errorToasts.resolve('routes-overview')
    reportSyncResult(payload)
  } catch (caught) {
    if (!mounted || seq !== requestSeq || nextController.signal.aborted) return
    const message = errorMessage(
      caught,
      'Не удалось синхронизировать маршруты. Проверьте соединение и повторите попытку.',
    )
    error.value = message
    errorToasts.notify('routes-sync', message)
  } finally {
    if (mounted && seq === requestSeq) {
      activeRequest.value = null
      controller = null
      schedulePoll()
    }
  }
}

function retryFromEmpty(): void {
  if (emptyState.value.action === 'sync') {
    if (auth.isAdmin) {
      void syncNow()
    } else {
      refreshNow()
    }
    return
  }
  refreshNow()
}

onMounted(() => {
  mounted = true
  void loadRoutes('initial')
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onBeforeUnmount(() => {
  mounted = false
  requestSeq += 1
  controller?.abort()
  if (pollTimer !== undefined) window.clearTimeout(pollTimer)
  errorToasts.resolve('routes-overview')
  errorToasts.resolve('routes-scanner')
  errorToasts.resolve('routes-sync')
  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>

<template>
  <div class="routes-page">
    <PageHeader
      kicker="Маршрутизация"
      title="Маршруты"
      description="Маршруты из таблицы маршрутизации Eltex ESR-3250, полученной по SSH."
    >
      <template #actions>
        <button
          type="button"
          class="btn btn-secondary refresh-button"
          aria-label="Обновить данные о маршрутах"
          :disabled="loading"
          @click="refreshNow"
        >
          <span v-if="loading" class="spinner spinner-sm" aria-hidden="true"></span>
          <AppIcon v-else name="refresh" :size="17" />
          <span>{{ showRefreshing ? 'Обновляем…' : 'Обновить' }}</span>
        </button>
        <button
          v-if="auth.isAdmin && data?.router_address && routes.length"
          type="button"
          class="btn btn-primary sync-button"
          :disabled="loading"
          @click="syncNow"
        >
          <span v-if="syncing" class="spinner spinner-sm" aria-hidden="true"></span>
          <AppIcon v-else name="refresh" :size="17" />
          <span>{{ syncing ? 'Синхронизируем…' : 'Синхронизировать' }}</span>
        </button>
      </template>
    </PageHeader>

    <section v-if="error && !data" class="routes-empty is-error" role="alert">
      <span class="empty-icon" aria-hidden="true">
        <AppIcon name="alert-circle" :size="30" />
      </span>
      <h2>Не удалось загрузить маршруты</h2>
      <p>{{ error }}</p>
      <button type="button" class="btn btn-primary" :disabled="loading" @click="refreshNow">
        <AppIcon name="refresh" :size="17" />
        Повторить
      </button>
    </section>

    <div
      v-else-if="!data"
      class="routes-skeleton"
      role="status"
      aria-label="Загружаем данные о маршрутах"
    >
      <div class="skeleton-summary skeleton-shimmer"></div>
      <div class="skeleton-table skeleton-shimmer"></div>
    </div>

    <template v-else>
      <div v-if="error" class="routes-inline-error" role="alert">
        <AppIcon name="alert-circle" :size="18" />
        <span>{{ error }}</span>
        <button type="button" class="inline-retry" :disabled="loading" @click="refreshNow">
          Повторить
        </button>
      </div>

      <section class="routes-summary" :class="`is-${overview.tone}`" aria-live="polite">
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
          <span class="summary-chip">
            <AppIcon name="route" :size="15" />
            Показано: {{ sortedRoutes.length }} из {{ data.total }}
          </span>
          <span class="summary-chip">
            <AppIcon name="refresh" :size="15" />
            {{
              hasAutoSync
                ? `Автосинхронизация: ${formatInterval(data.scanner.interval_seconds)}`
                : 'Автосинхронизация отключена'
            }}
          </span>
          <span class="auto-refresh-note" title="Страница перечитывает сохранённый снимок каждые 30 секунд">
            <span class="auto-refresh-dot" aria-hidden="true"></span>
            каждые 30 с
          </span>
        </div>
      </section>

      <section v-if="!routes.length" class="routes-empty" :class="`is-${emptyState.tone}`">
        <span class="empty-icon" aria-hidden="true">
          <AppIcon :name="emptyState.icon" :size="30" />
        </span>
        <h2>{{ emptyState.title }}</h2>
        <p>{{ emptyState.detail }}</p>
        <div v-if="emptyState.action" class="routes-empty-actions">
          <RouterLink
            v-if="emptyState.action === 'settings' && auth.isAdmin"
            :to="{ name: 'settings-router' }"
            class="btn btn-primary"
          >
            <AppIcon name="settings" :size="17" />
            {{ emptyState.actionLabel }}
          </RouterLink>
          <button
            v-else
            type="button"
            class="btn btn-primary"
            :disabled="loading"
            @click="retryFromEmpty"
          >
            <span v-if="loading" class="spinner spinner-sm" aria-hidden="true"></span>
            <AppIcon v-else :name="emptyState.action === 'sync' ? 'refresh' : 'refresh'" :size="17" />
            {{ emptyState.actionLabel }}
          </button>
        </div>
      </section>

      <section v-else class="routes-card" aria-labelledby="routes-table-title">
        <header class="routes-card-header">
          <div class="routes-heading">
            <span class="routes-icon" aria-hidden="true">
              <AppIcon name="route" :size="20" />
            </span>
            <div>
              <h2 id="routes-table-title">Таблица маршрутов</h2>
              <p>IPv4- и IPv6-маршруты из таблицы <span class="mono">show ip route all</span>.</p>
            </div>
          </div>
          <p v-if="data.scanner.last_success_at" class="routes-meta">
            Синхронизировано {{ formatDayTime(data.scanner.last_success_at) }}
          </p>
        </header>

        <div class="routes-table-wrap" tabindex="0" aria-label="Таблица маршрутов">
          <table class="routes-table">
            <thead>
              <tr>
                <th
                  v-for="column in columns"
                  :key="column.key"
                  scope="col"
                  :aria-sort="ariaSort(column.key)"
                  :class="`route-col-${column.key}`"
                >
                  <button
                    type="button"
                    class="sort-button"
                    :class="{ 'is-active': sortKey === column.key }"
                    :title="`Сортировать по столбцу «${column.label}»`"
                    :aria-label="`Сортировать по столбцу «${column.label}»`"
                    @click="toggleSort(column.key)"
                  >
                    <span>{{ column.label }}</span>
                    <span class="sort-arrow" aria-hidden="true">{{ sortIndicator(column.key) || '↕' }}</span>
                  </button>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="route in sortedRoutes" :key="route.id">
                <td class="route-destination-cell">
                  <span class="route-destination">
                    <span class="family-tag">{{ route.address_family === 'ipv6' ? 'IPv6' : 'IPv4' }}</span>
                    <span class="mono route-destination-value">{{ route.destination }}</span>
                  </span>
                  <code class="route-raw" :title="route.raw">{{ route.raw }}</code>
                  <span v-if="route.vrf" class="extra-chip route-vrf">VRF {{ route.vrf }}</span>
                </td>
                <td>
                  <span class="route-type route-code" :title="codeDescription(route)">
                    {{ routeCode(route) }}
                  </span>
                </td>
                <td>
                  <span class="route-protocol">{{ protocolLabel(route) }}</span>
                  <span v-if="sourceDetails(route)" class="route-origin mono">{{ sourceDetails(route) }}</span>
                </td>
                <td class="mono">{{ route.gateway || '—' }}</td>
                <td class="route-interface">{{ route.interface || '—' }}</td>
                <td class="mono">{{ route.admin_distance ?? '—' }}</td>
                <td class="mono">{{ metricsLabel(route) }}</td>
                <td class="mono route-updated">{{ updatedLabel(route) }}</td>
                <td>
                  <span
                    class="fib-mark"
                    :class="{ 'is-on': route.fib }"
                    :title="route.fib ? 'Маршрут установлен в FIB' : 'Маршрут не установлен в FIB'"
                  >
                    {{ route.fib ? '★' : '—' }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="routes-mobile-list">
          <article v-for="route in sortedRoutes" :key="`mobile-${route.id}`" class="route-mobile-card">
            <header class="route-mobile-head">
              <div class="route-mobile-destination">
                <span class="family-tag">{{ route.address_family === 'ipv6' ? 'IPv6' : 'IPv4' }}</span>
                <strong class="mono">{{ route.destination }}</strong>
              </div>
              <span class="route-type route-code" :title="codeDescription(route)">
                {{ routeCode(route) }}
              </span>
            </header>

            <dl class="route-mobile-grid">
              <div>
                <dt>Протокол</dt>
                <dd>
                  {{ protocolLabel(route) }}
                  <span v-if="sourceDetails(route)" class="route-origin mono">{{ sourceDetails(route) }}</span>
                </dd>
              </div>
              <div>
                <dt>FIB</dt>
                <dd>{{ route.fib ? '★ Да' : 'Нет' }}</dd>
              </div>
              <div>
                <dt>Шлюз</dt>
                <dd class="mono">{{ route.gateway || '—' }}</dd>
              </div>
              <div>
                <dt>Интерфейс</dt>
                <dd>{{ route.interface || '—' }}</dd>
              </div>
              <div>
                <dt>AD</dt>
                <dd class="mono">{{ route.admin_distance ?? '—' }}</dd>
              </div>
              <div>
                <dt>Метрика</dt>
                <dd class="mono">{{ metricsLabel(route) }}</dd>
              </div>
              <div>
                <dt>Обновлён</dt>
                <dd class="mono">{{ updatedLabel(route) }}</dd>
              </div>
              <div v-if="route.vrf">
                <dt>VRF</dt>
                <dd>{{ route.vrf }}</dd>
              </div>
            </dl>
            <code class="route-raw">{{ route.raw }}</code>
          </article>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.routes-page {
  min-width: 0;
}

.routes-page .route-raw {
  font-family: var(--font-mono);
}

.refresh-button,
.sync-button {
  min-width: 145px;
}

.routes-summary {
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

.routes-summary.is-ok {
  --overview-color: var(--success);
  --overview-soft: var(--success-soft);
  --overview-border: var(--success-border);
}

.routes-summary.is-warning {
  --overview-color: var(--warning);
  --overview-soft: var(--warning-soft);
  --overview-border: var(--warning-border);
}

.routes-summary.is-error {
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
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 14px;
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
  white-space: nowrap;
}

.auto-refresh-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--success);
  box-shadow: 0 0 0 3px var(--success-soft);
}

.routes-inline-error {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  margin-bottom: 14px;
  padding: 10px 13px;
  border: 1px solid var(--danger-border);
  border-radius: var(--radius-md);
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12.5px;
  line-height: 1.45;
}

.inline-retry {
  margin-left: auto;
  border: 0;
  background: transparent;
  color: var(--accent-text);
  font: inherit;
  font-weight: 700;
}

.inline-retry:disabled {
  opacity: 0.55;
}

.routes-card {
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

.routes-card::before {
  position: absolute;
  top: 0;
  left: 22px;
  width: 52px;
  height: 3px;
  border-radius: 0 0 4px 4px;
  background: var(--accent);
  content: "";
}

.routes-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
  padding: 26px 24px 18px;
}

.routes-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.routes-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  flex: none;
  border-radius: 12px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.routes-heading h2 {
  color: var(--text);
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.01em;
}

.routes-heading p {
  margin-top: 3px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.45;
}

.routes-meta {
  color: var(--text-3);
  font-size: 11.5px;
  white-space: nowrap;
}

.routes-table-wrap {
  overflow-x: auto;
  border-top: 1px solid var(--border);
  -webkit-overflow-scrolling: touch;
}

.routes-table-wrap:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.routes-table {
  width: 100%;
  min-width: 1110px;
  border-collapse: collapse;
}

.routes-table th {
  padding: 0;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.09em;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}

.sort-button {
  display: flex;
  align-items: center;
  gap: 5px;
  width: 100%;
  padding: 12px 10px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  letter-spacing: inherit;
  text-align: left;
  text-transform: inherit;
  white-space: nowrap;
  cursor: pointer;
}

.sort-button:hover {
  color: var(--text);
}

.sort-button:focus-visible {
  position: relative;
  z-index: 1;
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.sort-button.is-active {
  color: var(--accent-text);
}

.sort-arrow {
  display: inline-block;
  min-width: 9px;
  color: var(--text-3);
  font-size: 11px;
  letter-spacing: 0;
  line-height: 1;
  opacity: 0.55;
}

.sort-button.is-active .sort-arrow {
  color: var(--accent-text);
  opacity: 1;
}

.route-col-code {
  width: 74px;
}

.route-col-admin {
  width: 56px;
}

.route-col-metrics {
  width: 88px;
}

.route-col-updated {
  width: 100px;
}

.route-col-fib {
  width: 58px;
}

.routes-table td {
  padding: 12px 10px;
  border-bottom: 1px solid var(--border-soft);
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.45;
  vertical-align: middle;
}

.routes-table tbody tr:last-child td {
  border-bottom: 0;
}

.routes-table tbody tr:hover {
  background: var(--surface-2);
}

.route-destination-cell {
  min-width: 230px;
}

.route-destination {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.route-destination-value {
  color: var(--text);
  font-weight: 700;
  letter-spacing: -0.01em;
}

.route-raw {
  display: block;
  margin-top: 4px;
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  line-height: 1.4;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 300px;
}

.mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.family-tag {
  display: inline-flex;
  align-items: center;
  min-height: 20px;
  padding: 2px 7px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--surface-2);
  color: var(--text-3);
  font-family: var(--font-sans);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.route-type {
  display: inline-flex;
  align-items: center;
  padding: 3px 8px;
  border: 1px solid var(--accent-border);
  border-radius: 7px;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}

.route-code {
  cursor: help;
  font-family: var(--font-mono);
}

.route-protocol {
  display: block;
  color: var(--text-2);
  font-weight: 600;
}

.route-origin {
  display: block;
  margin-top: 3px;
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 400;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.route-updated {
  color: var(--text-3) !important;
  font-size: 11.5px !important;
  white-space: nowrap;
}

.fib-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 6px;
  color: var(--text-3);
  font-size: 15px;
  line-height: 1;
}

.fib-mark.is-on {
  background: var(--warning-soft);
  color: var(--warning);
}

.route-vrf {
  margin-top: 5px;
}

.extra-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 6px;
  border-radius: 5px;
  background: var(--surface-2);
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 10.5px;
  white-space: nowrap;
}

.muted {
  color: var(--text-3);
}

.routes-empty {
  display: flex;
  align-items: center;
  flex-direction: column;
  margin-top: 20px;
  padding: 50px 24px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
  text-align: center;
}

.routes-empty.is-warning .empty-icon {
  background: var(--warning-soft);
  color: var(--warning);
}

.routes-empty.is-error .empty-icon {
  background: var(--danger-soft);
  color: var(--danger);
}

.empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 58px;
  height: 58px;
  border-radius: 16px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.routes-empty h2 {
  margin-top: 16px;
  color: var(--text);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.routes-empty p {
  max-width: 530px;
  margin-top: 7px;
  color: var(--text-2);
  font-size: 13px;
  line-height: 1.55;
}

.routes-empty-actions {
  margin-top: 18px;
}

.routes-mobile-list {
  display: none;
}

.routes-skeleton {
  display: grid;
  gap: 18px;
}

.skeleton-summary {
  height: 76px;
  border-radius: var(--radius-lg);
}

.skeleton-table {
  height: 290px;
  border-radius: var(--radius-xl);
}

.skeleton-shimmer {
  border: 1px solid var(--border);
  background:
    linear-gradient(
      100deg,
      var(--surface-2) 25%,
      var(--surface) 45%,
      var(--surface-2) 65%
    );
  background-size: 220% 100%;
  animation: routes-shimmer 1.5s ease-in-out infinite;
}

@keyframes routes-shimmer {
  0% {
    background-position: 100% 0;
  }
  100% {
    background-position: -120% 0;
  }
}

@media (max-width: 1100px) {
  .routes-table-wrap {
    display: none;
  }

  .routes-mobile-list {
    display: grid;
    gap: 12px;
    padding: 0 16px 18px;
  }

  .routes-card-header {
    padding: 22px 18px 16px;
  }

  .routes-meta {
    white-space: normal;
  }

  .route-mobile-card {
    padding: 14px;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface-2);
  }

  .route-mobile-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
  }

  .route-mobile-destination {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px 8px;
    min-width: 0;
  }

  .route-mobile-destination strong {
    color: var(--text);
    font-size: 13px;
    overflow-wrap: anywhere;
  }

  .route-mobile-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px 14px;
    margin-top: 14px;
  }

  .route-mobile-grid dt {
    color: var(--text-3);
    font-size: 10.5px;
    font-weight: 600;
    letter-spacing: 0.02em;
  }

  .route-mobile-grid dd {
    margin-top: 3px;
    color: var(--text-2);
    font-size: 12.5px;
    overflow-wrap: anywhere;
  }

  .route-mobile-card .route-extra {
    margin-top: 12px;
  }

  .route-mobile-card .route-raw {
    max-width: none;
    margin-top: 12px;
    padding: 8px 10px;
    border-radius: 7px;
    background: var(--surface);
    font-size: 10.5px;
    white-space: normal;
    overflow-wrap: anywhere;
  }
}

@media (max-width: 640px) {
  .routes-summary {
    padding: 15px 16px;
  }

  .summary-controls {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }

  .routes-empty {
    padding: 36px 16px;
  }

  .routes-mobile-list {
    padding: 0 12px 16px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .skeleton-shimmer {
    animation: none;
  }
}
</style>
