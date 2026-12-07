import type { ValueDef } from '../api/client'

/** The values to offer on a day: those asked now, and any other the day already holds a rating for (to change it or take it back). */
export function valuesOfDay(values: ValueDef[], rated: Record<string, number>): ValueDef[] {
  return values.filter((value) => value.active || rated[value.id] !== undefined)
}
