/**
 * nexdiary's part around the cards of the other nex apps (My account › Connections, place 3, the shared module verbinden
 * 0.1.8): only the operator gets "Einrichten" (to Server › Connections) and "Von Hand verbinden" for a partner not set up on
 * this server (V42, V46); a member reads that the operator sets it up. Which of the two comes from nexdiary's account.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import '../../i18n'
import type { Me } from '../../api/client'
import { changeLanguage } from '../../i18n'
import { idle } from '../../test/wait'
import { OPERATOR_PAGE, type PartnerView } from '../../vendor/nexverbinden'
import { OtherApps } from './VerbindenParts'

let me: Partial<Me> = { role: 'member' }
vi.mock('../../state/auth', () => ({ useAuth: () => ({ me }) }))

const NOT_SET_UP: PartnerView = {
  partner: 'nextime',
  state: 'none',
  address: '',
  address_from_operator: false,
  set_up: false,
  host: '',
  uses: ['calendars.read'],
  grants: [],
  uses_levels: { 'calendars.read': 'read' },
  grants_levels: {},
  account: null,
  since: null,
  ok_at: null,
  used_at: null,
  stale_since: null,
  problem: null,
  areas_used: null,
  areas_granted: null,
  legacy: null,
  version: null,
  areas_choice: [],
}

let root: Root
let box: HTMLDivElement

async function show(): Promise<void> {
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => root.render(<MemoryRouter>{<OtherApps />}</MemoryRouter>))
  await idle()
}

function byTest(id: string): HTMLElement | null {
  return box.querySelector(`[data-testid="${id}"]`)
}

async function open(): Promise<void> {
  const head = box.querySelector('[data-testid="connections-area"] button[aria-expanded]') as HTMLButtonElement | null
  if (head && head.getAttribute('aria-expanded') === 'false') await act(async () => head.click())
  await idle()
}

beforeEach(async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  await changeLanguage('de', false)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string) => {
      const body = String(input).startsWith('/api/connect/partners') ? [NOT_SET_UP] : {}
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  vi.unstubAllGlobals()
})

it('gives the operator the way to set a partner up, and a member only the sentence', async () => {
  me = { role: 'operator' }
  await show()
  await open()
  expect(byTest('connection-not-set-up')?.textContent).toContain('Trag die Adresse von nextime')
  expect(byTest('connection-set-up')?.getAttribute('href')).toBe(OPERATOR_PAGE)
  act(() => root.unmount())
  box.remove()

  me = { role: 'member' }
  await show()
  await open()
  expect(byTest('connection-not-set-up')?.textContent).toContain('Der Betreiber trägt die Adresse')
  expect(byTest('connection-set-up')).toBeNull()
  expect(byTest('connection-manual')).toBeNull()
})
