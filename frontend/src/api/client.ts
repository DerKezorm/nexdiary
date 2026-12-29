/**
 * The server's API. Every call names this browser tab in `X-Nexdiary-Client` (changes without it are refused, the
 * wall against requests from other sites). Errors come back as `ApiError` with the server's code; the page builds
 * its sentence from `errors.<code>` in the language files.
 */

import i18n from 'i18next'
import type { Field } from '../lib/feelings'

import type { SecurityCalls } from '../vendor/nexkonten/SecurityBoxes'
import type { AuthentikAddress, MyOidcProvider } from '../vendor/nexoidc/oidc'

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    public readonly values: Record<string, unknown> = {},
  ) {
    super(code)
  }
}

const CLIENT_KEY = 'nexdiary.client'
/** Sent on `window` when a request finds that the session is gone: the page goes back to the sign-in. */
export const SIGNED_OUT_EVENT = 'nexdiary:signed-out'

function randomId(): string {
  const bytes = new Uint8Array(12)
  crypto.getRandomValues(bytes)
  return 'tab-' + Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

let clientId: string | null = null

/** nexdiary's way to the server for the shared modules: its cookies and the name of its tab (changes are refused
 * without, `GuardMiddleware`). */
export function tabFetch(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers)
  headers.set('X-Nexdiary-Client', tabId())
  return fetch(path, { credentials: 'same-origin', ...init, headers })
}

/** One id per tab: sessionStorage survives a reload of the tab but is not shared with other tabs. */
export function tabId(): string {
  if (clientId) return clientId
  try {
    clientId = sessionStorage.getItem(CLIENT_KEY)
    if (!clientId) {
      clientId = randomId()
      sessionStorage.setItem(CLIENT_KEY, clientId)
    }
  } catch {
    clientId = randomId()
  }
  return clientId
}

type Options = {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  query?: Record<string, string | number | boolean | string[] | undefined>
  body?: unknown
  /** A file as the body (an upload), sent as it is. */
  raw?: Blob
  /** The answer is a file, not JSON. */
  blob?: boolean
  /** Headers of its own, next to the ones every request carries (the password of an upload). */
  headers?: Record<string, string>
  /** Sent even while the page closes (the last draft). */
  keepalive?: boolean
}

const BUSY_TRIES = 3
const BUSY_WAIT_MS = 1500

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const repeatable = (options.method ?? 'GET') === 'GET'
  for (let attempt = 1; ; attempt++) {
    try {
      return await once<T>(path, options)
    } catch (error) {
      if (!(error instanceof ApiError && error.code === 'busy' && repeatable && attempt < BUSY_TRIES)) throw error
      await new Promise((resolve) => setTimeout(resolve, BUSY_WAIT_MS))
    }
  }
}

async function once<T>(path: string, options: Options): Promise<T> {
  const url = new URL(path, window.location.origin)
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (Array.isArray(value)) for (const item of value) url.searchParams.append(key, item)
    else if (value !== undefined) url.searchParams.set(key, String(value))
  }
  // The language the page is shown in: what an account without a language of its own starts with (its values).
  const headers: Record<string, string> = { ...options.headers, Accept: 'application/json', 'X-Nexdiary-Client': tabId(), ...(i18n.language ? { 'X-Nexdiary-Language': i18n.language } : {}) }
  let body: BodyInit | undefined
  if (options.raw) body = options.raw
  else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }
  let response: Response
  try {
    response = await fetch(url.pathname + url.search, { method: options.method ?? 'GET', headers, body, ...(options.keepalive ? { keepalive: true } : {}) })
  } catch {
    throw new ApiError(0, 'network')
  }
  if (response.status === 204) return undefined as T
  if (options.blob && response.ok) return (await response.blob()) as T
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    if (detail && typeof detail === 'object' && typeof detail.code === 'string') {
      const { code, message: _message, ...values } = detail
      if (code === 'sign_in_required') window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
      throw new ApiError(response.status, code, values)
    }
    throw new ApiError(response.status, response.status === 401 ? 'sign_in_required' : 'internal_error')
  }
  return data as T
}

// ---- Types ----------------------------------------------------------------------------------------------------------

export type Layout = 'page' | 'columns' | 'chat'
export type JournalLook = 'blog' | 'timeline'

export type Profile = {
  /** The accent colour (every one exists light and dark). */
  palette: 'salbei' | 'terrakotta' | 'pflaume' | 'altrosa' | 'tinte'
  mode: 'system' | 'light' | 'dark'
  /** How "Today" is laid out. */
  layout: Layout
  /** A phone opens on the quick note. */
  quick_start: boolean
  /** How the journal shows the days: large cards, or a line per day grouped by month. */
  journal: JournalLook
  /** The time zone; what "today" means for the server. */
  timezone: string
  /** Reported by a browser, or chosen by the person (then no browser changes it). */
  timezone_source: 'browser' | 'manual'
  /** The AI for this person (Account, AI); off: no button to write a day up, and the server refuses. */
  ai: boolean
  /** A push and a mail when the account signs in from a new device. */
  notify_login?: boolean
  /** The mail "X shared a day with you" (teilen 0.1.3); on until switched off under My account › Notifications. */
  share_mail?: boolean
  /** The photos of the own Immich suggested on "Today" and where a cover is chosen; on unless switched off. */
  immich_suggest?: boolean
  /** Pages a week the person wants to write, 1 to 7 (7: every day). */
  goal?: number
  /** When and how to be reminded (changed with `pushApi.reminder`). */
  reminder?: Reminder
  /** Having yesterday written up in the morning on its own (changed with `aiApi.autowrite`). */
  autowrite?: Autowrite
  /** Taking part in the family question; off from the start. Leaving takes the own answers along. */
  family?: boolean
  /** Joined again on the day of leaving (server's zone): taking part from the next day on. */
  family_waits?: boolean
  /** The quiet hint on "Today" that others take part; false once put away. */
  family_hint?: boolean
}

/** Off from the start; `time` is the person's own clock, 04:00 to 11:59. */
export type Autowrite = { on: boolean; time: string; length: 'short' | 'long' }

export type ReminderMode = 'never' | 'daily' | 'pause'
export type Reminder = {
  mode: ReminderMode
  /** `HH:MM` on the person's own clock. */
  time: string
  /** After a pause: after so many days without an entry. */
  days: number
  /** Every day: not on a day with a note already. */
  skip_if_written: boolean
  /** The question of the day comes along. */
  with_prompt: boolean
  /** Also say so when the weekly goal is in danger (off from the start). */
  goal_risk?: boolean
}

export type Me = {
  id: number
  name: string
  display_name: string
  role: 'operator' | 'member'
  sign_in: 'password' | 'oidc'
  email: string
  language: string
  /** A second factor of any kind: a code from an app or a passkey. */
  two_factor: boolean
  /** A code from an app. */
  totp: boolean
  /** How many passkeys. */
  passkeys: number
  two_factor_recovery_left: number
  avatar: string | null
  version: string
  whats_new_seen: string
  profile: Profile
  mail?: boolean
  /** Whether this session may only set up the second factor, or (until set up) reaches only its own account page. */
  second_factor_setup_required?: boolean
  /** `setup`: right after the password, only the setup; `codes`: the recovery codes to confirm; `full`. */
  session_stage?: SessionStage
  /** The operator asks this account for a second factor: the last one cannot be turned off. */
  second_factor_required?: boolean
  /** What the operator allows this account (on from the start): the AI, a connection to Immich. */
  ai_allowed?: boolean
  immich_allowed?: boolean
  /** The account has a password of its own (else it signs in through a provider only). */
  has_password?: boolean
  /** The address counts (signing in, a forgotten password); proven by a link; where it came from. */
  email_confirmed?: boolean
  email_proven?: boolean
  /** konten 1.1.0 (E23): an address entered since the update, not proven by a link yet, with a mail server there. */
  email_needs_proof?: boolean
  email_source?: string
  /** A new address waiting for its link; the username before the last change. */
  pending_email?: string
  former_name?: string
  /** The address a sign-in provider knows the account by, offered on the profile, and whose it is. */
  provider_email?: string
  provider_email_from?: string
  /** The module's state of the second factor (`factor.state`): none, active, required, passkey. */
  factor_state?: 'none' | 'active' | 'required' | 'passkey'
  /** NEXDIARY_SECOND_FACTOR_OFF holds: no second factor is asked of anybody. */
  second_factor_off?: boolean
  /** A password set through a link: the page lists what still has access, until put away. */
  new_password_origin?: string
  /** The password was set through the operator's (or the server's) link: the page says so until put away. */
  password_reset_notice?: boolean
  password_changed_at?: string | null
  created_at?: string
  last_seen_at?: string | null
  /** A link for a new address can go out (a mail server and the public address); without, an address counts at once. */
  mail_links?: boolean
  /** The operator allows passkeys (on from the start). */
  passkeys_allowed?: boolean
  /** konten 1.1.0 (E49): the server can add a passkey here (a public https address, or the page on localhost). */
  passkeys_can_add?: boolean
  min_password?: number
  /** Signed in at a provider within the last minutes: an account without a password may confirm with that. */
  fresh_sign_in?: boolean
}

export type SessionStage = 'full' | 'setup' | 'codes'
/** The first step went through and the account has a second factor: which kinds it may give. `code: false`: the
 * passkey is the only second step and no recovery code is left (no code to ask; with codes left the field takes one). */
export type SecondFactorWaiting = { second_factor: true; totp: boolean; passkey: boolean; code?: false }

export type SetupState = { needs_setup: boolean; code_required: boolean; signed_in: boolean; version: string; min_password: number }
/** A button of the sign-in page: an active provider (the shared sign-in module, vendor/nexoidc). */
export type ProviderButton = { slug: string; label: string }
export type Methods = { password: boolean; providers: ProviderButton[]; passkeys?: boolean; forgot?: boolean }
/** A row of the box "Sign-in providers" of the own account (the shared sign-in module, `linking.overview`). */
export type MyProvider = MyOidcProvider
/** A provider an account is linked to, as a mark in the operator's account list. */
export type LinkedProvider = { id: number; slug: string; label: string }
/** An entry of the provider list as the operator sees it: never the secret, only whether one is stored. */
export type OidcProvider = {
  id: number
  slug: string
  label: string
  issuer: string
  client_id: string
  has_secret: boolean
  scopes: string
  enabled: boolean
  auto_create: boolean
  trusts_second_factor: boolean
  /** "" by hand, "authentik" through the button. */
  managed: string
  position: number
  redirect_uri: string
  links: number
  editable: boolean
}
/** The provider form. `slug` counts only when adding; an empty `client_secret` keeps the stored one. */
export type OidcProviderForm = {
  label: string
  slug?: string
  issuer: string
  client_id: string
  client_secret: string
  scopes: string
  enabled: boolean
  auto_create: boolean
  trusts_second_factor: boolean
}
export type OidcImpact = { issuer_change: number; count: number; only: number; only_names: string[] }
export type AuthentikStep = { key: string; ok: boolean; detail: string; reason?: string; status?: number }
export type AuthentikResult = {
  ok: boolean
  steps: AuthentikStep[]
  client_id: string
  issuer: string
  provider_id: number | null
  links_dropped: number
  /** With a step stopped on `issuer_change`: how many accounts would have to link again. */
  count?: number
  /** The public address this run stored (the one the operator confirmed), '' when nexdiary had one. */
  public_url?: string
  /** With a step stopped on `public_url_needed`: what the card shows about the address. */
  address?: AuthentikAddress | null
}
/** What saving the public address would leave behind (409 `public_url_change`, module `public_url_change`). */
export type AddressQuestion = { count: number; hand: number; address: string }
/** A browser in "Signed-in devices": the module's fields (`uid`, `label`, `current`) and those of 0.12.0 beside. */
export type SignedSession = {
  uid: string
  id: string
  kind?: string
  label: string
  device: string
  address?: string
  network: string
  phone: boolean
  remember: boolean
  created_at: string
  last_seen_at: string | null
  current: boolean
  here: boolean
}
export type Passkey = { uid: string; id: string; name: string; created_at: string; last_used_at: string | null; credential: string }
/** What still has access after a password set through a link: devices, API tokens, passkeys. */
export type AccessEntry = { id: string; kind: string; label: string; last_used_at: string | null }
/** An authenticator that waits for its first code: the seed to scan or type. */
export type Enrolment = { secret: string; uri: string; qr_svg: string; expires_at?: string | null }
export type Readiness = { points: { key: string; state: 'ok' | 'warn' | 'bad'; values: Record<string, unknown> }[]; open: number }

// ---- Calls ----------------------------------------------------------------------------------------------------------

export const authApi = {
  setupState: () => api<SetupState>('/api/setup'),
  setup: (body: { display_name: string; name: string; email: string; password: string; password_confirm: string; code: string; language: string; update_check?: boolean }) =>
    api<Me>('/api/setup', { method: 'POST', body }),
  methods: () => api<Methods>('/api/auth/methods'),
  login: (name: string, password: string, remember = true) => api<Me | SecondFactorWaiting>('/api/auth/login', { method: 'POST', body: { name, password, remember } }),
  code: (code: string, remember?: boolean) => api<Me>('/api/auth/login/totp', { method: 'POST', body: { code, remember } }),
  /** The recovery codes are kept: the session that set up the second factor becomes a full one. */
  setupDone: () => api<Me>('/api/auth/setup/done', { method: 'POST' }),
  /** New recovery codes while they are being confirmed (a reload lost the ones shown). */
  setupCodes: () => api<{ recovery_codes: string[] }>('/api/auth/setup/codes', { method: 'POST' }),
  sessions: () => api<SignedSession[]>('/api/auth/sessions'),
  endSession: (id: string) => api<void>(`/api/auth/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  logoutOthers: () => api<void>('/api/auth/logout-all', { method: 'POST' }),
  cancelCode: () => api<void>('/api/auth/login/totp/cancel', { method: 'POST' }),
  logout: () => api<void>('/api/auth/logout', { method: 'POST' }),
  me: () => api<Me>('/api/auth/me'),
  language: (language: string) => api<Me>('/api/me/language', { method: 'PUT', body: { language } }),
  preferences: (change: Partial<Profile>) => api<Profile>('/api/me/preferences', { method: 'PUT', body: change }),
  /** Light, dark or as the system, for the account on every device (the shared account module 1.1.0). */
  theme: (theme: 'light' | 'dark' | 'system') => api<{ theme: string }>('/api/me/theme', { method: 'PUT', body: { theme } }),
  /** A link that proves the own address (konten 1.1.0, "Adresse noch nicht bestätigt"). */
  proveEmail: () => api<Me>('/api/me/email/prove', { method: 'POST' }),
  /** Display name, username and address with one "Save"; a new username or address with the own password. */
  profile: (change: { display_name?: string; name?: string; email?: string; password?: string }) =>
    api<Me>('/api/me/profile', { method: 'PUT', body: change }),
  /** The link for the waiting address once more, or the waiting address withdrawn. */
  resendEmail: () => api<Me>('/api/me/email/resend', { method: 'POST' }),
  withdrawEmail: () => api<Me>('/api/me/email/pending', { method: 'DELETE' }),
  newSignInMail: (on: boolean) => api<Me>('/api/me/new-sign-in-mail', { method: 'PUT', body: { on } }),
  avatar: (picture: Blob) => api<Me>('/api/auth/avatar', { method: 'PUT', raw: picture }),
  removeAvatar: () => api<Me>('/api/auth/avatar', { method: 'DELETE' }),
  access: () => api<{ origin: string; access: AccessEntry[] }>('/api/auth/access'),
  disconnectAll: () => api<{ disconnected: number }>('/api/auth/access/disconnect', { method: 'POST' }),
  accessSeen: () => api<Me>('/api/auth/access/seen', { method: 'POST' }),
  resetNoticeSeen: () => api<Me>('/api/me/password-reset-notice/seen', { method: 'POST' }),
  password: (current: string, next: string, confirm: string) =>
    api<void>('/api/auth/password', { method: 'PUT', body: { current, new: next, password_confirm: confirm } }),
  /** An authenticator: begin (the seed), the one that waits for its first code (or null), confirm, off, new codes. */
  totpBegin: () => api<Enrolment>('/api/auth/totp/begin', { method: 'POST' }),
  totpWaiting: () => api<Enrolment | null>('/api/auth/totp/setup'),
  totpConfirm: (code: string, password = '') =>
    api<{ recovery_codes: string[] | null; account: Me }>('/api/auth/totp/confirm', { method: 'POST', body: { code, password } }),
  totpDisable: (password: string) => api<Me>('/api/auth/totp/disable', { method: 'POST', body: { password } }),
  recoveryCodes: (password: string) => api<{ recovery_codes: string[]; account: Me }>('/api/auth/totp/recovery', { method: 'POST', body: { password } }),
  /** Takes the address a provider knows the account by, or stops the page from offering it. */
  takeProviderEmail: (password = '') => api<Me>('/api/oidc/me/address', { method: 'POST', body: { password } }),
  declineProviderEmail: () => api<void>('/api/oidc/me/address', { method: 'DELETE' }),
  /** "Forgot your password?": a link to the address on record, if there is one; the answer is the same either way. */
  forgot: (name: string) => api<{ ok: true }>('/api/auth/forgot', { method: 'POST', body: { name } }),
  /** A link for a new password: whether it holds, and setting the password with it. */
  resetState: (token: string) => api<{ name: string; display_name: string; min_password: number }>(`/api/reset/${encodeURIComponent(token)}`),
  reset: (token: string, password: string, confirm: string) =>
    api<void>(`/api/reset/${encodeURIComponent(token)}`, { method: 'POST', body: { password, password_confirm: confirm } }),
  /** A link for a new address: which address it confirms, and confirming it. */
  emailLink: (token: string) => api<{ email: string }>(`/api/email/${encodeURIComponent(token)}`),
  confirmEmail: (token: string) => api<{ email: string; confirmed: boolean }>(`/api/email/${encodeURIComponent(token)}`, { method: 'POST' }),
  myProviders: () => api<MyProvider[]>('/api/oidc/me'),
  linkStart: (slug: string, password: string) =>
    api<{ url: string }>(`/api/oidc/${encodeURIComponent(slug)}/link`, { method: 'POST', body: { password } }),
  unlink: (slug: string) => api<void>(`/api/oidc/${encodeURIComponent(slug)}/link`, { method: 'DELETE' }),
}

/** The operator's sign-in providers (Settings, Server, Sign-in) and the authentik button. */
export const oidcAdminApi = {
  providers: () => api<OidcProvider[]>('/api/oidc/admin/providers'),
  addProvider: (form: OidcProviderForm) => api<OidcProvider>('/api/oidc/admin/providers', { method: 'POST', body: form }),
  saveProvider: (id: number, form: OidcProviderForm) =>
    api<OidcProvider & { dropped: number }>(`/api/oidc/admin/providers/${id}`, { method: 'PUT', body: form }),
  removeProvider: (id: number) => api<OidcImpact>(`/api/oidc/admin/providers/${id}`, { method: 'DELETE' }),
  providerImpact: (id: number, issuer = '') =>
    api<OidcImpact>(`/api/oidc/admin/providers/${id}/impact${issuer ? `?issuer=${encodeURIComponent(issuer)}` : ''}`),
  orderProviders: (ids: number[]) => api<ProviderButton[]>('/api/oidc/admin/providers/order', { method: 'PUT', body: { ids } }),
  authentik: (url: string, token: string, confirm_issuer_change = false, public_url = '') =>
    api<AuthentikResult>('/api/oidc/authentik/setup', { method: 'POST', body: { url, token, confirm_issuer_change, public_url } }),
  /** What the authentik card shows about the public address. */
  authentikAddress: () => api<AuthentikAddress>('/api/oidc/authentik/address'),
  /** "Use it only": saves the address; 409 `public_url_change` asks first (send again with `confirm`). */
  authentikSaveAddress: (public_url: string, confirm = false) =>
    api<AuthentikAddress>('/api/oidc/authentik/address', { method: 'POST', body: { public_url, confirm } }),
  /** Takes an account's link to a provider, with the operator's own password. */
  unlinkAccount: (accountId: number, providerId: number, current_password: string) =>
    api<void>(`/api/oidc/admin/accounts/${accountId}/links/${providerId}`, { method: 'DELETE', body: { current_password } }),
}

export const passkeyApi = {
  list: () => api<Passkey[]>('/api/auth/passkeys'),
  /** The password (or a fresh sign-in at the provider) first; the options come as JSON text. */
  begin: (password = '') => api<{ options: string; token: string }>('/api/auth/passkeys/begin', { method: 'POST', body: { password } }),
  /** The password once more: the server needs it only where the addition was not confirmed at its beginning. */
  add: (token: string, credential: unknown, name: string, password = '') =>
    api<{ passkey: Passkey; recovery_codes: string[] | null; account: Me }>('/api/auth/passkeys', { method: 'POST', body: { token, credential, name, password } }),
  remove: (id: string, password: string) => api<Me>(`/api/auth/passkeys/${encodeURIComponent(id)}/remove`, { method: 'POST', body: { password } }),
  signInBegin: () => api<{ options: string }>('/api/auth/passkey/begin', { method: 'POST' }),
  signIn: (credential: unknown, remember: boolean) => api<Me>('/api/auth/passkey', { method: 'POST', body: { credential, remember } }),
  confirmBegin: () => api<{ options: string }>('/api/auth/passkeys/confirm/begin', { method: 'POST' }),
}

export type ApiToken = {
  id: number
  name: string
  level: 'read'
  prefix: string
  created_at: string
  last_used_at: string | null
  expires_at: string | null
  blocked: boolean
}
/** What the operator sees of a token: whose it is and its first characters, never what its owner called it. */
export type AnyApiToken = Omit<ApiToken, 'name'> & { account: string }

/** API tokens for programs (`/api/v1`); reading only. */
export const apiTokensApi = {
  /** `second_factor_pending`: the operator requires a second factor this account has not set up (it came in through a
   * provider that checks it): its tokens are made, but work only once it has one. */
  list: () => api<{ allowed: boolean; tokens: ApiToken[]; second_factor_pending?: boolean }>('/api/api-tokens'),
  make: (name: string, days: number | null) =>
    api<{ token: ApiToken; secret: string; second_factor_pending?: boolean }>('/api/api-tokens', { method: 'POST', body: { name, days } }),
  remove: (id: number) => api<void>(`/api/api-tokens/${id}`, { method: 'DELETE' }),
  every: () => api<AnyApiToken[]>('/api/admin/api-tokens'),
  block: (id: number) => api<AnyApiToken>(`/api/admin/api-tokens/${id}/block`, { method: 'POST' }),
}

/** An invitation's form (`GET /api/invite/{token}`): the fields of a new account as the shared module fills them. */
export type InviteForm = { min_password: number; signed_in_as: string | null; display_name: string; name: string; email: string }

/** An invitation not used yet, as the operator's list shows it; an expired one stays until withdrawn. */
export type Invite = { id: number; email: string; display_name: string; by: string | null; created_at: string; expires_at: string; expired: boolean }

export const invitesApi = {
  form: (token: string) => api<InviteForm>(`/api/invite/${encodeURIComponent(token)}`),
  accept: (token: string, body: { display_name: string; name: string; email: string; password: string; password_confirm: string }) =>
    api<Me>(`/api/invite/${encodeURIComponent(token)}`, { method: 'POST', body }),
  list: () => api<Invite[]>('/api/invites'),
  make: (body: { days: number; email: string; display_name: string; send: boolean }) =>
    api<Invite & { link: string; sent: boolean }>('/api/invites', { method: 'POST', body }),
  withdraw: (id: number) => api<void>(`/api/invites/${id}`, { method: 'DELETE' }),
}

/** One account of the operator's list (`GET /api/accounts`): the own view without the private parts, and what the
 * list needs (its state, its providers, a doubled address, whether it is the operator's own). */
export type AccountRow = Omit<Me, 'profile'> & {
  locked: boolean
  blocked: boolean
  blocked_at: string | null
  /** konten 1.1.0: deleted (kept 30 days), the day it goes for good, the storage limit (bytes, null: none) and use. */
  deleted_at?: string | null
  purge_at?: string | null
  storage_limit?: number | null
  storage_used?: number
  has_password: boolean
  providers?: LinkedProvider[]
  email_duplicate?: boolean
  self?: boolean
  ai_allowed: boolean
  immich_allowed: boolean
}

/** What a reset of the second factor would take away (the shared module's `factor.reset_overview`). */
export type FactorResetOverview = {
  authenticator: boolean
  recovery_codes: number
  passkeys: { uid: string; name: string; created_at: string; last_used_at: string | null }[]
  devices: number
  parts: string[]
}

export const accountsApi = {
  list: () => api<AccountRow[]>('/api/accounts'),
  /** What deleting takes: how many diary pages and photos, never what is in them. */
  removeCounts: (id: number) => api<{ pages: number; photos: number }>(`/api/accounts/${id}/remove-counts`),
  remove: (id: number, current_password: string) => api<void>(`/api/accounts/${id}`, { method: 'DELETE', body: { current_password } }),
  /** konten 1.1.0: bring a deleted account back within its 30 days. */
  restore: (id: number, current_password: string) => api<Me>(`/api/accounts/${id}/restore`, { method: 'POST', body: { current_password } }),
  /** konten 1.1.0: what an account may keep, in bytes (null: no limit), with the operator's password. */
  storageLimit: (id: number, limit: number | null, current_password: string) =>
    api<{ storage_limit: number | null; storage_used: number }>(`/api/accounts/${id}/storage-limit`, { method: 'PUT', body: { limit, current_password } }),
  block: (id: number, current_password: string) => api<void>(`/api/accounts/${id}/block`, { method: 'POST', body: { current_password } }),
  unblock: (id: number, current_password: string) => api<void>(`/api/accounts/${id}/unblock`, { method: 'POST', body: { current_password } }),
  role: (id: number, role: 'operator' | 'member', current_password: string) => api<Me>(`/api/accounts/${id}/role`, { method: 'PUT', body: { role, current_password } }),
  rename: (id: number, name: string, current_password: string) => api<Me>(`/api/accounts/${id}/name`, { method: 'PUT', body: { name, current_password } }),
  displayName: (id: number, display_name: string, current_password: string) =>
    api<Me>(`/api/accounts/${id}/display-name`, { method: 'PUT', body: { display_name, current_password } }),
  removeEmail: (id: number, current_password: string) => api<Me>(`/api/accounts/${id}/email`, { method: 'DELETE', body: { current_password } }),
  /** "AI allowed", "Immich allowed": saved at once, no question. */
  permissions: (id: number, change: { ai_allowed?: boolean; immich_allowed?: boolean }) =>
    api<{ ai_allowed: boolean; immich_allowed: boolean }>(`/api/accounts/${id}/permissions`, { method: 'PUT', body: change }),
  signOut: (id: number) => api<void>(`/api/accounts/${id}/sign-out`, { method: 'POST' }),
  resetOverview: (id: number) => api<FactorResetOverview>(`/api/accounts/${id}/totp/reset`),
  resetSecondFactor: (id: number, current_password: string, disconnect_devices: boolean, remove_passkeys: boolean) =>
    api<Me>(`/api/accounts/${id}/totp/reset`, { method: 'POST', body: { current_password, disconnect_devices, remove_passkeys } }),
  /** A link with which the person sets a new password; by mail where it can go, else shown once. */
  resetLink: (id: number, days: number, send: boolean, current_password: string) =>
    api<{ sent: boolean; email?: string; link?: string; expires_at: string; days: number }>(`/api/accounts/${id}/reset-link`, {
      method: 'POST',
      body: { days, send, current_password },
    }),
}

/** The password for an upload rides in a header, as base64 of its UTF-8: a header carries no umlauts. */
export function passwordHeader(password: string): string {
  let bytes = ''
  for (const byte of new TextEncoder().encode(password)) bytes += String.fromCharCode(byte)
  return btoa(bytes)
}

export function avatarUrl(person: { id: number; avatar: string | null }): string | null {
  return person.avatar ? `/api/avatars/${person.id}?v=${encodeURIComponent(person.avatar)}` : null
}

// ---- The diary ------------------------------------------------------------------------------------------------------

export type Note = {
  id: string
  date: string
  text: string
  /** The sealed text did not open (damaged in the database); the note can only be deleted. */
  unreadable: boolean
  prompt: string | null
  photo_id: string | null
  /** A word of the feelings list (`lib/feelings.json`); null: none named. */
  feeling?: string | null
  created_at: string
  updated_at: string | null
}

export type ValueDef = { id: string; name: string; low: string; high: string; hint: string; active: boolean; position: number; unreadable?: boolean }

export type DayPage = {
  date: string
  title: string
  text: string
  tags: string[]
  values: Record<string, number>
  /** The feeling named for the whole day; null: none. */
  feeling?: string | null
  /** Always one: `illu:<motif>.<time>.<season>` or `photo:<id>`; the suggestion while none was chosen. */
  cover: string
  cover_chosen: boolean
  /** The part of a photo cover that shows (`lib/textPhoto.ts`); null: the middle. */
  cover_crop?: CoverCropValue | null
  written_by: 'ai' | 'self' | null
  words: number
  /** Counts every change; a save names the one it started from (`base_revision`). */
  revision: number
  /** Locked for good: nothing of the day changes any more. */
  locked?: boolean
  locked_at?: string | null
  created_at: string
  updated_at: string
}

/** `on_note`: taken for a note; it goes with the notes, never with the photos of the day. */
/** Where a cover photo holds on to the frame (thousandths of the photo) and how far it zooms (percent). */
export type CoverCropValue = { x: number; y: number; zoom: number }

export type Photo = { id: string; date: string; source: 'upload' | 'immich'; width: number; height: number; created_at: string; on_note: boolean; for_text?: boolean }

/** Between 0:00 and 3:59 (`active`): the two days a note may belong to, and what the person answered (null: not yet). */
export type Night = { active: false } | { active: true; today: string; yesterday: string; choice: 'yesterday' | 'today' | null }
/** Days with notes and no page in the last sixty days, newest first. */
export type CatchUp = { count: number; auto?: number; days: { date: string; notes: number; start: string; auto?: boolean }[] }

/** The streak as the server works it out: counted in days at goal 7, else in weeks that reached the goal. `week` is
 * this week's pages against the goal, `rescues` the days or weeks (Mondays) a shield saved, newest first. */
export type StreakView = {
  unit: 'days' | 'weeks'
  goal: number
  current: number
  longest: number
  longest_end: string | null
  today_done: boolean
  shields: number
  week: { count: number; goal: number }
  rescues: string[]
}

/** `question`: the question of the day (writing prompts), null when the person switched questions off. `date` is
 * the day being kept: today, or after midnight the day the person said their notes belong to. */
export type TodayData = {
  date: string
  notes: Note[]
  day: DayPage | null
  values: ValueDef[]
  streak: number
  /** The streak with its unit, the goal, this week's count and the shields in hand. */
  series?: StreakView
  photos: Photo[]
  /** The attachments of the day, oldest first. */
  attachments?: Attachment[]
  question?: Question | null
  night?: Night
  catch_up?: CatchUp
  /** Something begun on the day and not saved (a draft): with it, as with notes or a page, there is no "Nur kurz". */
  has_draft?: boolean
  /** The family question of today for whoever joined, else null. */
  family?: FamilyCard | null
  /** Others take part in the family question and this person has not joined nor put the hint away. */
  family_hint?: boolean
}

/** Somebody who joined the family question, and whether they answered today. */
export type FamilyPerson = Person & { me: boolean; answered: boolean }
/** The family question of today: who joined, who answered; the others' answers only once the own one is given
 * (`answers` is null until then). */
export type FamilyCard = {
  date: string
  question: Question
  people: FamilyPerson[]
  mine: { text: string; unreadable?: boolean; at: string } | null
  answers: { from: number; text: string; at: string }[] | null
}

export const familyApi = {
  card: () => api<FamilyCard>('/api/family'),
  /** The own answer for today, final once given (`family_answered` for a second one); it becomes a note too
   * (`noteId`: the same words with the same id again are the same press, one answer and one note). */
  answer: (date: string, text: string, noteId: string) => api<FamilyCard>('/api/family/answer', { method: 'PUT', body: { date, text, note_id: noteId } }),
  /** The question of a date with the answers, for the reading page of that day; null for a person who did not answer
   * then (nothing is said of the others). */
  ofDate: (date: string) => api<FamilyCard | null>(`/api/family/day/${encodeURIComponent(date)}`),
}

export type DayChange = {
  title?: string
  text?: string
  tags?: string[]
  values?: Record<string, number | null>
  written_by?: 'ai' | 'self' | null
  cover?: string | null
  /** Only with a photo cover; a new cover without it has none. */
  cover_crop?: CoverCropValue | null
  /** The revision the writing started from (-1: there was no page): a newer page is not overwritten unseen. */
  base_revision?: number
}

/** `written_by` "ai" while the writing began as a suggestion of the AI, and `ai_length` the length asked for. */
export type Draft = {
  title: string
  text: string
  tags: string[]
  cover: string | null
  cover_crop?: CoverCropValue | null
  written_by?: 'ai' | 'self' | null
  ai_length?: AiLength | null
  base_revision: number
  updated_at: string
  /** Made by the morning writing and not touched since: it waits for the person and is no page yet. */
  auto?: boolean
}
export type DraftIn = Omit<Draft, 'updated_at' | 'auto'>

export const diaryApi = {
  today: () => api<TodayData>('/api/today'),
  notes: (date: string) => api<Note[]>('/api/notes', { query: { date } }),
  addNote: (id: string, text: string, date?: string, photoId?: string | null, prompt?: Question | null, feeling?: string | null) =>
    api<Note>('/api/notes', {
      method: 'POST',
      body: {
        id,
        text,
        ...(date ? { date } : {}),
        ...(photoId ? { photo_id: photoId } : {}),
        ...(prompt ? { prompt: prompt.text, ...(prompt.id ? { prompt_id: prompt.id } : {}) } : {}),
        ...(feeling ? { feeling } : {}),
      },
    }),
  /** Names the feeling of a note, or takes it back (null). */
  setNoteFeeling: (id: string, feeling: string | null) => api<Note>(`/api/notes/${encodeURIComponent(id)}/feeling`, { method: 'PUT', body: { feeling } }),
  /** Names the feeling of the whole day, or takes it back (null). */
  setDayFeeling: (date: string, feeling: string | null) => api<DayPage>(`/api/days/${encodeURIComponent(date)}/feeling`, { method: 'PUT', body: { feeling } }),
  changeNote: (id: string, text: string) => api<Note>(`/api/notes/${encodeURIComponent(id)}`, { method: 'PUT', body: { text } }),
  /** To the day before or the day after its own, or to any day up to today; the photo of the note goes along. */
  moveNote: (id: string, to: { direction: 'previous' | 'next' } | { date: string }) => api<Note>(`/api/notes/${encodeURIComponent(id)}/move`, { method: 'POST', body: to }),
  /** Which day the notes written after midnight belong to, for the rest of the night and on every device. */
  night: (choice: 'yesterday' | 'today') => api<Night>('/api/night', { method: 'PUT', body: { choice } }),
  catchUp: () => api<CatchUp>('/api/catch-up'),
  /** Locks a written day for good. There is no call that undoes it. */
  lock: (date: string) => api<DayPage>(`/api/days/${encodeURIComponent(date)}/lock`, { method: 'POST' }),
  deleteNote: (id: string) => api<void>(`/api/notes/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** These notes of one day in one go; its page, its photos and everything else of it stay. */
  deleteNotes: (date: string, ids: string[]) => api<{ deleted: string[] }>('/api/notes/delete', { method: 'POST', body: { date, ids } }),
  day: (date: string) => api<DayPage>(`/api/days/${encodeURIComponent(date)}`),
  changeDay: (date: string, change: DayChange) => api<DayPage>(`/api/days/${encodeURIComponent(date)}`, { method: 'PUT', body: change }),
  /** Deletes the page of a day: its shares and its draft go with it, the notes and the photos of the day stay. */
  deleteDay: (date: string) => api<void>(`/api/days/${encodeURIComponent(date)}`, { method: 'DELETE' }),
  /** "Heute nur kurz": the page of today out of one sentence and the first value; only while there is no page. */
  short: (date: string, entry: { text: string; title: string; rating?: number; cover: string }) =>
    api<DayPage>(`/api/days/${encodeURIComponent(date)}/short`, { method: 'POST', body: entry }),
  rate: (date: string, values: Record<string, number | null>) => api<DayPage>(`/api/days/${encodeURIComponent(date)}/values`, { method: 'PUT', body: { values } }),
  values: () => api<ValueDef[]>('/api/values'),
  addValue: (value: { name: string; low: string; high: string; hint?: string }) => api<ValueDef>('/api/values', { method: 'POST', body: value }),
  changeValue: (id: string, change: Partial<Pick<ValueDef, 'name' | 'low' | 'high' | 'hint' | 'active'>>) =>
    api<ValueDef>(`/api/values/${encodeURIComponent(id)}`, { method: 'PUT', body: change }),
  orderValues: (ids: string[]) => api<ValueDef[]>('/api/values/order', { method: 'PUT', body: { ids } }),
  deleteValue: (id: string) => api<void>(`/api/values/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** The draft of a day; null when there is none. */
  draft: (date: string) => api<Draft | null>(`/api/days/${encodeURIComponent(date)}/draft`),
  saveDraft: (date: string, draft: DraftIn, keepalive = false) => api<Draft>(`/api/days/${encodeURIComponent(date)}/draft`, { method: 'PUT', body: draft, keepalive }),
  deleteDraft: (date: string) => api<void>(`/api/days/${encodeURIComponent(date)}/draft`, { method: 'DELETE' }),
}

// ---- The AI and the writing prompts ---------------------------------------------------------------------------------

export type AiProvider = 'none' | 'local' | 'openai' | 'messages'
export type AiLength = 'short' | 'long'
/** What a person may know about the AI: whether there is one for them (`available`), of which kind, the host the notes
 * go to for a service on the internet (`to`), and the own switch (`mine`). */
export type AiState = { provider: AiProvider; to: string; model: string; mine: boolean; allowed?: boolean; available: boolean; auto_allowed?: boolean; followups?: number }
export type AiSettings = { provider: AiProvider; url: string; model: string; key_set: boolean; auto_allowed?: boolean; followups?: number }
export type AiModel = { id: string; name: string }
/** A question of the AI about a note of the day (`note_id`, written at `at`). */
export type Followup = { question: string; note_id: string; at: string }

export const aiApi = {
  state: () => api<AiState>('/api/ai'),
  /** Only on a press of the button: the own notes of the day go to the operator's service. */
  formulate: (date: string, length: AiLength, template?: string) =>
    api<{ title: string; text: string; length: AiLength }>('/api/ai/formulate', { method: 'POST', body: { date, length, ...(template ? { template } : {}) } }),
  /** "Erst fragen lassen": up to two questions about what the notes of the day leave open (sent like `formulate`). */
  followups: (date: string) => api<{ questions: Followup[] }>('/api/ai/followups', { method: 'POST', body: { date } }),
  settings: () => api<AiSettings>('/api/settings/ai'),
  save: (change: Partial<Omit<AiSettings, 'key_set'>> & { key?: string }) => api<AiSettings>('/api/settings/ai', { method: 'PUT', body: change }),
  /** Having yesterday written up in the morning on its own; switching it on needs `confirmed` (the person was told
   * where the notes go). */
  autowrite: (change: Partial<Autowrite> & { confirmed?: boolean }) => api<Autowrite>('/api/me/autowrite', { method: 'PUT', body: change }),
  models: (typed: { provider?: AiProvider; url?: string; key?: string }) => api<AiModel[]>('/api/settings/ai/models', { method: 'POST', body: typed }),
  probe: () => api<{ seconds: number }>('/api/settings/ai/probe', { method: 'POST' }),
}

/** A writing prompt: its stable id (`schoen.0`, `own.<hex>`) and its words in the person's language. */
export type Question = { id: string; text: string }
export type PromptSet = { id: string; name: string; questions: string[]; on: boolean }
export type PromptChoice = { on: boolean; sets: PromptSet[]; own: Question[] }

/** Every change is a single one, made on what stands: two tabs never overwrite each other's choice. */
export const promptsApi = {
  choice: () => api<PromptChoice>('/api/prompts'),
  switch: (on: boolean) => api<PromptChoice>('/api/prompts', { method: 'PUT', body: { on } }),
  switchSet: (id: string, on: boolean) => api<PromptChoice>(`/api/prompts/sets/${encodeURIComponent(id)}`, { method: 'PUT', body: { on } }),
  addOwn: (text: string) => api<PromptChoice>('/api/prompts/own', { method: 'POST', body: { text } }),
  removeOwn: (id: string) => api<PromptChoice>(`/api/prompts/own/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  another: () => api<{ question: Question | null }>('/api/prompts/another', { method: 'POST' }),
  pool: (date: string) => api<{ questions: (Question & { answered: boolean })[] }>('/api/prompts/pool', { query: { date } }),
}

/** A section of a template: a heading of the page, and what it is about as a hint (may be empty). */
export type TemplateSection = { heading: string; question: string }
export type Template = { id: string; name: string; sections: TemplateSection[] }
/** A template as it is sent: a new one has no id yet. */
export type TemplateIn = { id?: string; name: string; sections: TemplateSection[] }
/** All templates of the person, the default one, and the revision they were read at (-1: nothing saved yet). */
export type TemplateSet = { templates: Template[]; default: string | null; revision: number }
/** What `formulate` takes as `template` when the person wants none. */
export const NO_TEMPLATE = 'none'

/** The whole list is replaced at once, onto the revision that was read: a list changed elsewhere meanwhile is refused
 * (`templates_changed`) and read again. */
export const templatesApi = {
  get: () => api<TemplateSet>('/api/templates').then(shapedTemplates),
  save: (templates: TemplateIn[], defaultId: string | null, revision: number) =>
    api<TemplateSet>('/api/templates', { method: 'PUT', body: { templates, default: defaultId, revision } }).then(shapedTemplates),
}

/** The answer as a list of templates, whatever came: an answer that is not one reads as no templates. */
function shapedTemplates(found: TemplateSet | null | undefined): TemplateSet {
  return {
    templates: Array.isArray(found?.templates) ? found.templates : [],
    default: typeof found?.default === 'string' ? found.default : null,
    revision: typeof found?.revision === 'number' ? found.revision : -1,
  }
}

/** Photos of a day: uploaded as they are, drawn anew by the server without anything but their pixels. */
export const photosApi = {
  upload: (file: Blob, uploadId: string, date?: string, forNote = false, forText = false) =>
    api<Photo>('/api/photos', { method: 'POST', raw: file, query: { upload_id: uploadId, ...(date ? { date } : {}), ...(forNote ? { note: true } : {}), ...(forText ? { text: true } : {}) } }),
  list: (date: string) => api<Photo[]>('/api/photos', { query: { date } }),
  remove: (id: string) => api<void>(`/api/photos/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** Where a photo is used: the cover of its day, its text, notes. Asked before it is deleted. */
  uses: (id: string) => api<PhotoUses>(`/api/photos/${encodeURIComponent(id)}/uses`),
  /** Deletes several at once; a photo of a locked day stays (`locked`). */
  removeMany: (ids: string[]) => api<PhotoDeletion>('/api/photos/delete', { method: 'POST', body: { ids } }),
  /** All own photos, newest day first, a page at a time; `unused` keeps those that nothing uses. */
  library: (before = '', unused = false, limit = 60) => api<LibraryPage>('/api/photos/library', { query: { limit, ...(before ? { before } : {}), ...(unused ? { unused: 1 } : {}) } }),
  storage: () => api<PhotoStorage>('/api/photos/storage'),
}

export type PhotoUses = { cover: boolean; text: boolean; notes: { id: string; date: string }[]; date: string; locked: boolean }
export type PhotoDeletion = { deleted: string[]; locked: string[]; missing: string[] }
export type LibraryPhoto = Photo & { uses: { cover: boolean; text: boolean; notes: { id: string; date: string }[] } }
export type LibraryPage = { photos: LibraryPhoto[]; next: string | null }
/** `by_kind`: the bytes of photos and of each kind of attachment; `attachments`: how many attachments. */
export type PhotoStorage = { used: number; limit: number | null; count: number; by_kind?: { photos: number; video: number; audio: number; pdf: number }; attachments?: number }

// ---- Attachments ----------------------------------------------------------------------------------------------------

export type AttachmentKind = 'video' | 'audio' | 'pdf' | 'link'

/** A video, a recording, a PDF or a link of a day, beside the photos and never in the text. `playable` is false only
 * for a video in HEVC; `can_convert` says whether "Umwandeln" is offered for it now. */
export type Attachment = {
  id: string
  date: string
  kind: AttachmentKind
  name: string
  /** Only for a link. */
  url?: string
  size: number
  seconds: number | null
  width: number | null
  height: number | null
  codec: string | null
  status: 'ready' | 'queued' | 'converting' | 'failed'
  progress: number | null
  playable: boolean
  can_convert: boolean
  has_preview: boolean
  created_at: string
}

/** What the person may upload: the largest video and the largest recording or PDF, in MB, and whether the server has
 * ffmpeg at all (without it, no video and no recording). */
export type AttachmentLimits = { video_max_mb: number; other_max_mb: number; ffmpeg: boolean }

/** The operator's card: the limits, whether converting is offered, ffmpeg, the queue. */
export type AttachmentSettings = AttachmentLimits & {
  convert: boolean
  queue: { waiting: number; running: { id: string; progress: number } | null; last: { seconds_video: number; seconds_took: number } | null }
}

export type AttachmentLibrary = { attachments: Attachment[]; next: string | null }

const attachment = (id: string) => `/api/attachments/${encodeURIComponent(id)}`

/** The own attachments (the upload of a file goes through `lib/attachmentUpload.ts`, with its progress). */
export const attachmentsApi = {
  list: (date: string) => api<{ attachments?: Attachment[] }>('/api/attachments', { query: { date } }).then((found) => (Array.isArray(found?.attachments) ? found.attachments : [])),
  link: (date: string | null, url: string, title: string | null, uploadId: string) =>
    api<Attachment>('/api/attachments/link', { method: 'POST', body: { date, url, title, upload_id: uploadId } }),
  remove: (id: string) => api<void>(attachment(id), { method: 'DELETE' }),
  convert: (id: string) => api<Attachment>(`${attachment(id)}/convert`, { method: 'POST' }),
  library: (kind: AttachmentKind | '', order: 'new' | 'size', before = '', limit = 50) =>
    api<AttachmentLibrary>('/api/attachments/library', { query: { order, limit, ...(kind ? { kind } : {}), ...(before ? { before } : {}) } }),
  /** Not in the contract of A2 yet: asked for in the report. Without it the page learns the limits from a refusal. */
  limits: () => api<AttachmentLimits>('/api/attachments/limits'),
  settings: () => api<AttachmentSettings>('/api/admin/attachments'),
  saveSettings: (change: Partial<Pick<AttachmentSettings, 'video_max_mb' | 'other_max_mb' | 'convert'>>) => api<AttachmentSettings>('/api/admin/attachments', { method: 'PUT', body: change }),
}

/** Where the file of an own attachment comes from: to play or read (`?download=1` to save it), its still. */
export function attachmentUrl(id: string, way: 'file' | 'download' | 'preview' = 'file'): string {
  return `${attachment(id)}${way === 'preview' ? '/preview' : way === 'download' ? '?download=1' : ''}`
}

/** A photo of the own Immich, offered for a day ("Vorschläge aus Immich", the photos of the day where a cover is chosen):
 * its id there, when it was taken, and the photo taken from it for the day, if one was; `uploaded_at` when it reached
 * Immich (what came lately). */
export type ImmichPhoto = { id: string; taken_at: string; photo_id: string | null; uploaded_at?: string }
export type ImmichDay = { date: string; photos: ImmichPhoto[]; more: boolean }
/** Where a photo of Immich goes (since 0.15.0, the shared module immich): the day it belongs to, for a note (it goes
 * with the notes) or for a picture in the text (it goes again when nothing holds it). */
export type ImmichTarget = { date: string; note?: boolean; text?: boolean }

/** nexdiary's own suggestions of Immich (the card, the dialog and taking are the module's, `src/immich`). The browser
 * never learns the address or the key, and a photo is copied only when it is taken. */
export const immichApi = {
  /** The photos the own Immich has of one day, oldest first. */
  day: (date?: string) => api<ImmichDay>('/api/immich/day', { query: { date } }),
  /** What was uploaded to the own Immich lately, newest upload first. */
  lately: (date?: string) => api<ImmichDay>('/api/immich/lately', { query: date ? { date } : {} }),
  /** Copies one photo for the day (once: the same again is the photo that stands). */
  take: (asset: string, target: ImmichTarget) =>
    api<Photo>(`/api/immich/assets/${encodeURIComponent(asset)}/take`, {
      method: 'POST',
      body: { form: 'original', target: { note: false, text: false, ...target } },
    }),
}

export type PushDevice = { id: string; name: string; phone: boolean; since: string; last: string | null }
export type PushState = { key: string; devices: PushDevice[] }
export type PushResult = { sent: number; gone: number; failed: number }
export type PushSettings = { devices: number; key: string; contact: string; contact_used: string; known: string[]; hosts: string[] }

/** Web Push: the own devices, a probe, the reminder; the operator's card. */
export const pushApi = {
  state: () => api<PushState>('/api/push'),
  add: (subscription: { endpoint: string; p256dh: string; auth: string; installed: boolean }) =>
    api<PushDevice>('/api/push/devices', { method: 'POST', body: subscription }),
  lookup: (endpoint: string) => api<{ id: string | null }>('/api/push/devices/lookup', { method: 'POST', body: { endpoint } }),
  rename: (id: string, name: string) => api<PushDevice>(`/api/push/devices/${encodeURIComponent(id)}`, { method: 'PUT', body: { name } }),
  remove: (id: string) => api<void>(`/api/push/devices/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  probe: () => api<PushResult>('/api/push/test', { method: 'POST' }),
  reminder: (change: Partial<Reminder>) => api<Reminder>('/api/me/reminder', { method: 'PUT', body: change }),
  settings: () => api<PushSettings>('/api/settings/push'),
  saveSettings: (change: { contact?: string; hosts?: string[] }) => api<PushSettings>('/api/settings/push', { method: 'PUT', body: change }),
  renew: (current_password: string) => api<PushSettings>('/api/settings/push/renew', { method: 'POST', body: { current_password } }),
}

/** The small picture of a photo in the own Immich, through nexdiary (the module's route). */
export function immichThumbUrl(asset: string): string {
  return `/api/immich/assets/${encodeURIComponent(asset)}/thumbnail`
}

/** Where a photo is shown from; the smaller copy for lists and tiles. */
export function photoUrl(id: string, preview = false): string {
  return `/api/photos/${encodeURIComponent(id)}${preview ? '/preview' : ''}`
}

// ---- The journal and sharing ----------------------------------------------------------------------------------------

/** Somebody on this server, as everybody may see them. */
export type Person = { id: number; name: string; display_name: string; avatar: string | null }

/** Somebody a day is shared with, what they see, and the heart they sent (when). */
export type Recipient = Person & { with_values: boolean; with_notes: boolean; heart: string | null }

export type JournalDay = {
  date: string
  title: string
  /** The start of the text in plain words. */
  excerpt: string
  tags: string[]
  cover: string
  cover_crop?: CoverCropValue | null
  written_by: 'ai' | 'self' | null
  /** The first value asked, as rated that day. */
  first_value: { name: string; value: number } | null
  shared_with: Recipient[]
  /** Locked for good. */
  locked?: boolean
  unreadable: boolean
}

export type JournalPage = { days: JournalDay[]; more: boolean }
/** A volume of the shelf: a year with its pages, out of how many days, and the pages of each month. */
export type JournalVolume = { year: number; pages: number; days: number; months: number[] }
export type JournalOverview = { count: number; since: string | null; tags: { tag: string; count: number }[]; volumes?: JournalVolume[]; year?: number; days_left?: number }

export type SearchHit = { date: string; kind: 'title' | 'text' | 'tag' | 'note' | 'attachment'; snippet: string; note_id?: string }
export type SearchResult = { results: SearchHit[]; more: boolean; days: Record<string, JournalDay> }

export type DayShares = { date: string; people: Recipient[]; with_values: boolean; with_notes: boolean }
export type SharedByMe = { date: string; title: string; cover: string; cover_crop?: CoverCropValue | null; people: Recipient[]; unreadable: boolean }

export type SharedItem = { from: Person; date: string; title: string; excerpt: string; cover: string; cover_crop?: CoverCropValue | null; new: boolean; heart: string | null }

export type SharedDay = {
  from: Person
  date: string
  title: string
  text: string
  tags: string[]
  cover: string
  cover_crop?: CoverCropValue | null
  photos: { id: string; width: number; height: number }[]
  /** Always along with the share, like the photos. */
  attachments?: Attachment[]
  with_values: boolean
  with_notes: boolean
  heart: string | null
  shared_at: string
  /** Only when the day was shared with its ratings. */
  values?: { name: string; low: string; high: string; value: number }[]
  /** The feeling of the day; only along with the ratings. */
  feeling?: string | null
  /** Only when the day was shared with its notes. */
  notes?: { text: string; prompt: string | null; photo_id: string | null; created_at: string; feeling?: string | null }[]
}

export const journalApi = {
  /** In the body, never in the address: tags are as private as the text. */
  page: (before?: string, tag?: string, limit = 24, year?: number) =>
    api<JournalPage>('/api/journal', { method: 'POST', body: { limit, ...(before ? { before } : {}), ...(tag ? { tag } : {}), ...(year ? { year } : {}) } }),
  overview: () => api<JournalOverview>('/api/journal/overview'),
  /** In the body, never in the address: an address ends up in logs and the history. */
  search: (q: string) => api<SearchResult>('/api/search', { method: 'POST', body: { q } }),
}

// ---- The statistics -------------------------------------------------------------------------------------------------

/** A value as the statistics name it, with the words at its two ends. */
export type StatsValue = { id: string; name: string; low: string; high: string }
/** A day the statistics point to: the best or the worst one, or the one a year ago. */
export type StatsDay = { date: string; title: string; excerpt: string; cover: string; cover_crop?: CoverCropValue | null; value?: number }
/** A comparison of two groups of days by the main value: how many days each, their means, the difference. */
export type StatsCompare = { a_n: number; b_n: number; a_mean: number; b_mean: number; diff: number; similar: boolean }
export type StatsTogether = ({ kind: 'value'; name: string } | { kind: 'weekend' } | { kind: 'tag'; tag: string }) & StatsCompare
export type StatsExtremes = { count: number; best: StatsDay | null; worst: StatsDay | null }
export type StatsSpan = '30' | '365' | 'all'
export type StatsRange = '30' | '90' | '180'

export type Stats = {
  today: string
  pages: number
  unreadable: number
  /** The value most of the page is about (the first one asked); null while none is asked. */
  value: StatsValue | null
  values: StatsValue[]
  tiles: Partial<StreakView> & Pick<StreakView, 'current' | 'longest' | 'longest_end' | 'today_done'> & { year: number; days_year: number; days_total: number; words: number; words_per_day: number }
  calendar: { start: string; weeks: number; days: { date: string; written: boolean; value: number | null; title: string }[] }
  series: { days: number; end: string; values: Record<string, { values: (number | null)[]; means: (number | null)[]; mean: Record<StatsRange, number | null> }> }
  weekdays: { days: { n: number; mean: number | null }[]; best: number | null }
  together: StatsTogether[]
  tags: { tag: string; count: number }[]
  extremes: Record<StatsSpan, StatsExtremes>
  writing: { total: number; ai: number; self: number; photos: number; shared: number }
  year_ago: StatsDay | null
  /** Since 0.22.0; an older server leaves it out. */
  feelings?: StatsFeelings
}

export type StatsFieldCounts = Record<Field, number>
export type StatsDaytime = 'morning' | 'midday' | 'evening'

/** The feelings named on notes and for days: the fields per week (the last 52, Monday first), the words named most,
 * the main value on the days of each field (mean null while too few) and the fields by the part of the day. */
export type StatsFeelings = {
  total: number
  quadrants: Field[]
  weeks: { start: string; fields: StatsFieldCounts }[]
  top: { id: string; quadrant: Field; count: number }[]
  fields: { quadrant: Field; n: number; mean: number | null }[]
  times: Record<StatsDaytime, StatsFieldCounts>
}

export const statsApi = {
  get: () => api<Stats>('/api/stats'),
}

const shared = (owner: number, date: string) => `/api/shared/${encodeURIComponent(String(owner))}/${encodeURIComponent(date)}`

export const sharingApi = {
  people: () => api<Person[]>('/api/people'),
  ofDay: (date: string) => api<DayShares>(`/api/days/${encodeURIComponent(date)}/shares`),
  share: (date: string, to: number[], withValues: boolean, withNotes: boolean) =>
    api<DayShares>(`/api/days/${encodeURIComponent(date)}/shares`, { method: 'PUT', body: { to, with_values: withValues, with_notes: withNotes } }),
  stop: (date: string) => api<void>(`/api/days/${encodeURIComponent(date)}/shares`, { method: 'DELETE' }),
  byMe: () => api<SharedByMe[]>('/api/shares'),
  withMe: () => api<SharedItem[]>('/api/shared'),
  count: () => api<{ new: number }>('/api/shared/count'),
  day: (owner: number, date: string) => api<SharedDay>(shared(owner, date)),
  seen: (owner: number, date: string) => api<void>(`${shared(owner, date)}/seen`, { method: 'POST' }),
  heart: (owner: number, date: string, on: boolean) => api<{ heart: string | null }>(`${shared(owner, date)}/heart`, { method: on ? 'PUT' : 'DELETE' }),
}

/** A photo of a day shared with me: only through the share, never through the owner's own address. */
export function sharedPhotoUrl(owner: number, date: string, id: string, preview = false): string {
  return `${shared(owner, date)}/photos/${encodeURIComponent(id)}${preview ? '/preview' : ''}`
}

/** An attachment of a day shared with me, through the share. */
export function sharedAttachmentUrl(owner: number, date: string, id: string, way: 'file' | 'download' | 'preview' = 'file'): string {
  return `${shared(owner, date)}/attachments/${encodeURIComponent(id)}${way === 'preview' ? '/preview' : way === 'download' ? '?download=1' : ''}`
}

/** A time capsule for me: who sent it (null: an account deleted since), its title and its days; whether it is open
 * for me and not read yet; once it is open, how many photos it holds and the first of them. */
export type CapsuleForMe = { id: string; from: Person | null; self: boolean; title: string; opens_on: string; written_on: string; open: boolean; new: boolean; photos?: number; photo?: string | null }
/** A time capsule I sent: to whom (`hidden`: how many more, blocked, that I cannot see now), whether it is sealed for me
 * too (only to myself), whether it opened for anybody. */
export type CapsuleFromMe = { id: string; title: string; opens_on: string; written_on: string; to: Person[]; hidden: number; sealed: boolean; opened: boolean; revision: number }
export type CapsuleLists = { today: string; for_me: CapsuleForMe[]; from_me: CapsuleFromMe[]; new: number }
/** A photo of a capsule, in its place among the others. */
export type CapsulePhoto = { id: string; width: number; height: number }
/** One capsule as far as I may see it now: `text` (Markdown) and `photos` only once I may read it; `to`, `revision`
 * and `opened` only for its sender. */
export type CapsuleView = {
  id: string
  from: Person | null
  self: boolean
  title: string
  opens_on: string
  written_on: string
  sealed: boolean
  for_me: boolean
  open: boolean
  text?: string
  photos?: CapsulePhoto[]
  to?: Person[]
  hidden?: number
  revision?: number
  opened?: boolean
}
/** What a capsule says. `photos`: in their order, each a photo of the capsule or one chosen for it; left out on a
 * change, the photos stay as they are. */
export type CapsuleDraft = { to: number[]; opens_on: string; title: string; text: string; photos?: string[] }

const capsule = (id: string) => `/api/capsules/${encodeURIComponent(id)}`

export const capsulesApi = {
  lists: () => api<CapsuleLists>('/api/capsules'),
  count: () => api<{ new: number }>('/api/capsules/count'),
  one: (id: string) => api<CapsuleView>(capsule(id)),
  create: (clientId: string, draft: CapsuleDraft) => api<CapsuleView>('/api/capsules', { method: 'POST', body: { id: clientId, ...draft } }),
  change: (id: string, revision: number, draft: CapsuleDraft) => api<CapsuleView>(capsule(id), { method: 'PUT', body: { revision, ...draft } }),
  withdraw: (id: string) => api<void>(capsule(id), { method: 'DELETE' }),
  read: (id: string) => api<void>(`${capsule(id)}/read`, { method: 'POST' }),
  upload: (file: Blob, uploadId: string) => api<{ id: string; width: number; height: number }>('/api/capsules/photos', { method: 'POST', raw: file, query: { upload_id: uploadId } }),
  /** A chosen photo that is not going to be sealed with a capsule: gone at once. */
  dropPhoto: (id: string) => api<void>(`/api/capsules/photos/${encodeURIComponent(id)}`, { method: 'DELETE' }),
}

/** A photo of a capsule, for whoever may read it now. */
export function capsulePhotoUrl(id: string, photo: string, preview = false): string {
  return `${capsule(id)}/photos/${encodeURIComponent(photo)}${preview ? '/preview' : ''}`
}

/** The calls the module's boxes of "Sign-in and security" use (konten 1.4.0, `SecurityBoxes`); the routes stay these.
 * A row of "Signed-in devices" in the module's fields: nexdiary's `device` of 0.12.0 is the browser's name, the
 * module's is a paired app (`kind`); the phone symbol from the browser's system, and as its address the network it
 * came from (never the address itself, as in 0.12.0). */
export const securityCalls: SecurityCalls = {
  totpWaiting: () => authApi.totpWaiting(),
  totpBegin: () => authApi.totpBegin(),
  totpConfirm: (code, password) => authApi.totpConfirm(code, password),
  totpDisable: (password) => authApi.totpDisable(password),
  recoveryCodes: (password) => authApi.recoveryCodes(password),
  passkeys: () => passkeyApi.list(),
  // The options come as JSON text; the module's `createPasskey` reads that as well.
  passkeyBegin: (password) => passkeyApi.begin(password),
  passkeyFinish: (step, credential, name, password) => passkeyApi.add(step.token ?? '', credential, name, password),
  passkeyRemove: (uid, password) => passkeyApi.remove(uid, password),
  sessions: () =>
    authApi.sessions().then((rows) =>
      rows.map((row) => ({
        uid: row.uid ?? row.id,
        label: row.label || row.device,
        device: row.kind === 'device',
        phone: row.phone,
        current: row.current ?? row.here,
        address: row.network || null,
        created_at: row.created_at,
        last_seen_at: row.last_seen_at,
      })),
    ),
  endSession: (uid) => authApi.endSession(uid),
  access: () => authApi.access().then((answer) => answer.access),
  disconnectAll: () => authApi.disconnectAll(),
  accessSeen: () => authApi.accessSeen(),
}
