<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { apiRequest, errorMessage, fieldErrors } from '../api/http'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'
import type { NhrpCollectorInfo, NhrpPeer } from '../types'
import { formatDayTime } from '../utils/metrics'
import AppIcon from './AppIcon.vue'
import ConfirmDialog from './ConfirmDialog.vue'

type EmptyTone = 'neutral' | 'warning' | 'error'

const props = defineProps<{
  peers: NhrpPeer[]
  collector: NhrpCollectorInfo
  routerAddress: string
  compact?: boolean
  tunnelLabel?: string
}>()

const emit = defineEmits<{
  'description-saved': [peerId: number, description: string]
  reset: []
}>()

const auth = useAuthStore()
const toast = useToastStore()
const countFormatter = new Intl.NumberFormat('ru-RU')
const flagDescriptions: Record<string, string> = {
  E: 'unique - уникальный адрес',
  R: 'nhs - адрес next hop server',
  U: 'used - запись используется',
  L: 'lower-up - нижний уровень активен',
  C: 'connected - соединение установлено',
  G: 'group - групповой адрес',
  Q: 'qos - применяется QoS',
  N: 'nat - применяется NAT',
  P: 'protected - защищённая запись',
  I: 'Redirect-ignored - редирект игнорируется',
  X: 'undefined - неопределённый тип',
}

interface FlagTooltipState {
  symbols: string[]
  left: number
  top: number
}

const editingPeerId = ref<number | null>(null)
const descriptionDraft = ref('')
const descriptionError = ref('')
const savingDescriptionId = ref<number | null>(null)
const showResetConfirm = ref(false)
const resetting = ref(false)
const resetError = ref('')
const flagTooltip = ref<FlagTooltipState | null>(null)

const reasonMessages: Record<string, string> = {
  router_not_configured: 'Адрес роутера не указан.',
  ssh_not_configured: 'SSH-доступ не настроен.',
  ssh_auth_failed: 'Роутер отклонил логин или пароль SSH.',
  authentication_failed: 'Роутер отклонил логин или пароль SSH.',
  ssh_timeout: 'Роутер не ответил на SSH-запрос вовремя.',
  timeout: 'Роутер не ответил на SSH-запрос вовремя.',
  ssh_unreachable: 'Роутер недоступен по сети.',
  unreachable: 'Роутер недоступен по сети.',
  nhrp_parse_error: 'Не удалось разобрать таблицу NHRP из ответа роутера.',
  nhrp_error: 'При чтении таблицы NHRP произошла ошибка.',
}

function reasonMessage(reason: string | null): string {
  return (
    (reason && reasonMessages[reason]) ||
    'Проверьте доступность роутера и параметры SSH-доступа в настройках.'
  )
}

function formatInterval(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '—'
  if (seconds % 60 === 0) return `${seconds / 60} мин`
  return `${seconds} сек`
}

function formatAddress(value: string): string {
  return value.trim() || '—'
}

function flagSymbols(flags: string): string[] {
  return [...new Set(flags.trim().toUpperCase().split(''))].filter((symbol) => symbol.trim() !== '')
}

function flagsDescription(flags: string): string {
  return flagSymbols(flags)
    .map((symbol) => `${symbol} - ${flagDescriptions[symbol] ?? 'неизвестный флаг'}`)
    .join('; ')
}

function flagsAriaLabel(flags: string): string {
  return `Флаги ${flags.trim().toUpperCase()}: ${flagsDescription(flags)}`
}

function showFlagTooltip(event: Event, flags: string): void {
  const symbols = flagSymbols(flags)
  const target = event.currentTarget
  if (!symbols.length || !(target instanceof HTMLElement)) {
    flagTooltip.value = null
    return
  }
  const rect = target.getBoundingClientRect()
  const maxWidth = Math.min(320, window.innerWidth - 16)
  const estimatedHeight = 40 + symbols.length * 20
  let top = rect.bottom + 8
  if (top + estimatedHeight > window.innerHeight - 8) {
    top = Math.max(8, rect.top - estimatedHeight - 8)
  }
  flagTooltip.value = {
    symbols,
    left: Math.min(Math.max(8, rect.left), Math.max(8, window.innerWidth - maxWidth - 8)),
    top,
  }
}

function hideFlagTooltip(): void {
  flagTooltip.value = null
}

const sortedPeers = computed(() =>
  [...props.peers].sort((left, right) => {
    const tunnel = left.tunnel_name.localeCompare(right.tunnel_name, 'ru', { numeric: true })
    if (tunnel !== 0) return tunnel
    if (left.available !== right.available) return left.available ? -1 : 1
    const address = left.tunnel_address.localeCompare(right.tunnel_address, 'ru', { numeric: true })
    if (address !== 0) return address
    return left.nbma_address.localeCompare(right.nbma_address, 'ru', { numeric: true })
  }),
)
const availableCount = computed(() => sortedPeers.value.filter((peer) => peer.available).length)
const unavailableCount = computed(() => sortedPeers.value.length - availableCount.value)
const resetTunnelName = computed(() => sortedPeers.value[0]?.tunnel_name.trim() ?? '')
const lastUpdated = computed(() => formatDayTime(props.collector.last_success_at))
const pollIntervalLabel = computed(() => formatInterval(props.collector.interval_seconds))
const resetConfirmMessage = computed(() => {
  const tunnel = props.tunnelLabel || resetTunnelName.value
  const where = tunnel ? ` туннеля «${tunnel}»` : ''
  return `Будут удалены только недоступные пиры${where}: ${countFormatter.format(unavailableCount.value)}. Сохранённые описания останутся в «Табло» и вернутся, если эти пиры снова станут доступны.`
})

const hasSshAccess = computed(
  () =>
    Boolean(props.routerAddress) &&
    props.collector.status !== 'not_configured' &&
    props.collector.reason !== 'ssh_not_configured',
)

const collectorMessage = computed<{ tone: 'warning' | 'error'; text: string } | null>(() => {
  if (!props.routerAddress) {
    return { tone: 'warning', text: 'Адрес роутера не указан — данные NHRP peers недоступны.' }
  }
  if (!hasSshAccess.value) {
    return {
      tone: 'warning',
      text: 'SSH-доступ не настроен — данные NHRP peers недоступны.',
    }
  }
  if (props.collector.status === 'error' || props.collector.reason) {
    return {
      tone: 'warning',
      text: `Не удалось обновить NHRP peers: ${reasonMessage(props.collector.reason)}`,
    }
  }
  if (props.collector.stale && props.collector.last_success_at) {
    return {
      tone: 'warning',
      text: `Данные NHRP peers устарели. Последнее успешное обновление: ${lastUpdated.value}.`,
    }
  }
  return null
})

const emptyState = computed<{
  tone: EmptyTone
  icon: string
  title: string
  detail: string
  settings: boolean
}>(() => {
  if (!props.routerAddress) {
    return {
      tone: 'warning',
      icon: 'router',
      title: 'Адрес роутера не указан',
      detail: 'Укажите адрес ESR-3250 в настройках роутера, чтобы читать данные NHRP peers по SSH.',
      settings: true,
    }
  }
  if (!hasSshAccess.value) {
    return {
      tone: 'warning',
      icon: 'shield',
      title: 'SSH-доступ не настроен',
      detail:
        'Укажите логин и пароль административной учётной записи в настройках роутера — без этого данные NHRP peers недоступны.',
      settings: true,
    }
  }
  if (props.collector.status === 'error' || props.collector.reason) {
    return {
      tone: 'error',
      icon: 'alert-circle',
      title: 'Не удалось получить таблицу NHRP',
      detail: reasonMessage(props.collector.reason),
      settings: false,
    }
  }
  if (props.collector.status === 'unknown') {
    return {
      tone: 'neutral',
      icon: 'tunnel',
      title: 'Данные NHRP peers ещё не собраны',
      detail: `Таблица NHRP читается по SSH каждые ${pollIntervalLabel.value}. Список появится после первого успешного обновления.`,
      settings: false,
    }
  }
  return {
    tone: 'neutral',
    icon: 'tunnel',
    title: 'NHRP peers не обнаружены',
    detail: 'При последнем чтении таблицы NHRP роутер не вернул ни одной записи.',
    settings: false,
  }
})

function descriptionInputId(peerId: number): string {
  return `nhrp-description-input-${peerId}`
}

function descriptionEditId(peerId: number): string {
  return `nhrp-description-edit-${peerId}`
}

function resetDescriptionEditor(): void {
  editingPeerId.value = null
  descriptionDraft.value = ''
  descriptionError.value = ''
}

function restoreDescriptionFocus(peerId: number): void {
  void nextTick(() => document.getElementById(descriptionEditId(peerId))?.focus())
}

function startDescriptionEdit(peer: NhrpPeer): void {
  if (!auth.isAdmin || savingDescriptionId.value !== null) return
  editingPeerId.value = peer.id
  descriptionDraft.value = peer.custom_description
  descriptionError.value = ''
  void nextTick(() => {
    const input = document.getElementById(descriptionInputId(peer.id)) as HTMLInputElement | null
    input?.focus()
    input?.select()
  })
}

function cancelDescriptionEdit(): void {
  if (savingDescriptionId.value !== null) return
  const peerId = editingPeerId.value
  resetDescriptionEditor()
  if (peerId !== null) restoreDescriptionFocus(peerId)
}

async function saveDescription(peer: NhrpPeer): Promise<void> {
  if (savingDescriptionId.value !== null || editingPeerId.value !== peer.id) return
  const nextDescription = descriptionDraft.value.trim()
  if (nextDescription.length > 255) {
    descriptionError.value = 'Описание пира не должно превышать 255 символов.'
    return
  }
  if (nextDescription === peer.custom_description) {
    cancelDescriptionEdit()
    return
  }

  savingDescriptionId.value = peer.id
  descriptionError.value = ''
  try {
    const response = await apiRequest<{
      peer: { id: number; custom_description: string }
    }>(`/monitoring/nhrp/peers/${peer.id}/`, {
      method: 'PATCH',
      body: { custom_description: nextDescription },
    })
    const savedDescription = response.peer.custom_description
    emit('description-saved', peer.id, savedDescription)
    savingDescriptionId.value = null
    resetDescriptionEditor()
    toast.success(`Описание NHRP peers ${peer.tunnel_address} сохранено.`)
    restoreDescriptionFocus(peer.id)
  } catch (error) {
    savingDescriptionId.value = null
    const message =
      fieldErrors(error).custom_description ||
      errorMessage(error, 'Не удалось сохранить описание NHRP peers. Попробуйте ещё раз.')
    descriptionError.value = message
    toast.error(message)
    void nextTick(() => {
      const input = document.getElementById(descriptionInputId(peer.id)) as HTMLInputElement | null
      input?.focus()
    })
  }
}

function openResetConfirm(): void {
  if (!auth.isAdmin || resetting.value || unavailableCount.value === 0) return
  resetError.value = ''
  showResetConfirm.value = true
}

function closeResetConfirm(): void {
  if (resetting.value) return
  showResetConfirm.value = false
  resetError.value = ''
}

async function resetPeers(): Promise<void> {
  if (resetting.value) return
  if (!resetTunnelName.value) return
  resetting.value = true
  resetError.value = ''
  try {
    const response = await apiRequest<{ deleted: number }>('/monitoring/nhrp/peers/reset/', {
      method: 'POST',
      body: { tunnel_name: resetTunnelName.value },
    })
    resetting.value = false
    showResetConfirm.value = false
    toast.success(`Данные peers очищены от недоступных пиров. Удалено: ${response.deleted}.`)
    emit('reset')
  } catch (error) {
    resetting.value = false
    const message = errorMessage(
      error,
      'Не удалось сбросить данные peers. Попробуйте ещё раз.',
    )
    resetError.value = message
    toast.error(message)
  }
}

watch(
  () => props.peers,
  (nextPeers) => {
    if (
      editingPeerId.value !== null &&
      savingDescriptionId.value === null &&
      !nextPeers.some((peer) => peer.id === editingPeerId.value)
    ) {
      resetDescriptionEditor()
    }
    if (unavailableCount.value === 0 && showResetConfirm.value && !resetting.value) {
      showResetConfirm.value = false
      resetError.value = ''
    }
  },
)
</script>

<template>
  <section class="nhrp-panel" aria-labelledby="nhrp-title">
    <header class="nhrp-header">
      <div class="nhrp-heading">
        <span class="nhrp-heading-icon" aria-hidden="true">
          <AppIcon name="tunnel" :size="20" />
        </span>
        <div>
          <h3 id="nhrp-title">NHRP peers</h3>
        </div>
      </div>
      <div class="nhrp-header-actions">
        <span class="nhrp-count" :title="`Недоступных пиров в этом туннеле: ${unavailableCount}`">
          Доступно: {{ countFormatter.format(availableCount) }} из
          {{ countFormatter.format(sortedPeers.length) }}
        </span>
        <button
          v-if="auth.isAdmin"
          type="button"
          class="btn btn-secondary btn-sm nhrp-reset-button"
          :disabled="unavailableCount === 0 || resetting"
          :title="
            unavailableCount === 0
              ? 'Нет недоступных NHRP peers для удаления'
              : 'Удалить недоступные NHRP peers этого туннеля, сохранив их описания'
          "
          @click="openResetConfirm"
        >
          <AppIcon name="refresh" :size="14" />
          Сбросить данные peers
        </button>
      </div>
    </header>

    <div
      v-if="collectorMessage && sortedPeers.length"
      class="nhrp-notice"
      :class="`is-${collectorMessage.tone}`"
      role="status"
    >
      <AppIcon :name="collectorMessage.tone === 'error' ? 'alert-circle' : 'alert-triangle'" :size="17" />
      <span>{{ collectorMessage.text }}</span>
    </div>

    <div v-if="!sortedPeers.length" class="nhrp-empty" :class="`is-${emptyState.tone}`">
      <span class="nhrp-empty-icon" aria-hidden="true">
        <AppIcon :name="emptyState.icon" :size="26" />
      </span>
      <div class="nhrp-empty-copy">
        <h4>{{ emptyState.title }}</h4>
        <p>{{ emptyState.detail }}</p>
      </div>
      <RouterLink
        v-if="emptyState.settings && auth.isAdmin"
        :to="{ name: 'settings-router' }"
        class="btn btn-primary btn-sm"
      >
        <AppIcon name="settings" :size="15" />
        Перейти в настройки
      </RouterLink>
    </div>

    <template v-else>
      <div v-if="!compact" class="nhrp-table-wrap" tabindex="0" aria-label="Таблица NHRP peers">
        <table class="nhrp-table">
          <thead>
            <tr>
              <th scope="col">Туннельный адрес</th>
              <th scope="col">NBMA-адрес</th>
              <th scope="col">Истекает</th>
              <th scope="col">Тип</th>
              <th scope="col">Флаги</th>
              <th scope="col">Описание</th>
              <th scope="col">Статус</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="peer in sortedPeers"
              :key="peer.id"
              class="nhrp-row"
              :class="{ 'is-unavailable': !peer.available }"
              :data-nhrp-peer-id="peer.id"
            >
              <td class="nhrp-address-cell">
                <strong class="nhrp-address mono">{{ formatAddress(peer.tunnel_address) }}</strong>
              </td>
              <td class="mono">{{ formatAddress(peer.nbma_address) }}</td>
              <td class="mono">{{ peer.expire || '—' }}</td>
              <td>
                <span class="nhrp-type-badge">{{ peer.peer_type || '—' }}</span>
              </td>
              <td class="nhrp-flags-cell">
                <span
                  v-if="peer.flags"
                  class="nhrp-flags"
                  tabindex="0"
                  :aria-label="flagsAriaLabel(peer.flags)"
                  @mouseenter="showFlagTooltip($event, peer.flags)"
                  @mouseleave="hideFlagTooltip"
                  @focus="showFlagTooltip($event, peer.flags)"
                  @blur="hideFlagTooltip"
                  @keydown.esc="hideFlagTooltip"
                >
                  {{ peer.flags }}
                </span>
                <span v-else class="nhrp-empty-value" aria-label="Флаги не указаны">—</span>
              </td>
              <td class="nhrp-description-cell">
                <template v-if="editingPeerId === peer.id">
                  <div
                    class="nhrp-description-editor"
                    :class="{ 'has-error': Boolean(descriptionError) }"
                  >
                    <input
                      :id="descriptionInputId(peer.id)"
                      v-model="descriptionDraft"
                      class="nhrp-description-input"
                      type="text"
                      maxlength="255"
                      autocomplete="off"
                      placeholder="Введите описание"
                      :aria-label="`Описание NHRP peers ${formatAddress(peer.tunnel_address)}`"
                      :aria-invalid="Boolean(descriptionError)"
                      :aria-describedby="
                        descriptionError ? `nhrp-description-error-${peer.id}` : undefined
                      "
                      :disabled="savingDescriptionId === peer.id"
                      @input="descriptionError = ''"
                      @keydown.enter.prevent="saveDescription(peer)"
                      @keydown.esc.prevent="cancelDescriptionEdit"
                    />
                    <button
                      type="button"
                      class="nhrp-description-action is-save"
                      :aria-label="`Сохранить описание NHRP peers ${formatAddress(peer.tunnel_address)}`"
                      :disabled="savingDescriptionId === peer.id"
                      @mousedown.prevent
                      @click="saveDescription(peer)"
                    >
                      <span
                        v-if="savingDescriptionId === peer.id"
                        class="spinner spinner-sm"
                        aria-hidden="true"
                      ></span>
                      <AppIcon v-else name="check" :size="14" />
                    </button>
                    <button
                      type="button"
                      class="nhrp-description-action is-cancel"
                      :aria-label="`Отменить описание NHRP peers ${formatAddress(peer.tunnel_address)}`"
                      :disabled="savingDescriptionId === peer.id"
                      @mousedown.prevent
                      @click="cancelDescriptionEdit"
                    >
                      <AppIcon name="close" :size="14" />
                    </button>
                  </div>
                  <p
                    v-if="descriptionError"
                    :id="`nhrp-description-error-${peer.id}`"
                    class="nhrp-description-error"
                    role="alert"
                  >
                    {{ descriptionError }}
                  </p>
                </template>
                <button
                  v-else-if="auth.isAdmin"
                  :id="descriptionEditId(peer.id)"
                  type="button"
                  class="nhrp-description-edit"
                  :class="{ 'is-empty': !peer.custom_description }"
                  :aria-label="`Редактировать описание NHRP peers ${formatAddress(peer.tunnel_address)}`"
                  @click="startDescriptionEdit(peer)"
                >
                  <span class="nhrp-description-value">
                    {{ peer.custom_description || 'Добавить описание' }}
                  </span>
                  <AppIcon name="edit" :size="13" />
                </button>
                <span
                  v-else
                  class="nhrp-description-value"
                  :class="{ 'is-empty': !peer.custom_description }"
                >
                  {{ peer.custom_description || '—' }}
                </span>
              </td>
              <td class="nhrp-status-cell">
                <span class="nhrp-status" :class="peer.available ? 'is-available' : 'is-unavailable'">
                  <span class="nhrp-status-dot" aria-hidden="true"></span>
                  {{ peer.available ? 'Доступен' : 'Недоступен' }}
                </span>
                <span v-if="!peer.available" class="nhrp-last-seen">
                  Последний раз доступен: {{ formatDayTime(peer.last_seen_at) }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-else class="nhrp-mobile-list">
        <article
          v-for="peer in sortedPeers"
          :key="`mobile-${peer.id}`"
          class="nhrp-card"
          :class="{ 'is-unavailable': !peer.available }"
          :data-nhrp-peer-id="peer.id"
        >
          <header class="nhrp-card-head">
            <div>
              <strong class="nhrp-address mono">{{ formatAddress(peer.tunnel_address) }}</strong>
            </div>
            <span class="nhrp-status" :class="peer.available ? 'is-available' : 'is-unavailable'">
              <span class="nhrp-status-dot" aria-hidden="true"></span>
              {{ peer.available ? 'Доступен' : 'Недоступен' }}
            </span>
          </header>

          <dl class="nhrp-card-grid">
            <div>
              <dt>NBMA-адрес</dt>
              <dd class="mono">{{ formatAddress(peer.nbma_address) }}</dd>
            </div>
            <div>
              <dt>Истекает</dt>
              <dd class="mono">{{ peer.expire || '—' }}</dd>
            </div>
            <div>
              <dt>Тип</dt>
              <dd>
                <span class="nhrp-type-badge">{{ peer.peer_type || '—' }}</span>
              </dd>
            </div>
            <div>
              <dt>Флаги</dt>
              <dd>
                <span
                  v-if="peer.flags"
                  class="nhrp-flags"
                  tabindex="0"
                  :aria-label="flagsAriaLabel(peer.flags)"
                  @mouseenter="showFlagTooltip($event, peer.flags)"
                  @mouseleave="hideFlagTooltip"
                  @focus="showFlagTooltip($event, peer.flags)"
                  @blur="hideFlagTooltip"
                  @keydown.esc="hideFlagTooltip"
                >
                  {{ peer.flags }}
                </span>
                <span v-else class="nhrp-empty-value" aria-label="Флаги не указаны">—</span>
              </dd>
            </div>
            <div v-if="!peer.available">
              <dt>Последний раз доступен:</dt>
              <dd>{{ formatDayTime(peer.last_seen_at) }}</dd>
            </div>
          </dl>

          <div class="nhrp-card-description">
            <span class="nhrp-card-label">Описание</span>
            <template v-if="editingPeerId === peer.id">
              <div
                class="nhrp-description-editor"
                :class="{ 'has-error': Boolean(descriptionError) }"
              >
                <input
                  :id="descriptionInputId(peer.id)"
                  v-model="descriptionDraft"
                  class="nhrp-description-input"
                  type="text"
                  maxlength="255"
                  autocomplete="off"
                  placeholder="Введите описание"
                  :aria-label="`Описание NHRP peers ${formatAddress(peer.tunnel_address)}`"
                  :aria-invalid="Boolean(descriptionError)"
                  :aria-describedby="descriptionError ? `nhrp-description-error-${peer.id}` : undefined"
                  :disabled="savingDescriptionId === peer.id"
                  @input="descriptionError = ''"
                  @keydown.enter.prevent="saveDescription(peer)"
                  @keydown.esc.prevent="cancelDescriptionEdit"
                />
                <button
                  type="button"
                  class="nhrp-description-action is-save"
                  :aria-label="`Сохранить описание NHRP peers ${formatAddress(peer.tunnel_address)}`"
                  :disabled="savingDescriptionId === peer.id"
                  @mousedown.prevent
                  @click="saveDescription(peer)"
                >
                  <span
                    v-if="savingDescriptionId === peer.id"
                    class="spinner spinner-sm"
                    aria-hidden="true"
                  ></span>
                  <AppIcon v-else name="check" :size="14" />
                </button>
                <button
                  type="button"
                  class="nhrp-description-action is-cancel"
                  :aria-label="`Отменить описание NHRP peers ${formatAddress(peer.tunnel_address)}`"
                  :disabled="savingDescriptionId === peer.id"
                  @mousedown.prevent
                  @click="cancelDescriptionEdit"
                >
                  <AppIcon name="close" :size="14" />
                </button>
              </div>
              <p
                v-if="descriptionError"
                :id="`nhrp-description-error-${peer.id}`"
                class="nhrp-description-error"
                role="alert"
              >
                {{ descriptionError }}
              </p>
            </template>
            <button
              v-else-if="auth.isAdmin"
              :id="descriptionEditId(peer.id)"
              type="button"
              class="nhrp-description-edit"
              :class="{ 'is-empty': !peer.custom_description }"
              :aria-label="`Редактировать описание NHRP peers ${formatAddress(peer.tunnel_address)}`"
              @click="startDescriptionEdit(peer)"
            >
              <span class="nhrp-description-value">
                {{ peer.custom_description || 'Добавить описание' }}
              </span>
              <AppIcon name="edit" :size="13" />
            </button>
            <span
              v-else
              class="nhrp-description-value"
              :class="{ 'is-empty': !peer.custom_description }"
            >
              {{ peer.custom_description || '—' }}
            </span>
          </div>
        </article>
      </div>
    </template>

    <ConfirmDialog
      v-if="showResetConfirm"
      title="Сбросить данные peers?"
      :message="resetConfirmMessage"
      confirm-label="Удалить недоступные"
      tone="danger"
      icon="trash"
      :busy="resetting"
      @close="closeResetConfirm"
      @confirm="resetPeers"
    >
      <p v-if="resetError" class="nhrp-reset-error" role="alert">{{ resetError }}</p>
    </ConfirmDialog>

    <Teleport to="body">
      <div
        v-if="flagTooltip"
        id="nhrp-flag-tooltip"
        class="nhrp-flag-tooltip"
        role="tooltip"
        :style="{ left: `${flagTooltip.left}px`, top: `${flagTooltip.top}px` }"
      >
        <strong class="nhrp-flag-tooltip-title">
          Флаги NHRP: {{ flagTooltip.symbols.join(', ') }}
        </strong>
        <ul>
          <li v-for="symbol in flagTooltip.symbols" :key="symbol">
            <code>{{ symbol }}</code>
            <span>- {{ flagDescriptions[symbol] ?? 'неизвестный флаг' }}</span>
          </li>
        </ul>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.nhrp-panel {
  min-width: 0;
  margin-top: 18px;
  padding: 22px 24px 24px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.nhrp-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px 20px;
  margin-bottom: 18px;
}

.nhrp-heading {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  min-width: 0;
}

.nhrp-heading-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: none;
  border-radius: 11px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.nhrp-heading h3 {
  margin: 0;
  color: var(--text);
  font-size: 16px;
  font-weight: 700;
  line-height: 1.35;
}

.nhrp-heading p {
  margin: 3px 0 0;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.5;
}

.nhrp-header-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 10px 14px;
}

.nhrp-count {
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.nhrp-reset-button {
  white-space: nowrap;
}

.nhrp-notice {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-bottom: 14px;
  padding: 10px 13px;
  border: 1px solid var(--warning-border);
  border-radius: var(--radius-md);
  background: var(--warning-soft);
  color: var(--warning);
  font-size: 12.5px;
  line-height: 1.55;
}

.nhrp-notice.is-error {
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger);
}

.nhrp-notice :deep(svg) {
  flex: none;
  margin-top: 2px;
}

.nhrp-empty {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px 14px;
  padding: 18px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
}

.nhrp-empty.is-warning {
  border-color: var(--warning-border);
  background: var(--warning-soft);
}

.nhrp-empty.is-error {
  border-color: var(--danger-border);
  background: var(--danger-soft);
}

.nhrp-empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  flex: none;
  border-radius: 12px;
  background: var(--surface);
  color: var(--text-2);
}

.nhrp-empty-copy {
  flex: 1 1 240px;
  min-width: 0;
}

.nhrp-empty-copy h4 {
  margin: 0;
  color: var(--text);
  font-size: 13.5px;
  font-weight: 700;
}

.nhrp-empty-copy p {
  margin: 2px 0 0;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.55;
}

.nhrp-table-wrap {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}

.nhrp-table {
  width: 100%;
  min-width: 940px;
  border-collapse: collapse;
  table-layout: auto;
}

.nhrp-table th {
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.055em;
  line-height: 1.4;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}

.nhrp-table td {
  padding: 13px 12px;
  border-bottom: 1px solid var(--border);
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.5;
  vertical-align: middle;
}

.nhrp-table tbody tr:last-child td {
  border-bottom: 0;
}

.nhrp-table tbody tr.is-unavailable td {
  background: color-mix(in srgb, var(--surface-2) 55%, transparent);
}

.nhrp-table tbody tr.is-unavailable .nhrp-address {
  color: var(--text-2);
}

.nhrp-address-cell {
  min-width: 140px;
}

.nhrp-address {
  display: block;
  color: var(--text);
  font-size: 13px;
  font-weight: 700;
  overflow-wrap: anywhere;
}

.nhrp-empty-value {
  color: var(--text-3);
}

.nhrp-type-badge {
  display: inline-block;
  padding: 3px 7px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
}

.nhrp-flags {
  display: inline-flex;
  align-items: center;
  width: max-content;
  padding: 2px 6px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--surface-2);
  color: var(--text-3);
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: 0.02em;
  cursor: help;
  transition: border-color 0.15s ease, color 0.15s ease, background 0.15s ease;
}

.nhrp-flags:hover,
.nhrp-flags:focus-visible {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
  outline: none;
}

.nhrp-flags:focus-visible {
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 25%, transparent);
}

.nhrp-description-cell {
  min-width: 190px;
  max-width: 300px;
}

.nhrp-description-value {
  display: inline;
  color: var(--text);
  font-size: 12.5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.nhrp-description-value.is-empty {
  color: var(--text-3);
}

.nhrp-description-edit {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 2px 3px;
  margin-left: -3px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 12.5px;
  line-height: 1.5;
  text-align: left;
  cursor: pointer;
  transition: color 0.15s ease, background 0.15s ease;
}

.nhrp-description-edit:hover {
  background: var(--accent-soft);
  color: var(--accent-text);
}

.nhrp-description-edit.is-empty {
  color: var(--text-3);
}

.nhrp-description-edit.is-empty .nhrp-description-value {
  color: inherit;
}

.nhrp-description-edit :deep(svg) {
  flex: none;
  opacity: 0.72;
}

.nhrp-description-edit.is-empty :deep(svg) {
  opacity: 1;
}

.nhrp-description-editor {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 3px 4px 3px 8px;
  border: 1px solid var(--accent-border);
  border-radius: 8px;
  background: var(--surface);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 11%, transparent);
}

.nhrp-description-editor.has-error {
  border-color: var(--danger-border);
  box-shadow: 0 0 0 2px var(--danger-soft);
}

.nhrp-description-input {
  width: 100%;
  min-width: 80px;
  padding: 4px 0;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 12.5px;
}

.nhrp-description-input::placeholder {
  color: var(--text-3);
}

.nhrp-description-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  flex: none;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-2);
  cursor: pointer;
}

.nhrp-description-action:hover:not(:disabled) {
  background: var(--surface-2);
}

.nhrp-description-action.is-save {
  background: var(--accent-soft);
  color: var(--accent-text);
}

.nhrp-description-action:disabled {
  cursor: default;
  opacity: 0.55;
}

.nhrp-description-error {
  margin: 5px 0 0;
  color: var(--danger-text);
  font-size: 11.5px;
  line-height: 1.45;
}

.nhrp-status-cell {
  min-width: 150px;
}

.nhrp-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.nhrp-status.is-available {
  color: var(--success);
}

.nhrp-status.is-unavailable {
  color: var(--text-3);
}

.nhrp-status-dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
}

.nhrp-status.is-available .nhrp-status-dot {
  box-shadow: 0 0 0 3px var(--success-soft);
}

.nhrp-last-seen {
  display: block;
  margin-top: 3px;
  color: var(--text-3);
  font-size: 10.5px;
  line-height: 1.45;
}

.nhrp-mobile-list {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
}

.nhrp-card {
  min-width: 0;
  padding: 15px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.nhrp-card.is-unavailable {
  background: var(--surface-2);
}

.nhrp-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.nhrp-card-head .nhrp-address {
  font-size: 13.5px;
}

.nhrp-card-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
  margin: 14px 0 0;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.nhrp-card-grid dt {
  margin: 0 0 3px;
  color: var(--text-3);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.05em;
  line-height: 1.4;
  text-transform: uppercase;
}

.nhrp-card-grid dd {
  margin: 0;
  color: var(--text);
  font-size: 12.5px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.nhrp-card-grid dd .nhrp-flags {
  margin-top: 0;
}

.nhrp-card-description {
  margin-top: 13px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.nhrp-card-label {
  display: block;
  margin-bottom: 4px;
  color: var(--text-3);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.nhrp-card-description .nhrp-description-edit,
.nhrp-card-description .nhrp-description-value {
  font-size: 13px;
}

.nhrp-reset-error {
  margin: 12px 0 0;
  color: var(--danger-text);
  font-size: 12.5px;
  line-height: 1.5;
}

.nhrp-flag-tooltip {
  position: fixed;
  z-index: 5000;
  width: max-content;
  max-width: min(320px, calc(100vw - 16px));
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--text);
  box-shadow: 0 10px 28px rgb(15 23 42 / 0.22);
  color: var(--surface);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.45;
  pointer-events: none;
}

.nhrp-flag-tooltip-title {
  display: block;
  margin-bottom: 6px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.03em;
}

.nhrp-flag-tooltip ul {
  display: grid;
  gap: 4px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.nhrp-flag-tooltip li {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.nhrp-flag-tooltip code {
  flex: none;
  min-width: 16px;
  color: inherit;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
}

@media (max-width: 1100px) {
  .nhrp-panel {
    padding: 18px 16px 20px;
  }

  .nhrp-header {
    margin-bottom: 14px;
  }

  .nhrp-header-actions {
    width: 100%;
    justify-content: space-between;
  }

  .nhrp-table-wrap {
    display: none;
  }
}

@media (min-width: 1101px) {
  .nhrp-mobile-list {
    display: none;
  }
}
</style>
