/**
 * The feelings one may name, in their four fields by energy and pleasantness. The list and its order are the server's
 * (`app/services/feelings.py`, checked by `tests/test_feelings.py`); the words are the interface's (`feelings.words`).
 */
import order from './feelings.json'

export type Field = keyof typeof order

export const FEELINGS: Record<Field, string[]> = order

/** The field of a feeling; null for none, and for a word this interface does not know (from a newer server). */
export function fieldOf(feeling: string | null | undefined): Field | null {
  if (!feeling) return null
  for (const field of Object.keys(FEELINGS) as Field[]) if (FEELINGS[field].includes(feeling)) return field
  return null
}
