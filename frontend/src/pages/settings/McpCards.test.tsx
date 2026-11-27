/**
 * nexdiary's card "KI-Werkzeuge (MCP)" (My account › Connections, place 6): the module's card with nexdiary's sentence on
 * what a program gets to see, "Rechte je Werkzeug" per key with nexdiary's words, the requests that wait with a link to
 * their page; and the operator's settings under the switch "MCP-Zugang" (Server › Connections › Schnittstellen). Every
 * request names its tab.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import '../../i18n'
import { changeLanguage } from '../../i18n'
import { idle } from '../../test/wait'
import { Interfaces } from './KeysCards'
import { ConnectionTools } from './McpCards'

const MCP_KEY = {
  id: 1000000000001, kind: 'mcp', name: 'Notebook', right: 'read', options: { entries: false }, areas: null,
  prefix: 'nxdm_Abcd', created_at: '2026-11-20T09:00:00+00:00', last_used_at: null, expires_at: null, expired: false,
  expiring: false, blocked: false, legacy: null, program: false,
}
const KIND = {
  prefix: 'nxdm_', creatable: true, editable: true, rights: ['read', 'write'], default_right: 'read', options: ['entries'],
  areas: null, areas_required: false, expiry_days: [30, 90, 365, null], default_days: null, default_days_by_right: {},
  max_keys: 20, count: 1, name_max: 100,
}
const LISTING = {
  app: 'nexdiary', api: true, mcp: true, programs: true, api_path: '/api/v1', mcp_path: '/api/mcp', keys_wait: false,
  warn_days: 7, address: 'https://diary.example.com', ai_allowed: true,
  kinds: [{ ...KIND, id: 'api', prefix: 'nxa_', rights: ['read'], options: [] }, { ...KIND, id: 'mcp' }],
  keys: [MCP_KEY],
}
const WAITING = [{
  id: 7, key_id: MCP_KEY.id, key_name: 'Notebook', tool: 'add_note', arguments: { text: 'Hallo' }, summary: 'Add a note for today',
  dangerous: false, status: 'waiting', created_at: '2026-11-25T09:00:00+00:00', expires_at: '2026-11-26T09:00:00+00:00',
  decided_at: null, decided_by: null, result: null,
}]

let calls: { url: string; method: string; tab: string | null }[] = []
let root: Root
let box: HTMLDivElement

function serve(): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = String(input)
      calls.push({ url, method: init?.method ?? 'GET', tab: new Headers(init?.headers).get('X-Nexdiary-Client') })
      const body = url.startsWith('/api/connections/keys')
        ? LISTING
        : url.startsWith('/api/connections/mcp/requests')
          ? WAITING
          : url.startsWith('/api/connections/mcp/admin')
            ? { programs: true, max_level: 'write', blocked_tools: [], levels: ['read', 'write'], tools: [] }
            : url.startsWith('/api/connections/interfaces')
              ? { api: true, mcp: true, programs: true }
              : {}
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
}

async function show(element: React.ReactNode): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => root.render(<MemoryRouter>{element}</MemoryRouter>))
  await idle()
}

beforeEach(async () => {
  await changeLanguage('de', false)
  serve()
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  vi.unstubAllGlobals()
})

it('says what a program gets to see, offers rights per tool and lists what waits', async () => {
  await show(<ConnectionTools />)
  expect(box.querySelector('[data-testid="mcp-sees"]')!.textContent).toContain('unverschlüsselt')
  expect(box.querySelector('[data-testid="mcp-sees"]')!.textContent).toContain('Zeitkapseln')
  expect(box.textContent).toContain('Rechte je Werkzeug')
  expect(box.textContent).toContain('Notiz anlegen')
  const waiting = box.querySelector('[data-testid="pending-requests"]')!
  expect(waiting.textContent).toContain('Notiz anlegen')
  expect(waiting.textContent).toContain('Erlauben')
  expect(calls.every((call) => call.tab?.startsWith('tab-'))).toBe(true)
})

it('puts the operator\'s settings of the AI tools under the switch MCP access', async () => {
  await show(<Interfaces />)
  expect(box.querySelector('[data-testid="mcp-operator"]')).not.toBeNull()
  expect(calls.some((call) => call.url.startsWith('/api/connections/mcp/admin'))).toBe(true)
})
