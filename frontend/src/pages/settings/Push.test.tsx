/**
 * Web Push and reminders in the interface, against a stand-in of the server and of the browser's push: the devices
 * of the person with this one marked, renamed and signed off; "Dieses Gerät" says what stands in the way (no https,
 * an iPhone outside the home screen app, a refused permission) and signs this browser up with the server's key; the
 * probe says what it reached; the reminder saves only what changed and shows how it looks; the notice of a new
 * sign-in is a switch under Security; the operator's card shows how many devices, never whose.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import type { Me, PushDevice } from '../../api/client'
import '../../i18n'
import { changeLanguage } from '../../i18n'
import { NotificationsArea } from './NotificationsArea'
import { PushServerCard } from './PushCards'
import { idle } from '../../test/wait'

const setMe = vi.fn()
const me: Me = {
  id: 1, name: 'jule', display_name: 'Jule', role: 'operator', sign_in: 'password', email: 'jule@example.com', language: 'de',
  two_factor: true, totp: true, passkeys: 0, two_factor_recovery_left: 10, avatar: null, version: '0.1.0', whats_new_seen: '0.1.0',
  profile: {
    palette: 'salbei', mode: 'light', layout: 'page', quick_start: true, journal: 'blog', timezone: 'Europe/Berlin', timezone_source: 'browser', ai: true,
    notify_login: true, reminder: { mode: 'daily', time: '20:30', days: 2, skip_if_written: true, with_prompt: true },
  },
}
vi.mock('../../state/auth', () => ({ useAuth: () => ({ me, setMe }) }))

const ENDPOINT = 'https://push.example.com/wpush/v2/this-browser'
// A key of the form the server hands out, made for the run: 65 bytes, base64url.
const SERVER_KEY = btoa(String.fromCharCode(4, ...Array.from({ length: 64 }, (_, index) => index))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

type Call = { method: string; url: string; body: Record<string, unknown> | undefined }
let calls: Call[] = []
let devices: PushDevice[]
let lookupId: string | null
let probe: { sent: number; gone: number; failed: number }
let reminder: Record<string, unknown>

function serve(): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      calls.push({ method, url, body })
      const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
      if (url === '/api/push' && method === 'GET') return json({ key: SERVER_KEY, devices })
      if (url === '/api/push/devices/lookup') return json({ id: lookupId })
      if (url === '/api/push/devices' && method === 'POST') {
        const made = { id: 'c'.repeat(32), name: 'Firefox unter Windows', phone: false, since: '2026-10-07T18:00:00+00:00', last: null }
        devices = [...devices, made]
        lookupId = made.id
        return json(made, 201)
      }
      if (url.startsWith('/api/push/devices/') && method === 'PUT') {
        devices = devices.map((device) => (url.endsWith(device.id) ? { ...device, name: String(body!.name) } : device))
        return json(devices.find((device) => url.endsWith(device.id)))
      }
      if (url.startsWith('/api/push/devices/') && method === 'DELETE') {
        devices = devices.filter((device) => !url.endsWith(device.id))
        return new Response(null, { status: 204 })
      }
      if (url === '/api/push/test') return json(probe)
      if (url === '/api/me/reminder') {
        reminder = { ...reminder, ...body }
        return json(reminder)
      }
      if (url === '/api/me/preferences') return json({ ...me.profile, ...body })
      if (url === '/api/settings/push' && method === 'GET') return json({ devices: 3, key: 'BEl6…x2Qk', contact: '', contact_used: 'mailto:admin@example.com', known: [], hosts: [] })
      if (url === '/api/settings/push' && method === 'PUT') return json({ devices: 3, key: 'BEl6…x2Qk', contact: body!.contact ?? '', contact_used: body!.contact || 'mailto:admin@example.com', known: [], hosts: body!.hosts ?? [] })
      if (url === '/api/settings/push/renew') return json({ devices: 0, key: 'BNew…key1', contact: '', contact_used: 'mailto:admin@example.com', known: [], hosts: [] })
      return json({})
    }),
  )
}

/** The browser's push, as far as the page uses it. */
function browserPush({ permission = 'default' as NotificationPermission, answer = 'granted' as NotificationPermission, subscribed = false } = {}) {
  const subscription = {
    endpoint: ENDPOINT,
    options: { applicationServerKey: null as ArrayBuffer | null },
    toJSON: () => ({ endpoint: ENDPOINT, keys: { p256dh: 'BPublicKeyOfTheBrowser', auth: 'AuthSecretOfIt' } }),
    unsubscribe: vi.fn(async () => true),
  }
  let current = subscribed ? subscription : null
  const subscribe = vi.fn(async (options: { applicationServerKey: Uint8Array }) => {
    subscription.options.applicationServerKey = options.applicationServerKey.buffer as ArrayBuffer
    current = subscription
    return subscription
  })
  const registration = { pushManager: { getSubscription: vi.fn(async () => current), subscribe } }
  const register = vi.fn(async () => registration)
  Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true })
  vi.stubGlobal('PushManager', function PushManager() {})
  vi.stubGlobal('Notification', Object.assign(function Notification() {}, { permission, requestPermission: vi.fn(async () => answer) }))
  Object.defineProperty(navigator, 'serviceWorker', {
    value: { register, ready: Promise.resolve(registration), getRegistration: vi.fn(async () => registration) },
    configurable: true,
  })
  return { register, subscribe, subscription }
}

let root: Root
let box: HTMLDivElement

async function show(element: React.ReactNode): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => root.render(<MemoryRouter>{element}</MemoryRouter>))
  await idle()
}


/** A box of the kit (`CheckboxRow`), found by the words of its label. */
function checkbox(label: string): HTMLInputElement {
  const found = [...box.querySelectorAll('label')].find((item) => item.textContent?.trim() === label)
  return document.getElementById(found?.htmlFor ?? '') as HTMLInputElement
}

function button(text: string): HTMLButtonElement | undefined {
  return [...box.querySelectorAll<HTMLButtonElement>('button')].find((item) => item.textContent?.trim() === text || item.getAttribute('aria-label') === text)
}

async function click(target: HTMLElement | undefined): Promise<void> {
  expect(target).toBeTruthy()
  await act(async () => target!.click())
  await idle()
}

async function type(input: HTMLInputElement | HTMLTextAreaElement, value: string): Promise<void> {
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), 'value')!.set!
  await act(async () => {
    setter.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
    input.dispatchEvent(new Event('change', { bubbles: true }))
  })
  await idle()
}

const PHONE: PushDevice = { id: 'a'.repeat(32), name: 'Handy (nexdiary vom Startbildschirm)', phone: true, since: '2026-10-02T08:00:00+00:00', last: '2026-10-06T18:30:00+00:00' }

beforeEach(async () => {
  await changeLanguage('de', false)
  devices = [PHONE]
  lookupId = null
  probe = { sent: 1, gone: 0, failed: 0 }
  reminder = { ...me.profile.reminder }
  setMe.mockClear()
  serve()
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  vi.unstubAllGlobals()
})

describe('the devices', () => {
  it('lists the own devices with since and last, and signs this browser up with the server key', async () => {
    const push = browserPush()
    await show(<NotificationsArea me={me} />)
    expect(box.textContent).toContain('Handy (nexdiary vom Startbildschirm)')
    expect(box.textContent).toContain('seit 2. Oktober · zuletzt 6. Oktober')
    const here = box.querySelector('[data-testid="notify-browser"]')!
    expect(here.textContent).toContain('Noch nicht angemeldet.')
    expect(here.textContent).toContain('Push braucht eine Adresse mit https (oder localhost).')
    await click(button('Mitteilungen einschalten'))
    expect(push.register).toHaveBeenCalledWith('/sw.js', { scope: '/' })
    const key = new Uint8Array(push.subscribe.mock.calls[0][0].applicationServerKey)
    expect(key.length).toBe(65)
    expect(key[0]).toBe(4)
    const sent = calls.find((call) => call.url === '/api/push/devices' && call.method === 'POST')!
    expect(sent.body).toEqual({ endpoint: ENDPOINT, p256dh: 'BPublicKeyOfTheBrowser', auth: 'AuthSecretOfIt', installed: false })
    expect(box.textContent).toContain('Dieses Gerät bekommt jetzt Erinnerungen.')
    expect(box.querySelector('[data-testid="notify-browsers"]')!.textContent).toContain('Dieser Browser')
    // This browser is signed up: the kit says so, and offers to turn it off.
    expect(box.querySelector('[data-testid="notify-browser-off"]')).toBeTruthy()
  })

  it('says what stands in the way and offers no button that cannot work', async () => {
    browserPush({ permission: 'denied' })
    await show(<NotificationsArea me={me} />)
    expect(box.textContent).toContain('Der Browser hat Benachrichtigungen für nexdiary gesperrt.')
    expect(button('Mitteilungen einschalten')!.disabled).toBe(true)
    act(() => root.unmount())
    box.remove()
    browserPush()
    Object.defineProperty(window, 'isSecureContext', { value: false, configurable: true })
    await show(<NotificationsArea me={me} />)
    expect(box.textContent).toContain('Diese Adresse hat kein https')
    expect(button('Mitteilungen einschalten')!.disabled).toBe(true)
  })

  it('tells when the person refuses the permission and sends nothing', async () => {
    browserPush({ answer: 'denied' })
    await show(<NotificationsArea me={me} />)
    await click(button('Mitteilungen einschalten'))
    expect(box.textContent).toContain('Benachrichtigungen sind nicht erlaubt.')
    expect(calls.some((call) => call.url === '/api/push/devices' && call.method === 'POST')).toBe(false)
  })

  it('marks this browser, renames a device and signs one off, this one also at its push service', async () => {
    const push = browserPush({ permission: 'granted', subscribed: true })
    devices = [PHONE, { id: 'b'.repeat(32), name: 'Firefox unter Windows', phone: false, since: '2026-10-07T18:00:00+00:00', last: null }]
    lookupId = 'b'.repeat(32)
    await show(<NotificationsArea me={me} />)
    expect(calls.find((call) => call.url === '/api/push/devices/lookup')!.body).toEqual({ endpoint: ENDPOINT })
    expect(box.querySelector('[data-testid="notify-browsers"]')!.textContent).toContain('Dieser Browser')
    // This browser is signed up: the kit says so, and offers to turn it off.
    expect(box.querySelector('[data-testid="notify-browser-off"]')).toBeTruthy()
    await click(box.querySelector<HTMLButtonElement>(`[data-testid="push-rename-${PHONE.id}"]`)!)
    await type(box.querySelector<HTMLInputElement>('form input')!, 'Mein Handy')
    await click(button('Speichern'))
    expect(calls.find((call) => call.method === 'PUT' && call.url.startsWith('/api/push/devices/'))!.body).toEqual({ name: 'Mein Handy' })
    expect(box.textContent).toContain('Mein Handy')
    await click(box.querySelector<HTMLButtonElement>(`[data-testid="notify-remove-${'b'.repeat(32)}"]`)!)
    expect(calls.some((call) => call.method === 'DELETE' && call.url.endsWith('b'.repeat(32)))).toBe(true)
    expect(push.subscription.unsubscribe).toHaveBeenCalled()
    expect(box.textContent).toContain('Firefox unter Windows ist abgemeldet.')
  })

  it('always lists the browsers with notifications, each with a small danger "Entfernen" (E59, as nexnotes)', async () => {
    browserPush()
    devices = []
    await show(<NotificationsArea me={me} />)
    const list = () => box.querySelector('[data-testid="notify-browsers"]')
    expect(list()!.textContent).toContain('Browser mit Mitteilungen')
    expect(list()!.textContent).toContain('Noch kein Browser.')
    act(() => root.unmount())
    box.remove()
    devices = [PHONE]
    await show(<NotificationsArea me={me} />)
    const remove = list()!.querySelector<HTMLButtonElement>(`[data-testid="notify-remove-${PHONE.id}"]`)!
    expect([remove.dataset.kind, remove.dataset.size, remove.dataset.icon, remove.textContent]).toEqual(['danger', 'sm', 'Trash2', 'Entfernen'])
  })

  it('sends the probe to every own device from both places, as "Probe senden" did before (Funktionsabgleich)', async () => {
    // This browser signed up: the kit's "Probemeldung schicken" under "Dieser Browser".
    browserPush({ permission: 'granted', subscribed: true })
    devices = [PHONE, { id: 'b'.repeat(32), name: 'Firefox unter Windows', phone: false, since: '2026-10-07T18:00:00+00:00', last: null }]
    lookupId = 'b'.repeat(32)
    await show(<NotificationsArea me={me} />)
    await click(box.querySelector<HTMLElement>('[data-testid="notify-browser"]')!.querySelector<HTMLButtonElement>('[data-icon="Send"]')!)
    expect(calls.filter((call) => call.url === '/api/push/test' && call.method === 'POST')).toHaveLength(1)
    act(() => root.unmount())
    box.remove()
    // This browser not signed up, other devices are: the same probe to all of them.
    calls = []
    browserPush()
    lookupId = null
    await show(<NotificationsArea me={me} />)
    await click(box.querySelector<HTMLButtonElement>('[data-testid="push-probe-all"]')!)
    expect(calls.filter((call) => call.url === '/api/push/test' && call.method === 'POST')).toHaveLength(1)
  })

  it('says what the probe reached', async () => {
    browserPush()
    await show(<NotificationsArea me={me} />)
    await click(button('Probemeldung schicken'))
    expect(box.textContent).toContain('Probe verschickt.')
    probe = { sent: 1, gone: 1, failed: 1 }
    await click(button('Probemeldung schicken'))
    expect(box.textContent).toContain('Probe an 1 von 3 Geräten verschickt.')
  })
})

describe('when to remind', () => {
  it('saves only what changed and shows how the reminder looks', async () => {
    browserPush()
    await show(<NotificationsArea me={me} />)
    const preview = () => box.querySelector('[data-testid="reminder-preview"]')!.textContent
    expect(preview()).toContain('Wie war dein Tag? Heute gefragt: Was hat dich glücklich gemacht?')
    expect(preview()).toContain('20:30')
    await click(button('Nach einer Pause'))
    expect(calls.filter((call) => call.url === '/api/me/reminder').map((call) => call.body)).toEqual([{ mode: 'pause' }])
    expect(preview()).toContain('Seit 2 Tagen nichts geschrieben. Magst du kurz?')
    expect(box.textContent).not.toContain('Nicht erinnern, wenn ich heute schon geschrieben habe')
    await type(box.querySelector<HTMLInputElement>('input[type="number"]')!, '1')
    expect(preview()).toContain('Seit gestern nichts geschrieben.')
    await click(checkbox('Mit einer Frage des Tages'))
    expect(calls.filter((call) => call.url === '/api/me/reminder').map((call) => call.body).at(-1)).toEqual({ with_prompt: false })
    expect(preview()).not.toContain('Heute gefragt')
    await click(button('Nie'))
    expect(box.querySelector('[data-testid="reminder-preview"]')).toBeNull()
  })
})

describe('the weekly goal in danger', () => {
  const goalSwitch = () => checkbox('Erinnern, wenn mein Wochenziel in Gefahr ist')

  it('is off from the start and saves the one choice it changes', async () => {
    browserPush()
    await show(<NotificationsArea me={me} />)
    expect(goalSwitch().checked).toBe(false)
    expect(box.querySelector('[data-testid="reminder-preview-goal"]')).toBeNull()
    await click(goalSwitch())
    expect(calls.filter((call) => call.url === '/api/me/reminder').map((call) => call.body)).toEqual([{ goal_risk: true }])
    expect(goalSwitch().checked).toBe(true)
    expect(box.querySelector('[data-testid="reminder-preview-goal"]')!.textContent).toContain('Noch 2 Einträge für dein Wochenziel. Heute gefragt: Was hat dich glücklich gemacht?')
    // The other reminder keeps its own preview beside it.
    expect(box.querySelector('[data-testid="reminder-preview"]')!.textContent).toContain('Wie war dein Tag?')
  })

  it('stands alone when the other reminder is never: the time stays, the other preview goes', async () => {
    browserPush()
    reminder = { ...reminder, mode: 'never', goal_risk: true }
    await show(<NotificationsArea me={{ ...me, profile: { ...me.profile, reminder: { mode: 'never', time: '18:00', days: 2, skip_if_written: true, with_prompt: false, goal_risk: true } } }} />)
    expect(box.querySelector('[data-testid="reminder-preview"]')).toBeNull()
    const preview = box.querySelector('[data-testid="reminder-preview-goal"]')!
    expect(preview.textContent).toContain('Noch 2 Einträge für dein Wochenziel.')
    expect(preview.textContent).not.toContain('Heute gefragt')
    expect(preview.textContent).toContain('18:00')
    expect(box.querySelector<HTMLInputElement>('input[type="time"]')!.value).toBe('18:00')
  })

  it('says it in English, with the hint and the example', async () => {
    browserPush()
    await changeLanguage('en', false)
    await show(<NotificationsArea me={me} />)
    const toggle = checkbox('Remind me when my weekly goal is in danger')
    expect(toggle).toBeTruthy()
    expect(box.textContent).toContain('For example: goal 3, 2 still open, Friday.')
    await click(toggle)
    expect(box.querySelector('[data-testid="reminder-preview-goal"]')!.textContent).toContain('2 more entries for your weekly goal.')
  })
})

describe("the operator's card", () => {
  it('shows how many devices, saves the contact and the push services, and renews the keys only when confirmed', async () => {
    await show(<PushServerCard />)
    expect(box.querySelector('[data-testid="push-ready"]')!.textContent).toContain('Bereit · 3 Geräte in der Familie angemeldet')
    expect(box.textContent).toContain('BEl6…x2Qk')
    const contact = box.querySelector<HTMLInputElement>('input')!
    expect(contact.placeholder).toBe('mailto:admin@example.com')
    await type(contact, 'mailto:diary@example.com')
    await click(button('Speichern'))
    expect(calls.find((call) => call.method === 'PUT')!.body).toEqual({ contact: 'mailto:diary@example.com' })
    await type(box.querySelectorAll<HTMLInputElement>('input')[1]!, 'push.example.com,  other.example.com ')
    await click([...box.querySelectorAll<HTMLButtonElement>('button[type="submit"]')].at(-1))
    expect(calls.filter((call) => call.method === 'PUT').at(-1)!.body).toEqual({ hosts: ['push.example.com', 'other.example.com'] })
    await click(button('Neu erzeugen'))
    expect(calls.some((call) => call.url === '/api/settings/push/renew')).toBe(false)
    const dialog = document.querySelector('[role="dialog"]')!
    await type(dialog.querySelector<HTMLInputElement>('input[type="password"]')!, 'the own password')
    await act(async () => [...dialog.querySelectorAll<HTMLButtonElement>('button[data-kind="danger"]')].at(-1)!.click())
    await idle()
    expect(calls.find((call) => call.url === '/api/settings/push/renew')!.body).toEqual({ current_password: 'the own password' })
    expect(box.textContent).toContain('Neues Schlüsselpaar erzeugt. Alle Geräte sind abgemeldet.')
    expect(box.textContent).toContain('Bereit · 0 Geräte in der Familie angemeldet')
  })
})

describe('the mail of a share (teilen 0.1.3)', () => {
  const ready: Me = { ...me, mail: true, email_confirmed: true }
  const mailBox = () => box.querySelector<HTMLInputElement>('[data-testid="share-mail"]')!

  it('is on until switched off, in a card "Teilen", and saves the choice with the profile', async () => {
    browserPush()
    await show(<NotificationsArea me={ready} />)
    const card = mailBox().closest('#sharing')!
    expect(card.textContent).toContain('Teilen')
    expect(card.textContent).toContain('Wenn jemand etwas mit dir teilt')
    expect(card.textContent).toContain('Eine Mail mit dem Namen, deinem Recht und einem Knopf dorthin.')
    expect(mailBox().checked).toBe(true)
    await click(mailBox())
    expect(calls.filter((call) => call.url === '/api/me/preferences')).toEqual([{ method: 'PUT', url: '/api/me/preferences', body: { share_mail: false } }])
    expect(setMe).toHaveBeenLastCalledWith(expect.objectContaining({ profile: expect.objectContaining({ share_mail: false }) }))
  })

  it('shows a choice switched off, and says when no mail can go out', async () => {
    browserPush()
    await show(<NotificationsArea me={{ ...ready, profile: { ...ready.profile, share_mail: false } }} />)
    expect(mailBox().checked).toBe(false)
    act(() => root.unmount())
    await show(<NotificationsArea me={{ ...ready, mail: false }} />)
    expect(mailBox().closest('#sharing')!.textContent).toContain('Auf diesem Server ist noch kein Mailserver eingetragen')
    act(() => root.unmount())
    await show(<NotificationsArea me={{ ...ready, email_confirmed: false }} />)
    expect(mailBox().closest('#sharing')!.textContent).toContain('Dein Konto hat noch keine bestätigte Mailadresse')
  })
})
