<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

/**
 * Упрощённая вытянутая иллюстрация фронтальной панели ESR-3250.
 * Белые контуры имеют фиксированную толщину 7 px, а восемь малых
 * индикаторов одновременно переключаются между жёлтым и красным
 * через случайные интервалы 300–600 мс.
 */
const ledIndexes = [0, 1, 2, 3, 4, 5, 6, 7]
const indicatorTicks = [1, 3, 5, 7]
const portColumns = [0, 1]
const portRows = [0, 1]

const lightsRed = ref(false)
let blinkTimer: number | undefined
let motionQuery: MediaQueryList | undefined

function scheduleBlink(): void {
  if (blinkTimer !== undefined) window.clearTimeout(blinkTimer)
  if (motionQuery?.matches) return

  blinkTimer = window.setTimeout(() => {
    lightsRed.value = !lightsRed.value
    scheduleBlink()
  }, 300 + Math.random() * 300)
}

function onMotionPreferenceChange(): void {
  if (blinkTimer !== undefined) {
    window.clearTimeout(blinkTimer)
    blinkTimer = undefined
  }
  if (motionQuery?.matches) {
    lightsRed.value = false
    return
  }
  scheduleBlink()
}

onMounted(() => {
  motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
  motionQuery.addEventListener('change', onMotionPreferenceChange)
  scheduleBlink()
})

onBeforeUnmount(() => {
  if (blinkTimer !== undefined) window.clearTimeout(blinkTimer)
  motionQuery?.removeEventListener('change', onMotionPreferenceChange)
})
</script>

<template>
  <figure
    class="router-art"
    role="img"
    aria-label="Упрощённая векторная панель Eltex ESR-3250: восемь малых индикаторов одновременно мигают жёлтым и красным, справа — блок из четырёх портов"
  >
    <svg viewBox="0 0 820 206" aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id="ra-halo" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#4c9dff" stop-opacity="0.3" />
          <stop offset="55%" stop-color="#3b86f6" stop-opacity="0.11" />
          <stop offset="100%" stop-color="#3b86f6" stop-opacity="0" />
        </radialGradient>
        <linearGradient id="ra-body" x1="180" y1="24" x2="640" y2="176" gradientUnits="userSpaceOnUse">
          <stop offset="0" stop-color="#1a4775" />
          <stop offset="0.5" stop-color="#0e2c4d" />
          <stop offset="1" stop-color="#07182d" />
        </linearGradient>
        <linearGradient id="ra-top" x1="410" y1="33" x2="410" y2="60" gradientUnits="userSpaceOnUse">
          <stop offset="0" stop-color="#2c6096" />
          <stop offset="1" stop-color="#0d2946" />
        </linearGradient>
        <linearGradient id="ra-panel" x1="410" y1="78" x2="410" y2="162" gradientUnits="userSpaceOnUse">
          <stop offset="0" stop-color="#0c2541" />
          <stop offset="0.55" stop-color="#081c34" />
          <stop offset="1" stop-color="#061426" />
        </linearGradient>
        <linearGradient id="ra-port" x1="672" y1="88" x2="736" y2="152" gradientUnits="userSpaceOnUse">
          <stop offset="0" stop-color="#f9fcff" />
          <stop offset="1" stop-color="#c9dff5" />
        </linearGradient>
        <filter id="ra-soft-shadow" x="-30%" y="-300%" width="160%" height="700%">
          <feGaussianBlur stdDeviation="6" />
        </filter>
      </defs>

      <ellipse cx="410" cy="108" rx="390" ry="98" fill="url(#ra-halo)" />
      <ellipse cx="410" cy="185" rx="286" ry="9" fill="#010817" opacity="0.62" filter="url(#ra-soft-shadow)" />

      <g class="ra-device">
        <!-- Внешний контур корпуса: 7 px -->
        <path
          class="ra-contour ra-body"
          d="M26 66 L122 24 H698 L794 66 V166 Q794 176 784 176 H36 Q26 176 26 166 Z"
          fill="url(#ra-body)"
          stroke="#eef6ff"
          stroke-width="7"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
        />

        <!-- Верхняя плоскость в лёгкой перспективе -->
        <path d="M46 59 L104 34 H716 L774 59 Z" fill="url(#ra-top)" />

        <!-- Фронтальная панель: контур 7 px -->
        <rect
          class="ra-contour"
          x="40"
          y="78"
          width="740"
          height="84"
          rx="10"
          fill="url(#ra-panel)"
          stroke="#eef6ff"
          stroke-width="7"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
        />

        <!-- Тонкие штифты над рядом индикаторов -->
        <g fill="#b5cde4" opacity="0.6">
          <rect
            v-for="index in indicatorTicks"
            :key="`tick-${index}`"
            :x="84 + index * 76 + 9.5"
            y="92"
            width="5"
            height="11"
            rx="2.5"
          />
        </g>

        <!-- Восемь малых индикаторов: все переключаются одновременно -->
        <g class="ra-leds" :class="{ 'ra-leds--red': lightsRed }">
          <rect
            v-for="index in ledIndexes"
            :key="`led-${index}`"
            class="ra-led"
            :x="84 + index * 76"
            y="108"
            width="24"
            height="24"
            rx="4.5"
          />
        </g>

        <!-- Блок из четырёх крупных портов справа -->
        <g>
          <template v-for="column in portColumns" :key="`port-column-${column}`">
            <template v-for="row in portRows" :key="`port-row-${row}`">
              <rect
                :x="672 + column * 38"
                :y="88 + row * 38"
                width="26"
                height="26"
                rx="4"
                fill="url(#ra-port)"
              />
            </template>
          </template>
        </g>
      </g>
    </svg>
  </figure>
</template>

<style scoped>
.router-art {
  width: 100%;
  margin: 0;
  line-height: 0;
}

.router-art svg {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
}

.ra-device {
  filter: drop-shadow(0 18px 24px rgba(1, 8, 22, 0.34));
}

.ra-led {
  fill: #ffd15c;
  filter: drop-shadow(0 0 6px rgba(255, 209, 92, 0.9));
}

.ra-leds--red .ra-led {
  fill: #ff6262;
  filter: drop-shadow(0 0 6px rgba(255, 98, 98, 0.9));
}

@media (prefers-reduced-motion: reduce) {
  .ra-led {
    fill: #ffd15c;
    filter: none;
  }
}
</style>
