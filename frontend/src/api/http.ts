const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS'])

export class ApiError extends Error {
  status: number
  data: unknown

  constructor(status: number, data: unknown, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.data = data
  }
}

type UnauthorizedHandler = () => void
let unauthorizedHandler: UnauthorizedHandler | null = null
let csrfRequest: Promise<void> | null = null

export function registerUnauthorizedHandler(handler: UnauthorizedHandler): void {
  unauthorizedHandler = handler
}

function readCookie(name: string): string | null {
  const prefix = `${name}=`
  for (const part of document.cookie.split(';')) {
    const item = part.trim()
    if (item.startsWith(prefix)) {
      try {
        return decodeURIComponent(item.slice(prefix.length))
      } catch {
        return item.slice(prefix.length)
      }
    }
  }
  return null
}

function networkError(cause: unknown): ApiError {
  if (cause instanceof DOMException && cause.name === 'AbortError') {
    return new ApiError(0, null, 'Запрос отменён.')
  }
  return new ApiError(0, null, 'Не удалось подключиться к серверу. Проверьте соединение и повторите попытку.')
}

async function ensureCsrfToken(): Promise<void> {
  if (readCookie('csrftoken')) return
  if (!csrfRequest) {
    csrfRequest = (async () => {
      let response: Response
      try {
        response = await fetch(`${API_BASE}/api/auth/me/`, {
          method: 'GET',
          credentials: 'include',
          headers: { Accept: 'application/json' },
        })
      } catch (cause) {
        throw networkError(cause)
      }
      if (response.status >= 500) {
        throw new ApiError(response.status, null, 'Сервер временно недоступен. Повторите попытку позже.')
      }
    })().finally(() => {
      csrfRequest = null
    })
  }
  await csrfRequest
}

async function parseBody(response: Response): Promise<unknown> {
  if (response.status === 204) return null
  const contentType = response.headers.get('content-type') ?? ''
  if (contentType.includes('application/json')) {
    try {
      return await response.json()
    } catch {
      return null
    }
  }
  const text = await response.text()
  return text || null
}

function defaultMessage(status: number): string {
  if (status === 400 || status === 422) return 'Проверьте правильность заполнения полей.'
  if (status === 401) return 'Требуется авторизация. Войдите в систему.'
  if (status === 403) return 'Недостаточно прав для выполнения действия.'
  if (status === 404) return 'Запись не найдена. Возможно, её уже удалили.'
  if (status >= 500) return 'Ошибка сервера. Повторите попытку позже.'
  return 'Не удалось выполнить запрос.'
}

function serverDetail(data: unknown): string | null {
  if (data && typeof data === 'object' && !Array.isArray(data)) {
    const detail = (data as Record<string, unknown>).detail
    if (typeof detail === 'string') return detail
  }
  return null
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  query?: Record<string, string | number | undefined>
  signal?: AbortSignal
  skipUnauthorizedHandler?: boolean
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = { Accept: 'application/json' }

  if (!SAFE_METHODS.has(method)) {
    await ensureCsrfToken()
    const token = readCookie('csrftoken')
    if (token) headers['X-CSRFToken'] = token
  }

  let url = `${API_BASE}/api${path}`
  if (options.query) {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(options.query)) {
      if (value !== undefined && value !== '') params.set(key, String(value))
    }
    const queryString = params.toString()
    if (queryString) url += `?${queryString}`
  }

  let body: string | undefined
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }

  let response: Response
  try {
    response = await fetch(url, {
      method,
      headers,
      credentials: 'include',
      body,
      signal: options.signal,
    })
  } catch (cause) {
    throw networkError(cause)
  }

  const data = await parseBody(response)

  if (!response.ok) {
    const error = new ApiError(response.status, data, serverDetail(data) ?? defaultMessage(response.status))
    if (response.status === 401 && !options.skipUnauthorizedHandler) {
      unauthorizedHandler?.()
    }
    throw error
  }

  return data as T
}

/** Преобразует ошибку API в сообщение для пользователя. */
export function errorMessage(error: unknown, fallback = 'Не удалось выполнить действие. Попробуйте ещё раз.'): string {
  if (error instanceof ApiError) return error.message || fallback
  return fallback
}

/** Ошибки валидации DRF: { field: ["текст", ...] } → { field: "текст" }. */
export function fieldErrors(error: unknown): Record<string, string> {
  const result: Record<string, string> = {}
  if (!(error instanceof ApiError) || !error.data || typeof error.data !== 'object' || Array.isArray(error.data)) {
    return result
  }
  for (const [field, value] of Object.entries(error.data as Record<string, unknown>)) {
    if (Array.isArray(value) && value.length > 0) {
      result[field] = String(value[0])
    } else if (typeof value === 'string') {
      result[field] = value
    }
  }
  return result
}
