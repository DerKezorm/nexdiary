/**
 * Server › Verbindungen (plan E67, ui 1.2.1): the operator's area right after General holds "Andere nex-Apps", then
 * "Schnittstellen" with the MCP settings, the same cards as before with the same switches. General no longer has them,
 * and the addresses of before (`/settings/general#nex-apps`, `#interfaces`: the cards' "Einrichten", a partner's link,
 * saved links) lead to the new area with their anchor.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'

import type { Me } from '../../api/client'
import '../../i18n'
import { changeLanguage } from '../../i18n'
import { idle } from '../../test/wait'
import { areaText, NEXUI_TEXTS } from '../../vendor/nexui'
import { SettingsPage } from '../SettingsPage'
import { resolveArea } from './areas'

// The other cards of General are not what this test is about: stand-ins with their names.
vi.mock('./AttachmentsCard', async (original) => ({ ...(await original()), ...(await import('../../test/cardStubs')).cardStubs('AttachmentsCard') }))
vi.mock('./PushCards', async (original) => ({ ...(await original()), ...(await import('../../test/cardStubs')).cardStubs('WhenCard', 'PushServerCard') }))
vi.mock('./LanguagesArea', async (original) => ({ ...(await original()), ...(await import('../../test/cardStubs')).cardStubs('LanguagesArea') }))

const me = (): Me =>
  ({
    id: 1, name: 'op', display_name: 'Operator', role: 'operator', sign_in: 'password', email: 'op@example.com', language: 'de',
    two_factor: true, totp: true, passkeys: 0, two_factor_recovery_left: 10, avatar: null, version: '0.1.0', whats_new_seen: '0.1.0',
    profile: { palette: 'salbei', mode: 'light', layout: 'page', quick_start: true, journal: 'blog', timezone: 'Europe/Berlin', timezone_source: 'browser', ai: true },
  }) as Me
vi.mock('../../state/auth', () => ({ useAuth: () => ({ me: me(), setMe: () => undefined, signOut: async () => undefined }) }))

let root: Root
let box: HTMLDivElement

function Where() {
  const location = useLocation()
  return <output data-testid="where">{location.pathname + location.search + location.hash}</output>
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
        </Routes>
      </MemoryRouter>,
    ),
  )
  await idle()
  await idle()
}

async function hide(): Promise<void> {
  await act(async () => root.unmount())
  box.remove()
}

const where = () => box.querySelector('[data-testid="where"]')!.textContent
const heading = () => box.querySelector('h1')?.textContent
const area = () => box.querySelector<HTMLElement>('[data-testid^="settings-area-"]')
/** The cards of the area, not the boxes inside a card. */
const cards = () =>
  [...(area()?.querySelectorAll('[data-card]') ?? [])].filter((card) => !card.parentElement?.closest('[data-card]')).map((card) => card.getAttribute('data-card'))

beforeEach(async () => {
  await changeLanguage('de', false)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      const url = String(input)
      const body = url.startsWith('/api/connect/admin')
        ? { connections: true, partners: ['nextasks'], addresses: { nextasks: '' }, local: false }
        : url.startsWith('/api/connections/interfaces')
          ? { api: true, mcp: true, programs: true }
          : url.startsWith('/api/connections/mcp/admin')
            ? { programs: true, max_level: 'write', blocked_tools: [], levels: ['read', 'write'], tools: [] }
            : {}
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Server › Verbindungen (E67)', () => {
  it('holds "Andere nex-Apps", "Immich", then "Schnittstellen", under the kit title and line, with every switch of both', async () => {
    await show('/settings/server-connections')
    expect(where()).toBe('/settings/server-connections')
    const words = areaText(NEXUI_TEXTS.de, 'server-connections', { app: 'nexdiary' })!
    expect(heading()).toBe(words.title)
    expect(heading()).toBe('Verbindungen')
    expect(area()!.textContent).toContain(words.text)
    expect(box.querySelector('a[aria-current="page"]')?.getAttribute('href')).toBe('/settings/server-connections')
    expect(cards()).toEqual(['nex-apps', 'immich', 'interfaces'])
    const text = area()!.textContent
    for (const name of ['Verbindungen mit anderen nex-Apps', 'Verbindungen ins eigene Netz', 'Adresse von nextasks', 'Programmschnittstelle (API) für Mitglieder', 'MCP-Zugang']) {
      expect(text).toContain(name)
    }
    for (const id of ['connections-switch', 'interfaces-api', 'interfaces-mcp']) {
      expect(area()!.querySelector(`[data-testid="${id}"] input[type="checkbox"], input[type="checkbox"][data-testid="${id}"]`), id).not.toBeNull()
    }
    expect(area()!.querySelectorAll('input[type="checkbox"]').length).toBeGreaterThanOrEqual(4)
    // The MCP settings stay under the switch "MCP-Zugang".
    expect(area()!.querySelector('[data-testid="mcp-operator"]')).not.toBeNull()
    await hide()
  })

  it('leads the addresses of before to the new area, with their anchor', async () => {
    for (const anchor of ['#nex-apps', '#interfaces']) {
      await show(`/settings/general${anchor}`)
      expect(where()).toBe(`/settings/server-connections${anchor}`)
      expect(cards()).toEqual(['nex-apps', 'immich', 'interfaces'])
      await hide()
    }
    expect(resolveArea('general', 'operator', '?x=1', '#nex-apps')).toEqual({ redirect: '/settings/server-connections?x=1#nex-apps' })
    // The area Server › Immich of before (0.12.0 to 0.14.0): its card stands here since 0.15.0 (the module immich).
    expect(resolveArea('immich', 'operator', '', '')).toEqual({ redirect: '/settings/server-connections#immich' })
    expect(resolveArea('immich', 'member', '', '')).toEqual({ redirect: '/settings' })
    expect(resolveArea('general', 'operator', '', '#limits')).toEqual({ area: 'general' })
    // A member opens no server area, the moved cards neither.
    expect(resolveArea('general', 'member', '', '#nex-apps')).toEqual({ redirect: '/settings' })
    expect(resolveArea('server-connections', 'member', '')).toEqual({ redirect: '/settings' })
  })

  it('leaves General without the two cards', async () => {
    await show('/settings/general')
    expect(where()).toBe('/settings/general')
    expect(cards()).toEqual(['AttachmentsCard', 'PushServerCard', 'LanguagesArea'])
    expect(area()!.querySelector('#nex-apps, #interfaces')).toBeNull()
    expect(area()!.textContent).not.toContain('Schnittstellen')
    expect(area()!.textContent).not.toContain('andere nex-Apps')
    await hide()
  })
})
