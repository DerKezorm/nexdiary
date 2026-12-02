/**
 * nexdiary's side of the shared module immich (B32, B33): the card "Immich" under Mein Konto › Verbindungen with
 * nexdiary's own sentences (photos only, for days, notes and the text) and below it, only while connected, "Fotos des
 * Tages vorschlagen" kept in the profile; the dialog "Aus Immich" takes the chosen photos one after the other for the
 * day, a note or the text, and says what was refused in nexdiary's words (the way of an upload) or the module's
 * (Immich's own refusals); the photos of a day are not asked for while the suggestions are switched off.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import type { Photo, Profile } from '../api/client'
import '../i18n'
import { changeLanguage } from '../i18n'
import { useImmichDay } from '../state/immich'
import { immichAsset, immichState } from '../test/immich'
import { idle } from '../test/wait'
import { forgetImmich } from './api'
import { ImmichAccountCard } from './Cards'
import { DiaryImmichPicker } from './Picker'

const auth = {
  me: { id: 1, name: 'jule', display_name: 'Jule', role: 'member', profile: { timezone: 'Europe/Berlin', immich_suggest: true } as Partial<Profile> },
  setMe: vi.fn(),
}
vi.mock('../state/auth', () => ({ useAuth: () => auth }))

const FIRST = 'a1a1a1a1-0000-4000-8000-000000000001'
const SECOND = 'a2a2a2a2-0000-4000-8000-000000000002'
const THIRD = 'a3a3a3a3-0000-4000-8000-000000000003'
const photo = (id: string): Photo => ({ id, date: '2026-10-06', source: 'immich', width: 4, height: 3, created_at: '', on_note: false })

type Call = { method: string; url: string; body: Record<string, unknown> | undefined }
let calls: Call[] = []
let connected = true
/** What the server answers for taking each photo. */
let answers: Record<string, { status: number; body: unknown }> = {}

function serve(): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      const body = init?.body && typeof init.body === 'string' ? JSON.parse(init.body) : undefined
      calls.push({ method, url, body })
      const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
      if (url === '/api/immich') return json(immichState(connected))
      if (url.startsWith('/api/immich/timeline'))
        return json({ assets: [immichAsset(FIRST, '2026-10-06T08:00:00+00:00'), immichAsset(SECOND, '2026-10-05T08:00:00+00:00'), immichAsset(THIRD, '2026-10-04T08:00:00+00:00')], next: null })
      if (url === '/api/immich/albums') return json({ albums: [] })
      if (url.startsWith('/api/immich/day')) return json({ date: '2026-10-06', photos: [], more: false })
      const taken = url.match(/^\/api\/immich\/assets\/([^/]+)\/take$/)
      if (taken) {
        const answer = answers[taken[1]] ?? { status: 201, body: photo('f'.repeat(32)) }
        return json(answer.body, answer.status)
      }
      if (url === '/api/me/preferences' && method === 'PUT') return json({ ...auth.me.profile, ...body })
      return json([])
    }),
  )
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

const byTest = (id: string) => document.querySelector<HTMLElement>(`[data-testid="${id}"]`)
async function click(item: HTMLElement | null | undefined): Promise<void> {
  expect(item).toBeTruthy()
  await act(async () => item!.click())
  await idle()
}

beforeAll(() => {
  Element.prototype.scrollTo = vi.fn()
})

beforeEach(async () => {
  await changeLanguage('de', false)
  connected = true
  answers = {}
  auth.me.profile = { timezone: 'Europe/Berlin', immich_suggest: true }
  auth.setMe.mockClear()
  forgetImmich()
  serve()
})

afterEach(() => {
  act(() => root?.unmount())
  box?.remove()
  vi.unstubAllGlobals()
})

describe('the card under Mein Konto › Verbindungen', () => {
  it("speaks of photos for days, notes and the text, and switches the suggestions in the profile", async () => {
    await show(<ImmichAccountCard />)
    expect(box.textContent).toContain('Fotos aus deinem Immich zu Tagen, Notizen und in den Text nehmen.')
    expect(box.textContent).not.toContain('Videos')
    const suggest = box.querySelector<HTMLInputElement>('[data-testid="immich-suggest"] input[type="checkbox"], input[type="checkbox"][data-testid="immich-suggest"]')
    expect(suggest?.checked).toBe(true)
    await click(suggest)
    expect(calls.find((call) => call.method === 'PUT' && call.url === '/api/me/preferences')?.body).toEqual({ immich_suggest: false })
    expect(auth.setMe).toHaveBeenCalledWith(expect.objectContaining({ profile: expect.objectContaining({ immich_suggest: false }) }))
  })

  it('offers no suggestions to switch while Immich is not connected', async () => {
    connected = false
    await show(<ImmichAccountCard />)
    expect(box.querySelector('#immich-suggest')).toBeNull()
  })
})

describe('the dialog "Aus Immich"', () => {
  async function choose(...ids: string[]): Promise<void> {
    for (const id of ids) await click(byTest(`immich-asset-${id}`))
    await click(byTest('immich-take'))
  }

  it('takes several for the day in the order they were tapped and says what was refused in nexdiary’s words', async () => {
    answers[SECOND] = { status: 409, body: { detail: { code: 'too_many_photos', message: 'x', max: 100 } } }
    const taken = vi.fn()
    const refused = vi.fn()
    await show(<DiaryImmichPicker target={{ date: '2026-10-06' }} onTaken={taken} onRefused={refused} onClose={() => undefined} />)
    expect(byTest('immich-copies')?.textContent).toBe('Wird als Foto dieses Tages kopiert, so wie ein hochgeladenes.')
    // "Zu diesem Tag" jumps to the day the photos are for (immich 0.1.3, B36).
    await click(byTest('immich-this-day'))
    expect(calls.some((call) => call.url.startsWith('/api/immich/timeline?') && call.url.includes('until=2026-10-06'))).toBe(true)
    await choose(THIRD, SECOND, FIRST)
    const takes = calls.filter((call) => call.url.endsWith('/take'))
    expect(takes.map((call) => call.url)).toEqual([THIRD, SECOND, FIRST].map((id) => `/api/immich/assets/${id}/take`))
    expect(takes.every((call) => JSON.stringify(call.body) === JSON.stringify({ form: 'original', target: { note: false, text: false, date: '2026-10-06' } }))).toBe(true)
    expect(taken).toHaveBeenCalledWith([photo('f'.repeat(32)), photo('f'.repeat(32))])
    expect(refused).toHaveBeenCalledWith('„IMG_0001.JPG“ kam nicht aus Immich: An diesem Tag stehen schon 100 Fotos. Mehr gehen nicht.')
  })

  it('says a refusal of Immich itself in the module’s words', async () => {
    answers[FIRST] = { status: 413, body: { detail: { code: 'immich_over_limit', message: 'x', size: 30 * 1024 * 1024, limit: 20 * 1024 * 1024 } } }
    const refused = vi.fn()
    await show(<DiaryImmichPicker target={{ date: '2026-10-06', note: true }} single onTaken={() => undefined} onRefused={refused} onClose={() => undefined} />)
    expect(byTest('immich-copies')?.textContent).toBe('Wird für deine Notiz kopiert, so wie ein hochgeladenes.')
    await choose(FIRST)
    expect(calls.find((call) => call.url.endsWith('/take'))?.body).toEqual({ form: 'original', target: { note: true, text: false, date: '2026-10-06' } })
    expect(refused.mock.calls[0][0]).toMatch(/^„IMG_0001\.JPG“ kam nicht aus Immich: 30(,0)? MB ist größer als erlaubt \(20(,0)? MB\)\.$/)
  })

  it('shows nothing while Immich is not connected', async () => {
    connected = false
    await show(<DiaryImmichPicker target={{ date: '2026-10-06' }} onTaken={() => undefined} onClose={() => undefined} />)
    expect(document.querySelector('[role=dialog]')).toBeNull()
  })
})

describe('the photos of a day', () => {
  function Day({ date }: { date: string }) {
    const day = useImmichDay(date, true)
    return <p data-testid="day">{day.photos === null ? 'none' : String(day.photos.length)}</p>
  }

  it('are asked for only with the suggestions switched on', async () => {
    await show(<Day date="2026-10-06" />)
    expect(calls.some((call) => call.url.startsWith('/api/immich/day?'))).toBe(true)
    act(() => root.unmount())
    box.remove()
    calls = []
    auth.me.profile = { timezone: 'Europe/Berlin', immich_suggest: false }
    await show(<Day date="2026-10-06" />)
    expect(calls.some((call) => call.url.startsWith('/api/immich/day'))).toBe(false)
    expect(byTest('day')?.textContent).toBe('none')
  })
})
