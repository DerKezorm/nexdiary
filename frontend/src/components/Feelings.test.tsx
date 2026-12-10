/**
 * Feelings to name: the picker with its four fields, the pill of a named feeling (only a pill on a locked day), and the
 * small line of the day's feelings in the order they were written.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'

import '../i18n'
import { changeLanguage } from '../i18n'
import { FEELINGS, fieldOf } from '../lib/feelings'
import { DayFeeling, FeelingButton, FeelingPicker, FeelingTimeline } from './Feelings'

let root: Root | null = null
let box: HTMLDivElement

function show(element: React.ReactNode): void {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  const made = createRoot(box)
  root = made
  act(() => made.render(element))
}

beforeEach(async () => {
  await changeLanguage('de', false)
})

afterEach(() => {
  const shown = root
  if (shown) act(() => shown.unmount())
  root = null
  box?.remove()
})

/** Draws something else into the same box. */
const again = (element: React.ReactNode) => act(() => root?.render(element))

const buttons = () => [...document.querySelectorAll<HTMLButtonElement>('button')]
const button = (name: string) => buttons().find((item) => item.textContent?.trim() === name || item.getAttribute('aria-label') === name)

describe('the list', () => {
  it('knows the four fields and none of the words twice', () => {
    expect(Object.keys(FEELINGS).sort()).toEqual(['high_pleasant', 'high_unpleasant', 'low_pleasant', 'low_unpleasant'])
    const all = Object.values(FEELINGS).flat()
    expect(new Set(all).size).toBe(all.length)
    expect(fieldOf('calm')).toBe('low_pleasant')
    expect(fieldOf('stressed')).toBe('high_unpleasant')
    // A word of a newer server, and none.
    expect(fieldOf('serene_new')).toBeNull()
    expect(fieldOf(null)).toBeNull()
  })
})

describe('the picker', () => {
  it('shows every word in its field and gives the one chosen, then closes', () => {
    const onChoose = vi.fn()
    const onClose = vi.fn()
    show(<FeelingPicker title="Wie fühlst du dich gerade?" value={null} onChoose={onChoose} onClose={onClose} />)
    const fields = [...document.querySelectorAll('section')]
    expect(fields.map((field) => field.getAttribute('aria-label'))).toEqual(['Unter Strom', 'Voller Schwung', 'Gedämpft', 'Im Reinen'])
    expect(document.querySelectorAll('section button[aria-pressed]')).toHaveLength(Object.values(FEELINGS).flat().length)
    // No word is taken back while none is named.
    expect(button('Kein Gefühl')).toBeUndefined()
    act(() => button('gelassen')?.click())
    expect(onChoose).toHaveBeenCalledWith('at_peace')
    expect(onClose).toHaveBeenCalled()
  })

  it('marks the named feeling and takes it back with "Kein Gefühl"', () => {
    const onChoose = vi.fn()
    show(<FeelingPicker title="Gefühl" value="tired" onChoose={onChoose} onClose={() => undefined} />)
    expect(button('müde')?.getAttribute('aria-pressed')).toBe('true')
    expect(button('erschöpft')?.getAttribute('aria-pressed')).toBe('false')
    act(() => button('Kein Gefühl')?.click())
    expect(onChoose).toHaveBeenCalledWith(null)
  })

  it('speaks English and, until its words come, French with the English words', async () => {
    await changeLanguage('en', false)
    show(<FeelingPicker title="Feeling" value={null} onChoose={() => undefined} onClose={() => undefined} />)
    expect(button('at peace')).toBeDefined()
    expect(document.body.textContent).toContain('Upbeat')
    const first = root
    if (first) act(() => first.unmount())
    box.remove()
    await changeLanguage('fr', false)
    show(<FeelingPicker title="Émotion" value={null} onChoose={() => undefined} onClose={() => undefined} />)
    expect(button('at peace')).toBeDefined()
    expect(document.body.textContent).toContain('Plein d')
  })
})

describe('the button', () => {
  it('names a feeling while none is, and shows the named one as a pill that changes it', () => {
    const onChoose = vi.fn()
    show(<FeelingButton value={null} onChoose={onChoose} title="Gefühl des Tages" />)
    act(() => button('Gefühl benennen')?.click())
    expect(document.querySelector('[role="dialog"]')?.getAttribute('aria-label')).toBe('Gefühl des Tages')
    act(() => button('dankbar')?.click())
    expect(onChoose).toHaveBeenCalledWith('grateful')
    expect(document.querySelector('[role="dialog"]')).toBeNull()

    again(<FeelingButton value="grateful" onChoose={onChoose} title="Gefühl des Tages" />)
    expect(box.textContent).toBe('dankbar')
    act(() => button('Gefühl ändern: dankbar')?.click())
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
  })

  it('is only a pill on a locked day, and nothing without a feeling', () => {
    show(<FeelingButton value="proud" onChoose={() => undefined} title="x" locked />)
    expect(box.textContent).toBe('stolz')
    expect(box.querySelector('button')).toBeNull()
    again(<FeelingButton value={null} onChoose={() => undefined} title="x" locked />)
    expect(box.innerHTML).toBe('')
  })
})

describe('the line of the day', () => {
  const notes = [
    { created_at: '2026-10-05T07:10:00Z', feeling: 'tired' },
    { created_at: '2026-10-05T09:00:00Z', feeling: null },
    { created_at: '2026-10-05T12:30:00Z', feeling: 'serene_new' },
    { created_at: '2026-10-05T18:45:00Z', feeling: 'content' },
  ]

  it('shows the feelings of the notes in their order with their times, and skips the rest', () => {
    show(<FeelingTimeline notes={notes} timeZone="Europe/Berlin" />)
    const marks = [...box.querySelectorAll('li')].map((item) => item.textContent)
    expect(marks).toEqual(['09:10müde', '20:45zufrieden'])
  })

  it('is not there while no note has a feeling', () => {
    show(<FeelingTimeline notes={[notes[1]]} />)
    expect(box.innerHTML).toBe('')
  })

  it('stands under the feeling of the day; a locked day without any shows nothing', () => {
    show(<DayFeeling feeling="relieved" notes={notes} onChoose={() => undefined} timeZone="Europe/Berlin" />)
    expect(box.textContent).toContain('Gefühl des Tages')
    expect(box.textContent).toContain('erleichtert')
    expect(box.textContent).toContain('Im Lauf des Tages')
    again(<DayFeeling feeling={null} notes={[notes[1]]} onChoose={() => undefined} locked />)
    expect(box.innerHTML).toBe('')
  })
})
