/**
 * Server › General › Sprachen in nexdiary: the card of the shared module sprachen at nexdiary's routes
 * (`/api/locales`, as in 0.12.0), the template made from nexdiary's English texts, and after an upload the language
 * menu of the profile asks the server again, so the new language is there at once. Every request of the card goes
 * through nexdiary's own way with the name of its tab (`X-Nexdiary-Client`): the server refuses a change without it
 * (`400 client_required`), and so does the stand-in here.
 */
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'

import '../../i18n'
import { changeLanguage, ENGLISH, languageOptions, own } from '../../i18n'
import { NexuiLanguage } from '../../vendor/nexui'
import { LanguagesArea } from './LanguagesArea'

let root: Root
let box: HTMLDivElement
let files: Record<string, string>
let calls: { url: string; method: string; client: string | null }[]

function serve(): void {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      const client = new Headers(init?.headers).get('X-Nexdiary-Client')
      calls.push({ url, method, client })
      const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
      // As nexdiary's server: a change without the name of the tab is refused.
      if (method !== 'GET' && !client) return json({ detail: { code: 'client_required', message: 'x' } }, 400)
      if (url === '/api/locales') {
        return json([
          { code: 'de', name: 'Deutsch', keys: 0, built_in: true, own: false },
          { code: 'en', name: 'English', keys: 0, built_in: true, own: false },
          ...Object.entries(files).map(([code, name]) => ({ code, name, keys: 1, built_in: false, own: true })),
        ])
      }
      if (method === 'PUT') {
        const code = url.split('/').at(-1)!
        files[code] = 'Nederlands'
        return json({ code, name: 'Nederlands', keys: 1 })
      }
      if (method === 'DELETE') {
        delete files[url.split('/').at(-1)!]
        return new Response(null, { status: 204 })
      }
      return json({})
    }),
  )
}

beforeEach(async () => {
  await changeLanguage('de', false)
  files = {}
  calls = []
  serve()
  own.forget()
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  box = document.createElement('div')
  document.body.appendChild(box)
  root = createRoot(box)
  await act(async () => root.render(<NexuiLanguage language="de"><LanguagesArea /></NexuiLanguage>))
  await act(async () => await new Promise((resolve) => setTimeout(resolve, 0)))
})

afterEach(() => {
  act(() => root.unmount())
  box.remove()
  vi.unstubAllGlobals()
  own.forget()
})

it('is the module card at nexdiary routes, and an upload reaches the language menu at once', async () => {
  const card = box.querySelector('[data-card="languages"]')!
  expect(card.textContent).toContain('Deutsch und Englisch sind eingebaut.')
  expect([calls[0]?.url, calls[0]?.method, calls[0]?.client?.startsWith('tab-')]).toEqual(['/api/locales', 'GET', true])
  expect((await languageOptions()).map((option) => option.code)).toEqual(['de', 'en', 'fr'])
  const code = box.querySelector<HTMLInputElement>('[data-testid="language-code"]')!
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(code, 'nl')
    code.dispatchEvent(new Event('input', { bubbles: true }))
  })
  const input = box.querySelector<HTMLInputElement>('[data-testid="language-upload-file"]')!
  Object.defineProperty(input, 'files', { value: [new File(['{"a": "b"}'], 'nl.json')], configurable: true })
  await act(async () => {
    input.dispatchEvent(new Event('change', { bubbles: true }))
  })
  await act(async () => await new Promise((resolve) => setTimeout(resolve, 0)))
  const put = calls.find((call) => call.method === 'PUT')!
  expect([put.url, put.client?.startsWith('tab-')]).toEqual(['/api/locales/nl', true])
  expect(box.querySelector('[data-testid="languages-problem"]')).toBeNull()
  expect((await languageOptions()).map((option) => option.code)).toEqual(['de', 'en', 'fr', 'nl'])
})

it('makes the template from nexdiary English texts', () => {
  expect(Object.keys(ENGLISH).length).toBeGreaterThan(10)
  expect((ENGLISH as { nav?: Record<string, string> }).nav?.settings).toBe('Settings')
})

it('removes a language through nexdiary\'s way too, after asking', async () => {
  files = { nl: 'Nederlands' }
  own.forget()
  await act(async () => root.render(<NexuiLanguage language="de"><LanguagesArea key="again" /></NexuiLanguage>))
  await act(async () => await new Promise((resolve) => setTimeout(resolve, 0)))
  await act(async () => box.querySelector<HTMLButtonElement>('[data-testid="language-nl"] button')!.click())
  const confirm = document.querySelector<HTMLButtonElement>('[data-testid="language-remove-dialog"] button[type="submit"]')!
  await act(async () => confirm.click())
  await act(async () => await new Promise((resolve) => setTimeout(resolve, 0)))
  const removed = calls.find((call) => call.method === 'DELETE')!
  expect([removed.url, removed.client?.startsWith('tab-')]).toEqual(['/api/locales/nl', true])
  expect(box.querySelector('[data-testid="language-nl"]')).toBeNull()
  expect(box.querySelector('[data-testid="languages-problem"]')).toBeNull()
})
