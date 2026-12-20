import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import type { RouteLocationRaw } from 'vue-router'

import { ApiError, apiRequest } from '../api/http'
import type { Principal, SectionKey } from '../types'

export const SECTION_ORDER: SectionKey[] = ['monitoring', 'hosts', 'tunnels', 'routes']

interface MeResponse {
  user: Principal
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<Principal | null>(null)
  const initialized = ref(false)
  const initializing = ref(false)

  const isAdmin = computed(() => {
    const current = user.value
    return Boolean(current && (current.is_root || current.role === 'admin'))
  })

  function clearSession(): void {
    user.value = null
  }

  function homeRoute(current: Principal | null = user.value): RouteLocationRaw {
    if (!current) return { name: 'login' }
    const firstAllowed = SECTION_ORDER.find((section) => current.allowed_sections.includes(section))
    return firstAllowed ? { name: firstAllowed } : { name: 'no-access' }
  }

  function canAccess(section: SectionKey): boolean {
    return Boolean(user.value?.allowed_sections.includes(section))
  }

  async function fetchMe(): Promise<void> {
    try {
      const response = await apiRequest<MeResponse>('/auth/me/', {
        skipUnauthorizedHandler: true,
      })
      user.value = response.user
    } catch (error) {
      if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
        user.value = null
        return
      }
      throw error
    }
  }

  async function ensureLoaded(): Promise<void> {
    if (initialized.value || initializing.value) return
    initializing.value = true
    try {
      await fetchMe()
    } catch {
      // Сервер может быть временно недоступен — экран входа покажет ошибку при попытке входа.
      user.value = null
    } finally {
      initializing.value = false
      initialized.value = true
    }
  }

  async function login(loginName: string, password: string): Promise<void> {
    const response = await apiRequest<MeResponse>('/auth/login/', {
      method: 'POST',
      body: { login: loginName, password },
      skipUnauthorizedHandler: true,
    })
    user.value = response.user
    initialized.value = true
  }

  async function logout(): Promise<void> {
    await apiRequest<null>('/auth/logout/', { method: 'POST', skipUnauthorizedHandler: true })
    clearSession()
  }

  return {
    user,
    initialized,
    isAdmin,
    clearSession,
    homeRoute,
    canAccess,
    fetchMe,
    ensureLoaded,
    login,
    logout,
  }
})
