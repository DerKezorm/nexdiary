import type { ValueDef } from '../api/client'
import { Scale } from './Scale'

/**
 * The values of a day to rate from 1 to 10, one scale each: on "Today", and on any day before that is not locked (its
 * page and its writing view), so a rating forgotten on the day can be added afterwards.
 */
export function ValueScales({ values, rated, onRate }: { values: ValueDef[]; rated: Record<string, number>; onRate: (valueId: string, rating: number | null) => void }) {
  return (
    <div className="space-y-4">
      {values.map((value) => (
        <div key={value.id}>
          <div className="mb-1.5 flex items-baseline justify-between gap-3">
            <span className="font-semibold">{value.name}</span>
            <span className="text-xs text-muted">{value.hint}</span>
          </div>
          <Scale label={value.name} value={rated[value.id]} low={value.low} high={value.high} onChange={(rating) => onRate(value.id, rating)} />
        </div>
      ))}
    </div>
  )
}
