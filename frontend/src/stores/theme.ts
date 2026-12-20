import { defineStore } from 'pinia'
import { ref } from 'vue'

import type { Theme } from '../types'

const STORAGE_KEY = 'tablo-theme'

export const useThemeStore = defineStore('theme', () => {
  const theme = ref<Theme>('light')

  function apply(next: Theme): void {
    theme.value = next
    document.documentElement.setAttribute('data-theme', next)
    document.documentElement.style.colorScheme = next
  }

  function init(): void {
    let saved: string | null = null
    try {
      saved = localStorage.getItem(STORAGE_KEY)
    } catch {
      saved = null
    }
    if (saved === 'light' || saved === 'dark') {
      apply(saved)
      return
    }
    const prefersDark = window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false
    apply(prefersDark ? 'dark' : 'light')
  }

  function toggle(): void {
    const next: Theme = theme.value === 'light' ? 'dark' : 'light'
    apply(next)
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // Приватный режим или переполненное хранилище — тема просто не запомнится.
    }
  }

  return { theme, init, toggle }
})
