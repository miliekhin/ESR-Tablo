import { useToastStore } from '../stores/toast'

/**
 * Показывает ошибки во всплывающих уведомлениях, не повторяя один и тот же
 * текст при фоновых опросах. Новый текст по тому же ключу заменяет прежний
 * тост, а успешный запрос или исправление поля убирает устаревшую ошибку.
 * История сообщений при этом сохраняется.
 */
export function useErrorToasts() {
  const toast = useToastStore()
  const active = new Map<string, { id: number; text: string }>()

  function notify(key: string, message: string): void {
    const text = message.trim()
    if (!text) return
    const current = active.get(key)
    if (current?.text === text) return
    if (current) toast.dismiss(current.id)
    const id = toast.error(text)
    active.set(key, { id, text })
  }

  function resolve(key: string): void {
    const current = active.get(key)
    if (!current) return
    toast.dismiss(current.id)
    active.delete(key)
  }

  return { notify, resolve }
}
