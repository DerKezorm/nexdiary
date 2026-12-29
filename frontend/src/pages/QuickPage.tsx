/**
 * The quick note for the phone: one field with the keyboard open, today's notes above it,
 * no menus. Where a phone starts (My account, Look, "On the phone"). "Alles" leads into the whole app.
 *
 * The camera button takes or picks a photo for the next note; under the notes "Den Tag aufschreiben" leads to "Today".
 * While the field is empty a microphone stands beside it: a voice recording goes to the attachments of today (after
 * midnight, of the day the night question chose); today's recordings stand below the notes.
 * Above the field stands the question of the day: tapped, the next note is the answer and keeps the question; the
 * cross puts it away for this visit.
 *
 * What another app shares arrives here. Text alone goes into the field. Photos (kept for a moment by the service worker,
 * `?geteilt=<id>`) each become a note of today with that photo, the text in the first one.
 */
import { ArrowUp, Check, LayoutGrid, Loader2, MessageCircleQuestion, PenLine, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { photoUrl, type Note, type Question } from '../api/client'
import { RecordButton } from '../components/AttachMenu'
import { Attachments } from '../components/Attachments'
import { FeelingButton } from '../components/Feelings'
import { LogoMark } from '../components/Logo'
import { NightDialog, NightHint } from '../components/NightChoice'
import { DeleteNotesDialog } from '../components/NoteDialogs'
import { useOwnPhotoViewer } from '../components/ownPhotoViewer'
import { PendingPhoto, usePendingPhoto } from '../components/PendingPhoto'
import { PhotoTile } from '../components/PhotoViews'
import { PhotoSourceButton } from '../components/PhotoSource'
import { StreakBadges } from '../components/Streak'
import { longDate, timeOf } from '../lib/dates'
import { errorText } from '../lib/errors'
import { fieldOf } from '../lib/feelings'
import { sharedText } from '../lib/shared'
import { SHARE_MAX, shareSignal, takeShared } from '../lib/sharedInbox'
import { useAiState } from '../state/ai'
import { useAuth } from '../state/auth'
import { useToday } from '../state/today'

/** The shares this page took in already (an effect may run twice; a share is never taken twice). */
const taken = new Set<string>()

export function QuickPage() {
  const { t, i18n } = useTranslation()
  const { me } = useAuth()
  const today = useToday()
  // Text shared into nexdiary from another app arrives in the address (as an installed app shared before photos came
  // along); it is only put into the field.
  const [text, setText] = useState(() => sharedText(window.location.search))
  const location = useLocation()
  const navigate = useNavigate()
  const [shareProblem, setShareProblem] = useState<{ code: string; values: Record<string, unknown> } | null>(null)
  const [arriving, setArriving] = useState(0)
  /** The note whose cross was tapped: asked first. */
  const [deleting, setDeleting] = useState<Note | null>(null)
  const addShared = today.addShared
  // Read once, then gone from the address: a reload must not bring the shared text back into the field, and it does not
  // stay in the browser's history either. A share of photos (`?geteilt=<id>`) is taken out of the browser's storage
  // here, each photo a note of today.
  useEffect(() => {
    if (!location.search) return
    navigate(location.pathname, { replace: true })
    const signal = shareSignal(location.search)
    if (!signal) return
    if ('problem' in signal) {
      setShareProblem({ code: signal.problem, values: { max: SHARE_MAX } })
      return
    }
    // Once only per share, whatever runs this twice: it is taken out of the storage as it is read.
    if (taken.has(signal.id)) return
    taken.add(signal.id)
    void (async () => {
      const item = await takeShared(signal.id)
      if (!item) return setShareProblem({ code: 'share_lost', values: {} })
      if (item.photos.length > SHARE_MAX) return setShareProblem({ code: 'share_too_many', values: { max: SHARE_MAX } })
      if (item.photos.length === 0) return setText((current) => current || item.text)
      setArriving(item.photos.length)
      try {
        const left = await addShared(item.photos, item.text)
        if (left) setText((current) => current || left)
      } finally {
        setArriving(0)
      }
    })()
  }, [location.search, location.pathname, navigate, addShared])
  const [sent, setSent] = useState(false)
  /** The question the next note answers, while the person chose to answer it. */
  const [asking, setAsking] = useState<Question | null>(null)
  const [hidePrompt, setHidePrompt] = useState(false)
  const [feeling, setFeeling] = useState<string | null>(null)
  const ai = useAiState()
  const question = today.data?.question
  const field = useRef<HTMLTextAreaElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const pending = usePendingPhoto(today)
  const notes = today.data?.notes ?? []
  const viewOwn = useOwnPhotoViewer(() => void today.load())
  const photos = today.data?.photos ?? []
  /** The voice recordings of today, below the notes. */
  const recordings = (today.data?.attachments ?? []).filter((item) => item.kind === 'audio')

  // The newest note stands right above the field, like the last message in a chat.
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight })
  }, [notes.length])

  // The field grows with the text, up to a third of the screen.
  useEffect(() => {
    const element = field.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${Math.min(element.scrollHeight, window.innerHeight / 3)}px`
  }, [text])

  const send = async () => {
    if (!text.trim() && !pending.photo) return
    if (await today.addNote(text, pending.photo?.id ?? null, asking, feeling)) {
      setText('')
      setFeeling(null)
      setShareProblem(null)
      setAsking(null)
      pending.sent()
      setSent(true)
      window.setTimeout(() => setSent(false), 900)
    }
    field.current?.focus()
  }

  return (
    <div className="flex h-dvh flex-col bg-paper">
      <header className="flex items-center gap-3 border-b border-line px-4 pt-[max(0.75rem,env(safe-area-inset-top))] pb-3">
        <LogoMark size={30} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-bold">{today.data ? longDate(today.data.date, i18n.language) : ' '}</p>
          <p className="text-xs text-muted">{notes.length === 0 ? t('quick.nothingYet') : t('quick.notesToday', { count: notes.length })}</p>
        </div>
        <Link to="/" className="inline-flex items-center gap-1.5 rounded-full border border-line px-3 py-1.5 text-sm font-semibold text-ink-2">
          <LayoutGrid size={15} aria-hidden /> {t('quick.all')}
        </Link>
      </header>

      {today.data && (
        <div className="shrink-0 px-4 pt-2.5">
          <StreakBadges data={today.data} compact />
        </div>
      )}
      <NightHint today={today} className="mx-4 mt-3 shrink-0" />
      <div ref={list} className="flex-1 overflow-y-auto px-4 py-4">
        {notes.length === 0 ? (
          <p className="mt-16 text-center font-serif text-lg text-muted">{t('quick.empty')}</p>
        ) : (
          <ol className="space-y-2.5">
            {notes.map((note) => (
              <li key={note.id} className="group">
                {note.prompt && <p className="mb-1 font-serif text-sm text-accent italic">{note.prompt}</p>}
                <div className="flex gap-3 rounded-2xl bg-sheet px-4 py-3 shadow-soft">
                  <span className="pt-0.5 text-xs font-bold text-muted tabular-nums">{timeOf(note.created_at, me?.profile?.timezone)}</span>
                  <div className="min-w-0 flex-1">
                    {note.unreadable ? <p className="text-muted italic">{t('today.unreadable')}</p> : note.text && <p className="leading-relaxed break-words whitespace-pre-wrap">{note.text}</p>}
                    {fieldOf(note.feeling) && (
                      <div className="mt-1">
                        <FeelingButton value={note.feeling} onChoose={(chosen) => void today.setNoteFeeling(note.id, chosen)} title={t('feelings.forOne')} locked={!!today.data?.day?.locked} />
                      </div>
                    )}
                    {note.photo_id && (
                      <PhotoTile
                        src={photoUrl(note.photo_id, true)}
                        alt={t('photos.alt')}
                        onOpen={(opener) => viewOwn(photos.map((photo) => ({ id: photo.id })), Math.max(0, photos.findIndex((photo) => photo.id === note.photo_id)), opener)}
                        className="mt-2 h-20 w-28 rounded-lg"
                        imageClassName="h-full w-full"
                      />
                    )}
                  </div>
                  {!today.data?.day?.locked && (
                    <button type="button" onClick={() => setDeleting(note)} className="self-start rounded-full p-1 text-muted/60 hover:text-ink" aria-label={t('today.deleteNote')}>
                      <X size={15} />
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ol>
        )}
        {recordings.length > 0 && today.data && (
          <div className="mt-4" data-recordings>
            <Attachments date={today.data.date} items={recordings} />
          </div>
        )}
        {notes.length > 0 && (
          <Link to="/?aufschreiben=1" className="mt-5 flex items-center gap-3 rounded-2xl border border-dashed border-accent/40 bg-accent-soft/40 px-4 py-3.5">
            <PenLine size={19} className="shrink-0 text-accent" aria-hidden />
            <span className="min-w-0 flex-1">
              <span className="block font-semibold">{t('quick.writeUp')}</span>
              <span className="block text-xs text-muted">{ai?.available ? t('quick.writeUpHintAi') : t('quick.writeUpHint')}</span>
            </span>
            <span className="text-accent" aria-hidden>
              →
            </span>
          </Link>
        )}
      </div>

      {deleting && (
        <DeleteNotesDialog
          notes={[deleting]}
          hasPage={Boolean(today.data?.day?.title.trim() || today.data?.day?.text.trim())}
          onClose={() => setDeleting(null)}
          onDeleted={(ids) => {
            setDeleting(null)
            today.notesDeleted(ids)
          }}
        />
      )}

      <div className="border-t border-line bg-sheet/95 px-3 pt-2.5 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur">
        {!hidePrompt && question && (
          <div className="mb-2 flex items-center gap-2 px-1">
            <button
              type="button"
              aria-pressed={asking !== null}
              aria-label={`${t('quick.promptAsk')}: ${question.text}`}
              onClick={() => {
                setAsking(asking ? null : question)
                field.current?.focus()
              }}
              className={`flex min-w-0 flex-1 items-center gap-2 rounded-full px-3 py-1.5 text-left text-sm ${asking ? 'bg-accent text-accent-ink' : 'bg-accent-soft text-accent'}`}
            >
              <MessageCircleQuestion size={15} className="shrink-0" aria-hidden />
              <span className="truncate font-serif">{question.text}</span>
            </button>
            <button type="button" onClick={() => (asking ? setAsking(null) : setHidePrompt(true))} className="rounded-full p-1.5 text-muted" aria-label={t('quick.promptHide')}>
              <X size={15} />
            </button>
          </div>
        )}
        {arriving > 0 && (
          <p role="status" className="mb-2 flex items-center gap-2 px-1 text-sm text-muted">
            <Loader2 size={15} className="animate-spin" aria-hidden /> {t('quick.sharedArriving', { count: arriving })}
          </p>
        )}
        {shareProblem && (
          <p role="alert" className="mb-2 px-1 text-sm text-bad">
            {errorText(shareProblem.code, shareProblem.values)}
          </p>
        )}
        {today.problem && (
          <p role="alert" className="mb-2 px-1 text-sm text-bad">
            {errorText(today.problem, today.problemValues)}
          </p>
        )}
        <PendingPhoto photo={pending.photo} busy={pending.busy} onDrop={pending.drop} />
        <div className="flex items-end gap-2">
          <PhotoSourceButton pending={pending} date={today.data?.date} size={22} className="mb-0.5 rounded-full p-3 text-muted active:bg-sheet-2" label={t('photos.take')} />
          {/* The microphone only while the field is empty, where the send button would not help anyway. */}
          {!text && today.data && !today.data.day?.locked && (
            <RecordButton date={today.data.date} resolveDate={today.attachDay} onAdded={today.keepAttachment} size={22} className="mb-0.5 -ml-2 rounded-full p-3 text-muted active:bg-sheet-2" />
          )}
          <FeelingButton value={feeling} onChoose={setFeeling} title={t('feelings.forNote')} icon className={feeling ? 'mb-3.5' : 'mb-0.5 -ml-2 rounded-full p-3 text-muted active:bg-sheet-2'} />
          <textarea
            ref={field}
            autoFocus
            rows={1}
            value={text}
            maxLength={5000}
            aria-label={asking ? t('quick.answerPlaceholder') : t('quick.placeholder')}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                void send()
              }
            }}
            enterKeyHint="send"
            placeholder={asking ? t('quick.answerPlaceholder') : t('quick.placeholder')}
            className="min-h-12 flex-1 resize-none rounded-3xl border border-line bg-paper px-4 py-3 text-[1.05rem] leading-snug text-ink placeholder:text-muted focus:border-accent focus:outline-none"
          />
          <button
            type="button"
            onClick={() => void send()}
            disabled={!text.trim() && !sent && !pending.photo}
            className="mb-0.5 flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-accent text-accent-ink transition disabled:opacity-30"
            aria-label={t('today.add')}
          >
            {sent ? <Check size={22} strokeWidth={3} /> : <ArrowUp size={22} />}
          </button>
        </div>
      </div>
      <NightDialog today={today} />
    </div>
  )
}
