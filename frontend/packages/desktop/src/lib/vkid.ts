/**
 * Вход через VK ID без SDK: authorization code + PKCE (#128).
 * Фронт только запускает вход и проверяет state; код на токены меняет бэкенд (POST /auth/vk).
 * Документация: https://id.vk.ru/about/business/go/docs/ru/vkid/latest/vk-id/connection/start-integration/how-auth-works/auth-flow-web
 */

const AUTHORIZE_URL = 'https://id.vk.ru/authorize'
const STORAGE_KEY = 'vkid_pending'

export const VK_CLIENT_ID = (import.meta.env.VITE_VK_CLIENT_ID as string | undefined) || ''
export const VK_REDIRECT_URI =
  (import.meta.env.VITE_VK_REDIRECT_URI as string | undefined) ||
  (typeof window !== 'undefined' ? `${window.location.origin}/auth/vk` : '')

/** Кнопка показывается только когда задан client_id приложения VK ID. */
export const isVKEnabled = () => VK_CLIENT_ID !== ''

interface PendingVKLogin {
  state: string
  codeVerifier: string
  /** Токен приглашения в группу (#147), чтобы вернуться на /join после входа. */
  invite?: string | null
}

const CHARSET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-'

function randomString(length: number): string {
  const bytes = crypto.getRandomValues(new Uint8Array(length))
  return Array.from(bytes, (b) => CHARSET[b % CHARSET.length]).join('')
}

function base64url(buffer: ArrayBuffer): string {
  let binary = ''
  for (const byte of new Uint8Array(buffer)) binary += String.fromCharCode(byte)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

async function codeChallenge(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))
  return base64url(digest)
}

/** Генерирует PKCE и state, сохраняет их в sessionStorage и уводит на страницу VK ID. */
export async function startVKLogin(invite?: string | null): Promise<void> {
  if (!isVKEnabled()) throw new Error('VK ID is not configured')

  const codeVerifier = randomString(64)
  const state = randomString(32)
  const pending: PendingVKLogin = { state, codeVerifier, invite }
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(pending))

  const params = new URLSearchParams({
    response_type: 'code',
    client_id: VK_CLIENT_ID,
    redirect_uri: VK_REDIRECT_URI,
    state,
    code_challenge: await codeChallenge(codeVerifier),
    code_challenge_method: 'S256',
    scope: 'vkid.personal_info',
  })
  window.location.assign(`${AUTHORIZE_URL}?${params.toString()}`)
}

/** Достаёт и сразу удаляет сохранённые перед входом данные: code_verifier одноразовый. */
export function takePendingVKLogin(): PendingVKLogin | null {
  const raw = sessionStorage.getItem(STORAGE_KEY)
  sessionStorage.removeItem(STORAGE_KEY)
  if (!raw) return null
  try {
    const data = JSON.parse(raw) as PendingVKLogin
    return data.state && data.codeVerifier ? data : null
  } catch {
    return null
  }
}
