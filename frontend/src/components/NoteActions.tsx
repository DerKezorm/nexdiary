/**
 * What can be done with a note, wherever notes of a day are listed ("Today", the reading page, the writing page): the
 * menu behind the three dots (name its feeling, move it to the day before, the day after or any other day) and the
 * button that deletes it, which asks first. Nothing of it on a locked day; the server refuses there in any case.
 */
import { MoreHorizontal, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { ApiError, diaryApi, type Note } from '../api/client'
import { todayIn } from '../lib/dates'
import { fieldOf } from '../lib/feelings'
import { useAuth } from '../state/auth'
import { FeelingPicker } from './Feelings'
import { DeleteNotesDialog, MoveNoteDialog } from './NoteDialogs'

const QUIET = 'opacity-0 group-hover:opacity-100 focus:opacity-100 aria-expanded:opacity-100 [@media(hover:none)]:opacity-100'
const ITEM = 'block w-full rounded-lg px-3 py-2 text-left text-sm font-semibold text-ink-2 hover:bg-sheet-2'

/** Room the menu needs below its button, with the bar of the app at the bottom of a phone. */
const MENU_ROOM = 270

type Props = {
  note: Note
  /** The day the note is on is locked. */
  locked?: boolean
  /** The day has a page (or one is being written): the question before deleting says that it stays. */
  hasPage: boolean
  /** The last day a note may go to with "next day"; today when left out. */
  last?: string
  /** The buttons show when the pointer is over the note (always on a touch screen). */
  quiet?: boolean
  disabled?: boolean
  className?: string
  /** Offered only where given. */
  onFeeling?: (feeling: string | null) => void
  /** Runs before the note is moved or deleted. */
  before?: () => Promise<void>
  onMoved: (note: Note) => void
  onDeleted: (ids: string[]) => void
  onProblem: (error: unknown) => void
}

export function NoteActions({ note, locked = false, hasPage, last, quiet = false, disabled = false, className = '', onFeeling, before, onMoved, onDeleted, onProblem }: Props) {
  const { t } = useTranslation()
  const { me } = useAuth()
  const [open, setOpen] = useState(false)
  /** The menu opens upwards where it would be cut off below: by the edge of its card or of the window. */
  const [up, setUp] = useState(false)
  const [asking, setAsking] = useState<'feeling' | 'move' | 'delete' | null>(null)
  const box = useRef<HTMLSpanElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const away = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      setOpen(false)
      trigger.current?.focus()
    }
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', away)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  if (locked) return null

  /** Closes the menu; the focus goes back to its button, where a dialog finds it again. */
  const pick = (then: () => void) => {
    trigger.current?.focus()
    setOpen(false)
    then()
  }
  const step = async (direction: 'previous' | 'next') => {
    try {
      await before?.()
      onMoved(await diaryApi.moveNote(note.id, { direction }))
    } catch (error) {
      onProblem(error instanceof ApiError ? error : null)
    }
  }
  const toggle = () => {
    const at = trigger.current?.getBoundingClientRect()
    const card = trigger.current?.closest('.overflow-hidden')?.getBoundingClientRect()
    if (at) setUp(at.bottom + MENU_ROOM > Math.min(window.innerHeight, card?.bottom ?? Infinity) && at.top > MENU_ROOM)
    setOpen(!open)
  }
  const close = () => setAsking(null)
  const button = `rounded-full p-1.5 text-muted hover:text-ink disabled:pointer-events-none disabled:opacity-50 ${quiet ? QUIET : ''}`
  return (
    <span className={`flex shrink-0 self-start ${className}`} data-note-actions>
      <span ref={box} className="relative">
        <button ref={trigger} type="button" aria-haspopup="true" aria-expanded={open} aria-label={t('today.moreNote')} disabled={disabled} onClick={toggle} className={button}>
          <MoreHorizontal size={16} />
        </button>
        {open && (
          <span role="menu" className={`card rise absolute right-0 z-40 block w-60 p-1.5 ${up ? 'bottom-full mb-1' : 'top-full mt-1'}`}>
            {onFeeling && (
              <button type="button" role="menuitem" onClick={() => pick(() => setAsking('feeling'))} className={ITEM}>
                {fieldOf(note.feeling) ? t('feelings.change') : t('feelings.add')}
              </button>
            )}
            <button type="button" role="menuitem" onClick={() => pick(() => void step('previous'))} className={ITEM}>
              {t('today.moveBack')}
            </button>
            {note.date < (last ?? todayIn(me?.profile?.timezone)) && (
              <button type="button" role="menuitem" onClick={() => pick(() => void step('next'))} className={ITEM}>
                {t('today.moveForward')}
              </button>
            )}
            <button type="button" role="menuitem" onClick={() => pick(() => setAsking('move'))} className={ITEM}>
              {t('notes.moveTo')}
            </button>
          </span>
        )}
      </span>
      <button type="button" onClick={() => setAsking('delete')} disabled={disabled} className={button} aria-label={t('today.deleteNote')}>
        <Trash2 size={15} />
      </button>
      {asking === 'feeling' && onFeeling && <FeelingPicker title={t('feelings.forOne')} value={note.feeling} onChoose={onFeeling} onClose={close} />}
      {asking === 'move' && (
        <MoveNoteDialog
          note={note}
          before={before}
          onClose={close}
          onMoved={(moved) => {
            close()
            onMoved(moved)
          }}
        />
      )}
      {asking === 'delete' && (
        <DeleteNotesDialog
          notes={[note]}
          hasPage={hasPage}
          before={before}
          onClose={close}
          onDeleted={(ids) => {
            close()
            onDeleted(ids)
          }}
        />
      )}
    </span>
  )
}

/** "Alle Notizen löschen" below a list of notes, from two on (a single one has its own button). */
export function DeleteAllNotes({ notes, hasPage, disabled = false, className = '', before, onDeleted }: { notes: Note[]; hasPage: boolean; disabled?: boolean; className?: string; before?: () => Promise<void>; onDeleted: (ids: string[]) => void }) {
  const { t } = useTranslation()
  /** The notes the question was asked about: one that comes in meanwhile is not among them. */
  const [asked, setAsked] = useState<Note[] | null>(null)
  if (notes.length < 2 && !asked) return null
  return (
    <div className={className}>
      <button type="button" onClick={() => setAsked(notes)} disabled={disabled} className="-ml-3 inline-flex h-8 items-center gap-2 rounded-full px-3 text-sm font-semibold text-ink-2 transition hover:bg-sheet-2 hover:text-bad disabled:pointer-events-none disabled:opacity-50" data-delete-all-notes>
        <Trash2 size={15} aria-hidden /> {t('notes.deleteAll')}
      </button>
      {asked && (
        <DeleteNotesDialog
          notes={asked}
          all
          hasPage={hasPage}
          before={before}
          onClose={() => setAsked(null)}
          onDeleted={(ids) => {
            setAsked(null)
            onDeleted(ids)
          }}
        />
      )}
    </div>
  )
}
