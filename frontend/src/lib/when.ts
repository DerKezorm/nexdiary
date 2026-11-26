/**
 * Dates and moments in nexdiary's settings in the one form of all nex apps (E65, `formatDay`, `formatMoment` of the
 * kit ui 1.1.2): "24.02.2027", "heute, 14:05", "gestern, 14:05", else "24.02.2027, 14:05". `momentInZone` gives the same
 * form in the person's own time zone (`profile.timezone`), where nexdiary shows a time of its own clock (the backups).
 */
import { formatDay, formatMoment } from '../vendor/nexui'

export { formatDay, formatMoment }

/** The wall clock of `moment` in `zone` as a date of the browser (its fields are those of the zone). */
function wallClock(moment: Date, zone: string): Date {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-US', { timeZone: zone, year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', hourCycle: 'h23' })
      .formatToParts(moment)
      .map((part) => [part.type, Number(part.value)]),
  )
  return new Date(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute)
}

/** "heute, 14:05" … as `formatMoment`, in `zone`; without a zone, or with one the browser does not know, the
 * browser's own. Something that is no date stays as it came. */
export function momentInZone(iso: string, language: string, zone?: string | null, now: Date = new Date()): string {
  const moment = new Date(iso)
  if (Number.isNaN(moment.getTime()) || !zone) return formatMoment(iso, language, now)
  try {
    return formatMoment(wallClock(moment, zone), language, wallClock(now, zone))
  } catch {
    return formatMoment(iso, language, now)
  }
}
