import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useLoginWithVK } from '@nexora/shared'
import { Button } from '../components/ui'
import { takePendingVKLogin } from '../lib/vkid'
import { useT } from '../i18n'

/** redirect_uri для VK ID: проверяет state и отдаёт code на бэкенд (#128). */
export function VKCallbackPage() {
  const navigate = useNavigate()
  const { t } = useT()
  const [params] = useSearchParams()
  const login = useLoginWithVK()
  const [error, setError] = useState<string | null>(null)
  // StrictMode вызывает эффект дважды, а code и code_verifier одноразовые
  const started = useRef(false)

  useEffect(() => {
    if (started.current) return
    started.current = true

    const pending = takePendingVKLogin()
    const code = params.get('code')
    const deviceId = params.get('device_id')
    const state = params.get('state')

    if (params.get('error') || !code || !deviceId) {
      setError(t('vk.cancelled'))
      return
    }
    if (!pending || !state || state !== pending.state) {
      setError(t('vk.stateMismatch'))
      return
    }

    login
      .mutateAsync({ code, code_verifier: pending.codeVerifier, device_id: deviceId, state })
      .then(() => {
        const invite = pending.invite
        navigate(invite ? `/join/${encodeURIComponent(invite)}` : '/', { replace: true })
      })
      .catch(() => setError(t('vk.failed')))
  }, [params, login, navigate, t])

  return (
    <div className="min-h-screen flex items-center justify-center bg-surface-50 dark:bg-surface-900 p-4">
      <div className="w-full max-w-sm text-center">
        {error ? (
          <>
            <p className="text-sm text-danger-500 mb-6">{error}</p>
            <Button variant="primary" onClick={() => navigate('/onboarding', { replace: true })}>
              {t('vk.backToLogin')}
            </Button>
          </>
        ) : (
          <div className="flex items-center justify-center gap-2 text-surface-500 dark:text-surface-400">
            <svg className="w-5 h-5 animate-spin text-primary-500" viewBox="0 0 24 24" fill="none">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
            </svg>
            <span className="text-sm font-medium">{t('vk.signingIn')}</span>
          </div>
        )}
      </div>
    </div>
  )
}
