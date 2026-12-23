/**
 * What the browser draws itself (the calendar of a date field, scroll bars) follows light and dark only when the page
 * says which of the two it is. It never did: the calendar of a new time capsule stood black on the dark sheet.
 */
import { describe, expect, it } from 'vitest'

// Loaded by name at run time: the page's TypeScript knows no Node types. vitest runs in frontend/.
const fsName = 'node:fs'
const fs = (await import(/* @vite-ignore */ fsName)) as { readFileSync: (file: string, encoding: string) => string }
const css = fs.readFileSync('src/index.css', 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')

/** The last `color-scheme` of all rules with exactly this selector. */
function scheme(selector: string): string | undefined {
  let found: string | undefined
  for (const rule of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    if (rule[1].trim() !== selector) continue
    found = /(?:^|[;\s])color-scheme:\s*([^;]+);/.exec(rule[2])?.[1].trim() ?? found
  }
  return found
}

describe('What the browser draws itself', () => {
  it('is drawn for light paper in light mode', () => expect(scheme(':root')).toBe('light'))
  it('is drawn for dark paper in dark mode', () => expect(scheme(":root[data-theme='dark']")).toBe('dark'))
})
