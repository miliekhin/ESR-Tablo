<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { apiRequest, errorMessage } from '../api/http'
import AppIcon from '../components/AppIcon.vue'
import FanStatusPanel from '../components/FanStatusPanel.vue'
import NetworkPortsPanel from '../components/NetworkPortsPanel.vue'
import PageHeader from '../components/PageHeader.vue'
import ResourceChartCard from '../components/ResourceChartCard.vue'
import { useAuthStore } from '../stores/auth'
import type { MetricsRange, ResourceMetrics } from '../types'
import { METRICS_RANGES, formatDayTime } from '../utils/metrics'
import { useErrorToasts } from '../utils/useErrorToasts'

type LoadingKind = 'initial' | 'range' | 'refresh' | 'poll'
type SummaryTone = 'ok' | 'warning' | 'error' | 'neutral'

const auth = useAuthStore()
const errorToasts = useErrorToasts()
const range = ref<MetricsRange>('1h')
const data = ref<ResourceMetrics | null>(null)
const error = ref('')
const activeRequest = ref<LoadingKind | null>(null)
const refreshVersion = ref(0)

let mounted = false
let pollTimer: number | undefined
let requestSeq = 0
let controller: AbortController | null = null

const loading = computed(() => activeRequest.value !== null)
const showRefreshing = computed(
  () => activeRequest.value === 'range' || activeRequest.value === 'refresh',
)
const points = computed(() => data.value?.points ?? [])
const latest = computed(() => data.value?.latest ?? null)
const fans = computed(() => latest.value?.fans ?? [])
const presentFans = computed(() => fans.value.filter((fan) => fan.status !== 'not_present'))
const hasRangeData = computed(() =>
  points.value.some((point) => point.cpu !== null || point.ram !== null),
)
const hasAnyData = computed(() => hasRangeData.value || Boolean(latest.value))

const reasonMessages: Record<string, string> = {
  router_not_configured: 'Адрес роутера не указан.',
  snmp_not_configured: 'В настройках не заданы логин или пароль SNMP.',
  authentication_failed: 'SNMP-сервер отклонил логин или пароль.',
  timeout: 'Роутер не ответил на SNMP-запрос вовремя.',
  unreachable: 'Роутер недоступен по сети.',
  snmp_error: 'При получении данных по SNMP произошла ошибка.',
}

function reasonMessage(reason: string | null): string {
  return (
    (reason && reasonMessages[reason]) ||
    'Проверьте доступность роутера и параметры доступа к SNMP-серверу.'
  )
}

const emptyState = computed(() => {
  const collector = data.value?.collector
  const reason = collector?.reason ?? null
  if (collector?.status === 'not_configured' || collector?.status === 'error') {
    if (reason === 'snmp_not_configured') {
      return {
        icon: 'shield',
        title: 'SNMP не настроен',
        detail:
          'Укажите логин и пароль SNMP-сервера в настройках роутера. После сохранения сборщик начнёт собирать метрики автоматически.',
        settings: true,
        actionLabel: 'Настроить SNMP',
      }
    }
    if (reason === 'authentication_failed') {
      return {
        icon: 'shield',
        title: 'SNMP-сервер отклонил вход',
        detail:
          'Проверьте логин и пароль пользователя SNMP. Пользователь должен иметь доступ read-only, а в системе должен быть указан один пароль для аутентификации и шифрования.',
        settings: true,
        actionLabel: 'Проверить доступ',
      }
    }
    const lastAttempt = collector.last_attempt_at
      ? ` Последняя попытка: ${formatDayTime(collector.last_attempt_at)}.`
      : ''
    return {
      icon: 'router',
      title: 'Не удалось получить метрики',
      detail: `${reasonMessage(reason)}${lastAttempt}`,
      settings: true,
      actionLabel: 'Проверить настройки',
    }
  }
  return {
    icon: 'activity',
    title: 'Данные ещё не собраны',
    detail: `Сборщик опрашивает роутер каждые ${collector?.interval_seconds ?? 30} с. Показатели появятся после первого успешного ответа SNMP.`,
    settings: false,
    actionLabel: '',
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
    return { tone: 'neutral', icon: 'activity', title: 'Мониторинг', detail: 'Загружаем данные…' }
  }
  if (!current.router_address) {
    return {
      tone: 'neutral',
      icon: 'router',
      title: 'Адрес роутера не задан',
      detail: 'Укажите адрес ESR-3250 в настройках, чтобы начать сбор метрик.',
    }
  }
  if (!latest.value) {
    return {
      tone: current.collector.status === 'error' ? 'error' : 'neutral',
      icon: emptyState.value.icon,
      title: emptyState.value.title,
      detail: emptyState.value.detail,
    }
  }
  const lastMeasurement = formatDayTime(latest.value.t)
  // A single failed poll does not make the last fresh sample stale: keep the
  // dashboard calm until the collector actually falls behind.
  if (current.collector.stale) {
    const reason = current.collector.reason
      ? `${reasonMessage(current.collector.reason)} `
      : ''
    return {
      tone: 'warning',
      icon: 'alert-circle',
      title: 'Данные устарели',
      detail: `${reason}Последнее успешное измерение: ${lastMeasurement}.`,
    }
  }
  return {
    tone: 'ok',
    icon: 'shield-check',
    title: 'Данные актуальны',
    detail: `Последнее измерение: ${lastMeasurement} · обновление каждые ${current.collector.interval_seconds} с`,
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
    void loadMetrics('poll')
  }, seconds * 1000)
}

async function loadMetrics(kind: LoadingKind): Promise<void> {
  const requestedRange = range.value
  const seq = ++requestSeq
  controller?.abort()
  const nextController = new AbortController()
  controller = nextController
  activeRequest.value = kind
  if (kind === 'range' || kind === 'refresh') error.value = ''
  if (kind !== 'poll') errorToasts.resolve('metrics')

  try {
    const payload = await apiRequest<ResourceMetrics>(
      `/monitoring/metrics/?range=${encodeURIComponent(requestedRange)}`,
      { signal: nextController.signal },
    )
    if (!mounted || seq !== requestSeq) return
    data.value = payload
    range.value = payload.range
    error.value = ''
    refreshVersion.value += 1
    errorToasts.resolve('metrics')
  } catch (caught) {
    if (!mounted || seq !== requestSeq || nextController.signal.aborted) return
    const message = errorMessage(
      caught,
      'Не удалось загрузить метрики. Проверьте соединение и попробуйте ещё раз.',
    )
    error.value = message
    errorToasts.notify('metrics', message)
    if (data.value) range.value = data.value.range
  } finally {
    if (mounted && seq === requestSeq) {
      activeRequest.value = null
      controller = null
      schedulePoll()
    }
  }
}

function handlePortDescriptionSaved(portId: number, description: string): void {
  const port = data.value?.ports.find((item) => item.id === portId)
  if (port) port.custom_description = description
}

function selectRange(nextRange: MetricsRange): void {
  if (nextRange === range.value) return
  range.value = nextRange
  error.value = ''
  void loadMetrics('range')
}

function refreshNow(): void {
  if (loading.value) return
  void loadMetrics(data.value ? 'refresh' : 'initial')
}

function handleVisibilityChange(): void {
  if (document.visibilityState === 'visible' && mounted && !loading.value) {
    void loadMetrics('poll')
  }
}

onMounted(() => {
  mounted = true
  void loadMetrics('initial')
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onBeforeUnmount(() => {
  mounted = false
  requestSeq += 1
  controller?.abort()
  if (pollTimer !== undefined) window.clearTimeout(pollTimer)
  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>

<template>
  <div class="monitoring-page">
    <PageHeader title="Мониторинг">
      <template #actions>
        <button
          type="button"
          class="btn btn-secondary refresh-button"
          aria-label="Обновить данные мониторинга"
          :disabled="loading"
          @click="refreshNow"
        >
          <span v-if="loading" class="spinner spinner-sm" aria-hidden="true"></span>
          <AppIcon v-else name="refresh" :size="17" />
          <span>{{ activeRequest === 'refresh' ? 'Обновляем…' : 'Обновить' }}</span>
        </button>
      </template>
    </PageHeader>

    <section v-if="error && !data" class="monitor-empty is-error" role="alert">
      <span class="empty-icon" aria-hidden="true">
        <AppIcon name="alert-circle" :size="30" />
      </span>
      <h2>Не удалось загрузить метрики</h2>
      <p>{{ error }}</p>
      <button type="button" class="btn btn-primary" :disabled="loading" @click="refreshNow">
        <AppIcon name="refresh" :size="17" />
        Повторить
      </button>
    </section>

    <div v-else-if="!data" class="monitor-skeleton" role="status" aria-label="Загружаем метрики">
      <div class="skeleton-summary skeleton-shimmer"></div>
      <div class="skeleton-grid">
        <div class="skeleton-card skeleton-shimmer"></div>
        <div class="skeleton-card skeleton-shimmer"></div>
        <div class="skeleton-card skeleton-shimmer"></div>
      </div>
    </div>

    <template v-else>
      <div v-if="error" class="monitor-inline-error" role="alert">
        <AppIcon name="alert-circle" :size="18" />
        <span>{{ error }}</span>
        <button type="button" class="inline-retry" :disabled="loading" @click="refreshNow">
          Повторить
        </button>
      </div>

      <section class="monitor-summary" :class="`is-${overview.tone}`" aria-live="polite">
        <div class="summary-main">
          <span class="summary-icon" aria-hidden="true">
            <AppIcon :name="overview.icon" :size="21" />
          </span>
          <div class="summary-copy">
            <p class="summary-title">{{ overview.title }}</p>
            <p class="summary-detail">{{ overview.detail }}</p>
          </div>
        </div>

        <div v-if="data.router_address && hasAnyData" class="summary-controls">
          <div class="range-tabs" role="group" aria-label="Период отображения">
            <button
              v-for="option in METRICS_RANGES"
              :key="option.key"
              type="button"
              class="range-tab"
              :class="{ 'is-active': range === option.key }"
              :aria-pressed="range === option.key"
              @click="selectRange(option.key)"
            >
              {{ option.label }}
            </button>
          </div>
          <span class="auto-refresh-note">
            <span class="auto-refresh-dot" aria-hidden="true"></span>
            каждые {{ data.collector.interval_seconds }} с
          </span>
        </div>
      </section>

      <section v-if="!data.router_address" class="monitor-empty">
        <span class="empty-icon" aria-hidden="true">
          <AppIcon name="router" :size="30" />
        </span>
        <h2>Адрес роутера не задан</h2>
        <p>
          Укажите адрес Eltex ESR-3250 в настройках роутера — после этого сборщик начнёт
          собирать метрики загрузки CPU и RAM, а также температуры процессора.
        </p>
        <RouterLink v-if="auth.isAdmin" :to="{ name: 'settings-router' }" class="btn btn-primary">
          <AppIcon name="settings" :size="17" />
          Перейти в настройки
        </RouterLink>
      </section>

      <section v-else-if="!hasAnyData" class="monitor-empty">
        <span class="empty-icon" aria-hidden="true">
          <AppIcon :name="emptyState.icon" :size="30" />
        </span>
        <h2>{{ emptyState.title }}</h2>
        <p>{{ emptyState.detail }}</p>
        <RouterLink
          v-if="emptyState.settings && auth.isAdmin"
          :to="{ name: 'settings-router' }"
          class="btn btn-primary"
        >
          <AppIcon name="settings" :size="17" />
          {{ emptyState.actionLabel }}
        </RouterLink>
      </section>

      <section v-else-if="!hasRangeData" class="monitor-empty">
        <span class="empty-icon" aria-hidden="true">
          <AppIcon name="activity" :size="30" />
        </span>
        <h2>За выбранный период данных нет</h2>
        <p>
          Последнее измерение: {{ formatDayTime(latest?.t) }}. Выберите больший период или
          обновите данные — графики появятся после первых успешных измерений.
        </p>
      </section>

      <div v-else class="metrics-grid">
        <ResourceChartCard
          kind="cpu"
          title="Загрузка CPU"
          :points="points"
          :latest="latest"
          :range="data.range"
          :from="data.from"
          :to="data.to"
          :refreshing="showRefreshing"
        />
        <ResourceChartCard
          kind="ram"
          title="Использование RAM"
          :points="points"
          :latest="latest"
          :range="data.range"
          :from="data.from"
          :to="data.to"
          :refreshing="showRefreshing"
        />
        <ResourceChartCard
          kind="cpu_temperature"
          title="Температура CPU"
          :points="points"
          :latest="latest"
          :range="data.range"
          :from="data.from"
          :to="data.to"
          :refreshing="showRefreshing"
        />

        <section v-if="hasAnyData" class="fans-section" aria-labelledby="fans-title">
          <header class="fans-header">
            <div class="fans-heading">
              <span class="fans-icon" aria-hidden="true">
                <AppIcon name="fan" :size="21" />
              </span>
              <div>
                <h2 id="fans-title">Вентиляторы</h2>
              </div>
            </div>
            <p class="fans-meta">
              <template v-if="presentFans.length">
                Установлено: {{ presentFans.length }} · данные на {{ formatDayTime(latest?.t) }}
              </template>
              <template v-else>Опрос каждые {{ data.collector.interval_seconds }} с</template>
            </p>
          </header>

          <FanStatusPanel v-if="presentFans.length" :fans="presentFans" />
          <p v-else class="fans-empty">
            {{
              fans.length === 0
                ? 'Статусы вентиляторов появятся после следующего опроса роутера.'
                : 'Установленные вентиляторы не обнаружены.'
            }}
          </p>
        </section>
      </div>

      <NetworkPortsPanel
        v-if="data.router_address && (hasAnyData || data.ports.length > 0)"
        :ports="data.ports"
        :collector="data.ports_collector"
        :router-address="data.router_address"
        :loading="loading"
        :refresh-token="refreshVersion"
        @retry="refreshNow"
        @description-saved="handlePortDescriptionSaved"
      />
    </template>
  </div>
</template>

<style scoped>
.monitoring-page {
  min-width: 0;
}

.refresh-button {
  min-width: 122px;
}

.monitor-summary {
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

.monitor-summary.is-ok {
  --overview-color: var(--success);
  --overview-soft: var(--success-soft);
  --overview-border: var(--success-border);
}

.monitor-summary.is-warning {
  --overview-color: var(--warning);
  --overview-soft: var(--warning-soft);
  --overview-border: var(--warning-border);
}

.monitor-summary.is-error {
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
  align-items: center;
  flex-wrap: wrap;
  gap: 12px 14px;
}

.range-tabs {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
}

.range-tab {
  min-height: 32px;
  padding: 5px 11px;
  border-radius: 9px;
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease),
    box-shadow var(--dur) var(--ease);
}

.range-tab:hover {
  color: var(--text);
}

.range-tab.is-active {
  background: var(--surface);
  color: var(--accent-text);
  box-shadow: var(--shadow-xs);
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

.metrics-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: stretch;
  gap: 20px;
  margin-top: 20px;
}

.fans-section {
  position: relative;
  min-width: 0;
  margin-top: 0;
  padding: 18px 22px 16px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background:
    radial-gradient(460px 220px at 100% 0%, rgb(var(--accent-rgb) / 0.06), transparent 72%),
    var(--surface);
  box-shadow: var(--shadow-sm);
}

.fans-section::before {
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

.fans-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
}

.fans-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.fans-icon {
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

.fans-heading h2 {
  color: var(--text);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.35;
}

.fans-meta {
  flex: none;
  padding-top: 4px;
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.45;
}

.fans-empty {
  margin-top: 18px;
  padding: 18px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 13px;
  line-height: 1.55;
  text-align: center;
}

.monitor-inline-error {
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

.monitor-inline-error span {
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

.monitor-empty {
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

.monitor-empty.is-error {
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

.monitor-empty.is-error .empty-icon {
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger-text);
}

.monitor-empty h2 {
  margin-top: 18px;
  color: var(--text);
  font-size: clamp(19px, 2.2vw, 24px);
  font-weight: 700;
  letter-spacing: -0.025em;
  line-height: 1.25;
}

.monitor-empty p {
  max-width: 440px;
  margin-top: 9px;
  color: var(--text-2);
  font-size: 13.5px;
  line-height: 1.65;
}

.monitor-empty .btn {
  margin-top: 22px;
}

.monitor-skeleton .skeleton-summary {
  height: 78px;
  border-radius: var(--radius-lg);
}

.skeleton-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
  margin-top: 20px;
}

.skeleton-card {
  height: 368px;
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
  animation: monitoring-shimmer 1.5s ease infinite;
}

@keyframes monitoring-shimmer {
  from {
    background-position: 100% 0;
  }
  to {
    background-position: 0% 0;
  }
}

@media (max-width: 1040px) {
  .metrics-grid,
  .skeleton-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .skeleton-card {
    height: 350px;
  }
}

@media (max-width: 720px) {
  .monitor-summary {
    align-items: flex-start;
    padding: 15px 16px;
  }

  .summary-controls {
    width: 100%;
    justify-content: space-between;
  }

  .range-tabs {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    width: 100%;
  }

  .range-tab {
    min-height: 34px;
    padding: 5px 6px;
    font-size: 11.5px;
  }

  .auto-refresh-note {
    margin-left: 2px;
  }

  .metrics-grid,
  .skeleton-grid {
    gap: 16px;
    margin-top: 16px;
  }

  .fans-section {
    margin-top: 0;
    padding: 18px 16px 16px;
    border-radius: var(--radius-lg);
  }

  .fans-section::before {
    left: 16px;
  }

  .fans-meta {
    padding-top: 0;
  }

  .monitor-empty {
    margin-top: 16px;
    border-radius: var(--radius-lg);
  }

  .monitor-inline-error {
    align-items: flex-start;
    flex-wrap: wrap;
  }
}

@media (prefers-reduced-motion: reduce) {
  .skeleton-shimmer {
    animation: none;
  }
}
</style>
