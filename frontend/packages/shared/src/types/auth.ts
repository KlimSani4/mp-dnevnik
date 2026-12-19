export interface AuthTokens {
  access_token: string
  refresh_token: string
  token_type: 'bearer'
  expires_in: number
}

export interface TelegramWidgetData {
  id: number
  first_name: string
  last_name?: string
  username?: string
  photo_url?: string
  auth_date: number
  hash: string
}

export interface TelegramAuthRequest {
  init_data?: string
  widget_data?: TelegramWidgetData
}

/** VK ID: данные из редиректа VK + PKCE. Обмен кода на токены делает бэкенд (#128). */
export interface VKAuthRequest {
  code: string
  code_verifier: string
  device_id: string
  state: string
}

export interface RefreshTokenRequest {
  refresh_token: string
}

export interface TelegramBotInitResponse {
  token: string
  bot_username: string
}

export type TelegramBotPollResponse =
  | { status: 'pending' }
  | { status: 'complete'; access_token: string; refresh_token: string; token_type: 'bearer' }
