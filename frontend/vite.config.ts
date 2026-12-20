import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// В dev-режиме /api проксируется на локальный Django (docker compose, backend:8000).
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: false,
      },
    },
  },
  build: {
    sourcemap: false,
  },
})
