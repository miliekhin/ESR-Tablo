<script setup lang="ts">
import { computed } from 'vue'

import AppIcon from '../components/AppIcon.vue'
import PageHeader from '../components/PageHeader.vue'
import type { SectionKey } from '../types'

const props = defineProps<{
  title: string
  section: SectionKey
}>()

const content: Record<SectionKey, { icon: string; description: string }> = {
  monitoring: {
    icon: 'activity',
    description: 'Обзор состояния роутера и ключевые показатели работы сети.',
  },
  hosts: {
    icon: 'server',
    description: 'Устройства и узлы, подключённые к роутеру ESR-3250.',
  },
  tunnels: {
    icon: 'tunnel',
    description: 'Соединения и туннели между сегментами сети.',
  },
  routes: {
    icon: 'route',
    description: 'Таблица маршрутизации и пути передачи трафика.',
  },
}

const current = computed(() => content[props.section])
</script>

<template>
  <div class="section-page">
    <PageHeader :title="title" :description="current.description" />

    <section class="construction-card" :aria-labelledby="`construction-title-${section}`">
      <div class="construction-art" aria-hidden="true">
        <span class="art-ring ring-one"></span>
        <span class="art-ring ring-two"></span>
        <span class="art-ring ring-three"></span>
        <span class="art-grid"></span>
        <span class="art-icon">
          <AppIcon :name="current.icon" :size="36" :stroke-width="1.55" />
        </span>
        <span class="art-dot dot-one"></span>
        <span class="art-dot dot-two"></span>
        <span class="art-dot dot-three"></span>
      </div>

      <div class="construction-copy">
        <span class="construction-badge">
          <span class="status-dot"></span>
          Раздел готовится к запуску
        </span>
        <h2 :id="`construction-title-${section}`">Находится в разработке</h2>
        <p>
          Мы уже готовим содержимое раздела «{{ title }}». Он появится в следующих
          версиях ESR-3250 Табло.
        </p>
        <div class="construction-note">
          <AppIcon name="info" :size="16" />
          <span>Пока доступны оболочка приложения и управление доступом пользователей.</span>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.construction-card {
  position: relative;
  display: flex;
  align-items: center;
  gap: clamp(24px, 5vw, 64px);
  min-height: 360px;
  padding: clamp(28px, 5vw, 56px);
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background:
    radial-gradient(520px 300px at 0% 0%, rgb(var(--accent-rgb) / 0.08), transparent 68%),
    var(--surface);
  box-shadow: var(--shadow-sm);
}

.construction-art {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: clamp(200px, 24vw, 270px);
  height: clamp(200px, 24vw, 270px);
  flex: none;
  margin-left: clamp(-20px, -1.5vw, 0px);
}

.art-ring {
  position: absolute;
  border-radius: 50%;
}

.ring-one {
  inset: 37%;
  border: 1px solid var(--accent-border);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.ring-two {
  inset: 20%;
  border: 1px dashed var(--accent-border);
  opacity: 0.85;
}

.ring-three {
  inset: 4%;
  border: 1px solid var(--border);
}

.art-grid {
  position: absolute;
  inset: 11%;
  border-radius: 50%;
  background-image: radial-gradient(var(--border-strong) 1px, transparent 1px);
  background-size: 15px 15px;
  mask-image: radial-gradient(circle, transparent 22%, #000 60%, transparent 82%);
  -webkit-mask-image: radial-gradient(circle, transparent 22%, #000 60%, transparent 82%);
  opacity: 0.75;
}

.art-icon {
  position: relative;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 94px;
  height: 94px;
  border: 1px solid var(--accent-border);
  border-radius: 28px;
  background: linear-gradient(155deg, var(--accent-soft), var(--surface));
  color: var(--accent-text);
  box-shadow: var(--shadow-md);
  transform: rotate(-7deg);
}

.art-icon :deep(svg) {
  transform: rotate(7deg);
}

.art-dot {
  position: absolute;
  z-index: 2;
  width: 10px;
  height: 10px;
  border: 2px solid var(--surface);
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 0 4px var(--accent-soft);
}

.dot-one {
  top: 15%;
  right: 22%;
}

.dot-two {
  bottom: 22%;
  left: 13%;
  width: 8px;
  height: 8px;
  opacity: 0.65;
}

.dot-three {
  top: 40%;
  left: 3%;
  width: 6px;
  height: 6px;
  opacity: 0.4;
}

.construction-copy {
  position: relative;
  z-index: 1;
  max-width: 510px;
  min-width: 0;
}

.construction-badge {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 27px;
  padding: 3px 10px;
  border: 1px solid var(--accent-border);
  border-radius: var(--radius-pill);
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
}

.construction-copy h2 {
  margin-top: 16px;
  color: var(--text);
  font-size: clamp(23px, 2.5vw, 31px);
  font-weight: 700;
  letter-spacing: -0.025em;
  line-height: 1.2;
}

.construction-copy p {
  max-width: 480px;
  margin-top: 11px;
  color: var(--text-2);
  font-size: 14.5px;
  line-height: 1.65;
}

.construction-note {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 24px;
  padding-top: 19px;
  border-top: 1px solid var(--border);
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.55;
}

.construction-note svg {
  margin-top: 1px;
  color: var(--text-3);
}

@media (max-width: 800px) {
  .construction-card {
    flex-direction: column;
    align-items: flex-start;
    gap: 10px;
    min-height: 0;
    padding: 28px 24px 30px;
  }

  .construction-art {
    width: 190px;
    height: 190px;
    margin: -8px auto -4px;
  }

  .construction-copy {
    max-width: none;
  }
}

@media (max-width: 480px) {
  .construction-card {
    padding: 22px 18px 24px;
    border-radius: var(--radius-lg);
  }

  .construction-note {
    margin-top: 20px;
    padding-top: 16px;
  }
}
</style>
