import { useEffect, useState, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useAuthStore, useLoginWithTelegram } from '@nexora/shared'

interface TelegramWebApp {
  initData: string
  ready(): void
  expand(): void
  BackButton: { show(): void; hide(): void; onClick(cb: () => void): void; offClick(cb: () => void): void }
}

function telegramWebApp(): TelegramWebApp | null {
  const app = (window as unknown as { Telegram?: { WebApp?: TelegramWebApp } }).Telegram?.WebApp
  return app && app.initData ? app : null
}

/** Сайт внутри Telegram (мини-апп): вход по initData без экрана входа и «Назад» Telegram. */
export function TelegramGate({ children }: { children: ReactNode }) {
  const app = telegramWebApp()
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const login = useLoginWithTelegram()
  const [tried, setTried] = useState(false)
  const navigate = useNavigate()
  const location = useLocation()

  useEffect(() => {
    if (!app) return
    app.ready()
    app.expand()
    if (!isAuthenticated && !tried) {
      setTried(true)
      login.mutate({ init_data: app.initData })
    }
  }, [app, isAuthenticated, tried, login])

  useEffect(() => {
    if (!app) return
    const back = () => navigate(-1)
    if (location.pathname === '/') app.BackButton.hide()
    else app.BackButton.show()
    app.BackButton.onClick(back)
    return () => app.BackButton.offClick(back)
  }, [app, location.pathname, navigate])

  if (app && !isAuthenticated && !login.isError) {
    return <div className="flex h-screen items-center justify-center text-surface-500">Nexora…</div>
  }
  return <>{children}</>
}
