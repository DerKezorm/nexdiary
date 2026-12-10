/**
 * Feelings to name: one for a note, one for the whole day. The words lie in four fields, by energy (more or less) and by
 * how pleasant they are; the list and its order are the server's (`lib/feelings.json`, checked against
 * `app/services/feelings.py`), the words are the interface's own (`feelings.words`).
 */
import { SmilePlus } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import type { Note } from '../api/client'
import { timeOf } from '../lib/dates'
import { FEELINGS as order, fieldOf, type Field } from '../lib/feelings'
import { Dialog } from './Dialog'

/** The fields in reading order of the grid: more energy above, the pleasant ones on the right. */
const GRID: Field[] = ['high_unpleasant', 'high_pleasant', 'low_unpleasant', 'low_pleasant']

/** Whole class names, so that Tailwind finds them. */
const TONE: Record<Field, { dot: string; soft: string; field: string; word: string; chosen: string }> = {
  high_pleasant: {
    dot: 'bg-feel-high-pleasant',
    soft: 'bg-feel-high-pleasant/15',
    field: 'border-feel-high-pleasant/35 bg-feel-high-pleasant/8',
    word: 'hover:bg-feel-high-pleasant/20',
    chosen: 'bg-feel-high-pleasant/30 ring-2 ring-feel-high-pleasant',
  },
  high_unpleasant: {
    dot: 'bg-feel-high-unpleasant',
    soft: 'bg-feel-high-unpleasant/15',
    field: 'border-feel-high-unpleasant/35 bg-feel-high-unpleasant/8',
    word: 'hover:bg-feel-high-unpleasant/20',
    chosen: 'bg-feel-high-unpleasant/30 ring-2 ring-feel-high-unpleasant',
  },
  low_pleasant: {
    dot: 'bg-feel-low-pleasant',
    soft: 'bg-feel-low-pleasant/15',
    field: 'border-feel-low-pleasant/35 bg-feel-low-pleasant/8',
    word: 'hover:bg-feel-low-pleasant/20',
    chosen: 'bg-feel-low-pleasant/30 ring-2 ring-feel-low-pleasant',
  },
  low_unpleasant: {
    dot: 'bg-feel-low-unpleasant',
    soft: 'bg-feel-low-unpleasant/15',
    field: 'border-feel-low-unpleasant/35 bg-feel-low-unpleasant/8',
    word: 'hover:bg-feel-low-unpleasant/20',
    chosen: 'bg-feel-low-unpleasant/30 ring-2 ring-feel-low-unpleasant',
  },
}

/** A named feeling as a small pill in the colour of its field; a button when `onClick` is given. */
export function FeelingChip({ feeling, onClick, className = '' }: { feeling: string | null | undefined; onClick?: () => void; className?: string }) {
  const { t } = useTranslation()
  const field = fieldOf(feeling)
  if (!field) return null
  const word = t(`feelings.words.${feeling}`)
  const look = `inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-bold text-ink-2 ${TONE[field].soft} ${className}`
  const inner = (
    <>
      <span aria-hidden className={`h-2 w-2 shrink-0 rounded-full ${TONE[field].dot}`} />
      {word}
    </>
  )
  return onClick ? (
    <button type="button" onClick={onClick} aria-label={`${t('feelings.change')}: ${word}`} className={`${look} hover:ring-1 hover:ring-line`}>
      {inner}
    </button>
  ) : (
    <span className={look} title={t('feelings.chosen', { word })}>
      {inner}
    </span>
  )
}

/** The four fields with their words; a word chosen closes the dialog, "Kein Gefühl" takes a feeling back. */
export function FeelingPicker({ title, value, onChoose, onClose }: { title: string; value: string | null | undefined; onChoose: (feeling: string | null) => void; onClose: () => void }) {
  const { t } = useTranslation()
  const choose = (feeling: string | null) => {
    onChoose(feeling)
    onClose()
  }
  const field = (name: Field) => (
    <section key={name} aria-label={t(`feelings.fields.${name}`)} className={`rounded-2xl border p-3 ${TONE[name].field}`}>
      <h3 className="mb-2 flex items-center gap-2 text-sm font-bold text-ink">
        <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${TONE[name].dot}`} />
        {t(`feelings.fields.${name}`)}
      </h3>
      <div className="flex flex-wrap gap-1.5">
        {order[name].map((id) => {
          const chosen = id === value
          return (
            <button
              key={id}
              type="button"
              aria-pressed={chosen}
              onClick={() => choose(id)}
              className={`rounded-full px-3 py-1.5 text-sm font-semibold transition ${chosen ? `${TONE[name].chosen} text-ink` : `bg-sheet text-ink-2 ${TONE[name].word}`}`}
            >
              {t(`feelings.words.${id}`)}
            </button>
          )
        })}
      </div>
    </section>
  )
  return (
    <Dialog title={title} onClose={onClose} wide>
      <div className="space-y-2">
        <p className="hidden justify-between text-xs font-bold text-muted sm:flex">
          <span>← {t('feelings.unpleasant')}</span>
          <span>{t('feelings.pleasant')} →</span>
        </p>
        <p className="text-xs font-bold text-muted">↑ {t('feelings.moreEnergy')}</p>
        <div className="grid gap-3 sm:grid-cols-2">{GRID.slice(0, 2).map(field)}</div>
        <div className="grid gap-3 sm:grid-cols-2">{GRID.slice(2).map(field)}</div>
        <p className="text-xs font-bold text-muted">↓ {t('feelings.lessEnergy')}</p>
      </div>
      {value && (
        <div className="mt-4 flex justify-end">
          <button type="button" onClick={() => choose(null)} className="rounded-full border border-line px-4 py-2 text-sm font-semibold text-ink-2 hover:bg-sheet-2">
            {t('feelings.none')}
          </button>
        </div>
      )}
    </Dialog>
  )
}

/**
 * The feeling of a note or of a day with its picker: the pill when one is named (pressed: change it), else a button that
 * names one. `icon`: only the symbol while none is named (in the field for a new note). `locked`: only the pill.
 */
export function FeelingButton({ value, onChoose, title, icon = false, locked = false, className = '' }: { value: string | null | undefined; onChoose: (feeling: string | null) => void; title: string; icon?: boolean; locked?: boolean; className?: string }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  if (locked) return <FeelingChip feeling={value} className={className} />
  const named = fieldOf(value) !== null
  return (
    <>
      {named ? (
        <FeelingChip feeling={value} onClick={() => setOpen(true)} className={className} />
      ) : icon ? (
        <button type="button" onClick={() => setOpen(true)} aria-label={t('feelings.add')} title={t('feelings.add')} className={className}>
          <SmilePlus size={20} />
        </button>
      ) : (
        <button type="button" onClick={() => setOpen(true)} className={`inline-flex items-center gap-1.5 rounded-full border border-dashed border-line px-3 py-1 text-sm font-semibold text-muted hover:border-accent hover:text-ink ${className}`}>
          <SmilePlus size={15} />
          {t('feelings.add')}
        </button>
      )}
      {open && <FeelingPicker title={title} value={value} onChoose={onChoose} onClose={() => setOpen(false)} />}
    </>
  )
}

/** The feelings of the notes of a day in the order they were written, with their times; nothing while none is named. */
export function FeelingTimeline({ notes, timeZone, className = '' }: { notes: Pick<Note, 'feeling' | 'created_at'>[]; timeZone?: string; className?: string }) {
  const { t } = useTranslation()
  const marks = notes.filter((note) => fieldOf(note.feeling) !== null)
  if (marks.length === 0) return null
  return (
    <div className={className}>
      <p className="mb-1.5 text-xs font-bold text-muted">{t('feelings.timeline')}</p>
      <ol className="flex flex-wrap items-center gap-y-2" aria-label={t('feelings.timeline')}>
        {marks.map((note, index) => (
          <li key={`${note.created_at}-${index}`} className="flex items-center">
            {index > 0 && <span aria-hidden className="mx-1.5 h-px w-4 bg-line" />}
            <span className="mr-1.5 text-[0.7rem] font-bold text-muted tabular-nums">{timeOf(note.created_at, timeZone)}</span>
            <FeelingChip feeling={note.feeling} />
          </li>
        ))}
      </ol>
    </div>
  )
}

/** The feeling of the whole day with the feelings of its notes beneath. */
export function DayFeeling({ feeling, notes, onChoose, locked = false, timeZone, title }: { feeling: string | null | undefined; notes: Pick<Note, 'feeling' | 'created_at'>[]; onChoose: (feeling: string | null) => void; locked?: boolean; timeZone?: string; title?: string }) {
  const { t } = useTranslation()
  if (locked && !fieldOf(feeling) && !notes.some((note) => fieldOf(note.feeling))) return null
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold text-ink-2">{t('feelings.ofDay')}</span>
        <FeelingButton value={feeling} onChoose={onChoose} title={title ?? t('feelings.forDay')} locked={locked} />
      </div>
      <FeelingTimeline notes={notes} timeZone={timeZone} />
    </div>
  )
}
