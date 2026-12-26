<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

import {
  isTopModal,
  pushModalLayer,
  removeModalLayer,
  updateModalPanel,
} from '../utils/modalLayers'
import AppIcon from './AppIcon.vue'

const props = withDefaults(
  defineProps<{
    title: string
    kicker?: string
    size?: 'sm' | 'md' | 'lg' | 'xl'
    busy?: boolean
    topLayer?: boolean
  }>(),
  { size: 'md', busy: false, topLayer: false },
)

const emit = defineEmits<{ close: [] }>()

let modalCounter = 0
const uid = `modal-${Date.now()}-${++modalCounter}`
const titleId = `${uid}-title`
const panel = ref<HTMLElement | null>(null)
let previousFocus: HTMLElement | null = null

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

function requestClose(): void {
  if (!props.busy) emit('close')
}

function onKeydown(event: KeyboardEvent): void {
  if (!isTopModal(uid)) return
  if (event.key === 'Escape') {
    event.preventDefault()
    requestClose()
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

onMounted(async () => {
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  updateModalPanel(uid, panel.value)
  pushModalLayer(uid, panel.value)
  window.addEventListener('keydown', onKeydown, true)
  await nextTick()
  updateModalPanel(uid, panel.value)
  if (!panel.value) return
  const preferred = panel.value.querySelector<HTMLElement>('[data-autofocus]')
  const first = panel.value.querySelector<HTMLElement>(FOCUSABLE)
  ;(preferred ?? first ?? panel.value).focus()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown, true)
  const previousLayer = removeModalLayer(uid)
  if (previousFocus?.isConnected) {
    previousFocus.focus({ preventScroll: true })
  } else {
    previousLayer?.panel?.focus({ preventScroll: true })
  }
})
</script>

<template>
  <Teleport to="body">
    <Transition name="modal" appear>
      <div
        class="modal-overlay"
        :class="{ 'modal-overlay--top': topLayer }"
        @mousedown.self="requestClose"
      >
        <section
          ref="panel"
          class="modal-panel"
          :class="`modal-${size}`"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="titleId"
          :aria-busy="busy ? 'true' : undefined"
          tabindex="-1"
        >
          <header class="modal-header">
            <div class="modal-heading">
              <p v-if="kicker" class="modal-kicker">{{ kicker }}</p>
              <h2 :id="titleId">{{ title }}</h2>
            </div>
            <button
              type="button"
              class="modal-close"
              aria-label="Закрыть окно"
              title="Закрыть"
              :disabled="busy"
              @click="requestClose"
            >
              <AppIcon name="close" :size="19" />
            </button>
          </header>
          <div class="modal-slot">
            <slot />
          </div>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.modal-overlay {
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  overflow-y: auto;
  background: var(--backdrop);
  backdrop-filter: blur(3px);
  -webkit-backdrop-filter: blur(3px);
}

.modal-overlay--top {
  z-index: 3000;
}

.modal-panel {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-height: calc(100vh - 40px);
  max-height: calc(100dvh - 40px);
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background: var(--surface);
  box-shadow: var(--shadow-lg);
  outline: none;
}

.modal-sm {
  max-width: 448px;
}

.modal-md {
  max-width: 540px;
}

.modal-lg {
  max-width: 620px;
}

.modal-xl {
  max-width: 860px;
}

.modal-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex: none;
  padding: 23px 24px 0 26px;
}

.modal-heading {
  min-width: 0;
}

.modal-kicker {
  margin-bottom: 5px;
  color: var(--accent-text);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.11em;
  text-transform: uppercase;
}

.modal-heading h2 {
  color: var(--text);
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -0.022em;
  line-height: 1.25;
}

.modal-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex: none;
  margin: -4px -4px 0 0;
  border-radius: var(--radius-sm);
  color: var(--text-3);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.modal-close:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}

.modal-close:disabled {
  opacity: 0.45;
}

.modal-slot {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
}

.modal-enter-active,
.modal-leave-active {
  transition: opacity 180ms var(--ease);
}

.modal-enter-active .modal-panel,
.modal-leave-active .modal-panel {
  transition:
    transform 220ms var(--ease),
    opacity 180ms var(--ease);
}

.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}

.modal-enter-from .modal-panel,
.modal-leave-to .modal-panel {
  opacity: 0;
  transform: translateY(14px) scale(0.975);
}

@media (max-width: 640px) {
  .modal-overlay {
    align-items: flex-end;
    padding: 0;
  }

  .modal-panel,
  .modal-sm,
  .modal-md,
  .modal-lg,
  .modal-xl {
    max-width: none;
    max-height: 92vh;
    max-height: 92dvh;
    border-right: none;
    border-bottom: none;
    border-left: none;
    border-radius: 22px 22px 0 0;
  }

  .modal-header {
    padding: 20px 18px 0 20px;
  }

  .modal-enter-from .modal-panel,
  .modal-leave-to .modal-panel {
    transform: translateY(36px);
  }
}
</style>
