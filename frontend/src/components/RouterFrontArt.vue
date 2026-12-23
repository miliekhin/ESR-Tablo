<script setup lang="ts">
const rj45Ports = [
  { x: 238, label: '1▽2' },
  { x: 262, label: '3▽4' },
  { x: 286, label: '5▽6' },
  { x: 310, label: '7▽8' },
]
const sfpPorts = [
  { x: 356, label: '1▽2' },
  { x: 377, label: '3▽4' },
  { x: 398, label: '5▽6' },
  { x: 419, label: '7▽8' },
]
const sfp25Ports = [
  { x: 456, label: '1▽2' },
  { x: 480, label: '3▽4' },
]
const cageRows = [147, 178]
</script>

<template>
  <figure
    class="router-art"
    role="img"
    aria-label="Упрощённое векторное изображение фронтальной панели маршрутизатора Eltex ESR-3250: индикаторы, консольный порт, microSD, два USB-порта, блок из восьми портов 1GE Combo и четырёх портов 2.5GE SFP"
  >
    <svg
      class="router-art__svg"
      viewBox="0 0 720 300"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      <defs>
        <radialGradient id="ra-halo" cx="0" cy="0" r="1" gradientTransform="translate(360 165) rotate(90) scale(124 326)">
          <stop stop-color="#3f84ff" stop-opacity=".3" />
          <stop offset=".55" stop-color="#2e6be0" stop-opacity=".09" />
          <stop offset="1" stop-color="#2e6be0" stop-opacity="0" />
        </radialGradient>
        <radialGradient id="ra-green-halo" cx="0" cy="0" r="1" gradientTransform="translate(.5 .5) scale(.5)">
          <stop stop-color="#58eda9" stop-opacity=".65" />
          <stop offset="1" stop-color="#58eda9" stop-opacity="0" />
        </radialGradient>
        <radialGradient id="ra-blue-halo" cx="0" cy="0" r="1" gradientTransform="translate(.5 .5) scale(.5)">
          <stop stop-color="#5bbbff" stop-opacity=".65" />
          <stop offset="1" stop-color="#5bbbff" stop-opacity="0" />
        </radialGradient>
        <radialGradient id="ra-amber-halo" cx="0" cy="0" r="1" gradientTransform="translate(.5 .5) scale(.5)">
          <stop stop-color="#ffbe62" stop-opacity=".5" />
          <stop offset="1" stop-color="#ffbe62" stop-opacity="0" />
        </radialGradient>
        <linearGradient id="ra-lid" x1="360" y1="44" x2="360" y2="95" gradientUnits="userSpaceOnUse">
          <stop stop-color="#2a4b70" />
          <stop offset=".5" stop-color="#1c3553" />
          <stop offset="1" stop-color="#152a43" />
        </linearGradient>
        <linearGradient id="ra-face" x1="360" y1="95" x2="360" y2="259" gradientUnits="userSpaceOnUse">
          <stop stop-color="#1e3550" />
          <stop offset=".24" stop-color="#152a43" />
          <stop offset=".78" stop-color="#0f2036" />
          <stop offset="1" stop-color="#0a182a" />
        </linearGradient>
        <linearGradient id="ra-edge" x1="36" y1="95" x2="684" y2="259" gradientUnits="userSpaceOnUse">
          <stop stop-color="#c3defc" stop-opacity=".78" />
          <stop offset=".42" stop-color="#6b93bd" stop-opacity=".25" />
          <stop offset="1" stop-color="#a9cdee" stop-opacity=".5" />
        </linearGradient>
        <linearGradient id="ra-lid-edge" x1="84" y1="46" x2="642" y2="94" gradientUnits="userSpaceOnUse">
          <stop stop-color="#c6e2ff" stop-opacity=".5" />
          <stop offset=".5" stop-color="#7aa3cc" stop-opacity=".16" />
          <stop offset="1" stop-color="#b1d6fb" stop-opacity=".34" />
        </linearGradient>
        <linearGradient id="ra-cage" x1="0" y1="0" x2="0" y2="1">
          <stop stop-color="#97aec2" />
          <stop offset=".5" stop-color="#58738b" />
          <stop offset="1" stop-color="#7e97ab" />
        </linearGradient>
        <linearGradient id="ra-latch" x1="0" y1="0" x2="0" y2="1">
          <stop stop-color="#c8d8e5" />
          <stop offset="1" stop-color="#7890a3" />
        </linearGradient>
        <linearGradient id="ra-usb" x1="0" y1="0" x2="1" y2="0">
          <stop stop-color="#1f87e8" />
          <stop offset=".5" stop-color="#57b8ff" />
          <stop offset="1" stop-color="#1b6bcc" />
        </linearGradient>
        <linearGradient id="ra-metal" x1="0" y1="0" x2="0" y2="1">
          <stop stop-color="#c8d8e4" />
          <stop offset=".45" stop-color="#728ba0" />
          <stop offset="1" stop-color="#93a9ba" />
        </linearGradient>
        <linearGradient id="ra-sheen" x1="36" y1="95" x2="684" y2="125" gradientUnits="userSpaceOnUse">
          <stop stop-color="#d7ebff" stop-opacity=".24" />
          <stop offset=".38" stop-color="#cde6ff" stop-opacity=".02" />
          <stop offset=".74" stop-color="#b8dcff" stop-opacity=".12" />
          <stop offset="1" stop-color="#b8dcff" stop-opacity="0" />
        </linearGradient>
        <pattern id="ra-hex" width="8" height="7" patternUnits="userSpaceOnUse">
          <path d="M2.6 0h2.8l1.4 1.85L5.4 3.7H2.6L1.2 1.85 2.6 0Z" fill="#04101c" />
          <path d="M6.6 3.5h2.8L10.8 5.35 9.4 7.2H6.6L5.2 5.35 6.6 3.5Z" fill="#04101c" />
        </pattern>
        <filter id="ra-shadow" x="-30%" y="-250%" width="160%" height="600%">
          <feGaussianBlur stdDeviation="8" />
        </filter>
        <clipPath id="ra-face-clip">
          <rect x="36" y="95" width="648" height="164" rx="8" />
        </clipPath>
      </defs>

      <!-- Мягкое свечение и тень под устройством -->
      <ellipse cx="360" cy="165" rx="332" ry="126" fill="url(#ra-halo)" />
      <ellipse cx="360" cy="268" rx="292" ry="10" fill="#010712" opacity=".72" filter="url(#ra-shadow)" />

      <!-- Верхняя крышка в лёгкой перспективе -->
      <path
        d="M36 95 L84 49 Q90 44 97 44 H624 Q632 44 638 50 L684 95 Z"
        fill="url(#ra-lid)"
        stroke="url(#ra-lid-edge)"
        stroke-width="1.1"
      />
      <path d="M120 55 H598" stroke="#d6eaff" stroke-opacity=".1" stroke-width="1" />
      <path d="M64 93 H658" stroke="#d9ecff" stroke-opacity=".15" stroke-width="1" />
      <g fill="#d4e8ff" opacity=".32">
        <circle cx="110" cy="82" r="1.3" />
        <circle cx="610" cy="82" r="1.3" />
        <circle cx="150" cy="58" r="1" />
        <circle cx="570" cy="58" r="1" />
      </g>

      <!-- Передняя панель -->
      <rect x="36" y="95" width="648" height="164" rx="8" fill="url(#ra-face)" />
      <rect
        x="36.5"
        y="95.5"
        width="647"
        height="163"
        rx="7.5"
        stroke="url(#ra-edge)"
        stroke-width="1"
      />
      <path d="M44 100.5 H676" stroke="#e7f4ff" stroke-opacity=".3" stroke-width=".8" stroke-linecap="round" />
      <path d="M44 254 H676" stroke="#020812" stroke-opacity=".55" stroke-width="1" />

      <!-- Перфорация корпуса -->
      <g clip-path="url(#ra-face-clip)">
        <rect x="46" y="103" width="171" height="10" rx="2" fill="url(#ra-hex)" opacity=".9" />
        <rect x="350" y="102" width="324" height="24" rx="2.5" fill="url(#ra-hex)" opacity=".92" />
        <rect x="46" y="247" width="628" height="8" rx="2" fill="url(#ra-hex)" opacity=".88" />
        <rect x="36" y="95" width="648" height="20" fill="url(#ra-sheen)" opacity=".35" />
      </g>
      <rect x="350" y="102" width="324" height="24" rx="2.5" stroke="#a8c9e9" stroke-opacity=".13" />

      <!-- Логотип и модель -->
      <g aria-hidden="true">
        <path d="M49 119.3 L56 114 L63 119.3 L56 124 Z" fill="#eaf4ff" />
        <path d="M51.7 124.8 L56 121.7 L60.3 124.8 L56 128 Z" fill="#7ca7da" />
        <text x="70" y="124.3" class="ra-brand-name">ELTEX</text>
        <text x="106" y="124.3" class="ra-brand-model">ESR-3250</text>
      </g>

      <!-- Светодиодная матрица -->
      <g class="ra-led-labels">
        <text x="49" y="150">Status</text>
        <text x="49" y="165">Alarm</text>
        <text x="49" y="180">User</text>
        <text x="49" y="195">Flash</text>
        <text x="106" y="150">Power</text>
        <text x="106" y="165">Master</text>
        <text x="106" y="180">Fan</text>
        <text x="106" y="195">RPS</text>
      </g>
      <g>
        <!-- Status -->
        <circle cx="88" cy="147.6" r="4.4" fill="url(#ra-green-halo)" />
        <circle cx="88" cy="147.6" r="1.55" fill="#6df0b0" />
        <!-- Power -->
        <circle cx="100" cy="147.6" r="4.4" fill="url(#ra-green-halo)" />
        <circle cx="100" cy="147.6" r="1.55" fill="#6df0b0" />
        <!-- Alarm (выключен) -->
        <circle cx="88" cy="162.6" r="1.55" fill="#162d40" stroke="#52718a" stroke-width=".45" />
        <!-- Master -->
        <circle cx="100" cy="162.6" r="4.4" fill="url(#ra-green-halo)" />
        <circle cx="100" cy="162.6" r="1.55" fill="#6df0b0" />
        <!-- User -->
        <circle cx="88" cy="177.6" r="4.4" fill="url(#ra-blue-halo)" />
        <circle cx="88" cy="177.6" r="1.55" fill="#77cfff" />
        <!-- Fan (выключен) -->
        <circle cx="100" cy="177.6" r="1.55" fill="#162d40" stroke="#52718a" stroke-width=".45" />
        <!-- Flash -->
        <circle cx="88" cy="192.6" r="4.2" fill="url(#ra-green-halo)" />
        <circle cx="88" cy="192.6" r="1.55" fill="#86e3ff" />
        <!-- RPS (выключен) -->
        <circle cx="100" cy="192.6" r="1.55" fill="#162d40" stroke="#52718a" stroke-width=".45" />
      </g>

      <!-- Console -->
      <text x="146" y="136.8" class="ra-micro-label" text-anchor="middle">Console</text>
      <rect x="130" y="142" width="32" height="25" rx="3" fill="url(#ra-metal)" stroke="#d5e6f3" stroke-opacity=".5" stroke-width=".5" />
      <rect x="134" y="146" width="24" height="16.5" rx="1.8" fill="#06121f" stroke="#3d5f79" stroke-width=".5" />
      <path d="M138 152.5 H154 V159.2 Q154 160 153.2 160 H148.5 V163 H143.5 V160 H138.8 Q138 160 138 159.2 Z" fill="#102b40" stroke="#52748e" stroke-width=".45" />
      <path d="M141 152.8V156 M144 152.8V156 M147 152.8V156 M150 152.8V156 M153 152.8V156" stroke="#d5b165" stroke-width=".55" stroke-linecap="round" />

      <!-- microSD -->
      <text x="165" y="154" class="ra-micro-label">microSD</text>
      <rect x="165" y="158.4" width="25" height="5.6" rx="1.4" fill="#06121f" stroke="#486984" stroke-opacity=".8" stroke-width=".5" />
      <rect x="166.7" y="160" width="21.6" height="2.3" rx=".7" fill="#1b344b" />

      <!-- USB 1/2 -->
      <g>
        <rect x="198" y="143" width="14.5" height="40" rx="2.3" fill="url(#ra-metal)" stroke="#d9ebfb" stroke-opacity=".5" stroke-width=".5" />
        <rect x="201.1" y="147.5" width="8.3" height="31" rx="1.3" fill="#05101b" stroke="#365875" stroke-width=".5" />
        <rect x="203.1" y="150.5" width="4.3" height="24" rx=".9" fill="url(#ra-usb)" />
        <path d="M201.1 152.1 H209.4 V156.1 H201.1 Z" fill="#bcd8f0" opacity=".85" />
        <text x="205.2" y="190.4" class="ra-port-caption" text-anchor="middle">USB1</text>
        <rect x="218.8" y="143" width="14.5" height="40" rx="2.3" fill="url(#ra-metal)" stroke="#d9ebfb" stroke-opacity=".5" stroke-width=".5" />
        <rect x="221.9" y="147.5" width="8.3" height="31" rx="1.3" fill="#05101b" stroke="#365875" stroke-width=".5" />
        <rect x="223.9" y="150.5" width="4.3" height="24" rx=".9" fill="url(#ra-usb)" />
        <path d="M221.9 152.1 H230.2 V156.1 H221.9 Z" fill="#bcd8f0" opacity=".85" />
        <text x="226" y="190.4" class="ra-port-caption" text-anchor="middle">USB2</text>
      </g>

      <!-- 8 × RJ45 (1GE Combo) -->
      <g>
        <rect x="232" y="141" width="110" height="69" rx="4" fill="url(#ra-cage)" stroke="#c6dcf0" stroke-opacity=".45" stroke-width=".7" />
        <rect x="238" y="146.5" width="98.5" height="59" rx="2" fill="#07131f" fill-opacity=".9" />
        <g v-for="port in rj45Ports" :key="port.label">
          <text :x="port.x + 10" y="136.6" class="ra-port-label" text-anchor="middle">{{ port.label }}</text>
          <g v-for="y in cageRows" :key="`${port.label}-${y}`" :transform="`translate(${port.x} ${y})`">
            <rect width="20" height="22" rx="2.3" fill="#06121f" stroke="#b5d0e6" stroke-opacity=".48" stroke-width=".55" />
            <path d="M3 4.2 H17 V11.6 Q17 12.5 16.1 12.5 H12.4 V17.2 H7.6 V12.5 H3.9 Q3 12.5 3 11.6 Z" fill="#102639" stroke="#567891" stroke-width=".45" />
            <path d="M6.2 5.2V8.8 M8.6 5.2V8.8 M11 5.2V8.8 M13.4 5.2V8.8" stroke="#d7b263" stroke-width=".55" stroke-linecap="round" opacity=".92" />
            <rect x="2.1" y="2" width="2.2" height="1.5" rx=".6" fill="#62e8aa" />
            <rect x="15.7" y="2" width="2.2" height="1.5" rx=".6" fill="#edbb5d" opacity=".75" />
          </g>
        </g>
        <text x="287" y="224" class="ra-group-caption" text-anchor="middle">1GE Combo</text>
      </g>

      <!-- 8 × SFP (1GE Combo) -->
      <g>
        <rect x="350" y="141" width="92" height="69" rx="4" fill="url(#ra-cage)" stroke="#c6dcf0" stroke-opacity=".45" stroke-width=".7" />
        <rect x="353.2" y="146.5" width="85.6" height="59" rx="2" fill="#07131f" fill-opacity=".9" />
        <g v-for="port in sfpPorts" :key="port.label">
          <text :x="port.x + 9.25" y="136.6" class="ra-port-label" text-anchor="middle">{{ port.label }}</text>
          <g v-for="y in cageRows" :key="`${port.label}-${y}`" :transform="`translate(${port.x} ${y})`">
            <rect width="18.5" height="22" rx="2" fill="#06121f" stroke="#b5d0e6" stroke-opacity=".5" stroke-width=".55" />
            <rect x="1.4" y="2" width="15.7" height="7" rx="1" fill="url(#ra-latch)" />
            <path d="M5.1 5.4 L6.9 6.9 L5.1 8.4 Z M9.4 5.4 L11.2 6.9 L9.4 8.4 Z" fill="#264a66" />
            <rect x="2" y="12" width="14.5" height="7.8" rx=".8" fill="#020912" />
            <path d="M5 15.8 H13.5" stroke="#1c3954" stroke-width=".5" />
          </g>
        </g>
        <text x="396" y="224" class="ra-group-caption" text-anchor="middle">1GE Combo</text>
      </g>

      <!-- 4 × SFP 2.5GE -->
      <g>
        <rect x="450" y="141" width="60" height="69" rx="4" fill="url(#ra-cage)" stroke="#c6dcf0" stroke-opacity=".45" stroke-width=".7" />
        <rect x="453" y="146.5" width="54" height="59" rx="2" fill="#07131f" fill-opacity=".9" />
        <g v-for="port in sfp25Ports" :key="port.label">
          <text :x="port.x + 9.25" y="136.6" class="ra-port-label" text-anchor="middle">{{ port.label }}</text>
          <g v-for="y in cageRows" :key="`${port.label}-${y}`" :transform="`translate(${port.x} ${y})`">
            <rect width="18.5" height="22" rx="2" fill="#06121f" stroke="#b5d0e6" stroke-opacity=".5" stroke-width=".55" />
            <rect x="1.4" y="2" width="15.7" height="7" rx="1" fill="url(#ra-latch)" />
            <path d="M5.1 5.4 L6.9 6.9 L5.1 8.4 Z M9.4 5.4 L11.2 6.9 L9.4 8.4 Z" fill="#264a66" />
            <rect x="2" y="12" width="14.5" height="7.8" rx=".8" fill="#020912" />
            <path d="M5 15.8 H13.5" stroke="#1c3954" stroke-width=".5" />
          </g>
        </g>
        <text x="480" y="224" class="ra-group-caption" text-anchor="middle">2.5GE</text>
      </g>

      <!-- Маркировка лазерного излучения -->
      <g>
        <path d="M524 218.8 L530 228.6 H518 Z" stroke="#bfd9ee" stroke-width=".7" stroke-linejoin="round" />
        <path d="M524 221.4 V225" stroke="#bfd9ee" stroke-width=".7" stroke-linecap="round" />
        <circle cx="524" cy="226.7" r=".42" fill="#bfd9ee" />
        <text x="534" y="220.2" class="ra-warning-label">CLASS 1</text>
        <text x="534" y="225.3" class="ra-warning-label">LASER DEVICE</text>
      </g>
    </svg>
  </figure>
</template>

<style scoped>
.router-art {
  width: 100%;
  max-width: 680px;
  margin: 14px auto 4px;
  flex: none;
  user-select: none;
}

.router-art__svg {
  display: block;
  width: 100%;
  height: auto;
  overflow: visible;
  font-family: 'Segoe UI', 'SF Pro Text', Arial, sans-serif;
}

.router-art__svg text {
  user-select: none;
}

.ra-brand-name {
  fill: #f0f7ff;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.09em;
}

.ra-brand-model {
  fill: #9ec4ee;
  font-size: 7px;
  font-weight: 600;
  letter-spacing: 0.05em;
}

.ra-led-labels text {
  fill: #b6d0ea;
  font-size: 5.9px;
  font-weight: 500;
  letter-spacing: 0.015em;
}

.ra-micro-label {
  fill: #aac8e3;
  font-size: 5.2px;
  font-weight: 500;
  letter-spacing: 0.02em;
}

.ra-port-label {
  fill: #b8d3ec;
  font-size: 5.6px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.ra-port-caption {
  fill: #a6c1dd;
  font-size: 5.2px;
  font-weight: 600;
  letter-spacing: 0.025em;
}

.ra-group-caption {
  fill: #c2daef;
  font-size: 5.7px;
  font-weight: 600;
  letter-spacing: 0.045em;
}

.ra-warning-label {
  fill: #b3cde5;
  font-size: 4.4px;
  font-weight: 600;
  letter-spacing: 0.055em;
}
</style>
