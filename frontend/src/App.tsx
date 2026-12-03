import { lazy, Suspense, useEffect, useRef, type ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'

import { AppShell } from './components/AppShell'
import { SessionDialog } from './components/SessionDialog'
import { CapsulesPage } from './pages/CapsulesPage'
import { EmailPage, ForgotPage, InvitePage, LoginPage, ResetPage, SetupPage } from './pages/AuthPages'
import { EntryPage } from './pages/EntryPage'
import { JournalPage } from './pages/JournalPage'
import { LibraryPage } from './pages/LibraryPage'
import { QuickPage } from './pages/QuickPage'
import { ReviewPage } from './pages/ReviewPage'
import { FormerAboutAddress, FormerAccountAddress, FormerSettingsAddress, SettingsPage } from './pages/SettingsPage'
import { AppConnectRoute } from './pages/settings/DeviceParts'
import { ConsentRoute, RequestRoute } from './pages/settings/McpCards'
import { ConnectRoute, ReturnRoute } from './pages/settings/VerbindenParts'
import { SharedEntryPage, SharedPage } from './pages/SharedPage'
import { StatsPage } from './pages/StatsPage'
import { TodayPage } from './pages/TodayPage'
import { waitingShare } from './lib/sharedInbox'
import { useAuth } from './state/auth'

/** The editor is the heaviest part of the app: loaded only when somebody writes. */
const WritePage = lazy(() => import('./pages/WritePage'))

const SECURITY = '/settings/security'
/** The addresses of before that lead to Security (they redirect there themselves). */
const TO_SECURITY = [SECURITY, '/konto', '/einstellungen', '/einstellungen/sicherheit']

/** Everything behind the sign-in: without an account the page goes to the sign-in, and comes back after. An account
 * that still has to set up its second factor (the operator requires one) reaches its security area only. */
function SignedIn({ children }: { children: ReactNode }) {
  const { status, me } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  // Photos shared from another app while nobody was signed in wait in the browser. The way back after the sign-in
  // carries their address, but a sign-on through a provider comes back without it: once fully in, the app looks itself
  // and leads to the quick note, which takes them in.
  const ready = status === 'signedIn' && (!me?.session_stage || me.session_stage === 'full') && !me?.second_factor_setup_required
  const looked = useRef(false)
  useEffect(() => {
    if (!ready || looked.current) return
    looked.current = true
    if (location.pathname === '/schnell' && new URLSearchParams(location.search).has('geteilt')) return
    void waitingShare().then((id) => {
      if (id) navigate(`/schnell?geteilt=${id}`)
    })
  }, [ready, location, navigate])
  if (status === 'loading') return null
  if (status === 'setup') return <Navigate to="/setup" replace />
  if (status === 'signedOut') return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
  // Right after the password, the sign-in page sets the second factor up before anything else opens.
  if (me?.session_stage && me.session_stage !== 'full') return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
  // `/konto` of before leads on to the security area itself and keeps a provider's answer on the way.
  if (me?.second_factor_setup_required && !TO_SECURITY.includes(location.pathname)) return <Navigate to={SECURITY} replace />
  // The session may end while the page is open: the dialog "Session expired" asks to sign in again over it.
  return (
    <>
      {children}
      <SessionDialog />
    </>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="setup" element={<SetupPage />} />
      <Route path="login" element={<LoginPage />} />
      <Route path="invite/:token" element={<InvitePage />} />
      <Route path="forgot" element={<ForgotPage />} />
      <Route path="reset/:token" element={<ResetPage />} />
      <Route path="email/:token" element={<EmailPage />} />
      {/* A program (an AI tool) asks to work as the signed-in account: the page stands alone, like the sign-in. */}
      <Route
        path="oauth/authorize"
        element={
          <SignedIn>
            <ConsentRoute />
          </SignedIn>
        }
      />
      {/* The iPhone app's sign-in sheet (the shared module geraete): signs in, then hands the app a one-time code. */}
      <Route
        path="app-connect"
        element={
          <SignedIn>
            <AppConnectRoute />
          </SignedIn>
        }
      />
      {/* Another nex app asks to connect, and the way back from one (the shared module verbinden). */}
      <Route
        path="connect/app"
        element={
          <SignedIn>
            <ConnectRoute />
          </SignedIn>
        }
      />
      <Route
        path="connect/return"
        element={
          <SignedIn>
            <ReturnRoute />
          </SignedIn>
        }
      />
      {/* The quick note stands alone, without the menus of the app. */}
      <Route
        path="schnell"
        element={
          <SignedIn>
            <QuickPage />
          </SignedIn>
        }
      />
      <Route
        element={
          <SignedIn>
            <AppShell />
          </SignedIn>
        }
      >
        <Route index element={<TodayPage />} />
        <Route path="tagebuch" element={<JournalPage />} />
        <Route path="fotos" element={<LibraryPage />} />
        <Route path="statistik" element={<StatsPage />} />
        <Route path="rueckblick/:kind" element={<ReviewPage />} />
        <Route path="rueckblick/:kind/:start" element={<ReviewPage />} />
        <Route path="zeitkapseln" element={<CapsulesPage />} />
        <Route path="geteilt" element={<SharedPage />} />
        <Route path="geteilt/:from/:date" element={<SharedEntryPage />} />
        <Route path="tag/:date" element={<EntryPage />} />
        {/* A request of an AI tool that waits for the account (the shared module mcp). */}
        <Route path="mcp/requests/:id" element={<RequestRoute />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="settings/:area" element={<SettingsPage />} />
        {/* The addresses of before lead on for good: bookmarks, links in mails, the way back of a provider. */}
        <Route path="einstellungen" element={<FormerSettingsAddress />} />
        <Route path="einstellungen/:area" element={<FormerSettingsAddress />} />
        <Route path="konto" element={<FormerAccountAddress />} />
        <Route path="ueber" element={<FormerAboutAddress />} />
        <Route
          path="tag/:date/schreiben"
          element={
            <Suspense fallback={null}>
              <WritePage />
            </Suspense>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
