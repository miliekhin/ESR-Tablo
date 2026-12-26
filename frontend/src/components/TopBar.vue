<script setup lang="ts">
import { computed } from 'vue'

import AppIcon from './AppIcon.vue'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'

defineEmits<{ 'open-menu': [] }>()

const auth = useAuthStore()
const toast = useToastStore()

const initials = computed(() => {
  const name = auth.user?.full_name?.trim() ?? ''
  if (!name) return '?'
  const words = name.split(/\s+/).filter(Boolean)
  return words
    .slice(0, 2)
    .map((word) => word.charAt(0).toUpperCase())
    .join('')
})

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
    </div>

    <div class="topbar-right">
      <!-- Сюда страницы могут телепортировать свои действия для верхней панели. -->
      <div id="topbar-actions" class="topbar-actions"></div>
      <button
        type="button"
        class="notifications-trigger"
        :class="{ 'is-open': toast.panelOpen }"
        :aria-label="toast.panelOpen ? 'Закрыть сообщения' : 'Открыть сообщения'"
        :aria-expanded="toast.panelOpen"
        aria-controls="notifications-panel"
        :title="toast.panelOpen ? 'Закрыть сообщения' : 'Сообщения'"
        @click="toast.togglePanel()"
      >
        <AppIcon name="bell" :size="20" />
        <span v-if="toast.totalCount" class="notifications-badge" aria-hidden="true">
          {{ toast.totalCount }}
        </span>
      </button>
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

.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: none;
}

.topbar-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  min-width: 0;
}

.notifications-trigger {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  color: var(--text-2);
  transition:
    background-color var(--dur) var(--ease),
    border-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.notifications-trigger:hover,
.notifications-trigger.is-open {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.notifications-trigger:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.notifications-badge {
  position: absolute;
  top: -5px;
  right: -5px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 17px;
  height: 17px;
  padding: 0 4px;
  border-radius: var(--radius-pill);
  background: var(--danger-solid);
  color: #ffffff;
  box-shadow: 0 0 0 2px var(--surface);
  font-size: 9.5px;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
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

  .mobile-menu-button {
    width: 34px;
    height: 34px;
  }

  .topbar-right {
    gap: 6px;
  }

  .notifications-trigger {
    width: 34px;
    height: 34px;
  }
}

@media (max-width: 380px) {
  .user-name {
    max-width: 96px;
  }
}
</style>
