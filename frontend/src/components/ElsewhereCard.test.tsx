/**
 * The card "Aus deinen anderen Apps" in the writing view (Entwurf, module verbinden): shown only where nextime,
 * nextasks or nexfolk is connected; the events and tasks of the day; a partner that does not answer says so; a person
 * from nexfolk is handed to the page on a tap, with its id (the page puts the mention and the tag, V33).
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'

import '../i18n'
import { changeLanguage } from '../i18n'
import { idle } from '../test/wait'
import { ElsewhereCard, type Person } from './ElsewhereCard'

let day: unknown
let root: Root
let box: HTMLDivElement
let calls: string[] = []

function serve(): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      calls.push(url)
      const body = url.startsWith('/api/elsewhere/day') ? day : { nexfolk: { problem: null, items: [{ id: 'p1', name: 'Mia Muster' }] } }
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
}

async function show(onPerson: (person: Person) => void = () => undefined): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => root.render(<ElsewhereCard date="2026-10-06" onPerson={onPerson} />))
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
  vi.useRealTimers()
})

it('is not there while no other app is connected', async () => {
  day = { date: '2026-10-06', nextime: null, nextasks: null, nexfolk: false }
  await show()
  expect(box.querySelector('[data-testid="elsewhere"]')).toBeNull()
})

it('shows the events and the tasks done, and says when an app does not answer', async () => {
  day = {
    date: '2026-10-06',
    nextime: { problem: null, items: [{ title: 'Zahnarzt', start: '2026-10-06T08:00:00Z', end: '2026-10-06T09:00:00Z', all_day: false }] },
    nextasks: { problem: 'unreachable', items: [] },
    nexfolk: false,
  }
  await show()
  expect(box.querySelector('[data-elsewhere="nextime"]')!.textContent).toContain('Zahnarzt')
  expect(box.querySelector('[data-elsewhere="nextasks"]')!.textContent).toContain('nextasks ist gerade nicht erreichbar.')
  expect(box.querySelector('[data-elsewhere="nexfolk"]')).toBeNull()
  expect(calls).toEqual(['/api/elsewhere/day?date=2026-10-06'])
})

it('hands a person from nexfolk with the id of the contact to the page on a tap', async () => {
  day = { date: '2026-10-06', nextime: null, nextasks: null, nexfolk: true }
  const added: Person[] = []
  await show((person) => added.push(person))
  const field = box.querySelector<HTMLInputElement>('#elsewhere-people')!
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  await act(async () => {
    setter.call(field, 'Mia')
    field.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await act(async () => new Promise((resolve) => setTimeout(resolve, 300)))
  await idle()
  expect(calls).toContain('/api/elsewhere/people?q=Mia')
  const person = [...box.querySelectorAll('button')].find((button) => button.textContent === 'Mia Muster')!
  await act(async () => person.click())
  expect(added).toEqual([{ id: 'p1', name: 'Mia Muster' }])
  expect(box.querySelector('[data-person]'), 'the list is gone after the tap').toBeNull()
})
