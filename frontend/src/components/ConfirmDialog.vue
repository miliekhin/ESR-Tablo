<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import BaseModal from './BaseModal.vue'

withDefaults(
  defineProps<{
    title: string
    message: string
    confirmLabel: string
    cancelLabel?: string
    tone?: 'danger' | 'primary'
    icon?: string
    busy?: boolean
    confirmDisabled?: boolean
  }>(),
  {
    cancelLabel: 'Отмена',
    tone: 'primary',
    icon: 'alert-circle',
    busy: false,
    confirmDisabled: false,
  },
)

const emit = defineEmits<{ close: []; confirm: [] }>()
</script>

<template>
  <BaseModal :title="title" size="sm" :busy="busy" @close="emit('close')">
    <div class="confirm-body">
      <div class="confirm-message">
        <span class="confirm-icon" :class="`tone-${tone}`">
          <AppIcon :name="icon" :size="22" />
        </span>
        <p>{{ message }}</p>
      </div>
      <slot />
    </div>
    <footer class="confirm-footer">
      <button type="button" class="btn btn-secondary" data-autofocus :disabled="busy" @click="emit('close')">
        {{ cancelLabel }}
      </button>
      <button
        type="button"
        class="btn"
        :class="tone === 'danger' ? 'btn-danger' : 'btn-primary'"
        :disabled="busy || confirmDisabled"
        @click="emit('confirm')"
      >
        <span v-if="busy" class="spinner spinner-sm" aria-hidden="true"></span>
        {{ confirmLabel }}
      </button>
    </footer>
  </BaseModal>
</template>

<style scoped>
.confirm-body {
  padding: 16px 26px 6px;
}

.confirm-message {
  display: flex;
  align-items: flex-start;
  gap: 13px;
}

.confirm-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  flex: none;
  border-radius: 13px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.confirm-icon.tone-danger {
  background: var(--danger-soft);
  color: var(--danger-text);
}

.confirm-message p {
  padding-top: 1px;
  color: var(--text-2);
  font-size: 14px;
  line-height: 1.62;
  overflow-wrap: anywhere;
}

.confirm-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 22px 26px 22px;
}

@media (max-width: 640px) {
  .confirm-body {
    padding: 16px 20px 6px;
  }

  .confirm-footer {
    padding: 20px 20px 20px;
  }

  .confirm-footer .btn {
    flex: 1;
  }
}
</style>
