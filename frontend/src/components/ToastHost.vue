<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import { useToastStore } from '../stores/toast'
import { NOTICE_KIND_LABELS, noticeKindIcon } from '../utils/notifications'

const toast = useToastStore()

function releaseFocus(event: FocusEvent, id: number): void {
  const root = event.currentTarget
  if (!(root instanceof HTMLElement)) return
  const next = event.relatedTarget
  if (!(next instanceof Node) || !root.contains(next)) toast.resume(id, 'focus')
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="!toast.panelOpen"
      class="toast-region"
      aria-live="polite"
      aria-label="Уведомления"
    >
      <TransitionGroup name="toast">
        <div
          v-for="item in toast.items"
          :key="item.id"
          class="toast"
          :class="`toast-${item.kind}`"
          :role="item.kind === 'error' ? 'alert' : 'status'"
          @mouseenter="toast.pause(item.id)"
          @mouseleave="toast.resume(item.id)"
          @focusin="toast.pause(item.id, 'focus')"
          @focusout="releaseFocus($event, item.id)"
        >
          <button
            type="button"
            class="toast-open"
            :aria-label="`${NOTICE_KIND_LABELS[item.kind]}. ${item.message}. Открыть сообщение полностью`"
            @click="toast.openDetail(item.id)"
          >
            <span class="toast-icon">
              <AppIcon :name="noticeKindIcon(item.kind)" :size="18" />
            </span>
            <span class="toast-body">
              <span class="toast-kind">{{ NOTICE_KIND_LABELS[item.kind] }}</span>
              <span class="toast-message">{{ item.message }}</span>
            </span>
          </button>
          <button
            type="button"
            class="toast-close"
            aria-label="Закрыть уведомление"
            title="Закрыть"
            @click="toast.dismiss(item.id)"
          >
            <AppIcon name="close" :size="15" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-region {
  position: fixed;
  right: 20px;
  bottom: 18px;
  z-index: 4000;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
  width: min(400px, calc(100vw - 32px));
  max-height: calc(100vh - 24px);
  max-height: calc(100dvh - 24px);
  pointer-events: none;
}

.toast {
  display: flex;
  align-items: flex-start;
  width: 100%;
  max-height: 140px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  color: var(--text);
  box-shadow: var(--shadow-md);
  pointer-events: auto;
  transition:
    border-color var(--dur) var(--ease),
    box-shadow var(--dur) var(--ease);
}

.toast:hover,
.toast:focus-within {
  border-color: var(--border-strong);
}

.toast-open {
  display: flex;
  flex: 1;
  align-items: flex-start;
  gap: 10px;
  min-width: 0;
  padding: 12px 4px 12px 13px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.toast-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  flex: none;
  border-radius: 8px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.toast-warning .toast-icon {
  background: var(--warning-soft);
  color: var(--warning);
}

.toast-error .toast-icon {
  background: var(--danger-soft);
  color: var(--danger-text);
}

.toast-body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.toast-kind {
  color: var(--accent-text);
  font-size: 10.5px;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.055em;
  text-transform: uppercase;
}

.toast-warning .toast-kind {
  color: var(--warning);
}

.toast-error .toast-kind {
  color: var(--danger-text);
}

.toast-message {
  display: -webkit-box;
  overflow: hidden;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.45;
  white-space: pre-line;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  line-clamp: 3;
}

.toast-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex: none;
  margin: 9px 8px 0 0;
  border-radius: 8px;
  color: var(--text-3);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.toast-close:hover {
  background: var(--surface-hover);
  color: var(--text);
}

.toast-open:focus-visible,
.toast-close:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.toast-enter-active,
.toast-leave-active {
  transition:
    opacity 200ms var(--ease),
    transform 200ms var(--ease);
}

.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(10px) scale(0.98);
}

@media (max-width: 600px) {
  .toast-region {
    right: 16px;
    bottom: 14px;
    max-height: calc(100vh - 20px);
    max-height: calc(100dvh - 20px);
  }
}

@media (prefers-reduced-motion: reduce) {
  .toast {
    transition: none;
  }

  .toast-enter-active,
  .toast-leave-active {
    transition: none;
  }
}
</style>
