/**
 * My account with sign-in providers: the box of the shared sign-in module under Security (how an account proves itself
 * before it links another provider), the address a provider offers, and the way to a fresh sign-in for an account
 * without a password. The server is a stand-in; what it says is put in per test.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import type { Me } from '../api/client'
import i18n, { changeLanguage } from '../i18n'
import de from '../i18n/de.json'
import en from '../i18n/en.json'
import fr from '../i18n/fr.json'
import { field } from '../test/fields'
import { idle } from '../test/wait'
import { AccountArea } from './AccountPage'

const scene = vi.hoisted(() => ({ assigned: [] as string[] }))
vi.mock('../lib/providers', async (original) => ({ ...(await original<object>()), go: (url: string) => void scene.assigned.push(url) }))

const me: Me = {
  id: 1, name: 'jule', display_name: 'Jule', role: 'member', sign_in: 'password', email: 'jule@example.com', language: 'de',
  two_factor: true, totp: true, passkeys: 0, two_factor_recovery_left: 8, avatar: null, version: '0.1.0', whats_new_seen: '0.1.0',
  session_stage: 'full', second_factor_required: false, factor_state: 'active',
  profile: {
    palette: 'salbei', mode: 'light', layout: 'page', quick_start: true, journal: 'blog', timezone: 'Europe/Berlin', timezone_source: 'browser', ai: true,
    notify_login: true, reminder: { mode: 'never', time: '20:30', days: 2, skip_if_written: true, with_prompt: true },
  },
}
const auth = { status: 'signedIn' as string, me: me as Me | null, setMe: vi.fn(), refresh: vi.fn(async () => undefined), signOut: vi.fn(async () => undefined) }
vi.mock('../state/auth', () => ({ useAuth: () => auth, safeNext: (next: string | null) => next ?? '/' }))

type Reply = { status: number; body?: unknown }
type Handler = (body: Record<string, unknown>) => Reply
let calls: { call: string; body: Record<string, unknown> }[] = []
let answers: Record<string, Handler> = {}

/** A row of the server's answer (`linking.overview`), as an account with a password has it. */
const row = (change: Record<string, unknown>) => ({ managed: '', linked: false, only: false, confirm: 'password', confirm_label: '', ...change })
const ok = (body: unknown): Handler => () => ({ status: 200, body })
const refusal = (status: number, code: string, values: object = {}): Reply => ({ status, body: { detail: { code, message: '', ...values } } })

let root: Root
let box: HTMLDivElement

async function show(part: 'profile' | 'security', query = ''): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => root.render(<MemoryRouter initialEntries={[`/settings/${part}${query}`]}><AccountArea part={part} /></MemoryRouter>))
  await idle()
}

function hide(): void {
  act(() => root.unmount())
  document.body.innerHTML = ''
}

async function click(target: HTMLElement | null | undefined): Promise<void> {
  expect(target).toBeTruthy()
  await act(async () => target!.click())
  await idle()
}

async function type(input: HTMLInputElement | null | undefined, value: string): Promise<void> {
  expect(input).toBeTruthy()
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value')!.set!.call(input, value)
    input!.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await idle()
}

async function submit(form: HTMLFormElement | null | undefined): Promise<void> {
  expect(form).toBeTruthy()
  await act(async () => form!.requestSubmit())
  await idle()
}

const part = (name: string) => box.querySelector<HTMLElement>(`[data-testid="${name}"]`)
const list = () => part('my-providers')!
const dialog = () => document.querySelector<HTMLElement>('[role="dialog"]')
const names = () => [...list().querySelectorAll('button')].map((entry) => entry.getAttribute('aria-label'))
const press = (name: string) => click(list().querySelector<HTMLElement>(`button[aria-label="${name}"]`))
const labelled = (text: string, within: ParentNode) => [...within.querySelectorAll('button')].find((entry) => entry.textContent?.trim() === text)
const sent = (call: string) => calls.filter((entry) => entry.call === call).map((entry) => entry.body)
const times = (text: string) => box.textContent!.split(text).length - 1

beforeEach(async () => {
  await changeLanguage('de', false)
  scene.assigned.length = 0
  auth.me = me
  auth.setMe.mockClear()
  calls = []
  answers = { 'GET /api/auth/methods': ok({ password: true, providers: [], passkeys: false }), 'GET /api/auth/passkeys': ok([]), 'GET /api/auth/sessions': ok([]), 'GET /api/locales': ok([]), 'GET /api/oidc/me': ok([]) }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const call = `${init?.method ?? 'GET'} ${url}`
      const body = typeof init?.body === 'string' ? JSON.parse(init.body) : {}
      calls.push({ call, body })
      const reply = answers[call]?.(body) ?? { status: 200, body: {} }
      return new Response(reply.status === 204 ? null : JSON.stringify(reply.body), { status: reply.status, headers: { 'Content-Type': 'application/json' } })
    }),
  )
})

afterEach(() => {
  hide()
  vi.unstubAllGlobals()
})

describe('the providers of the own account', () => {
  it('link with the password: a wrong one is said in the dialog, the right one leads to the provider', async () => {
    answers['GET /api/oidc/me'] = ok([row({ slug: 'authentik', label: 'authentik', linked: true }), row({ slug: 'entra', label: 'Microsoft' })])
    answers['POST /api/oidc/entra/link'] = (body) => (body.password === 'secret words' ? { status: 200, body: { url: 'https://login.example.com/authorize' } } : refusal(401, 'wrong_password'))
    await show('security')
    expect(names()).toEqual(['Lösen: authentik', 'Verknüpfen: Microsoft'])
    await press('Verknüpfen: Microsoft')
    await type(dialog()!.querySelector<HTMLInputElement>('input[type="password"]'), 'not mine')
    await submit(dialog()!.querySelector('form'))
    expect(dialog()!.querySelector('[role="alert"]')?.textContent ?? dialog()!.textContent).toContain(i18n.t('account.error.wrong_password'))
    expect(scene.assigned).toEqual([])
    await type(dialog()!.querySelector<HTMLInputElement>('input[type="password"]'), 'secret words')
    await submit(dialog()!.querySelector('form'))
    expect(sent('POST /api/oidc/entra/link')).toEqual([{ password: 'not mine' }, { password: 'secret words' }])
    expect(scene.assigned).toEqual(['https://login.example.com/authorize'])
  })

  it('link without a password: none is asked, the dialog names the provider that confirms, the last way in stays', async () => {
    auth.me = { ...me, sign_in: 'oidc' }
    answers['GET /api/oidc/me'] = ok([
      row({ slug: 'authentik', label: 'authentik', linked: true, only: true, confirm: 'provider', confirm_label: 'authentik' }),
      row({ slug: 'entra', label: 'Microsoft', confirm: 'provider', confirm_label: 'authentik' }),
    ])
    answers['POST /api/oidc/entra/link'] = ok({ url: 'https://auth.example.com/authorize' })
    await show('security')
    expect(list().textContent).toContain(i18n.t('oidc.account.textProvider', { name: 'authentik' }))
    expect(list().textContent).toContain(i18n.t('oidc.account.only', { name: 'authentik' }))
    expect(names()).toEqual(['Verknüpfen: Microsoft'])
    await press('Verknüpfen: Microsoft')
    expect(dialog()!.textContent).toContain(i18n.t('oidc.account.confirmFirst', { name: 'authentik' }))
    expect(dialog()!.querySelector('input')).toBeNull()
    await submit(dialog()!.querySelector('form'))
    expect(sent('POST /api/oidc/entra/link')).toEqual([{ password: '' }])
    expect(scene.assigned).toEqual(['https://auth.example.com/authorize'])
  })

  it.each(['de', 'en', 'fr'])('say after the way back what came of it, once: linked by its name, or why not (%s)', async (language) => {
    await changeLanguage(language, false)
    answers['GET /api/oidc/me'] = ok([row({ slug: 'entra', label: 'Microsoft', linked: true })])
    await show('security', '?linked=entra')
    expect(times(i18n.t('oidc.account.linkedTo', { name: 'Microsoft' }))).toBe(1)
    hide()
    await show('security', '?error=oidc_confirm_mismatch')
    expect(i18n.t('oidc.error.oidc_confirm_mismatch')).not.toContain('oidc_')
    expect(times(i18n.t('oidc.error.oidc_confirm_mismatch'))).toBe(1)
  })

  it('unlink at once and say so', async () => {
    let linked = true
    answers['GET /api/oidc/me'] = () => ({ status: 200, body: [row({ slug: 'authentik', label: 'authentik', linked })] })
    answers['DELETE /api/oidc/authentik/link'] = () => {
      linked = false
      return { status: 204 }
    }
    await show('security')
    await press('Lösen: authentik')
    expect(list().textContent).toContain(i18n.t('oidc.account.unlinkedFrom', { name: 'authentik' }))
    expect(names()).toEqual(['Verknüpfen: authentik'])
  })
})

describe('the address a provider offers', () => {
  it.each([
    ['en', en.me.profile.emailTaken, 'now your account’s'],
    ['de', de.me.profile.emailTaken, 'gilt jetzt für dein Konto'],
    ['fr', fr.me.profile.emailTaken, 'désormais celle de votre compte'],
  ])('counts at once, or with a mail server after its link, and says which (%s)', async (language, counts, said) => {
    expect(counts).toContain(said)
    await changeLanguage(language, false)
    for (const signIn of ['password', 'oidc'] as const)
      for (const waiting of ['', 'jule@pocket.example.com']) {
        auth.me = { ...me, sign_in: signIn, provider_email: 'jule@pocket.example.com', provider_email_from: 'Pocket ID' }
        calls = []
        answers['POST /api/oidc/me/address'] = ok({ ...me, email: waiting ? me.email : 'jule@pocket.example.com', pending_email: waiting })
        await show('profile')
        await click(labelled(i18n.t('account.providerEmailTake'), part('mail-offer')!))
        if (signIn === 'password') {
          await type(field(i18n.t('account.currentPassword'), dialog()!), 'secret words')
          await submit(dialog()!.querySelector('form'))
        }
        expect(sent('POST /api/oidc/me/address')).toEqual([{ password: signIn === 'password' ? 'secret words' : '' }])
        const shown = [...box.querySelectorAll('[role="status"]')].map((notice) => notice.textContent)
        expect(shown).toContain(waiting ? i18n.t('account.emailConfirmSent', { email: waiting }) : counts)
        hide()
      }
    await show('profile')
  })
})

describe('an account without a password that has to sign in again first', () => {
  const again = () => part('sign-in-again')

  beforeEach(() => {
    auth.me = { ...me, sign_in: 'oidc', provider_email: 'jule@pocket.example.com', provider_email_from: 'Microsoft' }
    const refused = () => refusal(403, 'sign_in_again', { minutes: 5, providers: [{ slug: 'entra', label: 'Microsoft' }] })
    answers['PUT /api/me/profile'] = refused
    answers['POST /api/oidc/me/address'] = refused
  })

  it.each([['Benutzername', 'jule-neu'], ['E-Mail', 'neu@example.com']])('gets the button to its provider after a new %s, and comes back to this page', async (label, value) => {
    window.history.replaceState(null, '', '/settings/profile')
    await show('profile')
    expect(again()).toBeNull()
    await type(field(label, box), value)
    await submit(box.querySelector('form'))
    // The question first (konten 0.3.7), without a field: there is no password to type.
    expect(dialog()!.querySelector('input')).toBeNull()
    await submit(dialog()!.querySelector('form'))
    await click(labelled('Mit Microsoft anmelden', again()!))
    expect(scene.assigned).toEqual(['/api/oidc/entra/start?next=%2Fsettings%2Fprofile&fresh=1'])
  })

  it('gets it in the dialogs of Security too: new codes, the app switched off, a passkey', async () => {
    const refused = () => refusal(403, 'sign_in_again', { minutes: 5, providers: [{ slug: 'entra', label: 'Microsoft' }] })
    auth.me = { ...me, sign_in: 'oidc', passkeys_allowed: true, passkeys_can_add: true }
    vi.stubGlobal('PublicKeyCredential', class {})
    Object.defineProperty(navigator, 'credentials', { value: {}, configurable: true })
    answers['POST /api/auth/totp/recovery'] = refused
    answers['POST /api/auth/passkeys/begin'] = refused
    answers['POST /api/auth/totp/disable'] = refused
    // What an earlier way back left in the address does not come along.
    window.history.replaceState(null, '', '/settings/security?linked=entra')
    for (const [open, name] of [['recovery-codes-new', 'account.recoveryCodesNew'], ['totp-remove', 'account.totpRemove']]) {
      scene.assigned = []
      await show('security')
      await click(part(open))
      expect(again()).toBeNull()
      await click(labelled(i18n.t(name), dialog()!))
      expect(dialog()!.contains(again())).toBe(true)
      await click(labelled('Mit Microsoft anmelden', again()!))
      expect(scene.assigned).toEqual(['/api/oidc/entra/start?next=%2Fsettings%2Fsecurity&fresh=1'])
      hide()
    }
    await show('security')
    await click(labelled(i18n.t('account.passkeyAdd'), box))
    await click(labelled(i18n.t('account.passkeyAdd'), dialog()!))
    expect(dialog()!.contains(again())).toBe(true)
    delete (navigator as { credentials?: unknown }).credentials
  })

  it('gets it after taking the offered address too', async () => {
    await show('profile')
    await click(labelled(i18n.t('account.providerEmailTake'), part('mail-offer')!))
    expect(again()!.textContent).toBe('Mit Microsoft anmelden')
  })
})
