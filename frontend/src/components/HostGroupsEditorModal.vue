<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue'

import { ApiError, apiRequest, errorMessage } from '../api/http'
import { hostTypeCode, hostTypeHint } from '../utils/hostTypes'
import { useErrorToasts } from '../utils/useErrorToasts'
import type { HostGroup, HostRow } from '../types'
import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'
import ConfirmDialog from './ConfirmDialog.vue'

interface DraftGroup {
  uid: string
  id: number | null
  name: string
  description: string
  is_default: boolean
  hosts: HostRow[]
}

interface GroupDragState {
  uid: string
  pointerId: number
  startY: number
  cardTop: number
  cardLeft: number
  cardWidth: number
  cardHeight: number
  moved: boolean
}

interface HostDragState {
  fromUid: string
  hostId: number
  host: HostRow
  pointerId: number
  startY: number
  rowTop: number
  rowLeft: number
  rowWidth: number
  rowHeight: number
  moved: boolean
}

interface HostDropTarget {
  groupUid: string
  index: number
}

type RemovalTarget =
  | { type: 'host'; groupUid: string; host: HostRow }
  | { type: 'group'; groupUid: string }

const props = defineProps<{
  groups: HostGroup[]
}>()

const emit = defineEmits<{
  close: []
  saved: [groups: HostGroup[]]
}>()

const formToasts = useErrorToasts()

let uidCounter = 0

function makeUid(): string {
  uidCounter += 1
  return `group-draft-${uidCounter}`
}

const draft = reactive<{ groups: DraftGroup[] }>({
  groups: props.groups.map((group) => ({
    uid: makeUid(),
    id: group.id,
    name: group.name,
    description: group.description,
    is_default: group.is_default,
    hosts: group.hosts.map((host) => host),
  })),
})

const monitoringDraft = reactive<Record<number, boolean>>({})
for (const group of props.groups) {
  for (const host of group.hosts) {
    monitoringDraft[host.id] = host.status !== 'disabled'
  }
}

const busy = ref(false)
const pendingRemoval = ref<RemovalTarget | null>(null)
const transferHosts = ref(false)
const transferTargetUid = ref('')
const deletedHostIds = ref<number[]>([])
const editorRoot = ref<HTMLElement | null>(null)
const dragState = ref<GroupDragState | null>(null)
const groupDrop = ref<number | null>(null)
const hostDrag = ref<HostDragState | null>(null)
const hostDrop = ref<HostDropTarget | null>(null)
let groupGhost: HTMLElement | null = null
let groupDragHandle: HTMLElement | null = null
let groupGhostOffsetY = 0
let hostGhost: HTMLElement | null = null
let hostDragHandle: HTMLElement | null = null
let hostGhostOffsetY = 0

function clearGroupDrag(): void {
  if (dragState.value) {
    try {
      if (groupDragHandle?.hasPointerCapture(dragState.value.pointerId)) {
        groupDragHandle.releasePointerCapture(dragState.value.pointerId)
      }
    } catch {
      // capture уже мог быть потерян браузером.
    }
  }
  window.removeEventListener('pointermove', onGroupPointerMove)
  window.removeEventListener('pointerup', onGroupPointerUp)
  window.removeEventListener('pointercancel', onGroupPointerCancel)
  window.removeEventListener('keydown', onGroupDragKeydown)
  document.body.classList.remove('host-group-drag-active')
  resetGroupGhost()
  groupDragHandle = null
  groupGhostOffsetY = 0
  dragState.value = null
  groupDrop.value = null
}

function addGroup(): void {
  const names = new Set(draft.groups.map((group) => group.name.trim().toLocaleLowerCase()))
  let name = 'Новая группа'
  let suffix = 2
  while (names.has(name.toLocaleLowerCase())) {
    name = `Новая группа ${suffix}`
    suffix += 1
  }
  draft.groups.push({
    uid: makeUid(),
    id: null,
    name,
    description: '',
    is_default: false,
    hosts: [],
  })
  const index = draft.groups.length - 1
  void nextTick(() => {
    document.querySelector<HTMLInputElement>(`[data-group-uid="${draft.groups[index].uid}"] .group-name-input`)?.focus()
  })
}

const pendingGroup = computed(() => {
  if (pendingRemoval.value?.type !== 'group') return null
  return draft.groups.find((group) => group.uid === pendingRemoval.value?.groupUid) ?? null
})

const transferTargets = computed(() => {
  const groupUid = pendingGroup.value?.uid
  return draft.groups.filter((group) => group.uid !== groupUid)
})

const removalTitle = computed(() => {
  const target = pendingRemoval.value
  if (!target) return ''
  if (target.type === 'host') return `Удалить хост «${target.host.name}»?`
  return `Удалить группу «${pendingGroup.value?.name || 'без названия'}»?`
})

const removalMessage = computed(() => {
  const target = pendingRemoval.value
  if (!target) return ''
  if (target.type === 'host') {
    const base = `Хост «${target.host.name}» будет удалён из мониторинга.`
    if (target.host.method === 'ip_sla') {
      return `${base} IP SLA-тест на роутере будет отключен.`
    }
    return base
  }
  const group = pendingGroup.value
  if (!group) return ''
  const count = group.hosts.length
  if (!count) return `Группа «${group.name || 'Без названия'}» будет удалена.`
  if (transferHosts.value) {
    return `Группа «${group.name || 'Без названия'}» будет удалена. Хосты (${count}) будут перенесены в выбранную группу.`
  }
  return `Вы уверены, что хотите удалить группу вместе с хостами? Группа «${group.name || 'Без названия'}» и все её хосты (${count}) будут удалены из «Табло». IP SLA-тесты на роутере будут удалены.`
})

const removalConfirmLabel = computed(() => {
  const target = pendingRemoval.value
  if (!target) return ''
  if (target.type === 'host') return 'Удалить хост'
  const hasHosts = Boolean(pendingGroup.value?.hosts.length)
  return hasHosts && !transferHosts.value ? 'Удалить группу и хосты' : 'Удалить группу'
})

const removalBlocked = computed(() => {
  const group = pendingGroup.value
  return Boolean(
    group?.hosts.length &&
      transferHosts.value &&
      !transferTargets.value.some((option) => option.uid === transferTargetUid.value),
  )
})

function requestHostRemoval(groupUid: string, host: HostRow): void {
  if (busy.value) return
  pendingRemoval.value = { type: 'host', groupUid, host }
}

function requestGroupRemoval(index: number): void {
  if (busy.value || draft.groups.length <= 1) return
  const group = draft.groups[index]
  if (!group) return
  transferHosts.value = false
  transferTargetUid.value =
    draft.groups.find((_, optionIndex) => optionIndex !== index)?.uid ?? ''
  pendingRemoval.value = { type: 'group', groupUid: group.uid }
  clearGroupDrag()
}

function cancelRemoval(): void {
  if (busy.value) return
  pendingRemoval.value = null
  transferHosts.value = false
  transferTargetUid.value = ''
}

function deleteHostFromDraft(groupUid: string, hostId: number): void {
  const group = draft.groups.find((option) => option.uid === groupUid)
  if (!group) return
  const index = group.hosts.findIndex((host) => host.id === hostId)
  if (index < 0) return
  group.hosts.splice(index, 1)
  if (!deletedHostIds.value.includes(hostId)) deletedHostIds.value.push(hostId)
}

function confirmRemoval(): void {
  const target = pendingRemoval.value
  if (!target || busy.value) return
  if (target.type === 'host') {
    deleteHostFromDraft(target.groupUid, target.host.id)
    cancelRemoval()
    return
  }
  if (draft.groups.length <= 1) return
  const index = draft.groups.findIndex((group) => group.uid === target.groupUid)
  const removed = draft.groups[index]
  if (!removed) return
  let transferTarget: DraftGroup | undefined
  if (removed.hosts.length && transferHosts.value) {
    transferTarget = draft.groups.find(
      (group, optionIndex) =>
        optionIndex !== index && group.uid === transferTargetUid.value,
    )
    if (!transferTarget) return
    transferTarget.hosts.push(...removed.hosts)
  } else {
    for (const host of removed.hosts) {
      if (!deletedHostIds.value.includes(host.id)) deletedHostIds.value.push(host.id)
    }
  }
  draft.groups.splice(index, 1)
  if (removed.is_default) {
    const nextDefault = transferTarget ?? draft.groups[0]
    if (nextDefault) nextDefault.is_default = true
  }
  pendingRemoval.value = null
  transferHosts.value = false
  transferTargetUid.value = ''
  clearGroupDrag()
  clearHostDrag()
}

function reorderGroup(fromIndex: number, toIndex: number): void {
  if (fromIndex === toIndex) return
  if (fromIndex < 0 || toIndex < 0 || fromIndex >= draft.groups.length || toIndex >= draft.groups.length) return
  const [moved] = draft.groups.splice(fromIndex, 1)
  if (!moved) return
  draft.groups.splice(toIndex, 0, moved)
}

function groupIndex(uid: string): number {
  return draft.groups.findIndex((group) => group.uid === uid)
}

function moveHostToGroupEnd(fromUid: string, hostId: number, targetUid: string): void {
  if (fromUid === targetUid) return
  const source = draft.groups[groupIndex(fromUid)]
  const target = draft.groups[groupIndex(targetUid)]
  if (!source || !target) return
  const index = source.hosts.findIndex((host) => host.id === hostId)
  if (index < 0) return
  const [host] = source.hosts.splice(index, 1)
  if (host) target.hosts.push(host)
}

function moveHostWithin(group: DraftGroup, index: number, direction: -1 | 1): void {
  const next = index + direction
  if (next < 0 || next >= group.hosts.length) return
  const [host] = group.hosts.splice(index, 1)
  if (!host) return
  group.hosts.splice(next, 0, host)
}

function moveGroupByButton(index: number, direction: -1 | 1): void {
  reorderGroup(index, index + direction)
}

function moveHostBySelect(uid: string, hostId: number, event: Event): void {
  const targetUid = (event.target as HTMLSelectElement).value
  moveHostToGroupEnd(uid, hostId, targetUid)
}

function startGroupDrag(event: PointerEvent, uid: string): void {
  if (busy.value || event.button !== 0 || hostDrag.value) return
  const handle = event.currentTarget
  if (!(handle instanceof HTMLElement)) return
  const card = handle.closest<HTMLElement>('.group-editor-card')
  if (!card || card.dataset.groupUid !== uid) return
  event.preventDefault()
  const rect = card.getBoundingClientRect()
  dragState.value = {
    uid,
    pointerId: event.pointerId,
    startY: event.clientY,
    cardTop: rect.top,
    cardLeft: rect.left,
    cardWidth: rect.width,
    cardHeight: rect.height,
    moved: false,
  }
  groupDragHandle = handle
  groupGhostOffsetY = 0
  try {
    handle.setPointerCapture(event.pointerId)
  } catch {
    // Синтетические события могут не поддерживать pointer capture.
  }
  resetGroupGhost()
  document.body.classList.add('host-group-drag-active')
  window.addEventListener('pointermove', onGroupPointerMove, { passive: false })
  window.addEventListener('pointerup', onGroupPointerUp)
  window.addEventListener('pointercancel', onGroupPointerCancel)
  window.addEventListener('keydown', onGroupDragKeydown)
}

function resetGroupGhost(): void {
  groupGhost?.remove()
  groupGhost = null
}

function findGroupDrop(clientY: number): number | null {
  if (!editorRoot.value) return null
  const list = editorRoot.value.querySelector<HTMLElement>('.groups-editor-list')
  if (!list) return null
  const listRect = list.getBoundingClientRect()
  if (clientY < listRect.top || clientY > listRect.bottom) return null
  const cards = Array.from(list.querySelectorAll<HTMLElement>('.group-editor-card'))
  if (!cards.length) return null
  let index = cards.length
  for (let cardIndex = 0; cardIndex < cards.length; cardIndex += 1) {
    const rect = cards[cardIndex].getBoundingClientRect()
    if (clientY < rect.top + rect.height / 2) {
      index = cardIndex
      break
    }
  }
  return index
}

function applyGroupDrop(): void {
  const state = dragState.value
  if (!state || !state.moved || groupDrop.value === null) return
  const fromIndex = groupIndex(state.uid)
  if (fromIndex < 0) return
  let insertAt = groupDrop.value
  if (fromIndex < insertAt) insertAt -= 1
  if (insertAt === fromIndex) return
  const [moved] = draft.groups.splice(fromIndex, 1)
  if (!moved) return
  draft.groups.splice(Math.min(Math.max(insertAt, 0), draft.groups.length), 0, moved)
}

function onGroupPointerMove(event: PointerEvent): void {
  const state = dragState.value
  if (!state || event.pointerId !== state.pointerId) return
  if (!state.moved) {
    const distance = Math.abs(event.clientY - state.startY)
    if (distance < 4) return
    state.moved = true
    const card = groupDragHandle?.closest<HTMLElement>('.group-editor-card')
    if (card) {
      const ghost = card.cloneNode(true) as HTMLElement
      ghost.classList.add('group-drag-ghost')
      ghost.classList.remove('editor-group-move', 'editor-host-move')
      ghost.removeAttribute('data-group-uid')
      ghost.setAttribute('aria-hidden', 'true')
      ghost.setAttribute('inert', '')
      ghost.style.position = 'fixed'
      ghost.style.left = `${state.cardLeft}px`
      ghost.style.top = `${state.cardTop}px`
      ghost.style.width = `${state.cardWidth}px`
      ghost.style.height = `${state.cardHeight}px`
      ghost.style.margin = '0'
      ghost.style.zIndex = '3'
      ghost.style.pointerEvents = 'none'
      const overlay = card.closest<HTMLElement>('.modal-overlay') ?? document.body
      overlay.appendChild(ghost)
      groupGhost = ghost
    }
  }
  event.preventDefault()
  groupGhostOffsetY = event.clientY - state.startY
  if (groupGhost) {
    groupGhost.style.transform = `translateY(${groupGhostOffsetY}px)`
  }
  groupDrop.value = findGroupDrop(event.clientY)
}

function onGroupPointerUp(event: PointerEvent): void {
  const state = dragState.value
  if (!state || event.pointerId !== state.pointerId) return
  if (state.moved) applyGroupDrop()
  clearGroupDrag()
}

function onGroupPointerCancel(event: PointerEvent): void {
  if (dragState.value && event.pointerId === dragState.value.pointerId) clearGroupDrag()
}

function onGroupDragKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && dragState.value) {
    event.preventDefault()
    event.stopPropagation()
    clearGroupDrag()
  }
}

function isGroupDropBefore(index: number): boolean {
  return Boolean(dragState.value?.moved && groupDrop.value === index)
}

function isGroupDropAfterLast(index: number): boolean {
  return Boolean(
    dragState.value?.moved &&
      groupDrop.value === draft.groups.length &&
      index === draft.groups.length - 1,
  )
}

function startHostDrag(event: PointerEvent, fromUid: string, host: HostRow): void {
  if (busy.value || event.button !== 0 || dragState.value) return
  const handle = event.currentTarget
  if (!(handle instanceof HTMLElement)) return
  const row = handle.closest<HTMLElement>('.group-host-item')
  if (!row) return
  event.preventDefault()
  const rect = row.getBoundingClientRect()
  hostDrag.value = {
    fromUid,
    hostId: host.id,
    host,
    pointerId: event.pointerId,
    startY: event.clientY,
    rowTop: rect.top,
    rowLeft: rect.left,
    rowWidth: rect.width,
    rowHeight: rect.height,
    moved: false,
  }
  hostDragHandle = handle
  hostGhostOffsetY = 0
  try {
    handle.setPointerCapture(event.pointerId)
  } catch {
    // Синтетические события могут не поддерживать pointer capture.
  }
  resetHostGhost()
  document.body.classList.add('host-group-drag-active')
  window.addEventListener('pointermove', onHostPointerMove, { passive: false })
  window.addEventListener('pointerup', onHostPointerUp)
  window.addEventListener('pointercancel', onHostPointerCancel)
  window.addEventListener('keydown', onHostDragKeydown)
}

function resetHostGhost(): void {
  hostGhost?.remove()
  hostGhost = null
}

function clearHostDrag(): void {
  if (hostDrag.value) {
    try {
      if (hostDragHandle?.hasPointerCapture(hostDrag.value.pointerId)) {
        hostDragHandle.releasePointerCapture(hostDrag.value.pointerId)
      }
    } catch {
      // capture уже мог быть потерян браузером.
    }
  }
  window.removeEventListener('pointermove', onHostPointerMove)
  window.removeEventListener('pointerup', onHostPointerUp)
  window.removeEventListener('pointercancel', onHostPointerCancel)
  window.removeEventListener('keydown', onHostDragKeydown)
  document.body.classList.remove('host-group-drag-active')
  resetHostGhost()
  hostDragHandle = null
  hostGhostOffsetY = 0
  hostDrag.value = null
  hostDrop.value = null
}

function findHostDrop(clientY: number): HostDropTarget | null {
  if (!editorRoot.value) return null
  const list = editorRoot.value.querySelector<HTMLElement>('.groups-editor-list')
  if (!list) return null
  const listRect = list.getBoundingClientRect()
  if (clientY < listRect.top || clientY > listRect.bottom) return null
  const cards = Array.from(
    editorRoot.value.querySelectorAll<HTMLElement>('.group-editor-card'),
  )
  if (!cards.length) return null

  let targetCard: HTMLElement | null = null
  let bestDistance = Number.POSITIVE_INFINITY
  for (const card of cards) {
    const rect = card.getBoundingClientRect()
    if (clientY >= rect.top && clientY <= rect.bottom) {
      targetCard = card
      break
    }
    const distance = clientY < rect.top ? rect.top - clientY : clientY - rect.bottom
    if (distance < bestDistance) {
      bestDistance = distance
      targetCard = card
    }
  }
  if (!targetCard) return null
  const groupUid = targetCard.dataset.groupUid
  if (!groupUid) return null

  const rows = Array.from(
    targetCard.querySelectorAll<HTMLElement>('.group-host-item'),
  )
  let index = rows.length
  for (let rowIndex = 0; rowIndex < rows.length; rowIndex += 1) {
    const rect = rows[rowIndex].getBoundingClientRect()
    if (clientY < rect.top + rect.height / 2) {
      index = rowIndex
      break
    }
  }
  return { groupUid, index }
}

function applyHostDrop(): void {
  const drag = hostDrag.value
  const drop = hostDrop.value
  if (!drag || !drag.moved || !drop || dragState.value) return
  const source = draft.groups[groupIndex(drag.fromUid)]
  const target = draft.groups[groupIndex(drop.groupUid)]
  if (!source || !target) return
  const fromIndex = source.hosts.findIndex((host) => host.id === drag.hostId)
  if (fromIndex < 0) return
  let insertAt = drop.index
  if (source === target) {
    if (fromIndex < insertAt) insertAt -= 1
    if (insertAt === fromIndex) return
  }
  const [host] = source.hosts.splice(fromIndex, 1)
  if (!host) return
  target.hosts.splice(Math.min(Math.max(insertAt, 0), target.hosts.length), 0, host)
}

function onHostPointerMove(event: PointerEvent): void {
  const state = hostDrag.value
  if (!state || event.pointerId !== state.pointerId) return
  if (!state.moved) {
    const distance = Math.abs(event.clientY - state.startY)
    if (distance < 4) return
    state.moved = true
    const row = hostDragHandle?.closest<HTMLElement>('.group-host-item')
    if (row) {
      const ghost = row.cloneNode(true) as HTMLElement
      ghost.classList.add('host-drag-ghost')
      ghost.classList.remove('editor-group-move', 'editor-host-move')
      ghost.removeAttribute('data-host-id')
      ghost.setAttribute('aria-hidden', 'true')
      ghost.setAttribute('inert', '')
      ghost.style.position = 'fixed'
      ghost.style.left = `${state.rowLeft}px`
      ghost.style.top = `${state.rowTop}px`
      ghost.style.width = `${state.rowWidth}px`
      ghost.style.height = `${state.rowHeight}px`
      ghost.style.margin = '0'
      ghost.style.zIndex = '3'
      ghost.style.pointerEvents = 'none'
      const overlay = row.closest<HTMLElement>('.modal-overlay') ?? document.body
      overlay.appendChild(ghost)
      hostGhost = ghost
    }
  }
  event.preventDefault()
  hostGhostOffsetY = event.clientY - state.startY
  if (hostGhost) {
    hostGhost.style.transform = `translateY(${hostGhostOffsetY}px)`
  }
  hostDrop.value = findHostDrop(event.clientY)
}

function onHostPointerUp(event: PointerEvent): void {
  const state = hostDrag.value
  if (!state || event.pointerId !== state.pointerId) return
  if (state.moved) applyHostDrop()
  clearHostDrag()
}

function onHostPointerCancel(event: PointerEvent): void {
  if (hostDrag.value && event.pointerId === hostDrag.value.pointerId) clearHostDrag()
}

function onHostDragKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && hostDrag.value) {
    event.preventDefault()
    event.stopPropagation()
    clearHostDrag()
  }
}

function isHostDropBefore(groupUid: string, index: number): boolean {
  const drop = hostDrop.value
  const state = hostDrag.value
  return Boolean(
    state?.moved && drop && drop.groupUid === groupUid && drop.index === index,
  )
}

function isHostDropAfterLast(groupUid: string, index: number, length: number): boolean {
  const drop = hostDrop.value
  const state = hostDrag.value
  return Boolean(
    state?.moved &&
      drop &&
      drop.groupUid === groupUid &&
      drop.index === length &&
      index === length - 1,
  )
}

function isHostDropIntoEmpty(groupUid: string): boolean {
  const drop = hostDrop.value
  const state = hostDrag.value
  return Boolean(state?.moved && drop && drop.groupUid === groupUid && drop.index === 0)
}

onBeforeUnmount(() => {
  formToasts.resolve('groups-editor')
  clearHostDrag()
  clearGroupDrag()
})

function validateDraft(): string | null {
  if (!draft.groups.length) return 'Нужна хотя бы одна группа хостов.'
  const names = new Set<string>()
  for (const [index, group] of draft.groups.entries()) {
    const name = group.name.trim()
    if (!name) return `Укажите название группы №${index + 1}.`
    if (name.length > 100) return 'Название группы должно быть не длиннее 100 символов.'
    if (group.description.trim().length > 255) return 'Описание группы должно быть не длиннее 255 символов.'
    const normalized = name.toLocaleLowerCase()
    if (names.has(normalized)) return 'Названия групп не должны повторяться.'
    names.add(normalized)
  }
  return null
}

async function applyChanges(): Promise<void> {
  if (busy.value) return
  formToasts.resolve('groups-editor')
  const validationError = validateDraft()
  if (validationError) {
    formToasts.notify('groups-editor', validationError)
    return
  }
  busy.value = true
  const monitoring: Record<number, boolean> = {}
  for (const group of draft.groups) {
    for (const host of group.hosts) monitoring[host.id] = monitoringDraft[host.id] ?? true
  }
  try {
    const response = await apiRequest<{ groups: HostGroup[] }>('/hosts/groups/', {
      method: 'PUT',
      body: {
        groups: draft.groups.map((group) => ({
          id: group.id,
          name: group.name.trim(),
          description: group.description.trim(),
          hosts: group.hosts.map((host) => host.id),
        })),
        monitoring,
        deleted_hosts: deletedHostIds.value,
      },
    })
    emit('saved', response.groups)
  } catch (caught) {
    let message = errorMessage(
      caught,
      'Не удалось сохранить группы хостов. Попробуйте ещё раз.',
    )
    if (caught instanceof ApiError && caught.data && typeof caught.data === 'object') {
      const lines = (caught.data as { config_lines?: unknown }).config_lines
      if (Array.isArray(lines)) {
        const configLines = lines.filter((line): line is string => typeof line === 'string')
        if (configLines.length) {
          message +=
            '\n\nОтправленные на роутер строки конфигурации:\n' + configLines.join('\n')
        }
      }
    }
    formToasts.notify('groups-editor', message)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <BaseModal title="Редактор групп" kicker="ХОСТЫ · ГРУППЫ" size="xl" :busy="busy" @close="emit('close')">
    <form
      ref="editorRoot"
      class="groups-editor"
      :class="{
        'is-host-dragging': Boolean(hostDrag?.moved),
        'is-group-dragging': Boolean(dragState?.moved),
      }"
      novalidate
      @submit.prevent="applyChanges"
    >
      <div class="groups-editor-body">
        <div class="groups-editor-toolbar">
          <button type="button" class="btn btn-secondary btn-sm" :disabled="busy" @click="addGroup">
            <AppIcon name="plus" :size="16" />
            Добавить группу
          </button>
        </div>

        <TransitionGroup name="editor-group" tag="div" class="groups-editor-list">
          <article
            v-for="(group, groupIdx) in draft.groups"
            :key="group.uid"
            class="group-editor-card"
            :class="{
              'is-group-dragging': Boolean(dragState?.moved) && dragState?.uid === group.uid,
            }"
            :data-group-uid="group.uid"
            :aria-label="`Группа ${group.name || 'без названия'}`"
          >
            <span
              v-if="isGroupDropBefore(groupIdx)"
              class="group-drop-line"
              aria-hidden="true"
            ></span>
            <header class="group-editor-head">
              <button
                type="button"
                class="drag-handle group-drag-handle"
                :disabled="busy"
                :aria-label="`Перетащить группу ${group.name || 'без названия'}`"
                title="Перетащить группу"
                @pointerdown="startGroupDrag($event, group.uid)"
                @dragstart.prevent
              >
                <span class="grip-dots" aria-hidden="true"><i v-for="n in 6" :key="n"></i></span>
              </button>

              <div class="group-editor-fields">
                <label class="field group-name-field">
                  <span class="field-label">Название</span>
                  <input
                    v-model="group.name"
                    class="field-input group-name-input"
                    type="text"
                    maxlength="100"
                    :disabled="busy"
                    :aria-label="`Название группы ${groupIdx + 1}`"
                  />
                </label>
                <label class="field group-description-field">
                  <span class="field-label">Описание</span>
                  <input
                    v-model="group.description"
                    class="field-input group-description-input"
                    type="text"
                    maxlength="255"
                    placeholder="Необязательно"
                    :disabled="busy"
                    :aria-label="`Описание группы ${groupIdx + 1}`"
                  />
                </label>
              </div>

              <div class="group-editor-actions">
                <button
                  type="button"
                  class="icon-button group-move-button"
                  :disabled="busy || groupIdx === 0"
                  :aria-label="`Поднять группу ${group.name || 'без названия'}`"
                  title="Выше"
                  @click="moveGroupByButton(groupIdx, -1)"
                >
                  <AppIcon name="chevron-up" :size="17" />
                </button>
                <button
                  type="button"
                  class="icon-button group-move-button"
                  :disabled="busy || groupIdx === draft.groups.length - 1"
                  :aria-label="`Опустить группу ${group.name || 'без названия'}`"
                  title="Ниже"
                  @click="moveGroupByButton(groupIdx, 1)"
                >
                  <AppIcon name="chevron-down" :size="17" />
                </button>
                <button
                  type="button"
                  class="icon-button is-danger group-delete-button"
                  :disabled="busy || draft.groups.length <= 1"
                  :aria-label="`Удалить группу ${group.name || 'без названия'}`"
                  :title="draft.groups.length <= 1 ? 'Нельзя удалить последнюю группу' : 'Удалить группу'"
                  @click="requestGroupRemoval(groupIdx)"
                >
                  <AppIcon name="trash" :size="17" />
                </button>
              </div>
            </header>

            <div class="group-editor-meta">
              <span v-if="group.is_default" class="group-default-badge">Основная</span>
              <span>Хостов: {{ group.hosts.length }}</span>
            </div>

            <TransitionGroup name="editor-host" tag="div" class="group-editor-hosts">
              <p
                v-if="!group.hosts.length"
                :key="`empty-${group.uid}`"
                class="group-editor-empty"
                :class="{ 'is-drop-target': isHostDropIntoEmpty(group.uid) }"
              >
                <span
                  v-if="isHostDropIntoEmpty(group.uid)"
                  class="host-drop-line host-drop-line--empty"
                  aria-hidden="true"
                ></span>
                Группа пуста. Перетащите сюда хост, чтобы добавить его в группу.
              </p>
              <div
                v-for="(host, hostIdx) in group.hosts"
                :key="host.id"
                class="group-host-row"
              >
                <span
                  v-if="isHostDropBefore(group.uid, hostIdx)"
                  class="host-drop-line"
                  aria-hidden="true"
                ></span>
                <div
                  class="group-host-item"
                :class="{
                  'is-host-dragging':
                    Boolean(hostDrag?.moved) && hostDrag?.hostId === host.id,
                }"
                  :data-host-id="host.id"
                >
                  <button
                    type="button"
                    class="drag-handle host-drag-handle"
                    :disabled="busy"
                    :aria-label="`Перетащить хост ${host.name}`"
                    title="Перетащить хост"
                    @pointerdown="startHostDrag($event, group.uid, host)"
                    @dragstart.prevent
                  >
                    <span class="grip-dots" aria-hidden="true"><i v-for="n in 6" :key="n"></i></span>
                  </button>
                  <div class="group-host-copy">
                    <span class="group-host-name">{{ host.name }}</span>
                    <span class="group-host-secondary">
                      <span>{{ host.ip || '—' }}</span>
                      <span class="host-id-chip" :title="hostTypeHint(host)">
                        {{ hostTypeCode(host) }}
                      </span>
                    </span>
                  </div>
                  <label
                    class="host-monitor-toggle"
                    :class="{ 'is-off': !monitoringDraft[host.id] }"
                  >
                    <input
                      v-model="monitoringDraft[host.id]"
                      type="checkbox"
                      :disabled="busy"
                      :aria-label="`Мониторинг хоста ${host.name}`"
                    />
                    <span>Мониторинг</span>
                  </label>
                  <label class="group-host-select">
                    <span class="sr-only">Группа для хоста {{ host.name }}</span>
                  <select
                    class="field-input"
                    :value="group.uid"
                    :disabled="busy"
                    :aria-label="`Группа для хоста ${host.name}`"
                    @change="moveHostBySelect(group.uid, host.id, $event)"
                  >
                    <option v-for="option in draft.groups" :key="option.uid" :value="option.uid">
                      {{ option.name || 'Без названия' }}
                    </option>
                  </select>
                  </label>
                  <div class="host-order-actions">
                    <button
                      type="button"
                      class="icon-button host-move-button"
                      :disabled="busy || hostIdx === 0"
                      :aria-label="`Переместить хост ${host.name} выше`"
                      title="Выше"
                      @click="moveHostWithin(group, hostIdx, -1)"
                    >
                      <AppIcon name="chevron-up" :size="15" />
                    </button>
                    <button
                      type="button"
                      class="icon-button host-move-button"
                      :disabled="busy || hostIdx === group.hosts.length - 1"
                      :aria-label="`Переместить хост ${host.name} ниже`"
                      title="Ниже"
                      @click="moveHostWithin(group, hostIdx, 1)"
                    >
                      <AppIcon name="chevron-down" :size="15" />
                    </button>
                    <button
                      type="button"
                      class="icon-button is-danger host-delete-button"
                      :disabled="busy"
                      :aria-label="`Удалить хост ${host.name}`"
                      title="Удалить хост"
                      @click="requestHostRemoval(group.uid, host)"
                    >
                      <AppIcon name="trash" :size="15" />
                    </button>
                  </div>
                </div>
                <span
                  v-if="isHostDropAfterLast(group.uid, hostIdx, group.hosts.length)"
                  class="host-drop-line host-drop-line--after"
                  aria-hidden="true"
                ></span>
              </div>
            </TransitionGroup>
            <span
              v-if="isGroupDropAfterLast(groupIdx)"
              class="group-drop-line group-drop-line--after"
              aria-hidden="true"
            ></span>
          </article>
        </TransitionGroup>
      </div>

      <footer class="groups-editor-footer">
        <p class="groups-editor-footer-note">
          <span>
            Перетаскивайте группы и хосты за маркер слева, чтобы изменить порядок.
            Чтобы перенести хост в другую группу, перетащите его на блок нужной группы
            или выберите группу в списке.
          </span>
          <span>Группы не изменяют конфигурацию роутера.</span>
          <span>
            Флажок мониторинга включает или отключает IP SLA-тест на роутере или
            выполнение команд ping.
          </span>
        </p>
        <div class="groups-editor-buttons">
          <button type="button" class="btn btn-secondary" :disabled="busy" @click="emit('close')">
            Отмена
          </button>
          <button type="submit" class="btn btn-primary" :disabled="busy">
            <span v-if="busy" class="spinner spinner-sm" aria-hidden="true"></span>
            <AppIcon v-else name="check" :size="17" />
            {{ busy ? 'Применяем…' : 'Применить' }}
          </button>
        </div>
      </footer>
    </form>
  </BaseModal>
  <ConfirmDialog
    v-if="pendingRemoval"
    :title="removalTitle"
    :message="removalMessage"
    :confirm-label="removalConfirmLabel"
    :confirm-disabled="removalBlocked"
    :busy="busy"
    tone="danger"
    icon="trash"
    @close="cancelRemoval"
    @confirm="confirmRemoval"
  >
    <div v-if="pendingGroup && pendingGroup.hosts.length" class="group-removal-extra">
      <label class="group-transfer-toggle">
        <input
          v-model="transferHosts"
          type="checkbox"
          :disabled="busy"
        />
        <span>Перенести хосты в другую группу</span>
      </label>
      <label v-if="transferHosts" class="field group-transfer-select">
        <span class="field-label">Группа для переноса</span>
        <select v-model="transferTargetUid" class="field-input" :disabled="busy">
          <option v-for="option in transferTargets" :key="option.uid" :value="option.uid">
            {{ option.name || 'Без названия' }}
          </option>
        </select>
      </label>
    </div>
  </ConfirmDialog>
</template>

<style scoped>
.groups-editor {
  display: flex;
  flex-direction: column;
  min-height: 0;
  max-height: 100%;
  overflow: hidden;
}

.groups-editor-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 18px 26px 20px;
}

.groups-editor-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 14px;
  margin-top: 0;
}

.groups-editor-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-top: 14px;
}

.group-editor-card {
  position: relative;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
  transition:
    border-color 150ms var(--ease),
    box-shadow 150ms var(--ease),
    opacity 150ms var(--ease);
}

.group-editor-card.is-group-dragging,
.group-host-item.is-host-dragging {
  opacity: 0.45;
}

.group-editor-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 12px 0;
}

.drag-handle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 36px;
  flex: none;
  margin-top: 18px;
  border-radius: 6px;
  color: var(--text-3);
  cursor: grab;
  transition:
    background-color 150ms var(--ease),
    color 150ms var(--ease);
}

.drag-handle:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}

.drag-handle:active:not(:disabled) {
  cursor: grabbing;
}

.drag-handle:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.host-drag-handle {
  height: 30px;
  margin-top: 0;
  touch-action: none;
  user-select: none;
  -webkit-user-drag: none;
}

.group-drag-handle {
  touch-action: none;
  user-select: none;
  -webkit-user-drag: none;
}

.grip-dots {
  display: grid;
  grid-template-columns: repeat(2, 4px);
  gap: 3px 4px;
}

.grip-dots i {
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: currentColor;
}

.group-editor-fields {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
  gap: 10px;
  flex: 1;
  min-width: 0;
}

.group-editor-fields .field {
  gap: 4px;
}

.group-editor-fields .field-label {
  font-size: 11px;
}

.group-editor-fields .field-input {
  min-height: 36px;
  padding: 6px 10px;
  font-size: 12.5px;
}

.group-editor-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: none;
  padding-top: 17px;
}

.icon-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  flex: none;
  border-radius: var(--radius-sm);
  color: var(--text-3);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.icon-button:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}

.icon-button.is-danger:hover:not(:disabled) {
  background: var(--danger-soft);
  color: var(--danger);
}

.icon-button:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.group-editor-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px 0 46px;
  color: var(--text-3);
  font-size: 11px;
}

.group-default-badge {
  padding: 2px 7px;
  border: 1px solid var(--accent-border);
  border-radius: var(--radius-pill);
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 10px;
  font-weight: 600;
}

.group-editor-hosts {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 8px 12px 12px 46px;
}

.group-editor-empty {
  position: relative;
  padding: 12px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-md);
  color: var(--text-3);
  font-size: 12px;
  line-height: 1.45;
  text-align: center;
}

.group-editor-empty.is-drop-target {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.group-host-row {
  position: relative;
}

.group-host-item {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  padding: 5px 6px 5px 7px;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  background: var(--surface);
  transition:
    border-color 150ms var(--ease),
    background-color 150ms var(--ease),
    opacity 150ms var(--ease);
}

.host-drop-line {
  position: absolute;
  top: -4px;
  right: 0;
  left: 0;
  z-index: 4;
  height: 2px;
  border-radius: var(--radius-pill);
  background: var(--accent-solid);
  box-shadow:
    0 0 0 1px var(--surface),
    0 0 8px rgb(var(--accent-rgb) / 0.5);
  pointer-events: none;
}

.host-drop-line::before {
  content: '';
  position: absolute;
  top: 50%;
  left: -2px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent-solid);
  transform: translateY(-50%);
}

.host-drop-line--after {
  top: auto;
  bottom: -4px;
}

.host-drop-line--empty {
  top: -9px;
  right: 12px;
  left: 12px;
}

.group-drop-line {
  position: absolute;
  top: -7px;
  right: 0;
  left: 0;
  z-index: 4;
  height: 2px;
  border-radius: var(--radius-pill);
  background: var(--accent-solid);
  box-shadow:
    0 0 0 1px var(--surface),
    0 0 8px rgb(var(--accent-rgb) / 0.5);
  pointer-events: none;
}

.group-drop-line::before {
  content: '';
  position: absolute;
  top: 50%;
  left: -2px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent-solid);
  transform: translateY(-50%);
}

.group-drop-line--after {
  top: auto;
  bottom: -7px;
}

.group-drag-ghost {
  border-color: var(--accent);
  background: var(--surface);
  box-shadow:
    0 16px 40px rgb(15 30 55 / 0.24),
    0 0 0 1px var(--accent-border);
  opacity: 0.96;
  cursor: grabbing;
  transition: none !important;
  will-change: transform;
}

.group-drag-ghost .group-drag-handle {
  cursor: grabbing;
}

.host-drag-ghost {
  border-color: var(--accent);
  background: var(--surface);
  box-shadow:
    0 12px 28px rgb(15 30 55 / 0.2),
    0 0 0 1px var(--accent-border);
  opacity: 0.96;
  cursor: grabbing;
  transition: none !important;
  will-change: transform;
}

.host-drag-ghost .host-drag-handle {
  cursor: grabbing;
}

.group-host-copy {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  flex: 1;
}

.group-host-name {
  overflow: hidden;
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.3;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.group-host-secondary {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--text-3);
  font-size: 11px;
  line-height: 1.3;
}

.host-id-chip {
  padding: 0 5px;
  border: 1px solid var(--border);
  border-radius: 5px;
  color: var(--text-3);
  font-size: 10px;
}

.host-monitor-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
  color: var(--text-2);
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.3;
  white-space: nowrap;
  cursor: pointer;
  user-select: none;
}

.host-monitor-toggle.is-off {
  color: var(--text-3);
}

.host-monitor-toggle input {
  width: 16px;
  height: 16px;
  margin: 0;
  flex: none;
  accent-color: var(--accent);
  cursor: pointer;
}

.host-monitor-toggle input:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.host-monitor-toggle input:disabled {
  cursor: not-allowed;
}

.group-host-select {
  flex: none;
  width: 150px;
}

.group-host-select .field-input {
  width: 100%;
  min-height: 32px;
  padding: 4px 8px;
  font-size: 11.5px;
}

.host-order-actions {
  display: flex;
  gap: 1px;
  flex: none;
}

.host-order-actions .icon-button {
  width: 26px;
  height: 30px;
}

.groups-editor-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
  flex: none;
  padding: 14px 26px;
  border-top: 1px solid var(--border);
  background: var(--surface);
}

.groups-editor-footer-note {
  display: grid;
  gap: 2px;
  color: var(--text-3);
  font-size: 11.5px;
  line-height: 1.4;
}

.group-removal-extra {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-top: 16px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
}

.group-transfer-toggle {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  color: var(--text);
  font-size: 13px;
  line-height: 1.45;
  cursor: pointer;
  user-select: none;
}

.group-transfer-toggle input {
  width: 16px;
  height: 16px;
  margin: 1px 0 0;
  flex: none;
  accent-color: var(--accent);
  cursor: pointer;
}

.group-transfer-select {
  margin: 0;
}

.group-transfer-select .field-input {
  width: 100%;
}

.groups-editor-buttons {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

@media (max-width: 700px) {
  .groups-editor-body {
    padding: 14px 16px 16px;
  }

  .groups-editor-footer {
    padding: 12px 16px;
  }

  .group-editor-fields {
    grid-template-columns: 1fr;
  }

  .group-editor-head {
    flex-wrap: wrap;
    padding: 10px 10px 0;
  }

  .group-editor-fields {
    order: 3;
    flex-basis: calc(100% - 34px);
    margin-left: 34px;
  }

  .group-editor-actions {
    order: 2;
    margin-left: auto;
    padding-top: 17px;
  }

  .group-editor-head > .drag-handle {
    position: absolute;
    margin-top: 25px;
  }

  .group-editor-head {
    position: relative;
  }

  .group-editor-fields {
    margin-left: 0;
    padding-top: 2px;
  }

  .group-editor-meta {
    padding-left: 12px;
  }

  .group-editor-hosts {
    margin-left: 12px;
  }

  .group-host-item {
    flex-wrap: wrap;
  }

  .group-host-copy {
    flex-basis: calc(100% - 70px);
  }

  .group-host-select {
    order: 4;
    width: 100%;
    margin-left: 32px;
  }

  .host-order-actions {
    order: 2;
    margin-left: auto;
  }

  .host-monitor-toggle {
    order: 3;
    margin-left: 32px;
  }
}

/* Плавная FLIP-анимация при перестановке стрелками и перетаскивании. */
.editor-group-move,
.editor-host-move {
  transition: transform 280ms cubic-bezier(0.22, 1, 0.36, 1);
  will-change: transform;
}

@media (prefers-reduced-motion: reduce) {
  .editor-group-move,
  .editor-host-move {
    transition: none;
  }
}
</style>

<style>
body.host-group-drag-active,
body.host-group-drag-active * {
  cursor: grabbing !important;
  user-select: none !important;
  -webkit-user-select: none !important;
}
</style>
