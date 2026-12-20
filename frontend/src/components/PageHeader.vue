<script setup lang="ts">
defineProps<{
  kicker?: string
  title: string
  description?: string
}>()
</script>

<template>
  <header class="page-header">
    <div class="page-header-copy">
      <p v-if="kicker" class="page-kicker">{{ kicker }}</p>
      <h1>{{ title }}</h1>
      <p v-if="description" class="page-description">{{ description }}</p>
    </div>
    <div v-if="$slots.actions" class="page-actions">
      <slot name="actions" />
    </div>
  </header>
</template>

<style scoped>
.page-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 24px;
}

.page-header-copy {
  min-width: 0;
}

.page-kicker {
  margin-bottom: 7px;
  color: var(--accent-text);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

h1 {
  color: var(--text);
  font-size: clamp(25px, 2.4vw, 32px);
  font-weight: 700;
  letter-spacing: -0.03em;
  line-height: 1.15;
}

.page-description {
  max-width: 680px;
  margin-top: 7px;
  color: var(--text-2);
  font-size: 14px;
  line-height: 1.55;
}

.page-actions {
  display: flex;
  align-items: center;
  flex: none;
  gap: 10px;
}

@media (max-width: 640px) {
  .page-header {
    flex-direction: column;
    align-items: stretch;
    gap: 16px;
    margin-bottom: 20px;
  }

  .page-actions {
    width: 100%;
  }

  .page-actions :deep(.btn) {
    flex: 1;
  }
}
</style>
