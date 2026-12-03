/**
 * The settings in the frame of the ui kit (plan "Einstellungen"): a navigation with "Mein Konto" for everybody and
 * "Server" for the operator in the plan's order, "Über nexdiary" set apart at the end, English slugs under
 * `/settings/<slug>`. Every card of before has exactly one place (nothing got lost on the way: "Web Push" is a card
 * under General, "Erinnerungen" is Notifications), and every address of before leads, for good, to the area that holds
 * its cards now (`/einstellungen/<deutscher slug>`, `/einstellungen?tab=…`, `/konto?tab=…`, `/ueber`).
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'

import type { Me } from '../api/client'
import '../i18n'
import { changeLanguage } from '../i18n'
import { idle } from '../test/wait'
import { AREAS } from './settings/areas'
import { FormerAboutAddress, FormerAccountAddress, FormerSettingsAddress, SettingsPage } from './SettingsPage'

vi.mock('./settings/KiAreas', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('AiProviderSettings', 'AiAccountSettings') }))
vi.mock('./settings/AttachmentsCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('AttachmentsCard') }))
vi.mock('../immich/Cards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ImmichAccountCard', 'ImmichServerCard') }))
vi.mock('./settings/PushCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('WhenCard', 'PushServerCard') }))
vi.mock('./settings/NotificationsArea', async () => {
  const { createElement, Fragment } = await import('react')
  return { NotificationsArea: () => createElement(Fragment, null, createElement('section', { 'data-card': 'NotifyWays' }), createElement('section', { 'data-card': 'WhenCard' })) }
})
vi.mock('./settings/ReadinessCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('EncryptionCard') }))
vi.mock('./settings/ServerCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('MailArea', 'WhatYouSee') }))
vi.mock('./settings/LanguagesArea', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('LanguagesArea') }))
vi.mock('./settings/StorageArea', async () => {
  const { createElement, Fragment } = await import('react')
  // The module's two cards as one stand-in, then nexdiary's own card under them.
  return { StorageArea: ({ children }: { children?: import('react').ReactNode }) => createElement(Fragment, null, createElement('section', { 'data-card': 'StorageArea' }), children) }
})
vi.mock('./settings/LogArea', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('LogCard') }))
vi.mock('./settings/AccountsTab', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('AccountsTab') }))
vi.mock('./settings/SignInArea', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('SignInArea') }))
vi.mock('./settings/KeysCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ConnectionKeys', 'Interfaces', 'AllKeys') }))
vi.mock('./settings/McpCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ConnectionTools') }))
vi.mock('./settings/VerbindenParts', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('OtherApps', 'OtherAppsOperator') }))
vi.mock('./settings/DeviceParts', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ConnectionDevices', 'DevicesPush') }))
vi.mock('./settings/InstallCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('InstallCard') }))
vi.mock('./settings/AppearanceArea', async () => {
  const { createElement, Fragment } = await import('react')
  const card = (name: string) => createElement('section', { 'data-card': name, key: name })
  return { AppearanceArea: () => createElement(Fragment, null, ['appearance', 'LooksCard', 'PhoneCard', 'LayoutCard', 'JournalCard'].map(card)) }
})
vi.mock('./settings/PersonalCards', async (original) => ({
  ...(await original()),
  ...(await import('../test/cardStubs')).cardStubs('FamilyCard', 'GoalCard', 'JournalCard', 'LayoutCard', 'LooksCard', 'PhoneCard'),
}))
vi.mock('./settings/PromptsCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('PromptsCard') }))
vi.mock('./settings/SecurityCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('SecurityCard'), AccountNotices: () => null }))
vi.mock('./settings/TemplatesCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('TemplatesCard') }))
vi.mock('./settings/ValuesCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ValuesCard') }))
vi.mock('./AboutPage', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('AboutArea') }))

const asked = vi.hoisted(() => ({ role: 'operator' as 'operator' | 'member' }))
const me = (): Me =>
  ({
    id: 1, name: 'jule', display_name: 'Jule', role: asked.role, sign_in: 'password', email: 'jule@example.com', language: 'de',
    two_factor: true, totp: true, passkeys: 0, two_factor_recovery_left: 10, avatar: null, version: '0.1.0', whats_new_seen: '0.1.0',
    profile: { palette: 'salbei', mode: 'light', layout: 'page', quick_start: true, journal: 'blog', timezone: 'Europe/Berlin', timezone_source: 'browser', ai: true },
  }) as Me
vi.mock('../state/auth', () => ({ useAuth: () => ({ me: me(), setMe: () => undefined, signOut: async () => undefined }) }))

let root: Root
let box: HTMLDivElement

function Where() {
  const location = useLocation()
  return <output data-testid="where">{location.pathname + location.search}</output>
}

async function show(entry: string): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () =>
    root.render(
      <MemoryRouter initialEntries={[entry]}>
        <Where />
        <Routes>
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/settings/:area" element={<SettingsPage />} />
          <Route path="/einstellungen" element={<FormerSettingsAddress />} />
          <Route path="/einstellungen/:area" element={<FormerSettingsAddress />} />
          <Route path="/konto" element={<FormerAccountAddress />} />
          <Route path="/ueber" element={<FormerAboutAddress />} />
        </Routes>
      </MemoryRouter>,
    ),
  )
  await idle()
}

async function hide(): Promise<void> {
  await act(async () => root.unmount())
  box.remove()
}

const where = () => box.querySelector('[data-testid="where"]')!.textContent
const entries = () => [...box.querySelectorAll('a[data-testid^="settings-nav-"]')].map((entry) => entry.textContent?.trim())
const current = () => box.querySelector('a[data-testid^="settings-nav-"][aria-current="page"]')?.textContent?.trim()
const cards = () => [...box.querySelectorAll('[data-testid^="settings-area-"] [data-card]')].map((card) => card.getAttribute('data-card'))
const heading = () => box.querySelector('h1')?.textContent

beforeEach(async () => {
  asked.role = 'operator'
  await changeLanguage('de', false)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => new Response(/oidc.me|sessions|passkeys/.test(url) ? '[]' : '{}', { status: 200, headers: { 'Content-Type': 'application/json' } })),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('the navigation', () => {
  it('shows the operator both groups in the order of the plan, and Über nexdiary at the end', async () => {
    await show('/settings/profile')
    expect(box.textContent).toContain('Mein Konto')
    expect(box.textContent).toContain('Server')
    expect(entries()).toEqual([
      'Profil', 'Sicherheit', 'Darstellung', 'Schreiben', 'KI', 'Benachrichtigungen', 'Verbindungen',
      'Allgemein', 'Verbindungen', 'Anmeldung', 'Mail', 'Speicher und Sicherung', 'KI-Anbieter', 'Konten', 'Log',
      'Über nexdiary',
    ])
    expect(box.textContent).toContain('Jule')
    expect(box.textContent).toContain('Betreiber')
    expect(current()).toBe('Profil')
    expect(heading()).toBe('Profil')
    await hide()
  })

  it('shows a member only their own account and Über nexdiary', async () => {
    asked.role = 'member'
    await show('/settings/profile')
    expect(entries()).toEqual(['Profil', 'Sicherheit', 'Darstellung', 'Schreiben', 'KI', 'Benachrichtigungen', 'Verbindungen', 'Über nexdiary'])
    await hide()
  })

  it('names every area by the kit with nexdiary and its word, and nexdiary own areas by its own words', async () => {
    await show('/settings/connections')
    expect(heading()).toBe('Verbindungen')
    expect(box.textContent).toContain('Geräte, andere Apps, API-Schlüssel und KI-Werkzeuge, die mit deinen Einträgen arbeiten.')
    await hide()
    await show('/settings/ai-provider')
    expect(heading()).toBe('KI-Anbieter')
    await hide()
    await show('/settings/writing')
    expect(heading()).toBe('Schreiben')
    await hide()
  })

  it('says under Server › General exactly the cards nexdiary has there, in their order (ui 1.1.3, U-3)', async () => {
    await show('/settings/general')
    expect(heading()).toBe('Allgemein')
    expect(box.textContent).toContain('Grenzen, Funktionen für alle Konten, Web Push und eigene Sprachen.')
    await hide()
  })

  it('goes to an area by its link and marks it', async () => {
    await show('/settings/profile')
    const log = box.querySelector<HTMLAnchorElement>('[data-testid="settings-nav-log"]')!
    await act(async () => log.click())
    await idle()
    expect(where()).toBe('/settings/log')
    expect(current()).toBe('Log')
    expect(heading()).toBe('Log')
    await hide()
  })
})

describe('nothing got lost', () => {
  it('gives every card of before exactly one place, in the order of the plan', async () => {
    const seen: Record<string, string[]> = {}
    for (const slug of [...AREAS.map((area) => area.slug), 'about']) {
      await show(`/settings/${slug}`)
      expect(where(), slug).toBe(`/settings/${slug}`)
      seen[slug] = cards() as string[]
      await hide()
    }
    expect(seen).toEqual({
      // The module's cards, named by the kit: the profile, signing out.
      profile: ['profile', 'sign-out'],
      security: ['SecurityCard'],
      appearance: ['appearance', 'LooksCard', 'PhoneCard', 'LayoutCard', 'JournalCard'],
      writing: ['GoalCard', 'ValuesCard', 'PromptsCard', 'TemplatesCard', 'FamilyCard'],
      ai: ['AiAccountSettings'],
      notifications: ['NotifyWays', 'WhenCard'],
      // The iPhone and iPad app first (the shared module geraete, place 1).
      connections: ['ConnectionDevices', 'InstallCard', 'OtherApps', 'ImmichAccountCard', 'ConnectionKeys', 'ConnectionTools'],
      // "Web Push", an area of its own before, is a card under General (plan E13).
      general: ['AttachmentsCard', 'PushServerCard', 'LanguagesArea'],
      // "Andere nex-Apps" and "Schnittstellen" stood under General before (E67); "Immich" had an area of its own
      // before 0.15.0 (the shared module immich).
      'server-connections': ['OtherAppsOperator', 'ImmichServerCard', 'Interfaces'],
      'sign-in': ['SignInArea'],
      mail: ['MailArea'],
      storage: ['StorageArea', 'EncryptionCard'],
      'ai-provider': ['AiProviderSettings'],
      accounts: ['AccountsTab', 'WhatYouSee', 'AllKeys'],
      log: ['LogCard'],
      about: ['AboutArea'],
    })
  })
})

describe('the addresses of before', () => {
  it.each([
    ['/konto', '/settings/profile'],
    ['/konto?tab=security', '/settings/security'],
    ['/konto?tab=looks', '/settings/appearance'],
    ['/konto?tab=writing', '/settings/writing'],
    ['/konto?tab=reminders', '/settings/notifications'],
    ['/konto?tab=ai', '/settings/ai'],
    ['/konto?tab=connections', '/settings/connections'],
    ['/konto?linked=entra', '/settings/security?linked=entra'],
    ['/konto?error=oidc_subject_taken', '/settings/security?error=oidc_subject_taken'],
    ['/einstellungen', '/settings'],
    ['/einstellungen/profil', '/settings/profile'],
    ['/einstellungen/sicherheit', '/settings/security'],
    ['/einstellungen/sicherheit?linked=entra', '/settings/security?linked=entra'],
    ['/einstellungen/darstellung', '/settings/appearance'],
    ['/einstellungen/schreiben', '/settings/writing'],
    ['/einstellungen/erinnerungen', '/settings/notifications'],
    ['/einstellungen/ki', '/settings/ai'],
    ['/einstellungen/verbindungen', '/settings/connections'],
    ['/einstellungen/allgemein', '/settings/general'],
    ['/einstellungen/anmeldung', '/settings/sign-in'],
    ['/einstellungen/mail', '/settings/mail'],
    ['/einstellungen/speicher', '/settings/storage'],
    ['/einstellungen/ki-anbieter', '/settings/ai-provider'],
    ['/einstellungen/immich', '/settings/server-connections'],
    ['/settings/immich', '/settings/server-connections'],
    ['/einstellungen/web-push', '/settings/general'],
    ['/einstellungen/konten', '/settings/accounts'],
    ['/einstellungen/log', '/settings/log'],
    ['/einstellungen/ueber', '/settings/about'],
    ['/einstellungen?tab=accounts', '/settings/accounts'],
    ['/einstellungen?tab=signin', '/settings/sign-in'],
    ['/einstellungen?tab=mail', '/settings/mail'],
    ['/einstellungen?tab=ai', '/settings/ai-provider'],
    ['/einstellungen?tab=immich', '/settings/server-connections'],
    ['/einstellungen?tab=push', '/settings/general'],
    ['/einstellungen?tab=files', '/settings/general'],
    ['/einstellungen?tab=backups', '/settings/storage'],
    ['/einstellungen?tab=languages', '/settings/general'],
    ['/einstellungen?tab=log', '/settings/log'],
    ['/einstellungen?tab=api', '/settings/accounts'],
    ['/einstellungen?tab=server&sub=mail', '/settings/mail'],
    ['/einstellungen?tab=looks', '/settings/appearance'],
    ['/einstellungen?tab=general', '/settings/writing'],
    ['/einstellungen?tab=nonsense', '/settings'],
    ['/einstellungen/nonsense', '/settings/profile'],
    ['/settings/nonsense', '/settings'],
    ['/settings/erinnerungen', '/settings/notifications'],
    ['/ueber', '/settings/about'],
  ])('%s leads to %s', async (from, to) => {
    await show(from)
    expect(where()).toBe(to)
    await hide()
  })

  it('sends a member who asks for an area of the server to the settings, and the old slug too', async () => {
    asked.role = 'member'
    for (const from of ['/settings/accounts', '/einstellungen/konten']) {
      await show(from)
      expect(where()).toBe('/settings')
      await hide()
    }
  })
})
