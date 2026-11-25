/**
 * Who is signed in. `loading` until the server answered, `setup` while nexdiary has no account yet, `signedOut`,
 * or `signedIn` with the account. A request that finds the session gone sends `SIGNED_OUT_EVENT`.
 *
 * A session that ends while a page is open does not throw the page away: `interrupted` is set, and the dialog
 * "Session expired" (`components/SessionDialog.tsx`, the shared account module's `sessionExpiredParts`) asks to sign in
 * again right there; the page and what is typed on it stay. Before anything was on screen, the page goes to the
 * sign-in as before.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'

import { ApiError, authApi, SIGNED_OUT_EVENT, type Me } from '../api/client'
import { forgetThumbs } from '../lib/pdfThumbs'
import i18n, { changeLanguage } from '../i18n'
import { browserTimeZone } from '../lib/dates'
import { dropAllShared } from '../lib/sharedInbox'
import { applyMode, applyPalette, isMode, isPalette, storedMode } from '../lib/theme'

type Status = 'loading' | 'setup' | 'signedOut' | 'signedIn'

const REPORTED_ZONE = 'nexdiary.reportedZone'

function reportedZone(): string | null {
  try {
    return localStorage.getItem(REPORTED_ZONE)
  } catch {
    return null
  }
}

function rememberReportedZone(zone: string): void {
  try {
    localStorage.setItem(REPORTED_ZONE, zone)
  } catch {
    // Then this browser reports again next time; no harm.
  }
}

/**
 * Whether this browser tells the server its time zone: never over a zone the person chose; always while the server
 * knows none; else only when this browser's zone changed since it last reported (a journey), not on every page load.
 * Two devices in two zones therefore do not switch the account back and forth: the last one that changed wins.
 */
// eslint-disable-next-line react-refresh/only-export-components
export function shouldReportZone(zone: string, serverZone: string, source: string, reported: string | null): boolean {
  if (!zone || source === 'manual' || zone === serverZone) return false
  return !serverZone || zone !== reported
}

type Auth = {
  status: Status
  me: Me | null
  refresh: () => Promise<void>
  setMe: (me: Me) => void
  signOut: () => Promise<void>
  /** The session ended while a page was open; the dialog "Session expired" stands over it. */
  interrupted: boolean
  /** Signed in again in the dialog: the page goes on where it was. */
  resume: (me: Me) => void
  /** Out of the dialog to the sign-in page (somebody else signs in, or the account is blocked now). */
  leave: () => void
}

const Context = createContext<Auth | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>('loading')
  const [me, setMeState] = useState<Me | null>(null)
  const [interrupted, setInterrupted] = useState(false)

  const setMe = useCallback((next: Me) => {
    setMeState(next)
    setInterrupted(false)
    setStatus('signedIn')
    // The account's language and light or dark win over what this browser remembered.
    if (next.language && next.language !== i18n.language) void changeLanguage(next.language)
    const mode = next.profile?.mode
    if (isMode(mode) && mode !== storedMode()) applyMode(mode)
    const palette = next.profile?.palette
    if (isPalette(palette)) applyPalette(palette)
    // "Today" is the date in the person's own time zone; the server learns it from the browser in use.
    const zone = browserTimeZone()
    if (next.profile && !next.second_factor_setup_required && shouldReportZone(zone, next.profile.timezone, next.profile.timezone_source, reportedZone())) {
      void authApi.preferences({ timezone: zone, timezone_source: 'browser' }).then(
        (profile) => {
          rememberReportedZone(zone)
          setMeState((current) => (current && current.id === next.id ? { ...current, profile } : current))
        },
        () => undefined,
      )
    }
  }, [])

  const refresh = useCallback(async () => {
    try {
      const state = await authApi.setupState()
      if (state.needs_setup) {
        setStatus('setup')
        return
      }
      if (!state.signed_in) {
        setStatus('signedOut')
        setMeState(null)
        return
      }
      setMe(await authApi.me())
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setStatus('signedOut')
        setMeState(null)
      } else {
        // The server is not reachable: keep trying, the page shows the sign-in meanwhile.
        setStatus('signedOut')
      }
    }
  }, [setMe])

  useEffect(() => {
    void refresh()
    const gone = () => {
      forgetThumbs()
      setStatus((now) => {
        // Signed in a moment ago: keep the page and ask to sign in again over it.
        if (now === 'signedIn') {
          setInterrupted(true)
          return now
        }
        setMeState(null)
        return 'signedOut'
      })
    }
    window.addEventListener(SIGNED_OUT_EVENT, gone)
    return () => window.removeEventListener(SIGNED_OUT_EVENT, gone)
  }, [refresh])

  const signOut = useCallback(async () => {
    await authApi.logout().catch(() => undefined)
    // Photos shared into nexdiary that nobody picked up yet do not wait for the next person on this device.
    await dropAllShared()
    // What was drawn of the PDFs of this person does not stay in the tab for the next.
    forgetThumbs()
    setMeState(null)
    setInterrupted(false)
    setStatus('signedOut')
  }, [])

  const resume = useCallback((next: Me) => setMe(next), [setMe])

  const leave = useCallback(() => {
    setInterrupted(false)
    setMeState(null)
    setStatus('signedOut')
  }, [])

  const value = useMemo(
    () => ({ status, me, refresh, setMe, signOut, interrupted, resume, leave }),
    [status, me, refresh, setMe, signOut, interrupted, resume, leave],
  )
  return <Context.Provider value={value}>{children}</Context.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): Auth {
  const value = useContext(Context)
  if (!value) throw new Error('useAuth outside AuthProvider')
  return value
}

/** Only addresses inside nexdiary, so a link cannot send someone elsewhere after signing in. */
// eslint-disable-next-line react-refresh/only-export-components
export function safeNext(next: string | null): string {
  return next && next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/\\') ? next : '/'
}
