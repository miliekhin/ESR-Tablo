import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

import { useAuthStore } from '../stores/auth'
import type { SectionKey } from '../types'

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    guestOnly?: boolean
    section?: SectionKey
    admin?: boolean
    title?: string
  }
}

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('../pages/LoginPage.vue'),
    meta: { public: true, guestOnly: true, title: 'Вход' },
  },
  {
    path: '/',
    component: () => import('../layouts/AppLayout.vue'),
    children: [
      {
        path: '',
        name: 'home',
        redirect: () => {
          const auth = useAuthStore()
          return auth.homeRoute()
        },
      },
      {
        path: 'monitoring',
        name: 'monitoring',
        component: () => import('../pages/SectionPage.vue'),
        props: { title: 'Мониторинг', section: 'monitoring' },
        meta: { section: 'monitoring', title: 'Мониторинг' },
      },
      {
        path: 'hosts',
        name: 'hosts',
        component: () => import('../pages/SectionPage.vue'),
        props: { title: 'Хосты', section: 'hosts' },
        meta: { section: 'hosts', title: 'Хосты' },
      },
      {
        path: 'tunnels',
        name: 'tunnels',
        component: () => import('../pages/SectionPage.vue'),
        props: { title: 'Туннели', section: 'tunnels' },
        meta: { section: 'tunnels', title: 'Туннели' },
      },
      {
        path: 'routes',
        name: 'routes',
        component: () => import('../pages/SectionPage.vue'),
        props: { title: 'Маршруты', section: 'routes' },
        meta: { section: 'routes', title: 'Маршруты' },
      },
      {
        path: 'settings',
        redirect: { name: 'settings-users' },
        meta: { admin: true },
      },
      {
        path: 'settings/users',
        name: 'settings-users',
        component: () => import('../pages/UsersPage.vue'),
        meta: { admin: true, title: 'Пользователи' },
      },
      {
        path: 'settings/router',
        name: 'settings-router',
        component: () => import('../pages/RouterSettingsPage.vue'),
        meta: { admin: true, title: 'Роутер' },
      },
      {
        path: 'no-access',
        name: 'no-access',
        component: () => import('../pages/NoAccessPage.vue'),
        meta: { title: 'Нет доступа' },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/',
  },
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.initialized) await auth.ensureLoaded()

  if (to.meta.public) {
    if (to.meta.guestOnly && auth.user) return auth.homeRoute()
    return true
  }

  if (!auth.user) {
    const redirect = to.fullPath && to.fullPath !== '/' && to.name !== 'home' ? to.fullPath : undefined
    return { name: 'login', query: redirect ? { redirect } : {} }
  }

  if (to.meta.admin && !auth.isAdmin) return auth.homeRoute()
  if (to.meta.section && !auth.canAccess(to.meta.section)) return auth.homeRoute()

  return true
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} — ESR-3250 Табло` : 'ESR-3250 Табло'
})

export default router
