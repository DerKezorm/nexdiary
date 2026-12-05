/**
 * Every language choice of the family lists the languages by their names: Deutsch, English, Français, and
 * a language the operator added in its place among them, not simply at the end.
 */

import { languageOptions, own } from './index'

function serve(list: unknown): void {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify(list), { status: 200, headers: { 'Content-Type': 'application/json' } })),
  )
  own.forget()
}

afterEach(() => {
  vi.unstubAllGlobals()
  own.forget()
})

describe('the language choice', () => {
  it('lists the shipped languages by name', async () => {
    serve([])
    expect((await languageOptions()).map((option) => option.name)).toEqual(['Deutsch', 'English', 'Français'])
  })

  it('puts an added language in its place, not at the end', async () => {
    serve([
      { code: 'nl', name: 'Nederlands', keys: 1, built_in: false, own: true },
      { code: 'af', name: 'Afrikaans', keys: 1, built_in: false, own: true },
      { code: 'es', name: 'Español', keys: 1, built_in: false, own: true },
    ])
    const options = await languageOptions()
    expect(options.map((option) => option.name)).toEqual(['Afrikaans', 'Deutsch', 'English', 'Español', 'Français', 'Nederlands'])
    expect(options.filter((option) => option.added).map((option) => option.code)).toEqual(['af', 'es', 'nl'])
  })
})
