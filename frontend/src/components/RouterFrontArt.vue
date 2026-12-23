<script setup lang="ts">
/**
 * Упрощённая векторная иллюстрация фронтальной панели ESR-3250.
 * Геометрия намеренно лаконична: светлый корпус в лёгкой перспективе,
 * тёмный фронтальный вырез, ряд светодиодов и блок портов.
 * Восемь малых индикаторов поочерёдно вспыхивают зелёным и жёлтым.
 */
const ledIndexes = [0, 1, 2, 3, 4, 5, 6, 7]
const indicatorTicks = [1, 3, 5, 7]
const portColumns = [0, 1]
const portRows = [0, 1]

function ledTone(index: number): string {
  return index % 2 === 0 ? 'ra-led--green' : 'ra-led--amber'
}
</script>

<template>
  <figure
    class="router-art"
    role="img"
    aria-label="Упрощённая векторная панель Eltex ESR-3250: восемь малых индикаторов периодически мигают зелёным и жёлтым, справа — блок из четырёх портов"
  >
    <svg viewBox="0 0 720 300" aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id="ra-halo" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#4c9dff" stop-opacity="0.32" />
          <stop offset="54%" stop-color="#3b86f6" stop-opacity="0.12" />
          <stop offset="100%" stop-color="#3b86f6" stop-opacity="0" />
        </radialGradient>
        <linearGradient id="ra-body" x1="120" y1="28" x2="600" y2="254" gradientUnits="userSpaceOnUse">
          <stop offset="0" stop-color="#ffffff" />
          <stop offset="0.5" stop-color="#eaf3fd" />
          <stop offset="1" stop-color="#bfd7f0" />
        </linearGradient>
        <linearGradient id="ra-window" x1="360" y1="44" x2="360" y2="226" gradientUnits="userSpaceOnUse">
          <stop offset="0" stop-color="#112945" />
          <stop offset="0.55" stop-color="#0a1d36" />
          <stop offset="1" stop-color="#071527" />
        </linearGradient>
        <linearGradient id="ra-port" x1="520" y1="126" x2="592" y2="212" gradientUnits="userSpaceOnUse">
          <stop offset="0" stop-color="#f9fcff" />
          <stop offset="1" stop-color="#c9dff5" />
        </linearGradient>
        <filter id="ra-soft-shadow" x="-30%" y="-300%" width="160%" height="700%">
          <feGaussianBlur stdDeviation="8" />
        </filter>
      </defs>

      <ellipse cx="360" cy="160" rx="332" ry="142" fill="url(#ra-halo)" />
      <ellipse cx="360" cy="266" rx="246" ry="15" fill="#010817" opacity="0.62" filter="url(#ra-soft-shadow)" />

      <g class="ra-device">
        <!-- Корпус: верхняя плоскость уходит в перспективу -->
        <path
          class="ra-body"
          d="M60 88 L144 28 H576 L660 88 V246 Q660 254 652 254 H68 Q60 254 60 246 Z"
          fill="url(#ra-body)"
        />
        <!-- Мягкий блик на верхней грани -->
        <path d="M143 31 H577 L656 86 H64 Z" fill="#ffffff" opacity="0.28" />

        <!-- Окна на верхней и фронтальной плоскостях -->
        <path d="M155 80 L172 46 H548 L565 80 Z" fill="url(#ra-window)" />
        <rect
          x="92"
          y="112"
          width="536"
          height="114"
          rx="8"
          fill="url(#ra-window)"
          stroke="#9fc2e8"
          stroke-opacity="0.24"
          stroke-width="1.2"
        />
        <path d="M93 119 Q93 113 100 113 H620" fill="none" stroke="#d8eaff" stroke-opacity="0.18" stroke-width="1.2" />

        <!-- Тонкие штифты над рядом индикаторов -->
        <g fill="#b5cde4" opacity="0.6">
          <rect
            v-for="index in indicatorTicks"
            :key="`tick-${index}`"
            :x="124 + index * 44 + 10.5"
            y="138"
            width="5"
            height="14"
            rx="2.5"
          />
        </g>

        <!-- Восемь малых индикаторов: зелёные и жёлтые вспышки бегут по ряду -->
        <g class="ra-leds">
          <rect
            v-for="index in ledIndexes"
            :key="`led-${index}`"
            class="ra-led"
            :class="ledTone(index)"
            :x="124 + index * 44"
            y="156"
            width="26"
            height="26"
            rx="5"
            :style="{ animationDelay: `${-index * 0.27}s` }"
          />
        </g>

        <!-- Блок из четырёх крупных портов справа -->
        <g>
          <template v-for="column in portColumns" :key="`port-column-${column}`">
            <template v-for="row in portRows" :key="`port-row-${row}`">
              <rect
                :x="512 + column * 46"
                :y="126 + row * 52"
                width="34"
                height="34"
                rx="5"
                fill="url(#ra-port)"
              />
            </template>
          </template>
        </g>

        <!-- Тонкий контур кромки для собранности силуэта -->
        <path
          d="M60 88 L144 28 H576 L660 88 V246 Q660 254 652 254 H68 Q60 254 60 246 Z"
          fill="none"
          stroke="#ffffff"
          stroke-opacity="0.75"
          stroke-width="1.5"
        />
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
  filter: drop-shadow(0 22px 26px rgba(1, 8, 22, 0.34));
}

.ra-led {
  fill: #eef6ff;
  animation: ra-led-signal 4.8s linear infinite;
}

@keyframes ra-led-signal {
  0%,
  8%,
  24%,
  38%,
  54%,
  100% {
    fill: #eef6ff;
    filter: drop-shadow(0 0 0 rgba(255, 255, 255, 0));
  }

  10%,
  22% {
    fill: #60f2a9;
    filter: drop-shadow(0 0 6px rgba(96, 242, 169, 0.95));
  }

  40%,
  52% {
    fill: #ffd15c;
    filter: drop-shadow(0 0 6px rgba(255, 209, 92, 0.95));
  }
}

@media (prefers-reduced-motion: reduce) {
  .ra-led {
    animation: none;
    filter: none;
  }

  .ra-led--green {
    fill: #60f2a9;
  }

  .ra-led--amber {
    fill: #ffd15c;
  }
}
</style>
