/** The times of the backups in the person's own time zone, in the one form of all nex apps (E65). */
import { momentInZone } from './when'

const NOW = new Date('2026-11-26T23:30:00Z')

it('writes a moment in the person\'s zone as today, yesterday or the day, with the time there', () => {
  // 00:30 on 27.11. in Auckland (UTC+13): the backup a minute ago is today there.
  expect(momentInZone('2026-11-26T23:29:00Z', 'de', 'Pacific/Auckland', NOW)).toBe('heute, 12:29')
  expect(momentInZone('2026-11-26T03:00:00Z', 'de', 'Pacific/Auckland', NOW)).toBe('gestern, 16:00')
  expect(momentInZone('2026-11-20T02:00:00Z', 'de', 'Europe/Berlin', NOW)).toBe('20.11.2026, 03:00')
  expect(momentInZone('2026-11-20T02:00:00Z', 'en', 'Europe/Berlin', NOW)).toBe('20/11/2026, 03:00')
})

it('takes the browser\'s zone without one, and leaves what is no date as it came', () => {
  expect(momentInZone('2026-11-20T02:00:00Z', 'de', 'Not/AZone', NOW)).toMatch(/^20\.11\.2026, \d\d:00$/)
  expect(momentInZone('kein Datum', 'de', 'Europe/Berlin', NOW)).toBe('kein Datum')
})
