/**
 * The dialog of nexdiary and the kit's search field (ui 1.5.0): Escape in a search field with words empties the field
 * and the dialog stays; on an empty field Escape closes the dialog as before. The picker of a cover is such a dialog.
 */
import { act, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'

import { CoverPicker } from '../covers/Cover'
import '../i18n'
import { changeLanguage } from '../i18n'
import { SearchField } from '../vendor/nexui'
import { Dialog } from './Dialog'

let box: HTMLDivElement
let root: Root

beforeEach(async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  await changeLanguage('de')
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
})

function type(field: HTMLInputElement, words: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, words)
    field.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

function escape(field: HTMLInputElement) {
  act(() => void field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })))
}

function Searching({ onClose }: { onClose: () => void }) {
  const [words, setWords] = useState('')
  return (
    <Dialog title="Suche" onClose={onClose}>
      <SearchField value={words} onValue={setWords} label="Suchen" testId="search" />
    </Dialog>
  )
}

describe('a dialog with a search field', () => {
  it('Escape empties the field with words first and closes the dialog only on an empty one', () => {
    const closed: string[] = []
    act(() => root.render(<Searching onClose={() => closed.push('closed')} />))
    const field = box.querySelector<HTMLInputElement>('[data-testid="search"]')!
    type(field, 'Strand')
    escape(field)
    expect(field.value).toBe('')
    expect(closed).toEqual([])
    escape(field)
    expect(closed).toEqual(['closed'])
  })

  it('still closes at once on Escape from anywhere else in it', () => {
    const closed: string[] = []
    act(() => root.render(<Dialog title="Frage" onClose={() => closed.push('closed')}><input data-testid="plain" defaultValue="Worte" /></Dialog>))
    escape(box.querySelector<HTMLInputElement>('[data-testid="plain"]')!)
    expect(closed).toEqual(['closed'])
  })

  it('lets the search of the cover picker empty itself, then Escape closes the picker', () => {
    const closed: string[] = []
    act(() =>
      root.render(
        <MemoryRouter>
          <CoverPicker date="2026-10-06" tags={[]} photos={[]} value="illu:baum.abend.herbst" onChange={() => undefined} onClose={() => closed.push('closed')} />
        </MemoryRouter>,
      ),
    )
    const field = box.querySelector<HTMLInputElement>('[data-testid="cover-search"]')!
    const count = () => field.closest('[data-part="search-field"]')!.textContent
    const all = count()
    type(field, 'Schnee')
    expect(count()).not.toBe(all)
    expect(box.querySelector('[data-part="search-clear"]')).not.toBeNull()
    escape(field)
    expect(field.value).toBe('')
    expect(count()).toBe(all)
    expect(closed).toEqual([])
    escape(field)
    expect(closed).toEqual(['closed'])
  })
})
