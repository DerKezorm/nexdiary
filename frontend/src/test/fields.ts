/**
 * Finding a field by its label in the tests, for both kinds of field nexdiary has: the label around the input (the
 * settings' own `Input`), and the shared kit's `Field`, whose label names its input by `htmlFor`. A label that says
 * exactly the words wins over one that only starts with them ("Passwort" before "Passwort wiederholen").
 */
export function field(label: string, within: ParentNode = document): HTMLInputElement | null {
  const labels = [...within.querySelectorAll('label')]
  const found = labels.find((item) => item.textContent?.trim() === label) ?? labels.find((item) => item.textContent?.trim().startsWith(label))
  if (!found) return null
  const inside = found.querySelector<HTMLInputElement>('input, select, textarea')
  if (inside) return inside
  const id = found.getAttribute('for')
  return id ? (found.ownerDocument.getElementById(id) as HTMLInputElement | null) : null
}
