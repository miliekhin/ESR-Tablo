<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { apiRequest, errorMessage } from '../api/http'
import AppIcon from '../components/AppIcon.vue'
import NhrpPeersPanel from '../components/NhrpPeersPanel.vue'
import PageHeader from '../components/PageHeader.vue'
import PortTrafficPanel from '../components/PortTrafficPanel.vue'
import { useAuthStore } from '../stores/auth'
import type { NhrpPeer, TunnelSnapshot, TunnelsOverview } from '../types'
import { formatDayTime } from '../utils/metrics'
import { formatBitRate, formatDataVolume } from '../utils/network'
import { useErrorToasts } from '../utils/useErrorToasts'

type LoadingKind = 'initial' | 'refresh' | 'poll'
type Tone = 'ok' | 'warning' | 'error' | 'neutral'

const POLL_INTERVAL_MS = 30_000
const countFormatter = new Intl.NumberFormat('ru-RU')

const auth = useAuthStore()
const errorToasts = useErrorToasts()

const data = ref<TunnelsOverview | null>(null)
const error = ref('')
const activeRequest = ref<LoadingKind | null>(null)
const expandedTunnelId = ref<number | null>(null)
const isMobile = ref(false)

let mounted = false
let pollTimer: number | undefined
let requestSeq = 0
let controller: AbortController | null = null
let mobileQuery: MediaQueryList | null = null

const loading = computed(() => activeRequest.value !== null)
const showRefreshing = computed(
  () => activeRequest.value === 'refresh' || activeRequest.value === 'poll',
)
const tunnels = computed(() => data.value?.tunnels ?? [])
const lastUpdated = computed(() => {
  if (data.value?.collector.last_success_at) {
    return formatDayTime(data.value.collector.last_success_at)
  }
  const latest = tunnels.value.reduce<string | null>(
    (current, tunnel) => (!current || tunnel.updated_at > current ? tunnel.updated_at : current),
    null,
  )
  return latest ? formatDayTime(latest) : '—'
})
const autoSyncLabel = computed(() => {
  if (!data.value?.auto_sync_enabled) return 'отключена'
  return formatInterval(data.value.sync_interval_seconds)
})
const pollIntervalLabel = computed(() =>
  formatInterval(data.value?.collector.interval_seconds ?? 30),
)
const tunnelCountLabel = computed(() => {
  const count = tunnels.value.length
  const mod10 = count % 10
  const mod100 = count % 100
  let word = 'туннелей'
  if (mod10 === 1 && mod100 !== 11) word = 'туннель'
  else if ([2, 3, 4].includes(mod10) && ![12, 13, 14].includes(mod100)) word = 'туннеля'
  return `${countFormatter.format(count)} ${word}`
})

const reasonMessages: Record<string, string> = {
  router_not_configured: 'Адрес роутера не указан.',
  snmp_not_configured: 'В настройках не заданы логин или пароль SNMP.',
  authentication_failed: 'SNMP-сервер отклонил логин или пароль.',
  timeout: 'Роутер не ответил на SNMP-запрос вовремя.',
  unreachable: 'Роутер недоступен по сети.',
  snmp_error: 'При получении данных по SNMP произошла ошибка.',
  ports_storage_error: 'Не удалось сохранить данные туннелей.',
}

function reasonMessage(reason: string | null): string {
  return (
    (reason && reasonMessages[reason]) ||
    'Проверьте доступность роутера и параметры доступа к SNMP-серверу.'
  )
}

function formatInterval(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '—'
  if (seconds % 60 === 0) return `${seconds / 60} мин`
  return `${seconds} сек`
}

const overview = computed<{ tone: Tone; icon: string; title: string; detail: string }>(() => {
  const current = data.value
  if (!current) {
    return { tone: 'neutral', icon: 'tunnel', title: 'Туннели', detail: 'Загружаем данные…' }
  }
  if (!current.router_address) {
    return {
      tone: 'neutral',
      icon: 'router',
      title: 'Адрес роутера не задан',
      detail: 'Укажите адрес ESR-3250 в настройках роутера, чтобы обнаруживать туннели по SNMP.',
    }
  }
  const collector = current.collector
  if (collector.status === 'not_configured' || collector.reason === 'snmp_not_configured') {
    return {
      tone: 'warning',
      icon: 'shield',
      title: 'SNMP не настроен',
      detail: 'Укажите логин и пароль SNMP-сервера в настройках роутера.',
    }
  }
  if (collector.status === 'error' || collector.reason) {
    const since = collector.last_success_at
      ? ` Показаны данные от ${formatDayTime(collector.last_success_at)}.`
      : ''
    return {
      tone: 'error',
      icon: 'alert-circle',
      title: 'Не удалось получить данные о туннелях',
      detail: `${reasonMessage(collector.reason)}${since}`,
    }
  }
  if (collector.stale) {
    return {
      tone: 'warning',
      icon: 'alert-triangle',
      title: 'Данные о туннелях устарели',
      detail: `Последний успешный SNMP-опрос: ${lastUpdated.value}.`,
    }
  }
  if (collector.status === 'ok') {
    return {
      tone: 'ok',
      icon: 'tunnel',
      title: current.tunnels.length
        ? `Обнаружено ${tunnelCountLabel.value}`
        : 'Туннели не обнаружены',
      detail: `Последний SNMP-опрос: ${lastUpdated.value}.`,
    }
  }
  return {
    tone: 'neutral',
    icon: 'tunnel',
    title: 'Данные о туннелях ещё не собраны',
    detail: `SNMP-опрос выполняется каждые ${pollIntervalLabel.value}. Список появится после первого успешного опроса.`,
  }
})

const emptyState = computed<{
  tone: Tone
  icon: string
  title: string
  detail: string
  settings: boolean
  retry: boolean
}>(() => {
  const current = data.value
  if (!current) {
    return { tone: 'neutral', icon: 'tunnel', title: '', detail: '', settings: false, retry: false }
  }
  if (!current.router_address) {
    return {
      tone: 'neutral',
      icon: 'router',
      title: 'Адрес роутера не задан',
      detail:
        'Укажите адрес Eltex ESR-3250 в настройках роутера — после этого «Табло» начнёт обнаружение туннелей по SNMP.',
      settings: true,
      retry: false,
    }
  }
  const collector = current.collector
  if (collector.status === 'not_configured' || collector.reason === 'snmp_not_configured') {
    return {
      tone: 'warning',
      icon: 'shield',
      title: 'SNMP не настроен',
      detail:
        'Укажите логин и пароль SNMP-сервера в настройках роутера. После сохранения сбор данных о туннелях начнётся автоматически.',
      settings: true,
      retry: false,
    }
  }
  if (collector.status === 'error' || collector.reason) {
    const attempt = collector.last_attempt_at
      ? ` Последняя попытка: ${formatDayTime(collector.last_attempt_at)}.`
      : ''
    return {
      tone: 'error',
      icon: 'alert-circle',
      title: 'Не удалось получить данные о туннелях',
      detail: `${reasonMessage(collector.reason)}${attempt}`,
      settings:
        collector.reason === 'authentication_failed' ||
        collector.reason === 'snmp_not_configured' ||
        collector.reason === 'router_not_configured',
      retry: true,
    }
  }
  if (collector.status === 'unknown') {
    return {
      tone: 'neutral',
      icon: 'tunnel',
      title: 'Данные о туннелях ещё не собраны',
      detail: `SNMP-опрос выполняется каждые ${pollIntervalLabel.value}. Список туннелей появится после первого успешного опроса.`,
      settings: false,
      retry: false,
    }
  }
  if (collector.stale) {
    return {
      tone: 'warning',
      icon: 'clock',
      title: 'Данные о туннелях устарели',
      detail: `Последний успешный SNMP-опрос: ${lastUpdated.value}. Обновите данные или проверьте доступность роутера.`,
      settings: false,
      retry: true,
    }
  }
  return {
    tone: 'neutral',
    icon: 'tunnel',
    title: 'Туннели не обнаружены',
    detail: 'При последнем SNMP-опросе роутер не вернул туннельные интерфейсы (ifType 131).',
    settings: false,
    retry: true,
  }
})

const stateBanner = computed<{ tone: 'warning' | 'error'; icon: string; text: string } | null>(
  () => {
    const current = data.value
    if (!current?.tunnels.length) return null
    if (current.collector.status === 'error') {
      return {
        tone: 'warning',
        icon: 'alert-circle',
        text: `Не удалось обновить данные о туннелях: ${reasonMessage(current.collector.reason)} Показаны последние полученные данные${lastUpdated.value !== '—' ? ` на ${lastUpdated.value}` : ''}.`,
      }
    }
    if (current.collector.stale) {
      return {
        tone: 'warning',
        icon: 'alert-triangle',
        text: `Данные о туннелях устарели. Последний успешный SNMP-опрос: ${lastUpdated.value}.`,
      }
    }
    return null
  },
)

function tunnelDisplayName(tunnel: TunnelSnapshot): string {
  return tunnel.name.trim() || tunnel.description.trim() || `Туннель ${tunnel.if_index}`
}

function tunnelDescription(tunnel: TunnelSnapshot): string {
  const custom = tunnel.custom_description.trim()
  const description = tunnel.description.trim()
  if (custom) return custom
  if (description && description !== tunnelDisplayName(tunnel)) return description
  return `ifIndex ${tunnel.if_index}`
}

function tunnelNhrpPeers(tunnel: TunnelSnapshot): NhrpPeer[] {
  const tunnelName = tunnel.name.trim().toLowerCase()
  return (data.value?.nhrp_peers ?? []).filter(
    (peer) => peer.tunnel_name.trim().toLowerCase() === tunnelName,
  )
}

function tunnelTypeLabel(encapsulation: string): string {
  const key = encapsulation.toLowerCase()
  if (key === 'gre') return 'GRE'
  if (key === 'l2tp') return 'L2TP'
  if (key === 'direct') return 'Direct'
  if (key === 'minimal') return 'Minimal'
  if (key === 'other' || key === '') return 'Другой'
  return 'Не определён'
}

function tunnelTypeClass(encapsulation: string): string {
  const key = encapsulation.toLowerCase()
  return ['gre', 'l2tp', 'direct', 'minimal', 'other'].includes(key) ? key : 'unknown'
}

function tunnelStatus(tunnel: TunnelSnapshot): { label: string; tone: 'up' | 'down' | 'warning' | 'neutral' } {
  if (tunnel.oper_status === 'up') return { label: 'Активен', tone: 'up' }
  if (tunnel.admin_status !== 'up') return { label: 'Отключён', tone: 'neutral' }
  if (tunnel.oper_status === 'testing') return { label: 'Тестирование', tone: 'warning' }
  if (tunnel.oper_status === 'dormant') return { label: 'Ожидание', tone: 'warning' }
  if (tunnel.oper_status === 'unknown') return { label: 'Состояние неизвестно', tone: 'neutral' }
  return { label: 'Нет связи', tone: 'down' }
}

function mtuLabel(mtu: number | null | undefined): string {
  return mtu && mtu > 0 ? `${countFormatter.format(mtu)} Б` : '—'
}

function errorCountLabel(tunnel: TunnelSnapshot): string {
  const rx = tunnel.rx_errors
  const tx = tunnel.tx_errors
  if (rx === null && tx === null) return '—'
  return `${countFormatter.format(rx ?? 0)} / ${countFormatter.format(tx ?? 0)}`
}

function isExpanded(tunnelId: number): boolean {
  return expandedTunnelId.value === tunnelId
}

function toggleTunnel(tunnelId: number): void {
  expandedTunnelId.value = expandedTunnelId.value === tunnelId ? null : tunnelId
}

function expandLabel(tunnel: TunnelSnapshot): string {
  const action = isExpanded(tunnel.id) ? 'Скрыть' : 'Показать'
  return `${action} график скорости туннеля ${tunnelDisplayName(tunnel)}`
}

function handleVisibilityChange(): void {
  if (document.visibilityState === 'visible' && mounted && !loading.value) {
    void loadTunnels('poll')
  }
}

function handleMobileChange(event: MediaQueryListEvent): void {
  isMobile.value = event.matches
}

function schedulePoll(): void {
  if (pollTimer !== undefined) window.clearTimeout(pollTimer)
  if (!mounted) return
  pollTimer = window.setTimeout(() => {
    pollTimer = undefined
    if (!mounted) return
    if (document.visibilityState !== 'visible' || loading.value) {
      schedulePoll()
      return
    }
    void loadTunnels('poll')
  }, POLL_INTERVAL_MS)
}

async function loadTunnels(kind: LoadingKind, requestRouter = false): Promise<void> {
  const seq = ++requestSeq
  controller?.abort()
  const nextController = new AbortController()
  controller = nextController
  activeRequest.value = kind
  if (kind !== 'poll') error.value = ''
  try {
    const payload = await apiRequest<TunnelsOverview>(
      requestRouter ? '/monitoring/tunnels/refresh/' : '/monitoring/tunnels/',
      requestRouter
        ? { method: 'POST', signal: nextController.signal }
        : { signal: nextController.signal },
    )
    if (!mounted || seq !== requestSeq) return
    data.value = payload
    error.value = ''
    errorToasts.resolve('tunnels-overview')
  } catch (caught) {
    if (!mounted || seq !== requestSeq || nextController.signal.aborted) return
    const message = errorMessage(
      caught,
      'Не удалось загрузить данные о туннелях. Проверьте соединение и попробуйте ещё раз.',
    )
    error.value = message
    errorToasts.notify('tunnels-overview', message)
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
  void loadTunnels(data.value ? 'refresh' : 'initial', true)
}

function retryFromEmpty(): void {
  errorToasts.resolve('tunnels-overview')
  refreshNow()
}

function handleNhrpDescriptionSaved(peerId: number, description: string): void {
  const peer = data.value?.nhrp_peers.find((item) => item.id === peerId)
  if (peer) peer.custom_description = description
}

function handleNhrpReset(): void {
  void loadTunnels('refresh')
}

watch(
  () => data.value?.tunnels,
  (list) => {
    if (expandedTunnelId.value !== null && !list?.some((tunnel) => tunnel.id === expandedTunnelId.value)) {
      expandedTunnelId.value = null
    }
  },
)

onMounted(() => {
  mounted = true
  mobileQuery = window.matchMedia('(max-width: 1100px)')
  isMobile.value = mobileQuery.matches
  mobileQuery.addEventListener('change', handleMobileChange)
  void loadTunnels('initial')
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onBeforeUnmount(() => {
  mounted = false
  requestSeq += 1
  controller?.abort()
  if (pollTimer !== undefined) window.clearTimeout(pollTimer)
  errorToasts.resolve('tunnels-overview')
  mobileQuery?.removeEventListener('change', handleMobileChange)
  mobileQuery = null
  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>

<template>
  <div class="tunnels-page">
    <PageHeader
      kicker="Сетевые подключения"
      title="Туннели"
      description="Туннельные интерфейсы и динамические NHRP peers Eltex ESR-3250."
    >
      <template #actions>
        <button
          type="button"
          class="btn btn-secondary refresh-button"
          aria-label="Обновить данные о туннелях"
          :disabled="loading"
          @click="refreshNow"
        >
          <span v-if="loading" class="spinner spinner-sm" aria-hidden="true"></span>
          <AppIcon v-else name="refresh" :size="17" />
          <span>{{ showRefreshing ? 'Обновляем…' : 'Обновить' }}</span>
        </button>
      </template>
    </PageHeader>

    <section v-if="error && !data" class="tunnels-empty is-error" role="alert">
      <span class="empty-icon" aria-hidden="true">
        <AppIcon name="alert-circle" :size="30" />
      </span>
      <h2>Не удалось загрузить данные о туннелях</h2>
      <p>{{ error }}</p>
      <button type="button" class="btn btn-primary" :disabled="loading" @click="retryFromEmpty">
        <AppIcon name="refresh" :size="17" />
        Повторить
      </button>
    </section>

    <div v-else-if="!data" class="tunnels-skeleton" role="status" aria-label="Загружаем данные о туннелях">
      <div class="skeleton-summary skeleton-shimmer"></div>
      <div class="skeleton-table skeleton-shimmer"></div>
    </div>

    <template v-else>
      <div v-if="error" class="tunnels-inline-error" role="alert">
        <AppIcon name="alert-circle" :size="18" />
        <span>{{ error }}</span>
        <button type="button" class="inline-retry" :disabled="loading" @click="refreshNow">
          Повторить
        </button>
      </div>

      <section class="tunnels-summary" :class="`is-${overview.tone}`" aria-live="polite">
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
            <AppIcon name="tunnel" :size="15" />
            {{ tunnelCountLabel }}
          </span>
          <span class="summary-chip" title="Интервал автосинхронизации в настройках роутера">
            <AppIcon name="refresh" :size="15" />
            Автосинхронизация: {{ autoSyncLabel }}
          </span>
          <span class="auto-refresh-note" :title="`Сборщик опрашивает роутер по SNMP каждые ${pollIntervalLabel}`">
            <span class="auto-refresh-dot" aria-hidden="true"></span>
            опрос SNMP каждые {{ pollIntervalLabel }}
          </span>
        </div>
      </section>

      <section v-if="!tunnels.length" class="tunnels-empty" :class="`is-${emptyState.tone}`">
        <span class="empty-icon" aria-hidden="true">
          <AppIcon :name="emptyState.icon" :size="30" />
        </span>
        <h2>{{ emptyState.title }}</h2>
        <p>{{ emptyState.detail }}</p>
        <div v-if="emptyState.settings || emptyState.retry" class="tunnels-empty-actions">
          <RouterLink
            v-if="emptyState.settings && auth.isAdmin"
            :to="{ name: 'settings-router' }"
            class="btn btn-primary"
          >
            <AppIcon name="settings" :size="17" />
            Перейти в настройки
          </RouterLink>
          <button
            v-else-if="emptyState.retry"
            type="button"
            class="btn btn-primary"
            :disabled="loading"
            @click="retryFromEmpty"
          >
            <span v-if="loading" class="spinner spinner-sm" aria-hidden="true"></span>
            <AppIcon v-else name="refresh" :size="17" />
            Повторить
          </button>
        </div>
      </section>

      <template v-else>
        <div v-if="stateBanner" class="tunnels-banner" :class="`is-${stateBanner.tone}`" role="status">
          <AppIcon :name="stateBanner.icon" :size="18" />
          <span>{{ stateBanner.text }}</span>
        </div>

        <section class="tunnels-card" aria-labelledby="tunnels-table-title">
          <header class="tunnels-card-header">
            <div class="tunnels-heading">
              <span class="tunnels-icon" aria-hidden="true">
                <AppIcon name="tunnel" :size="20" />
              </span>
              <div>
                <h2 id="tunnels-table-title">Туннельные интерфейсы</h2>
                <p>Имя, тип инкапсуляции, состояние, MTU и счётчики трафика из SNMP.</p>
              </div>
            </div>
            <p class="tunnels-meta">SNMP-опрос каждые {{ pollIntervalLabel }}</p>
          </header>

          <div class="tunnels-table-wrap" tabindex="0" aria-label="Таблица туннелей">
            <table class="tunnels-table">
              <thead>
                <tr>
                  <th scope="col">Туннель</th>
                  <th scope="col">Тип</th>
                  <th scope="col">Состояние</th>
                  <th scope="col">MTU</th>
                  <th scope="col">Трафик сейчас</th>
                  <th scope="col">Счётчики трафика</th>
                  <th scope="col"><span class="sr-only">График</span></th>
                </tr>
              </thead>
              <tbody>
                <template v-for="tunnel in tunnels" :key="tunnel.id">
                  <tr class="tunnel-row" :class="{ 'is-expanded': isExpanded(tunnel.id) }">
                    <td class="tunnel-name-cell">
                      <span class="tunnel-row-icon" aria-hidden="true">
                        <AppIcon name="tunnel" :size="17" />
                      </span>
                      <div class="tunnel-name-copy">
                        <strong>{{ tunnelDisplayName(tunnel) }}</strong>
                        <span>{{ tunnelDescription(tunnel) }}</span>
                      </div>
                    </td>
                    <td>
                      <span class="tunnel-type" :class="`is-${tunnelTypeClass(tunnel.tunnel_encapsulation)}`">
                        {{ tunnelTypeLabel(tunnel.tunnel_encapsulation) }}
                      </span>
                    </td>
                    <td>
                      <span class="tunnel-status" :class="`is-${tunnelStatus(tunnel).tone}`">
                        <span class="tunnel-status-dot" aria-hidden="true"></span>
                        {{ tunnelStatus(tunnel).label }}
                      </span>
                    </td>
                    <td class="mono">{{ mtuLabel(tunnel.mtu) }}</td>
                    <td>
                      <div class="tunnel-traffic-now">
                        <span><span class="traffic-dir is-rx">RX</span> {{ formatBitRate(tunnel.rx_bps) }}</span>
                        <span><span class="traffic-dir is-tx">TX</span> {{ formatBitRate(tunnel.tx_bps) }}</span>
                      </div>
                    </td>
                    <td>
                      <div class="tunnel-counters">
                        <span>RX {{ formatDataVolume(tunnel.rx_octets) }}</span>
                        <span>TX {{ formatDataVolume(tunnel.tx_octets) }}</span>
                        <span class="tunnel-errors" :class="{ 'has-errors': (tunnel.rx_errors ?? 0) + (tunnel.tx_errors ?? 0) > 0 }">
                          Ошибки RX/TX: {{ errorCountLabel(tunnel) }}
                        </span>
                      </div>
                    </td>
                    <td class="tunnel-expand-cell">
                      <button
                        type="button"
                        class="tunnel-expand"
                        :aria-label="expandLabel(tunnel)"
                        :aria-expanded="isExpanded(tunnel.id)"
                        :aria-controls="`tunnel-traffic-${tunnel.id}`"
                        @click="toggleTunnel(tunnel.id)"
                      >
                        <AppIcon :name="isExpanded(tunnel.id) ? 'chevron-up' : 'chevron-down'" :size="18" />
                      </button>
                    </td>
                  </tr>
                  <tr v-if="isExpanded(tunnel.id) && !isMobile" class="tunnel-traffic-row">
                    <td colspan="7">
                      <PortTrafficPanel :port="tunnel" kind="tunnel" :refresh-token="requestSeq" />
                      <NhrpPeersPanel
                        :peers="tunnelNhrpPeers(tunnel)"
                        :collector="data.nhrp_collector"
                        :router-address="data.router_address"
                        :tunnel-label="tunnelDisplayName(tunnel)"
                        @description-saved="handleNhrpDescriptionSaved"
                        @reset="handleNhrpReset"
                      />
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>

          <div class="tunnels-mobile-list">
            <article v-for="tunnel in tunnels" :key="`mobile-${tunnel.id}`" class="tunnel-mobile-card">
              <header class="tunnel-mobile-head">
                <div class="tunnel-mobile-name">
                  <span class="tunnel-row-icon" aria-hidden="true">
                    <AppIcon name="tunnel" :size="17" />
                  </span>
                  <div class="tunnel-name-copy">
                    <strong>{{ tunnelDisplayName(tunnel) }}</strong>
                    <span>{{ tunnelDescription(tunnel) }}</span>
                  </div>
                </div>
                <button
                  type="button"
                  class="tunnel-expand"
                  :aria-label="expandLabel(tunnel)"
                  :aria-expanded="isExpanded(tunnel.id)"
                  :aria-controls="`tunnel-traffic-${tunnel.id}`"
                  @click="toggleTunnel(tunnel.id)"
                >
                  <AppIcon :name="isExpanded(tunnel.id) ? 'chevron-up' : 'chevron-down'" :size="18" />
                </button>
              </header>
              <div class="tunnel-mobile-badges">
                <span class="tunnel-type" :class="`is-${tunnelTypeClass(tunnel.tunnel_encapsulation)}`">
                  {{ tunnelTypeLabel(tunnel.tunnel_encapsulation) }}
                </span>
                <span class="tunnel-status" :class="`is-${tunnelStatus(tunnel).tone}`">
                  <span class="tunnel-status-dot" aria-hidden="true"></span>
                  {{ tunnelStatus(tunnel).label }}
                </span>
              </div>
              <dl class="tunnel-mobile-grid">
                <div>
                  <dt>MTU</dt>
                  <dd class="mono">{{ mtuLabel(tunnel.mtu) }}</dd>
                </div>
                <div>
                  <dt>Трафик сейчас</dt>
                  <dd>
                    <span class="traffic-dir is-rx">RX</span> {{ formatBitRate(tunnel.rx_bps) }}<br />
                    <span class="traffic-dir is-tx">TX</span> {{ formatBitRate(tunnel.tx_bps) }}
                  </dd>
                </div>
                <div>
                  <dt>Счётчики трафика</dt>
                  <dd>
                    RX {{ formatDataVolume(tunnel.rx_octets) }}<br />
                    TX {{ formatDataVolume(tunnel.tx_octets) }}
                  </dd>
                </div>
                <div>
                  <dt>Ошибки RX/TX</dt>
                  <dd class="mono">{{ errorCountLabel(tunnel) }}</dd>
                </div>
              </dl>
              <PortTrafficPanel
                v-if="isExpanded(tunnel.id) && isMobile"
                :port="tunnel"
                kind="tunnel"
                :refresh-token="requestSeq"
              />
              <NhrpPeersPanel
                v-if="isExpanded(tunnel.id) && isMobile"
                :peers="tunnelNhrpPeers(tunnel)"
                :collector="data.nhrp_collector"
                :router-address="data.router_address"
                :compact="true"
                :tunnel-label="tunnelDisplayName(tunnel)"
                @description-saved="handleNhrpDescriptionSaved"
                @reset="handleNhrpReset"
              />
            </article>
          </div>
        </section>
      </template>
    </template>
  </div>
</template>

<style scoped>
.tunnels-page {
  min-width: 0;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.refresh-button {
  min-width: 145px;
}

.tunnels-summary {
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

.tunnels-summary.is-ok {
  --overview-color: var(--success);
  --overview-soft: var(--success-soft);
  --overview-border: var(--success-border);
}

.tunnels-summary.is-warning {
  --overview-color: var(--warning);
  --overview-soft: var(--warning-soft);
  --overview-border: var(--warning-border);
}

.tunnels-summary.is-error {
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

.tunnels-inline-error {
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

.tunnels-banner {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 16px;
  padding: 11px 14px;
  border: 1px solid var(--warning-border);
  border-radius: var(--radius-md);
  background: var(--warning-soft);
  color: var(--warning);
  font-size: 12.5px;
  line-height: 1.5;
}

.tunnels-banner :deep(svg) {
  flex: none;
  margin-top: 1px;
}

.tunnels-banner.is-error {
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger);
}

.tunnels-card {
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

.tunnels-card::before {
  position: absolute;
  top: 0;
  left: 22px;
  width: 52px;
  height: 3px;
  border-radius: 0 0 4px 4px;
  background: var(--accent);
  content: "";
}

.tunnels-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
  padding: 26px 24px 18px;
}

.tunnels-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.tunnels-icon {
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

.tunnels-heading h2 {
  color: var(--text);
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.01em;
}

.tunnels-heading p {
  margin-top: 3px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.45;
}

.tunnels-meta {
  color: var(--text-3);
  font-size: 11.5px;
  white-space: nowrap;
}

.tunnels-table-wrap {
  overflow-x: auto;
  border-top: 1px solid var(--border);
  -webkit-overflow-scrolling: touch;
}

.tunnels-table-wrap:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.tunnels-table {
  width: 100%;
  min-width: 960px;
  border-collapse: collapse;
}

.tunnels-table th {
  padding: 12px 14px;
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

.tunnels-table td {
  padding: 13px 14px;
  border-bottom: 1px solid var(--border-soft);
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.45;
  vertical-align: middle;
}

.tunnels-table tbody tr:last-child td {
  border-bottom: 0;
}

.tunnel-row:hover,
.tunnel-row.is-expanded {
  background: var(--surface-2);
}

.tunnel-name-cell {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 215px;
}

.tunnel-row-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: 9px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.tunnel-name-copy {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 2px;
}

.tunnel-name-copy strong {
  color: var(--text);
  font-weight: 700;
  overflow-wrap: anywhere;
}

.tunnel-name-copy span {
  color: var(--text-3);
  font-size: 11px;
  overflow-wrap: anywhere;
}

.tunnel-type {
  display: inline-flex;
  align-items: center;
  padding: 3px 8px;
  border: 1px solid var(--accent-border);
  border-radius: 7px;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 11.5px;
  font-weight: 700;
  white-space: nowrap;
}

.tunnel-type.is-gre {
  border-color: var(--success-border);
  background: var(--success-soft);
  color: var(--success);
}

.tunnel-type.is-l2tp {
  border-color: var(--warning-border);
  background: var(--warning-soft);
  color: var(--warning);
}

.tunnel-type.is-unknown {
  border-color: var(--border);
  background: var(--surface-2);
  color: var(--text-3);
}

.tunnel-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.tunnel-status-dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: var(--text-3);
}

.tunnel-status.is-up {
  color: var(--success);
}

.tunnel-status.is-up .tunnel-status-dot {
  background: var(--success);
}

.tunnel-status.is-down {
  color: var(--danger);
}

.tunnel-status.is-down .tunnel-status-dot {
  background: var(--danger);
}

.tunnel-status.is-warning {
  color: var(--warning);
}

.tunnel-status.is-warning .tunnel-status-dot {
  background: var(--warning);
}

.tunnel-status.is-neutral {
  color: var(--text-3);
}

.mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.tunnel-traffic-now,
.tunnel-counters {
  display: flex;
  flex-direction: column;
  gap: 2px;
  white-space: nowrap;
}

.tunnel-counters {
  font-family: var(--font-mono);
  font-size: 11.5px;
}

.tunnel-errors {
  color: var(--text-3);
  font-family: var(--font-sans);
  font-size: 11px;
}

.tunnel-errors.has-errors {
  color: var(--danger);
}

.traffic-dir {
  display: inline-block;
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
}

.traffic-dir.is-rx {
  color: var(--accent-text);
}

.traffic-dir.is-tx {
  color: var(--success);
}

.tunnel-expand-cell {
  width: 44px;
  text-align: right;
}

.tunnel-expand {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: var(--surface);
  color: var(--text-2);
  cursor: pointer;
  transition: border-color 0.16s ease, color 0.16s ease, background 0.16s ease;
}

.tunnel-expand:hover {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.tunnel-expand:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.tunnel-traffic-row > td {
  padding: 0 14px 14px;
  background: var(--surface-2);
}

.tunnel-traffic-row :deep(.traffic-panel) {
  margin-top: 0;
}

.tunnel-traffic-row :deep(.nhrp-panel) {
  margin-top: 14px;
  box-shadow: none;
}

.tunnels-empty {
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

.tunnels-empty.is-warning .empty-icon {
  background: var(--warning-soft);
  color: var(--warning);
}

.tunnels-empty.is-error .empty-icon {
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

.tunnels-empty h2 {
  margin-top: 16px;
  color: var(--text);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.tunnels-empty p {
  max-width: 560px;
  margin-top: 7px;
  color: var(--text-2);
  font-size: 13px;
  line-height: 1.55;
}

.tunnels-empty-actions {
  margin-top: 18px;
}

.tunnels-mobile-list {
  display: none;
}

.tunnels-skeleton {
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
  animation: tunnels-shimmer 1.5s ease-in-out infinite;
}

@keyframes tunnels-shimmer {
  0% {
    background-position: 100% 0;
  }
  100% {
    background-position: -120% 0;
  }
}

@media (max-width: 1100px) {
  .tunnels-table-wrap {
    display: none;
  }

  .tunnels-mobile-list {
    display: grid;
    gap: 12px;
    padding: 0 16px 18px;
  }

  .tunnels-card-header {
    padding: 22px 18px 16px;
  }

  .tunnels-meta {
    white-space: normal;
  }

  .tunnel-mobile-card {
    padding: 14px;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface-2);
  }

  .tunnel-mobile-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
  }

  .tunnel-mobile-name {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }

  .tunnel-mobile-name .tunnel-name-copy strong {
    font-size: 13px;
  }

  .tunnel-mobile-badges {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 12px;
  }

  .tunnel-mobile-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px 14px;
    margin-top: 14px;
  }

  .tunnel-mobile-grid dt {
    color: var(--text-3);
    font-size: 10.5px;
    font-weight: 600;
    letter-spacing: 0.02em;
  }

  .tunnel-mobile-grid dd {
    margin-top: 3px;
    color: var(--text-2);
    font-size: 12.5px;
    overflow-wrap: anywhere;
  }

  .tunnel-mobile-card :deep(.traffic-panel) {
    margin-top: 14px;
    margin-bottom: 0;
  }

  .tunnel-mobile-card :deep(.nhrp-panel) {
    margin-top: 14px;
    box-shadow: none;
  }
}

@media (max-width: 640px) {
  .tunnels-summary {
    padding: 15px 16px;
  }

  .summary-controls {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }

  .tunnels-empty {
    padding: 36px 16px;
  }

  .tunnels-mobile-list {
    padding: 0 12px 16px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .skeleton-shimmer {
    animation: none;
  }
}
</style>
