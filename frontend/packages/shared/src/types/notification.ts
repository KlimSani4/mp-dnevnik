export type NotificationKind =
  | 'schedule_change'
  | 'new_assignment'
  | 'deadline'
  | 'vote'
  | 'digest'
  | 'class_reminder'
  | 'queue'

export interface Notification {
  id: string
  title: string
  /** Текст уведомления (может быть в несколько строк) */
  message: string
  type: NotificationKind
  is_read: boolean
  created_at: string
}

export interface NotificationListResponse {
  items: Notification[]
  total: number
  has_more: boolean
  unread_count: number
}

export interface NotificationListParams {
  offset?: number
  limit?: number
  unread_only?: boolean
}

export type NotificationPreferenceType =
  | 'schedule_change'
  | 'new_assignment'
  | 'deadline'
  | 'vote'
  | 'digest'
  | 'class_reminder'
  | 'queue'

export interface NotificationPreference {
  type: NotificationPreferenceType
  enabled: boolean
}

export interface NotificationPreferencesResponse {
  preferences: NotificationPreference[]
}

export interface NotificationPreferencesUpdate {
  preferences: NotificationPreference[]
}
