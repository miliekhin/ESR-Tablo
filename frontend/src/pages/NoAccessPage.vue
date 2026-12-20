<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
</script>

<template>
  <div class="no-access-page">
    <PageHeader
      title="Нет доступных разделов"
      description="Учётная запись активна, но просмотр разделов пока не разрешён."
    />

    <section class="access-card" aria-labelledby="access-title">
      <div class="access-art" aria-hidden="true">
        <span class="lock-ring lock-ring-one"></span>
        <span class="lock-ring lock-ring-two"></span>
        <span class="lock-icon"><AppIcon name="lock" :size="36" :stroke-width="1.55" /></span>
      </div>
      <div class="access-copy">
        <span class="badge badge-accent">Доступ ограничен</span>
        <h2 id="access-title">Разделы ещё не назначены</h2>
        <p>
          Здравствуйте, {{ auth.user?.full_name }}. Администратор Табло пока не открыл вам
          доступ ни к одному разделу. Обратитесь к администратору — после изменения прав
          разделы появятся в боковом меню.
        </p>
        <div class="access-note">
          <AppIcon name="info" :size="16" />
          <span>Если доступ был выдан ранее, попробуйте выйти из системы и войти снова.</span>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.access-card {
  display: flex;
  align-items: center;
  gap: clamp(24px, 5vw, 60px);
  min-height: 320px;
  padding: clamp(28px, 5vw, 52px);
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background:
    radial-gradient(480px 280px at 0% 0%, rgb(var(--accent-rgb) / 0.08), transparent 68%),
    var(--surface);
  box-shadow: var(--shadow-sm);
}

.access-art {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 190px;
  height: 190px;
  flex: none;
}

.lock-ring {
  position: absolute;
  border-radius: 50%;
}

.lock-ring-one {
  inset: 8%;
  border: 1px solid var(--border);
}

.lock-ring-two {
  inset: 23%;
  border: 1px dashed var(--accent-border);
}

.lock-icon {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 84px;
  height: 84px;
  border: 1px solid var(--accent-border);
  border-radius: 25px;
  background: linear-gradient(155deg, var(--accent-soft), var(--surface));
  color: var(--accent-text);
  box-shadow: var(--shadow-md);
}

.access-copy {
  max-width: 560px;
  min-width: 0;
}

.access-copy h2 {
  margin-top: 14px;
  color: var(--text);
  font-size: clamp(22px, 2.3vw, 28px);
  font-weight: 700;
  letter-spacing: -0.025em;
  line-height: 1.2;
}

.access-copy p {
  margin-top: 11px;
  color: var(--text-2);
  font-size: 14.5px;
  line-height: 1.65;
}

.access-note {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 22px;
  padding-top: 17px;
  border-top: 1px solid var(--border);
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.55;
}

.access-note svg {
  margin-top: 1px;
}

@media (max-width: 760px) {
  .access-card {
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
    min-height: 0;
    padding: 28px 24px 30px;
  }

  .access-art {
    width: 156px;
    height: 156px;
    margin: -4px auto 0;
  }
}
</style>
