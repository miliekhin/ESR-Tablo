import type { NoticeKind } from '../stores/toast'

export const NOTICE_KIND_LABELS: Record<NoticeKind, string> = {
  info: 'Информация',
  warning: 'Предупреждение',
  error: 'Ошибка',
}

export const NOTICE_KIND_ICONS: Record<NoticeKind, string> = {
  info: 'info',
  warning: 'alert-triangle',
  error: 'alert-circle',
}

export function noticeKindIcon(kind: NoticeKind): string {
  return NOTICE_KIND_ICONS[kind]
}

export function formatNoticeDate(createdAt: number): string {
  return new Intl.DateTimeFormat('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(createdAt))
}
