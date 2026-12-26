<script setup lang="ts">
import NotificationCenter from './components/NotificationCenter.vue'
import ToastHost from './components/ToastHost.vue'
</script>

<template>
  <RouterView />
  <ToastHost />
  <NotificationCenter />
</template>
