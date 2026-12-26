<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import AppIcon from './AppIcon.vue'
import BrandMark from './BrandMark.vue'
import { errorMessage } from '../api/http'
import { useAuthStore } from '../stores/auth'
import { useThemeStore } from '../stores/theme'
import { useToastStore } from '../stores/toast'
import type { SectionKey } from '../types'

const props = defineProps<{
  collapsed: boolean
  mobileOpen: boolean
}>()

const emit = defineEmits<{
  'toggle-collapse': []
  'close-mobile': []
}>()

interface NavItem {
  name: SectionKey
  label: string
  icon: string
}

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const theme = useThemeStore()
const toast = useToastStore()
const loggingOut = ref(false)

const sections: NavItem[] = [
  { name: 'monitoring', label: 'Мониторинг', icon: 'activity' },
  { name: 'hosts', label: 'Хосты', icon: 'server' },
  { name: 'tunnels', label: 'Туннели', icon: 'tunnel' },
  { name: 'routes', label: 'Маршруты', icon: 'route' },
]

const visibleSections = computed(() => sections.filter((item) => auth.canAccess(item.name)))
const settingsOpen = ref(true)
const settingsRouteNames = ['settings-users', 'settings-router']
const inSettings = computed(() => settingsRouteNames.includes(String(route.name)))
const isDark = computed(() => theme.theme === 'dark')
const themeAriaLabel = computed(() =>
  isDark.value ? 'Включить светлую тему' : 'Включить тёмную тему',
)

watch(
  () => route.name,
  (name) => {
    if (settingsRouteNames.includes(String(name))) settingsOpen.value = true
  },
  { immediate: true },
)

function handleSettingsClick(): void {
  if (props.collapsed) {
    // В свёрнутой панели подпункты не видны — сначала разворачиваем её.
    emit('toggle-collapse')
    settingsOpen.value = true
    return
  }
  settingsOpen.value = !settingsOpen.value
}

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
  <aside
    class="sidebar"
    :class="{ 'is-collapsed': collapsed, 'is-open': mobileOpen }"
    aria-label="Боковая панель"
  >
    <div class="sidebar-head">
      <RouterLink :to="auth.homeRoute()" class="brand" aria-label="ESR-3250 Табло — на главную">
        <BrandMark :size="38" />
        <span class="brand-copy">
          <span class="brand-title">ESR-3250</span>
          <span class="brand-subtitle">Табло</span>
        </span>
      </RouterLink>
      <button
        type="button"
        class="collapse-button"
        :aria-label="collapsed ? 'Развернуть боковую панель' : 'Свернуть боковую панель'"
        :title="collapsed ? 'Развернуть меню' : 'Свернуть меню'"
        :aria-expanded="!collapsed"
        @click="emit('toggle-collapse')"
      >
        <AppIcon :name="collapsed ? 'chevrons-right' : 'chevrons-left'" :size="16" />
      </button>
      <button
        type="button"
        class="mobile-close"
        aria-label="Закрыть меню"
        title="Закрыть меню"
        @click="emit('close-mobile')"
      >
        <AppIcon name="close" :size="20" />
      </button>
    </div>

    <nav class="sidebar-nav" aria-label="Разделы">
      <ul class="nav-list">
        <li v-for="item in visibleSections" :key="item.name">
          <RouterLink
            :to="{ name: item.name }"
            class="nav-item"
            :class="{ active: route.name === item.name }"
            :title="collapsed ? item.label : undefined"
            :aria-current="route.name === item.name ? 'page' : undefined"
          >
            <span class="nav-icon"><AppIcon :name="item.icon" :size="20" /></span>
            <span class="nav-label">{{ item.label }}</span>
          </RouterLink>
        </li>

        <li v-if="auth.isAdmin" class="settings-group">
          <button
            type="button"
            class="nav-item nav-parent"
            :class="{ active: inSettings, 'has-open-child': settingsOpen && !collapsed }"
            :aria-expanded="settingsOpen"
            aria-controls="settings-submenu"
            title="Настройки"
            @click="handleSettingsClick"
          >
            <span class="nav-icon"><AppIcon name="settings" :size="20" /></span>
            <span class="nav-label">Настройки</span>
            <AppIcon
              name="chevron-down"
              :size="15"
              class="nav-chevron"
              :class="{ rotated: !settingsOpen }"
            />
          </button>
          <div
            v-show="settingsOpen && !collapsed"
            id="settings-submenu"
            class="submenu"
          >
            <RouterLink
              :to="{ name: 'settings-router' }"
              class="nav-item nav-child"
              :class="{ active: route.name === 'settings-router' }"
              :aria-current="route.name === 'settings-router' ? 'page' : undefined"
            >
              <span class="nav-icon"><AppIcon name="router" :size="18" /></span>
              <span class="nav-label">Роутер</span>
            </RouterLink>
            <RouterLink
              :to="{ name: 'settings-users' }"
              class="nav-item nav-child"
              :class="{ active: route.name === 'settings-users' }"
              :aria-current="route.name === 'settings-users' ? 'page' : undefined"
            >
              <span class="nav-icon"><AppIcon name="users" :size="18" /></span>
              <span class="nav-label">Пользователи</span>
            </RouterLink>
          </div>
        </li>
      </ul>
    </nav>

    <div class="sidebar-footer">
      <button
        type="button"
        class="theme-toggle"
        :aria-label="themeAriaLabel"
        :title="themeAriaLabel"
        :aria-pressed="isDark"
        @click="theme.toggle()"
      >
        <span class="theme-icon"><AppIcon :name="isDark ? 'sun' : 'moon'" :size="19" /></span>
        <span class="theme-switch" :class="{ on: isDark }" aria-hidden="true">
          <span class="theme-thumb"></span>
        </span>
      </button>
      <button
        type="button"
        class="logout-button"
        aria-label="Выйти из системы"
        title="Выйти из системы"
        :disabled="loggingOut"
        @click="logout"
      >
        <span class="logout-icon">
          <span v-if="loggingOut" class="spinner spinner-sm" aria-hidden="true"></span>
          <AppIcon v-else name="logout" :size="19" />
        </span>
        <span class="logout-label">Выйти</span>
      </button>
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  position: fixed;
  inset: 0 auto 0 0;
  z-index: 60;
  display: flex;
  flex-direction: column;
  width: var(--sidebar-w);
  height: 100vh;
  height: 100dvh;
  border-right: 1px solid var(--sidebar-border);
  background: var(--sidebar-bg);
  transition:
    width 240ms var(--ease),
    transform 260ms var(--ease);
}

.sidebar-head {
  position: relative;
  display: flex;
  align-items: center;
  height: var(--topbar-h);
  flex: none;
  padding: 0 20px;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
  border-radius: var(--radius-md);
}

.brand:focus-visible {
  outline-offset: 4px;
}

.brand-copy {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.15;
}

.brand-title {
  color: var(--text);
  font-size: 16px;
  font-weight: 800;
  letter-spacing: 0.015em;
  white-space: nowrap;
}

.brand-subtitle {
  margin-top: 2px;
  color: var(--text-3);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.09em;
  text-transform: uppercase;
}

.collapse-button {
  position: absolute;
  top: 50%;
  right: -13px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: 1px solid var(--sidebar-border);
  border-radius: 50%;
  background: var(--surface);
  color: var(--text-2);
  box-shadow: var(--shadow-xs);
  transform: translateY(-50%);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease),
    border-color var(--dur) var(--ease);
}

.collapse-button:hover {
  border-color: var(--border-strong);
  background: var(--surface-hover);
  color: var(--text);
}

.mobile-close {
  display: none;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  margin-left: auto;
  border-radius: var(--radius-sm);
  color: var(--sidebar-text);
}

.mobile-close:hover {
  background: var(--sidebar-hover);
}

.sidebar-nav {
  flex: 1;
  min-height: 0;
  padding: 14px 14px 12px;
  overflow-y: auto;
  overflow-x: hidden;
}

.nav-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 44px;
  padding: 0 12px;
  border-radius: var(--radius-md);
  color: var(--sidebar-text);
  font-size: 14px;
  font-weight: 500;
  line-height: 1.2;
  text-align: left;
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.nav-item:hover {
  background: var(--sidebar-hover);
  color: var(--text);
}

.nav-item.active {
  background: var(--sidebar-active-bg);
  color: var(--sidebar-active-text);
  font-weight: 600;
}

.nav-item.active::before {
  content: '';
  position: absolute;
  left: -14px;
  top: 50%;
  width: 3px;
  height: 22px;
  border-radius: 0 3px 3px 0;
  background: var(--sidebar-indicator);
  transform: translateY(-50%);
}

.nav-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
}

.nav-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-chevron {
  flex: none;
  color: var(--sidebar-muted);
  transition: transform var(--dur) var(--ease);
}

.nav-chevron.rotated {
  transform: rotate(-90deg);
}

.nav-parent.has-open-child .nav-chevron {
  transform: rotate(180deg);
}

.submenu {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-top: 3px;
  padding-left: 20px;
}

.submenu::before {
  content: '';
  position: absolute;
  top: 6px;
  bottom: 6px;
  left: 22px;
  width: 1px;
  background: var(--sidebar-border);
}

.nav-child {
  min-height: 42px;
  padding-left: 12px;
  font-size: 13.5px;
}

.nav-child.active::before {
  display: none;
}

.sidebar-footer {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 14px 14px;
  border-top: 1px solid var(--sidebar-border);
}

.logout-button {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 44px;
  padding: 5px 10px;
  border-radius: var(--radius-md);
  color: var(--sidebar-text);
  font-size: 14px;
  font-weight: 500;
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

.logout-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 10px;
  background: var(--sidebar-hover);
  color: var(--sidebar-text);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.logout-label {
  min-width: 0;
  white-space: nowrap;
}

.logout-button:hover:not(:disabled) .logout-icon {
  background: transparent;
  color: var(--danger-text);
}

.theme-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  min-height: 54px;
  padding: 7px 10px;
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  color: var(--sidebar-text);
  text-align: left;
  transition:
    background-color var(--dur) var(--ease),
    border-color var(--dur) var(--ease);
}

.theme-toggle:hover {
  border-color: var(--sidebar-border);
  background: var(--sidebar-hover);
}

.theme-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 10px;
  background: var(--sidebar-hover);
  color: var(--sidebar-text);
}

.theme-switch {
  display: inline-flex;
  align-items: center;
  width: 34px;
  height: 20px;
  flex: none;
  padding: 2px;
  border-radius: var(--radius-pill);
  background: var(--border-strong);
  transition: background-color var(--dur) var(--ease);
}

.theme-switch.on {
  background: var(--accent-solid);
}

.theme-thumb {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #ffffff;
  box-shadow: 0 1px 2px rgb(0 0 0 / 0.25);
  transition: transform var(--dur) var(--ease);
}

.theme-switch.on .theme-thumb {
  transform: translateX(14px);
  background: var(--on-accent);
}

/* ---------- Свёрнутая боковая панель ---------- */

.sidebar.is-collapsed {
  width: var(--sidebar-collapsed-w);
}

.sidebar.is-collapsed .sidebar-head {
  justify-content: center;
  padding: 0;
}

.sidebar.is-collapsed .brand-copy,
.sidebar.is-collapsed .nav-label,
.sidebar.is-collapsed .nav-chevron,
.sidebar.is-collapsed .submenu,
.sidebar.is-collapsed .theme-switch,
.sidebar.is-collapsed .logout-label {
  display: none;
}

.sidebar.is-collapsed .sidebar-nav {
  padding-left: 12px;
  padding-right: 12px;
}

.sidebar.is-collapsed .nav-item {
  justify-content: center;
  gap: 0;
  height: 46px;
  padding: 0;
}

.sidebar.is-collapsed .nav-item.active::before {
  left: -12px;
}

.sidebar.is-collapsed .sidebar-footer {
  padding: 12px;
}

.sidebar.is-collapsed .theme-toggle {
  justify-content: center;
  padding: 7px;
}

.sidebar.is-collapsed .logout-button {
  justify-content: center;
  gap: 0;
  padding: 5px;
}

@media (max-width: 960px) {
  .sidebar,
  .sidebar.is-collapsed {
    width: min(300px, calc(100vw - 44px));
    transform: translateX(-102%);
    box-shadow: var(--shadow-lg);
  }

  .sidebar.is-open {
    transform: translateX(0);
  }

  .sidebar.is-collapsed .sidebar-head {
    justify-content: flex-start;
    padding: 0 20px;
  }

  .sidebar.is-collapsed .brand-copy,
  .sidebar.is-collapsed .nav-label,
  .sidebar.is-collapsed .nav-chevron,
  .sidebar.is-collapsed .theme-switch,
  .sidebar.is-collapsed .logout-label {
    display: initial;
  }

  .sidebar.is-collapsed .sidebar-nav {
    padding: 14px 14px 12px;
  }

  .sidebar.is-collapsed .nav-item {
    justify-content: flex-start;
    gap: 12px;
    height: auto;
    min-height: 44px;
    padding: 0 12px;
  }

  .sidebar.is-collapsed .theme-toggle {
    justify-content: space-between;
    padding: 7px 10px;
  }

  .sidebar.is-collapsed .logout-button {
    justify-content: flex-start;
    gap: 10px;
    padding: 5px 10px;
  }

  .collapse-button {
    display: none;
  }

  .mobile-close {
    display: inline-flex;
  }
}
</style>
