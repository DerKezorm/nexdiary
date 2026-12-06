/**
 * Sign-in through providers in the interface, against a stand-in of the server: the sign-in page with a button per provider and the operator's way in when the password is off, a
 * code a way back put in the address told in the module's words, the invitation page, the own account with a row per
 * provider, and Settings, Server, Sign-in with its three cards (the question before the public address changes, the
 * provider list and its form, the authentik card with its steps and reasons), the marks in the account list and taking
 * a link in its dialog "Manage".
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import type { Me, OidcProvider } from '../api/client'
import i18n, { changeLanguage } from '../i18n'
import { field } from '../test/fields'
import { idle } from '../test/wait'
import { ConnectionKeys } from './settings/KeysCards'
import { ReadinessCard } from '../vendor/nexkonten/SignInPage'
import { AccountArea } from './AccountPage'
import { InvitePage, LoginPage } from './AuthPages'
import { AccountsTab } from './settings/AccountsTab'
import { SignInArea } from './settings/SignInArea'

const went: string[] = []
vi.mock('../lib/providers', async (original) => ({ ...(await original<typeof import('../lib/providers')>()), go: (url: string) => went.push(url) }))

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

/** An answer the stand-in gives with a status of its own: `{ status, detail }`. */
type Refusal = { status: number; detail: Record<string, unknown> }

function serve(): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      calls.push({ method, url, body })
      let found = answers[`${method} ${url}`]
      if (typeof found === 'function') found = (found as (body: unknown) => unknown)(body)
      if (found === 204) return new Response(null, { status: 204 })
      if (found && typeof found === 'object' && 'status' in found && 'detail' in found) {
        const refusal = found as Refusal
        return new Response(JSON.stringify({ detail: refusal.detail }), { status: refusal.status, headers: { 'Content-Type': 'application/json' } })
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

async function submit(form: HTMLFormElement | null | undefined): Promise<void> {
  expect(form).toBeTruthy()
  await act(async () => form!.requestSubmit())
  await idle()
}

const PROVIDERS = [{ slug: 'authentik', label: 'authentik' }, { slug: 'entra', label: 'Microsoft' }]

beforeEach(async () => {
  await changeLanguage('de', false)
  auth.status = 'signedOut'
  auth.me = me
  went.length = 0
  answers = { 'GET /api/auth/methods': { password: true, providers: PROVIDERS, passkeys: false, forgot: false } }
  serve()
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('the sign-in page', () => {
  it('has the password form, the line "oder" and a button per provider in the order of the list', async () => {
    await show(<LoginPage />)
    expect(field('Passwort', box)).toBeTruthy()
    expect(box.textContent).toContain('oder')
    const buttons = [...box.querySelectorAll('[data-testid="provider-buttons"] button')].map((item) => item.textContent)
    expect(buttons).toEqual(['Mit authentik anmelden', 'Mit Microsoft anmelden'])
    await click(button('Mit Microsoft anmelden'))
    expect(went).toEqual(['/api/oidc/entra/start'])
  })

  it('without password sign-in shows the buttons only, and the operator finds the form behind a small link', async () => {
    answers['GET /api/auth/methods'] = { password: false, providers: PROVIDERS, passkeys: false, forgot: false }
    await show(<LoginPage />)
    expect(field('Passwort', box)).toBeNull()
    expect(box.textContent).not.toContain('oder')
    expect(button('Mit authentik anmelden')).toBeTruthy()
    await click(button('Als Betreiber mit Passwort anmelden'))
    expect(field('Passwort', box)).toBeTruthy()
  })

  it('keeps the password form while password sign-in is off but no provider is active: nobody could come in otherwise', async () => {
    answers['GET /api/auth/methods'] = { password: false, providers: [], passkeys: false, forgot: false }
    await show(<LoginPage />)
    expect(field('Passwort', box)).toBeTruthy()
    expect(box.querySelector('[data-testid="provider-buttons"] button')).toBeNull()
  })

  it('takes the page a direct link asked for along to the provider, the pairing of the app too', async () => {
    const pairing = '/app-connect?state=s-1&challenge=c-1'
    await show(<LoginPage />, `/login?next=${encodeURIComponent(pairing)}`)
    await click(button('Mit Microsoft anmelden'))
    expect(went).toEqual([`/api/oidc/entra/start?next=${encodeURIComponent(pairing)}`])
  })

  it('tells a code from the way back in the words of the shared module, never the code itself', async () => {
    await show(<LoginPage />, '/login?error=oidc_no_account')
    const alert = box.querySelector('[role="alert"]')?.textContent ?? ''
    expect(alert).toContain('Für dich gibt es hier kein Konto. Bitte um eine Einladung')
    expect(alert).toContain('in deinen Kontoeinstellungen')
    expect(alert).not.toContain('oidc_no_account')
    act(() => root.unmount())
    box.remove()
    await show(<LoginPage />, '/login?error=too_many_attempts')
    expect(box.querySelector('[role="alert"]')?.textContent).toContain('Zu viele Versuche. Warte einen Moment und versuch es dann noch einmal.')
  })
})

describe('the second step after a provider', () => {
  it('offers the passkey where the address says the account has one, and the code field only while codes are left', async () => {
    // A browser that can do passkeys, as the module's `passkeysSupported` asks (taken back at the end).
    Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true })
    Object.defineProperty(navigator, 'credentials', { value: {}, configurable: true })
    vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})
    try {
      answers['GET /api/auth/methods'] = { password: true, providers: PROVIDERS, passkeys: true, forgot: false }
      await show(<LoginPage />, '/login?step=code&passkey=1&code=0')
      expect(button('Mit Passkey anmelden')).toBeTruthy()
      expect(field('Code', box)).toBeNull()
      act(() => root.unmount())
      box.remove()
      await show(<LoginPage />, '/login?step=code&passkey=1')
      expect(button('Mit Passkey anmelden')).toBeTruthy()
      expect(field('Code', box)).toBeTruthy()
      act(() => root.unmount())
      box.remove()
      await show(<LoginPage />, '/login?step=code')
      expect(button('Mit Passkey anmelden')).toBeUndefined()
      expect(field('Code', box)).toBeTruthy()
    } finally {
      Object.defineProperty(navigator, 'credentials', { value: undefined, configurable: true })
    }
  })
})

describe('the code step after a provider', () => {
  it('lands on the page the direct link asked for once the code is given', async () => {
    answers['POST /api/auth/login/totp'] = me
    answers['GET /api/auth/me'] = me
    await show(
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/tag/:date" element={<p data-testid="landed">landed</p>} />
      </Routes>,
      `/login?step=code&next=${encodeURIComponent('/tag/2026-10-01')}`,
    )
    await type(field('Code', box), '123456')
    await submit(box.querySelector('form'))
    expect(calls.some((call) => call.method === 'POST' && call.url === '/api/auth/login/totp')).toBe(true)
    expect(box.querySelector('[data-testid="landed"]')).toBeTruthy()
  })
})

describe('the invitation page', () => {
  it('takes the invitation along to the provider: "Weiter mit …"', async () => {
    answers['GET /api/invite/key-1'] = { min_password: 12, signed_in_as: null, display_name: '', name: '', email: '' }
    await show(<InvitePage />, '/einladung/key-1', '/einladung/:token')
    await click(button('Weiter mit authentik'))
    expect(went).toEqual(['/api/oidc/authentik/start?invite=key-1'])
  })
})

describe('the own account', () => {
  beforeEach(() => {
    auth.status = 'signedIn'
    answers['GET /api/oidc/me'] = [{ slug: 'authentik', label: 'authentik', linked: true }, { slug: 'entra', label: 'Microsoft', linked: false }]
    answers['GET /api/auth/sessions'] = []
    answers['GET /api/auth/passkeys'] = []
  })

  it('has a row per provider: linked can be undone, not linked asks for the password and goes there', async () => {
    answers['POST /api/oidc/entra/link'] = { url: 'https://login.example.com/authorize?x=1' }
    answers['DELETE /api/oidc/authentik/link'] = 204
    await show(<AccountArea part="security" />, '/settings/security')
    const rows = [...box.querySelectorAll('[data-testid="my-providers"] li')].map((item) => item.textContent)
    expect(rows[0]).toContain('authentik')
    expect(rows[0]).toContain('Verknüpft')
    expect(rows[1]).toContain('Nicht verknüpft')
    await click(button('Verknüpfen: Microsoft'))
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
    await type(field('Aktuelles Passwort', dialog), 'my password')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/oidc/entra/link')?.body).toEqual({ password: 'my password' })
    expect(went).toEqual(['https://login.example.com/authorize?x=1'])
    await click(button('Lösen: authentik'))
    expect(calls.some((call) => call.method === 'DELETE' && call.url === '/api/oidc/authentik/link')).toBe(true)
  })

  it('an account through one provider only keeps its last link and says so', async () => {
    auth.me = { ...me, sign_in: 'oidc' }
    await show(<AccountArea part="security" />, '/settings/security')
    expect(box.textContent).toContain('Dieses Konto meldet sich nur über authentik an.')
    expect(button('Lösen: authentik')).toBeUndefined()
    expect(button('Verknüpfen: Microsoft')).toBeUndefined()
  })

  it('back from the provider: the confirmation, or what went wrong in the module\'s words', async () => {
    await show(<AccountArea part="security" />, '/settings/security?linked=entra')
    expect(box.textContent).toContain('Dein Konto ist jetzt mit Microsoft verknüpft.')
    act(() => root.unmount())
    box.remove()
    await show(<AccountArea part="security" />, '/settings/security?error=oidc_subject_taken')
    expect(box.textContent).toContain('Diese Identität ist schon mit einem anderen Konto verknüpft.')
  })
})

// --- Settings, Server, Sign-in ---------------------------------------------------------------------------------------

function entry(change: Partial<OidcProvider> = {}): OidcProvider {
  return {
    id: 1, slug: 'authentik', label: 'authentik', issuer: 'https://auth.example.com/application/o/nexdiary', client_id: 'id-1', has_secret: true,
    scopes: 'openid profile email', enabled: true, auto_create: false, trusts_second_factor: true, managed: 'authentik', position: 0,
    redirect_uri: 'https://diary.example.com/api/oidc/authentik/callback', links: 2, editable: true, ...change,
  }
}

const ADDRESS = { public_url: 'https://diary.example.com', seen: 'https://diary.example.com', forwarded_proto: '', forwarded_host: '', proxy_ignored: false, callback_path: '/api/oidc/authentik/callback', stale: null }

const VIEW = { password_login: true, factor_required: false, passkeys_allowed: true, password_may_go_off: true, factor_may_go_on: true, second_factor_off: false, public_url: 'https://diary.example.com' }

/** Server › Sign-in from the modules (`SignInArea`), against nexdiary's routes. */
async function showCards(
  providers: OidcProvider[] = [entry()],
  address: Record<string, unknown> = ADDRESS,
  change: Partial<typeof VIEW> = {},
): Promise<{ saved: unknown[] }> {
  answers['GET /api/oidc/admin/providers'] = providers
  answers['GET /api/oidc/authentik/address'] = address
  answers['GET /api/server/sign-in'] = { ...VIEW, password_may_go_off: providers.some((item) => item.enabled), ...change }
  answers['GET /api/server/readiness'] = { state: 'ok', open: 0, points: [] }
  const saved: unknown[] = []
  answers['PUT /api/settings'] = (body: { public_url: string; confirm_address: boolean }) => {
    saved.push({ public_url: body.public_url, confirm: body.confirm_address })
    return body.confirm_address
      ? {}
      : { status: 409, detail: { code: 'public_url_change', count: 1, hand: 2, address: 'https://diary.example.com/api/oidc/authentik/callback' } }
  }
  await show(<SignInArea />, '/settings/sign-in')
  return { saved }
}

describe('Settings, Server, Sign-in', () => {
  it('has the cards of the modules in their order, and password sign-in stays on while no provider is active', async () => {
    await showCards([entry({ enabled: false })])
    const titles = [...box.querySelectorAll('h2')].map((item) => item.textContent)
    expect(titles).toEqual(['Bereit fürs Internet?', 'Anmeldung', 'Anmeldeanbieter', 'authentik in einem Schritt'])
    const password = box.querySelector<HTMLInputElement>('[data-testid="sign-in-password"]')
    expect(password?.checked).toBe(true)
    expect(password?.disabled).toBe(true)
  })

  it('asks before the public address changes what authentik and the providers by hand know, and sends again when told so', async () => {
    const { saved } = await showCards()
    const form = box.querySelector<HTMLFormElement>('[data-testid="sign-in-address"]')!
    await type(form.querySelector('input'), 'https://new.example.com')
    await submit(form)
    const question = document.querySelector('[role="dialog"]')?.textContent ?? ''
    expect(question).toContain('https://diary.example.com/api/oidc/authentik/callback')
    expect(question).toContain('2')
    const confirm = [...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')].find((item) => item.dataset.kind !== 'secondary' && item.textContent?.trim())
    await click(confirm)
    expect(saved).toEqual([{ public_url: 'https://new.example.com', confirm: false }, { public_url: 'https://new.example.com', confirm: true }])
  })

  it('lists the providers with their marks, and the form has its fields in a fixed order', async () => {
    await showCards()
    const row = box.querySelector('[data-card="oidc-providers"] li, [data-testid="provider-list"] li')?.textContent ?? ''
    expect(row).toContain('aktiv')
    expect(row).toContain('über authentik eingerichtet')
    await click(button('Anbieter hinzufügen'))
    const form = document.querySelector('[role="dialog"]')!
    const fields = [...form.querySelectorAll('input:not([type="checkbox"])')].map((item) => form.querySelector(`label[for="${item.id}"]`)?.textContent)
    expect(fields.slice(0, 5)).toEqual(['Name auf dem Knopf', 'Kurzname', 'Aussteller (Issuer)', 'Client-ID', 'Client-Geheimnis'])
    const boxes = [...form.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')].map((item) => [form.querySelector(`label[for="${item.id}"]`)?.textContent, item.checked])
    expect(boxes).toEqual([['Aktiv', true], ['Neue Personen bekommen ein Konto', false], ['Der Anbieter prüft den zweiten Faktor selbst', true]])
    await type(field('Name auf dem Knopf', form), 'Mein Login')
    expect(field('Kurzname', form)?.value).toBe('mein-login')
    expect(form.querySelector<HTMLInputElement>('[data-testid="provider-redirect"] input')?.value ?? form.querySelector<HTMLElement>('[data-testid="provider-redirect"]')?.textContent).toBe('https://diary.example.com/api/oidc/mein-login/callback')
  })

  it('asks how many accounts lose the link before a provider goes', async () => {
    answers['GET /api/oidc/admin/providers/1/impact'] = { issuer_change: 0, count: 2, only: 1, only_names: ['olga'] }
    answers['DELETE /api/oidc/admin/providers/1'] = { count: 2, only: 1, only_names: ['olga'] }
    await showCards()
    await click([...box.querySelectorAll<HTMLButtonElement>('button[data-kind="danger"]')].find((item) => item.textContent?.includes('Entfernen')))
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('2 Konten verlieren die Verknüpfung')
    await click([...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button[data-kind="danger"]')].pop())
    expect(calls.some((call) => call.method === 'DELETE' && call.url === '/api/oidc/admin/providers/1')).toBe(true)
  })

  it('shows the steps of the authentik button by name, with the reason of the one that failed', async () => {
    answers['POST /api/oidc/authentik/setup'] = {
      ok: false, client_id: '', issuer: '', provider_id: null, links_dropped: 0,
      steps: [{ key: 'reached', ok: true, detail: 'x' }, { key: 'signingKey', ok: false, detail: 'y', reason: 'token', status: 403 }],
    }
    await showCards([])
    await type(field('Adresse von authentik'), 'https://auth.example.com')
    await type(field('API-Token'), 'token-1')
    await submit(field('API-Token')!.closest('form'))
    const steps = box.querySelector('[data-testid="authentik-steps"]')?.textContent ?? box.textContent ?? ''
    expect(steps).toContain('Verbindung zu authentik')
    expect(steps).toContain('Schlüssel zum Signieren')
    expect(steps).toContain('authentik hat das Token nicht angenommen (Antwort 403).')
    expect(field('API-Token')?.value).toBe('token-1')
  })

  it('without a public address sets up with the one of this browser', async () => {
    answers['POST /api/oidc/authentik/setup'] = { ok: true, client_id: 'c', issuer: 'i', provider_id: 1, links_dropped: 0, steps: [], public_url: window.location.origin }
    await showCards([], { ...ADDRESS, public_url: '' }, { public_url: '' })
    expect(box.textContent).toContain(window.location.origin)
    await type(field('Adresse von authentik'), 'https://auth.example.com')
    await type(field('API-Token'), 'token-1')
    await click(button('Übernehmen und einrichten'))
    expect(calls.find((call) => call.url === '/api/oidc/authentik/setup')?.body).toEqual({
      url: 'https://auth.example.com', token: 'token-1', confirm_issuer_change: false, public_url: window.location.origin,
    })
  })
})

describe('the second factor requirement', () => {
  for (const language of ['de', 'en'] as const) {
    for (const own of [true, false]) {
      it(`says in the module's words whether it can be required (${language}, ${own ? 'with' : 'without'} an own factor)`, async () => {
        await changeLanguage(language, false)
        await showCards([entry()], ADDRESS, { factor_required: false, factor_may_go_on: own })
        const required = box.querySelector<HTMLInputElement>('[data-testid="sign-in-factor"]')
        expect(required).toBeTruthy()
        expect(required!.disabled).toBe(!own)
        expect(box.textContent).toContain(i18n.t('account.factorRequiredSwitch'))
        if (!own) expect(box.textContent).toContain(i18n.t('account.ownSecondFactorFirst'))
      })
    }
  }
})

describe('the account list', () => {
  it('marks the providers of an account and takes a link with the own password in "Manage"', async () => {
    auth.status = 'signedIn'
    answers['GET /api/accounts'] = [
      { ...me, id: 2, name: 'alex', display_name: '', role: 'member', locked: false, blocked: false, blocked_at: null, has_password: true, created_at: '2026-10-01T10:00:00Z', last_seen_at: null, ai_allowed: true, immich_allowed: true,
        providers: [{ id: 7, slug: 'authentik', label: 'authentik' }] },
    ]
    answers['GET /api/invites'] = []
    answers['DELETE /api/oidc/admin/accounts/2/links/7'] = 204
    await show(<AccountsTab />, '/einstellungen/konten')
    expect(box.querySelector('[data-testid="account-row-alex"]')?.textContent).toContain('authentik')
    await click(button('alex verwalten'))
    await click(button('Verknüpfung mit authentik lösen'))
    const dialog = document.querySelector<HTMLElement>('[data-testid="manage-confirm"]')!
    expect(dialog.textContent).toContain('alex kann sich danach nicht mehr über authentik anmelden.')
    await type(field('Aktuelles Passwort', dialog), 'operator password')
    await submit(dialog.querySelector('form'))
    expect(calls.find((call) => call.url === '/api/oidc/admin/accounts/2/links/7')?.body).toEqual({ current_password: 'operator password' })
  })
})

describe('what a provider that checks the second factor leaves waiting', () => {
  it('says at the keys that they work only once the account has a factor of its own, and making one stays possible', async () => {
    auth.status = 'signedIn'
    answers['GET /api/connections/keys'] = {
      app: 'nexdiary', api: true, mcp: false, programs: false, api_path: '/api/v1', mcp_path: null, keys_wait: true, warn_days: 7,
      address: 'https://diary.example.com',
      kinds: [{ id: 'api', prefix: 'nxa_', creatable: true, editable: true, rights: ['read'], default_right: 'read', options: [], areas: null,
        areas_required: false, expiry_days: [30, 90, 365, null], default_days: null, default_days_by_right: {}, max_keys: 20, count: 1, name_max: 100 }],
      keys: [{ id: 1, kind: 'api', name: 'Dashboard', right: 'read', options: {}, areas: null, prefix: 'nxa_ab', created_at: '2026-10-01T10:00:00Z',
        last_used_at: null, expires_at: null, expired: false, expiring: false, blocked: false, legacy: null, program: false }],
    }
    await show(<ConnectionKeys />, '/settings/connections')
    const note = box.querySelector('[data-testid="keys-wait"]')
    expect(note?.textContent).toContain('Wirkt erst, wenn du einen zweiten Faktor einrichtest.')
    expect(note?.querySelector('a')?.getAttribute('href')).toBe('/settings/security')
    expect(box.querySelector('[data-testid="key-wait"]')).toBeTruthy()
    expect(box.querySelector<HTMLButtonElement>('[data-testid="api-keys-new"]')?.disabled).toBe(false)
  })

  it('"Bereit fürs Internet?" names the providers trusted with the second factor', async () => {
    const readiness = { state: 'warn', open: 1, points: [{ key: 'factorForAll', state: 'warn', title: 'account.ready.factorForAll.title', text: 'account.ready.factorForAll.warn', values: { providers: 'authentik', app: 'nexdiary' } }] }
    await show(<ReadinessCard t={(key, values) => i18n.t(key, values)} readiness={readiness as never} />, '/settings/sign-in')
    await act(async () => box.querySelector<HTMLButtonElement>('#ready-factorForAll button, [aria-controls] ')?.click())
    expect(box.textContent).toContain('Bei authentik prüft der Anbieter den zweiten Faktor selbst')
  })
})
