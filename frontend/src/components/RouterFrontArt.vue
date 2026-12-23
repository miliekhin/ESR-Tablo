<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

/**
 * Упрощённая вытянутая иллюстрация фронтальной панели ESR-3250.
 * Плоские заливки, белые контуры фиксированной толщины 3 px.
 * Каждый из восьми индикаторов независимо переключается между
 * жёлтым и зелёным через собственный случайный интервал 50–200 мс.
 */
const ledIndexes = [0, 1, 2, 3, 4, 5, 6, 7]
const indicatorTicks = [1, 3, 5, 7]
const portColumns = [0, 1]
const portRows = [0, 1]

const LED_X = 160
const LED_Y = 110
const LED_SIZE = 20
const LED_STEP = 40 // 20 px индикатор + 20 px расстояние между индикаторами
const PORT_X = 600
const PORT_Y = 90
const PORT_SIZE = 20
const PORT_STEP = 40

// Чередование цветов видно сразу; далее каждый индикатор мигает независимо.
const initialLights = (): boolean[] => ledIndexes.map((index) => index % 2 === 1)
const greenLeds = ref<boolean[]>(initialLights())

const timers = new Map<number, number>()
let motionQuery: MediaQueryList | undefined

function stopTimers(): void {
  for (const timer of timers.values()) window.clearTimeout(timer)
  timers.clear()
}

function scheduleLed(index: number): void {
  const timer = window.setTimeout(
    () => {
      greenLeds.value[index] = !greenLeds.value[index]
      scheduleLed(index)
    },
    50 + Math.random() * 150,
  )
  timers.set(index, timer)
}

function startBlinking(): void {
  stopTimers()
  for (const index of ledIndexes) scheduleLed(index)
}

function onMotionPreferenceChange(): void {
  stopTimers()
  greenLeds.value = initialLights()
  if (!motionQuery?.matches) startBlinking()
}

onMounted(() => {
  motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
  motionQuery.addEventListener('change', onMotionPreferenceChange)
  if (!motionQuery.matches) startBlinking()
})

onBeforeUnmount(() => {
  stopTimers()
  motionQuery?.removeEventListener('change', onMotionPreferenceChange)
})
</script>

<template>
  <figure
    class="router-art"
    role="img"
    aria-label="Упрощённая векторная панель Eltex ESR-3250: восемь индикаторов поочерёдно мигают жёлтым и зелёным с индивидуальным случайным интервалом, справа — блок из четырёх портов"
  >
    <svg viewBox="0 0 820 206" aria-hidden="true" focusable="false">
      <defs>
        <filter id="ra-soft-shadow" x="-30%" y="-300%" width="160%" height="700%">
          <feGaussianBlur stdDeviation="6" />
        </filter>
      </defs>

      <ellipse cx="410" cy="185" rx="286" ry="9" fill="#010817" opacity="0.62" filter="url(#ra-soft-shadow)" />

      <g class="ra-device">
        <!-- Внешний контур корпуса: 3 px, плоская заливка -->
        <path
          class="ra-contour ra-body"
          d="M26 66 L122 24 H698 L794 66 V166 Q794 176 784 176 H36 Q26 176 26 166 Z"
          fill="#123a5e"
          stroke="#eef6ff"
          stroke-width="3"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
        />

        <!-- Верхняя плоскость в лёгкой перспективе -->
        <path class="ra-top" d="M46 59 L104 34 H716 L774 59 Z" fill="#0b2542" />

        <!-- Фронтальная панель: контур 3 px, плоская заливка -->
        <rect
          class="ra-contour ra-panel"
          x="40"
          y="78"
          width="740"
          height="84"
          rx="10"
          fill="#081a30"
          stroke="#eef6ff"
          stroke-width="3"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
        />

        <!-- Тонкие штифты над рядом индикаторов -->
        <g fill="#93adc7" opacity="0.62">
          <rect
            v-for="index in indicatorTicks"
            :key="`tick-${index}`"
            :x="LED_X + index * LED_STEP + 8"
            y="92"
            width="4"
            height="10"
            rx="2"
          />
        </g>

        <!-- Восемь индикаторов 20×20 px с независимым случайным миганием -->
        <g class="ra-leds">
          <rect
            v-for="(isGreen, index) in greenLeds"
            :key="`led-${index}`"
            class="ra-led"
            :class="{ 'ra-led--green': isGreen }"
            :x="LED_X + index * LED_STEP"
            :y="LED_Y"
            :width="LED_SIZE"
            :height="LED_SIZE"
            rx="4"
          />
        </g>

        <!-- Блок из четырёх портов справа -->
        <g fill="#eef6ff">
          <template v-for="column in portColumns" :key="`port-column-${column}`">
            <template v-for="row in portRows" :key="`port-row-${row}`">
              <rect
                class="ra-port"
                :x="PORT_X + column * PORT_STEP"
                :y="PORT_Y + row * PORT_STEP"
                :width="PORT_SIZE"
                :height="PORT_SIZE"
                rx="4"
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
  filter: drop-shadow(0 0 3px rgba(255, 209, 92, 0.85));
}

.ra-led.ra-led--green {
  fill: #4ee59f;
  filter: drop-shadow(0 0 3px rgba(78, 229, 159, 0.85));
}

@media (prefers-reduced-motion: reduce) {
  .ra-led,
  .ra-led.ra-led--green {
    filter: none;
  }
}
</style>
