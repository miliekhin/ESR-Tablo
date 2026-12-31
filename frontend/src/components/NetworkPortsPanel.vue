<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { apiRequest, errorMessage, fieldErrors } from '../api/http'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'
import type { NetworkPortSnapshot, NetworkPortsCollectorInfo } from '../types'
import { formatDayTime, formatPercent } from '../utils/metrics'
import {
  describePortStatus,
  formatBitRate,
  formatDataVolume,
  formatLinkSpeed,
  isPortWithoutLink,
  portCustomDescription,
  portDisplayName,
  portUtilizationWidth,
} from '../utils/network'
import { asTooltipText } from '../utils/tooltipText'
import AppIcon from './AppIcon.vue'
import PortTrafficPanel from './PortTrafficPanel.vue'

type EmptyTone = 'neutral' | 'warning' | 'error'

const props = defineProps<{
  ports: NetworkPortSnapshot[]
  collector: NetworkPortsCollectorInfo
  routerAddress: string
  loading?: boolean
  refreshToken?: number
}>()

const emit = defineEmits<{
  retry: []
  'description-saved': [portId: number, description: string]
}>()

const auth = useAuthStore()
const toast = useToastStore()
const expandedPortId = ref<number | null>(null)
const showDisconnectedPorts = ref(false)
const editingPortId = ref<number | null>(null)
const descriptionDraft = ref('')
const descriptionError = ref('')
const savingDescriptionId = ref<number | null>(null)
const countFormatter = new Intl.NumberFormat('ru-RU')

const reasonMessages: Record<string, string> = {
  router_not_configured: 'Адрес роутера не указан.',
  snmp_not_configured: 'В настройках не заданы логин или пароль SNMP.',
  authentication_failed: 'SNMP-сервер отклонил логин или пароль.',
  timeout: 'Роутер не ответил на SNMP-запрос вовремя.',
  unreachable: 'Роутер недоступен по сети.',
  snmp_error: 'При получении данных по SNMP произошла ошибка.',
  ports_storage_error: 'Не удалось сохранить данные сетевых портов.',
}

const sortedPorts = computed(() =>
  [...props.ports].sort((left, right) => left.if_index - right.if_index || left.id - right.id),
)
const portsById = computed(() => new Map(sortedPorts.value.map((port) => [port.id, port])))
const disconnectedPortsCount = computed(
  () => sortedPorts.value.filter(isPortWithoutLink).length,
)
const visiblePorts = computed(() =>
  showDisconnectedPorts.value
    ? sortedPorts.value
    : sortedPorts.value.filter((port) => !isPortWithoutLink(port)),
)
const connectedCount = computed(
  () => sortedPorts.value.filter((port) => describePortStatus(port).tone === 'up').length,
)

const lastUpdated = computed(() => {
  if (props.collector.last_success_at) return formatDayTime(props.collector.last_success_at)
  const latest = sortedPorts.value.reduce<string | null>(
    (current, port) => (!current || port.updated_at > current ? port.updated_at : current),
    null,
  )
  return latest ? formatDayTime(latest) : '—'
})

function reasonMessage(reason: string | null): string {
  return (
    (reason && reasonMessages[reason]) ||
    'Проверьте доступность роутера и параметры доступа к SNMP-серверу.'
  )
}

const emptyState = computed<{
  icon: string
  title: string
  detail: string
  tone: EmptyTone
  settings: boolean
  retry: boolean
}>(() => {
  const collector = props.collector
  if (!props.routerAddress) {
    return {
      icon: 'router',
      title: 'Адрес роутера не задан',
      detail:
        'Укажите адрес ESR-3250 в настройках роутера — после этого начнётся сбор данных о сетевых портах.',
      tone: 'neutral',
      settings: true,
      retry: false,
    }
  }
  if (collector.status === 'not_configured') {
    if (collector.reason === 'snmp_not_configured') {
      return {
        icon: 'shield',
        title: 'SNMP не настроен',
        detail:
          'Укажите логин и пароль SNMP-сервера в настройках роутера. После сохранения сбор данных о портах начнётся автоматически.',
        tone: 'neutral',
        settings: true,
        retry: false,
      }
    }
    return {
      icon: 'ethernet',
      title: 'Сбор данных о портах не настроен',
      detail: 'Проверьте адрес роутера и параметры SNMP-сервера в настройках.',
      tone: 'neutral',
      settings: true,
      retry: false,
    }
  }
  if (collector.status === 'error') {
    const attempt = collector.last_attempt_at
      ? ` Последняя попытка: ${formatDayTime(collector.last_attempt_at)}.`
      : ''
    return {
      icon: 'alert-circle',
      title: 'Не удалось получить данные о портах',
      detail: `${reasonMessage(collector.reason)}${attempt}`,
      tone: 'error',
      settings:
        collector.reason === 'authentication_failed' ||
        collector.reason === 'snmp_not_configured' ||
        collector.reason === 'router_not_configured',
      retry: true,
    }
  }
  if (collector.status === 'unknown') {
    return {
      icon: 'ethernet',
      title: 'Данные о портах ещё не собраны',
      detail: `Сборщик опрашивает роутер каждые ${collector.interval_seconds} с. Список портов появится после первого успешного SNMP-опроса.`,
      tone: 'neutral',
      settings: false,
      retry: false,
    }
  }
  if (collector.stale) {
    return {
      icon: 'clock',
      title: 'Данные о портах устарели',
      detail: `Последнее успешное обновление: ${lastUpdated.value}. Обновите данные или проверьте доступность роутера.`,
      tone: 'warning',
      settings: false,
      retry: true,
    }
  }
  return {
    icon: 'ethernet',
    title: 'Сетевые порты не обнаружены',
    detail: 'При последнем опросе роутер не вернул физические сетевые интерфейсы.',
    tone: 'neutral',
    settings: false,
    retry: true,
  }
})

const stateBanner = computed<{ tone: 'warning' | 'error'; icon: string; text: string } | null>(
  () => {
    if (sortedPorts.value.length === 0) return null
    if (props.collector.status === 'error') {
      return {
        tone: 'warning',
        icon: 'alert-circle',
        text: `Не удалось обновить данные портов: ${reasonMessage(props.collector.reason)} Показаны последние полученные данные${lastUpdated.value !== '—' ? ` на ${lastUpdated.value}` : ''}.`,
      }
    }
    if (props.collector.stale) {
      return {
        tone: 'warning',
        icon: 'alert-circle',
        text: `Данные о портах устарели. Последнее успешное обновление: ${lastUpdated.value}.`,
      }
    }
    return null
  },
)

function isExpanded(portId: number): boolean {
  return expandedPortId.value === portId
}

function togglePort(portId: number): void {
  expandedPortId.value = expandedPortId.value === portId ? null : portId
}

function expandLabel(port: NetworkPortSnapshot): string {
  const action = isExpanded(port.id) ? 'Скрыть' : 'Показать'
  return `${action} график скорости порта ${portDisplayName(port)}`
}

function totalErrors(port: NetworkPortSnapshot): number {
  return (port.rx_errors ?? 0) + (port.tx_errors ?? 0)
}

function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return countFormatter.format(value)
}

function formatDeltaErrors(port: NetworkPortSnapshot): string {
  const rx = port.rx_errors_delta
  const tx = port.tx_errors_delta
  if (!rx && !tx) return ''
  return `Ошибок за последний опрос: RX ${formatCount(rx)} · TX ${formatCount(tx)}`
}

function descriptionInputId(portId: number): string {
  return `port-description-input-${portId}`
}

function descriptionEditId(portId: number): string {
  return `port-description-edit-${portId}`
}

interface PortCellTooltip {
  text: string
  left: number
  top: number
}

const portTooltip = ref<PortCellTooltip | null>(null)
const portTooltipEl = ref<HTMLElement | null>(null)
let portTooltipCell: HTMLElement | null = null

function hidePortTooltip(): void {
  portTooltipCell = null
  portTooltip.value = null
}

function isPortCellTruncated(cell: HTMLElement): boolean {
  if (cell.querySelector('input, textarea, select')) return false

  for (const element of cell.querySelectorAll<HTMLElement>('*')) {
    const style = window.getComputedStyle(element)
    if (style.display === 'none' || style.visibility === 'hidden') continue

    const clipsText =
      style.overflowX === 'hidden' ||
      style.overflowX === 'clip' ||
      style.textOverflow === 'ellipsis'
    if (clipsText && element.scrollWidth > element.clientWidth + 1) return true
    if (
      !clipsText &&
      style.whiteSpace === 'nowrap' &&
      element.getBoundingClientRect().width > cell.clientWidth + 1
    ) {
      return true
    }

    if (element.matches('.port-status') && element.getBoundingClientRect().width > cell.clientWidth + 1) {
      return true
    }
  }

  return false
}

function portCellTooltipText(cell: HTMLElement, port: NetworkPortSnapshot): string {
  const text = cell.innerText
    .replace(/\u00a0/g, ' ')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .join('\n')
  const tooltipText = asTooltipText(text)

  if (!cell.classList.contains('port-volume')) return tooltipText
  const deltaErrors = formatDeltaErrors(port)
  return deltaErrors ? `${tooltipText}\n${asTooltipText(deltaErrors)}` : tooltipText
}

function positionPortTooltip(event: PointerEvent): void {
  if (!portTooltip.value) return

  const width = portTooltipEl.value?.offsetWidth ?? 0
  const height = portTooltipEl.value?.offsetHeight ?? 0
  const gap = 16
  const margin = 12
  let left = event.clientX + gap
  if (left + width > window.innerWidth - margin) left = event.clientX - width - gap
  let top = event.clientY + gap + 2
  if (top + height > window.innerHeight - margin) top = event.clientY - height - gap

  portTooltip.value.left = Math.min(Math.max(margin, left), Math.max(margin, window.innerWidth - width - margin))
  portTooltip.value.top = Math.min(Math.max(margin, top), Math.max(margin, window.innerHeight - height - margin))
}

function handlePortsPointerMove(event: PointerEvent): void {
  if (event.pointerType === 'touch' || event.buttons !== 0) {
    hidePortTooltip()
    return
  }

  const target = event.target instanceof Element ? event.target : null
  const cell = target?.closest<HTMLElement>('.port-cell')
  if (!cell || cell.closest('.port-description-editor')) {
    hidePortTooltip()
    return
  }

  const row = cell.closest<HTMLElement>('.port-row')
  const port = row?.dataset.portId ? portsById.value.get(Number(row.dataset.portId)) : undefined
  if (!port || !isPortCellTruncated(cell)) {
    hidePortTooltip()
    return
  }

  const text = portCellTooltipText(cell, port)
  if (!text) {
    hidePortTooltip()
    return
  }

  if (portTooltipCell === cell) {
    positionPortTooltip(event)
    return
  }

  portTooltipCell = cell
  portTooltip.value = { text, left: event.clientX + 16, top: event.clientY + 18 }
  void nextTick(() => {
    if (portTooltipCell === cell) positionPortTooltip(event)
  })
}

onMounted(() => {
  window.addEventListener('resize', hidePortTooltip)
  window.addEventListener('scroll', hidePortTooltip, true)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', hidePortTooltip)
  window.removeEventListener('scroll', hidePortTooltip, true)
})

function resetDescriptionEditor(): void {
  editingPortId.value = null
  descriptionDraft.value = ''
  descriptionError.value = ''
}

function restoreDescriptionFocus(portId: number): void {
  void nextTick(() => document.getElementById(descriptionEditId(portId))?.focus())
}

function startDescriptionEdit(port: NetworkPortSnapshot): void {
  if (!auth.isAdmin || savingDescriptionId.value !== null) return
  editingPortId.value = port.id
  descriptionDraft.value = portCustomDescription(port)
  descriptionError.value = ''
  void nextTick(() => {
    const input = document.getElementById(descriptionInputId(port.id)) as HTMLInputElement | null
    input?.focus()
    input?.select()
  })
}

function cancelDescriptionEdit(): void {
  if (savingDescriptionId.value !== null) return
  const portId = editingPortId.value
  resetDescriptionEditor()
  if (portId !== null) restoreDescriptionFocus(portId)
}

async function saveDescription(port: NetworkPortSnapshot): Promise<void> {
  if (savingDescriptionId.value !== null || editingPortId.value !== port.id) return
  const nextDescription = descriptionDraft.value.trim()
  if (nextDescription.length > 255) {
    descriptionError.value = 'Описание порта не должно превышать 255 символов.'
    return
  }
  if (nextDescription === portCustomDescription(port)) {
    cancelDescriptionEdit()
    return
  }

  savingDescriptionId.value = port.id
  descriptionError.value = ''
  try {
    const response = await apiRequest<{
      port: { id: number; custom_description: string }
    }>(`/monitoring/ports/${port.id}/`, {
      method: 'PATCH',
      body: { custom_description: nextDescription },
    })
    const savedDescription = response.port.custom_description
    emit('description-saved', port.id, savedDescription)
    savingDescriptionId.value = null
    resetDescriptionEditor()
    toast.success(`Описание порта ${portDisplayName(port)} сохранено.`)
    restoreDescriptionFocus(port.id)
  } catch (error) {
    savingDescriptionId.value = null
    const message =
      fieldErrors(error).custom_description ||
      errorMessage(error, 'Не удалось сохранить описание порта. Попробуйте ещё раз.')
    descriptionError.value = message
    toast.error(message)
    void nextTick(() => {
      const input = document.getElementById(descriptionInputId(port.id)) as HTMLInputElement | null
      input?.focus()
    })
  }
}

function utilizationClass(port: NetworkPortSnapshot): 'is-high' | '' {
  return port.utilization_percent !== null && port.utilization_percent >= 75 ? 'is-high' : ''
}

watch(
  visiblePorts,
  (nextPorts) => {
    hidePortTooltip()
    if (
      expandedPortId.value !== null &&
      !nextPorts.some((port) => port.id === expandedPortId.value)
    ) {
      expandedPortId.value = null
    }
    if (
      editingPortId.value !== null &&
      savingDescriptionId.value === null &&
      !nextPorts.some((port) => port.id === editingPortId.value)
    ) {
      resetDescriptionEditor()
    }
  },
)
</script>

<template>
  <section
    class="ports-section"
    aria-labelledby="network-ports-title"
    :aria-busy="loading"
  >
    <header class="ports-header">
      <div class="ports-heading">
        <span class="ports-icon" aria-hidden="true">
          <AppIcon name="ethernet" :size="21" />
        </span>
        <div>
          <h2 id="network-ports-title">Сетевые порты</h2>
          <p class="ports-meta">
            <span v-if="loading" class="spinner spinner-sm ports-spinner" aria-hidden="true"></span>
            <template v-if="sortedPorts.length">
              Подключено: {{ connectedCount }} из {{ sortedPorts.length }} · данные на {{ lastUpdated }}
            </template>
            <template v-else>Опрос каждые {{ collector.interval_seconds }} с</template>
          </p>
        </div>
      </div>
      <div class="ports-header-aside">
        <template v-if="sortedPorts.length">
          <label class="ports-filter ports-filter-header">
            <input
              v-model="showDisconnectedPorts"
              type="checkbox"
              aria-controls="network-ports-list"
            />
            <span>Показывать отключенные порты</span>
          </label>
          <span
            v-if="!showDisconnectedPorts && disconnectedPortsCount"
            class="ports-filter-summary"
          >
            Скрыто портов без связи: {{ disconnectedPortsCount }}
          </span>
        </template>
      </div>
    </header>

    <div
      v-if="stateBanner"
      class="ports-banner"
      :class="`is-${stateBanner.tone}`"
      role="status"
    >
      <AppIcon :name="stateBanner.icon" :size="17" />
      <span>{{ stateBanner.text }}</span>
    </div>

    <div v-if="!sortedPorts.length" class="ports-empty" :class="`is-${emptyState.tone}`" role="status">
      <span class="ports-empty-icon" aria-hidden="true">
        <AppIcon :name="emptyState.icon" :size="24" />
      </span>
      <div class="ports-empty-copy">
        <h3>{{ emptyState.title }}</h3>
        <p>{{ emptyState.detail }}</p>
      </div>
      <div v-if="(emptyState.settings && auth.isAdmin) || emptyState.retry" class="ports-empty-actions">
        <RouterLink
          v-if="emptyState.settings && auth.isAdmin"
          :to="{ name: 'settings-router' }"
          class="btn btn-secondary"
        >
          <AppIcon name="settings" :size="16" />
          Проверить настройки
        </RouterLink>
        <button
          v-if="emptyState.retry"
          type="button"
          class="btn btn-secondary"
          :disabled="loading"
          @click="emit('retry')"
        >
          <span v-if="loading" class="spinner spinner-sm" aria-hidden="true"></span>
          <AppIcon v-else name="refresh" :size="16" />
          Повторить
        </button>
      </div>
    </div>

    <div
      v-else-if="!visiblePorts.length"
      class="ports-filter-empty"
      role="status"
    >
      <span class="ports-filter-empty-icon" aria-hidden="true">
        <AppIcon name="ethernet" :size="19" />
      </span>
      <div>
        <h3>Все порты без связи</h3>
        <p>Установите флажок «Показывать отключенные порты», чтобы увидеть их список.</p>
      </div>
    </div>

    <div
      v-else
      id="network-ports-list"
      class="ports-table"
      :class="{ 'is-refreshing': loading }"
      role="table"
      aria-label="Сетевые порты роутера"
      @pointermove="handlePortsPointerMove"
      @pointerleave="hidePortTooltip"
      @pointerdown="hidePortTooltip"
    >
      <div class="ports-table-head" role="row">
        <span role="columnheader">Порт</span>
        <span role="columnheader">Описание порта</span>
        <span role="columnheader">Статус</span>
        <span role="columnheader">Скорость</span>
        <span role="columnheader">Загрузка канала</span>
        <span role="columnheader">Трафик сейчас</span>
        <span role="columnheader">Объём и ошибки</span>
        <span class="sr-only" role="columnheader">График</span>
      </div>

      <div class="ports-list" role="rowgroup">
        <div
          v-for="port in visiblePorts"
          :key="port.id"
          class="port-item"
          :class="{ 'is-open': isExpanded(port.id) }"
          role="rowgroup"
        >
          <div class="port-row" role="row" :data-port-id="port.id">
            <div class="port-cell port-identity" role="cell">
              <span class="port-row-icon" aria-hidden="true">
                <AppIcon name="ethernet" :size="18" />
              </span>
              <span class="port-identity-copy">
                <span class="port-row-name">{{ portDisplayName(port) }}</span>
                <span class="port-row-desc">ifIndex {{ port.if_index }}</span>
              </span>
            </div>

            <div class="port-cell port-description" role="cell" data-label="Описание порта">
              <template v-if="editingPortId === port.id">
                <div
                  class="port-description-editor"
                  :class="{ 'has-error': Boolean(descriptionError) }"
                >
                  <input
                    :id="descriptionInputId(port.id)"
                    v-model="descriptionDraft"
                    class="port-description-input"
                    type="text"
                    maxlength="255"
                    autocomplete="off"
                    placeholder="Введите описание"
                    :aria-label="`Описание порта ${portDisplayName(port)}`"
                    :aria-invalid="Boolean(descriptionError)"
                    :aria-describedby="
                      descriptionError ? `port-description-error-${port.id}` : undefined
                    "
                    :disabled="savingDescriptionId === port.id"
                    @input="descriptionError = ''"
                    @keydown.enter.prevent="saveDescription(port)"
                    @keydown.esc.prevent="cancelDescriptionEdit"
                  />
                  <button
                    type="button"
                    class="port-description-action is-save"
                    :aria-label="`Сохранить описание порта ${portDisplayName(port)}`"
                    :disabled="savingDescriptionId === port.id"
                    @mousedown.prevent
                    @click="saveDescription(port)"
                  >
                    <span
                      v-if="savingDescriptionId === port.id"
                      class="spinner spinner-sm"
                      aria-hidden="true"
                    ></span>
                    <AppIcon v-else name="check" :size="14" />
                  </button>
                  <button
                    type="button"
                    class="port-description-action is-cancel"
                    :aria-label="`Отменить описание порта ${portDisplayName(port)}`"
                    :disabled="savingDescriptionId === port.id"
                    @mousedown.prevent
                    @click="cancelDescriptionEdit"
                  >
                    <AppIcon name="close" :size="14" />
                  </button>
                </div>
                <p
                  v-if="descriptionError"
                  :id="`port-description-error-${port.id}`"
                  class="port-description-error"
                  role="alert"
                >
                  {{ descriptionError }}
                </p>
              </template>
              <button
                v-else-if="auth.isAdmin"
                :id="descriptionEditId(port.id)"
                type="button"
                class="port-description-edit"
                :class="{ 'is-empty': !portCustomDescription(port) }"
                :aria-label="`Редактировать описание порта ${portDisplayName(port)}`"
                @click="startDescriptionEdit(port)"
              >
                <span class="port-description-value">
                  {{ portCustomDescription(port) || 'Добавить описание' }}
                </span>
                <AppIcon name="edit" :size="13" />
              </button>
              <span
                v-else
                class="port-description-value"
                :class="{ 'is-empty': !portCustomDescription(port) }"
              >
                {{ portCustomDescription(port) || '—' }}
              </span>
            </div>

            <div class="port-cell port-status-cell" role="cell" data-label="Статус">
              <span class="port-status" :class="`is-${describePortStatus(port).tone}`">
                <span class="port-status-dot" aria-hidden="true"></span>
                {{ describePortStatus(port).label }}
              </span>
            </div>

            <div class="port-cell port-link" role="cell" data-label="Скорость">
              <span class="port-link-speed">{{ formatLinkSpeed(port.speed_mbps) }}</span>
            </div>

            <div class="port-cell port-utilization" role="cell" data-label="Загрузка канала">
              <span class="port-util-value">{{ formatPercent(port.utilization_percent) }}</span>
              <span class="port-util-track" aria-hidden="true">
                <span
                  class="port-util-fill"
                  :class="utilizationClass(port)"
                  :style="{ width: `${portUtilizationWidth(port.utilization_percent)}%` }"
                ></span>
              </span>
              <span class="port-util-split">
                RX {{ formatPercent(port.rx_utilization_percent) }} · TX
                {{ formatPercent(port.tx_utilization_percent) }}
              </span>
            </div>

            <div class="port-cell port-rates" role="cell" data-label="Трафик сейчас">
              <span class="port-rate">
                <span class="port-rate-arrow is-rx" aria-hidden="true">↓</span>
                <span class="port-rate-label">RX</span>
                <strong>{{ formatBitRate(port.rx_bps) }}</strong>
              </span>
              <span class="port-rate">
                <span class="port-rate-arrow is-tx" aria-hidden="true">↑</span>
                <span class="port-rate-label">TX</span>
                <strong>{{ formatBitRate(port.tx_bps) }}</strong>
              </span>
            </div>

            <div class="port-cell port-volume" role="cell" data-label="Объём и ошибки">
              <span class="port-volume-line">
                За опрос: RX {{ formatDataVolume(port.rx_bytes_delta) }} · TX
                {{ formatDataVolume(port.tx_bytes_delta) }}
              </span>
              <span
                class="port-errors"
                :class="{ 'has-errors': totalErrors(port) > 0 }"
              >
                Ошибки RX/TX: {{ formatCount(port.rx_errors) }} /
                {{ formatCount(port.tx_errors) }}
              </span>
            </div>

            <button
              type="button"
              class="port-expand"
              :class="{ 'is-open': isExpanded(port.id) }"
              :aria-expanded="isExpanded(port.id)"
              :aria-controls="`port-traffic-${port.id}`"
              :aria-label="expandLabel(port)"
              @click="togglePort(port.id)"
            >
              <AppIcon :name="isExpanded(port.id) ? 'chevron-up' : 'chevron-down'" :size="17" />
            </button>
          </div>

          <div v-if="isExpanded(port.id)" class="port-detail">
            <PortTrafficPanel :port="port" :refresh-token="refreshToken" />
          </div>
        </div>
      </div>
    </div>

    <Teleport to="body">
      <div
        v-if="portTooltip"
        ref="portTooltipEl"
        class="port-cell-tooltip"
        role="tooltip"
        :style="{ left: `${portTooltip.left}px`, top: `${portTooltip.top}px` }"
      >
        {{ portTooltip.text }}
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.ports-section {
  position: relative;
  min-width: 0;
  margin-top: 20px;
  padding: 18px 22px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background:
    radial-gradient(460px 220px at 100% 0%, rgb(var(--accent-rgb) / 0.06), transparent 72%),
    var(--surface);
  box-shadow: var(--shadow-sm);
}

.ports-section::before {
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

.ports-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
}

.ports-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.ports-icon {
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

.ports-heading h2 {
  color: var(--text);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.35;
}

.ports-meta {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-start;
  gap: 5px 8px;
  padding-top: 3px;
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.45;
  text-align: left;
}

.ports-header-aside {
  display: flex;
  align-items: flex-end;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
}

.ports-spinner {
  color: var(--accent);
}

.ports-filter {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  padding: 6px 11px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.35;
  cursor: pointer;
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease);
}

.ports-filter:hover {
  border-color: var(--accent-border);
  background: var(--accent-soft);
}

.ports-filter:has(input:focus-visible) {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.ports-filter input {
  width: 16px;
  height: 16px;
  flex: none;
  margin: 0;
  accent-color: var(--accent);
  cursor: pointer;
}

.ports-filter-summary {
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.4;
  text-align: right;
}

.ports-filter-empty {
  display: flex;
  align-items: center;
  gap: 11px;
  margin-top: 13px;
  padding: 14px 16px;
  border: 1px dashed var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
}

.ports-filter-empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  color: var(--text-3);
}

.ports-filter-empty h3 {
  color: var(--text);
  font-size: 13px;
  font-weight: 700;
  line-height: 1.4;
}

.ports-filter-empty p {
  margin-top: 2px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.5;
}

.ports-banner {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 14px;
  padding: 10px 12px;
  border: 1px solid var(--warning-border);
  border-radius: var(--radius-md);
  background: var(--warning-soft);
  color: var(--warning);
  font-size: 12px;
  line-height: 1.5;
}

.ports-banner span {
  min-width: 0;
}

.ports-empty {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px 14px;
  margin-top: 16px;
  padding: 18px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
}

.ports-empty.is-error {
  border-color: var(--danger-border);
  background: var(--danger-soft);
}

.ports-empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  flex: none;
  border-radius: 13px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.ports-empty.is-error .ports-empty-icon {
  background: var(--danger-soft);
  color: var(--danger-text);
}

.ports-empty.is-warning .ports-empty-icon {
  background: var(--warning-soft);
  color: var(--warning);
}

.ports-empty-copy {
  flex: 1 1 260px;
  min-width: 0;
}

.ports-empty-copy h3 {
  color: var(--text);
  font-size: 13.5px;
  font-weight: 700;
  line-height: 1.4;
}

.ports-empty-copy p {
  margin-top: 3px;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.55;
}

.ports-empty-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.ports-empty-actions .btn {
  min-height: 34px;
  padding: 6px 12px;
  font-size: 12px;
}

.ports-table {
  --ports-columns: minmax(95px, 1fr) minmax(140px, 1fr) 88px 72px minmax(90px, .4fr) minmax(105px, 0fr) minmax(175px, 0fr) 34px;

  margin-top: 14px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  transition: opacity var(--dur) var(--ease);
}

.ports-table.is-refreshing .ports-list {
  opacity: 0.7;
}

.ports-table-head {
  display: grid;
  grid-template-columns: var(--ports-columns);
  align-items: center;
  column-gap: 8px;
  padding: 9px 16px;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 650;
  letter-spacing: 0.055em;
  line-height: 1.35;
  text-transform: uppercase;
}

.ports-list {
  transition: opacity var(--dur) var(--ease);
}

.port-item {
  border-top: 1px solid var(--border);
}

.port-item:first-child {
  border-top: 0;
}

.port-row {
  display: grid;
  grid-template-columns: var(--ports-columns);
  align-items: center;
  column-gap: 8px;
  padding: 10px 16px;
  transition: background-color var(--dur) var(--ease);
}

.port-row:hover,
.port-item.is-open > .port-row {
  background: var(--surface-2);
}

.port-cell {
  min-width: 0;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.4;
}

.port-identity {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.port-row-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-2);
  color: var(--text-2);
}

.port-identity-copy {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.port-row-name {
  overflow: hidden;
  color: var(--text);
  font-size: 13px;
  font-weight: 700;
  line-height: 1.38;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.port-row-desc {
  overflow: hidden;
  margin-top: 1px;
  color: var(--text-3);
  font-size: 11px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.port-description {
  display: flex;
  align-items: stretch;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.port-description-value {
  display: block;
  overflow: hidden;
  color: var(--text-2);
  font-size: 12px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.port-description-value.is-empty {
  color: var(--text-3);
  font-style: italic;
}

.port-description-edit {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-width: 0;
  min-height: 32px;
  padding: 4px 6px;
  margin: -4px -6px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--text-2);
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.port-description-edit .port-description-value {
  flex: 1 1 auto;
  min-width: 0;
}

.port-description-edit svg {
  flex: none;
  color: var(--text-3);
  transition: color var(--dur) var(--ease);
}

.port-description-edit:hover {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.port-description-edit:hover svg {
  color: var(--accent-text);
}

.port-description-edit:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.port-description-editor {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.port-description-input {
  width: 100%;
  min-width: 0;
  height: 32px;
  padding: 5px 8px;
  border: 1px solid var(--accent-border);
  border-radius: 8px;
  outline: 0;
  background: var(--surface);
  color: var(--text);
  font: inherit;
  font-size: 12px;
  line-height: 1.4;
  transition:
    border-color var(--dur) var(--ease),
    box-shadow var(--dur) var(--ease);
}

.port-description-input::placeholder {
  color: var(--text-3);
}

.port-description-input:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}

.port-description-editor.has-error .port-description-input {
  border-color: var(--danger);
  box-shadow: 0 0 0 2px var(--danger-soft);
}

.port-description-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 32px;
  flex: none;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  color: var(--text-2);
  cursor: pointer;
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.port-description-action.is-save:hover {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.port-description-action.is-cancel:hover {
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger-text);
}

.port-description-action:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.port-description-action:disabled {
  opacity: 0.55;
  cursor: wait;
}

.port-description-error {
  margin: 0;
  color: var(--danger);
  font-size: 10.5px;
  font-weight: 500;
  line-height: 1.4;
}

.port-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.35;
}

.port-status-dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
  box-shadow: 0 0 0 3px rgb(120 135 157 / 0.13);
}

.port-status.is-up {
  color: var(--success);
}

.port-status.is-up .port-status-dot {
  box-shadow: 0 0 0 3px var(--success-soft);
}

.port-status.is-down {
  color: var(--danger);
}

.port-status.is-down .port-status-dot {
  box-shadow: 0 0 0 3px var(--danger-soft);
}

.port-status.is-warning {
  color: var(--warning);
}

.port-status.is-warning .port-status-dot {
  box-shadow: 0 0 0 3px var(--warning-soft);
}

.port-status.is-neutral {
  color: var(--text-3);
}

.port-link-speed {
  color: var(--text);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  white-space: nowrap;
}

.port-utilization {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.port-util-value {
  color: var(--text);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  line-height: 1.3;
}

.port-util-track {
  display: block;
  width: 100%;
  height: 5px;
  overflow: hidden;
  border-radius: 5px;
  background: var(--surface-active);
}

.port-util-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--accent), #5b9cff);
  transition: width var(--dur) var(--ease);
}

.port-util-fill.is-high {
  background: linear-gradient(90deg, var(--warning), #e4b24c);
}

.port-util-split {
  overflow: hidden;
  color: var(--text-3);
  font-size: 10.5px;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.port-rates {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 11.5px;
}

.port-rate {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  overflow: hidden;
  color: var(--text-2);
  white-space: nowrap;
}

.port-rate-arrow {
  color: var(--accent-text);
  font-size: 12px;
  font-weight: 700;
}

.port-rate-arrow.is-tx {
  color: var(--success);
}

.port-rate-label {
  color: var(--text-3);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

.port-rate strong {
  overflow: hidden;
  color: var(--text);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  text-overflow: ellipsis;
}

.port-volume {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 11px;
}

.port-volume-line {
  overflow: hidden;
  color: var(--text-2);
  font-variant-numeric: tabular-nums;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.port-errors {
  overflow: hidden;
  color: var(--text-3);
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.port-errors.has-errors {
  color: var(--danger);
  font-weight: 700;
}

.port-expand {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  color: var(--text-2);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease),
    border-color var(--dur) var(--ease);
}

.port-expand:hover {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.port-expand.is-open {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.port-expand:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.port-detail {
  padding: 0 12px 12px;
  background: var(--surface-2);
}

.port-cell-tooltip {
  position: fixed;
  z-index: 5000;
  max-width: min(360px, calc(100vw - 24px));
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--text);
  box-shadow: 0 10px 28px rgb(15 23 42 / 0.22);
  color: var(--surface);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.45;
  overflow-wrap: anywhere;
  pointer-events: none;
  white-space: pre-line;
}

@media (max-width: 1320px) {
  .ports-table {
    overflow: visible;
    border: 0;
    border-radius: 0;
    background: transparent;
  }

  .ports-table-head {
    display: none;
  }

  .ports-list {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: start;
    gap: 14px;
  }

  .port-item {
    overflow: hidden;
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface);
  }

  .port-item:first-child {
    border-top: 1px solid var(--border);
  }

  .port-item.is-open {
    border-color: var(--accent-border);
  }

  .port-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: start;
    gap: 12px 16px;
    padding: 14px;
  }

  .port-identity {
    grid-column: 1 / -2;
    padding-right: 40px;
  }

  .port-expand {
    position: absolute;
    top: 12px;
    right: 12px;
  }

  .port-item {
    position: relative;
  }

  .port-volume {
    grid-column: 1 / -1;
  }

  .port-description {
    grid-column: 1 / -1;
  }

  .port-row [data-label]::before {
    display: block;
    margin-bottom: 4px;
    color: var(--text-3);
    content: attr(data-label);
    font-size: 10px;
    font-weight: 650;
    letter-spacing: 0.055em;
    line-height: 1.35;
    text-transform: uppercase;
  }

  .port-row-icon {
    background: var(--surface-2);
  }

  .port-row:hover,
  .port-item.is-open > .port-row {
    background: var(--surface);
  }

  .port-detail {
    padding: 0 12px 12px;
    border-top: 1px solid var(--border);
    background: var(--surface-2);
  }
}

@media (max-width: 720px) {
  .ports-section {
    margin-top: 16px;
    padding: 18px 14px 14px;
    border-radius: var(--radius-lg);
  }

  .ports-section::before {
    left: 14px;
  }

  .ports-meta {
    justify-content: flex-start;
    padding-top: 0;
    text-align: left;
  }

  .ports-header-aside {
    align-items: flex-start;
    width: 100%;
    gap: 8px;
  }

  .ports-filter-summary {
    text-align: left;
  }

  .ports-list {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }

  .ports-empty {
    align-items: flex-start;
    padding: 15px;
  }

  .ports-empty-actions {
    width: 100%;
  }

  .port-row {
    padding: 13px;
    gap: 12px 14px;
  }

  .port-expand {
    top: 11px;
    right: 11px;
  }

  .port-detail {
    padding: 0 9px 9px;
  }
}
</style>
