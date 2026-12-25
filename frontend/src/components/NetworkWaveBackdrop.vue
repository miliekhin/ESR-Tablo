<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

interface NetworkNode {
  ox: number
  oy: number
  x: number
  y: number
  phase: number
  phase2: number
  speed: number
  size: number
  brightness: number
}

interface NetworkWave {
  x: number
  y: number
  radius: number
}

const canvas = ref<HTMLCanvasElement | null>(null)

let canvasElement: HTMLCanvasElement | null = null
let hostElement: HTMLElement | null = null
let context: CanvasRenderingContext2D | null = null
let resizeObserver: ResizeObserver | null = null
let motionQuery: MediaQueryList | null = null
let backgroundCache: HTMLCanvasElement | null = null
let glowSprite: HTMLCanvasElement | null = null
let frameId = 0
let width = 0
let height = 0
let dpr = 1
let nodes: NetworkNode[] = []
let waves: NetworkWave[] = []
let lastFrameTime = 0
let lastDrawTime = 0
let reduceMotion = false

// Настройки и палитра адаптированы из preview.html под синий дизайн ESR-3250 Табло.
const settings = {
  spacing: 92,
  connectionDistance: 132,
  movementSpeed: 0.00035,
  movementPower: 20,
  mouseRadius: 185,
  mousePower: 62,
  waveSpeed: 4,
  wavePower: 62,
  lineColor: '118, 166, 255',
  nodeColor: '176, 214, 255',
  lineOpacity: 0.5,
  maxWaveRadius: 900,
}
const DRAW_INTERVAL_MS = 1000 / 30

const mouse = {
  x: -1000,
  y: -1000,
  active: false,
}

function createNodes(): void {
  nodes = []
  const spacing = settings.spacing
  const columns = Math.ceil(width / spacing) + 2
  const rows = Math.ceil(height / spacing) + 2

  for (let row = 0; row < rows; row += 1) {
    for (let column = 0; column < columns; column += 1) {
      const offset = ((row % 2) * spacing) / 2
      const px = column * spacing + offset - spacing
      const py = row * spacing * 0.866 - spacing
      const jitterX = (Math.random() - 0.5) * 55
      const jitterY = (Math.random() - 0.5) * 55

      nodes.push({
        ox: px + jitterX,
        oy: py + jitterY,
        x: px + jitterX,
        y: py + jitterY,
        phase: Math.random() * Math.PI * 2,
        phase2: Math.random() * Math.PI * 2,
        speed: 0.5 + Math.random(),
        size: 0.7 + Math.random() * 1.5,
        brightness: 0.4 + Math.random() * 0.6,
      })
    }
  }
}

function resize(): void {
  if (!canvasElement || !context) return
  const rect = canvasElement.getBoundingClientRect()
  const nextWidth = Math.round(rect.width)
  const nextHeight = Math.round(rect.height)
  const nextDpr = Math.min(window.devicePixelRatio || 1, 2)

  if (nextWidth <= 0 || nextHeight <= 0) {
    stopAnimation()
    width = 0
    height = 0
    nodes = []
    waves = []
    return
  }

  if (nextWidth === width && nextHeight === height && nextDpr === dpr && nodes.length) return

  width = nextWidth
  height = nextHeight
  dpr = nextDpr
  canvasElement.width = Math.round(width * dpr)
  canvasElement.height = Math.round(height * dpr)
  context.setTransform(dpr, 0, 0, dpr, 0, 0)
  buildBackgroundCache()
  createNodes()

  if (reduceMotion) drawStatic()
  else if (!frameId) startAnimation()
}

function paintBackground(target: CanvasRenderingContext2D): void {
  const gradient = target.createLinearGradient(0, 0, width, height)
  gradient.addColorStop(0, '#061225')
  gradient.addColorStop(0.46, '#0a1b38')
  gradient.addColorStop(1, '#071329')
  target.fillStyle = gradient
  target.fillRect(0, 0, width, height)

  const spots = [
    {
      x: width * 0.82,
      y: height * 0.22,
      radius: 300,
      color: '59, 130, 246',
      opacity: 0.2,
    },
    {
      x: width * 0.24,
      y: height * 0.78,
      radius: 260,
      color: '56, 189, 248',
      opacity: 0.1,
    },
    {
      x: width * 0.56,
      y: height * 0.12,
      radius: 210,
      color: '37, 99, 235',
      opacity: 0.12,
    },
  ]

  for (const spot of spots) {
    const glow = target.createRadialGradient(spot.x, spot.y, 0, spot.x, spot.y, spot.radius)
    glow.addColorStop(0, `rgba(${spot.color}, ${spot.opacity})`)
    glow.addColorStop(1, `rgba(${spot.color}, 0)`)
    target.fillStyle = glow
    target.fillRect(
      spot.x - spot.radius,
      spot.y - spot.radius,
      spot.radius * 2,
      spot.radius * 2,
    )
  }
}

function buildBackgroundCache(): void {
  const layer = document.createElement('canvas')
  layer.width = Math.max(1, Math.round(width * dpr))
  layer.height = Math.max(1, Math.round(height * dpr))
  const layerContext = layer.getContext('2d')
  if (!layerContext) return
  layerContext.setTransform(dpr, 0, 0, dpr, 0, 0)
  paintBackground(layerContext)
  backgroundCache = layer
}

function drawBackground(): void {
  if (!context) return
  if (backgroundCache) {
    context.drawImage(backgroundCache, 0, 0, width, height)
    return
  }
  paintBackground(context)
}

function updateNodes(time: number): void {
  for (const point of nodes) {
    let dx = Math.sin(time * settings.movementSpeed * point.speed + point.phase) * settings.movementPower
    let dy = Math.cos(time * settings.movementSpeed * point.speed + point.phase2) * settings.movementPower

    if (mouse.active) {
      const mx = point.ox - mouse.x
      const my = point.oy - mouse.y
      const distance = Math.sqrt(mx * mx + my * my)
      if (distance < settings.mouseRadius && distance > 0) {
        const force = Math.pow(1 - distance / settings.mouseRadius, 2) * settings.mousePower
        dx += (mx / distance) * force
        dy += (my / distance) * force
      }
    }

    for (const wave of waves) {
      const wx = point.ox - wave.x
      const wy = point.oy - wave.y
      const distance = Math.sqrt(wx * wx + wy * wy)
      const delta = distance - wave.radius
      const waveWidth = 75

      if (Math.abs(delta) < waveWidth && distance > 0) {
        const influence = Math.cos((delta / waveWidth) * (Math.PI / 2))
        const fade = Math.max(0, 1 - wave.radius / settings.maxWaveRadius)
        const force = influence * settings.wavePower * fade
        dx += (wx / distance) * force
        dy += (wy / distance) * force
      }
    }

    point.x += (point.ox + dx - point.x) * 0.035
    point.y += (point.oy + dy - point.y) * 0.035
  }
}

function drawConnections(): void {
  if (!context) return
  const maxDistance = settings.connectionDistance
  const maxDistanceSq = maxDistance * maxDistance
  context.lineWidth = 0.8
  context.strokeStyle = `rgb(${settings.lineColor})`

  for (let i = 0; i < nodes.length; i += 1) {
    const first = nodes[i]!
    for (let j = i + 1; j < nodes.length; j += 1) {
      const second = nodes[j]!
      const dx = first.x - second.x
      const dy = first.y - second.y
      const distanceSq = dx * dx + dy * dy

      if (distanceSq < maxDistanceSq) {
        const distance = Math.sqrt(distanceSq)
        context.globalAlpha = (1 - distance / maxDistance) * settings.lineOpacity
        context.beginPath()
        context.moveTo(first.x, first.y)
        context.lineTo(second.x, second.y)
        context.stroke()
      }
    }
  }

  context.globalAlpha = 1
}

function getGlowSprite(): HTMLCanvasElement {
  if (glowSprite) return glowSprite
  const sprite = document.createElement('canvas')
  sprite.width = 32
  sprite.height = 32
  const spriteContext = sprite.getContext('2d')
  if (spriteContext) {
    const glow = spriteContext.createRadialGradient(16, 16, 0, 16, 16, 16)
    glow.addColorStop(0, 'rgba(210, 235, 255, 1)')
    glow.addColorStop(0.16, 'rgba(150, 205, 255, 0.9)')
    glow.addColorStop(0.4, 'rgba(96, 165, 250, 0.45)')
    glow.addColorStop(0.72, 'rgba(59, 130, 246, 0.12)')
    glow.addColorStop(1, 'rgba(59, 130, 246, 0)')
    spriteContext.fillStyle = glow
    spriteContext.fillRect(0, 0, 32, 32)
  }
  glowSprite = sprite
  return sprite
}

function drawNodes(time: number): void {
  if (!context) return
  const glow = getGlowSprite()
  for (const point of nodes) {
    const pulse = 0.7 + Math.sin(time * 0.002 + point.phase) * 0.3
    const alpha = point.brightness * pulse
    const glowSize = 20 + point.size * 5

    context.globalAlpha = alpha * 0.9
    context.drawImage(glow, point.x - glowSize / 2, point.y - glowSize / 2, glowSize, glowSize)

    context.globalAlpha = alpha
    context.beginPath()
    context.fillStyle = 'rgba(235, 245, 255, 0.95)'
    context.arc(point.x, point.y, Math.max(0.5, point.size * 0.55), 0, Math.PI * 2)
    context.fill()
  }
  context.globalAlpha = 1
}

function drawWaves(): void {
  if (!context) return
  for (const wave of waves) {
    const alpha = Math.max(0, 1 - wave.radius / settings.maxWaveRadius)
    context.beginPath()
    context.arc(wave.x, wave.y, wave.radius, 0, Math.PI * 2)
    context.strokeStyle = `rgba(115, 175, 255, ${alpha * 0.5})`
    context.lineWidth = 1.5
    context.shadowColor = '#60a5fa'
    context.shadowBlur = 15
    context.stroke()
    context.shadowBlur = 0
  }
}

function advanceWaves(deltaScale: number): void {
  for (const wave of waves) {
    wave.radius += settings.waveSpeed * deltaScale
  }
  waves = waves.filter((wave) => wave.radius < settings.maxWaveRadius)
}

function drawStatic(): void {
  if (!context) return
  drawBackground()
  drawConnections()
  drawNodes(0)
  drawWaves()
}

function animate(time: number): void {
  if (!context || reduceMotion || width <= 0 || height <= 0) {
    frameId = 0
    return
  }
  if (lastDrawTime && time - lastDrawTime < DRAW_INTERVAL_MS - 0.5) {
    frameId = window.requestAnimationFrame(animate)
    return
  }
  const delta = lastFrameTime ? Math.min(time - lastFrameTime, 64) : 16.67
  lastFrameTime = time
  lastDrawTime = time

  drawBackground()
  updateNodes(time)
  drawConnections()
  drawNodes(time)
  drawWaves()
  advanceWaves(delta / 16.67)

  frameId = window.requestAnimationFrame(animate)
}

function startAnimation(): void {
  stopAnimation()
  waves = []
  if (width <= 0 || height <= 0) return
  if (reduceMotion) {
    drawStatic()
    return
  }
  frameId = window.requestAnimationFrame(animate)
}

function stopAnimation(): void {
  window.cancelAnimationFrame(frameId)
  frameId = 0
  lastFrameTime = 0
  lastDrawTime = 0
}

function updatePointer(event: PointerEvent): void {
  if (!canvasElement) return
  const rect = canvasElement.getBoundingClientRect()
  mouse.x = event.clientX - rect.left
  mouse.y = event.clientY - rect.top
  mouse.active = true
}

function leavePointer(): void {
  mouse.active = false
}

function createWave(event: MouseEvent): void {
  if (!canvasElement || reduceMotion) return
  const rect = canvasElement.getBoundingClientRect()
  waves.push({
    x: event.clientX - rect.left,
    y: event.clientY - rect.top,
    radius: 0,
  })
}

function handleMotionChange(event: MediaQueryListEvent): void {
  reduceMotion = event.matches
  startAnimation()
}

onMounted(() => {
  canvasElement = canvas.value
  hostElement = canvasElement?.parentElement ?? null
  context = canvasElement?.getContext('2d') ?? null
  if (!canvasElement || !hostElement || !context) return

  motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
  reduceMotion = motionQuery.matches
  motionQuery.addEventListener('change', handleMotionChange)

  hostElement.addEventListener('pointermove', updatePointer)
  hostElement.addEventListener('pointerleave', leavePointer)
  hostElement.addEventListener('pointercancel', leavePointer)
  hostElement.addEventListener('click', createWave)

  resizeObserver = new ResizeObserver(resize)
  resizeObserver.observe(canvasElement)
  resize()
})

onBeforeUnmount(() => {
  stopAnimation()
  resizeObserver?.disconnect()
  motionQuery?.removeEventListener('change', handleMotionChange)
  if (hostElement) {
    hostElement.removeEventListener('pointermove', updatePointer)
    hostElement.removeEventListener('pointerleave', leavePointer)
    hostElement.removeEventListener('pointercancel', leavePointer)
    hostElement.removeEventListener('click', createWave)
  }
})
</script>

<template>
  <canvas ref="canvas" class="network-wave-backdrop" aria-hidden="true"></canvas>
</template>

<style scoped>
.network-wave-backdrop {
  position: absolute;
  inset: 0;
  z-index: 0;
  display: block;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
</style>
