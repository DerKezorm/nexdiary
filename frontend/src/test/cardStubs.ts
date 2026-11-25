/** Stand-ins for cards, for tests that only ask which card an area shows: each one an empty section with its name. */
import { createElement } from 'react'

export function cardStubs(...names: string[]): Record<string, () => ReturnType<typeof createElement>> {
  return Object.fromEntries(names.map((name) => [name, () => createElement('section', { 'data-card': name })]))
}
