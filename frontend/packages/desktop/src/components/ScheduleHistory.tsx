import { useState } from 'react'
import { clsx } from 'clsx'
import { useScheduleHistory, type ScheduleChange, type ScheduleChangeKind } from '@nexora/shared'
import { Button } from './ui/Button'
import { Icon } from './ui/Icon'
import { Modal } from './ui/Modal'
import { useT, type MessageKey } from '../i18n'

/**
 * История изменений расписания группы (#41): что изменилось, когда и откуда —
 * с rasp.dmami.ru или кто из группы (староста, заместитель, участник, преподаватель).
 */

export const CHANGE_LABEL: Record<ScheduleChangeKind, MessageKey> = {
  cancelled: 'changes.cancelled',
  removed: 'changes.removed',
  added: 'changes.added',
  moved: 'changes.moved',
  changed: 'changes.changed',
  restored: 'changes.restored',
}

export function ChangeBadge({ kind, size = 'sm' }: { kind: ScheduleChangeKind; size?: 'sm' | 'xs' }) {
  const { t } = useT()
  const danger = kind === 'cancelled' || kind === 'removed'
  const good = kind === 'added' || kind === 'restored'
  return (
    <span
      className={clsx(
        'shrink-0 rounded font-semibold uppercase',
        size === 'sm' ? 'px-1.5 py-0.5 text-[10px]' : 'px-1 py-0.5 text-[9px]',
        danger && 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-200',
        good && 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-200',
        !danger && !good && 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200',
      )}
    >
      {t(CHANGE_LABEL[kind])}
    </span>
  )
}

/** Откуда изменение: с сайта вуза — нейтрально, от человека — с иконкой человека */
export function SourceChip({ change }: { change: Pick<ScheduleChange, 'source' | 'source_label'> }) {
  const fromRasp = change.source === 'rasp'
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium',
        fromRasp
          ? 'bg-surface-100 text-surface-600 dark:bg-surface-700 dark:text-surface-300'
          : 'bg-primary-100 text-primary-700 dark:bg-primary-500/20 dark:text-primary-300',
      )}
    >
      <Icon name={fromRasp ? 'web' : 'users'} size={12} />
      {change.source_label}
    </span>
  )
}

function HistoryList({ groupCode }: { groupCode: string }) {
  const { t, lang } = useT()
  const history = useScheduleHistory(groupCode)
  const items = history.data ?? []

  if (history.isLoading) {
    return (
      <div className="space-y-2">
        {[1, 2, 3].map((i) => (
          <div key={i} className="h-14 rounded-lg bg-surface-100 dark:bg-surface-700 animate-pulse" />
        ))}
      </div>
    )
  }
  if (items.length === 0) {
    return <p className="py-8 text-center text-sm text-surface-500">{t('changes.historyEmpty')}</p>
  }
  return (
    <ul className="divide-y divide-surface-100 dark:divide-surface-700">
      {items.map((c) => (
        <li key={c.id} className="py-3">
          <div className="flex items-start gap-2">
            <ChangeBadge kind={c.kind} />
            <span className="min-w-0 text-sm text-surface-800 dark:text-surface-100">{c.text}</span>
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 pl-0.5">
            <SourceChip change={c} />
            <span className="text-xs text-surface-400">
              {new Date(c.created_at).toLocaleString(lang === 'ru' ? 'ru-RU' : 'en-GB', {
                day: 'numeric',
                month: 'short',
                hour: '2-digit',
                minute: '2-digit',
              })}
            </span>
          </div>
        </li>
      ))}
    </ul>
  )
}

export function ScheduleHistoryButton({
  groupCode,
  defaultOpen = false,
}: {
  groupCode: string
  defaultOpen?: boolean
}) {
  const { t } = useT()
  const [open, setOpen] = useState(defaultOpen)
  return (
    <>
      <Button variant="secondary" size="sm" icon={<Icon name="refresh" size={16} />} onClick={() => setOpen(true)}>
        {t('changes.history')}
      </Button>
      <Modal open={open} onClose={() => setOpen(false)} title={t('changes.history')} scrollOnOverflow>
        {open && <HistoryList groupCode={groupCode} />}
      </Modal>
    </>
  )
}
