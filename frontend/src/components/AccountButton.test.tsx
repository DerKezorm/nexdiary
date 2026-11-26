/**
 * A button of the account pages takes kind, symbol and size from the module's table (`BUTTONS`): the small ones of
 * konten 1.1.0 ("Verwalten" in the list of accounts, a passkey's "Entfernen", resending a link …) are small here too.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'

import '../i18n'
import { changeLanguage } from '../i18n'
import { BUTTONS, buttonSize, type ButtonName } from '../vendor/nexkonten/konten'
import { AccountButton } from './AccountButton'

let root: Root
let box: HTMLDivElement

beforeEach(async () => {
  await changeLanguage('de', false)
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
})

it('gives every button the size, kind and symbol of the module, the small ones small', () => {
  const names = Object.keys(BUTTONS) as ButtonName[]
  const small = names.filter((name) => buttonSize(name) === 'sm')
  expect(small).toContain('account.passkeyRemove')
  act(() => root.render(<>{names.map((name) => <AccountButton key={name} name={name} testId={name} />)}</>))
  for (const name of names) {
    const shown = box.querySelector<HTMLButtonElement>(`[data-testid="${name}"]`)!
    expect([shown.dataset.size, shown.dataset.kind, shown.dataset.icon], name).toEqual([buttonSize(name), BUTTONS[name].kind, BUTTONS[name].icon])
  }
})
