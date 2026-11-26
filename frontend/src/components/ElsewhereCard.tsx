/**
 * **Entwurf** (Runde 2 V19; question 10 in einst-fragen/nexdiary-module.md): what the other nex apps know about the
 * day being written, over the connections made with a click (the shared module verbinden). The events of the day from
 * nextime and the tasks done on it from nextasks, to look back while writing; and people from nexfolk, whose name a
 * tap adds to the day's tags ("people in the entry"). Nothing of it is kept unless the person adds a name. Shows only
 * where at least one of these apps is connected (V20).
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { api } from '../api/client'

type Part = { problem: string | null; items: { title: string; start?: string; end?: string; all_day?: boolean; at?: string }[] } | null
type Day = { date: string; nextime: Part; nextasks: Part; nexfolk: boolean }
type People = { nexfolk: { problem: string | null; items: { id: string; name: string }[] } | null }

function timeOf(iso: string | undefined, language: string): string {
  if (!iso) return ''
  const moment = new Date(iso)
  return Number.isNaN(moment.getTime()) ? '' : moment.toLocaleTimeString(language, { hour: '2-digit', minute: '2-digit' })
}

export function ElsewhereCard({ date, onPerson }: { date: string; onPerson: (name: string) => void }) {
  const { t, i18n } = useTranslation()
  const [day, setDay] = useState<Day | null>(null)
  const [query, setQuery] = useState('')
  const [found, setFound] = useState<{ id: string; name: string }[]>([])
  useEffect(() => {
    let alive = true
    api<Day>('/api/elsewhere/day', { query: { date } }).then((answer) => alive && setDay(answer), () => alive && setDay(null))
    return () => {
      alive = false
    }
  }, [date])
  useEffect(() => {
    const words = query.trim()
    if (!words || !day?.nexfolk) return
    let alive = true
    const timer = window.setTimeout(() => {
      api<People>('/api/elsewhere/people', { query: { q: words } }).then((answer) => alive && setFound(answer.nexfolk?.items ?? []), () => undefined)
    }, 250)
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [query, day?.nexfolk])
  if (!day || (!day.nextime && !day.nextasks && !day.nexfolk)) return null
  const line = (part: Part, name: string, empty: string) =>
    part && (
      <div data-elsewhere={name}>
        <h3 className="mb-1 text-sm font-semibold">{name}</h3>
        {part.problem ? (
          <p className="text-sm text-muted">{t('elsewhere.unreachable', { app: name })}</p>
        ) : part.items.length === 0 ? (
          <p className="text-sm text-muted">{empty}</p>
        ) : (
          <ul className="space-y-1">
            {part.items.map((item, index) => (
              <li key={index} className="flex gap-3 text-sm">
                <span className="w-10 shrink-0 font-bold text-muted tabular-nums">{item.all_day ? '' : item.at ?? timeOf(item.start, i18n.language)}</span>
                <span className="min-w-0 text-ink-2">{item.title || t('elsewhere.busy')}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    )
  return (
    <section className="card space-y-3 p-5" data-testid="elsewhere">
      <h2 className="font-display text-lg font-semibold">{t('elsewhere.title')}</h2>
      {line(day.nextime, 'nextime', t('elsewhere.noEvents'))}
      {line(day.nextasks, 'nextasks', t('elsewhere.noTasks'))}
      {day.nexfolk && (
        <div data-elsewhere="nexfolk">
          <label className="mb-1 block text-sm font-semibold" htmlFor="elsewhere-people">
            {t('elsewhere.people')}
          </label>
          <input
            id="elsewhere-people"
            className="h-10 w-full rounded-xl border border-line bg-sheet px-3 text-sm"
            value={query}
            maxLength={100}
            onChange={(event) => {
              setQuery(event.target.value)
              if (!event.target.value.trim()) setFound([])
            }}
            placeholder={t('elsewhere.peopleHint')}
          />
          {found.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {found.map((person) => (
                <button
                  key={person.id}
                  type="button"
                  className="rounded-full border border-line px-3 py-1 text-sm hover:bg-sheet-2"
                  onClick={() => {
                    onPerson(person.name)
                    setQuery('')
                    setFound([])
                  }}
                >
                  {person.name}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
