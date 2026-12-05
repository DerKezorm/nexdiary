/**
 * Security in the interface, against a stand-in of the server: the sign-in with "stay signed in", the code step (and a
 * passkey as the only second step), the setup of the second factor right after the password with the recovery codes
 * shown once, the page "Security" as the shared account module lays it out (password with when it was changed, second
 * factor "On"/"Off", the last factor that cannot go where the operator requires one, passkeys, signed-in devices, "Mail
 * at a new sign-in"), the notices above it, "Ready for the internet?" and saving the master key with password and code.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import type { Me } from '../api/client'
import '../i18n'
import i18n, { changeLanguage } from '../i18n'
import { LoginPage } from './AuthPages'
import { ReadinessCard } from '../vendor/nexkonten/SignInPage'
import { EncryptionCard } from './settings/ReadinessCards'
import { AccountNotices, SecurityCard } from './settings/SecurityCards'
import { field } from '../test/fields'
import { eventually, idle } from '../test/wait'

const NOW = Date.now()
const me: Me = {
  id: 1, name: 'jule', display_name: 'Jule', role: 'operator', sign_in: 'password', email: 'jule@example.com', language: 'de',
  two_factor: true, totp: true, passkeys: 0, two_factor_recovery_left: 8, avatar: null, version: '0.1.0', whats_new_seen: '0.1.0',
  session_stage: 'full', second_factor_required: true, factor_state: 'active',
  profile: {
    palette: 'salbei', mode: 'light', layout: 'page', quick_start: true, journal: 'blog', timezone: 'Europe/Berlin', timezone_source: 'browser', ai: true,
    notify_login: true, reminder: { mode: 'never', time: '20:30', days: 2, skip_if_written: true, with_prompt: true },
  },
}
const auth = { status: 'signedOut' as string, me: null as Me | null, setMe: vi.fn(), refresh: vi.fn(async () => undefined), signOut: vi.fn(async () => undefined) }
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
      // A file answer as plain bytes: Node 22's Response does not take jsdom's Blob (it did in Node 25), so the
      // test hands over the text and lets the real Response make the blob the client reads.
      if (found instanceof Blob) return new Response(await found.text(), { status: 200 })
      return new Response(JSON.stringify(found ?? {}), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
}

let root: Root
let box: HTMLDivElement

async function show(element: React.ReactNode, at = '/login'): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => root.render(<MemoryRouter initialEntries={[at]}>{element}</MemoryRouter>))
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

async function submit(form: HTMLFormElement | null | undefined): Promise<void> {
  expect(form).toBeTruthy()
  await act(async () => form!.requestSubmit())
  await idle()
}

/** A browser that can do passkeys (a secure context, the API and `navigator.credentials`, as the module's
 * `passkeysSupported` asks), or one that cannot. */
function passkeysInTheBrowser(on: boolean): void {
  Object.defineProperty(window, 'isSecureContext', { value: on, configurable: true })
  Object.defineProperty(navigator, 'credentials', { value: on ? {} : undefined, configurable: true })
  if (on) vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})
}

/** The box of a part of the page "Security" by its test id. */
const part = (name: string) => box.querySelector<HTMLElement>(`[data-testid="${name}"]`)

beforeEach(async () => {
  await changeLanguage('de', false)
  auth.status = 'signedOut'
  auth.me = null
  auth.setMe.mockClear()
  answers = { 'GET /api/auth/methods': { password: true, providers: [], passkeys: true }, 'GET /api/auth/passkeys': [], 'GET /api/auth/sessions': [], 'GET /api/oidc/me': [] }
  serve()
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('signing in', () => {
  it('stays signed in when ticked, and the code step keeps that', async () => {
    passkeysInTheBrowser(false)
    answers['POST /api/auth/login'] = { second_factor: true, totp: true, passkey: false }
    answers['POST /api/auth/login/totp'] = me
    answers['GET /api/auth/me'] = me
    await show(<LoginPage />)
    const remember = box.querySelector<HTMLInputElement>('input[type="checkbox"]')!
    expect(remember.checked).toBe(true)
    expect(box.textContent).toContain('Angemeldet bleiben')
    // No passkey button where the browser has none.
    expect(button('Mit Passkey anmelden')).toBeUndefined()
    expect(field('Benutzername oder E-Mail', box)!.getAttribute('autocomplete')).toBe('username webauthn')
    await type(field('Benutzername oder E-Mail', box), 'jule')
    await type(field('Passwort', box), 'a long enough password')
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/auth/login')!.body).toEqual({ name: 'jule', password: 'a long enough password', remember: true })
    expect(box.querySelector('h1')!.textContent).toBe('Zweiter Faktor')
    await type(field('Code', box), '123456')
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/auth/login/totp')!.body).toEqual({ code: '123456', remember: true })
    expect(auth.setMe).toHaveBeenCalledWith(me)
  })

  it('says so when "stay signed in" is taken off at the password', async () => {
    passkeysInTheBrowser(false)
    answers['POST /api/auth/login'] = me
    answers['GET /api/auth/me'] = me
    await show(<LoginPage />)
    await click(box.querySelector<HTMLInputElement>('input[type="checkbox"]')!)
    await type(field('Benutzername oder E-Mail', box), 'jule@example.com')
    await type(field('Passwort', box), 'a long enough password')
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/auth/login')!.body).toEqual({ name: 'jule@example.com', password: 'a long enough password', remember: false })
  })

  it('offers the passkey beside the code, and only the passkey where the server asks no code', async () => {
    passkeysInTheBrowser(true)
    answers['POST /api/auth/login'] = { second_factor: true, totp: false, passkey: true }
    await show(<LoginPage />)
    expect(button('Mit Passkey anmelden')).toBeTruthy()
    await type(field('Benutzername oder E-Mail', box), 'jule')
    await type(field('Passwort', box), 'a long enough password')
    await submit(box.querySelector('form'))
    expect(field('Code', box)).toBeTruthy()
    expect(button('Mit Passkey anmelden')).toBeTruthy()
    act(() => root.unmount())
    box.remove()
    // No recovery code left: the passkey is the only second step.
    answers['POST /api/auth/login'] = { second_factor: true, totp: false, passkey: true, code: false }
    await show(<LoginPage />)
    await type(field('Benutzername oder E-Mail', box), 'jule')
    await type(field('Passwort', box), 'a long enough password')
    await submit(box.querySelector('form'))
    expect(field('Code', box)).toBeNull()
    expect(button('Mit Passkey anmelden')).toBeTruthy()
  })

  it('says a wrong password in the words of the account module', async () => {
    passkeysInTheBrowser(false)
    answers['POST /api/auth/login'] = undefined
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url === '/api/auth/login'
          ? new Response(JSON.stringify({ detail: { code: 'wrong_credentials' } }), { status: 401, headers: { 'Content-Type': 'application/json' } })
          : new Response(JSON.stringify({ password: true, providers: [], passkeys: false }), { status: 200, headers: { 'Content-Type': 'application/json' } }),
      ),
    )
    await show(<LoginPage />)
    await type(field('Benutzername oder E-Mail', box), 'jule')
    await type(field('Passwort', box), 'not the password')
    await submit(box.querySelector('form'))
    expect(box.textContent).toContain('Benutzername, E-Mail oder Passwort stimmt nicht.')
  })
})

describe('the second factor right after the password', () => {
  it('shows the code for the app, then the recovery codes once, and only "I have them" makes the session full', async () => {
    auth.status = 'signedIn'
    auth.me = { ...me, two_factor: false, totp: false, session_stage: 'setup', second_factor_setup_required: true }
    // Made at run time: a seed written out in a test looks like a real one to the scanners.
    const seed = Array.from({ length: 16 }, (_, index) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[(index * 7 + 3) % 32]).join('')
    answers['POST /api/auth/totp/begin'] = { secret: seed, uri: 'otpauth://totp/x', qr_svg: '<svg xmlns="http://www.w3.org/2000/svg"></svg>' }
    const codes = ['abcde-fghjk', 'mnpqr-stuvw', 'xyz23-45678', 'abcde-23456', 'fghjk-78923', 'mnpqr-xyz23', 'stuvw-45678', 'abcde-mnpqr']
    answers['POST /api/auth/totp/confirm'] = { recovery_codes: codes, account: me }
    answers['POST /api/auth/setup/done'] = me
    await show(<LoginPage />)
    expect(box.querySelector('h1')!.textContent).toBe('Zweiten Faktor einrichten')
    expect(calls.filter((call) => call.url === '/api/auth/totp/begin')).toHaveLength(1)
    expect(box.querySelector('[data-testid="totp-secret"]')!.textContent).toBe(seed.match(/.{4}/g)!.join(' '))
    expect(box.querySelector('img')!.getAttribute('src')).toContain('data:image/svg+xml')
    await type(field('Code', box), '123456')
    await submit(box.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/auth/totp/confirm')!.body).toEqual({ code: '123456', password: '' })
    expect(box.querySelector('h1')!.textContent).toBe('Deine Wiederherstellungscodes')
    expect([...box.querySelectorAll('[data-testid="recovery-codes"] li')].map((item) => item.textContent)).toEqual(codes)
    expect(calls.some((call) => call.url === '/api/auth/setup/done')).toBe(false)
    await click(button('Ich habe sie, weiter', box))
    expect(calls.some((call) => call.url === '/api/auth/setup/done')).toBe(true)
    expect(auth.setMe).toHaveBeenCalledWith(me)
  })

  it('makes the codes anew after a reload, while they wait to be confirmed', async () => {
    auth.status = 'signedIn'
    auth.me = { ...me, session_stage: 'codes', second_factor_setup_required: true }
    answers['POST /api/auth/setup/codes'] = { recovery_codes: ['abcde-fghjk'] }
    await show(<LoginPage />)
    expect(calls.filter((call) => call.url === '/api/auth/setup/codes')).toHaveLength(1)
    expect(calls.some((call) => call.url === '/api/auth/totp/begin')).toBe(false)
    expect(box.textContent).toContain('abcde-fghjk')
  })
})

describe('the own account, Security', () => {
  it("shows the module's parts in its order, the second factor on, and the providers after them", async () => {
    passkeysInTheBrowser(true)
    answers['GET /api/oidc/me'] = [{ slug: 'authentik', label: 'authentik', linked: false }]
    await show(<SecurityCard me={me} />, '/settings/security')
    const headings = [...box.querySelectorAll('h3')].map((heading) => heading.textContent)
    expect(headings).toEqual(['Passwort', 'Zweiter Faktor', 'Wiederherstellungscodes', 'Passkeys', 'Angemeldete Geräte', 'Anmeldeanbieter'])
    expect(part('second-factor-state')!.textContent).toBe('An')
    expect(part('new-sign-in-mail')).toBeTruthy()
  })

  it('says when the password was changed last, and changes it with the new one twice', async () => {
    answers['PUT /api/auth/password'] = 204
    // A day with one digit in day and month: the row writes both with two ("05.03.2026"), on every day the test runs.
    await show(<SecurityCard me={{ ...me, password_changed_at: '2026-03-05T12:00:00Z' }} />, '/settings/security')
    expect(part('password-row')!.textContent).toContain('Zuletzt geändert am 05.03.2026')
    await click(button('Passwort ändern', box))
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
    await type(field('Aktuelles Passwort', dialog), 'the old password')
    // konten 1.1.2: "Neues Passwort" beside "Aktuelles Passwort" and "Passwort wiederholen".
    expect([...dialog.querySelectorAll('label')].map((label) => label.textContent?.trim())).toEqual(
      expect.arrayContaining(['Aktuelles Passwort', 'Neues Passwort', 'Passwort wiederholen']))
    await type(field('Neues Passwort', dialog), 'a long enough password')
    await type(field('Passwort wiederholen', dialog), 'another long password')
    await submit(dialog.querySelector('form'))
    expect(calls.some((call) => call.url === '/api/auth/password')).toBe(false)
    expect(dialog.textContent).toContain('Die beiden Passwörter sind nicht gleich.')
    await type(field('Passwort wiederholen', dialog), 'a long enough password')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/auth/password')!.body).toEqual({ current: 'the old password', new: 'a long enough password', password_confirm: 'a long enough password' })
    expect(box.textContent).toContain('Passwort geändert.')
  })

  it('lists the signed-in devices, signs out one and all others, and switches the mail at a new sign-in', async () => {
    answers['GET /api/auth/sessions'] = [
      { uid: 'a'.repeat(32), id: 'a'.repeat(32), label: 'Firefox auf Windows', device: 'Firefox auf Windows', phone: false, network: 'Netz 203.0.113.0/24', created_at: new Date(NOW).toISOString(), last_seen_at: new Date(NOW).toISOString(), remember: true, current: true, here: true },
      { uid: 'b'.repeat(32), id: 'b'.repeat(32), label: 'Safari auf iPhone', device: 'Safari auf iPhone', phone: true, network: 'eigenes Netz 192.168.1.0/24', created_at: new Date(NOW).toISOString(), last_seen_at: new Date(NOW - 2 * 3600_000).toISOString(), remember: true, current: false, here: false },
    ]
    answers[`DELETE /api/auth/sessions/${'b'.repeat(32)}`] = 204
    answers['POST /api/auth/logout-all'] = 204
    answers['PUT /api/me/new-sign-in-mail'] = { ...me, profile: { ...me.profile, notify_login: false } }
    await show(<SecurityCard me={me} />, '/settings/security')
    const rows = [...part('sessions')!.querySelectorAll('li')]
    expect(rows[0].textContent).toContain('Dieser Browser')
    // This browser: only its network, as in 0.12.0 never the address itself.
    expect(rows[0].textContent).toContain('Netz 203.0.113.0/24')
    // The module's row (konten 1.4.0): the browser, the one form of all nex apps for a moment (E65): "heute, 14:05",
    // just after midnight "gestern, 22:05", then the network; a browser on a phone with the phone symbol.
    expect(rows[1].textContent).toMatch(/^Safari auf iPhone(heute|gestern), \d\d:\d\d · eigenes Netz 192\.168\.1\.0\/24/)
    expect(rows[1].querySelector('svg.lucide-smartphone')).not.toBeNull()
    expect(rows[0].querySelector('svg.lucide-smartphone')).toBeNull()
    expect(button('Abmelden', rows[0])).toBeUndefined()
    await click(button('Abmelden', rows[1]))
    expect(calls.some((call) => call.method === 'DELETE' && call.url === `/api/auth/sessions/${'b'.repeat(32)}`)).toBe(true)
    // "Sign out everywhere else" asks once more (konten 1.4.0).
    await click(button('Überall sonst abmelden', box))
    expect(calls.some((call) => call.url === '/api/auth/logout-all')).toBe(false)
    await submit(document.querySelector<HTMLFormElement>('[data-testid="sign-out-everywhere-dialog"] form'))
    expect(calls.some((call) => call.url === '/api/auth/logout-all')).toBe(true)
    expect(box.textContent).toContain('Alle anderen Geräte sind abgemeldet.')
    const mail = part('new-sign-in-mail') as HTMLInputElement
    expect(mail.checked).toBe(true)
    await click(mail)
    expect(calls.find((call) => call.url === '/api/me/new-sign-in-mail')!.body).toEqual({ on: false })
  })

  it('lists the passkeys and removes one with the password', async () => {
    passkeysInTheBrowser(true)
    const id = 'c'.repeat(32)
    answers['GET /api/auth/passkeys'] = [{ uid: id, id, name: 'Windows Hello', created_at: new Date(NOW).toISOString(), last_used_at: null, credential: 'abcdefgh' }]
    answers[`POST /api/auth/passkeys/${id}/remove`] = me
    await show(<SecurityCard me={me} />, '/settings/security')
    // A day in the one form of all nex apps (E65): "26.11.2026".
    const [year, month, day] = new Date(NOW).toLocaleDateString('sv-SE').split('-')
    expect(part('passkeys')!.textContent).toContain(`angelegt ${day}.${month}.${year} · zuletzt noch nie`)
    await click(button('Passkey Windows Hello entfernen', box))
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
    await type(dialog.querySelector<HTMLInputElement>('input[type="password"]'), 'the own password')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.url === `/api/auth/passkeys/${id}/remove`)!.body).toEqual({ password: 'the own password' })
  })

  describe('passkeys where they cannot be made', () => {
    const hint = () => box.querySelector('[data-testid="passkeys-unavailable"]')
    // konten 1.1.0 (E49): the module's part in the box says what is missing, from the server's `passkeys_can_add`.
    const missing = () => box.querySelector('[data-testid="passkey-needs-address"]')
    const without = { ...me, passkeys_can_add: false }

    it('tells the operator where to enter the public address, with a link there, when the server has none', async () => {
      passkeysInTheBrowser(true)
      await show(<SecurityCard me={without} />, '/settings/security')
      expect(missing()!.textContent).toBe('Passkeys brauchen die öffentliche Adresse mit https. Trag sie zuerst ein: Server › Anmeldung')
      expect(missing()!.querySelector('a')!.getAttribute('href')).toBe('/settings/sign-in')
      expect(button('Passkey hinzufügen', box)).toBeUndefined()
      expect(hint()).toBeNull()
    })

    it('tells a member that the operator has to enter it, and links nowhere', async () => {
      passkeysInTheBrowser(true)
      await show(<SecurityCard me={{ ...without, role: 'member' }} />, '/settings/security')
      expect(missing()!.textContent).toBe('Passkeys brauchen die öffentliche Adresse mit https. Der Betreiber muss sie zuerst eintragen.')
      expect(missing()!.querySelector('a')).toBeNull()
    })

    it('says it in English as well, for both', async () => {
      await changeLanguage('en', false)
      passkeysInTheBrowser(true)
      await show(<SecurityCard me={without} />, '/settings/security')
      expect(missing()!.textContent).toContain('Server › Sign-in')
      act(() => root.unmount())
      box.remove()
      await show(<SecurityCard me={{ ...without, role: 'member' }} />, '/settings/security')
      expect(missing()!.querySelector('a')).toBeNull()
    })

    it("offers the module's button where the server can add one, and the server's answer alone decides", async () => {
      passkeysInTheBrowser(true)
      // The sign-in methods no longer stand in for `passkeys_can_add` (every server since konten 1.1.0 says it).
      answers['GET /api/auth/methods'] = { password: true, providers: [], passkeys: false }
      await show(<SecurityCard me={{ ...me, passkeys_can_add: true }} />, '/settings/security')
      const add = box.querySelector<HTMLButtonElement>('[data-testid="passkey-add"]')!
      expect([add.dataset.kind, add.dataset.icon, add.textContent]).toEqual(['secondary', 'Fingerprint', 'Passkey hinzufügen'])
      expect(missing()).toBeNull()
      expect(calls.some((call) => call.url === '/api/auth/methods')).toBe(false)
    })

    it('keeps the old sentence for a secure page in a browser without passkeys', async () => {
      passkeysInTheBrowser(false)
      Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true })
      await show(<SecurityCard me={me} />, '/settings/security')
      expect(hint()!.textContent).toBe('Passkeys gibt es nur über https (oder localhost) und in Browsern, die sie kennen.')
    })

    it('says without https that passkeys need it, and shows none where the operator does not allow them, unless the account has some', async () => {
      // The module's box (konten 1.4.0) stays without https and says why nothing can be added there.
      passkeysInTheBrowser(false)
      await show(<SecurityCard me={me} />, '/settings/security')
      expect(hint()!.textContent).toBe('Passkeys gibt es nur über https (oder localhost) und in Browsern, die sie kennen.')
      expect(button('Passkey hinzufügen', box)).toBeUndefined()
      act(() => root.unmount())
      box.remove()
      passkeysInTheBrowser(true)
      await show(<SecurityCard me={{ ...me, passkeys_allowed: false }} />, '/settings/security')
      expect(part('passkeys')).toBeNull()
      act(() => root.unmount())
      box.remove()
      answers['GET /api/auth/passkeys'] = [{ uid: 'd'.repeat(32), id: 'd'.repeat(32), name: 'iPhone', created_at: new Date(NOW).toISOString(), last_used_at: null, credential: 'abcdefgh' }]
      await show(<SecurityCard me={{ ...me, passkeys_allowed: false }} />, '/settings/security')
      expect(part('passkeys')!.textContent).toContain('iPhone')
      expect(button('Passkey hinzufügen', box)).toBeUndefined()
    })

    it('says nothing when passkeys can be made', async () => {
      passkeysInTheBrowser(true)
      await show(<SecurityCard me={me} />, '/settings/security')
      expect(hint()).toBeNull()
      expect(button('Passkey hinzufügen', box)).toBeTruthy()
    })
  })

  describe("the codes of a first passkey (konten 1.4.0, the module's boxes)", () => {
    const fresh = { ...me, two_factor: false, totp: false, passkeys: 0, two_factor_recovery_left: 0, factor_state: 'none' as const, second_factor_required: false, passkeys_can_add: true }
    const codes = ['abcde-fghjk', 'mnpqr-stuvw']

    function aDeviceThatMakesOne(): void {
      passkeysInTheBrowser(true)
      const create = vi.fn(async () => ({
        id: 'cred', rawId: new Uint8Array([1, 2, 3]).buffer, type: 'public-key', authenticatorAttachment: 'platform',
        response: { clientDataJSON: new Uint8Array([4]).buffer, attestationObject: new Uint8Array([5]).buffer, getTransports: () => ['internal'] },
        getClientExtensionResults: () => ({}),
      }))
      Object.defineProperty(navigator, 'credentials', { value: { create, get: vi.fn() }, configurable: true })
      // nexdiary's server sends the options as JSON text.
      answers['POST /api/auth/passkeys/begin'] = { options: JSON.stringify({ challenge: 'AQID', rp: { name: 'nexdiary', id: 'localhost' }, user: { id: 'BAUG', name: 'jule', displayName: 'Jule' }, pubKeyCredParams: [] }), token: 'step' }
      answers['POST /api/auth/passkeys'] = { passkey: {}, recovery_codes: codes, account: fresh }
    }

    async function addOne(password?: string): Promise<void> {
      await click(box.querySelector<HTMLButtonElement>('[data-testid="passkey-add"]')!)
      const dialog = document.querySelector<HTMLElement>('[data-testid="passkey-add-dialog"]')!
      if (password) await type(dialog.querySelector<HTMLInputElement>('input[type="password"]'), password)
      await submit(dialog.querySelector('form'))
      expect(calls.find((call) => call.url === '/api/auth/passkeys/begin')!.body).toEqual({ password: password ?? '' })
      // The password comes with the answer too (the server needs it only where the beginning did not confirm).
      expect(calls.find((call) => call.method === 'POST' && call.url === '/api/auth/passkeys')!.body).toMatchObject({ token: 'step', name: expect.any(String), password: password ?? '' })
    }

    it('shows them once in the part "Recovery codes" of an account with a password', async () => {
      aDeviceThatMakesOne()
      await show(<SecurityCard me={fresh} />, '/settings/security')
      expect(part('recovery-part')).toBeNull()
      await addOne('the own password')
      expect([...part('recovery-part')!.querySelectorAll('li')].map((item) => item.textContent)).toEqual(codes)
    })

    it('shows them in the part "Recovery codes" of an account without a password too', async () => {
      aDeviceThatMakesOne()
      await show(<SecurityCard me={{ ...fresh, sign_in: 'oidc' }} />, '/settings/security')
      await addOne()
      expect([...part('recovery-part')!.querySelectorAll('li')].map((item) => item.textContent)).toEqual(codes)
      expect(part('passkeys')!.querySelector('[data-testid="recovery-codes"]')).toBeNull()
    })

    it('offers "Add passkey" on the page that asks for the factor, and loads the account only after "I have them" (E70)', async () => {
      aDeviceThatMakesOne()
      auth.refresh.mockClear()
      const held = { ...fresh, second_factor_required: true, second_factor_setup_required: true, factor_state: 'required' as const }
      await show(<SecurityCard me={held} />, '/settings/security')
      const headings = [...box.querySelectorAll('h3')].map((heading) => heading.textContent)
      expect(headings).toEqual(['Zweiter Faktor', 'Passkeys'])
      expect(button('Passkey hinzufügen', part('passkeys')!)).toBeTruthy()
      await addOne('the own password')
      expect([...part('recovery-part')!.querySelectorAll('li')].map((item) => item.textContent)).toEqual(codes)
      expect(auth.refresh).not.toHaveBeenCalled()
      await click(part('recovery-codes-done')!)
      expect(auth.refresh).toHaveBeenCalledTimes(1)
    })
  })

  it('cannot remove the last factor where the operator requires one', async () => {
    await show(<SecurityCard me={me} />, '/settings/security')
    expect(part('totp-last')!.textContent).toBe('Der letzte zweite Faktor bleibt: Der Betreiber verlangt einen für alle.')
    expect(button('Authenticator-App entfernen', box)).toBeUndefined()
    act(() => root.unmount())
    box.remove()
    await show(<SecurityCard me={{ ...me, passkeys: 1 }} />, '/settings/security')
    expect(button('Authenticator-App entfernen', box)).toBeTruthy()
  })

  it('shows the code for the app again after a reload while it waits for its first code', async () => {
    // Made at run time: a seed written out would look like a real one.
    const waiting = Array.from({ length: 16 }, (_, index) => String.fromCharCode(65 + index)).join('')
    answers['GET /api/auth/totp/setup'] = { secret: waiting, uri: 'otpauth://totp/x', qr_svg: '<svg xmlns="http://www.w3.org/2000/svg"></svg>' }
    await show(<SecurityCard me={{ ...me, totp: false, two_factor: false, factor_state: 'none', second_factor_required: false }} />, '/settings/security')
    expect(part('second-factor-state')!.textContent).toBe('Aus')
    expect(part('totp-secret')!.textContent).toBe('ABCD EFGH IJKL MNOP')
  })

  it('sets up no app for an account without a password, but makes new codes for its passkey (konten 1.4.0)', async () => {
    await show(<SecurityCard me={{ ...me, sign_in: 'oidc', totp: false, two_factor: false, factor_state: 'none', passkeys: 1, two_factor_recovery_left: 8, second_factor_required: false }} />, '/settings/security')
    expect(part('second-factor')!.textContent).toContain('über den Anbieter')
    expect(part('totp-setup')).toBeNull()
    expect(part('recovery-codes-new')).not.toBeNull()
  })

  it('lets an account without a password turn off an app it has from before', async () => {
    await show(<SecurityCard me={{ ...me, sign_in: 'oidc', second_factor_required: false }} />, '/settings/security')
    expect(part('second-factor')!.textContent).not.toContain('über den Anbieter')
    expect(part('totp-remove')).not.toBeNull()
  })
})

describe('the notices above the account pages', () => {
  it('show nothing about access while nothing has it, and name the kind of each that has', async () => {
    answers['GET /api/auth/access'] = { origin: 'self', access: [] }
    await show(<AccountNotices me={{ ...me, new_password_origin: 'self' }} />, '/settings/profile')
    expect(calls.some((call) => call.url === '/api/auth/access')).toBe(true)
    expect(part('remaining-access')).toBeNull()
    expect(box.textContent).toBe('')
    act(() => root.unmount())
    box.remove()
    answers['GET /api/auth/access'] = { origin: 'self', access: [{ id: '1', kind: 'api_key', label: 'Kurzbefehle', last_used_at: null }] }
    await show(<AccountNotices me={{ ...me, new_password_origin: 'self' }} />, '/settings/profile')
    expect(part('remaining-access')!.querySelector('li')!.textContent).toMatch(/^.+: Kurzbefehle$/)
  })

  it("say that the hammer is down, that the operator's link set the password, and what still has access", async () => {
    answers['GET /api/auth/access'] = { origin: 'operator', access: [{ id: '1', kind: 'api_key', label: 'Kurzbefehle', last_used_at: null }] }
    answers['POST /api/auth/access/disconnect'] = { disconnected: 1 }
    answers['POST /api/me/password-reset-notice/seen'] = { ...me, password_reset_notice: false }
    await show(<AccountNotices me={{ ...me, second_factor_off: true, password_reset_notice: true, new_password_origin: 'operator' }} />, '/settings/profile')
    expect(part('second-factor-off')!.textContent).toContain('Zweiter Faktor ist abgeschaltet')
    expect(part('second-factor-off')!.textContent).toContain('NEXDIARY_SECOND_FACTOR_OFF')
    expect(part('reset-by-operator')!.textContent).toContain('Der Betreiber hat dir einen Link für ein neues Passwort erstellt.')
    expect(part('remaining-access')!.textContent).toContain('Kurzbefehle')
    await click(button('Alle trennen', box))
    expect(calls.some((call) => call.url === '/api/auth/access/disconnect')).toBe(true)
    await click(button('Fertig', part('reset-by-operator')!))
    expect(calls.some((call) => call.url === '/api/me/password-reset-notice/seen')).toBe(true)
  })
})

describe("the operator's checks", () => {
  it('shows each point with its state, closed, counts the open ones, and has nexdiary\'s own points in their places', async () => {
    const readiness = {
      state: 'bad', open: 3,
      points: [
        { key: 'address', state: 'ok', title: 'account.ready.address.title', text: 'account.ready.address.ok', values: { address: 'https://diary.example.com', app: 'nexdiary' } },
        { key: 'factorForAll', state: 'bad', title: 'account.ready.factorForAll.title', text: 'account.ready.factorForAll.bad', values: {} },
        { key: 'encryption', state: 'ok', title: 'ready.encryption.title', text: 'ready.encryption.ok', values: {} },
        { key: 'proxy', state: 'warn', title: 'account.ready.proxy.title', text: 'account.ready.proxy.warn', values: { proxy: '172.18.0.2', variable: 'NEXDIARY_TRUSTED_PROXIES', app: 'nexdiary' } },
        { key: 'master_key_saved', state: 'warn', title: 'ready.master_key_saved.title', text: 'ready.master_key_saved.warn', values: {} },
      ],
    }
    await show(<ReadinessCard t={(key, values) => i18n.t(key, values)} readiness={readiness as never} />, '/settings/sign-in')
    expect(box.querySelector('[data-testid="ready-summary"]')!.textContent).toBe('3 Punkte offen')
    const states = [...box.querySelectorAll('[data-state]')].map((item) => item.getAttribute('data-state'))
    expect(states).toEqual(['ok', 'bad', 'ok', 'warn', 'warn'])
    // The card's symbol in the colour of the worst point.
    expect(box.querySelector('[data-ready]')!.getAttribute('data-ready')).toBe('bad')
    expect(box.textContent).toContain('Einträge verschlüsselt')
    expect(box.textContent).toContain('Hauptschlüssel gesichert')
    // Closed, a point says its title; opened, what it means.
    expect(box.textContent).not.toContain('Aus: Ein erratenes oder gestohlenes Passwort reicht')
    for (const toggle of box.querySelectorAll<HTMLButtonElement>('button[aria-expanded]')) await act(async () => toggle.click())
    expect(box.textContent).toContain('https://diary.example.com')
    expect(box.textContent).toContain('Aus: Ein erratenes oder gestohlenes Passwort reicht')
    expect(box.textContent).toContain('NEXDIARY_TRUSTED_PROXIES')
    expect(box.textContent).toContain('Noch nie gesichert.')
  })

  it('saves the master key with the password and the code', async () => {
    auth.me = me
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:x'), revokeObjectURL: vi.fn() }))
    answers['POST /api/settings/master-key'] = new Blob(['nexdiary master key'])
    const saved = vi.fn()
    await show(<EncryptionCard savedAt={null} onSaved={saved} />, '/einstellungen')
    expect(box.textContent).toContain('Noch nie gesichert.')
    expect(box.textContent).toContain('Ältere Sicherungen enthalten auch die Schlüssel von Konten, die inzwischen gelöscht sind')
    await click(button('Hauptschlüssel sichern', box))
    const dialog = document.querySelector('[role="dialog"]')!
    await type(dialog.querySelector<HTMLInputElement>('input[type="password"]'), 'the own password')
    await type(field('Code aus der App', dialog), '654321')
    await submit(dialog.querySelector('form'))
    await eventually(() => {
      expect(saved).toHaveBeenCalled()
      expect(box.textContent).toContain('Hauptschlüssel als Datei gespeichert.')
    }, 'the key being saved')
    expect(calls.find((call) => call.url === '/api/settings/master-key')!.body).toEqual({ current_password: 'the own password', code: '654321' })
  })
})
