<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import SidebarNav from '../components/SidebarNav.vue'
import TopBar from '../components/TopBar.vue'

const STORAGE_KEY = 'tablo-sidebar-collapsed'
const route = useRoute()

const collapsed = ref(readCollapsed())
const mobileOpen = ref(false)

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

function toggleCollapse(): void {
  collapsed.value = !collapsed.value
  try {
    localStorage.setItem(STORAGE_KEY, collapsed.value ? '1' : '0')
  } catch {
    // ignore storage errors
  }
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && mobileOpen.value) mobileOpen.value = false
}

watch(
  () => route.fullPath,
  () => {
    mobileOpen.value = false
  },
)

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="app-shell" :class="{ 'sidebar-collapsed': collapsed }">
    <a class="skip-link" href="#main-content">Перейти к содержимому</a>

    <SidebarNav
      :collapsed="collapsed"
      :mobile-open="mobileOpen"
      @toggle-collapse="toggleCollapse"
      @close-mobile="mobileOpen = false"
    />

    <Transition name="backdrop">
      <div
        v-if="mobileOpen"
        class="sidebar-backdrop"
        aria-hidden="true"
        @click="mobileOpen = false"
      ></div>
    </Transition>

    <div class="app-content">
      <TopBar @open-menu="mobileOpen = true" />
      <main id="main-content" class="app-main" tabindex="-1">
        <div class="page-container">
          <RouterView v-slot="{ Component, route: currentRoute }">
            <Transition name="page" mode="out-in">
              <component :is="Component" :key="currentRoute.path" />
            </Transition>
          </RouterView>
        </div>
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
  background: var(--gradient-page), var(--bg);
}

.app-content {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 100vh;
  margin-left: var(--sidebar-w);
  transition: margin-left 240ms var(--ease);
}

.sidebar-collapsed .app-content {
  margin-left: var(--sidebar-collapsed-w);
}

.app-main {
  flex: 1;
  min-width: 0;
  outline: none;
}

.page-container {
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  padding: 30px 34px 48px;
}

.sidebar-backdrop {
  position: fixed;
  inset: 0;
  z-index: 55;
  background: var(--backdrop);
  backdrop-filter: blur(2px);
}

.backdrop-enter-active,
.backdrop-leave-active {
  transition: opacity 220ms var(--ease);
}

.backdrop-enter-from,
.backdrop-leave-to {
  opacity: 0;
}

.page-enter-active,
.page-leave-active {
  transition:
    opacity 150ms var(--ease),
    transform 150ms var(--ease);
}

.page-enter-from {
  opacity: 0;
  transform: translateY(6px);
}

.page-leave-to {
  opacity: 0;
  transform: translateY(-3px);
}

@media (max-width: 1100px) {
  .page-container {
    padding: 26px 26px 42px;
  }
}

@media (max-width: 960px) {
  .app-content,
  .sidebar-collapsed .app-content {
    margin-left: 0;
  }
}

@media (max-width: 640px) {
  .page-container {
    padding: 20px 16px 36px;
  }
}
</style>
