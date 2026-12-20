<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import { useToastStore } from '../stores/toast'

const toast = useToastStore()

function iconFor(kind: string): string {
  if (kind === 'success') return 'check'
  if (kind === 'error') return 'alert-circle'
  return 'info'
}
</script>

<template>
  <Teleport to="body">
    <div class="toast-region" aria-live="polite" aria-label="Уведомления">
      <TransitionGroup name="toast">
        <div
          v-for="item in toast.items"
          :key="item.id"
          class="toast"
          :class="`toast-${item.kind}`"
          :role="item.kind === 'error' ? 'alert' : 'status'"
        >
          <span class="toast-icon"><AppIcon :name="iconFor(item.kind)" :size="18" /></span>
          <span class="toast-message">{{ item.message }}</span>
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
  top: 18px;
  right: 20px;
  z-index: 2000;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
  width: min(400px, calc(100vw - 32px));
  pointer-events: none;
}

.toast {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  width: 100%;
  padding: 12px 10px 12px 13px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  color: var(--text);
  box-shadow: var(--shadow-md);
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.45;
  pointer-events: auto;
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

.toast-success .toast-icon {
  background: var(--success-soft);
  color: var(--success-text);
}

.toast-error .toast-icon {
  background: var(--danger-soft);
  color: var(--danger-text);
}

.toast-message {
  flex: 1;
  min-width: 0;
  padding-top: 2px;
  overflow-wrap: anywhere;
}

.toast-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex: none;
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

.toast-enter-active,
.toast-leave-active {
  transition:
    opacity 200ms var(--ease),
    transform 200ms var(--ease);
}

.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(-8px) scale(0.98);
}

@media (max-width: 600px) {
  .toast-region {
    top: 12px;
    right: 16px;
  }
}
</style>
