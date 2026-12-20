<script setup lang="ts">
withDefaults(defineProps<{ size?: number }>(), { size: 40 })
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 48 48"
    fill="none"
    aria-hidden="true"
    focusable="false"
  >
    <defs>
      <linearGradient id="brand-mark-gradient" x1="4" y1="2" x2="44" y2="46" gradientUnits="userSpaceOnUse">
        <stop stop-color="#4b93ff" />
        <stop offset="1" stop-color="#1f4fd8" />
      </linearGradient>
    </defs>
    <rect width="48" height="48" rx="13" fill="url(#brand-mark-gradient)" />
    <rect x="0.6" y="0.6" width="46.8" height="46.8" rx="12.4" stroke="#ffffff" stroke-opacity="0.16" />
    <path d="M14 33h20M14 16h20M18 33V16M30 33V16M24 24.5h6" stroke="#ffffff" stroke-width="2.4" stroke-linecap="round" />
    <circle cx="18" cy="16" r="3.5" fill="#ffffff" />
    <circle cx="30" cy="33" r="3.5" fill="#bfdbfe" />
    <circle cx="30" cy="16" r="2" fill="#93c5fd" />
  </svg>
</template>
