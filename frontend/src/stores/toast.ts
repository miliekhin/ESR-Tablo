import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

export type NoticeKind = 'info' | 'warning' | 'error'
export type ToastKind = NoticeKind | 'success'

export interface Notice {
  id: number
  kind: NoticeKind
  message: string
  createdAt: number
}

export type Toast = Notice

export const MAX_NOTICES = 32
export const TOAST_DURATION_MS = 5000

const STORAGE_PREFIX = 'esr3250-tablo-notices:v1:'
let nextId = 1

function normalizeKind(kind: ToastKind): NoticeKind {
  return kind === 'success' ? 'info' : kind
}

function isNoticeKind(value: unknown): value is NoticeKind {
  return value === 'info' || value === 'warning' || value === 'error'
}

function readHistory(ownerId: string): Notice[] {
  try {
    const raw = window.localStorage.getItem(`${STORAGE_PREFIX}${ownerId}`)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []

    const restored = parsed.flatMap((entry): Notice[] => {
      if (!entry || typeof entry !== 'object') return []
      const source = entry as Record<string, unknown>
      if (
        typeof source.id !== 'number' ||
        !Number.isFinite(source.id) ||
        !isNoticeKind(source.kind) ||
        typeof source.message !== 'string' ||
        typeof source.createdAt !== 'number' ||
        !Number.isFinite(source.createdAt)
      ) {
        return []
      }
      return [
        {
          id: source.id,
          kind: source.kind,
          message: source.message,
          createdAt: source.createdAt,
        },
      ]
    })

    const history = restored.slice(-MAX_NOTICES)
    for (const notice of history) nextId = Math.max(nextId, notice.id + 1)
    return history
  } catch {
    return []
  }
}

function writeHistory(ownerId: string, notices: Notice[]): void {
  try {
    window.localStorage.setItem(`${STORAGE_PREFIX}${ownerId}`, JSON.stringify(notices))
  } catch {
    // История уведомлений не должна мешать работе интерфейса.
  }
}

export const useToastStore = defineStore('toast', () => {
  const items = ref<Notice[]>([])
  const history = ref<Notice[]>([])
  const panelOpen = ref(false)
  const detailId = ref<number | null>(null)
  const ownerId = ref<string | null>(null)

  const timers = new Map<number, number>()
  const deadlines = new Map<number, number>()
  const paused = new Map<number, { remaining: number; reasons: Set<string> }>()

  const orderedHistory = computed(() => [...history.value].reverse())
  const totalCount = computed(() => history.value.length)
  const activeDetail = computed(
    () =>
      history.value.find((notice) => notice.id === detailId.value) ??
      items.value.find((notice) => notice.id === detailId.value) ??
      null,
  )

  function clearTimer(id: number): void {
    const timer = timers.get(id)
    if (timer !== undefined) {
      window.clearTimeout(timer)
      timers.delete(id)
    }
  }

  function armTimer(id: number, delay: number): void {
    clearTimer(id)
    const wait = Math.max(0, delay)
    const timer = window.setTimeout(() => {
      timers.delete(id)
      deadlines.delete(id)
      dismiss(id)
    }, wait)
    timers.set(id, timer)
    deadlines.set(id, Date.now() + wait)
  }

  function dismiss(id: number): void {
    items.value = items.value.filter((toast) => toast.id !== id)
    clearTimer(id)
    deadlines.delete(id)
    paused.delete(id)
  }

  function pause(id: number, reason = 'pointer'): void {
    if (!items.value.some((toast) => toast.id === id)) return

    const now = Date.now()
    let entry = paused.get(id)
    if (!entry) {
      entry = {
        remaining: Math.max(0, (deadlines.get(id) ?? now + TOAST_DURATION_MS) - now),
        reasons: new Set(),
      }
      paused.set(id, entry)
    }
    if (entry.reasons.has(reason)) return
    entry.reasons.add(reason)
    if (entry.reasons.size === 1) {
      clearTimer(id)
      deadlines.delete(id)
    }
  }

  function resume(id: number, reason = 'pointer'): void {
    const entry = paused.get(id)
    if (!entry || !entry.reasons.delete(reason)) return
    if (entry.reasons.size > 0) return
    paused.delete(id)
    if (items.value.some((toast) => toast.id === id)) armTimer(id, entry.remaining)
  }

  function persist(): void {
    if (ownerId.value !== null) writeHistory(ownerId.value, history.value)
  }

  function show(kind: ToastKind, rawMessage: string): number {
    const id = nextId++
    const notice: Notice = {
      id,
      kind: normalizeKind(kind),
      message: rawMessage.trim() || 'Сообщение без текста',
      createdAt: Date.now(),
    }

    history.value = [...history.value, notice]
    if (history.value.length > MAX_NOTICES) {
      const overflow = history.value.slice(0, history.value.length - MAX_NOTICES)
      history.value = history.value.slice(-MAX_NOTICES)
      for (const old of overflow) {
        if (detailId.value === old.id) detailId.value = null
        dismiss(old.id)
      }
    }

    items.value = [...items.value, notice]
    armTimer(id, TOAST_DURATION_MS)
    persist()
    return id
  }

  const success = (message: string) => show('success', message)
  const error = (message: string) => show('error', message)
  const info = (message: string) => show('info', message)
  const warning = (message: string) => show('warning', message)

  function openPanel(): void {
    panelOpen.value = true
  }

  function closePanel(): void {
    panelOpen.value = false
  }

  function togglePanel(): void {
    panelOpen.value = !panelOpen.value
  }

  function openDetail(id: number): void {
    if (!history.value.some((notice) => notice.id === id) && !items.value.some((notice) => notice.id === id)) {
      return
    }
    detailId.value = id
    if (items.value.some((notice) => notice.id === id)) dismiss(id)
  }

  function closeDetail(): void {
    detailId.value = null
  }

  function removeNotice(id: number): void {
    dismiss(id)
    history.value = history.value.filter((notice) => notice.id !== id)
    if (detailId.value === id) detailId.value = null
    persist()
  }

  function clearAll(): void {
    for (const timer of timers.values()) window.clearTimeout(timer)
    timers.clear()
    deadlines.clear()
    paused.clear()
    items.value = []
    history.value = []
    detailId.value = null
    persist()
  }

  function setOwner(id: string | null): void {
    for (const timer of timers.values()) window.clearTimeout(timer)
    timers.clear()
    deadlines.clear()
    paused.clear()
    items.value = []
    detailId.value = null
    panelOpen.value = false
    ownerId.value = id
    history.value = id === null ? [] : readHistory(id)
  }

  return {
    items,
    history,
    orderedHistory,
    totalCount,
    panelOpen,
    detailId,
    activeDetail,
    show,
    dismiss,
    pause,
    resume,
    success,
    error,
    info,
    warning,
    openPanel,
    closePanel,
    togglePanel,
    openDetail,
    closeDetail,
    removeNotice,
    clearAll,
    setOwner,
  }
})
