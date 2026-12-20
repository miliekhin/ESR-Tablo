import { defineStore } from 'pinia'
import { ref } from 'vue'

export type ToastKind = 'success' | 'error' | 'info'

export interface Toast {
  id: number
  kind: ToastKind
  message: string
}

let nextId = 1

export const useToastStore = defineStore('toast', () => {
  const items = ref<Toast[]>([])
  const timers = new Map<number, number>()

  function dismiss(id: number): void {
    items.value = items.value.filter((toast) => toast.id !== id)
    const timer = timers.get(id)
    if (timer !== undefined) {
      window.clearTimeout(timer)
      timers.delete(id)
    }
  }

  function show(kind: ToastKind, message: string): number {
    const id = nextId++
    items.value = [...items.value.slice(-2), { id, kind, message }]
    const timer = window.setTimeout(() => dismiss(id), kind === 'error' ? 7000 : 4500)
    timers.set(id, timer)
    return id
  }

  const success = (message: string) => show('success', message)
  const error = (message: string) => show('error', message)
  const info = (message: string) => show('info', message)

  return { items, show, dismiss, success, error, info }
})
