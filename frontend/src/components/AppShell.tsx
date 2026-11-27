import { BarChart3, BookOpen, Heart, Hourglass, Images, PenLine, Settings, SquarePen } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, NavLink, Outlet, useLocation, useMatch, useNavigate } from 'react-router-dom'

import { photosApi, tabFetch } from '../api/client'
import { useAuth } from '../state/auth'
import { CapsulesProvider, useCapsules } from '../state/capsules'
import { SharedProvider, useShared } from '../state/shared'
import { NexuiLanguage } from '../vendor/nexui'
import { WhatsNewAfterUpdate } from '../vendor/nexwasneu/WhatsNew'

import { Avatar } from './Avatar'
import { LightboxProvider } from './Lightbox'
import { PhotoDeleteProvider } from './PhotoDelete'
import { Wordmark } from './Logo'

const NAV = [
  { to: '/', label: 'nav.today', icon: PenLine },
  { to: '/tagebuch', label: 'nav.journal', icon: BookOpen },
  { to: '/fotos', label: 'nav.photos', icon: Images },
  { to: '/statistik', label: 'nav.stats', icon: BarChart3 },
  { to: '/zeitkapseln', label: 'nav.capsules', icon: Hourglass },
  { to: '/geteilt', label: 'nav.shared', icon: Heart },
]

/** The bar at the bottom of a phone holds five: "My photos" is a button in the phone's header there. */
const PHONE_NAV = NAV.filter((item) => item.to !== '/fotos')

/** Whether the person has a photo at all: "My photos" shows from the first one. Asked again on each
 * page change (a photo may have come or gone), a single count. */
function useHasPhotos(): boolean {
  const { pathname } = useLocation()
  const [has, setHas] = useState(false)
  useEffect(() => {
    let alive = true
    photosApi.storage().then(
      (found) => alive && setHas(found.count > 0),
      () => undefined,
    )
    return () => {
      alive = false
    }
  }, [pathname])
  return has
}

/** The frame: a sidebar on a large screen, a header and a bar at the bottom on a phone. */
/** Below this width nexdiary counts as on a phone (the breakpoint `md`). */
const PHONE_WIDTH = 768
const QUICK_SHOWN = 'nexdiary.quickShown'

/**
 * On a phone nexdiary opens on the quick note, once per visit: "Alles" from there stays in the whole app.
 * Off when the person switched it off under My account, Look.
 */
// eslint-disable-next-line react-refresh/only-export-components
export function shouldOpenQuick(pathname: string, quickStart: boolean, width: number, shownBefore: boolean): boolean {
  return pathname === '/' && quickStart && width < PHONE_WIDTH && !shownBefore
}

function useQuickStart() {
  const { me } = useAuth()
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const quickStart = me?.profile?.quick_start ?? false
  useEffect(() => {
    let shown = false
    try {
      shown = sessionStorage.getItem(QUICK_SHOWN) === '1'
    } catch {
      // Private mode: then every time.
    }
    if (!shouldOpenQuick(pathname, quickStart, window.innerWidth, shown)) return
    try {
      sessionStorage.setItem(QUICK_SHOWN, '1')
    } catch {
      // As above.
    }
    navigate('/schnell', { replace: true })
  }, [pathname, quickStart, navigate])
}

/** A short sentence after something was done ("Gespeichert."), handed over by the page that did it as `notice` in the
 * navigation state; shown for a moment, then gone, and not again after a reload. */
function Toast() {
  const location = useLocation()
  const navigate = useNavigate()
  const [shown, setShown] = useState<string | null>(null)
  const notice = (location.state as { notice?: unknown } | null)?.notice
  useEffect(() => {
    if (typeof notice !== 'string') return
    setShown(notice)
    navigate(location.pathname + location.search, { replace: true, state: null })
  }, [notice, navigate, location.pathname, location.search])
  useEffect(() => {
    if (!shown) return
    const timer = window.setTimeout(() => setShown(null), 3500)
    return () => window.clearTimeout(timer)
  }, [shown])
  if (!shown) return null
  return (
    <div role="status" className="rise fixed inset-x-0 bottom-24 z-40 flex justify-center px-4 lg:bottom-8">
      <p className="rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-paper shadow-soft">{shown}</p>
    </div>
  )
}

export function AppShell() {
  return (
    <SharedProvider>
      <CapsulesProvider>
        <PhotoDeleteProvider>
          <LightboxProvider>
            <Frame />
          </LightboxProvider>
        </PhotoDeleteProvider>
      </CapsulesProvider>
    </SharedProvider>
  )
}

/**
 * The way to the settings, as in nexnotes: at the foot of the sidebar the own picture, the name and a gear; in the
 * phone's header the picture alone. No menu: everything, signing out too, is on the settings page.
 */
function SettingsLink({ phone = false }: { phone?: boolean }) {
  const { t } = useTranslation()
  const { me } = useAuth()
  if (!me) return null
  const shown = me.display_name || me.name
  const label = `${shown} · ${t('nav.settings')}`
  return (
    <NavLink
      to="/settings"
      aria-label={label}
      title={label}
      data-testid="settings-link"
      className={({ isActive }) =>
        phone
          ? `block rounded-full ${isActive ? 'ring-2 ring-accent' : ''}`
          : `flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-semibold transition ${isActive ? 'bg-accent-soft text-accent' : 'text-ink-2 hover:bg-sheet-2 hover:text-ink'}`
      }
    >
      <Avatar person={me} size={phone ? 34 : 30} />
      {!phone && (
        <>
          {/* The gear says "settings"; the word stays for screen readers and the tooltip. */}
          <span className="min-w-0 flex-1 truncate">{shown}</span>
          <Settings size={16} className="shrink-0" aria-hidden />
        </>
      )}
    </NavLink>
  )
}

/**
 * "What's new" after an update, from the shared module wasneu: the kit's banner under the head of the page, for the
 * signed-in account, as long as it has texts it has not read or put away; "Was ist neu?" opens them. The account
 * keeps what it read on the server (`whats_new_seen`), so the banner does not come back on another device.
 */
function AfterUpdate() {
  const { i18n } = useTranslation()
  const { me, refresh } = useAuth()
  if (!me) return null
  return (
    <NexuiLanguage language={i18n.language}>
      <WhatsNewAfterUpdate app="nexdiary" logo="/logo.svg?v=2" fetcher={tabFetch} language={i18n.language} onSeen={() => void refresh()} />
    </NexuiLanguage>
  )
}

function Frame() {
  const { t } = useTranslation()
  const { unseen } = useShared()
  const { opened } = useCapsules()
  useQuickStart()
  const hasPhotos = useHasPhotos()
  const menu = NAV.filter((item) => item.to !== '/fotos' || hasPhotos)
  // While writing, the page is the writing: "Save" takes the place of the menu bar on a phone.
  const writing = useMatch('/tag/:date/schreiben') !== null
  return (
    <div className="lg:flex">
      <aside className="sticky top-0 hidden h-dvh w-64 shrink-0 flex-col border-r border-line px-4 py-6 lg:flex">
        <div className="px-2 pb-8">
          <Wordmark />
        </div>
        <nav className="space-y-1" aria-label={t('app.mainMenu')}>
          {menu.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              // Writing a day up belongs to "Today".
              className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-2.5 font-semibold transition ${isActive || (writing && to === '/') ? 'bg-accent-soft text-accent' : 'text-ink-2 hover:bg-sheet-2'}`}
            >
              <Icon size={19} /> {t(label)}
              {to === '/geteilt' && unseen > 0 && (
                <span className="ml-auto rounded-full bg-accent px-1.5 text-xs font-bold text-accent-ink" aria-label={t('shared.badge', { count: unseen })}>
                  {unseen}
                </span>
              )}
              {to === '/zeitkapseln' && opened > 0 && (
                <span className="ml-auto rounded-full bg-accent px-1.5 text-xs font-bold text-accent-ink" aria-label={t('capsules.badge', { count: opened })}>
                  {opened}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto border-t border-line pt-3">
          <SettingsLink />
        </div>
      </aside>

      <main className="min-w-0 flex-1">
        <div className="flex items-center justify-between px-4 pt-4 lg:hidden">
          <Wordmark size={30} />
          <div className="flex items-center gap-2">
            <Link to="/schnell" className="rounded-full bg-accent p-2 text-accent-ink" aria-label={t('quick.open')}>
              <SquarePen size={18} aria-hidden />
            </Link>
            {hasPhotos && (
              <NavLink to="/fotos" className={({ isActive }) => `rounded-full p-2 ${isActive ? 'bg-accent-soft text-accent' : 'text-ink-2 hover:bg-sheet-2'}`} aria-label={t('nav.photos')} title={t('nav.photos')}>
                <Images size={18} aria-hidden />
              </NavLink>
            )}
            <SettingsLink phone />
          </div>
        </div>
        <AfterUpdate />
        <Outlet />
      </main>

      <Toast />
      <nav hidden={writing} className={`fixed inset-x-0 bottom-0 z-30 border-t border-line bg-sheet/95 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden ${writing ? 'hidden' : 'flex'}`} aria-label={t('app.mainMenu')}>
        {PHONE_NAV.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) => `relative flex min-w-0 flex-1 flex-col items-center gap-0.5 py-2.5 text-[0.7rem] font-bold ${isActive ? 'text-accent' : 'text-muted'}`}>
            <Icon size={21} /> <span className="max-w-full truncate">{t(label)}</span>
            {to === '/geteilt' && unseen > 0 && <span className="absolute top-1.5 left-1/2 ml-2 h-2 w-2 rounded-full bg-accent" role="img" aria-label={t('shared.badge', { count: unseen })} />}
            {to === '/zeitkapseln' && opened > 0 && <span className="absolute top-1.5 left-1/2 ml-2 h-2 w-2 rounded-full bg-accent" role="img" aria-label={t('capsules.badge', { count: opened })} />}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}
