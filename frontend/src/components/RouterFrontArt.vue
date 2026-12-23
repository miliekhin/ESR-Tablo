<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

/**
 * Плоская контурная иллюстрация фронтальной панели ESR-3250.
 * Геометрия повторяет схему панели: круглый индикатор, группа разъёмов,
 * матрица 2×4 из разъёмов с маленькими индикаторами, экран и два вертикальных
 * разъёма. Контуры корпуса — 3 px. При доступном роутере левый индикатор
 * каждого разъёма мигает зелёным, правый — жёлтым, у каждого собственный
 * случайный интервал 200–300 мс. При недоступном роутере индикаторы погашены
 * и не мигают, а круглый индикатор светится красным.
 */
const props = withDefaults(
  defineProps<{
    available?: boolean | null
  }>(),
  { available: null },
)

const ledIndexes = [0, 1, 2, 3, 4, 5, 6, 7]

const LED_X = 272
const LED_Y = 96
const LED_SIZE = 20
const LED_COLUMNS = 4
const LED_STEP = 25 // квадрат 20 + зазор 5
const LED_LIGHT_SIZE = 5
const LED_LIGHT_INSET = 3

const ports = ledIndexes.map((index) => {
  const x = LED_X + (index % LED_COLUMNS) * LED_STEP
  const y = LED_Y + Math.floor(index / LED_COLUMNS) * LED_STEP
  const isBottomRow = index >= LED_COLUMNS
  const lightY = y + (isBottomRow ? LED_SIZE - LED_LIGHT_INSET - LED_LIGHT_SIZE : LED_LIGHT_INSET)

  return {
    index,
    x,
    y,
    lights: [
      {
        id: index * 2,
        tone: 'green' as const,
        x: x + LED_LIGHT_INSET,
        y: lightY,
      },
      {
        id: index * 2 + 1,
        tone: 'yellow' as const,
        x: x + LED_SIZE - LED_LIGHT_INSET - LED_LIGHT_SIZE,
        y: lightY,
      },
    ],
  }
})

const lightIndexes = ports.flatMap((port) => port.lights.map((light) => light.id))

// В начале все маленькие индикаторы включены; далее каждый мигает независимо.
const initialLights = (): boolean[] => lightIndexes.map(() => true)
const lightsOn = ref<boolean[]>(initialLights())

const timers = new Map<number, number>()
let motionQuery: MediaQueryList | undefined

function stopTimers(): void {
  for (const timer of timers.values()) window.clearTimeout(timer)
  timers.clear()
}

function scheduleLed(index: number): void {
  const timer = window.setTimeout(
    () => {
      lightsOn.value[index] = !lightsOn.value[index]
      scheduleLed(index)
    },
    200 + Math.random() * 100,
  )
  timers.set(index, timer)
}

function startBlinking(): void {
  stopTimers()
  lightsOn.value = initialLights()
  if (props.available !== true || motionQuery?.matches) return
  for (const index of lightIndexes) scheduleLed(index)
}

function onMotionPreferenceChange(): void {
  startBlinking()
}

onMounted(() => {
  motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
  motionQuery.addEventListener('change', onMotionPreferenceChange)
  startBlinking()
})

watch(() => props.available, startBlinking)

onBeforeUnmount(() => {
  stopTimers()
  motionQuery?.removeEventListener('change', onMotionPreferenceChange)
})

const artLabel = computed(() => {
  const base =
    'Упрощённая векторная панель Eltex ESR-3250: зелёный или красный круглый индикатор, экран и разъёмы; в матрице два на четыре восемь контурных разъёмов с маленькими индикаторами'
  if (props.available === true) {
    return `${base}; круглый индикатор светится зелёным, в каждом разъёме левый маленький индикатор мигает зелёным, правый — жёлтым, с индивидуальным случайным интервалом`
  }
  if (props.available === false) {
    return `${base}; круглый индикатор светится красным, маленькие индикаторы погашены и не мигают`
  }
  return `${base}; доступность роутера проверяется`
})
</script>

<template>
  <figure
    class="router-art"
    role="img"
    :aria-label="artLabel"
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

        <!-- Круглый индикатор: зелёный при доступном роутере, красный при недоступном -->
        <g
          class="ra-power-group"
          :class="{
            'is-available': available === true,
            'is-unavailable': available === false,
            'is-checking': available === null,
          }"
        >
          <circle class="ra-power-halo" cx="96" cy="122" r="18" />
          <circle class="ra-power" cx="96" cy="122" r="9.5" />
        </g>

        <!-- Матрица 2×4 из восьми контурных разъёмов; внутри каждого два маленьких индикатора -->
        <g class="ra-leds">
          <g v-for="port in ports" :key="`port-${port.index}`" class="ra-port">
            <rect
              class="ra-port-frame"
              :x="port.x"
              :y="port.y"
              :width="LED_SIZE"
              :height="LED_SIZE"
              rx="2"
            />
            <rect
              v-for="light in port.lights"
              :key="`light-${light.id}`"
              class="ra-led"
              :class="[
                `ra-led--${light.tone}`,
                { 'is-on': available === true && lightsOn[light.id] },
              ]"
              :x="light.x"
              :y="light.y"
              :width="LED_LIGHT_SIZE"
              :height="LED_LIGHT_SIZE"
              rx="1"
            />
          </g>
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
  fill: #a8c6e3;
  opacity: 0.1;
  filter: blur(4px);
}

.ra-power {
  fill: #a8c6e3;
}

.ra-power-group.is-available .ra-power-halo {
  fill: #4ee59f;
  opacity: 0.16;
}

.ra-power-group.is-available .ra-power {
  fill: #4ee59f;
  filter: drop-shadow(0 0 4px rgba(78, 229, 159, 0.95)) drop-shadow(0 0 9px rgba(78, 229, 159, 0.5));
}

.ra-power-group.is-unavailable .ra-power-halo {
  fill: #ff5d5d;
  opacity: 0.18;
}

.ra-power-group.is-unavailable .ra-power {
  fill: #ff5d5d;
  filter: drop-shadow(0 0 4px rgba(255, 93, 93, 0.95)) drop-shadow(0 0 9px rgba(255, 93, 93, 0.45));
}

.ra-port-frame {
  fill: #0a213a;
  stroke: #a8c6e3;
  stroke-width: 2;
  vector-effect: non-scaling-stroke;
}

.ra-led {
  fill: #0a213a;
  stroke: #a8c6e3;
  stroke-width: 1.25;
  vector-effect: non-scaling-stroke;
}

.ra-led.is-on.ra-led--green {
  fill: #4ee59f;
  stroke: #4ee59f;
  filter: drop-shadow(0 0 2px rgba(78, 229, 159, 0.95)) drop-shadow(0 0 5px rgba(78, 229, 159, 0.45));
}

.ra-led.is-on.ra-led--yellow {
  fill: #ffd15c;
  stroke: #ffd15c;
  filter: drop-shadow(0 0 2px rgba(255, 209, 92, 0.95)) drop-shadow(0 0 5px rgba(255, 209, 92, 0.45));
}

@media (prefers-reduced-motion: reduce) {
  .ra-led.is-on.ra-led--green,
  .ra-led.is-on.ra-led--yellow {
    filter: none;
  }
}
</style>
