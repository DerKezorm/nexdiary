/**
 * The about page with the shared module updates: the operator sees the card "Aktualisierungen" with the state and
 * the sentence on what goes out (the question to GitHub and what else nexdiary calls by itself); a member sees the
 * own version only, no card, and the page never asks for the state (U15). Every request names its tab. The row "Was ist
 * neu" comes from the shared module wasneu (the newest text up to the running version).
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'

import type { Me } from '../api/client'
import '../i18n'
import { changeLanguage } from '../i18n'
import { idle } from '../test/wait'
import { AboutArea } from './AboutPage'

const me: Me = {
  id: 1, name: 'jule', display_name: 'Jule', role: 'operator', sign_in: 'password', email: 'jule@example.com', language: 'de',
  two_factor: true, totp: true, passkeys: 0, two_factor_recovery_left: 8, avatar: null, version: '0.1.0', whats_new_seen: '0.1.0',
  session_stage: 'full', mail: true, mail_links: true,
  profile: { palette: 'salbei', mode: 'light', layout: 'page', quick_start: true, journal: 'blog', timezone: 'Europe/Berlin', timezone_source: 'browser', ai: true },
}
const auth = { status: 'signedIn', me: me as Me | null }
vi.mock('../state/auth', () => ({ useAuth: () => auth }))

const ABOUT = { version: '0.12.0', license: 'AGPL-3.0', repo_url: 'https://github.com/DerKezorm/nexdiary', releases_url: 'https://github.com/DerKezorm/nexdiary/releases', project_url: '' }
const STATE = { update_check: true, checked: true, latest: 'v0.13.0', newer: true, checked_at: '2026-11-26T09:12:00Z', release_url: 'https://github.com/DerKezorm/nexdiary/releases/tag/v0.13.0', hidden: false }

const ENTRY = { version: '0.12.0', language: 'de', lead: 'Neu.', sections: [{ title: 'Teil', where: 'Mein Konto › Profil', body: 'Text.', link: null, operator: false }], smallTitle: 'Außerdem', small: [] }
const NEWS = { version: '0.12.0', seen: '0.12.0', unread: [], more: false, current: ENTRY, earlier: true }

let calls: { url: string; method: string; tab: string | null }[] = []
let root: Root
let box: HTMLDivElement

function serve(): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      calls.push({ url, method, tab: new Headers(init?.headers).get('X-Nexdiary-Client') })
      const body = url === '/api/about' ? ABOUT : url.startsWith('/api/about/updates') ? STATE : url.startsWith('/api/whats-new') ? NEWS : []
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
}

async function show(): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => root.render(<AboutArea />))
  await idle()
}

beforeEach(async () => {
  await changeLanguage('de', false)
  auth.me = me
  serve()
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  vi.unstubAllGlobals()
})

it('shows the operator the state and says what goes out, the question and the other calls', async () => {
  await show()
  expect(box.textContent).toContain('0.12.0')
  expect(box.textContent).toContain('Version 0.13.0 ist erschienen')
  expect(box.textContent).toContain('api.github.com')
  expect(box.textContent).toContain('Von sich aus ruft nexdiary außerdem: die Mitteilungsdienste der Browser für Erinnerungen')
  expect(box.textContent).not.toContain('einzige Ruf')
  expect(calls.some((call) => call.url === '/api/about/updates')).toBe(true)
  expect(box.querySelector('[data-testid="about-whats-new"]')?.textContent).toBe('Neu in nexdiary 0.12.0')
  expect(calls.some((call) => call.url === '/api/whats-new?language=de')).toBe(true)
  expect(calls.every((call) => call.tab?.startsWith('tab-'))).toBe(true)
})

it('shows a member the own version and nothing of the check, and never asks for it (U15)', async () => {
  auth.me = { ...me, role: 'member' }
  await show()
  expect(box.textContent).toContain('0.12.0')
  expect(box.textContent).not.toContain('0.13.0')
  expect(box.textContent).not.toContain('Aktualisierungen')
  expect(box.textContent).not.toContain('Einmal am Tag nachsehen')
  expect(calls.map((call) => call.url).filter((url) => url.startsWith('/api/about'))).toEqual(['/api/about'])
})
