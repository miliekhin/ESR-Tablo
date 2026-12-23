<script setup lang="ts">
import { computed } from 'vue'

import AppIcon from './AppIcon.vue'

type AvailabilityState = 'idle' | 'checking' | 'available' | 'unavailable' | 'error'

const props = defineProps<{
  state: AvailabilityState
  message: string
}>()

const iconName = computed(() => {
  if (props.state === 'available') return 'check'
  if (props.state === 'idle') return 'info'
  return 'alert-circle'
})
</script>

<template>
  <div
    class="router-ping"
    :class="`is-${state}`"
    :data-state="state"
    role="status"
  >
    <span class="router-ping-icon" aria-hidden="true">
      <span v-if="state === 'checking'" class="spinner spinner-sm"></span>
      <AppIcon v-else :name="iconName" :size="15" />
    </span>
    <p>{{ message }}</p>
  </div>
</template>

<style scoped>
.router-ping {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  gap: 8px;
  max-width: 100%;
  min-height: 31px;
  padding: 6px 13px 6px 10px;
  border: 1px solid rgb(168 198 227 / 0.2);
  border-radius: var(--radius-pill);
  background: rgb(10 32 58 / 0.72);
  color: #c4d5eb;
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.35;
  text-align: left;
  transition:
    border-color 240ms var(--ease),
    background-color 240ms var(--ease),
    color 240ms var(--ease);
}

.router-ping p {
  margin: 0;
  overflow-wrap: anywhere;
}

.router-ping-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  flex: none;
  color: #a8c6e3;
}

.router-ping.is-available {
  border-color: rgb(78 229 159 / 0.28);
  background: rgb(10 43 50 / 0.62);
  color: #b8f0d5;
}

.router-ping.is-available .router-ping-icon {
  color: #4ee59f;
}

.router-ping.is-unavailable,
.router-ping.is-error {
  border-color: rgb(255 93 93 / 0.28);
  background: rgb(55 21 36 / 0.62);
  color: #ffc0c0;
}

.router-ping.is-unavailable .router-ping-icon,
.router-ping.is-error .router-ping-icon {
  color: #ff6b6b;
}

.router-ping.is-idle .router-ping-icon {
  color: #91accd;
}

.router-ping-icon .spinner {
  width: 14px;
  height: 14px;
  border-width: 2px;
}
</style>
