/**
 * The two dialogs of a note: deleting (one, or all of a day) and moving to a day of one's choice.
 *
 * The question before deleting says how many notes go and what stays: the page of the day with its photos, attachments,
 * ratings and feeling, as the server does it. A photo that came with a note goes with it, unless the writing of the day
 * or another note holds it; the question says that too, when there is one.
 */
import { Loader2, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'

import { ApiError, diaryApi, type Note } from '../api/client'
import { addDays, FIRST_DAY, todayIn } from '../lib/dates'
import { errorText } from '../lib/errors'
import { Button } from '../pages/settings/ui'
import { useAuth } from '../state/auth'
import { Dialog } from './Dialog'

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'internal_error'
}

/** `all`: every note the person sees of the day, which go in one request; else the single note of `notes`. `hasPage`:
 * something is written up. `before` runs first (the writing page sends its draft, so that the server knows which photos
 * the text holds). */
export function DeleteNotesDialog({ notes, all = false, hasPage, before, onClose, onDeleted }: { notes: Note[]; all?: boolean; hasPage: boolean; before?: () => Promise<void>; onClose: () => void; onDeleted: (ids: string[]) => void }) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const count = notes.length
  const photos = new Set(notes.map((note) => note.photo_id).filter(Boolean)).size

  const go = async () => {
    if (busy) return
    setBusy(true)
    setProblem(null)
    const ids = notes.map((note) => note.id)
    try {
      await before?.()
      if (all) await diaryApi.deleteNotes(notes[0].date, ids)
      else await diaryApi.deleteNote(ids[0])
      onDeleted(ids)
    } catch (error) {
      // Gone already (deleted on another device): what was asked for.
      if (codeOf(error) === 'not_found') onDeleted(ids)
      else {
        setProblem(codeOf(error))
        setBusy(false)
      }
    }
  }

  return (
    <Dialog title={t('notes.deleteTitle', { count })} onClose={onClose}>
      <div className="space-y-2 text-sm leading-relaxed text-ink-2" data-delete-notes>
        <p>{t('notes.deleteText', { count })}</p>
        {photos > 0 && <p data-delete-note-photos>{t('notes.deletePhotos', { count: photos })}</p>}
        <p>{hasPage ? t('notes.keepsPage') : t('notes.keepsDay')}</p>
      </div>
      {problem && (
        <p role="alert" className="mt-3 text-sm text-bad">
          {errorText(problem)}
        </p>
      )}
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <button type="button" onClick={onClose} className="inline-flex h-10 items-center rounded-full border border-line px-4 text-sm font-semibold text-ink-2 hover:bg-sheet-2">
          {t('common.cancel')}
        </button>
        <button type="button" onClick={() => void go()} disabled={busy} className="inline-flex h-10 items-center gap-2 rounded-full bg-bad px-4 text-sm font-semibold text-paper transition hover:brightness-105 disabled:pointer-events-none disabled:opacity-50">
          {busy ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <Trash2 size={15} aria-hidden />} {t('entry.deleteGo')}
        </button>
      </div>
    </Dialog>
  )
}

/** A date, nothing after today: today preselected for a note of a past day, yesterday for one of today. */
export function MoveNoteDialog({ note, before, onClose, onMoved }: { note: Note; before?: () => Promise<void>; onClose: () => void; onMoved: (note: Note) => void }) {
  const { t } = useTranslation()
  const { me } = useAuth()
  const [today] = useState(() => todayIn(me?.profile?.timezone))
  const [date, setDate] = useState(() => (note.date < today ? today : addDays(today, -1)))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const fits = /^\d{4}-\d{2}-\d{2}$/.test(date) && date >= FIRST_DAY && date <= today && date !== note.date

  const go = async (event: FormEvent) => {
    event.preventDefault()
    if (!fits || busy) return
    setBusy(true)
    setProblem(null)
    try {
      await before?.()
      onMoved(await diaryApi.moveNote(note.id, { date }))
    } catch (error) {
      setProblem(codeOf(error))
      setBusy(false)
    }
  }

  return (
    <Dialog title={t('notes.moveTitle')} onClose={onClose}>
      <form className="space-y-4" onSubmit={(event) => void go(event)} data-move-note>
        <p className="text-sm text-ink-2">{t('notes.moveText')}</p>
        <label className="block">
          <span className="mb-1.5 block text-sm font-semibold">{t('addDay.date')}</span>
          <input
            type="date"
            value={date}
            min={FIRST_DAY}
            max={today}
            required
            onChange={(event) => setDate(event.target.value)}
            className="w-full rounded-xl border border-line bg-sheet px-3.5 py-2.5 text-ink focus:border-accent focus:outline-none"
          />
        </label>
        {problem && (
          <p role="alert" className="text-sm text-bad">
            {errorText(problem)}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" primary busy={busy} disabled={!fits}>
            {t('notes.moveGo')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
