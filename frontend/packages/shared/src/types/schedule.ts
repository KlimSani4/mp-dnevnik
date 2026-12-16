export type WeekParity = 'odd' | 'even' | null
export type OverrideType = 'cancel' | 'online' | 'link' | 'room' | 'note' | 'skip' | 'add'
export type OverrideScope = 'group' | 'personal'

export interface Subject {
  id: string
  name: string
  short_name: string | null
  group_id: string | null
  is_custom: boolean
  /** Вариант по подгруппе («… 1 п/г») → базовый предмет (#170) */
  parent_id?: string | null
}

export interface ScheduleOverride {
  id: string
  scope: OverrideScope
  override_type: OverrideType
  value: string
  date: string
}

export interface ScheduleEntry {
  id: string
  pair_number: number
  start_time: string
  end_time: string
  location: string | null
  room: string | null
  teacher: string | null
  lesson_type: string | null
  is_session?: boolean
  week_parity: WeekParity
  subject: Subject
  overrides?: ScheduleOverride[]
  /** Староста отменил пару для группы (#41) */
  is_cancelled?: boolean
  /** Что изменилось в этой паре в этот день (#41) */
  change?: ScheduleChangeBrief | null
}

export type ScheduleChangeKind = 'added' | 'removed' | 'cancelled' | 'moved' | 'changed' | 'restored'

export interface ScheduleChangeBrief {
  kind: ScheduleChangeKind
  /** Готовая строка: «Пн 21.12, 2 пара · Математика — отменена» */
  text: string
  /** Откуда: «rasp.dmami.ru» или «Староста Иванов И.» */
  source_label: string
  before: Record<string, unknown>
  after: Record<string, unknown>
}

/** Изменение расписания группы для предупреждения на главной (#41) */
export interface ScheduleChange extends ScheduleChangeBrief {
  id: string
  entry_id: string | null
  /** rasp — с сайта вуза; group — изменил кто-то из группы */
  source: 'rasp' | 'group'
  author_name: string | null
  author_role: string | null
  lesson_date: string
  pair_number: number
  start_time: string
  subject: string
  created_at: string
}

export interface DaySchedule {
  schedule_date: string
  weekday: number
  weekday_name?: string
  entries: ScheduleEntry[]
}

export interface ScheduleParams {
  group: string
  start_date?: string
}

export interface OverrideCreateRequest {
  entry_id: string
  scope: OverrideScope
  override_type: OverrideType
  value?: string | null
  target_date?: string | null
}

export interface ScheduleOverrideResponse {
  id: string
  entry_id: string
  scope: OverrideScope
  override_type: OverrideType
  value: string | null
  target_date: string | null
  author_id: string
}

/** Payload stored in `value` for an ADD override. */
export interface AddEventPayload {
  subject: string
  short_name?: string
  start_time: string
  end_time: string
  location?: string
  room?: string
  teacher?: string
  lesson_type?: string
  external_link?: string
}
