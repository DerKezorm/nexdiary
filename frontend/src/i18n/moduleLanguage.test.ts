// @vitest-environment jsdom
/* sprachen 1.1.0, ui 1.4.0 (nexmail Issue #24): a language of the operator reaches the modules too. Its file carries
   the words of their cards under `_module` (ui kit, ki …); after switching, the modules take them through `ownTexts`,
   and back on a built-in language without a file their own tables stand there again. */
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

import { KI_TEXTS } from '../vendor/nexki/ki'
import { NEXUI_TEXTS, ownTexts } from '../vendor/nexui'
import { changeLanguage, own } from '.'

/** The way to the first text of a table ("card.title"). */
function firstText(tree: unknown, way: string[] = []): string[] {
  if (typeof tree === 'string') return way
  for (const [key, value] of Object.entries(tree as Record<string, unknown>)) {
    const found = firstText(value, [...way, key])
    if (found.length) return found
  }
  return []
}
const WAY = firstText(KI_TEXTS.en)
const at = (tree: unknown): unknown => WAY.reduce<unknown>((here, part) => (here as Record<string, unknown>)[part], tree)
const ki = WAY.reduceRight<unknown>((inner, part) => ({ [part]: inner }), 'Eerste')

const FILE = { common: { close: 'Sluiten' }, _module: { ui: { copy: 'Kopiëren' }, ki } }

beforeAll(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input)
      if (path.endsWith('/api/locales')) {
        return new Response(JSON.stringify([{ code: 'nl', name: 'Nederlands', keys: 3, built_in: false, own: true }]), { status: 200 })
      }
      if (path.endsWith('/api/locales/nl')) return new Response(JSON.stringify(FILE), { status: 200 })
      return new Response('{}', { status: 404 })
    }),
  )
  own.forget()
})

afterAll(() => {
  vi.unstubAllGlobals()
  own.forget()
})

describe('a language of the operator in the modules', () => {
  it('hands its module words on and takes them back on a switch', async () => {
    expect(await changeLanguage('en', false)).toBe(true)
    expect(ownTexts('ui', NEXUI_TEXTS.en)).toBe(NEXUI_TEXTS.en)

    expect(await changeLanguage('nl', false)).toBe(true)
    expect(document.documentElement.lang).toBe('nl')
    expect(ownTexts('ui', NEXUI_TEXTS.en).copy).toBe('Kopiëren')
    expect(WAY.length).toBeGreaterThan(0)
    expect(at(ownTexts('ki', KI_TEXTS.en))).toBe('Eerste')

    expect(await changeLanguage('de', false)).toBe(true)
    expect(ownTexts('ui', NEXUI_TEXTS.de)).toBe(NEXUI_TEXTS.de)
  })
})
