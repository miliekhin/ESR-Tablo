<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

import { ApiError, apiRequest, errorMessage } from '../api/http'
import AppIcon from '../components/AppIcon.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import UserFormModal from '../components/UserFormModal.vue'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'
import type { Role, SectionKey, User, UsersPage as UsersPagePayload } from '../types'

type FilterRole = '' | Role
type FilterStatus = '' | 'active' | 'inactive'
type PendingKind = 'delete' | 'enable' | 'disable'

interface PendingAction {
  kind: PendingKind
  user: User
}

interface ConfirmOptions {
  title: string
  message: string
  confirmLabel: string
  tone: 'danger' | 'primary'
  icon: string
}

const PAGE_SIZE_OPTIONS = [8, 20, 50]
const SECTION_LABELS: Record<SectionKey, string> = {
  monitoring: 'Мониторинг',
  hosts: 'Хосты',
  tunnels: 'Туннели',
  routes: 'Маршруты',
}

const auth = useAuthStore()
const toast = useToastStore()

const users = ref<User[]>([])
const total = ref(0)
const totalPages = ref(1)
const currentPageSize = ref(PAGE_SIZE_OPTIONS[0])
const hasLoaded = ref(false)
const loading = ref(true)
const loadError = ref('')

const searchInput = ref('')
const filterRole = ref<FilterRole>('')
const filterStatus = ref<FilterStatus>('')
const page = ref(1)
const pageSize = ref(PAGE_SIZE_OPTIONS[0])

const searchInputEl = ref<HTMLInputElement | null>(null)
let searchTimer: ReturnType<typeof setTimeout> | undefined
let controller: AbortController | null = null
let loadSeq = 0
let disposed = false

const hasActiveFilters = computed(
  () => Boolean(searchInput.value.trim() || filterRole.value || filterStatus.value),
)

const resultsSummary = computed(() => {
  if (loading.value && !hasLoaded.value) return 'Загрузка списка пользователей…'
  if (loading.value) return 'Обновляем список…'
  if (loadError.value && !hasLoaded.value) return 'Не удалось загрузить список пользователей'
  if (total.value === 0) {
    return hasActiveFilters.value ? 'По вашему запросу никого не найдено' : 'Список пользователей пуст'
  }
  const start = (page.value - 1) * currentPageSize.value + 1
  const end = Math.min(page.value * currentPageSize.value, total.value)
  return `Показаны ${start}–${end} из ${total.value}`
})

const pageItems = computed<Array<number | 'left' | 'right'>>(() => {
  const count = totalPages.value
  const current = page.value
  if (count <= 7) return Array.from({ length: count }, (_, index) => index + 1)

  const items: Array<number | 'left' | 'right'> = [1]
  if (current > 3) items.push('left')
  const start = Math.max(2, current - 1)
  const end = Math.min(count - 1, current + 1)
  for (let value = start; value <= end; value += 1) items.push(value)
  if (current < count - 2) items.push('right')
  items.push(count)
  return items
})

function cancelSearchTimer(): void {
  if (searchTimer) {
    clearTimeout(searchTimer)
    searchTimer = undefined
  }
}

async function loadUsers(): Promise<void> {
  const seq = ++loadSeq
  controller?.abort()
  const nextController = new AbortController()
  controller = nextController
  loading.value = true
  loadError.value = ''

  try {
    const data = await apiRequest<UsersPagePayload>('/users/', {
      query: {
        search: searchInput.value.trim(),
        role: filterRole.value,
        status: filterStatus.value,
        page: page.value,
        page_size: pageSize.value,
      },
      signal: nextController.signal,
    })
    if (disposed || seq !== loadSeq) return

    if (data.results.length === 0 && page.value > data.total_pages) {
      page.value = Math.max(1, data.total_pages)
      void loadUsers()
      return
    }

    users.value = data.results
    total.value = data.count
    totalPages.value = Math.max(1, data.total_pages)
    currentPageSize.value = data.page_size || pageSize.value
    hasLoaded.value = true
  } catch (error) {
    if (disposed || seq !== loadSeq || nextController.signal.aborted) return
    loadError.value = errorMessage(error, 'Не удалось загрузить список пользователей. Попробуйте ещё раз.')
  } finally {
    if (!disposed && seq === loadSeq) loading.value = false
  }
}

function refresh(): void {
  cancelSearchTimer()
  void loadUsers()
}

function onSearchInput(): void {
  cancelSearchTimer()
  searchTimer = setTimeout(() => {
    searchTimer = undefined
    page.value = 1
    void loadUsers()
  }, 350)
}

function applySearchNow(): void {
  cancelSearchTimer()
  page.value = 1
  void loadUsers()
}

function clearSearch(): void {
  cancelSearchTimer()
  searchInput.value = ''
  page.value = 1
  void loadUsers()
  void nextTick(() => searchInputEl.value?.focus())
}

function onFilterChange(): void {
  cancelSearchTimer()
  page.value = 1
  void loadUsers()
}

function onPageSizeChange(): void {
  cancelSearchTimer()
  page.value = 1
  void loadUsers()
}

function resetFilters(): void {
  cancelSearchTimer()
  searchInput.value = ''
  filterRole.value = ''
  filterStatus.value = ''
  page.value = 1
  void loadUsers()
}

function goToPage(target: number): void {
  const next = Math.min(Math.max(1, target), totalPages.value)
  if (next === page.value) return
  cancelSearchTimer()
  page.value = next
  void loadUsers()
}

function initials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return '?'
  const first = Array.from(parts[0])[0] ?? ''
  const second = parts.length > 1 ? (Array.from(parts[1])[0] ?? '') : ''
  return `${first}${second}`.toUpperCase()
}

function roleLabel(role: Role): string {
  return role === 'admin' ? 'Администратор' : 'Пользователь'
}

function userSections(user: User): string[] {
  return user.allowed_sections
    .filter((section): section is SectionKey => Object.prototype.hasOwnProperty.call(SECTION_LABELS, section))
    .map((section) => SECTION_LABELS[section])
}

function isSelfUser(user: User): boolean {
  return Boolean(auth.user && !auth.user.is_root && auth.user.id === user.id)
}

function toggleTitle(user: User): string {
  if (isSelfUser(user) && user.is_active) return 'Нельзя отключить собственную учётную запись'
  return user.is_active ? 'Отключить пользователя' : 'Включить пользователя'
}

function deleteTitle(user: User): string {
  return isSelfUser(user) ? 'Нельзя удалить собственную учётную запись' : 'Удалить пользователя'
}

/* ---------- Форма создания и редактирования ---------- */

const formOpen = ref(false)
const formMode = ref<'create' | 'edit'>('create')
const editingUser = ref<User | null>(null)
const editingSelf = computed(() => Boolean(editingUser.value && isSelfUser(editingUser.value)))

function openCreate(): void {
  editingUser.value = null
  formMode.value = 'create'
  formOpen.value = true
}

function openEdit(user: User): void {
  editingUser.value = user
  formMode.value = 'edit'
  formOpen.value = true
}

function closeForm(): void {
  formOpen.value = false
  editingUser.value = null
}

async function onSaved(savedUser: User): Promise<void> {
  const wasEdit = formMode.value === 'edit'
  formOpen.value = false
  editingUser.value = null
  toast.success(wasEdit ? 'Изменения сохранены.' : `Пользователь «${savedUser.full_name}» добавлен.`)

  if (auth.user && savedUser.id === auth.user.id) {
    try {
      await auth.fetchMe()
    } catch {
      // Список и уведомление об успешном сохранении важнее фонового обновления профиля.
    }
  }

  cancelSearchTimer()
  await loadUsers()
}

/* ---------- Подтверждение действий ---------- */

const pending = ref<PendingAction | null>(null)
const actionBusy = ref(false)

const confirmOptions = computed<ConfirmOptions | null>(() => {
  const action = pending.value
  if (!action) return null
  const name = `«${action.user.full_name}»`

  if (action.kind === 'delete') {
    return {
      title: 'Удалить пользователя?',
      message: `Учётная запись ${name} (${action.user.email}) будет удалена без возможности восстановления.`,
      confirmLabel: 'Удалить',
      tone: 'danger',
      icon: 'trash',
    }
  }
  if (action.kind === 'disable') {
    return {
      title: 'Отключить пользователя?',
      message: `Пользователь ${name} потеряет доступ к системе, а все его активные сессии будут завершены. Доступ можно вернуть в любой момент.`,
      confirmLabel: 'Отключить',
      tone: 'danger',
      icon: 'power',
    }
  }
  return {
    title: 'Включить пользователя?',
    message: `Пользователь ${name} снова сможет входить в систему с прежним паролем и назначенными разделами.`,
    confirmLabel: 'Включить',
    tone: 'primary',
    icon: 'power',
  }
})

function requestDelete(user: User): void {
  if (isSelfUser(user)) return
  pending.value = { kind: 'delete', user }
}

function requestToggle(user: User): void {
  if (user.is_active && isSelfUser(user)) return
  pending.value = { kind: user.is_active ? 'disable' : 'enable', user }
}

function closeConfirm(): void {
  if (actionBusy.value) return
  pending.value = null
}

async function confirmAction(): Promise<void> {
  const action = pending.value
  if (!action || actionBusy.value) return
  actionBusy.value = true
  const { user, kind } = action

  try {
    if (kind === 'delete') {
      await apiRequest<null>(`/users/${user.id}/`, { method: 'DELETE' })
      toast.success(`Пользователь «${user.full_name}» удалён.`)
    } else {
      const enabled = kind === 'enable'
      const response = await apiRequest<{ user: User }>(`/users/${user.id}/${kind}/`, { method: 'POST' })
      if (response.user.id === auth.user?.id) {
        try {
          await auth.fetchMe()
        } catch {
          // Текущая сессия остаётся действительной; интерфейс обновится при следующем запросе.
        }
      }
      toast.success(
        enabled
          ? `Пользователь «${user.full_name}» снова активен.`
          : `Пользователь «${user.full_name}» отключён.`,
      )
    }
    pending.value = null
    cancelSearchTimer()
    await loadUsers()
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      pending.value = null
      return
    }
    toast.error(errorMessage(error, 'Не удалось выполнить действие. Попробуйте ещё раз.'))
    if (error instanceof ApiError && error.status === 404) {
      pending.value = null
      cancelSearchTimer()
      await loadUsers()
    }
  } finally {
    actionBusy.value = false
  }
}

onMounted(() => {
  void loadUsers()
})

onBeforeUnmount(() => {
  disposed = true
  loadSeq += 1
  cancelSearchTimer()
  controller?.abort()
})
</script>

<template>
  <div class="users-page">
    <PageHeader
      kicker="Настройки · Доступ"
      title="Пользователи"
      description="Управляйте учётными записями сотрудников и назначайте доступ к разделам ESR-3250 Табло."
    >
      <template #actions>
        <button type="button" class="btn btn-primary" @click="openCreate">
          <AppIcon name="user-plus" :size="18" />
          Добавить пользователя
        </button>
      </template>
    </PageHeader>

    <section class="users-panel" :aria-busy="loading ? 'true' : 'false'" aria-label="Список пользователей">
      <div v-if="loading && hasLoaded" class="panel-progress" aria-hidden="true"></div>

      <div class="toolbar">
        <div class="search-box">
          <AppIcon class="search-icon" name="search" :size="17" />
          <label class="sr-only" for="users-search">Поиск пользователей по ФИО или email</label>
          <input
            id="users-search"
            ref="searchInputEl"
            v-model="searchInput"
            class="input search-input"
            type="search"
            name="users-search"
            placeholder="Поиск по ФИО или email"
            maxlength="200"
            autocomplete="off"
            spellcheck="false"
            @input="onSearchInput"
            @keydown.enter.prevent="applySearchNow"
            @keydown.esc="searchInput ? clearSearch() : undefined"
          />
          <button
            v-if="searchInput"
            type="button"
            class="search-clear"
            aria-label="Очистить поиск"
            title="Очистить поиск"
            @click="clearSearch"
          >
            <AppIcon name="close" :size="15" />
          </button>
        </div>

        <div class="filter-row">
          <label class="sr-only" for="filter-role">Фильтр по роли</label>
          <select id="filter-role" v-model="filterRole" class="select filter-select" @change="onFilterChange">
            <option value="">Все роли</option>
            <option value="user">Пользователи</option>
            <option value="admin">Администраторы</option>
          </select>

          <label class="sr-only" for="filter-status">Фильтр по статусу</label>
          <select id="filter-status" v-model="filterStatus" class="select filter-select" @change="onFilterChange">
            <option value="">Все статусы</option>
            <option value="active">Активные</option>
            <option value="inactive">Отключённые</option>
          </select>

          <button
            v-if="hasActiveFilters"
            type="button"
            class="btn btn-ghost btn-sm reset-button"
            @click="resetFilters"
          >
            <AppIcon name="close" :size="14" />
            Сбросить
          </button>
        </div>
      </div>

      <div class="results-bar">
        <p class="results-summary" role="status" aria-live="polite">{{ resultsSummary }}</p>
        <div class="results-tools">
          <label class="page-size-control" for="users-page-size">
            <span>На странице</span>
            <select
              id="users-page-size"
              v-model.number="pageSize"
              class="select page-size-select"
              @change="onPageSizeChange"
            >
              <option v-for="size in PAGE_SIZE_OPTIONS" :key="size" :value="size">{{ size }}</option>
            </select>
          </label>
          <button
            type="button"
            class="icon-button refresh-button"
            aria-label="Обновить список пользователей"
            title="Обновить список"
            :disabled="loading"
            @click="refresh"
          >
            <AppIcon name="refresh" :size="17" :class="{ spinning: loading }" />
          </button>
        </div>
      </div>

      <div v-if="loadError" class="inline-alert" role="alert">
        <AppIcon name="alert-circle" :size="18" />
        <span class="inline-alert-text">{{ loadError }}</span>
        <button type="button" class="btn btn-secondary btn-sm" :disabled="loading" @click="refresh">
          Повторить
        </button>
      </div>

      <!-- Первичная загрузка -->
      <div v-if="loading && !hasLoaded" class="skeleton-list" aria-hidden="true">
        <div v-for="index in 5" :key="index" class="skeleton-row">
          <span class="skeleton skeleton-avatar"></span>
          <span class="skeleton-lines">
            <span class="skeleton skeleton-line skeleton-line-name"></span>
            <span class="skeleton skeleton-line skeleton-line-email"></span>
          </span>
          <span class="skeleton skeleton-line skeleton-line-badge"></span>
          <span class="skeleton skeleton-line skeleton-line-access"></span>
          <span class="skeleton skeleton-line skeleton-line-status"></span>
        </div>
      </div>

      <!-- Ошибка первой загрузки -->
      <div v-else-if="loadError && !hasLoaded" class="state-box">
        <span class="state-icon state-icon-danger">
          <AppIcon name="alert-circle" :size="27" />
        </span>
        <h2>Не удалось загрузить пользователей</h2>
        <p>{{ loadError }}</p>
        <div class="state-actions">
          <button type="button" class="btn btn-primary" :disabled="loading" @click="refresh">
            <AppIcon name="refresh" :size="17" />
            Повторить
          </button>
        </div>
      </div>

      <!-- Пустой список -->
      <div v-else-if="users.length === 0" class="state-box">
        <span class="state-icon">
          <AppIcon :name="hasActiveFilters ? 'search' : 'user-plus'" :size="27" />
        </span>
        <template v-if="hasActiveFilters">
          <h2>Пользователи не найдены</h2>
          <p>Попробуйте изменить поисковый запрос или сбросить выбранные фильтры.</p>
          <div class="state-actions">
            <button type="button" class="btn btn-secondary" @click="resetFilters">
              <AppIcon name="close" :size="16" />
              Сбросить фильтры
            </button>
            <button type="button" class="btn btn-primary" @click="openCreate">
              <AppIcon name="user-plus" :size="17" />
              Добавить пользователя
            </button>
          </div>
        </template>
        <template v-else>
          <h2>Пока нет пользователей</h2>
          <p>
            Добавьте первого пользователя, чтобы предоставить доступ к системе. Ему можно назначить роль
            администратора или пользователя с доступом к выбранным разделам.
          </p>
          <div class="state-actions">
            <button type="button" class="btn btn-primary btn-lg" @click="openCreate">
              <AppIcon name="user-plus" :size="19" />
              Добавить пользователя
            </button>
          </div>
        </template>
      </div>

      <template v-else>
        <!-- Таблица для планшетов и компьютеров -->
        <div class="desktop-results" :class="{ 'is-dimmed': loading }">
          <div class="table-scroll">
            <table class="users-table">
              <caption class="sr-only">
                Зарегистрированные пользователи ESR-3250 Табло. Суперадминистратор root не отображается.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Пользователь</th>
                  <th scope="col">Роль</th>
                  <th scope="col">Доступные разделы</th>
                  <th scope="col">Статус</th>
                  <th scope="col" class="actions-heading">Действия</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="user in users" :key="user.id">
                  <td>
                    <div class="user-cell">
                      <span class="avatar" aria-hidden="true">{{ initials(user.full_name) }}</span>
                      <div class="user-identity">
                        <span class="user-name">
                          {{ user.full_name }}
                          <span v-if="isSelfUser(user)" class="self-tag">Вы</span>
                        </span>
                        <span class="user-email">{{ user.email }}</span>
                      </div>
                    </div>
                  </td>
                  <td>
                    <span class="badge role-badge" :class="{ 'badge-accent': user.role === 'admin' }">
                      <AppIcon :name="user.role === 'admin' ? 'shield-check' : 'users'" :size="13" />
                      {{ roleLabel(user.role) }}
                    </span>
                  </td>
                  <td>
                    <div v-if="user.role === 'admin'" class="all-sections">
                      <AppIcon name="shield-check" :size="14" />
                      Все разделы
                    </div>
                    <div v-else-if="userSections(user).length" class="section-chips">
                      <span v-for="label in userSections(user)" :key="label" class="section-chip">{{ label }}</span>
                    </div>
                    <span v-else class="no-access">Нет доступа</span>
                  </td>
                  <td>
                    <span class="status-pill" :class="user.is_active ? 'is-active' : 'is-inactive'">
                      <span class="status-dot" aria-hidden="true"></span>
                      {{ user.is_active ? 'Активен' : 'Отключён' }}
                    </span>
                  </td>
                  <td class="actions-cell">
                    <div class="row-actions">
                      <button
                        type="button"
                        class="icon-button"
                        :aria-label="`Редактировать пользователя ${user.full_name}`"
                        title="Редактировать"
                        @click="openEdit(user)"
                      >
                        <AppIcon name="edit" :size="17" />
                      </button>
                      <button
                        type="button"
                        class="icon-button"
                        :class="{ danger: user.is_active }"
                        :aria-label="toggleTitle(user)"
                        :title="toggleTitle(user)"
                        :disabled="user.is_active && isSelfUser(user)"
                        @click="requestToggle(user)"
                      >
                        <AppIcon name="power" :size="17" />
                      </button>
                      <button
                        type="button"
                        class="icon-button danger"
                        :aria-label="deleteTitle(user)"
                        :title="deleteTitle(user)"
                        :disabled="isSelfUser(user)"
                        @click="requestDelete(user)"
                      >
                        <AppIcon name="trash" :size="17" />
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <!-- Карточки для смартфонов -->
        <div class="mobile-results" :class="{ 'is-dimmed': loading }">
          <article v-for="user in users" :key="user.id" class="user-card">
            <header class="user-card-head">
              <span class="avatar" aria-hidden="true">{{ initials(user.full_name) }}</span>
              <div class="user-identity">
                <span class="user-name">
                  {{ user.full_name }}
                  <span v-if="isSelfUser(user)" class="self-tag">Вы</span>
                </span>
                <span class="user-email">{{ user.email }}</span>
              </div>
              <span class="status-pill" :class="user.is_active ? 'is-active' : 'is-inactive'">
                <span class="status-dot" aria-hidden="true"></span>
                {{ user.is_active ? 'Активен' : 'Отключён' }}
              </span>
            </header>

            <dl class="user-meta">
              <div class="meta-row">
                <dt>Роль</dt>
                <dd>
                  <span class="badge role-badge" :class="{ 'badge-accent': user.role === 'admin' }">
                    <AppIcon :name="user.role === 'admin' ? 'shield-check' : 'users'" :size="13" />
                    {{ roleLabel(user.role) }}
                  </span>
                </dd>
              </div>
              <div class="meta-row">
                <dt>Доступные разделы</dt>
                <dd>
                  <span v-if="user.role === 'admin'" class="all-sections">
                    <AppIcon name="shield-check" :size="14" />
                    Все разделы
                  </span>
                  <span v-else-if="userSections(user).length" class="section-chips section-chips-end">
                    <span v-for="label in userSections(user)" :key="label" class="section-chip">{{ label }}</span>
                  </span>
                  <span v-else class="no-access">Нет доступа</span>
                </dd>
              </div>
            </dl>

            <footer class="card-actions">
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :aria-label="`Редактировать пользователя ${user.full_name}`"
                @click="openEdit(user)"
              >
                <AppIcon name="edit" :size="15" />
                Изменить
              </button>
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                :aria-label="toggleTitle(user)"
                :title="toggleTitle(user)"
                :disabled="user.is_active && isSelfUser(user)"
                @click="requestToggle(user)"
              >
                <AppIcon name="power" :size="15" />
                {{ user.is_active ? 'Отключить' : 'Включить' }}
              </button>
              <button
                type="button"
                class="icon-button danger delete-button"
                :aria-label="deleteTitle(user)"
                :title="deleteTitle(user)"
                :disabled="isSelfUser(user)"
                @click="requestDelete(user)"
              >
                <AppIcon name="trash" :size="17" />
              </button>
            </footer>
          </article>
        </div>

        <footer v-if="total > 0" class="panel-footer">
          <p class="footer-count">Всего: <strong>{{ total }}</strong></p>
          <nav class="pager" aria-label="Постраничная навигация по пользователям">
            <button
              type="button"
              class="pager-button pager-arrow"
              aria-label="Предыдущая страница"
              title="Предыдущая страница"
              :disabled="page <= 1"
              @click="goToPage(page - 1)"
            >
              <AppIcon name="chevron-left" :size="17" />
            </button>
            <template v-for="(item, index) in pageItems" :key="`${item}-${index}`">
              <span v-if="item === 'left' || item === 'right'" class="pager-ellipsis" aria-hidden="true">…</span>
              <button
                v-else
                type="button"
                class="pager-button"
                :class="{ 'is-current': item === page }"
                :aria-label="`Страница ${item}`"
                :aria-current="item === page ? 'page' : undefined"
                @click="goToPage(item)"
              >
                {{ item }}
              </button>
            </template>
            <button
              type="button"
              class="pager-button pager-arrow"
              aria-label="Следующая страница"
              title="Следующая страница"
              :disabled="page >= totalPages"
              @click="goToPage(page + 1)"
            >
              <AppIcon name="chevron-right" :size="17" />
            </button>
          </nav>
        </footer>
      </template>
    </section>

    <p class="panel-note">
      <AppIcon name="lock" :size="14" />
      <span>
        Суперадминистратор <code>root</code> задаётся в <code>.env</code>, не отображается в списке и не
        управляется из интерфейса.
      </span>
    </p>

    <UserFormModal
      v-if="formOpen"
      :mode="formMode"
      :user="editingUser"
      :is-self="editingSelf"
      @close="closeForm"
      @saved="onSaved"
    />

    <ConfirmDialog
      v-if="pending && confirmOptions"
      :title="confirmOptions.title"
      :message="confirmOptions.message"
      :confirm-label="confirmOptions.confirmLabel"
      :tone="confirmOptions.tone"
      :icon="confirmOptions.icon"
      :busy="actionBusy"
      @close="closeConfirm"
      @confirm="confirmAction"
    />
  </div>
</template>

<style scoped>
.users-page {
  position: relative;
  min-width: 0;
}

.users-panel {
  position: relative;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.panel-progress {
  position: absolute;
  top: 0;
  right: 0;
  left: 0;
  z-index: 5;
  height: 2px;
  overflow: hidden;
  pointer-events: none;
}

.panel-progress::after {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 38%;
  border-radius: 2px;
  background: linear-gradient(90deg, transparent, var(--accent-solid), transparent);
  content: '';
  animation: progress-slide 1.2s ease-in-out infinite;
}

@keyframes progress-slide {
  from {
    left: -40%;
  }
  to {
    left: 102%;
  }
}

.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 18px 22px;
  border-bottom: 1px solid var(--border);
}

.search-box {
  position: relative;
  display: flex;
  flex: 1 1 240px;
  align-items: center;
  max-width: 430px;
  min-width: 190px;
}

.search-icon {
  position: absolute;
  left: 13px;
  z-index: 1;
  color: var(--text-3);
  pointer-events: none;
}

.search-input {
  height: 42px;
  padding-right: 38px;
  padding-left: 39px;
  background: var(--surface-2);
  border-color: var(--border);
}

.search-input:hover:not(:disabled) {
  background: var(--surface);
}

.search-input:focus {
  background: var(--surface);
}

.search-input::-webkit-search-cancel-button,
.search-input::-webkit-search-decoration {
  display: none;
  appearance: none;
}

.search-clear {
  position: absolute;
  top: 50%;
  right: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 8px;
  color: var(--text-3);
  transform: translateY(-50%);
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease);
}

.search-clear:hover {
  background: var(--surface-hover);
  color: var(--text);
}

.filter-row {
  display: flex;
  flex: 1 0 auto;
  align-items: center;
  gap: 8px;
}

.filter-select {
  width: auto;
  min-width: 142px;
  height: 42px;
  padding-left: 13px;
  font-size: 13px;
}

.reset-button {
  flex: none;
  color: var(--text-2);
}

.results-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  padding: 11px 22px;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
}

.results-summary {
  color: var(--text-2);
  font-size: 12.5px;
  font-weight: 500;
  line-height: 1.5;
}

.results-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}

.page-size-control {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--text-3);
  font-size: 12px;
  white-space: nowrap;
}

.page-size-select {
  width: 62px;
  height: 32px;
  padding: 0 26px 0 9px;
  border-radius: 8px;
  font-size: 12px;
  background-position: right 7px center;
}

.refresh-button {
  width: 32px;
  height: 32px;
  border-color: var(--border);
  background: var(--surface);
}

.spinning {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.inline-alert {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 22px;
  border-bottom: 1px solid var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger-text);
  font-size: 12.5px;
  line-height: 1.5;
}

.inline-alert > svg {
  flex: none;
}

.inline-alert-text {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}

.inline-alert .btn {
  flex: none;
}

.is-dimmed {
  opacity: 0.55;
  pointer-events: none;
  transition: opacity var(--dur) var(--ease);
}

.desktop-results {
  display: block;
}

.mobile-results {
  display: none;
}

.table-scroll {
  overflow-x: auto;
}

.users-table {
  width: 100%;
  min-width: 850px;
  border-collapse: collapse;
  text-align: left;
}

.users-table th {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
  color: var(--text-3);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.075em;
  line-height: 1.4;
  text-transform: uppercase;
  white-space: nowrap;
}

.users-table th:first-child,
.users-table td:first-child {
  padding-left: 24px;
}

.users-table th:last-child,
.users-table td:last-child {
  padding-right: 24px;
}

.users-table td {
  padding: 14px;
  border-bottom: 1px solid var(--border);
  color: var(--text-2);
  font-size: 13px;
  vertical-align: middle;
}

.users-table tbody tr {
  transition: background-color 120ms var(--ease);
}

.users-table tbody tr:hover {
  background: var(--surface-2);
}

.users-table tbody tr:last-child td {
  border-bottom: none;
}

.actions-heading {
  text-align: right;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}

.avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: none;
  border: 1px solid var(--accent-border);
  border-radius: 12px;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.02em;
  line-height: 1;
}

.user-identity {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.user-name {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 7px;
  color: var(--text);
  font-size: 13.5px;
  font-weight: 650;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.user-email {
  color: var(--text-3);
  font-size: 12.5px;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.self-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.01em;
  white-space: nowrap;
}

.role-badge {
  gap: 5px;
  padding-right: 8px;
  padding-left: 8px;
}

.role-badge svg {
  flex: none;
}

.all-sections {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.4;
  white-space: nowrap;
}

.all-sections svg {
  color: var(--accent-text);
}

.section-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  max-width: 260px;
}

.section-chips-end {
  justify-content: flex-end;
}

.section-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 8px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--surface-2);
  color: var(--text-2);
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.45;
  white-space: nowrap;
}

.no-access {
  color: var(--warning);
  font-size: 12.5px;
  font-weight: 500;
  white-space: nowrap;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: var(--radius-pill);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
}

.status-pill.is-active {
  background: var(--success-soft);
  color: var(--success-text);
}

.status-pill.is-inactive {
  background: var(--danger-soft);
  color: var(--danger-text);
}

.status-dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
}

.actions-cell {
  width: 128px;
  text-align: right;
}

.row-actions {
  display: flex;
  justify-content: flex-end;
  gap: 1px;
}

.row-actions .icon-button {
  width: 32px;
  height: 32px;
}

.panel-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 18px;
  padding: 14px 22px;
  border-top: 1px solid var(--border);
  background: var(--surface-2);
}

.footer-count {
  color: var(--text-3);
  font-size: 12.5px;
}

.footer-count strong {
  color: var(--text-2);
  font-weight: 650;
}

.pager {
  display: flex;
  align-items: center;
  gap: 3px;
  margin-left: auto;
}

.pager-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 32px;
  height: 32px;
  padding: 0 6px;
  border: 1px solid transparent;
  border-radius: 8px;
  color: var(--text-2);
  font-size: 12.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  transition:
    background-color var(--dur) var(--ease),
    color var(--dur) var(--ease),
    border-color var(--dur) var(--ease);
}

.pager-button:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}

.pager-button.is-current {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.pager-button:disabled {
  color: var(--text-3);
  opacity: 0.45;
}

.pager-arrow {
  border-color: var(--border);
  background: var(--surface);
}

.pager-ellipsis {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 22px;
  height: 32px;
  color: var(--text-3);
  font-size: 12px;
}

.state-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 52px 24px 56px;
  text-align: center;
}

.state-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 58px;
  height: 58px;
  margin-bottom: 4px;
  border: 1px solid var(--accent-border);
  border-radius: 18px;
  background: var(--accent-soft);
  color: var(--accent-text);
}

.state-icon-danger {
  border-color: var(--danger-border);
  background: var(--danger-soft);
  color: var(--danger-text);
}

.state-box h2 {
  color: var(--text);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.015em;
  line-height: 1.35;
}

.state-box p {
  max-width: 450px;
  color: var(--text-2);
  font-size: 13.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.state-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 10px;
}

.skeleton-list {
  overflow: hidden;
}

.skeleton-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 17px 24px;
  border-bottom: 1px solid var(--border);
}

.skeleton-row:last-child {
  border-bottom: none;
}

.skeleton-avatar {
  width: 38px;
  height: 38px;
  flex: none;
  border-radius: 12px;
}

.skeleton-lines {
  display: flex;
  flex: 1 1 180px;
  flex-direction: column;
  gap: 8px;
}

.skeleton-line {
  display: block;
  height: 9px;
  border-radius: 6px;
}

.skeleton-line-name {
  width: min(58%, 190px);
}

.skeleton-line-email {
  width: min(40%, 140px);
  height: 8px;
}

.skeleton-line-badge {
  width: 92px;
  flex: none;
}

.skeleton-line-access {
  width: 120px;
  flex: none;
}

.skeleton-line-status {
  width: 72px;
  flex: none;
}

.panel-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 13px;
  padding: 0 4px;
  color: var(--text-3);
  font-size: 12px;
  line-height: 1.55;
}

.panel-note svg {
  margin-top: 1px;
  flex: none;
}

.panel-note code {
  padding: 1px 5px;
  border: 1px solid var(--border);
  border-radius: 5px;
  background: var(--surface);
  color: var(--text-2);
  font-family: var(--font-mono);
  font-size: 11px;
}

@media (max-width: 900px) {
  .search-box {
    max-width: none;
  }
}

@media (max-width: 780px) {
  .desktop-results {
    display: none;
  }

  .mobile-results {
    display: block;
  }

  .mobile-results.is-dimmed {
    display: block;
  }

  .user-card {
    display: flex;
    flex-direction: column;
    gap: 13px;
    padding: 16px 18px;
    border-bottom: 1px solid var(--border);
  }

  .user-card:last-child {
    border-bottom: none;
  }

  .user-card-head {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    min-width: 0;
  }

  .user-card-head .avatar {
    width: 36px;
    height: 36px;
    border-radius: 11px;
  }

  .user-card-head .status-pill {
    flex: none;
    margin-top: 4px;
  }

  .user-meta {
    display: flex;
    flex-direction: column;
    gap: 9px;
    margin: 0;
    padding: 11px 12px;
    border-radius: 12px;
    background: var(--surface-2);
  }

  .meta-row {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
  }

  .meta-row dt {
    flex: none;
    max-width: 115px;
    padding-top: 3px;
    color: var(--text-3);
    font-size: 11.5px;
    font-weight: 500;
    line-height: 1.5;
  }

  .meta-row dd {
    display: flex;
    flex: 1;
    justify-content: flex-end;
    min-width: 0;
    margin: 0;
    text-align: right;
  }

  .section-chips {
    max-width: none;
  }

  .card-actions {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .card-actions .btn {
    flex: 1;
    padding-right: 8px;
    padding-left: 8px;
    gap: 5px;
  }

  .delete-button {
    width: 36px;
    height: 36px;
    flex: none;
    border: 1px solid var(--border);
    background: var(--surface);
  }
}

@media (max-width: 640px) {
  .toolbar {
    align-items: stretch;
    padding: 14px 16px;
  }

  .search-box {
    flex-basis: 100%;
    max-width: none;
  }

  .filter-row {
    flex-wrap: wrap;
    width: 100%;
  }

  .filter-select {
    flex: 1 1 128px;
    min-width: 0;
  }

  .reset-button {
    flex: 1 1 100%;
    justify-content: center;
  }

  .results-bar {
    padding: 10px 16px;
  }

  .inline-alert {
    align-items: flex-start;
    flex-wrap: wrap;
    padding: 11px 16px;
  }

  .inline-alert-text {
    flex-basis: calc(100% - 32px);
  }

  .inline-alert .btn {
    margin-left: 28px;
  }

  .panel-footer {
    flex-direction: column;
    align-items: stretch;
    padding: 13px 16px;
  }

  .footer-count {
    text-align: center;
  }

  .pager {
    justify-content: center;
    margin-left: 0;
  }

  .state-box {
    padding: 40px 18px 44px;
  }

  .state-actions {
    width: 100%;
    flex-direction: column-reverse;
    align-items: stretch;
  }

  .state-actions .btn {
    width: 100%;
  }

  .skeleton-row {
    padding: 15px 16px;
  }

  .skeleton-line-access,
  .skeleton-line-status {
    display: none;
  }

  .panel-note {
    padding: 0 2px;
  }
}

@media (max-width: 380px) {
  .page-size-control > span {
    display: none;
  }

  .user-card-head .status-pill {
    padding-right: 7px;
    padding-left: 7px;
    font-size: 11px;
  }

  .card-actions .btn {
    font-size: 12px;
  }
}
</style>
