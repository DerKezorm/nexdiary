/**
 * The settings in areas, as in nexnotes: a navigation with "My account" for everybody and "Server" for the operator,
 * "About nexdiary" at the end. Every card of the tabs before (My account, Settings, the account menu) has exactly one
 * place, nothing got lost on the way, and the addresses of before lead to the area that holds their cards now. Since the
 * shared account module the language is a part of the profile, the second factor, passkeys and devices are parts of
 * the one card "Security", and the list of accounts is the module's (`AccountsTab`) with its sentence in a card of its
 * own.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'

import type { Me } from '../api/client'
import '../i18n'
import { changeLanguage } from '../i18n'
import { idle } from '../test/wait'
import { AREAS } from './settings/areas'
import { FormerAboutAddress, FormerAccountAddress, SettingsPage } from './SettingsPage'

vi.mock('./settings/AiCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('AiCard') }))
vi.mock('./settings/AttachmentsCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('AttachmentsCard') }))
vi.mock('./settings/ImmichCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ImmichCard', 'ImmichServerCard') }))
vi.mock('./settings/PushCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('RemindersPart', 'PushServerCard') }))
vi.mock('./settings/ReadinessCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ReadinessCard', 'EncryptionCard') }))
vi.mock('./settings/ServerCards', async (original) => ({
  ...(await original()),
  ...(await import('../test/cardStubs')).cardStubs('AccountsHintCard', 'ApiTokensCard', 'LanguagesCard', 'MailCard', 'StorageCard'),
}))
vi.mock('./settings/StorageArea', async () => {
  const { createElement, Fragment } = await import('react')
  // The module's two cards as one stand-in, then nexdiary's own card under them.
  return { StorageArea: ({ children }: { children?: import('react').ReactNode }) => createElement(Fragment, null, createElement('section', { 'data-card': 'StorageArea' }), children) }
})
vi.mock('./settings/LogArea', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('LogCard') }))
vi.mock('./settings/AccountsTab', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('AccountsTab') }))
vi.mock('./settings/SignInCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('SignInPart') }))
vi.mock('./settings/PersonalCards', async (original) => ({
  ...(await original()),
  ...(await import('../test/cardStubs')).cardStubs('FamilyCard', 'GoalCard', 'JournalCard', 'LayoutCard', 'LooksCard', 'PhoneCard'),
}))
vi.mock('./settings/PromptsCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('PromptsCard') }))
vi.mock('./settings/SecurityCards', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('SecurityCard'), AccountNotices: () => null }))
vi.mock('./settings/TemplatesCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('TemplatesCard') }))
vi.mock('./settings/ValuesCard', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ValuesCard') }))
vi.mock('../components/ApiTokens', async (original) => ({ ...(await original()), ...(await import('../test/cardStubs')).cardStubs('ApiTokens') }))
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
          <Route path="/einstellungen" element={<SettingsPage />} />
          <Route path="/einstellungen/:area" element={<SettingsPage />} />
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
const nav = () => box.querySelector('[data-testid="settings-nav"]')!
const groups = () => [...nav().querySelectorAll('p[id^="settings-group-"]')].map((group) => group.textContent)
const entries = () => [...nav().querySelectorAll('a')].map((entry) => entry.textContent?.trim())
const current = () => nav().querySelector('a[aria-current="page"]')?.textContent?.trim()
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
  it('shows the operator both groups as in nexnotes, and About nexdiary at the end', async () => {
    await show('/einstellungen')
    expect(groups()).toEqual(['Mein Konto', 'Server'])
    expect(entries()).toEqual([
      'Profil', 'Sicherheit', 'Darstellung', 'Schreiben', 'Erinnerungen', 'KI', 'Verbindungen',
      'Allgemein', 'Anmeldung', 'Mail', 'Speicher und Sicherung', 'KI-Anbieter', 'Immich', 'Web Push', 'Konten', 'Log',
      'Über nexdiary',
    ])
    expect(nav().textContent).toContain('Jule')
    expect(nav().textContent).toContain('Betreiber')
    expect(current()).toBe('Profil')
    expect(heading()).toBe('Profil')
    await hide()
  })

  it('shows a member only their own account and About nexdiary', async () => {
    asked.role = 'member'
    await show('/einstellungen')
    expect(groups()).toEqual(['Mein Konto'])
    expect(entries()).toEqual(['Profil', 'Sicherheit', 'Darstellung', 'Schreiben', 'Erinnerungen', 'KI', 'Verbindungen', 'Über nexdiary'])
    await hide()
  })

  it('has the same areas in the choice of a narrow page', async () => {
    await show('/einstellungen/mail')
    const jump = box.querySelector<HTMLSelectElement>('[data-testid="settings-jump"]')!
    expect([...jump.querySelectorAll('optgroup')].map((group) => group.label)).toEqual(['Mein Konto', 'Server'])
    expect([...jump.options].map((option) => option.textContent)).toEqual(entries())
    expect(jump.value).toBe('mail')
    await hide()
  })

  it('goes to an area by its link and marks it', async () => {
    await show('/einstellungen')
    const log = box.querySelector<HTMLAnchorElement>('[data-testid="settings-nav-log"]')!
    await act(async () => log.click())
    await idle()
    expect(where()).toBe('/einstellungen/log')
    expect(current()).toBe('Log')
    expect(heading()).toBe('Log')
    await hide()
  })
})

describe('nothing got lost', () => {
  /** Every card of before: the seven tabs of My account, the eleven of Settings, About from the account menu. */
  const BEFORE = [
    // My account
    'SecurityCard', 'LooksCard', 'PhoneCard', 'LayoutCard', 'JournalCard',
    'GoalCard', 'ValuesCard', 'PromptsCard', 'TemplatesCard', 'FamilyCard', 'RemindersPart', 'ImmichCard', 'ApiTokens',
    // Settings
    'AccountsTab', 'StorageCard', 'AccountsHintCard', 'ReadinessCard', 'SignInPart', 'MailCard', 'AiCard', 'ImmichServerCard', 'PushServerCard',
    'AttachmentsCard', 'EncryptionCard', 'StorageArea', 'LanguagesCard', 'LogCard', 'ApiTokensCard',
    // About
    'AboutArea',
    // The cards of the profile, named by the kit since ui 1.1.0
    'profile',
    'sign-out',
  ]

  it('gives every card of before exactly one place', async () => {
    const seen: Record<string, string[]> = {}
    for (const slug of [...AREAS.map((area) => area.slug), 'ueber']) {
      await show(`/einstellungen/${slug}`)
      expect(where(), slug).toBe(`/einstellungen/${slug}`)
      seen[slug] = cards() as string[]
      await hide()
    }
    expect(Object.values(seen).flat().sort()).toEqual([...BEFORE].sort())
    expect(seen).toEqual({
      // The profile's own cards come from the kit, which names every card (ui 1.1.0).
      profil: ['profile', 'sign-out'],
      sicherheit: ['SecurityCard'],
      darstellung: ['LooksCard', 'PhoneCard', 'LayoutCard', 'JournalCard'],
      schreiben: ['GoalCard', 'ValuesCard', 'PromptsCard', 'TemplatesCard', 'FamilyCard'],
      erinnerungen: ['RemindersPart'],
      ki: [],
      verbindungen: ['ImmichCard', 'ApiTokens'],
      allgemein: ['AttachmentsCard', 'LanguagesCard'],
      anmeldung: ['ReadinessCard', 'SignInPart'],
      mail: ['MailCard'],
      speicher: ['StorageArea', 'EncryptionCard'],
      'ki-anbieter': ['AiCard'],
      immich: ['ImmichServerCard'],
      'web-push': ['PushServerCard'],
      konten: ['AccountsTab', 'StorageCard', 'AccountsHintCard', 'ApiTokensCard'],
      log: ['LogCard'],
      ueber: ['AboutArea'],
    })
  })

  it('keeps the cards of the account page itself: profile, password, the own AI, and signing out from the menu', async () => {
    await show('/einstellungen/profil')
    expect(box.textContent).toContain('Anzeigename')
    expect(box.querySelector('#sign-out')?.textContent).toContain('Abmelden')
    await hide()
    await show('/einstellungen/sicherheit')
    expect(box.querySelector('[data-card="SecurityCard"]')).toBeTruthy()
    await hide()
    await show('/einstellungen/ki')
    expect(box.textContent).toContain('KI beim Schreiben')
    await hide()
  })
})

describe('the addresses of before', () => {
  it.each([
    ['/konto', '/einstellungen/profil'],
    ['/konto?tab=security', '/einstellungen/sicherheit'],
    ['/konto?tab=looks', '/einstellungen/darstellung'],
    ['/konto?tab=writing', '/einstellungen/schreiben'],
    ['/konto?tab=reminders', '/einstellungen/erinnerungen'],
    ['/konto?tab=ai', '/einstellungen/ki'],
    ['/konto?tab=connections', '/einstellungen/verbindungen'],
    ['/konto?linked=entra', '/einstellungen/sicherheit?linked=entra'],
    ['/konto?error=oidc_subject_taken', '/einstellungen/sicherheit?error=oidc_subject_taken'],
    ['/einstellungen?tab=accounts', '/einstellungen/konten'],
    ['/einstellungen?tab=signin', '/einstellungen/anmeldung'],
    ['/einstellungen?tab=mail', '/einstellungen/mail'],
    ['/einstellungen?tab=ai', '/einstellungen/ki-anbieter'],
    ['/einstellungen?tab=immich', '/einstellungen/immich'],
    ['/einstellungen?tab=push', '/einstellungen/web-push'],
    ['/einstellungen?tab=files', '/einstellungen/allgemein'],
    ['/einstellungen?tab=backups', '/einstellungen/speicher'],
    ['/einstellungen?tab=languages', '/einstellungen/allgemein'],
    ['/einstellungen?tab=log', '/einstellungen/log'],
    ['/einstellungen?tab=api', '/einstellungen/konten'],
    ['/einstellungen?tab=server&sub=mail', '/einstellungen/mail'],
    ['/einstellungen?tab=looks', '/einstellungen/darstellung'],
    ['/einstellungen?tab=general', '/einstellungen/schreiben'],
    ['/einstellungen?tab=nonsense', '/einstellungen/profil'],
    ['/einstellungen/nonsense', '/einstellungen/profil'],
    ['/ueber', '/einstellungen/ueber'],
  ])('%s leads to %s', async (from, to) => {
    await show(from)
    expect(where()).toBe(to)
    await hide()
  })

  it('sends a member who asks for an area of the server to the profile', async () => {
    asked.role = 'member'
    await show('/einstellungen/konten')
    expect(where()).toBe('/einstellungen/profil')
    await hide()
    await show('/einstellungen?tab=signin')
    expect(where()).toBe('/einstellungen/profil')
    expect(current()).toBe('Profil')
    await hide()
  })
})
