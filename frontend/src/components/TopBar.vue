<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'

import AppIcon from './AppIcon.vue'
import { errorMessage } from '../api/http'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'

defineEmits<{ 'open-menu': [] }>()

const router = useRouter()
const auth = useAuthStore()
const toast = useToastStore()
const loggingOut = ref(false)

const initials = computed(() => {
  const name = auth.user?.full_name?.trim() ?? ''
  if (!name) return '?'
  const words = name.split(/\s+/).filter(Boolean)
  return words
    .slice(0, 2)
    .map((word) => word.charAt(0).toUpperCase())
    .join('')
})

async function logout(): Promise<void> {
  if (loggingOut.value) return
  loggingOut.value = true
  try {
    await auth.logout()
    await router.replace({ name: 'login' })
  } catch (error) {
    toast.error(errorMessage(error, 'Не удалось выйти из системы. Попробуйте ещё раз.'))
  } finally {
    loggingOut.value = false
  }
}
</script>

<template>
  <header class="topbar">
    <div class="topbar-left">
      <button
        type="button"
        class="mobile-menu-button"
        aria-label="Открыть меню"
        title="Открыть меню"
        @click="$emit('open-menu')"
      >
        <AppIcon name="menu" :size="21" />
      </button>

      <div v-if="auth.user" class="current-user" :title="auth.user.full_name">
        <span class="user-avatar" aria-hidden="true">{{ initials }}</span>
        <span class="user-name">{{ auth.user.full_name }}</span>
      </div>
      <button
        type="button"
        class="logout-button"
        aria-label="Выйти из системы"
        title="Выйти из системы"
        :disabled="loggingOut"
        @click="logout"
      >
        <span v-if="loggingOut" class="spinner spinner-sm" aria-hidden="true"></span>
        <AppIcon v-else name="logout" :size="19" />
      </button>
    </div>

    <div class="topbar-right">
      <span class="project-title">ESR-3250 Табло</span>
    </div>
  </header>
</template>

<style scoped>
.topbar {
  position: sticky;
  top: 0;
  z-index: 40;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: var(--topbar-h);
  padding: 0 32px;
  border-bottom: 1px solid var(--border);
  background: var(--topbar-bg);
  backdrop-filter: blur(14px) saturate(1.25);
  -webkit-backdrop-filter: blur(14px) saturate(1.25);
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.mobile-menu-button {
  display: none;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  color: var(--text-2);
}

.mobile-menu-button:hover {
  background: var(--surface-hover);
  color: var(--text);
}

.current-user {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.user-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border: 1px solid var(--accent-border);
  border-radius: 50%;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.02em;
}

.user-name {
  max-width: 280px;
  overflow: hidden;
  color: var(--text);
  font-size: 13.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.logout-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex: none;
  margin-left: 2px;
  border-radius: var(--radius-sm);
  color: var(--text-3);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.logout-button:hover:not(:disabled) {
  background: var(--danger-soft);
  color: var(--danger-text);
}

.logout-button:disabled {
  opacity: 0.6;
}

.topbar-right {
  display: flex;
  align-items: center;
  flex: none;
}

.project-title {
  color: var(--text);
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.012em;
  white-space: nowrap;
}

@media (max-width: 960px) {
  .topbar {
    padding: 0 20px;
  }

  .mobile-menu-button {
    display: inline-flex;
  }
}

@media (max-width: 560px) {
  .topbar {
    gap: 8px;
    padding: 0 14px;
  }

  .topbar-left {
    gap: 4px;
  }

  .user-avatar {
    display: none;
  }

  .user-name {
    max-width: 128px;
    font-size: 13px;
  }

  .project-title {
    font-size: 13.5px;
    letter-spacing: -0.01em;
  }

  .mobile-menu-button {
    width: 34px;
    height: 34px;
  }
}

@media (max-width: 380px) {
  .project-title {
    font-size: 12.5px;
  }

  .user-name {
    max-width: 96px;
  }
}
</style>
