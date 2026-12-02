/** "Diesen Tag teilen" through the shared module teilen: the day by its date, nexdiary's hint, the switches "Werte" and
 * "Notizen" per person, and what goes to the server for a tap. */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'

import '../i18n'
import { changeLanguage } from '../i18n'
import { ShareDialog } from './ShareDialog'
import { eventually, idle } from '../test/wait'

const AT = '/api/sharing/day/7-2026-10-04'
const sent: { method: string; url: string; body: unknown }[] = []

let root: Root
let box: HTMLDivElement

const person = (id: number, name: string) => ({ id, name, picture: null, letter: name.slice(0, 1), hue: 40 * id, color: null })
const BEN = person(2, 'Ben')
const MIA = person(3, 'Mia')

function sharing(rows: { person: ReturnType<typeof person>; options: Record<string, boolean> }[]) {
  return {
    thing: { kind: 'day', id: '7-2026-10-04', name: '4. Oktober 2026' },
    levels: ['read'],
    default_level: 'read',
    options: [
      { key: 'with_values', words: { de: 'Werte', en: 'Values' }, default: false },
      { key: 'with_notes', words: { de: 'Notizen', en: 'Notes' }, default: false },
    ],
    owner: person(7, 'Jule'),
    people: rows.map((row) => ({ ...row, level: 'read', since: null })),
    me: { id: 7, level: 'owner', operator: false, may_leave: false, leave_refused: 'share_owner' },
    guest: { offered: false, allowed: false, link: null },
  }
}

let rows: { person: ReturnType<typeof person>; options: Record<string, boolean> }[]

const json = (value: unknown) => new Response(JSON.stringify(value), { headers: { 'Content-Type': 'application/json' } })

beforeAll(async () => {
  await changeLanguage('de')
})

beforeEach(() => {
  sent.length = 0
  rows = [{ person: BEN, options: { with_values: false, with_notes: false } }]
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (url === '/api/sharing/people') return json({ people: [BEN, MIA] })
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      sent.push({ method, url, body })
      if (method === 'PUT') {
        const id = Number(url.split('/').pop())
        const given = (body as { options?: Record<string, boolean> }).options ?? {}
        const held = rows.find((row) => row.person.id === id)
        if (held) held.options = { ...held.options, ...given }
        else rows.push({ person: id === 2 ? BEN : MIA, options: { with_values: false, with_notes: false, ...given } })
      }
      return json(sharing(rows))
    }),
  )
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  vi.unstubAllGlobals()
})

async function show(coverFromNotes = false): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => {
    root.render(<ShareDialog owner={7} date="2026-10-04" coverFromNotes={coverFromNotes} onClose={() => undefined} />)
  })
  await idle()
}

const find = (id: string) => document.querySelector<HTMLElement>(`[data-testid="${id}"]`)

it('names the day by its date and says what the people see', async () => {
  await show()
  expect(sent[0]).toEqual({ method: 'GET', url: AT, body: undefined })
  expect(find('share-dialog')?.textContent).toContain('„4. Oktober 2026“ teilen')
  expect(find('share-hint')?.textContent).toContain('Werte und Notizen nur mit Haken')
  expect(find('share-hint')?.textContent).not.toContain('Titelbild')
  // One level only: no choice of a level, no invitation of new people.
  expect(find('share-level')).toBeNull()
  expect(find('share-invite')?.textContent).toContain('Einstellungen › Server › Konten')
})

it('adds that the cover from the notes is shown too', async () => {
  await show(true)
  expect(find('share-hint')?.textContent).toContain('Das Titelbild ist ein Foto aus deinen Notizen')
})

it('shares with a tapped person to read and sets the values of one person alone', async () => {
  await show()
  const options = find('share-row-options')!
  expect(options.textContent).toContain('Werte')
  expect(options.textContent).toContain('Notizen')
  await act(async () => (options.querySelector('[data-testid="share-option-with_values"]') as HTMLElement).click())
  await eventually(() => expect(sent.filter((call) => call.method === 'PUT')).toEqual([{ method: 'PUT', url: `${AT}/people/2`, body: { level: 'read', options: { with_values: true } } }]), 'the switch being sent')
  await eventually(() => expect((find('share-option-with_values') as HTMLInputElement).checked).toBe(true), 'the switch on')
  const mia = [...document.querySelectorAll<HTMLButtonElement>('[data-testid="share-person"]')].find((tile) => tile.textContent?.includes('Mia'))!
  await act(async () => mia.click())
  await eventually(() => expect(sent.filter((call) => call.method === 'PUT').slice(-1)).toEqual([{ method: 'PUT', url: `${AT}/people/3`, body: { level: 'read' } }]), 'the share being sent')
  await eventually(() => expect(document.querySelectorAll('[data-testid="share-row-options"]')).toHaveLength(2), 'Mia listed')
  const boxes = [...document.querySelectorAll<HTMLInputElement>('[data-testid="share-option-with_values"]')].map((field) => field.checked)
  expect(boxes).toEqual([true, false])
})
