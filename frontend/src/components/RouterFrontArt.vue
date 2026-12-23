<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

/**
 * Плоская контурная иллюстрация фронтальной панели ESR-3250.
 * Геометрия повторяет схему панели: круглый индикатор, группа разъёмов,
 * матрица 2×4 из мигающих индикаторов, экран и два вертикальных разъёма.
 * Контуры корпуса — 3 px; у каждого индикатора матрицы собственный
 * случайный интервал мигания 200–300 мс с чередованием жёлтого и зелёного.
 */
const ledIndexes = [0, 1, 2, 3, 4, 5, 6, 7]

const LED_X = 272
const LED_Y = 96
const LED_SIZE = 20
const LED_COLUMNS = 4
const LED_STEP = 25 // квадрат 20 + зазор 5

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
    200 + Math.random() * 100,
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
    aria-label="Упрощённая векторная панель Eltex ESR-3250: зелёный круглый индикатор, экран и разъёмы; восемь квадратных индикаторов поочерёдно мигают жёлтым и зелёным с индивидуальным случайным интервалом в матрице два на четыре"
  >
    <svg viewBox="0 0 820 206" aria-hidden="true" focusable="false">
      <defs>
        <filter id="ra-soft-shadow" x="-30%" y="-300%" width="160%" height="700%">
          <feGaussianBlur stdDeviation="6" />
        </filter>
      </defs>

      <ellipse cx="410" cy="168" rx="336" ry="8" fill="#010817" opacity="0.62" filter="url(#ra-soft-shadow)" />

      <g class="ra-device">
        <!-- Верхняя плоскость: плоская заливка и контур 3 px -->
        <path
          class="ra-contour ra-top"
          d="M20 76 L111 38 H709 L800 76 Z"
          fill="#0b2542"
          stroke="#eef6ff"
          stroke-width="3"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
        />

        <!-- Фронтальная панель: плоская заливка и контур 3 px -->
        <rect
          class="ra-contour ra-front"
          x="20"
          y="76"
          width="780"
          height="82"
          fill="#123a5e"
          stroke="#eef6ff"
          stroke-width="3"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
        />

        <!-- Разъёмы и элементы панели: тонкие контуры без градиентов -->
        <g class="ra-details">
          <rect class="ra-detail" x="132" y="108" width="34" height="27" rx="2" />
          <rect class="ra-detail" x="176" y="130" width="28" height="8" rx="4" />
          <rect class="ra-detail" x="210" y="108" width="12" height="27" rx="2" />
          <rect class="ra-detail" x="235" y="108" width="12" height="27" rx="2" />
          <rect class="ra-detail ra-display" x="390" y="96" width="106" height="45" rx="3" />
          <rect class="ra-detail" x="513" y="96" width="24" height="45" rx="3" />
          <rect class="ra-detail" x="554" y="96" width="24" height="45" rx="3" />
        </g>

        <!-- Круглый индикатор: непрерывное зелёное свечение -->
        <g class="ra-power-group">
          <circle class="ra-power-halo" cx="96" cy="122" r="18" />
          <circle class="ra-power" cx="96" cy="122" r="9.5" />
        </g>

        <!-- Матрица 2×4 из восьми квадратных индикаторов 20×20 -->
        <g class="ra-leds">
          <rect
            v-for="(isGreen, index) in greenLeds"
            :key="`led-${index}`"
            class="ra-led"
            :class="{ 'ra-led--green': isGreen }"
            :x="LED_X + (index % LED_COLUMNS) * LED_STEP"
            :y="LED_Y + Math.floor(index / LED_COLUMNS) * LED_STEP"
            :width="LED_SIZE"
            :height="LED_SIZE"
            rx="3"
          />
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

.ra-detail {
  fill: #0a213a;
  stroke: #a8c6e3;
  stroke-width: 2;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
}

.ra-display {
  fill: #081c33;
}

.ra-power-halo {
  fill: #4ee59f;
  opacity: 0.16;
  filter: blur(4px);
}

.ra-power {
  fill: #4ee59f;
  filter: drop-shadow(0 0 4px rgba(78, 229, 159, 0.95)) drop-shadow(0 0 9px rgba(78, 229, 159, 0.5));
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
