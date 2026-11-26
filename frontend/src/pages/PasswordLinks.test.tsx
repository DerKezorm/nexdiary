/**
 * A new password by a link, in the interface, against a stand-in of the server: "Forgot your password?" by mail where
 * the server can send it, else who can help; the page that asks for the link (the same answer for every name), the page
 * of the link (two equal passwords, a link that does not hold or ran out), and the operator who sends a link instead of
 * setting a password (the account module's dialog "Link for a new password"): by mail, or shown once to pass on. Also
 * the passkey button that follows what the server offers, and the new red points.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import type { Me } from '../api/client'
import '../i18n'
import i18n, { changeLanguage } from '../i18n'
import { ForgotPage, LoginPage, ResetPage } from './AuthPages'
import { AccountsTab } from './settings/AccountsTab'
import { ReadinessCard } from '../vendor/nexkonten/SignInPage'
import { SecurityCard } from './settings/SecurityCards'
import { AllKeys } from './settings/KeysCards'
import { StorageArea } from './settings/StorageArea'
import { field } from '../test/fields'
import { idle } from '../test/wait'

const me: Me = {
  id: 1, name: 'jule', display_name: 'Jule', role: 'operator', sign_in: 'password', email: 'jule@example.com', language: 'de',
  two_factor: true, totp: true, passkeys: 0, two_factor_recovery_left: 8, avatar: null, version: '0.1.0', whats_new_seen: '0.1.0',
  session_stage: 'full', second_factor_required: true,
  profile: {
    palette: 'salbei', mode: 'light', layout: 'page', quick_start: true, journal: 'blog', timezone: 'Europe/Berlin', timezone_source: 'browser', ai: true,
    notify_login: true, reminder: { mode: 'never', time: '20:30', days: 2, skip_if_written: true, with_prompt: true },
  },
}
const auth = { status: 'signedOut' as string, me: me as Me | null, setMe: vi.fn(), refresh: vi.fn(async () => undefined), signOut: vi.fn(async () => undefined) }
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
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      calls.push({ method, url, body })
      const found = answers[`${method} ${url}`]
      if (found === 204) return new Response(null, { status: 204 })
      if (found && typeof found === 'object' && 'refused' in found) {
        const code = (found as { refused: string }).refused
        return new Response(JSON.stringify({ detail: { code } }), { status: code === 'reset_off' ? 409 : 404, headers: { 'Content-Type': 'application/json' } })
      }
      return new Response(JSON.stringify(found ?? {}), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
}

let root: Root
let box: HTMLDivElement


async function show(element: React.ReactNode, at = '/login', path = '*'): Promise<void> {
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

async function click(target: HTMLElement | undefined): Promise<void> {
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

async function submit(form: HTMLFormElement | null): Promise<void> {
  expect(form).toBeTruthy()
  await act(async () => form!.requestSubmit())
  await idle()
}

beforeEach(async () => {
  await changeLanguage('de', false)
  auth.status = 'signedOut'
  auth.me = me
  answers = { 'GET /api/auth/methods': { password: true, providers: [], passkeys: false, forgot: false } }
  serve()
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('"Passwort vergessen?" on the sign-in page', () => {
  /** Without mail the link only says who can help (the operator's link under Accounts). */
  const NO_MAIL = 'Der Betreiber kann dir unter Konten einen Link erstellen, mit dem du ein neues Passwort setzt.'

  it('leads to the page of the link where mail works, else says who can help', async () => {
    await show(<LoginPage />)
    expect(box.textContent).not.toContain(NO_MAIL)
    await click(button('Passwort vergessen?', box))
    expect(box.textContent).toContain(NO_MAIL)
    act(() => root.unmount())
    box.remove()
    answers['GET /api/auth/methods'] = { password: true, providers: [], passkeys: false, forgot: true }
    await show(<LoginPage />)
    await click(button('Passwort vergessen?', box))
    expect(box.textContent).not.toContain(NO_MAIL)
  })

  it('asks for the link with the username or address, and says the same whatever was typed', async () => {
    answers['GET /api/auth/methods'] = { password: true, providers: [], passkeys: false, forgot: true }
    answers['POST /api/auth/forgot'] = { ok: true }
    await show(<ForgotPage />, '/forgot')
    expect(box.querySelector('h1')!.textContent).toBe('Passwort vergessen')
    await type(field('Benutzername oder E-Mail', box), '  ghost ')
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/auth/forgot')!.body).toEqual({ name: 'ghost' })
    expect(box.textContent).toContain('Wenn es dazu ein Konto mit Adresse gibt, ist ein Link unterwegs.')
    expect(box.textContent).not.toContain('nicht gefunden')
  })

  it('says at once who can help when the server has no mail set up, and asks nothing of it', async () => {
    await show(<ForgotPage />, '/forgot')
    expect(box.textContent).toContain(NO_MAIL)
    expect(box.querySelector('form')).toBeNull()
    expect(calls.some((call) => call.url === '/api/auth/forgot')).toBe(false)
  })

  it('still says so when the mail was switched off between the page opening and the request', async () => {
    answers['GET /api/auth/methods'] = { password: true, providers: [], passkeys: false, forgot: true }
    answers['POST /api/auth/forgot'] = { refused: 'reset_off' }
    await show(<ForgotPage />, '/forgot')
    await type(field('Benutzername oder E-Mail', box), 'anna')
    await submit(box.querySelector('form'))
    expect(box.textContent).toContain(NO_MAIL)
  })
})

describe('the page of the link', () => {
  const at = '/reset/' + 'a'.repeat(30)

  it('takes two equal passwords and sets them', async () => {
    answers[`GET /api/reset/${'a'.repeat(30)}`] = { name: 'anna', display_name: 'Anna', min_password: 12 }
    answers[`POST /api/reset/${'a'.repeat(30)}`] = 204
    await show(<ResetPage />, at, '/reset/:token')
    expect(box.querySelector('h1')!.textContent).toBe('Neues Passwort setzen')
    expect(box.textContent).toContain('Wähle ein neues Passwort für Anna.')
    await type(field('Neues Passwort', box), 'a long enough password')
    await type(field('Passwort wiederholen', box), 'another long password')
    await submit(box.querySelector('form'))
    expect(calls.some((call) => call.method === 'POST')).toBe(false)
    expect(box.textContent).toContain('Die beiden Passwörter sind nicht gleich.')
    await type(field('Passwort wiederholen', box), 'a long enough password')
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.method === 'POST')!.body).toEqual({ password: 'a long enough password', password_confirm: 'a long enough password' })
    expect(box.querySelector('h1')!.textContent).toBe('Passwort gespeichert')
  })

  it('says so when the link does not hold, at once and after trying, and when it ran out', async () => {
    answers[`GET /api/reset/${'a'.repeat(30)}`] = { refused: 'reset_invalid' }
    await show(<ResetPage />, at, '/reset/:token')
    expect(box.querySelector('h1')!.textContent).toBe('Link nicht gültig')
    act(() => root.unmount())
    box.remove()
    answers[`GET /api/reset/${'a'.repeat(30)}`] = { refused: 'reset_expired' }
    await show(<ResetPage />, at, '/reset/:token')
    expect(box.querySelector('h1')!.textContent).toBe('Link abgelaufen')
    act(() => root.unmount())
    box.remove()
    answers[`GET /api/reset/${'a'.repeat(30)}`] = { name: 'anna', display_name: '', min_password: 12 }
    answers[`POST /api/reset/${'a'.repeat(30)}`] = { refused: 'reset_invalid' }
    await show(<ResetPage />, at, '/reset/:token')
    await type(field('Neues Passwort', box), 'a long enough password')
    await type(field('Passwort wiederholen', box), 'a long enough password')
    await submit(box.querySelector('form'))
    expect(box.querySelector('h1')!.textContent).toBe('Link nicht gültig')
  })
})

describe("the operator sends a link instead of setting a password", () => {
  const rows = [
    { ...me, locked: false, blocked: false, blocked_at: null, has_password: true, ai_allowed: true, immich_allowed: true, created_at: '2026-10-01T10:00:00Z', last_seen_at: null },
    { ...me, id: 2, name: 'anna', display_name: 'Anna', email: 'anna@example.com', email_confirmed: true, role: 'member', locked: false, blocked: true, blocked_at: '2026-10-05T10:00:00Z', has_password: true, ai_allowed: true, immich_allowed: true, created_at: '2026-10-01T10:00:00Z', last_seen_at: null },
  ]

  async function ask(mailLinks: boolean): Promise<void> {
    auth.me = { ...me, mail_links: mailLinks }
    answers['GET /api/accounts'] = rows
    answers['GET /api/invites'] = []
    await show(<AccountsTab />, '/settings/accounts')
    expect(box.textContent).not.toContain('Passwort geben')
    const manage = [...box.querySelectorAll<HTMLButtonElement>('[data-testid="account-manage"]')]
    await click(manage[1])
    // Also for a blocked account: the block stays.
    await click(button('Link für ein neues Passwort'))
    const dialog = document.querySelector('[data-testid="reset-link-dialog"]')!
    expect(dialog.textContent).toContain('Mit dem Link setzt Anna selbst ein neues Passwort. Du erfährst es nie.')
    expect((field('Gültig', dialog as HTMLElement) as unknown as HTMLSelectElement).value).toBe('1')
    await type(dialog.querySelector<HTMLInputElement>('input[type="password"]'), 'the own password')
    await submit(dialog.querySelector('form'))
  }

  it('sends it by mail where that works, and the interface says where it went', async () => {
    answers['POST /api/accounts/2/reset-link'] = { sent: true, email: 'anna@example.com', expires_at: '2026-10-08T10:00:00Z', days: 1 }
    await ask(true)
    expect(calls.find((call) => call.url === '/api/accounts/2/reset-link')!.body).toEqual({ days: 1, send: true, current_password: 'the own password' })
    expect(document.body.textContent).toContain('Der Link ist an anna@example.com unterwegs.')
    expect(calls.some((call) => call.url.endsWith('/password'))).toBe(false)
  })

  it('shows the link once where mail does not work, and never a password', async () => {
    answers['POST /api/accounts/2/reset-link'] = { sent: false, link: 'https://diary.example.com/reset/abc', expires_at: '2026-10-08T10:00:00Z', days: 1 }
    await ask(false)
    expect(calls.find((call) => call.url === '/api/accounts/2/reset-link')!.body).toEqual({ days: 1, send: false, current_password: 'the own password' })
    expect(document.body.textContent).toContain('Gib diesen Link weiter. Er gilt nur einmal.')
    expect(document.querySelector<HTMLInputElement>('[data-testid="reset-link"] input[readonly]')!.value).toBe('https://diary.example.com/reset/abc')
    expect(document.body.textContent).not.toContain('Das neue Passwort für')
  })
})

describe('what the server offers', () => {
  it('offers no passkey button where the server offers no passkeys', async () => {
    Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true })
    vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})
    answers['GET /api/auth/passkeys'] = []
    answers['GET /api/auth/sessions'] = []
    answers['GET /api/oidc/me'] = []
    answers['GET /api/auth/methods'] = { password: true, providers: [], passkeys: false }
    await show(<SecurityCard me={me} />, '/settings/security')
    expect(button('Passkey hinzufügen', box)).toBeUndefined()
    act(() => root.unmount())
    box.remove()
    answers['GET /api/auth/methods'] = { password: true, providers: [], passkeys: true }
    await show(<SecurityCard me={me} />, '/settings/security')
    expect(button('Passkey hinzufügen', box)!.disabled).toBe(false)
  })

  it('says why the brake and the proxy are red when public networks are trusted', async () => {
    const readiness = {
      state: 'bad', open: 2,
      points: [
        { key: 'brake', state: 'bad', title: 'account.ready.brake.title', text: 'account.ready.brake.bad', values: { networks: '0.0.0.0/0' } },
        { key: 'proxy', state: 'bad', title: 'account.ready.proxy.title', text: 'account.ready.proxy.bad', values: { networks: '0.0.0.0/0', variable: 'NEXDIARY_TRUSTED_PROXIES' } },
      ],
    }
    await show(<ReadinessCard t={(key, values) => i18n.t(key, values)} readiness={readiness as never} />, '/settings/sign-in')
    expect([...box.querySelectorAll('[data-state]')].map((item) => item.getAttribute('data-state'))).toEqual(['bad', 'bad'])
    for (const toggle of box.querySelectorAll<HTMLButtonElement>('button[aria-expanded]')) await act(async () => toggle.click())
    expect(box.textContent).toContain('enthält öffentliche Netze (0.0.0.0/0)')
    expect(box.textContent).toContain('nicht auf das ganze Internet')
  })

  it('says when the protection against guessing fails its own test', async () => {
    const readiness = { state: 'bad', open: 1, points: [{ key: 'brake', state: 'bad', title: 'account.ready.brake.title', text: 'account.ready.brake.broken', values: { app: 'nexdiary' } }] }
    await show(<ReadinessCard t={(key, values) => i18n.t(key, values)} readiness={readiness as never} />, '/settings/sign-in')
    for (const toggle of box.querySelectorAll<HTMLButtonElement>('button[aria-expanded]')) await act(async () => toggle.click())
    expect(box.textContent).toContain('besteht seinen eigenen Test nicht')
  })
})

describe("the operator's pages say what they hold", () => {
  it('tells that a backup holds the secrets of the server, in German and in English', async () => {
    // The cards of the shared module sicherung, with nexdiary's sentence of what a backup holds.
    answers['GET /api/server/storage'] = { app: 'nexdiary', used: 0, parts: [], complete: true, total: 1, disk_used: 0, free: 1, nearly_full: false, where: {}, network: [] }
    answers['GET /api/server/storage/backups'] = { schedule: { every: 'daily', time: '03:00', keep: 7 }, zone: 'UTC', last: null, count: 0, kept: 0, failure: null, running: false, restore_failure: null, restored: null, restore: 'restart', download_password: false, backups: [] }
    await show(<StorageArea />, '/einstellungen')
    expect(box.textContent).toContain('Sie enthält auch die Server-Geheimnisse; bewahre sie wie ein Passwort auf.')
    expect(box.textContent).toContain('Der Hauptschlüssel ist nie dabei')
    act(() => root.unmount())
    box.remove()
    await changeLanguage('en', false)
    await show(<StorageArea />, '/einstellungen')
    expect(box.textContent).toContain("It holds the server's secrets too; keep it like a password.")
  })

  it('shows the operator whose key it is, never its first characters or what it is called (schluessel since E36)', async () => {
    // The module's overview (schluessel 1.0.0): nexdiary's store never opens the sealed name for the operator.
    answers['GET /api/connections/admin/keys'] = {
      keys: [{ id: 1, kind: 'api', name: null, right: 'read', options: {}, areas: null, prefix: 'nxa_Ab3d', created_at: '2026-10-01T10:00:00Z',
        last_used_at: null, expires_at: null, expired: false, expiring: false, blocked: false, legacy: null, program: false,
        account: { id: 2, name: 'anna', display_name: '', out: false } }],
    }
    await show(<AllKeys />, '/settings/accounts')
    const row = box.querySelector('[data-testid="all-keys-row"]')!
    expect(row.textContent).not.toContain('nxa_Ab3d')
    expect(row.textContent).toContain('anna')
    expect(row.textContent).not.toContain('undefined')
    expect(row.textContent).not.toContain('null')
  })
})
