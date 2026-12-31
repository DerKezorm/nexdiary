/**
 * The notes of a day, wherever they are listed (issue 13): deleted one by one or all at once, and moved to any day, on
 * the reading page and the writing page of a past day as on "Today" and in the quick note. Nothing goes without a
 * question that says how many notes go and that the entry stays. On a locked day nothing is offered.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'

import '../i18n'
import { changeLanguage } from '../i18n'
import { todayIn } from '../lib/dates'
import { eventually, idle, until } from '../test/wait'
import { EntryPage } from './EntryPage'
import { QuickPage } from './QuickPage'
import { TodayPage } from './TodayPage'
import WritePage from './WritePage'

const me = { id: 1, name: 'jule', display_name: 'Jule', sign_in: 'password', profile: { mode: 'light', layout: 'page', journal: 'blog', timezone: 'Europe/Berlin' } }
vi.mock('../state/auth', () => ({ useAuth: () => ({ me }) }))

const DATE = '2026-03-04'
const PHOTO = 'c'.repeat(32)
type Call = { method: string; url: string; body?: Record<string, unknown> }
let calls: Call[] = []
let notes: Record<string, unknown>[] = []
let day: Record<string, unknown> | null = null
let refuse: string | null = null

const note = (n: number, extra: Record<string, unknown> = {}) => ({ id: `a0000000-0000-4000-8000-00000000000${n}`, date: DATE, text: `Notiz ${n}`, prompt: null, prompt_id: null, photo_id: null, feeling: null, unreadable: false, created_at: `2026-03-04T0${n}:00:00+00:00`, updated_at: null, ...extra })
const page = (extra: Record<string, unknown> = {}) => ({ date: DATE, title: 'Kastanien', text: 'Ein langer Tag.', tags: [], values: {}, cover: 'illu:baum.abend.herbst', cover_chosen: true, written_by: 'self', words: 3, revision: 2, locked: false, locked_at: null, created_at: '', updated_at: '', ...extra })

function serve(): void {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      calls.push({ method, url, body })
      const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
      const single = /^\/api\/notes\/([^/]+)$/.exec(url)?.[1]
      const moving = /^\/api\/notes\/([^/]+)\/move$/.exec(url)?.[1]
      if (method !== 'GET' && refuse && url.startsWith('/api/notes/')) return json({ detail: { code: refuse, message: 'x' } }, 409)
      if (url === '/api/notes/delete') {
        notes = notes.filter((item) => !(body.ids as string[]).includes(String(item.id)))
        return json({ deleted: body.ids })
      }
      if (single && method === 'DELETE') {
        notes = notes.filter((item) => item.id !== single)
        return new Response(null, { status: 204 })
      }
      if (moving) {
        const moved = { ...notes.find((item) => item.id === moving), date: body.date ?? '2026-03-03' }
        notes = notes.filter((item) => item.id !== moving)
        return json(moved)
      }
      if (url.startsWith('/api/notes')) return json(notes)
      if (url === `/api/days/${DATE}/draft`) return json(method === 'PUT' ? { ...body, updated_at: '2026-03-04T17:30:00+00:00' } : null)
      if (url === `/api/days/${DATE}/shares`) return json({ date: DATE, people: [], with_values: false, with_notes: false })
      if (url === `/api/days/${DATE}`) return day ? json(day) : json({ detail: { code: 'not_found', message: 'x' } }, 404)
      if (url === '/api/today') return json({ date: DATE, notes, day, values: [], streak: 0, photos: [], night: { active: false }, catch_up: { count: 0, days: [] } })
      if (url === '/api/journal' && method === 'POST') return json({ days: [], more: false })
      if (url.startsWith('/api/family') || url === '/api/ai' || url === '/api/templates') return json(null)
      return json([])
    }),
  )
}

function Notice() {
  return <p data-notice>{(useLocation().state as { notice?: string } | null)?.notice}</p>
}

let root: Root
let box: HTMLDivElement

async function open(path: string): Promise<void> {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () =>
    root.render(
      <MemoryRouter initialEntries={[path]}>
        <Notice />
        <Routes>
          <Route path="/" element={<TodayPage />} />
          <Route path="/schnell" element={<QuickPage />} />
          <Route path="/tag/:date" element={<EntryPage />} />
          <Route path="/tag/:date/schreiben" element={<WritePage />} />
        </Routes>
      </MemoryRouter>,
    ),
  )
  await idle()
}

const all = (name: string, within: ParentNode = document) => [...within.querySelectorAll<HTMLButtonElement>('button')].filter((item) => item.textContent?.trim() === name || item.getAttribute('aria-label') === name)
const press = async (found: HTMLButtonElement | undefined) => {
  expect(found).toBeDefined()
  await act(async () => found!.click())
}
const dialog = () => document.querySelector<HTMLElement>('[role=dialog]')
const notice = () => box.querySelector('[data-notice]')?.textContent
const writes = () => calls.filter((call) => call.method !== 'GET' && call.url.startsWith('/api/notes/'))

beforeEach(async () => {
  await changeLanguage('de', false)
  me.profile.layout = 'page'
  notes = [note(1), note(2), note(3)]
  day = page()
  refuse = null
  // jsdom has none; the quick note keeps the newest note in view.
  Element.prototype.scrollTo ??= () => undefined
  serve()
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  vi.unstubAllGlobals()
})

describe('the reading page of a past day', () => {
  const unfold = async () => press(all('Deine Notizen von dem Tag')[0])

  it('deletes one note after the question, which says that the entry stays', async () => {
    await open(`/tag/${DATE}`)
    await unfold()
    expect(all('Notiz löschen')).toHaveLength(3)
    await press(all('Notiz löschen')[1])
    expect(dialog()!.getAttribute('aria-label')).toBe('Notiz löschen?')
    expect(dialog()!.textContent).toContain('Dein Tagebucheintrag bleibt, wie er ist')
    expect(dialog()!.textContent).not.toContain('Foto an der Notiz')
    expect(writes()).toEqual([])
    await press(all('Abbrechen', dialog()!)[0])
    expect(dialog()).toBeNull()
    expect(writes()).toEqual([])
    await press(all('Notiz löschen')[1])
    await press(all('Löschen', dialog()!)[0])
    await until(() => notice() === 'Notiz gelöscht.', 'the word that it is gone')
    expect(writes()).toEqual([{ method: 'DELETE', url: `/api/notes/${note(2).id}`, body: undefined }])
    await eventually(() => expect(box.textContent).not.toContain('Notiz 2'))
    expect(box.textContent).toContain('Notiz 1')
    expect(box.textContent).toContain('Ein langer Tag.')
  })

  it('deletes all notes in one go, the ones the question counted', async () => {
    notes = [note(1, { photo_id: PHOTO }), note(2), note(3)]
    await open(`/tag/${DATE}`)
    await unfold()
    await press(all('Alle Notizen löschen')[0])
    expect(dialog()!.getAttribute('aria-label')).toBe('3 Notizen löschen?')
    expect(dialog()!.textContent).toContain('Die 3 Notizen dieses Tages')
    expect(dialog()!.textContent).toContain('Das Foto an der Notiz geht mit.')
    // One more from the phone while the question is open: it was not counted and stays.
    notes = [...notes, note(4)]
    await press(all('Löschen', dialog()!)[0])
    await until(() => notice() === '3 Notizen gelöscht.', 'the word that they are gone')
    expect(writes()).toEqual([{ method: 'POST', url: '/api/notes/delete', body: { date: DATE, ids: [note(1).id, note(2).id, note(3).id] } }])
    await until(() => box.textContent?.includes('Notiz 4'), 'the note that came meanwhile')
    expect(box.textContent).toContain('Ein langer Tag.')
    // A single one has its own button.
    expect(all('Alle Notizen löschen')).toEqual([])
  })

  it('moves a note to a day of one’s choice, up to today', async () => {
    await open(`/tag/${DATE}`)
    await unfold()
    await press(all('Mehr zur Notiz')[0])
    await press(all('Auf einen anderen Tag verschieben')[0])
    const field = dialog()!.querySelector<HTMLInputElement>('input[type=date]')!
    const today = todayIn('Europe/Berlin')
    expect([field.value, field.max]).toEqual([today, today])
    const choose = (value: string) =>
      act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, value)
        field.dispatchEvent(new Event('input', { bubbles: true }))
      })
    await choose(DATE)
    expect(all('Verschieben', dialog()!)[0].disabled).toBe(true)
    await choose('2026-02-11')
    await press(all('Verschieben', dialog()!)[0])
    await until(() => notice()?.includes('11. Februar'), 'where the note went')
    expect(writes()).toEqual([{ method: 'POST', url: `/api/notes/${note(1).id}/move`, body: { date: '2026-02-11' } }])
    await eventually(() => expect(box.textContent).not.toContain('Notiz 1'))
  })

  it('says a refusal in the dialog and keeps the note', async () => {
    refuse = 'day_locked'
    await open(`/tag/${DATE}`)
    await unfold()
    await press(all('Notiz löschen')[0])
    await press(all('Löschen', dialog()!)[0])
    await until(() => dialog()?.querySelector('[role=alert]')?.textContent, 'the reason')
    expect(all('Löschen', dialog()!)[0].disabled).toBe(false)
    expect(box.textContent).toContain('Notiz 1')
  })

  it('offers nothing on a locked day', async () => {
    day = page({ locked: true, locked_at: '2026-03-05T10:00:00+00:00' })
    await open(`/tag/${DATE}`)
    await unfold()
    expect(box.textContent).toContain('Notiz 1')
    for (const name of ['Notiz löschen', 'Mehr zur Notiz', 'Alle Notizen löschen']) expect(all(name)).toEqual([])
  })
})

describe('the writing page of a past day', () => {
  it('deletes all notes and leaves the writing, which the server has before', async () => {
    day = null
    await open(`/tag/${DATE}/schreiben`)
    const title = await until(() => box.querySelector<HTMLTextAreaElement>('textarea'), 'the title')
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(title, 'Mein Tag')
      title.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await press(all('Alle Notizen löschen')[0])
    expect(dialog()!.textContent).toContain('Dein Tagebucheintrag bleibt, wie er ist')
    await press(all('Löschen', dialog()!)[0])
    await until(() => notice() === '3 Notizen gelöscht.', 'the word that they are gone')
    const order = calls.filter((call) => call.method !== 'GET').map((call) => `${call.method} ${call.url}`)
    expect(order).toEqual([`PUT /api/days/${DATE}/draft`, 'POST /api/notes/delete'])
    expect(box.textContent).toContain('Keine Notizen an diesem Tag.')
    expect(title.value).toBe('Mein Tag')
  })
})

describe('today and the quick note', () => {
  it.each(['page', 'columns', 'chat'])('shows what can be done with a note without waiting for the pointer, and deletes all notes at once, layout %s', async (layout) => {
    me.profile.layout = layout
    await open('/')
    for (const name of ['Mehr zur Notiz', 'Notiz löschen']) {
      expect(all(name)).toHaveLength(3)
      for (const item of all(name)) expect(item.className).not.toContain('opacity-0')
    }
    await press(all('Alle Notizen löschen')[0])
    expect(dialog()!.textContent).toContain('3 Notizen löschen?')
    expect(writes()).toEqual([])
    await press(all('Löschen', dialog()!)[0])
    await eventually(() => expect(box.textContent).not.toContain('Notiz 1'))
    expect(writes()).toEqual([{ method: 'POST', url: '/api/notes/delete', body: { date: DATE, ids: [1, 2, 3].map((n) => note(n).id) } }])
    expect(all('Alle Notizen löschen')).toHaveLength(0)
  })

  it('offers nothing on a locked today, nor all of them for a single note', async () => {
    day = page({ locked: true, locked_at: '2026-03-04T18:00:00+00:00' })
    await open('/')
    expect(box.textContent).toContain('Notiz 1')
    expect([...all('Alle Notizen löschen'), ...all('Notiz löschen'), ...all('Mehr zur Notiz')]).toHaveLength(0)
    act(() => root.unmount())
    box.remove()
    day = page()
    notes = [note(1)]
    await open('/')
    expect(all('Notiz löschen')).toHaveLength(1)
    expect(all('Alle Notizen löschen')).toHaveLength(0)
  })

  it('ask before a note goes', async () => {
    day = null
    await open('/')
    await press(all('Notiz löschen')[0])
    expect(dialog()!.textContent).toContain('Fotos, Anhänge, Werte und das Gefühl des Tages bleiben.')
    expect(dialog()!.textContent).not.toContain('Tagebucheintrag')
    expect(writes()).toEqual([])
    await press(all('Löschen', dialog()!)[0])
    await eventually(() => expect(box.textContent).not.toContain('Notiz 1'))
    act(() => root.unmount())
    box.remove()
    await open('/schnell')
    await press(all('Notiz löschen')[0])
    expect(writes()).toHaveLength(1)
    await press(all('Löschen', dialog()!)[0])
    await eventually(() => expect(box.textContent).not.toContain('Notiz 2'))
    expect(writes().map((call) => call.method)).toEqual(['DELETE', 'DELETE'])
  })
})
