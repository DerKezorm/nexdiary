/**
 * The account pages of the shared account module in nexdiary, against a stand-in of the server: the setup and the
 * invitation with the username that follows the display name, the page that confirms a new address, the profile with
 * one "Save" and one question for the password, the address that waits for its link and the one a provider offers, and
 * the operator's list: "AI allowed" and "Immich allowed" in "Rights" (saved at once), deleting with the number of pages
 * and photos, inviting with how long it holds, the open invitations (expired ones too) withdrawn after a question
 * without the password; and the dialog "Session expired" over an open page.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import type { Me } from '../api/client'
import '../i18n'
import { changeLanguage } from '../i18n'
import { field } from '../test/fields'
import { idle } from '../test/wait'
import { SessionDialog } from '../components/SessionDialog'
import { AccountArea } from './AccountPage'
import { EmailPage, InvitePage, SetupPage } from './AuthPages'
import { AccountsTab } from './settings/AccountsTab'

const me: Me = {
  id: 1, name: 'jule', display_name: 'Jule', role: 'operator', sign_in: 'password', email: 'jule@example.com', language: 'de',
  two_factor: true, totp: true, passkeys: 0, two_factor_recovery_left: 8, avatar: null, version: '0.1.0', whats_new_seen: '0.1.0',
  session_stage: 'full', mail: true, mail_links: true,
  profile: { palette: 'salbei', mode: 'light', layout: 'page', quick_start: true, journal: 'blog', timezone: 'Europe/Berlin', timezone_source: 'browser', ai: true },
}
const auth = {
  status: 'signedIn' as string,
  me: me as Me | null,
  setMe: vi.fn(),
  refresh: vi.fn(async () => undefined),
  signOut: vi.fn(async () => undefined),
  interrupted: false,
  resume: vi.fn(),
  leave: vi.fn(),
}
vi.mock('../state/auth', () => ({ useAuth: () => auth, safeNext: (next: string | null) => next ?? '/' }))

type Call = { method: string; url: string; body: Record<string, unknown> | undefined }
let calls: Call[] = []
let answers: Record<string, unknown> = {}

function serve(): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      const body = init?.body && typeof init.body === 'string' ? JSON.parse(init.body) : undefined
      calls.push({ method, url, body })
      const found = answers[`${method} ${url}`]
      if (found === 204) return new Response(null, { status: 204 })
      return new Response(JSON.stringify(found ?? {}), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
}

let root: Root
let box: HTMLDivElement

async function show(element: React.ReactNode, at: string, path = '*'): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () =>
    root.render(
      <MemoryRouter initialEntries={[at]}>
        <Routes>
          <Route path={path} element={element} />
        </Routes>
      </MemoryRouter>,
    ),
  )
  await idle()
}

function button(text: string, within: ParentNode = document): HTMLButtonElement | undefined {
  return [...within.querySelectorAll<HTMLButtonElement>('button')].find((item) => item.textContent?.trim() === text || item.getAttribute('aria-label') === text)
}

async function click(target: HTMLElement | undefined | null): Promise<void> {
  expect(target).toBeTruthy()
  await act(async () => target!.click())
  await idle()
}

async function type(input: HTMLInputElement | null | undefined, value: string): Promise<void> {
  expect(input).toBeTruthy()
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value')!.set!
  await act(async () => {
    setter.call(input, value)
    input!.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await idle()
}

async function submit(form: HTMLFormElement | null | undefined): Promise<void> {
  expect(form).toBeTruthy()
  await act(async () => form!.requestSubmit())
  await idle()
}

beforeEach(async () => {
  await changeLanguage('de', false)
  auth.status = 'signedIn'
  auth.me = me
  auth.setMe.mockClear()
  auth.interrupted = false
  auth.resume.mockClear()
  answers = { 'GET /api/auth/methods': { password: true, providers: [], passkeys: false, forgot: true }, 'GET /api/locales': [] }
  serve()
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('the setup', () => {
  it('asks for the code, the names, the address and the password twice; the username follows the display name', async () => {
    auth.status = 'setup'
    answers['GET /api/setup'] = { needs_setup: true, code_required: true, signed_in: false, version: '0.12.0', min_password: 12 }
    answers['POST /api/setup'] = me
    await show(<SetupPage />, '/setup')
    expect(box.querySelector('h1')!.textContent).toBe('nexdiary einrichten')
    const labels = [...box.querySelectorAll('label')].map((label) => label.textContent)
    expect(labels).toEqual(['Einrichtungscode', 'Anzeigename', 'Benutzername', 'E-Mail', 'Passwort', 'Passwort wiederholen', 'Nach neuen Versionen sehen'])
    // updates U1: the box is ticked by default.
    expect(box.querySelector<HTMLInputElement>('[data-testid="setup-update-check"] input, input[data-testid="setup-update-check"]')!.checked).toBe(true)
    await type(field('Einrichtungscode', box), 'code-1')
    await type(field('Anzeigename', box), 'Jule Müller')
    expect(field('Benutzername', box)!.value).toBe('jule-mueller')
    await type(field('E-Mail', box), 'jule@example.com')
    await type(field('Passwort', box), 'a long enough password')
    await type(field('Passwort wiederholen', box), 'a long enough password')
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/setup' && call.method === 'POST')!.body).toEqual({
      display_name: 'Jule Müller', name: 'jule-mueller', email: 'jule@example.com', password: 'a long enough password',
      password_confirm: 'a long enough password', code: 'code-1', language: 'de', update_check: true,
    })
    expect(auth.setMe).toHaveBeenCalledWith(me)
  })

  it('sends the box "Nach neuen Versionen sehen" unticked when it is (updates U1)', async () => {
    auth.status = 'setup'
    answers['GET /api/setup'] = { needs_setup: true, code_required: true, signed_in: false, version: '0.12.0', min_password: 12 }
    answers['POST /api/setup'] = me
    await show(<SetupPage />, '/setup')
    await type(field('Einrichtungscode', box), 'code-1')
    await type(field('Anzeigename', box), 'Jule Müller')
    await type(field('Passwort', box), 'a long enough password')
    await type(field('Passwort wiederholen', box), 'a long enough password')
    const tick = box.querySelector<HTMLInputElement>('[data-testid="setup-update-check"] input, input[data-testid="setup-update-check"]')!
    await act(async () => tick.click())
    expect(tick.checked).toBe(false)
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/setup' && call.method === 'POST')!.body).toMatchObject({ update_check: false })
  })
})

describe('the invitation', () => {
  it('takes the display name, the suggested username and the address from the invitation', async () => {
    auth.status = 'signedOut'
    answers['GET /api/invite/key-1'] = { min_password: 12, signed_in_as: null, display_name: 'Kim', name: 'kim', email: 'kim@example.com' }
    answers['POST /api/invite/key-1'] = me
    await show(<InvitePage />, '/invite/key-1', '/invite/:token')
    expect(field('Anzeigename', box)!.value).toBe('Kim')
    expect(field('Benutzername', box)!.value).toBe('kim')
    expect(field('E-Mail', box)!.value).toBe('kim@example.com')
    await type(field('Passwort', box), 'a long enough password')
    await type(field('Passwort wiederholen', box), 'a long enough password')
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.method === 'POST')!.body).toEqual({
      display_name: 'Kim', name: 'kim', email: 'kim@example.com', password: 'a long enough password', password_confirm: 'a long enough password',
    })
  })

  it('says when the invitation ran out', async () => {
    auth.status = 'signedOut'
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url === '/api/invite/key-2'
          ? new Response(JSON.stringify({ detail: { code: 'invite_expired' } }), { status: 404, headers: { 'Content-Type': 'application/json' } })
          : new Response(JSON.stringify({ password: true, providers: [] }), { status: 200, headers: { 'Content-Type': 'application/json' } }),
      ),
    )
    await show(<InvitePage />, '/invite/key-2', '/invite/:token')
    expect(box.querySelector('h1')!.textContent).toBe('Einladung abgelaufen')
  })
})

describe('the page of an address link', () => {
  it('shows the address first and confirms it only with the button', async () => {
    const token = 'e'.repeat(30)
    answers[`GET /api/email/${token}`] = { email: 'neu@example.com' }
    answers[`POST /api/email/${token}`] = { email: 'neu@example.com', confirmed: true }
    await show(<EmailPage />, `/email/${token}`, '/email/:token')
    expect(box.textContent).toContain('neu@example.com')
    expect(calls.some((call) => call.method === 'POST')).toBe(false)
    await click(button('Bestätigen', box))
    expect(calls.some((call) => call.method === 'POST' && call.url === `/api/email/${token}`)).toBe(true)
    expect(box.textContent).toContain('Die Adresse ist bestätigt.')
  })
})

describe('the profile', () => {
  it('saves the display name alone without a question', async () => {
    answers['PUT /api/me/profile'] = { ...me, display_name: 'Julia' }
    await show(<AccountArea part="profile" />, '/settings/profile')
    await type(field('Anzeigename', box), 'Julia')
    await click(button('Speichern', box))
    expect(calls.find((call) => call.url === '/api/me/profile')!.body).toEqual({ display_name: 'Julia' })
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })

  it('asks once for the password when the username and the address change, and sends both with it', async () => {
    answers['PUT /api/me/profile'] = { ...me, name: 'julia', pending_email: 'julia@example.com' }
    await show(<AccountArea part="profile" />, '/settings/profile')
    await type(field('Benutzername', box), 'julia')
    await type(field('E-Mail', box), 'julia@example.com')
    await click(button('Speichern', box))
    expect(calls.some((call) => call.url === '/api/me/profile')).toBe(false)
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
    expect(dialog.textContent).toContain('Bestätige mit deinem Passwort.')
    await type(field('Aktuelles Passwort', dialog), 'the own password')
    await submit(dialog.querySelector('form'))
    expect(calls.filter((call) => call.url === '/api/me/profile')).toHaveLength(1)
    expect(calls.find((call) => call.url === '/api/me/profile')!.body).toEqual({ display_name: 'Jule', name: 'julia', email: 'julia@example.com', password: 'the own password' })
    expect(box.textContent).toContain('Ein Link zum Bestätigen ist an julia@example.com unterwegs.')
  })

  it('takes an address away only with the password', async () => {
    answers['PUT /api/me/profile'] = { ...me, email: '' }
    await show(<AccountArea part="profile" />, '/settings/profile')
    await type(field('E-Mail', box), '')
    await click(button('Speichern', box))
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
    await type(field('Aktuelles Passwort', dialog), 'the own password')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/me/profile')!.body).toEqual({ display_name: 'Jule', email: '', password: 'the own password' })
  })

  it('shows the address that waits, the former name, the offered address and the role', async () => {
    auth.me = { ...me, pending_email: 'neu@example.com', former_name: 'jule-alt', provider_email: 'jule@pocket.example.com', provider_email_from: 'Pocket ID' }
    answers['POST /api/me/email/resend'] = auth.me
    answers['DELETE /api/me/email/pending'] = { ...me }
    answers['DELETE /api/oidc/me/address'] = 204
    answers['GET /api/auth/me'] = me
    await show(<AccountArea part="profile" />, '/settings/profile')
    expect(box.querySelector('[data-testid="email-pending"]')!.textContent).toContain('Wartet auf Bestätigung: neu@example.com')
    expect(box.textContent).toContain('Der alte Benutzername bleibt für dich reserviert.')
    expect(box.querySelector('[data-testid="mail-offer"]')!.textContent).toContain('Adresse von Pocket ID übernehmen?')
    expect(box.querySelector('[data-testid="profile-role"]')!.textContent).toBe('Rolle: Betreiber')
    await click(button('Link nochmal schicken', box))
    expect(calls.some((call) => call.method === 'POST' && call.url === '/api/me/email/resend')).toBe(true)
    await click(button('Zurücknehmen', box))
    expect(calls.some((call) => call.method === 'DELETE' && call.url === '/api/me/email/pending')).toBe(true)
    await click(button('Nein, danke', box))
    expect(calls.some((call) => call.method === 'DELETE' && call.url === '/api/oidc/me/address')).toBe(true)
  })
})

describe("the operator's list", () => {
  const ROWS = [
    { ...me, locked: false, blocked: false, blocked_at: null, has_password: true, ai_allowed: true, immich_allowed: true, self: true, created_at: '2026-10-01T10:00:00Z', last_seen_at: null },
    { ...me, id: 2, name: 'kim', display_name: 'Kim', email: 'kim@example.com', email_confirmed: true, role: 'member', locked: false, blocked: false, blocked_at: null, has_password: true, ai_allowed: true, immich_allowed: false, self: false, created_at: '2026-10-01T10:00:00Z', last_seen_at: '2026-11-20T10:00:00Z' },
  ]

  beforeEach(() => {
    answers['GET /api/accounts'] = ROWS
    answers['GET /api/invites'] = [
      { id: 5, email: 'alex@example.com', display_name: 'Alex', by: 'jule', created_at: '2026-11-20T10:00:00Z', expires_at: '2099-11-27T10:00:00Z', expired: false },
      { id: 6, email: 'old@example.com', display_name: '', by: 'jule', created_at: '2026-10-01T10:00:00Z', expires_at: '2026-10-08T10:00:00Z', expired: true },
    ]
  })

  it('shows a row per account with "Manage", no table and no menu, and the open invitations, expired ones too', async () => {
    await show(<AccountsTab />, '/settings/accounts')
    expect(box.querySelector('table')).toBeNull()
    expect(box.querySelector('[data-testid="account-list"]')!.textContent).toContain('2 Konten')
    expect(box.querySelector('[data-testid="account-row-kim"]')!.textContent).toContain('kim · kim@example.com')
    expect(box.querySelectorAll('[data-testid="account-manage"]')).toHaveLength(2)
    const invites = [...box.querySelectorAll('[data-testid="invite-row"]')].map((row) => row.textContent)
    expect(invites[0]).toContain('Alex')
    expect(invites[1]).toContain('Abgelaufen')
  })

  it('saves "AI allowed" and "Immich allowed" at once in "Rights", on the own account too', async () => {
    answers['PUT /api/accounts/2/permissions'] = { ai_allowed: true, immich_allowed: true }
    answers['PUT /api/accounts/1/permissions'] = { ai_allowed: false, immich_allowed: true }
    await show(<AccountsTab />, '/settings/accounts')
    await click(button('Kim verwalten', box))
    const rights = document.querySelector<HTMLElement>('[data-testid="manage-rights"]')!
    expect(rights.textContent).toContain('KI erlaubt')
    const immich = document.querySelector<HTMLInputElement>('[data-testid="manage-account.rightImmich"]')!
    expect(immich.checked).toBe(false)
    await click(immich)
    expect(calls.find((call) => call.url === '/api/accounts/2/permissions')!.body).toEqual({ immich_allowed: true })
    expect(document.querySelector('[data-testid="manage-confirm"]')).toBeNull()
    await click(button('Schließen'))
    await click(button('Jule verwalten', box))
    const dialog = document.querySelector<HTMLElement>('[data-testid="manage-dialog"]')!
    // On the own account: the boxes, but nothing of what belongs in the profile, and neither signing out nor unlinking.
    expect(button('Konto löschen', dialog)).toBeUndefined()
    expect(button('Überall abmelden', dialog)).toBeUndefined()
    await click(document.querySelector<HTMLInputElement>('[data-testid="manage-account.rightAi"]'))
    expect(calls.find((call) => call.url === '/api/accounts/1/permissions')!.body).toEqual({ ai_allowed: false })
  })

  it('names how many pages and photos a deleted account holds, never what is in them, the 30 days to bring it back, and asks for the password', async () => {
    answers['GET /api/accounts/2/remove-counts'] = { pages: 120, photos: 1 }
    answers['DELETE /api/accounts/2'] = 204
    await show(<AccountsTab />, '/settings/accounts')
    await click(button('Kim verwalten', box))
    await click(button('Konto löschen'))
    const dialog = document.querySelector<HTMLElement>('[data-testid="manage-confirm"]')!
    expect(dialog.textContent).toContain('Das Konto von Kim wird gelöscht.')
    expect(dialog.querySelector('[data-testid="remove-counts"]')!.textContent).toBe('Damit gehen 120 Tagebuchseiten und 1 Foto verloren.')
    // Since konten 1.1.0 a deleted account comes back within 30 days: the question says so, not "for good".
    expect(dialog.textContent).toContain('30 Tage lang kannst du es zurückholen.')
    expect(dialog.textContent).not.toContain('Das lässt sich nicht rückgängig machen.')
    await type(field('Aktuelles Passwort', dialog), 'the own password')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.method === 'DELETE' && call.url === '/api/accounts/2')!.body).toEqual({ current_password: 'the own password' })
  })

  it('signs another account out everywhere after a question without the password', async () => {
    answers['POST /api/accounts/2/sign-out'] = 204
    await show(<AccountsTab />, '/settings/accounts')
    await click(button('Kim verwalten', box))
    await click(button('Überall abmelden'))
    const dialog = document.querySelector<HTMLElement>('[data-testid="manage-confirm"]')!
    expect(dialog.querySelector('input[type="password"]')).toBeNull()
    await submit(dialog.querySelector('form'))
    expect(calls.some((call) => call.url === '/api/accounts/2/sign-out')).toBe(true)
  })

  it('invites with the address, the display name and how long it holds (7 days to start), and shows the link', async () => {
    answers['POST /api/invites'] = { id: 7, email: 'neu@example.com', display_name: 'Neu', by: 'jule', created_at: '2026-11-25T10:00:00Z', expires_at: '2026-12-02T10:00:00Z', expired: false, link: 'https://diary.example.com/invite/abc', sent: true }
    await show(<AccountsTab />, '/settings/accounts')
    await click(button('Einladen', box))
    const dialog = document.querySelector<HTMLElement>('[data-testid="invite-dialog"]')!
    expect((field('Gültig', dialog) as unknown as HTMLSelectElement).value).toBe('7')
    expect(field('Per Mail senden', dialog)).toBeNull()
    await type(field('E-Mail', dialog), 'neu@example.com')
    expect(field('Per Mail senden', dialog)!.checked).toBe(true)
    await type(field('Anzeigename', dialog), 'Neu')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.method === 'POST' && call.url === '/api/invites')!.body).toEqual({ email: 'neu@example.com', display_name: 'Neu', days: 7, send: true })
    expect(dialog.textContent).toContain('Die Einladung ist an neu@example.com unterwegs.')
    expect(dialog.querySelector<HTMLInputElement>('input[readonly]')!.value).toBe('https://diary.example.com/invite/abc')
  })

  it('withdraws an invitation after a question without the password', async () => {
    answers['DELETE /api/invites/6'] = 204
    await show(<AccountsTab />, '/settings/accounts')
    const rows = [...box.querySelectorAll<HTMLElement>('[data-testid="invite-row"]')]
    await click(button('Zurücknehmen', rows[1]))
    const dialog = document.querySelector<HTMLElement>('[data-testid="invite-withdraw"]')!
    expect(dialog.textContent).toContain('Der Link dieser Einladung gilt danach nicht mehr.')
    expect(dialog.querySelector('input[type="password"]')).toBeNull()
    await submit(dialog.querySelector('form'))
    expect(calls.some((call) => call.method === 'DELETE' && call.url === '/api/invites/6')).toBe(true)
  })
})

describe('the dialog "Session expired"', () => {
  it('stays away while the session holds', async () => {
    await show(<SessionDialog />, '/tagebuch')
    expect(document.querySelector('[data-testid="session-expired"]')).toBeNull()
  })

  it('asks for the password over the page, then the code, and the page goes on', async () => {
    auth.interrupted = true
    answers['POST /api/auth/login'] = { second_factor: true, totp: true, passkey: false }
    answers['POST /api/auth/login/totp'] = me
    answers['GET /api/auth/me'] = me
    await show(<SessionDialog />, '/tagebuch')
    const dialog = document.querySelector<HTMLElement>('[data-testid="session-expired"]')!
    expect(dialog.textContent).toContain('Sitzung abgelaufen')
    expect(dialog.textContent).toContain('Was du auf dieser Seite geschrieben hast, bleibt erhalten.')
    await type(field('Passwort', dialog), 'the own password')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/auth/login')!.body).toEqual({ name: 'jule', password: 'the own password', remember: true })
    await type(field('Code', dialog), '123456')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/auth/login/totp')!.body).toEqual({ code: '123456' })
    expect(auth.resume).toHaveBeenCalledWith(me)
  })
})
