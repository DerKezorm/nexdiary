/**
 * Every language nexdiary ships is really shown: not only its file complete (`complete.test.ts`) and offered in the
 * menus, but its texts on the page, at the first visit too.
 */
import type { i18n as I18n } from 'i18next'

import de from './de.json'
import en from './en.json'
import fr from './fr.json'

const FILES: Record<string, object> = { de, en, fr }

function flat(tree: object, prefix = ''): [string, string][] {
  return Object.entries(tree).flatMap(([key, value]) => (value && typeof value === 'object' ? flat(value as object, `${prefix}${key}.`) : [[prefix + key, String(value)] as [string, string]]))
}

let i18n: I18n
let shipped: typeof import('.')

beforeAll(async () => {
  // Read when the module loads, so before it does: a browser that speaks French and was never here.
  vi.stubGlobal('fetch', vi.fn(async () => new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } })))
  vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => undefined, removeItem: () => undefined })
  vi.stubGlobal('navigator', { languages: ['fr-FR', 'fr', 'en'], language: 'fr-FR' })
  shipped = await import('.')
  i18n = shipped.default
})

afterAll(() => vi.unstubAllGlobals())

describe('the languages nexdiary ships', () => {
  it('speak on the first visit: a French browser gets French at once', () => {
    expect(document.documentElement.lang).toBe('fr')
    expect(i18n.t('common.cancel')).toBe(fr.common.cancel)
    expect(fr.common.cancel).not.toBe(en.common.cancel)
  })

  it('are the ones with a file here, in the texts and in the menus', () => {
    expect(Object.keys(shipped.SHIPPED).sort()).toEqual(Object.keys(FILES).sort())
    expect(shipped.BUILT_IN.map((entry) => entry.code).sort()).toEqual(Object.keys(FILES).sort())
  })

  it.each(Object.keys(FILES))('say every text of their own file after the switch (%s)', async (code) => {
    expect(await shipped.changeLanguage(code, false)).toBe(true)
    // A shared module's words take the place of a group of the same name; those are the module's to test.
    const plain = flat(FILES[code]).filter(([key, text]) => !text.includes('{{') && shipped.SHIPPED[code].texts[key.split('.')[0]] === (FILES[code] as Record<string, unknown>)[key.split('.')[0]])
    expect(plain.length).toBeGreaterThan(800)
    expect(plain.filter(([key, text]) => i18n.t(key) !== text).map(([key]) => key)).toEqual([])
  })
})
