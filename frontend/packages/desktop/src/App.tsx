import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Layout } from './layouts/Layout'
import { AuthGuard } from './components/AuthGuard'
import { HomePage } from './pages/HomePage'
import { SchedulePage } from './pages/SchedulePage'
import { AssignmentsPage } from './pages/AssignmentsPage'
import { SubjectsPage } from './pages/SubjectsPage'
import { SubjectPage } from './pages/SubjectPage'
import { SettingsPage } from './pages/SettingsPage'
import { QueuesPage } from './pages/QueuesPage'
import { NotificationsPage } from './pages/NotificationsPage'
import { OnboardingPage } from './pages/OnboardingPage'
import { ModerationPage } from './pages/ModerationPage'
import { JoinPage } from './pages/JoinPage'
import { VKCallbackPage } from './pages/VKCallbackPage'
import { TelegramGate } from './components/TelegramGate'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 5,
      retry: 1,
    },
  },
})

/**
 * В приложении VK ID (54914733) доверенный redirect — /home.
 * С ?code это возврат из VK ID, иначе просто главная.
 */
function VKHomeRedirect() {
  const { search } = useLocation()
  return new URLSearchParams(search).has('code') ? <VKCallbackPage /> : <Navigate to="/" replace />
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <TelegramGate>
        <Routes>
          <Route path="/onboarding" element={<OnboardingPage />} />
          <Route path="/join/:token" element={<JoinPage />} />
          <Route path="/auth/vk" element={<VKCallbackPage />} />
          <Route path="/home" element={<VKHomeRedirect />} />
          <Route element={<AuthGuard />}>
            <Route element={<Layout />}>
              <Route path="/" element={<HomePage />} />
              <Route path="/schedule" element={<SchedulePage />} />
              <Route path="/assignments" element={<AssignmentsPage />} />
              <Route path="/subjects" element={<SubjectsPage />} />
              <Route path="/subjects/:id" element={<SubjectPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/queues" element={<QueuesPage />} />
              <Route path="/queues/:id" element={<QueuesPage />} />
              <Route path="/notifications" element={<NotificationsPage />} />
              <Route path="/moderation" element={<ModerationPage />} />
            </Route>
          </Route>
        </Routes>
        </TelegramGate>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
