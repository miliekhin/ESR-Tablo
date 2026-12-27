<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'
import { NOTICE_KIND_LABELS, formatNoticeDate, noticeKindIcon } from '../utils/notifications'

const toast = useToastStore()
const auth = useAuthStore()
const route = useRoute()
const panel = ref<HTMLElement | null>(null)

const FOCUSABLE =
  'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

let previousFocus: HTMLElement | null = null

watch(
  () => auth.user?.id ?? null,
  (id) => toast.setOwner(id),
  { immediate: true },
)

function closePanel(): void {
  toast.closePanel()
}

async function clearNotifications(): Promise<void> {
  toast.clearAll()
  await nextTick()
  panel.value?.focus()
}

function onPanelKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    event.preventDefault()
    toast.closePanel()
    return
  }
  if (event.key !== 'Tab' || !panel.value) return

  const focusable = Array.from(panel.value.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (element) => element.offsetParent !== null || element === document.activeElement,
  )
  if (focusable.length === 0) {
    event.preventDefault()
    panel.value.focus()
    return
  }

  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  const active = document.activeElement
  if (event.shiftKey && (active === first || active === panel.value)) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && active === last) {
    event.preventDefault()
    first.focus()
  }
}

watch(
  () => toast.panelOpen,
  async (open) => {
    if (open) {
      previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
      document.body.classList.add('notifications-open')
      await nextTick()
      panel.value?.focus()
    } else {
      document.body.classList.remove('notifications-open')
      previousFocus?.focus({ preventScroll: true })
      previousFocus = null
    }
  },
)

watch(
  () => route.fullPath,
  () => {
    if (toast.panelOpen) toast.closePanel()
    if (toast.detailId !== null) toast.closeDetail()
  },
)

onBeforeUnmount(() => {
  document.body.classList.remove('notifications-open')
})
</script>

<template>
  <Teleport to="body">
    <Transition name="notifications">
      <div v-if="toast.panelOpen" class="notifications-layer">
        <div class="notifications-scrim" aria-hidden="true" @click="closePanel"></div>

        <aside
          id="notifications-panel"
          ref="panel"
          class="notifications-panel"
          role="dialog"
          aria-modal="true"
          aria-label="Центр уведомлений"
          tabindex="-1"
          @keydown="onPanelKeydown"
        >
          <header class="notifications-head">
            <div class="notifications-heading">
              <p class="notifications-kicker">Центр уведомлений</p>
            </div>
            <button
              type="button"
              class="notifications-close"
              aria-label="Закрыть панель сообщений"
              title="Закрыть"
              @click="closePanel"
            >
              <AppIcon name="close" :size="19" />
            </button>
          </header>

          <div v-if="toast.totalCount" class="notifications-list" role="list" aria-label="Сообщения системы">
            <article
              v-for="notice in toast.orderedHistory"
              :key="notice.id"
              class="notice-card"
              :class="`notice-card--${notice.kind}`"
              role="listitem"
            >
              <button
                type="button"
                class="notice-card-open"
                :aria-label="`${NOTICE_KIND_LABELS[notice.kind]}. ${notice.message}. Открыть сообщение полностью`"
                @click="toast.openDetail(notice.id)"
              >
                <span class="notice-card-chip">
                  <AppIcon :name="noticeKindIcon(notice.kind)" :size="15" />
                  {{ NOTICE_KIND_LABELS[notice.kind] }}
                </span>
                <span class="notice-card-message">{{ notice.message }}</span>
                <time class="notice-card-time" :datetime="new Date(notice.createdAt).toISOString()">
                  {{ formatNoticeDate(notice.createdAt) }}
                </time>
              </button>
              <button
                type="button"
                class="notice-card-close"
                aria-label="Закрыть сообщение"
                title="Закрыть сообщение"
                @click.stop="toast.removeNotice(notice.id)"
              >
                <AppIcon name="close" :size="15" />
              </button>
            </article>
          </div>

          <div v-else class="notifications-empty">
            <span class="notifications-empty-icon">
              <AppIcon name="bell" :size="24" />
            </span>
            <p class="notifications-empty-title">Сообщений пока нет</p>
            <p class="notifications-empty-text">
              Здесь появятся события системы Табло.
            </p>
          </div>

          <footer class="notifications-foot">
            <button
              type="button"
              class="notifications-clear"
              :disabled="toast.totalCount === 0"
              title="Очистить все сообщения"
              @click="clearNotifications"
            >
              <AppIcon name="trash" :size="16" />
              Очистить
            </button>
          </footer>
        </aside>
      </div>
    </Transition>
  </Teleport>

  <BaseModal
    v-if="toast.activeDetail"
    title="Сообщение"
    kicker="Центр уведомлений"
    size="md"
    top-layer
    @close="toast.closeDetail()"
  >
    <div v-if="toast.activeDetail" class="notice-detail">
      <div class="notice-detail-meta">
        <span class="notice-detail-chip" :class="`notice-detail-chip--${toast.activeDetail.kind}`">
          <AppIcon :name="noticeKindIcon(toast.activeDetail.kind)" :size="15" />
          {{ NOTICE_KIND_LABELS[toast.activeDetail.kind] }}
        </span>
        <time class="notice-detail-time" :datetime="new Date(toast.activeDetail.createdAt).toISOString()">
          {{ formatNoticeDate(toast.activeDetail.createdAt) }}
        </time>
      </div>
      <p class="notice-detail-message">{{ toast.activeDetail.message }}</p>
    </div>
  </BaseModal>
</template>

<style scoped>
.notifications-layer {
  position: fixed;
  inset: 0;
  z-index: 2500;
}

.notifications-scrim {
  position: absolute;
  inset: 0;
  background: rgb(4 11 23 / 0.34);
  backdrop-filter: blur(2px);
  -webkit-backdrop-filter: blur(2px);
}

.notifications-panel {
  position: absolute;
  top: 0;
  right: 0;
  display: flex;
  flex-direction: column;
  width: 300px;
  max-width: 100vw;
  height: 100vh;
  height: 100dvh;
  overflow: hidden;
  border-left: 1px solid var(--border);
  background: var(--surface);
  box-shadow: var(--shadow-lg);
  outline: none;
  transition: transform 260ms var(--ease);
}

.notifications-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 22px 14px 18px 20px;
  border-bottom: 1px solid var(--border);
}

.notifications-heading {
  min-width: 0;
}

.notifications-kicker {
  margin: 0;
  color: var(--accent-text);
  font-size: 12px;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.075em;
  text-transform: uppercase;
}

.notifications-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: 9px;
  color: var(--text-3);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.notifications-close:hover {
  background: var(--surface-hover);
  color: var(--text);
}

.notifications-close:focus-visible,
.notice-card-open:focus-visible,
.notice-card-close:focus-visible,
.notifications-clear:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.notifications-list {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  padding: 14px 14px 18px;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
}

.notice-card {
  --notice-color: var(--accent);
  position: relative;
  flex: none;
  max-height: 140px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 14px;
  background: var(--surface-2);
  box-shadow: inset 3px 0 0 var(--notice-color);
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease);
}

.notice-card--warning {
  --notice-color: var(--warning);
}

.notice-card--error {
  --notice-color: var(--danger);
}

.notice-card:hover {
  border-color: var(--border-strong);
  background: var(--surface);
}

.notice-card-open {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  width: 100%;
  padding: 11px 38px 11px 14px;
  border: 0;
  border-radius: 13px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.notice-card-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--notice-color);
  font-size: 10px;
  font-weight: 700;
  line-height: 1.4;
  letter-spacing: 0.055em;
  text-transform: uppercase;
}

.notice-card--info .notice-card-chip {
  color: var(--accent-text);
}

.notice-card-message {
  display: -webkit-box;
  overflow: hidden;
  color: var(--text);
  font-size: 13px;
  font-weight: 500;
  line-height: 1.42;
  white-space: pre-line;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  line-clamp: 3;
}

.notice-card-time {
  color: var(--text-3);
  font-size: 11px;
  line-height: 1.25;
  font-variant-numeric: tabular-nums;
}

.notice-card-close {
  position: absolute;
  top: 8px;
  right: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 8px;
  color: var(--text-3);
  background: transparent;
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.notice-card-close:hover {
  background: var(--surface-hover);
  color: var(--text);
}

.notifications-empty {
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 24px 30px 72px;
  text-align: center;
}

.notifications-empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  margin-bottom: 14px;
  border: 1px solid var(--accent-border);
  border-radius: 16px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.notifications-empty-title {
  margin: 0 0 6px;
  color: var(--text);
  font-size: 15px;
  font-weight: 600;
}

.notifications-empty-text {
  margin: 0;
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.55;
}

.notifications-foot {
  flex: none;
  padding: 12px 14px 14px;
  border-top: 1px solid var(--border);
  background: var(--surface);
}

.notifications-clear {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  min-height: 38px;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  color: var(--text-2);
  font: inherit;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.3;
  transition:
    border-color var(--dur) var(--ease),
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.notifications-clear:hover:not(:disabled) {
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger-text);
}

.notifications-clear:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}

.notifications-enter-active,
.notifications-leave-active {
  transition: opacity 220ms var(--ease);
}

.notifications-enter-from,
.notifications-leave-to {
  opacity: 0;
}

.notifications-enter-from .notifications-panel,
.notifications-leave-to .notifications-panel {
  transform: translateX(100%);
}

.notice-detail-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 12px;
  margin-bottom: 16px;
}

.notice-detail {
  padding: 20px 26px 26px;
}

.notice-detail-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 9px;
  border: 1px solid var(--accent-border);
  border-radius: var(--radius-pill);
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 10.5px;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.notice-detail-chip--warning {
  border-color: var(--warning-border);
  background: var(--warning-soft);
  color: var(--warning);
}

.notice-detail-chip--error {
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger-text);
}

.notice-detail-time {
  color: var(--text-3);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.notice-detail-message {
  margin: 0;
  color: var(--text);
  font-size: 14px;
  line-height: 1.65;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

:global(body.notifications-open) {
  overflow: hidden;
}

@media (max-width: 420px) {
  .notifications-head {
    padding-top: 18px;
  }

  .notifications-list {
    padding-right: 12px;
    padding-left: 12px;
  }

  .notifications-foot {
    padding-right: 12px;
    padding-left: 12px;
  }

  .notice-detail {
    padding: 18px 20px 22px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .notifications-panel,
  .notifications-enter-active,
  .notifications-leave-active,
  .notice-card,
  .notice-card-close,
  .notifications-close,
  .notifications-clear {
    transition: none;
  }
}
</style>
