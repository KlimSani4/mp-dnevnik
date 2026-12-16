import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { useMarkNotificationRead, useUnreadNotifications, type Notification } from '@nexora/shared'
import { Icon } from './ui/Icon'
import { useT } from '../i18n'

/**
 * Всплывающие уведомления на сайте (#41).
 *
 * Раз в минуту смотрим непрочитанные; новое показываем в углу экрана. Уже показанные
 * помним в браузере, чтобы после перезагрузки страницы они не выскакивали снова.
 * При первом открытии сайта всплывают только свежие — за последние два часа.
 */

const SEEN_KEY = 'nexora-toasted'
const MAX_SEEN = 200
const MAX_VISIBLE = 3
const HIDE_AFTER_MS = 12_000
const FRESH_MS = 2 * 60 * 60 * 1000

function loadSeen(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(SEEN_KEY) ?? '[]') as string[])
  } catch {
    return new Set()
  }
}

function saveSeen(seen: Set<string>) {
  try {
    localStorage.setItem(SEEN_KEY, JSON.stringify([...seen].slice(-MAX_SEEN)))
  } catch {
    // Хранилище недоступно — просто покажем ещё раз после перезагрузки
  }
}

const ICON: Record<Notification['type'], string> = {
  schedule_change: 'calendar',
  new_assignment: 'clipboard',
  deadline: 'clock',
  vote: 'check',
  digest: 'users',
  class_reminder: 'clock',
  queue: 'users',
}

export function NotificationToasts() {
  const { t } = useT()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const unread = useUnreadNotifications()
  const markRead = useMarkNotificationRead()
  const seen = useRef<Set<string> | null>(null)
  const [toasts, setToasts] = useState<Notification[]>([])

  useEffect(() => {
    const items = unread.data?.items
    if (!items) return
    const firstLoad = seen.current === null
    if (seen.current === null) seen.current = loadSeen()
    const known = seen.current
    const now = Date.now()
    const fresh = items.filter(
      (n) =>
        !known.has(n.id) &&
        (!firstLoad || now - new Date(n.created_at).getTime() < FRESH_MS),
    )
    items.forEach((n) => known.add(n.id))
    saveSeen(known)
    if (fresh.length === 0) return
    if (fresh.some((n) => n.type === 'schedule_change')) {
      // Расписание на главной и в разделе «Расписание» сразу с отметками
      queryClient.invalidateQueries({ queryKey: ['schedule'] })
    }
    setToasts((prev) => [...fresh, ...prev].slice(0, MAX_VISIBLE))
  }, [unread.data, queryClient])

  useEffect(() => {
    if (toasts.length === 0) return
    const timer = setTimeout(() => setToasts((prev) => prev.slice(0, -1)), HIDE_AFTER_MS)
    return () => clearTimeout(timer)
  }, [toasts])

  const close = (id: string) => setToasts((prev) => prev.filter((n) => n.id !== id))

  const open = (n: Notification) => {
    close(n.id)
    markRead.mutate(n.id)
    navigate('/notifications')
  }

  if (toasts.length === 0) return null

  return (
    <div
      className="fixed z-[60] right-3 left-3 bottom-24 md:left-auto md:right-6 md:bottom-6 md:w-96 flex flex-col gap-2"
      role="status"
      aria-live="polite"
    >
      {toasts.map((n) => (
        <div
          key={n.id}
          className={clsx(
            'group relative rounded-xl border bg-white p-3 pr-9 shadow-lg shadow-surface-900/10',
            'border-surface-200 dark:border-surface-700 dark:bg-surface-800 dark:shadow-black/30',
            'animate-fade-in cursor-pointer',
          )}
          onClick={() => open(n)}
        >
          <div className="flex items-start gap-3">
            <div className="w-9 h-9 shrink-0 rounded-lg flex items-center justify-center bg-primary-100 text-primary-600 dark:bg-primary-500/20 dark:text-primary-400">
              <Icon name={ICON[n.type] ?? 'bell'} size={18} />
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold text-surface-900 dark:text-surface-50">{n.title}</p>
              <p className="mt-0.5 text-sm text-surface-600 dark:text-surface-300 whitespace-pre-line line-clamp-5">
                {n.message}
              </p>
              <p className="mt-1 text-xs text-primary-500">{t('toast.open')}</p>
            </div>
          </div>
          <button
            type="button"
            aria-label={t('common.close')}
            className="absolute right-2 top-2 rounded-md p-1 text-surface-400 hover:bg-surface-100 hover:text-surface-600 dark:hover:bg-surface-700"
            onClick={(e) => {
              e.stopPropagation()
              close(n.id)
            }}
          >
            <Icon name="x" size={16} />
          </button>
        </div>
      ))}
    </div>
  )
}
